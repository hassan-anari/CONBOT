"""Mandatory combined failure scenarios (remediation section 17) across two separate processes over HTTP.

The Sender runs as its own process with the fake Telegram transport; CONBOT uses its real HTTP client,
outbox and reconciliation. A loss-injecting httpx transport simulates lost responses AFTER the Sender
committed the request. Album/Redis scenarios run in content_bot/tests (real Redis)."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx

from integration_tests.conftest import CONBOT_KEY, OTHER_KEY
from integration_tests.test_two_services import (
    CHAT_A,
    CHAT_B,
    TEXT,
    drive,
    handoff_of,
    records_of,
    setup_author,
    submit,
)

PLAIN = {"messages": [{"type": "text", "text": "بدون ایموجی", "entities": [], "link_preview": False}]}


class Lossy(httpx.AsyncBaseTransport):
    """Forward requests; for matching ones, run a hook before forwarding and/or drop the response."""

    def __init__(self) -> None:
        self.inner = httpx.AsyncHTTPTransport()
        self.drop: list[tuple[str, str]] = []      # (method, path-prefix) -> lose the response once
        self.before: list[tuple[str, str, object]] = []

    async def handle_async_request(self, request):
        key = (request.method, request.url.path)
        for i, (m, p, hook) in enumerate(self.before):
            if m == key[0] and key[1].startswith(p):
                self.before.pop(i)
                hook()
                break
        response = await self.inner.handle_async_request(request)
        for i, (m, p) in enumerate(self.drop):
            if m == key[0] and key[1].startswith(p) and (p != "/v1/jobs" or key[1] == "/v1/jobs"):
                self.drop.pop(i)
                await response.aread()
                raise httpx.ReadTimeout("response lost after commit", request=request)
        return response


def lossy_client(app, sender) -> Lossy:
    from conbot.sender_client import SenderClient

    transport = Lossy()
    app.services["handoff"].sender = SenderClient(sender.url, CONBOT_KEY, timeout=5, transport=transport)
    app.sender = app.services["handoff"].sender
    return transport


def retry_now(app, cid):
    from conbot.models import Handoff

    with app.db.tx() as s:
        s.get(Handoff, handoff_of(app, cid).id).next_attempt_at = datetime.now(timezone.utc)


def sender_jobs(sender, key=CONBOT_KEY):
    return httpx.get(f"{sender.url}/v1/jobs", trust_env=False, headers={"Authorization": f"Bearer {key}"}).json()


async def test_C01_lost_response_plus_scheduled_time_crossing(conbot_app, sender):
    app = conbot_app
    t = lossy_client(app, sender)
    admin, _ = setup_author(app, sender, chats=(CHAT_A,))
    cid = submit(app, admin, PLAIN, due=datetime.now(timezone.utc) + timedelta(seconds=62))
    t.drop.append(("POST", "/v1/jobs"))
    await app.handoff.run_once()
    assert handoff_of(app, cid).state == "pending" and sender_jobs(sender)["total"] == 1
    # the outage outlasts the due time: rewrite the Sender's schedule to the past, keep CONBOT's request
    import sqlite3

    db = sqlite3.connect(str(sender.root / "sender" / "sender.db"))
    db.execute("UPDATE jobs SET due_at = ?", ((datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat(),))
    db.commit()
    db.close()
    retry_now(app, cid)
    h = await drive(app, lambda: (x := handoff_of(app, cid)) and x.finalized and x)
    assert sender_jobs(sender)["total"] == 1 and len(sender.sent()) == 1
    assert records_of(app, h.id)[CHAT_A][0] == "sent" and app.content.get(cid).status == "approved"


async def test_C02_lost_response_plus_cancellation(conbot_app, sender):
    app = conbot_app
    t = lossy_client(app, sender)
    admin, _ = setup_author(app, sender, chats=(CHAT_A, CHAT_B))
    cid = submit(app, admin, PLAIN)
    t.drop.append(("POST", "/v1/jobs"))
    await app.handoff.run_once()
    app.content.cancel(1001, cid)
    h = await drive(app, lambda: (x := handoff_of(app, cid)) and x.finalized and x)
    assert sender_jobs(sender)["total"] == 1 and sender_jobs(sender)["items"][0]["state"] == "cancelled"
    assert sender.sent() == [] and h.released_at is None


async def test_C03_immediate_publication_plus_target_revocation(conbot_app, sender):
    app = conbot_app
    t = lossy_client(app, sender)
    admin, dests = setup_author(app, sender, chats=(CHAT_A, CHAT_B))
    cid = submit(app, admin, PLAIN)
    t.before.append(("POST", "/v1/jobs", lambda: app.destinations.unassign(1001, dests[1], admin.id)))
    h = await drive(app, lambda: (x := handoff_of(app, cid)) and x.finalized and x)
    assert [s["chat_id"] for s in sender.sent()] == [CHAT_A]
    assert records_of(app, h.id)[CHAT_B][0] == "cancelled"


async def test_C04_content_admin_deactivation_during_handoff(conbot_app, sender):
    app = conbot_app
    t = lossy_client(app, sender)
    admin, _ = setup_author(app, sender, chats=(CHAT_A, CHAT_B))
    cid = submit(app, admin, PLAIN)
    t.before.append(("POST", "/v1/jobs", lambda: app.admins.set_status(1001, admin.id, "inactive")))
    h = await drive(app, lambda: (x := handoff_of(app, cid)) and x.finalized and x)
    assert sender.sent() == [] and set(v[0] for v in records_of(app, h.id).values()) == {"cancelled"}


async def test_C05_destination_deactivation_during_partial_delivery(conbot_app, sender):
    app = conbot_app
    admin, dests = setup_author(app, sender, chats=(CHAT_A, CHAT_B))
    sender.add_rule(chat_id=CHAT_B, action="slowmode", seconds=4)
    cid = submit(app, admin, PLAIN)
    await drive(app, lambda: records_of(app, handoff_of(app, cid).id)[CHAT_A][0] == "sent"
                and records_of(app, handoff_of(app, cid).id)[CHAT_B][0] == "retry_wait")
    app.destinations.set_status(1001, dests[1], "inactive")
    h = await drive(app, lambda: (x := handoff_of(app, cid)) and x.finalized and x)
    await asyncio.sleep(4.5)  # beyond the slow-mode window: nothing is sent to the revoked destination
    assert [s["chat_id"] for s in sender.sent()] == [CHAT_A]
    assert records_of(app, h.id)[CHAT_B][0] == "cancelled" and h.sender_state == "partial"


async def test_C06_restart_during_cancellation_reconciliation(conbot_app, sender):
    app = conbot_app
    t = lossy_client(app, sender)
    admin, _ = setup_author(app, sender, chats=(CHAT_A,))
    cid = submit(app, admin, PLAIN, due=datetime.now(timezone.utc) + timedelta(hours=1))
    await drive(app, lambda: handoff_of(app, cid).released_at is not None)
    app.content.cancel(1001, cid)
    t.drop.append(("POST", "/v1/jobs/"))
    await app.handoff.run_once()  # cancel committed at Sender, response lost
    assert handoff_of(app, cid).cancel_synced_at is None
    sender.stop()
    sender.start()  # Sender restart as well
    from conbot.services.handoff import HandoffWorker

    fresh = HandoffWorker(app.db, app.sender, app.settings.media_path, content_service=app.content)
    app.services["handoff"] = fresh
    h = await drive(app, lambda: (x := handoff_of(app, cid)) and x.finalized and x)
    assert h.cancel_synced_at is not None and sender.sent() == []
    assert records_of(app, h.id)[CHAT_A][0] == "cancelled"


async def test_C07_sender_outage_across_due_time_then_recovery(conbot_app, sender):
    app = conbot_app
    admin, _ = setup_author(app, sender, chats=(CHAT_A,))
    sender.stop()
    cid = submit(app, admin, PLAIN, due=datetime.now(timezone.utc) + timedelta(seconds=61))
    await app.handoff.run_once()
    h = handoff_of(app, cid)
    assert h.state == "pending" and h.last_error == "sender_unavailable" and h.request_json
    frozen = h.request_json
    sender.start()
    retry_now(app, cid)
    await drive(app, lambda: handoff_of(app, cid).released_at is not None)
    # simulate the clock passing the requested time during the outage (both sides see the past time)
    import sqlite3

    past = datetime.now(timezone.utc) - timedelta(minutes=10)
    db = sqlite3.connect(str(sender.root / "sender" / "sender.db"))
    db.execute("UPDATE jobs SET due_at = ?", (past.isoformat(),))
    db.execute("UPDATE job_targets SET next_attempt_at = ?", (past.isoformat(),))
    db.commit()
    db.close()
    from conbot.models import Handoff

    with app.db.tx() as s:
        s.get(Handoff, h.id).due_at = past
    h = await drive(app, lambda: (x := handoff_of(app, cid)) and x.finalized and x)
    assert len(sender.sent()) == 1 and app.content.get(cid).status == "approved"
    assert h.request_json == frozen  # never rebuilt / due_at never dropped
    rec = app.handoff.handoffs_for_content(cid)[0]["records"][0]
    assert rec["state"] == "sent" and rec["delay_seconds"] >= 600  # delayed delivery recorded, not dropped


async def test_C08_multiple_clients_targeting_slow_mode_destination(conbot_app, sender):
    app = conbot_app
    admin, _ = setup_author(app, sender, chats=(CHAT_A, CHAT_B))
    sender.add_rule(chat_id=CHAT_A, action="slowmode", seconds=3)
    cid = submit(app, admin, PLAIN)
    await drive(app, lambda: records_of(app, handoff_of(app, cid).id)[CHAT_B][0] == "sent")
    other = httpx.Client(trust_env=False, base_url=sender.url, headers={"Authorization": f"Bearer {OTHER_KEY}"})
    job = other.post("/v1/jobs", json={"payload": {"messages": [{"type": "text", "text": "o"}]},
                                       "targets": [CHAT_A, CHAT_B]}, headers={"Idempotency-Key": "o1"}).json()
    deadline = asyncio.get_running_loop().time() + 2
    while asyncio.get_running_loop().time() < deadline:
        view = other.get(f"/v1/jobs/{job['id']}").json()
        if {t["chat_id"]: t["state"] for t in view["targets"]}.get(CHAT_B) == "sent":
            break
        await asyncio.sleep(0.1)
    states = {t["chat_id"]: t["state"] for t in other.get(f"/v1/jobs/{job['id']}").json()["targets"]}
    assert states[CHAT_B] == "sent" and states[CHAT_A] in ("queued", "retry_wait")  # only A waits
    status = httpx.get(f"{sender.url}/v1/account/status", trust_env=False,
                       headers={"Authorization": f"Bearer {CONBOT_KEY}"}).json()
    assert status["flood_wait_until"] is None  # slow mode is not account-wide
    h = await drive(app, lambda: (x := handoff_of(app, cid)) and x.finalized and x, timeout=15)
    deadline = asyncio.get_running_loop().time() + 10
    while other.get(f"/v1/jobs/{job['id']}").json()["state"] != "sent":
        assert asyncio.get_running_loop().time() < deadline
        await asyncio.sleep(0.2)
    chats = [s["chat_id"] for s in sender.sent()]
    assert chats.count(CHAT_A) == 2 and chats.count(CHAT_B) == 2  # each client once per chat, no duplicates
    assert records_of(app, h.id)[CHAT_A][0] == "sent"


async def test_C09_premium_loss_before_custom_emoji_publication(conbot_app, sender):
    app = conbot_app
    admin, _ = setup_author(app, sender, chats=(CHAT_A,))
    cid = submit(app, admin, TEXT, due=datetime.now(timezone.utc) + timedelta(seconds=62))
    await drive(app, lambda: handoff_of(app, cid).released_at is not None)
    sender.set_account(premium=False)  # lost after the last periodic check
    import sqlite3

    db = sqlite3.connect(str(sender.root / "sender" / "sender.db"))
    db.execute("UPDATE job_targets SET next_attempt_at = ?", ((datetime.now(timezone.utc)).isoformat(),))
    db.commit()
    db.close()
    h = await drive(app, lambda: (x := handoff_of(app, cid)) and x.finalized and x)
    assert records_of(app, h.id)[CHAT_A] == ("failed", [], "premium_unavailable") and sender.sent() == []
    kinds = [k for _i, k, _c, _d in app.handoff.pending_alerts()]
    assert "target_failed" in kinds  # Main Admins are alerted; nothing stripped or substituted
