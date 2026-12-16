from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from conbot.models import DeliveryRecord, Handoff
from conbot.sender_client import SenderApiError, SenderUnavailable
from conbot.services.handoff import HandoffWorker
from tests.conftest import ADMIN_1, AUTHOR
from tests.helpers import CHAT_A, CHAT_B, register_pack, setup_author
from tests.tg import callback_datas, callback_update, last_markup, texts_sent


def approve_text(app, *, mode="FAST_FORWARD", chats=(CHAT_A, CHAT_B), due=None, payload=None, pack=None):
    admin, dests = setup_author(app, mode=mode, chats=chats)
    payload = payload or {"messages": [{"type": "text", "text": "سلام 😀", "entities": [], "link_preview": False}]}
    cid, rid = app.content.create_draft(admin.id, payload, AUTHOR, [10])
    app.content.set_pack(admin.id, cid, rid, pack)
    app.content.set_schedule(admin.id, cid, rid, "scheduled" if due else "immediate", due)
    app.content.submit(admin.id, cid, rid)
    return admin, dests, cid, rid


def handoff(app, cid) -> Handoff:
    with app.db.tx() as s:
        h = s.scalar(select(Handoff).where(Handoff.content_id == cid).order_by(Handoff.id.desc()))
        s.expunge(h)
        return h


def records(app, hid) -> dict[int, DeliveryRecord]:
    with app.db.tx() as s:
        rows = s.scalars(select(DeliveryRecord).where(DeliveryRecord.handoff_id == hid)).all()
        for r in rows:
            s.expunge(r)
        return {r.chat_id: r for r in rows}


async def test_fast_forward_handoff_creates_job_with_exact_payload(app):
    pack = register_pack(app)
    _admin, _d, cid, rid = approve_text(app, pack=pack.id)
    h = handoff(app, cid)
    assert h.state == "pending" and sorted(t["chat_id"] for t in json.loads(h.targets_json)) == sorted([CHAT_A, CHAT_B])
    await app.handoff.run_once()
    h = handoff(app, cid)
    assert h.state == "accepted" and h.sender_job_id == "jb_1"
    body = app.sender.jobs["jb_1"]["body"]
    assert body["targets"] == [CHAT_A, CHAT_B] and "due_at" not in body
    assert body["payload"]["messages"][0]["entities"] == [
        {"type": "custom_emoji", "offset": 5, "length": 2, "custom_emoji_id": "101"}]
    assert body["correlation_id"].startswith(f"content-{cid}-rev-{rid}")
    assert {r.state for r in records(app, h.id).values()} == {"queued"}


async def test_scheduled_handoff_sends_due_at_and_media_bytes(app, settings):
    settings.media_path.mkdir(parents=True, exist_ok=True)
    (settings.media_path / "f1.bin").write_bytes(b"IMAGE")
    import hashlib

    media = {"file_id": "x", "file_unique_id": "u", "size": 5, "mime_type": "image/jpeg", "file_name": None,
             "local_name": "f1.bin", "sha256": hashlib.sha256(b"IMAGE").hexdigest()}
    payload = {"messages": [{"type": "album", "items": [
        {"type": "photo", "media": media, "caption": "a", "entities": [], "attributes": {}},
        {"type": "photo", "media": media, "caption": "", "entities": [], "attributes": {"has_spoiler": True}}]}]}
    due = datetime.now(timezone.utc) + timedelta(days=1)
    _a, _d, cid, _r = approve_text(app, due=due, payload=payload, chats=(CHAT_A,))
    await app.handoff.run_once()
    body = app.sender.jobs["jb_1"]["body"]
    assert datetime.fromisoformat(body["due_at"]) == due.replace(microsecond=due.microsecond)
    items = body["payload"]["messages"][0]["items"]
    assert [i["asset_id"] for i in items] == ["as_1", "as_2"] and items[1]["attributes"] == {"has_spoiler": True}
    assert "media" not in items[0]  # local paths/file ids never cross the API
    assert all(a["size"] == 5 for a in app.sender.assets.values())


