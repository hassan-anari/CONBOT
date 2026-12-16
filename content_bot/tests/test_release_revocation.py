"""P1 closure (CONBOT side): revocation committed between the release authorization read and Sender's
release commit must never be lost.

Deterministic barrier: the stateful Sender model's ``on_release`` hook runs after CONBOT's authorization
transaction committed and before the model applies the release, i.e. inside the former defect window."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from conbot.models import AuditLog
from conbot.sender_client import SenderUnavailable
from conbot.services.handoff import HandoffWorker
from tests.conftest import ADMIN_1
from tests.helpers import CHAT_A, CHAT_B
from tests.test_remediation import handoff, recs, submit


def sender_states(app, h):
    return {t["chat_id"]: t["state"] for t in app.sender.jobs[h.sender_job_id]["targets"]}


def later():
    return datetime.now(timezone.utc) + timedelta(days=2)


async def accept_only(app, cid):
    await app.handoff.deliver_pending(handoff(app, cid).id)
    h = handoff(app, cid)
    assert h.state == "accepted" and h.released_at is None
    assert set(sender_states(app, h).values()) == {"held"}
    return h


def no_sent_after_cancel_audit(app):
    with app.db.tx() as s:
        return s.scalar(select(AuditLog.id).where(AuditLog.action == "delivery.sent_after_local_cancel")) is None


async def test_scheduled_unassign_during_release_is_cancelled_at_sender(app):
    admin, dests, cid, _ = submit(app, due=later())
    await accept_only(app, cid)
    app.sender.on_release = lambda: app.destinations.unassign(ADMIN_1, dests[1], admin.id)
    await app.handoff.run_once()  # release + subset cancel in the SAME iteration
    h = handoff(app, cid)
    assert app.sender.release_calls[-1][1] == []               # B was authorized at the read...
    assert (h.sender_job_id, [CHAT_B]) in app.sender.cancel_calls  # ...and cancelled right after release
    assert sender_states(app, h) == {CHAT_A: "scheduled", CHAT_B: "cancelled"}
    assert recs(app, h.id) == {CHAT_A: "scheduled", CHAT_B: "cancelled"}
    assert json.loads(h.revoked_pending_json) == [] and not h.finalized
    app.sender.complete(h.sender_job_id, {CHAT_A: ("sent", [5], None)})
    await app.handoff.reconcile()
    h = handoff(app, cid)
    assert recs(app, h.id) == {CHAT_A: "sent", CHAT_B: "cancelled"} and h.finalized
    assert no_sent_after_cancel_audit(app)


async def test_scheduled_destination_deactivation_during_release_is_cancelled_at_sender(app):
    admin, dests, cid, _ = submit(app, due=later())
    await accept_only(app, cid)
    app.sender.on_release = lambda: app.destinations.set_status(ADMIN_1, dests[1], "inactive")
    await app.handoff.run_once()
    h = handoff(app, cid)
    assert sender_states(app, h) == {CHAT_A: "scheduled", CHAT_B: "cancelled"}
    assert recs(app, h.id)[CHAT_B] == "cancelled" and json.loads(h.revoked_pending_json) == []


async def test_immediate_unassign_during_release_cancelled_before_any_further_poll(app):
    admin, dests, cid, _ = submit(app)
    await accept_only(app, cid)
    app.sender.on_release = lambda: app.destinations.unassign(ADMIN_1, dests[1], admin.id)
    await app.handoff.run_once()
    h = handoff(app, cid)
    # queued by the release, subset-cancelled within the same loop iteration (no poll interval in between)
    assert sender_states(app, h) == {CHAT_A: "queued", CHAT_B: "cancelled"}
    assert (h.sender_job_id, [CHAT_B]) in app.sender.cancel_calls


async def test_content_admin_deactivation_during_release_full_cancel(app):
    admin, _dests, cid, _ = submit(app, due=later())
    await accept_only(app, cid)
    app.sender.on_release = lambda: app.admins.set_status(ADMIN_1, admin.id, "inactive")
    await app.handoff.run_once()
    h = handoff(app, cid)
    assert app.content.get(cid).status == "cancelled"
    assert h.cancel_requested_at is not None and h.cancel_synced_at is not None and h.state == "cancelled"
    assert (h.sender_job_id, None) in app.sender.cancel_calls
    assert set(sender_states(app, h).values()) == {"cancelled"}
    assert set(recs(app, h.id).values()) == {"cancelled"} and h.finalized
    app.admins.set_status(ADMIN_1, admin.id, "active")       # reactivation restores nothing
    await app.handoff.run_once()
    assert set(sender_states(app, handoff(app, cid)).values()) == {"cancelled"}


async def test_lost_release_response_then_revocation(app):
    admin, dests, cid, _ = submit(app, due=later())
    await accept_only(app, cid)
    real = app.sender.release_job

    async def lost(job_id, cancel):
        await real(job_id, cancel)
        raise SenderUnavailable("response lost")

    app.sender.release_job = lost
    await app.handoff.run_once()
    app.sender.release_job = real
    assert handoff(app, cid).released_at is None
    app.destinations.unassign(ADMIN_1, dests[1], admin.id)
    await app.handoff.run_once()
    h = handoff(app, cid)
    assert app.sender.release_calls[-1][1] == [CHAT_B]         # retried release carries the revocation
    assert sender_states(app, h) == {CHAT_A: "scheduled", CHAT_B: "cancelled"} and h.released_at is not None


async def test_revocation_after_completed_release(app):
    admin, dests, cid, _ = submit(app, due=later())
    await app.handoff.run_once()
    assert handoff(app, cid).released_at is not None
    app.destinations.unassign(ADMIN_1, dests[1], admin.id)
    await app.handoff.run_once()
    h = handoff(app, cid)
    assert sender_states(app, h) == {CHAT_A: "scheduled", CHAT_B: "cancelled"}
    assert json.loads(h.revoked_pending_json) == []


async def test_sender_unavailable_during_propagation_then_restart_recovers(app, settings):
    admin, dests, cid, _ = submit(app, due=later())
    await accept_only(app, cid)
    real_cancel = app.sender.cancel_job

    async def down(*_a, **_k):
        raise SenderUnavailable("down")

    app.sender.cancel_job = down
    app.sender.on_release = lambda: app.destinations.unassign(ADMIN_1, dests[1], admin.id)
    await app.handoff.run_once()
    await app.handoff.run_once()
    h = handoff(app, cid)
    # durably pending, honestly not completed: Sender still holds B as scheduled
    assert json.loads(h.revoked_pending_json) == [CHAT_B] and not h.finalized
    assert recs(app, h.id)[CHAT_B] == "cancelled" and sender_states(app, h)[CHAT_B] == "scheduled"
    # process restart while the cancellation is pending, Sender back
    app.sender.cancel_job = real_cancel
    fresh = HandoffWorker(app.db, app.sender, settings.media_path, content_service=app.content)
    await fresh.run_once()
    h = handoff(app, cid)
    assert sender_states(app, h)[CHAT_B] == "cancelled" and json.loads(h.revoked_pending_json) == []


async def test_full_cancel_of_held_job_across_restart_never_releases(app, settings):
    _a, _d, cid, _ = submit(app)
    await accept_only(app, cid)
    app.content.cancel(ADMIN_1, cid)
    fresh = HandoffWorker(app.db, app.sender, settings.media_path, content_service=app.content)
    await fresh.run_once()
    await fresh.run_once()
    h = handoff(app, cid)
    assert app.sender.release_calls == [] and set(sender_states(app, h).values()) == {"cancelled"} and h.finalized


async def test_repeated_release_and_cancel_converge(app):
    admin, dests, cid, _ = submit(app, due=later())
    await app.handoff.run_once()
    h = handoff(app, cid)
    first = await app.sender.release_job(h.sender_job_id, [])
    assert first["released"] == []                               # already released: no re-release
    app.destinations.unassign(ADMIN_1, dests[1], admin.id)
    await app.handoff.run_once()
    again = await app.sender.cancel_job(h.sender_job_id, [CHAT_B])
    assert again["cancelled"] == [CHAT_B]
    await app.handoff.run_once()
    assert sender_states(app, handoff(app, cid)) == {CHAT_A: "scheduled", CHAT_B: "cancelled"}
