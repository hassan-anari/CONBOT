"""Acceptance scenarios across two independent processes (A09, A10, A11, A12, A13, A08 restart)."""
from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select

from integration_tests.conftest import CONBOT_KEY, OTHER_KEY

CHAT_A = -1001000000001
CHAT_B = -1001000000002
AUTHOR = 2001


def setup_author(app, sender, chats=(CHAT_A, CHAT_B), mode="FAST_FORWARD"):
    from conbot.services.destinations import Inspection

    admin = app.admins.register(1001, AUTHOR, "نویسنده")
    app.admins.set_mode(1001, admin.id, mode)
    dests = []
    for chat in chats:
        sender.add_chat(chat)
        d = app.destinations.register(1001, Inspection(chat, f"chat {chat}", "channel", None, True, True, True, True))
        app.destinations.assign(1001, d.id, admin.id)
        dests.append(d.id)
    return admin, dests


def submit(app, admin, payload, due=None):
    cid, rid = app.content.create_draft(admin.id, payload, AUTHOR, [1])
    app.content.set_pack(admin.id, cid, rid, None)
    app.content.set_schedule(admin.id, cid, rid, "scheduled" if due else "immediate", due)
    app.content.submit(admin.id, cid, rid)
    return cid


def handoff_of(app, cid):
    from conbot.models import Handoff

    with app.db.tx() as s:
        h = s.scalar(select(Handoff).where(Handoff.content_id == cid).order_by(Handoff.id.desc()))
        s.expunge(h)
        return h


def records_of(app, hid):
    from conbot.models import DeliveryRecord

    with app.db.tx() as s:
        rows = s.scalars(select(DeliveryRecord).where(DeliveryRecord.handoff_id == hid)).all()
        return {r.chat_id: (r.state, json.loads(r.message_ids_json), r.error_code) for r in rows}