async def test_sender_outage_retries_with_same_idempotency_key(app):
    _a, _d, cid, _r = approve_text(app)
    app.sender.fail_next = [SenderUnavailable("down")]
    await app.handoff.run_once()
    h = handoff(app, cid)
    assert h.state == "pending" and h.last_error == "sender_unavailable"
    with app.db.tx() as s:
        s.get(Handoff, h.id).next_attempt_at = datetime.now(timezone.utc)
    await app.handoff.run_once()
    assert handoff(app, cid).state == "accepted"
    assert len(set(app.sender.create_calls)) == 1 and len(app.sender.create_calls) == 2


async def test_restart_after_lost_response_does_not_duplicate_job(app, settings):
    _a, _d, cid, _r = approve_text(app)
    app.sender.lose_response_once = True
    await app.handoff.run_once()
    assert handoff(app, cid).state == "pending" and len(app.sender.jobs) == 1
    # "restart": a brand new worker over the same database
    fresh = HandoffWorker(app.db, app.sender, settings.media_path, content_service=app.content)
    with app.db.tx() as s:
        s.get(Handoff, handoff(app, cid).id).next_attempt_at = datetime.now(timezone.utc)
    await fresh.run_once()
    assert handoff(app, cid).state == "accepted" and len(app.sender.jobs) == 1


async def test_silent_cancel_before_handoff_never_reaches_sender(app):
    _a, _d, cid, _r = approve_text(app)
    assert app.content.cancel(ADMIN_1, cid)
    await app.handoff.run_once()
    assert handoff(app, cid).state == "cancelled" and app.sender.create_calls == []


async def test_cancel_after_handoff_propagates_and_records(app):
    _a, _d, cid, _r = approve_text(app)
    await app.handoff.run_once()
    app.sender.complete("jb_1", {CHAT_A: ("sent", [55], None)})
    app.content.cancel(ADMIN_1, cid)
    await app.handoff.run_once()
    assert app.sender.cancel_calls == [("jb_1", None)]
    h = handoff(app, cid)
    recs = records(app, h.id)
    assert recs[CHAT_A].state == "sent" and json.loads(recs[CHAT_A].message_ids_json) == [55]
    assert recs[CHAT_B].state == "cancelled" and h.finalized and h.sender_state == "partial"


async def test_cancel_racing_in_flight_post_is_still_propagated(app):
    _a, _d, cid, _r = approve_text(app)
    app.sender.on_create = lambda: app.content.cancel(ADMIN_1, cid)
    await app.handoff.run_once()
    await app.handoff.sync_cancellations()
    h = handoff(app, cid)
    assert h.sender_job_id == "jb_1" and h.state == "cancelled"
    assert app.sender.cancel_calls and app.sender.jobs["jb_1"]["state"] == "cancelled"


async def test_revocation_before_and_after_handoff(app):
    admin, dests, cid, _r = approve_text(app, mode="REVIEW_REQUIRED")
    # revoked while pending review: excluded from the handoff snapshot
    app.destinations.unassign(ADMIN_1, dests[1], admin.id)
    view = app.content.get(cid)
    app.content.decide(ADMIN_1, cid, view.revision_id, True)
    h = handoff(app, cid)
    assert [t["chat_id"] for t in json.loads(h.targets_json)] == [CHAT_A]
    # new assignment after submission never expands the job
    app.destinations.assign(ADMIN_1, dests[1], admin.id)
    await app.handoff.run_once()
    assert app.sender.jobs["jb_1"]["body"]["targets"] == [CHAT_A]
    # revocation after handoff: subset cancel of the unsent target
    app.destinations.set_status(ADMIN_1, dests[0], "inactive")
    await app.handoff.run_once()
    assert app.sender.cancel_calls == [("jb_1", [CHAT_A])]
    assert records(app, h.id)[CHAT_A].state == "cancelled"


async def test_reconcile_partial_delivery_and_album_ids(app):
    _a, _d, cid, _r = approve_text(app)
    await app.handoff.run_once()
    app.sender.complete("jb_1", {CHAT_A: ("sent", [10, 11, 12], None), CHAT_B: ("failed", [], "no_post_rights")})
    await app.handoff.reconcile()
    h = handoff(app, cid)
    recs = records(app, h.id)
    assert json.loads(recs[CHAT_A].message_ids_json) == [10, 11, 12] and recs[CHAT_A].sent_at is not None
    assert recs[CHAT_B].state == "failed" and recs[CHAT_B].error_code == "no_post_rights"
    assert h.sender_state == "partial" and h.finalized


