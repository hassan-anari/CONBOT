"""P1 closure over real HTTP against the separate Sender process (fake MTProto transport).

A destination unassigned after CONBOT's release authorization read but before Sender applies the release
must never be published to: CONBOT reconciles the release response and subset-cancels the target."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import httpx

from integration_tests.conftest import CONBOT_KEY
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


def sender_job(sender, job_id):
    with httpx.Client(base_url=sender.url, trust_env=False) as c:
        return c.get(f"/v1/jobs/{job_id}", headers={"Authorization": f"Bearer {CONBOT_KEY}"}).json()


def target_states(sender, job_id):
    return {t["chat_id"]: t["state"] for t in sender_job(sender, job_id)["targets"]}


def revoke_inside_release_window(app, dests, admin):
    real = app.handoff.sender.release_job

    async def barrier(job_id, cancel):
        # authorization transaction committed; release request not yet sent
        app.destinations.unassign(1001, dests[1], admin.id)
        app.handoff.sender.release_job = real
        return await real(job_id, cancel)

    app.handoff.sender.release_job = barrier


async def test_scheduled_unassign_during_release_never_published(conbot_app, sender):
    from conbot.models import Handoff

    app = conbot_app
    admin, dests = setup_author(app, sender)
    cid = submit(app, admin, TEXT, due=datetime.now(timezone.utc) + timedelta(hours=1))
    with app.db.tx() as s:  # bring the (not yet frozen) scheduled time close to keep the test short
        s.get(Handoff, handoff_of(app, cid).id).due_at = datetime.now(timezone.utc) + timedelta(seconds=3)
    await app.handoff.deliver_pending(handoff_of(app, cid).id)
    job_id = handoff_of(app, cid).sender_job_id
    assert set(target_states(sender, job_id).values()) == {"held"}
    revoke_inside_release_window(app, dests, admin)
    await app.handoff.run_once()
    assert target_states(sender, job_id) == {CHAT_A: "scheduled", CHAT_B: "cancelled"}
    await drive(app, lambda: records_of(app, handoff_of(app, cid).id)[CHAT_A][0] == "sent")
    await asyncio.sleep(1.0)
    assert [e["chat_id"] for e in sender.sent()] == [CHAT_A]
    assert target_states(sender, job_id) == {CHAT_A: "sent", CHAT_B: "cancelled"}
    assert records_of(app, handoff_of(app, cid).id)[CHAT_B] == ("cancelled", [], "revoked")


async def test_immediate_unassign_during_release_claimed_target_never_dispatched(conbot_app, sender):
    app = conbot_app
    admin, dests = setup_author(app, sender)
    # Sender's worker claims B and stalls before its send request: the subset cancel lands in that window
    sender.add_rule(chat_id=CHAT_B, phase="prepare", action="hang", seconds=2)
    cid = submit(app, admin, TEXT)
    await app.handoff.deliver_pending(handoff_of(app, cid).id)
    job_id = handoff_of(app, cid).sender_job_id
    revoke_inside_release_window(app, dests, admin)
    await app.handoff.run_once()
    await drive(app, lambda: target_states(sender, job_id) == {CHAT_A: "sent", CHAT_B: "cancelled"})
    await asyncio.sleep(0.5)
    assert [e["chat_id"] for e in sender.sent()] == [CHAT_A]
    h = handoff_of(app, cid)
    assert records_of(app, h.id)[CHAT_B][0] == "cancelled" and h.revoked_pending_json == "[]"
