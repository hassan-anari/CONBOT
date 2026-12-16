"""Regression tests converted from the independent audit patch (conbot-audit-tests-44e1248-2ff4c2fa794e).

Each test keeps the audit's scenario (same setup and adversarial steps) but asserts the CORRECTED
behavior instead of reproducing the defect. Simulated Telegram/Sender only."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest
from aiogram.types import PhotoSize
from sqlalchemy import select

from conbot.emoji import convert_entities
from conbot.errors import StaleAction
from conbot.models import AdminAlert, Content, ContentRevision, DeliveryRecord, Handoff
from tests.conftest import ADMIN_1, AUTHOR
from tests.helpers import CHAT_A, CHAT_B, setup_author
from tests.tg import callback_update, message_update, texts_sent

TEXT = {"messages": [{"type": "text", "text": "hello", "entities": [], "link_preview": False}]}


def submit(app, *, mode="FAST_FORWARD", chats=(CHAT_A, CHAT_B), due=None):
    admin, dests = setup_author(app, mode=mode, chats=chats)
    cid, rid = app.content.create_draft(admin.id, TEXT, AUTHOR, [10])
    app.content.set_pack(admin.id, cid, rid, None)
    app.content.set_schedule(admin.id, cid, rid, "scheduled" if due else "immediate", due)
    app.content.submit(admin.id, cid, rid)
    return admin, dests, cid, rid


def handoffs(app, cid):
    with app.db.tx() as s:
        rows = s.scalars(select(Handoff).where(Handoff.content_id == cid).order_by(Handoff.id)).all()
        for r in rows:
            s.expunge(r)
        return rows


def recs(app, hid):
    with app.db.tx() as s:
        return {r.chat_id: r.state for r in s.scalars(select(DeliveryRecord).where(DeliveryRecord.handoff_id == hid))}


def force_due(app, hid, when):
    with app.db.tx() as s:
        h = s.get(Handoff, hid)
        h.next_attempt_at = datetime.now(timezone.utc)
        h.due_at = when


def alerts(app):
    with app.db.tx() as s:
        return [(a.kind, a.content_id) for a in s.scalars(select(AdminAlert).order_by(AdminAlert.id))]


# F-01 -------------------------------------------------------------------------------------------
async def test_F01_deactivating_author_stops_approved_unsent_job(app):
    admin, _d, cid, _r = submit(app, due=datetime.now(timezone.utc) + timedelta(days=2))
    await app.handoff.run_once()
    assert handoffs(app, cid)[0].state == "accepted"
    app.admins.set_status(ADMIN_1, admin.id, "inactive")
    await app.handoff.run_once()
    await app.handoff.reconcile()
    h = handoffs(app, cid)[0]
    assert app.sender.cancel_calls == [(h.sender_job_id, None)]
    assert app.sender.jobs[h.sender_job_id]["state"] == "cancelled"
    assert set(recs(app, h.id).values()) == {"cancelled"} and h.finalized
    with app.db.tx() as s:
        c = s.get(Content, cid)
        assert c.status == "cancelled" and c.cancelled_by == ADMIN_1 and c.cancelled_at is not None
        assert c.cancel_reason == "author_inactive"
    # reactivation never restores the cancelled publication
    app.admins.set_status(ADMIN_1, admin.id, "active")
    await app.handoff.run_once()
    assert app.content.get(cid).status == "cancelled" and len(app.sender.jobs) == 1


async def test_F01b_archiving_author_stops_approved_unsent_job(app):
    admin, _d, cid, _r = submit(app, due=datetime.now(timezone.utc) + timedelta(days=2))
    await app.handoff.run_once()
    app.admins.set_status(ADMIN_1, admin.id, "archived")
    await app.handoff.run_once()
    h = handoffs(app, cid)[0]
    assert app.sender.cancel_calls == [(h.sender_job_id, None)]
    with app.db.tx() as s:
        assert s.get(Content, cid).cancel_reason == "author_archived"


async def test_F01c_deactivation_before_and_after_approval_is_consistent(app):
    admin, _d, cid, rid = submit(app, mode="REVIEW_REQUIRED", due=datetime.now(timezone.utc) + timedelta(days=2))
    app.admins.set_status(ADMIN_1, admin.id, "inactive")
    # pending review content is cancelled by the deactivation itself; a later approval is stale
    assert app.content.get(cid).status == "cancelled"
    with pytest.raises(StaleAction):
        app.content.decide(ADMIN_1, cid, rid, True)
    assert handoffs(app, cid) == []


# F-02 -------------------------------------------------------------------------------------------
async def test_F02_revocation_during_inflight_post_never_reaches_revoked_target(app):
    admin, dests, cid, _r = submit(app)
    app.sender.on_create = lambda: app.destinations.unassign(ADMIN_1, dests[1], admin.id)
    await app.handoff.run_once()
    h = handoffs(app, cid)[0]
    job = app.sender.jobs[h.sender_job_id]
    assert job["body"]["hold"] is True                # accepted held: not dispatchable before release
    assert app.sender.release_calls == [(h.sender_job_id, [CHAT_B])]  # revoked target cancelled atomically
    states = {t["chat_id"]: t["state"] for t in job["targets"]}
    assert states == {CHAT_A: "queued", CHAT_B: "cancelled"}
    app.sender.complete(h.sender_job_id, {CHAT_A: ("sent", [1], None)})
    await app.handoff.reconcile()
    assert recs(app, h.id) == {CHAT_A: "sent", CHAT_B: "cancelled"}


async def test_F02b_revocation_after_acceptance_before_release_is_applied_at_release(app):
    admin, dests, cid, _r = submit(app)
    app.sender.fail_next = []
    real_release = app.sender.release_job

    async def release_after_revoke(job_id, cancel):
        return await real_release(job_id, cancel)

    await app.handoff.deliver_pending(handoffs(app, cid)[0].id)  # accepted, not yet released
    app.destinations.set_status(ADMIN_1, dests[0], "inactive")
    app.sender.release_job = release_after_revoke
    await app.handoff.run_once()
    h = handoffs(app, cid)[0]
    assert app.sender.release_calls == [(h.sender_job_id, [CHAT_A])]
    assert recs(app, h.id)[CHAT_A] == "cancelled"


# F-03 -------------------------------------------------------------------------------------------
async def test_F03_ambiguous_post_then_due_crossing_recovers_same_job_no_duplicate(app):
    admin, _d, cid, _r = submit(app, chats=(CHAT_A,), due=datetime.now(timezone.utc) + timedelta(minutes=10))
    app.sender.lose_response_once = True             # Sender durably accepted job 1; response lost
    await app.handoff.run_once()
    h1 = handoffs(app, cid)[0]
    assert h1.state == "pending" and len(app.sender.jobs) == 1 and h1.first_post_at is not None
    force_due(app, h1.id, h1.due_at)
    with app.db.tx() as s:  # Sender outage spanned the due time: only the clock moves
        s.get(Handoff, h1.id).next_attempt_at = datetime.now(timezone.utc)
    original_due = h1.due_at
    await app.handoff.run_once()
    h = handoffs(app, cid)[0]
    assert h.state == "accepted" and h.sender_job_id == "jb_1" and len(app.sender.jobs) == 1
    assert len(set(app.sender.bodies)) == 1          # identical bytes on every attempt
    assert json.loads(h.request_json)["due_at"] and h.due_at == original_due
    app.content.cancel(ADMIN_1, cid)
    await app.handoff.run_once()
    assert ("jb_1", None) in app.sender.cancel_calls  # the one job stays controllable


async def test_F03b_conflict_is_reconcile_required_not_failure_and_stays_cancellable(app):
    admin, _d, cid, _r = submit(app, chats=(CHAT_A,), due=datetime.now(timezone.utc) + timedelta(minutes=10))
    app.sender.lose_response_once = True
    await app.handoff.run_once()
    h = handoffs(app, cid)[0]
    # simulate a body divergence at Sender for this key (e.g. foreign reuse of the key)
    app.sender.jobs["jb_1"]["_canonical"] = "different"
    with app.db.tx() as s:
        s.get(Handoff, h.id).next_attempt_at = datetime.now(timezone.utc)
    await app.handoff.run_once()
    h = handoffs(app, cid)[0]
    assert h.state == "reconcile" and h.last_error == "idempotency_conflict" and h.sender_job_id == "jb_1"
    assert ("reconcile_required", cid) in alerts(app)
    assert app.jobs.cancellable(cid)
    app.content.cancel(ADMIN_1, cid)
    await app.handoff.run_once()
    assert app.sender.cancel_calls == [("jb_1", None)] and app.sender.jobs["jb_1"]["state"] == "cancelled"


# F-04 -------------------------------------------------------------------------------------------
async def test_F04_outage_across_due_time_keeps_approval_and_original_time(app):
    admin, _d, cid, _r = submit(app, mode="REVIEW_REQUIRED", chats=(CHAT_A,),
                                due=datetime.now(timezone.utc) + timedelta(minutes=10))
    rid = app.content.get(cid).revision_id
    from conbot.sender_client import SenderUnavailable

    app.content.decide(ADMIN_1, cid, rid, True)
    app.sender.fail_next = [SenderUnavailable("down")]
    await app.handoff.run_once()
    h = handoffs(app, cid)[0]
    frozen_due = json.loads(h.request_json)["due_at"]          # frozen before the first (failed) POST
    force_due(app, h.id, datetime.now(timezone.utc) - timedelta(minutes=3))  # the outage spans the due time
    await app.handoff.run_once()
    h = handoffs(app, cid)[0]
    assert app.content.get(cid).status == "approved"        # no expiry, no author re-choice
    assert h.state == "accepted" and json.loads(h.request_json)["due_at"] == frozen_due  # never dropped/changed
    assert app.sender.jobs[h.sender_job_id]["body"]["due_at"] == frozen_due
    with pytest.raises(StaleAction):
        app.content.choose_new_time(admin.id, cid, "immediate", None)
    app.sender.complete(h.sender_job_id, {CHAT_A: ("sent", [9], None)})
    await app.handoff.reconcile()
    rec = app.handoff.handoffs_for_content(cid)[0]["records"][0]
    assert rec["sent_at"] is not None and rec["delay_seconds"] is not None


# F-05 -------------------------------------------------------------------------------------------
async def test_F05_stale_edit_on_pending_content_identical_with_or_without_cancellation(app):
    admin, _d, cid, rid = submit(app, mode="REVIEW_REQUIRED")
    with pytest.raises(StaleAction):
        app.content.replace_draft_payload(admin.id, cid, TEXT, AUTHOR, [11])
    app.content.cancel(ADMIN_1, cid)
    with pytest.raises(StaleAction):  # same response: no cancellation oracle
        app.content.replace_draft_payload(admin.id, cid, TEXT, AUTHOR, [11])


async def test_F05b_stale_preview_edit_button_same_neutral_answer(app, dp, bot_session):
    bot, session = bot_session
    admin, _d, cid, rid = submit(app, mode="REVIEW_REQUIRED")

    async def interact():
        session.clear()
        await dp.feed_update(bot, callback_update(AUTHOR, f"ct:ed:{cid}:{rid}:0:1"))
        await dp.feed_update(bot, message_update(AUTHOR, "edited"))
        return texts_sent(session)

    live = await interact()
    app.content.cancel(ADMIN_1, cid)
    cancelled = await interact()
    assert live == cancelled
    with app.db.tx() as s:
        n = s.query(ContentRevision).filter(ContentRevision.content_id == cid).count()
    assert n == 1   # nothing accepted on cancelled content


# F-06 -------------------------------------------------------------------------------------------
def _photo_updates(session, group, prefix, n):
    ups = []
    for i in range(n):
        session.files[f"{prefix}{i}"] = bytes([i + 1]) * 5
        ups.append(message_update(AUTHOR, None, media_group_id=group,
                                  photo=[PhotoSize(file_id=f"{prefix}{i}", file_unique_id=f"{prefix}u{i}",
                                                   width=1, height=1)]))
    return ups


async def _settle(app, bot):
    await app.albums.flush_due(bot, force=True)


async def test_F06_late_album_part_is_never_silently_dropped(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app)
    app.services["album_wait_seconds"] = 0.05
    await dp.feed_update(bot, callback_update(AUTHOR, "ct:new:0:0:0:1"))
    ups = _photo_updates(session, "G1", "a", 3)

    async def late():
        await asyncio.sleep(0.3)
        await dp.feed_update(bot, ups[2])

    await asyncio.gather(dp.feed_update(bot, ups[0]), dp.feed_update(bot, ups[1]), late())
    await _settle(app, bot)
    with app.db.tx() as s:
        c = s.scalar(select(Content).order_by(Content.id.desc()))
        rev = s.get(ContentRevision, c.current_revision_id)
        items = json.loads(rev.original_payload_json)["messages"][0]["items"]
    assert len(items) == 3   # the late part extended the unsubmitted draft (preview regenerated)


async def test_F06b_slow_ingest_never_splits_album_into_two_drafts(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app)
    app.services["album_wait_seconds"] = 0.05
    import conbot.services.albums as albums_module

    real = albums_module.download_media

    async def slow_download(*a, **k):
        await asyncio.sleep(0.4)  # large file download
        return await real(*a, **k)

    albums_module.download_media = slow_download
    try:
        await dp.feed_update(bot, callback_update(AUTHOR, "ct:new:0:0:0:1"))
        ups = _photo_updates(session, "G2", "b", 3)

        async def late():
            await asyncio.sleep(0.15)
            await dp.feed_update(bot, ups[2])

        await asyncio.gather(dp.feed_update(bot, ups[0]), dp.feed_update(bot, ups[1]), late())
        await _settle(app, bot)
    finally:
        albums_module.download_media = real
    with app.db.tx() as s:
        assert s.query(Content).count() == 1
        c = s.scalar(select(Content))
        items = json.loads(s.get(ContentRevision, c.current_revision_id).original_payload_json)["messages"]
    assert items[0]["type"] == "album" and len(items[0]["items"]) == 3


# F-07 -------------------------------------------------------------------------------------------
def test_F07_component_inside_zwj_flag_is_never_converted():
    text = "\U0001F3F3\ufe0f\u200d\U0001F308"  # rainbow flag
    assert convert_entities(text, [], {"\U0001F308": "555"}) == []


def test_F07_control_leading_component_not_converted():
    assert convert_entities("\U0001F468\u200d\U0001F469", [], {"\U0001F468": "1"}) == []


# R12 (audit label "F08"): cancelled handoffs never leave delivery records pending -------------------
async def test_R12_cancel_detected_in_deliver_pending_closes_records(app):
    _a, _d, cid, _r = submit(app)
    with app.db.tx() as s:
        s.get(Content, cid).status = "cancelled"   # e.g. cancel committed by another path
    await app.handoff.run_once()
    h = handoffs(app, cid)[0]
    assert h.state == "cancelled" and set(recs(app, h.id).values()) == {"cancelled"}
    assert app.sender.create_calls == []