async def drive(app, until, timeout=20.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        await app.handoff.run_once()
        await app.handoff.reconcile()
        result = until()
        if result:
            return result
        await asyncio.sleep(0.15)
    raise AssertionError("integration condition not reached")


TEXT = {"messages": [{"type": "text", "text": "سلام 😀 *", "entities": [
    {"type": "custom_emoji", "offset": 5, "length": 2, "custom_emoji_id": "5368324170671202286"},
    {"type": "bold", "offset": 0, "length": 4}], "link_preview": False}]}


async def test_end_to_end_media_delivery_without_shared_filesystem(conbot_app, sender, tmp_path):
    app = conbot_app
    admin, _ = setup_author(app, sender)
    media_dir = app.settings.media_path
    media_dir.mkdir(parents=True, exist_ok=True)
    blobs = []
    for i in range(3):
        data = bytes([i + 1]) * (1000 + i)
        (media_dir / f"m{i}.bin").write_bytes(data)
        blobs.append({"file_id": f"f{i}", "file_unique_id": f"u{i}", "size": len(data), "mime_type": "image/jpeg",
                      "file_name": None, "local_name": f"m{i}.bin", "sha256": hashlib.sha256(data).hexdigest()})
    payload = {"messages": [{"type": "album", "items": [
        {"type": "photo", "media": blobs[0], "caption": "آلبوم 😀", "entities": [{"type": "italic", "offset": 0, "length": 5}],
         "attributes": {}},
        {"type": "video", "media": blobs[1], "caption": "", "entities": [], "attributes": {"duration": 2}},
        {"type": "photo", "media": blobs[2], "caption": "", "entities": [], "attributes": {}}]}]}
    cid = submit(app, admin, payload)
    h = await drive(app, lambda: (x := handoff_of(app, cid)) and x.finalized and x)
    recs = records_of(app, h.id)
    assert {k: v[0] for k, v in recs.items()} == {CHAT_A: "sent", CHAT_B: "sent"}
    assert all(len(v[1]) == 3 for v in recs.values())  # every album member id tracked
    sent = sender.sent()
    assert len(sent) == 2 and [i["size"] for i in sent[0]["items"]] == [1000, 1001, 1002]
    assert sent[0]["items"][0]["text"] == "آلبوم 😀"
    # services never share storage: Sender spool is under its own root, CONBOT media under its own
    spool = tmp_path / "sender" / "spool"
    assert spool.exists() and not str(spool).startswith(str(media_dir))


async def test_exact_text_entities_reach_telegram_transport(conbot_app, sender):
    app = conbot_app
    admin, _ = setup_author(app, sender, chats=(CHAT_A,))
    cid = submit(app, admin, TEXT)
    await drive(app, lambda: handoff_of(app, cid).finalized)
    sent = sender.sent()[0]
    assert sent["text"] == TEXT["messages"][0]["text"]
    assert sorted(sent["entities"], key=lambda e: e["offset"]) == sorted(TEXT["messages"][0]["entities"],
                                                                        key=lambda e: e["offset"])


async def test_two_clients_isolated_and_idempotency_over_http(conbot_app, sender):
    body = {"payload": {"messages": [{"type": "text", "text": "x"}]}, "targets": [CHAT_A]}
    sender.add_chat(CHAT_A)
    a = httpx.Client(trust_env=False, base_url=sender.url, headers={"Authorization": f"Bearer {CONBOT_KEY}"})
    b = httpx.Client(trust_env=False, base_url=sender.url, headers={"Authorization": f"Bearer {OTHER_KEY}"})
    first = a.post("/v1/jobs", json=body, headers={"Idempotency-Key": "same"})
    replay = a.post("/v1/jobs", json=body, headers={"Idempotency-Key": "same"})
    assert first.status_code == 201 and replay.status_code == 200 and first.json()["id"] == replay.json()["id"]
    conflict = a.post("/v1/jobs", json={**body, "targets": [CHAT_B]}, headers={"Idempotency-Key": "same"})
    assert conflict.status_code == 409
    assert b.get(f"/v1/jobs/{first.json()['id']}").status_code == 404
    assert b.get("/v1/jobs").json()["total"] == 0
    asset = a.post("/v1/assets", files={"file": ("x", b"abc")}).json()
    stolen = b.post("/v1/jobs", json={"payload": {"messages": [{"type": "photo", "asset_id": asset["id"]}]},
                                      "targets": [CHAT_A]}, headers={"Idempotency-Key": "k"})
    assert stolen.status_code == 422 and stolen.json()["error"]["code"] == "asset_not_found"


async def test_crash_after_send_is_never_resent(conbot_app, sender):
    app = conbot_app
    admin, _ = setup_author(app, sender)
    sender.add_rule(chat_id=CHAT_A, action="crash_after_send")
    cid = submit(app, admin, TEXT)
    await app.handoff.run_once()
    assert sender.wait_exit() == 17  # sender died after Telegram "accepted" the message
    sender.start()
    h = await drive(app, lambda: (x := handoff_of(app, cid)) and x.finalized and x)
    recs = records_of(app, h.id)
    assert recs[CHAT_A][0] == "delivery_unknown" and recs[CHAT_A][2] == "interrupted_after_dispatch"
    assert recs[CHAT_B][0] == "sent"
    assert [s["chat_id"] for s in sender.sent()].count(CHAT_A) == 1  # no blind resend


async def test_flood_wait_and_partial_delivery(conbot_app, sender):
    app = conbot_app
    admin, _ = setup_author(app, sender)
    sender.add_rule(chat_id=CHAT_A, action="flood", seconds=1)
    sender.add_rule(chat_id=CHAT_B, action="permanent", code="no_post_rights")
    cid = submit(app, admin, TEXT)
    h = await drive(app, lambda: (x := handoff_of(app, cid)) and x.finalized and x)
    recs = records_of(app, h.id)
    assert recs[CHAT_A][0] == "sent" and recs[CHAT_B] == ("failed", [], "no_post_rights")
    assert h.sender_state == "partial"
    job = httpx.get(f"{sender.url}/v1/jobs/{h.sender_job_id}", trust_env=False, headers={"Authorization": f"Bearer {CONBOT_KEY}"}).json()
    flood = next(t for t in job["targets"] if t["chat_id"] == CHAT_A)
    assert flood["attempt_log"][0]["outcome"] == "flood_wait" and flood["attempts"] == 2


async def test_restart_across_due_time_delivers_once(conbot_app, sender):
    app = conbot_app
    admin, _ = setup_author(app, sender, chats=(CHAT_A,))
    due = datetime.now(timezone.utc) + timedelta(seconds=63)
    cid = submit(app, admin, TEXT, due=due)
    await drive(app, lambda: handoff_of(app, cid).state == "accepted")
    sender.stop()
    # pretend the scheduled time passed while the Sender was down
    import sqlite3

    db = sqlite3.connect(str(sender.root / "sender" / "sender.db"))
    past = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat(timespec="microseconds")
    db.execute("UPDATE job_targets SET next_attempt_at = ?", (past,))
    db.commit()
    db.close()
    sender.start()
    await drive(app, lambda: handoff_of(app, cid).finalized)
    assert len(sender.sent()) == 1


async def test_silent_cancel_of_scheduled_job_and_revocation_subset(conbot_app, sender):
    app = conbot_app
    admin, dests = setup_author(app, sender)
    due = datetime.now(timezone.utc) + timedelta(hours=2)
    c1 = submit(app, admin, TEXT, due=due)
    c2 = submit(app, admin, TEXT, due=due)
    await drive(app, lambda: handoff_of(app, c1).state == handoff_of(app, c2).state == "accepted")
    app.content.cancel(1002, c1)
    app.destinations.unassign(1001, dests[1], admin.id)  # revoke CHAT_B for this author
    h1 = await drive(app, lambda: (x := handoff_of(app, c1)) and x.finalized and x)
    assert set(v[0] for v in records_of(app, h1.id).values()) == {"cancelled"}
    h2 = await drive(app, lambda: (x := handoff_of(app, c2)) and records_of(app, x.id)[CHAT_B][0] == "cancelled" and x)
    assert records_of(app, h2.id)[CHAT_A][0] == "scheduled"
    assert sender.sent() == []


async def test_sender_outage_then_recovery(conbot_app, sender):
    app = conbot_app
    admin, _ = setup_author(app, sender, chats=(CHAT_A,))
    sender.stop()
    cid = submit(app, admin, TEXT)
    await app.handoff.run_once()
    assert handoff_of(app, cid).state == "pending" and handoff_of(app, cid).last_error == "sender_unavailable"
    sender.start()
    from conbot.models import Handoff

    with app.db.tx() as s:
        s.get(Handoff, handoff_of(app, cid).id).next_attempt_at = datetime.now(timezone.utc)
    await drive(app, lambda: handoff_of(app, cid).finalized)
    assert len(sender.sent()) == 1


async def test_premium_loss_never_downgrades(conbot_app, sender):
    app = conbot_app
    admin, _ = setup_author(app, sender, chats=(CHAT_A,))
    sender.set_account(premium=False)
    await asyncio.sleep(0.7)  # account monitor interval
    cid = submit(app, admin, TEXT)
    h = await drive(app, lambda: (x := handoff_of(app, cid)) and x.finalized and x)
    assert records_of(app, h.id)[CHAT_A] == ("failed", [], "premium_unavailable") and sender.sent() == []


async def test_wrong_account_session_fails_safely(sender):
    sender.set_account(user_id=1)
    await asyncio.sleep(0.7)
    status = httpx.get(f"{sender.url}/v1/account/status?refresh=true", trust_env=False,
                       headers={"Authorization": f"Bearer {CONBOT_KEY}"}).json()
    assert status["ready"] is False and status["error"] == "wrong_account"
    health = httpx.get(f"{sender.url}/health", trust_env=False).json()
    assert "777000111" not in json.dumps(health)