async def test_no_handoff_expiry_late_delivery_keeps_original_schedule(app):
    """F-04: Sender unreachable until long after the due time -> still approved, delivered late."""
    due = datetime.now(timezone.utc) + timedelta(minutes=10)
    _a, _d, cid, _r = approve_text(app, due=due)
    app.sender.fail_next = [SenderUnavailable("down")] * 3
    for _ in range(3):
        with app.db.tx() as s:
            s.get(Handoff, handoff(app, cid).id).next_attempt_at = datetime.now(timezone.utc)
        await app.handoff.run_once()
    with app.db.tx() as s:
        h = s.get(Handoff, handoff(app, cid).id)
        h.next_attempt_at = datetime.now(timezone.utc)
    await app.handoff.run_once()
    h = handoff(app, cid)
    assert h.state == "accepted" and app.content.get(cid).status == "approved"
    assert len(set(app.sender.bodies)) == 1 and len(app.sender.jobs) == 1
    assert json.loads(h.request_json)["due_at"] == app.sender.jobs["jb_1"]["body"]["due_at"]


async def test_validation_rejection_fails_and_alerts(app):
    _a, _d, cid, _r = approve_text(app)
    app.sender.fail_next = [SenderApiError(422, "validation_error", "")]
    await app.handoff.run_once()
    assert handoff(app, cid).state == "failed"
    assert [(k, c) for _i, k, c, _d in app.handoff.pending_alerts()] == [("handoff_failed", cid)]
    assert set(r.state for r in records(app, handoff(app, cid).id).values()) == {"failed"}


async def test_jobs_ui_outcomes_and_silent_cancel(app, dp, bot_session):
    bot, session = bot_session
    _a, _d, cid, _r = approve_text(app, chats=(CHAT_A,))
    await app.handoff.run_once()
    await dp.feed_update(bot, callback_update(ADMIN_1, "jb:cur:0:1:c"))
    assert f"jb:v:{cid}:1:c" in callback_datas(last_markup(session))
    app.sender.complete("jb_1", {CHAT_A: ("sent", [77], None)})
    await app.handoff.reconcile()
    await dp.feed_update(bot, callback_update(ADMIN_1, "jb:his:0:1:c"))
    assert f"jb:v:{cid}:1:h" in callback_datas(last_markup(session))
    await dp.feed_update(bot, callback_update(ADMIN_1, f"jb:v:{cid}:1:h"))
    detail = texts_sent(session)[-1]
    assert "ارسال شد" in detail and "<code>77</code>" in detail
    assert f"jb:cx:{cid}:1:c" not in callback_datas(last_markup(session))  # finished: nothing to cancel


async def test_jobs_cancel_flow_and_author_privacy(app, dp, bot_session):
    bot, session = bot_session
    _a, _d, cid, _r = approve_text(app, chats=(CHAT_A,), due=datetime.now(timezone.utc) + timedelta(days=1))
    await app.handoff.run_once()
    await dp.feed_update(bot, callback_update(ADMIN_2 := 1002, f"jb:v:{cid}:1:c"))
    assert f"jb:cx:{cid}:1:c" in callback_datas(last_markup(session))
    await dp.feed_update(bot, callback_update(ADMIN_2, f"jb:cxy:{cid}:1:c"))
    await app.handoff.run_once()
    assert app.sender.jobs["jb_1"]["state"] == "cancelled"
    assert not [r for r in session.requests if getattr(r, "chat_id", None) == AUTHOR]
    # content admins cannot reach job views
    session.clear()
    await dp.feed_update(bot, callback_update(AUTHOR, f"jb:v:{cid}:1:c"))
    assert session.calls("EditMessageText") == []
    assert app.content.get_for_author(app.content.get(cid).author_id, cid).author_status == "approved"


async def test_archive_preserves_delivery_history(app):
    _a, dests, cid, _r = approve_text(app, chats=(CHAT_A,))
    await app.handoff.run_once()
    app.sender.complete("jb_1", {CHAT_A: ("sent", [5], None)})
    await app.handoff.reconcile()
    app.destinations.set_status(ADMIN_1, dests[0], "archived")
    history = app.handoff.handoffs_for_content(cid)
    assert history[0]["records"][0]["label"].startswith("کانال") and history[0]["records"][0]["message_ids"] == [5]
    view = app.content.get(cid)
    original, final = app.content.revision_payloads(view.revision_id)
    assert original == final  # no conversion selected: final equals original
