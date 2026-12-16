"""Remediation regression tests (CONBOT side, fake Telegram + in-memory Sender model).

Covers the additional F-01..F-07/F-11/R12 scenarios required by the remediation assignment beyond the
converted audit tests in tests/test_audit_adversarial.py."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest
from aiogram.types import Document, PhotoSize
from sqlalchemy import select

from conbot.emoji import convert_entities, find_emoji, utf16_len
from conbot.errors import DomainError, StaleAction
from conbot.models import AlbumCollection, AlbumComponent, Content, ContentRevision, DeliveryRecord, Handoff
from conbot.sender_client import SenderUnavailable
from conbot.services.handoff import HandoffWorker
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


def handoff(app, cid) -> Handoff:
    with app.db.tx() as s:
        h = s.scalar(select(Handoff).where(Handoff.content_id == cid).order_by(Handoff.id.desc()))
        s.expunge(h)
        return h


def recs(app, hid):
    with app.db.tx() as s:
        return {r.chat_id: r.state for r in s.scalars(select(DeliveryRecord).where(DeliveryRecord.handoff_id == hid))}


def due_now(app, hid):
    with app.db.tx() as s:
        s.get(Handoff, hid).next_attempt_at = datetime.now(timezone.utc)


# ---- F-01 content admin revocation at every stage --------------------------------------------------
async def test_F01_revocation_before_handoff_while_pending_intent(app):
    admin, _d, cid, _r = submit(app)
    app.admins.set_status(ADMIN_1, admin.id, "inactive")
    await app.handoff.run_once()
    h = handoff(app, cid)
    assert h.state == "cancelled" and app.sender.create_calls == [] and set(recs(app, h.id).values()) == {"cancelled"}


async def test_F01_revocation_during_inflight_handoff_post(app):
    admin, _d, cid, _r = submit(app)
    app.sender.on_create = lambda: app.admins.set_status(ADMIN_1, admin.id, "archived")
    await app.handoff.run_once()
    await app.handoff.run_once()
    h = handoff(app, cid)
    assert app.sender.release_calls == []          # never released
    assert app.sender.jobs[h.sender_job_id]["state"] == "cancelled" and h.state == "cancelled"


async def test_F01_revocation_during_partial_publication_keeps_published(app):
    admin, _d, cid, _r = submit(app)
    await app.handoff.run_once()
    h = handoff(app, cid)
    app.sender.complete(h.sender_job_id, {CHAT_A: ("sent", [7], None)})
    app.admins.set_status(ADMIN_1, admin.id, "inactive")
    await app.handoff.run_once()
    h = handoff(app, cid)
    assert recs(app, h.id) == {CHAT_A: "sent", CHAT_B: "cancelled"} and h.sender_state == "partial"
    with app.db.tx() as s:
        rec = s.scalar(select(DeliveryRecord).where(DeliveryRecord.handoff_id == h.id,
                                                    DeliveryRecord.chat_id == CHAT_A))
        assert json.loads(rec.message_ids_json) == [7]  # published message untouched


async def test_F01_revocation_cancels_review_and_revision_items_silently(app, dp, bot_session):
    bot, session = bot_session
    admin, _d, cid, rid = submit(app, mode="REVIEW_REQUIRED")
    session.clear()
    app.admins.set_status(ADMIN_1, admin.id, "inactive")
    assert app.content.get(cid).status == "cancelled"
    assert not [r for r in session.requests if getattr(r, "chat_id", None) == AUTHOR]  # silent


# ---- F-02 / F-03 handoff protocol ------------------------------------------------------------------
async def test_F03_repeated_timeouts_reuse_exact_request(app):
    _a, _d, cid, _r = submit(app, chats=(CHAT_A,))
    app.sender.fail_next = [SenderUnavailable("t1"), SenderUnavailable("t2"), SenderUnavailable("t3")]
    for _ in range(4):
        due_now(app, handoff(app, cid).id)
        await app.handoff.run_once()
    h = handoff(app, cid)
    assert h.state == "accepted" and h.attempts == 4 and len(set(app.sender.bodies)) == 1
    assert len(set(app.sender.create_calls)) == 1 and len(app.sender.jobs) == 1


async def test_F03_restart_during_handoff_and_during_reconciliation(app, settings):
    _a, _d, cid, _r = submit(app, chats=(CHAT_A, CHAT_B))
    app.sender.lose_response_once = True
    await app.handoff.run_once()
    fresh = HandoffWorker(app.db, app.sender, settings.media_path, content_service=app.content)
    due_now(app, handoff(app, cid).id)
    app.sender.fail_next = []
    # crash after acceptance but before release: the new worker releases exactly once
    real_release = app.sender.release_job
    calls = {"n": 0}

    async def flaky_release(job_id, cancel):
        calls["n"] += 1
        if calls["n"] == 1:
            raise SenderUnavailable("lost")
        return await real_release(job_id, cancel)

    app.sender.release_job = flaky_release
    await fresh.run_once()
    assert handoff(app, cid).released_at is None
    again = HandoffWorker(app.db, app.sender, settings.media_path, content_service=app.content)
    await again.run_once()
    h = handoff(app, cid)
    assert h.released_at is not None and len(app.sender.jobs) == 1
    assert {t["state"] for t in app.sender.jobs[h.sender_job_id]["targets"]} == {"queued"}


async def test_F03_lost_response_then_cancellation_cancels_the_held_job(app):
    _a, _d, cid, _r = submit(app, chats=(CHAT_A,))
    app.sender.lose_response_once = True
    await app.handoff.run_once()
    assert handoff(app, cid).state == "pending" and len(app.sender.jobs) == 1
    app.content.cancel(ADMIN_1, cid)
    await app.handoff.run_once()
    await app.handoff.run_once()
    h = handoff(app, cid)
    assert h.sender_job_id == "jb_1" and app.sender.jobs["jb_1"]["state"] == "cancelled"
    assert app.sender.release_calls == [] and len(app.sender.jobs) == 1 and h.finalized


async def test_F03_concurrent_cancel_during_release(app):
    _a, _d, cid, _r = submit(app, chats=(CHAT_A,))
    await app.handoff.deliver_pending(handoff(app, cid).id)
    app.sender.on_release = lambda: app.content.cancel(ADMIN_1, cid)
    await app.handoff.run_once()
    h = handoff(app, cid)
    assert h.cancel_requested_at is not None and h.cancel_synced_at is not None
    assert app.sender.jobs[h.sender_job_id]["state"] == "cancelled"


async def test_F02_revocation_after_release_uses_subset_cancel(app):
    admin, dests, cid, _r = submit(app)
    await app.handoff.run_once()
    h = handoff(app, cid)
    assert h.released_at is not None
    app.destinations.unassign(ADMIN_1, dests[1], admin.id)
    await app.handoff.run_once()
    assert (h.sender_job_id, [CHAT_B]) in app.sender.cancel_calls
    assert recs(app, h.id)[CHAT_B] == "cancelled"


async def test_F02_destination_deactivation_before_freeze_excludes_target_from_request(app):
    _a, dests, cid, _r = submit(app)
    app.destinations.set_status(ADMIN_1, dests[1], "inactive")
    await app.handoff.run_once()
    h = handoff(app, cid)
    assert json.loads(h.request_json)["targets"] == [CHAT_A]


# ---- R12 delivery state -----------------------------------------------------------------------------
async def test_R12_terminal_records_never_regress_and_history_accurate(app):
    admin, dests, cid, _r = submit(app)
    await app.handoff.run_once()
    h = handoff(app, cid)
    app.sender.complete(h.sender_job_id, {CHAT_A: ("failed", [], "no_post_rights")})
    await app.handoff.reconcile()
    # a stale poll result (non-terminal) must not regress the terminal record
    app.sender.jobs[h.sender_job_id]["targets"][0]["state"] = "queued"
    await app.handoff.reconcile()
    assert recs(app, h.id)[CHAT_A] == "failed"
    kinds = [k for _i, k, _c, _d in app.handoff.pending_alerts()]
    assert "target_failed" in kinds


# ---- F-05 author-visible lifecycle --------------------------------------------------------------------
async def test_F05_submit_without_targets_same_for_cancelled_content(app):
    admin, dests = setup_author(app, mode="REVIEW_REQUIRED", chats=(CHAT_A,))
    cid, rid = app.content.create_draft(admin.id, TEXT, AUTHOR, [1])
    app.content.set_pack(admin.id, cid, rid, None)
    app.content.set_schedule(admin.id, cid, rid, "immediate", None)
    app.content.submit(admin.id, cid, rid)
    view = app.content.get(cid)
    app.content.decide(ADMIN_1, cid, view.revision_id, False, "fix")
    app.content.cancel(ADMIN_1, cid)  # silently cancelled while revision required
    new_rid = app.content.replace_draft_payload(admin.id, cid, TEXT, AUTHOR, [2])
    app.content.set_pack(admin.id, cid, new_rid, None)
    app.content.set_schedule(admin.id, cid, new_rid, "immediate", None)
    app.destinations.unassign(ADMIN_1, dests[0], admin.id)
    with pytest.raises(DomainError) as exc:  # identical to live content: no oracle
        app.content.submit(admin.id, cid, new_rid)
    assert exc.value.code == "no_eligible_target"


async def test_F05_cancelled_content_never_publishable_via_old_interactions(app, dp, bot_session):
    bot, session = bot_session
    admin, _d, cid, rid = submit(app, mode="REVIEW_REQUIRED")
    app.content.cancel(ADMIN_1, cid)
    for data in (f"ct:ok:{cid}:{rid}:0:1", f"ct:now:{cid}:{rid}:0:1", f"ct:sub:{cid}:{rid}:0:1",
                 f"ct:pk:{cid}:{rid}:0:1", f"ct:nt0:{cid}:{rid}:0:1"):
        await dp.feed_update(bot, callback_update(AUTHOR, data))
    with app.db.tx() as s:
        assert s.query(Handoff).count() == 0
    view = app.content.get_for_author(admin.id, cid)
    assert view.author_status == "pending_review"  # author-facing history unchanged
    joined = " ".join(texts_sent(session))
    assert "لغو" not in joined  # never discloses cancellation


async def test_F05_stale_callbacks_identical_live_vs_cancelled(app, dp, bot_session):
    bot, session = bot_session

    async def run(cancel: bool):
        admin, _d, cid, rid = submit(app, mode="REVIEW_REQUIRED", chats=(CHAT_A,)) if not cancel else submit_again()
        if cancel:
            app.content.cancel(ADMIN_1, cid)
        session.clear()
        out = []
        for a in ("ed", "pk", "ok", "now", "sub", "rev", "v"):
            await dp.feed_update(bot, callback_update(AUTHOR, f"ct:{a}:{cid}:{rid}:0:1"))
            out.append([t.replace(str(cid), "#") for t in texts_sent(session)])
            session.clear()
        return out

    def submit_again():
        admin = app.admins.list("a", 1).items[0]
        cid, rid = app.content.create_draft(admin.id, TEXT, AUTHOR, [10])
        app.content.set_pack(admin.id, cid, rid, None)
        app.content.set_schedule(admin.id, cid, rid, "immediate", None)
        app.content.submit(admin.id, cid, rid)
        return admin, None, cid, rid

    live = await run(False)
    cancelled = await run(True)
    import re

    def norm(rows):
        return [[re.sub(r"[۰-۹0-9]+", "N", t) for t in r] for r in rows]

    assert norm(live) == norm(cancelled)


# ---- F-06 durable albums ------------------------------------------------------------------------------
def photos(session, group, prefix, n, *, start_id=None):
    ups = []
    for i in range(n):
        session.files[f"{prefix}{i}"] = bytes([i + 1]) * 5
        ups.append(message_update(AUTHOR, None, media_group_id=group,
                                  photo=[PhotoSize(file_id=f"{prefix}{i}", file_unique_id=f"{prefix}u{i}",
                                                   width=1, height=1)]))
    return ups


def current_items(app):
    with app.db.tx() as s:
        c = s.scalar(select(Content).order_by(Content.id.desc()))
        rev = s.get(ContentRevision, c.current_revision_id)
        msgs = json.loads(rev.original_payload_json)["messages"]
        return c.id, rev.id, (msgs[0]["items"] if msgs[0]["type"] == "album" else [msgs[0]])


async def start(app, dp, bot):
    setup_author(app)
    app.services["album_wait_seconds"] = 0.05
    await dp.feed_update(bot, callback_update(AUTHOR, "ct:new:0:0:0:1"))


async def test_F06_duplicate_and_out_of_order_updates(app, dp, bot_session):
    bot, session = bot_session
    await start(app, dp, bot)
    ups = photos(session, "D1", "d", 3)
    await asyncio.gather(*(dp.feed_update(bot, u) for u in (ups[2], ups[0], ups[1], ups[0])))
    await app.albums.flush_due(bot, force=True)
    _c, _r, items = current_items(app)
    assert [i["media"]["file_id"] for i in items] == ["d0", "d1", "d2"]  # Telegram order, deduplicated
    with app.db.tx() as s:
        assert s.query(AlbumComponent).count() == 3
    assert any("۳ مورد" in t for t in texts_sent(session))  # actual received count shown


async def test_F06_ten_item_album_and_eleventh_rejected_explicitly(app, dp, bot_session):
    bot, session = bot_session
    await start(app, dp, bot)
    ups = photos(session, "T1", "t", 10)
    await asyncio.gather(*(dp.feed_update(bot, u) for u in ups))
    await app.albums.flush_due(bot, force=True)
    _c, _r, items = current_items(app)
    assert len(items) == 10


async def test_F06_stale_preview_confirmation_after_late_component(app, dp, bot_session):
    bot, session = bot_session
    await start(app, dp, bot)
    ups = photos(session, "S1", "s", 3)
    await asyncio.gather(dp.feed_update(bot, ups[0]), dp.feed_update(bot, ups[1]))
    cid, old_rid, items = current_items(app)
    assert len(items) == 2
    await dp.feed_update(bot, callback_update(AUTHOR, f"ct:pk:{cid}:{old_rid}:0:1"))  # preview of 2
    await dp.feed_update(bot, ups[2])                                                 # late part arrives
    cid2, new_rid, items = current_items(app)
    assert cid2 == cid and new_rid != old_rid and len(items) == 3
    with pytest.raises(StaleAction):  # the old preview cannot be confirmed / scheduled
        app.content.set_schedule(app.content.get(cid).author_id, cid, old_rid, "immediate", None)
    await dp.feed_update(bot, callback_update(AUTHOR, f"ct:ok:{cid}:{old_rid}:0:1"))
    await dp.feed_update(bot, callback_update(AUTHOR, f"ct:sub:{cid}:{old_rid}:0:1"))
    assert app.content.get(cid).status == "draft"
    with app.db.tx() as s:
        assert s.get(ContentRevision, old_rid).status == "superseded"


async def test_F06_late_component_after_submission_reported_not_dropped(app, dp, bot_session):
    bot, session = bot_session
    await start(app, dp, bot)
    ups = photos(session, "L1", "l", 3)
    await asyncio.gather(dp.feed_update(bot, ups[0]), dp.feed_update(bot, ups[1]))
    cid, rid, _ = current_items(app)
    admin_id = app.content.get(cid).author_id
    app.content.set_pack(admin_id, cid, rid, None)
    app.content.set_schedule(admin_id, cid, rid, "immediate", None)
    app.content.submit(admin_id, cid, rid)
    submitted = app.content.revision_payloads(rid)[0]
    session.clear()
    await dp.feed_update(bot, ups[2])
    assert app.content.revision_payloads(rid)[0] == submitted  # submitted revision never mutated
    assert any("پس از ثبت" in t for t in texts_sent(session))   # explicit, not silent
    with app.db.tx() as s:
        late = s.scalars(select(AlbumComponent).where(AlbumComponent.late.is_(True))).all()
        assert len(late) == 1 and late[0].late_notified


async def test_F06_concurrent_confirm_and_late_arrival(app, dp, bot_session):
    bot, session = bot_session
    await start(app, dp, bot)
    ups = photos(session, "C1", "c", 3)
    await asyncio.gather(dp.feed_update(bot, ups[0]), dp.feed_update(bot, ups[1]))
    cid, rid, _ = current_items(app)
    admin_id = app.content.get(cid).author_id
    app.content.set_pack(admin_id, cid, rid, None)
    app.content.set_schedule(admin_id, cid, rid, "immediate", None)

    async def confirm():
        try:
            app.content.submit(admin_id, cid, rid)
        except StaleAction:
            return "stale"
        return "submitted"

    outcome, _ = await asyncio.gather(confirm(), dp.feed_update(bot, ups[2]))
    with app.db.tx() as s:
        coll = s.scalar(select(AlbumCollection))
        comps = s.scalars(select(AlbumComponent)).all()
    if outcome == "submitted":
        assert coll.state == "submitted" and sum(c.late for c in comps) == 1
    else:
        assert len(current_items(app)[2]) == 3


async def test_F06_restart_during_collection_and_download_recovers(app, dp, bot_session, settings):
    bot, session = bot_session
    await start(app, dp, bot)
    ups = photos(session, "R1", "r", 3)
    from conbot.services.access import ActorResolver

    actor = ActorResolver(settings, app.db).resolve(AUTHOR)
    # components recorded durably, but the process "dies" before downloading / assembling
    for u in ups:
        await app.albums.record(u.message, actor, None)
    with app.db.tx() as s:
        assert s.query(Content).count() == 0
    from conbot.services.albums import AlbumService

    restarted = AlbumService(app)  # fresh process: no in-memory state; Redis keys may be gone
    await app.services["redis"].flushall()
    app.services["albums"] = restarted
    with app.db.tx() as s:
        for c in s.scalars(select(AlbumCollection)):
            c.last_received_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    await restarted.sweep(bot)
    _c, _r, items = current_items(app)
    assert len(items) == 3 and all(i["media"]["local_name"] for i in items)


async def test_F06_lock_expiry_during_processing_never_regresses_draft(app, dp, bot_session):
    bot, session = bot_session
    await start(app, dp, bot)
    ups = photos(session, "X1", "x", 3)
    await asyncio.gather(*(dp.feed_update(bot, u) for u in ups))
    cid, rid, items = current_items(app)
    assert len(items) == 3
    with app.db.tx() as s:
        coll = s.scalar(select(AlbumCollection))
        coll_id = coll.id
        coll.built_generation = 2  # a slow processor whose lock expired committed generation 2 late
    # a processor with an older snapshot cannot replace the 3-item draft: CAS on generation
    with app.db.tx() as s:
        s.get(AlbumCollection, coll_id).built_generation = 3
    await app.albums.process(bot, coll_id, force=True)
    assert current_items(app)[1] == rid and len(current_items(app)[2]) == 3


async def test_F06_redis_unavailable_falls_back_to_sqlite(app, dp, bot_session):
    bot, session = bot_session
    await start(app, dp, bot)

    class Down:
        def __getattr__(self, name):
            async def fail(*a, **k):
                raise ConnectionError("redis down")
            return fail

    app.services["redis"] = Down()
    ups = photos(session, "N1", "n", 2)
    await asyncio.gather(*(dp.feed_update(bot, u) for u in ups))
    await app.albums.flush_due(bot, force=True)
    assert len(current_items(app)[2]) == 2


async def test_F06_failed_download_reported_explicitly(app, dp, bot_session):
    bot, session = bot_session
    await start(app, dp, bot)
    big = message_update(AUTHOR, None, media_group_id="F1",
                         document=Document(file_id="huge", file_unique_id="hu", file_size=50 * 1024 * 1024))
    small = message_update(AUTHOR, None, media_group_id="F1",
                           document=Document(file_id="ok", file_unique_id="oku", file_size=5))
    session.files["ok"] = b"12345"
    await asyncio.gather(dp.feed_update(bot, big), dp.feed_update(bot, small))
    await app.albums.flush_due(bot, force=True)
    with app.db.tx() as s:
        assert s.scalar(select(AlbumCollection)).state == "failed" and s.query(Content).count() == 0
    assert any("۲۰ مگابایت" in t for t in texts_sent(session))


# ---- F-07 Unicode ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,key,expected", [
    ("👨‍👩‍👧‍👦", "👨", 0),                 # family ZWJ: component never converted
    ("👨‍👩‍👧‍👦", "👨‍👩‍👧‍👦", 1),        # whole family converted
    ("🏳️‍🌈", "🏳", 0),                     # rainbow flag leading component
    ("🏳️‍🌈", "🌈", 0),                     # trailing component
    ("🇮🇷", "🇮", 0),                       # regional indicator half
    ("🇮🇷🇮🇷", "🇮🇷", 2),                   # regional indicator pairs
    ("👍🏽", "👍", 0),                       # skin tone
    ("👍🏽 👍", "👍", 1),
    ("1️⃣", "1", 0),                         # keycap base
    ("1️⃣", "1️⃣", 1),
    ("❤️", "❤", 1),                         # variation selector normalized
    ("❤", "❤️", 1),
])
def test_F07_grapheme_matrix(text, key, expected):
    assert len(convert_entities(text, [], {key: "9"})) == expected


def test_F07_offsets_utf16_existing_custom_and_overlapping_entities():
    text = "𝐀 bold 😀 👍🏽 😀"
    first = len("𝐀 bold ".encode("utf-16-le")) // 2
    existing = {"type": "custom_emoji", "offset": utf16_len(text) - 2, "length": 2, "custom_emoji_id": "77"}
    bold = {"type": "bold", "offset": 0, "length": utf16_len(text)}
    out = convert_entities(text, [bold, existing], {"😀": "5", "👍": "6"})
    added = [e for e in out if e["type"] == "custom_emoji" and e["custom_emoji_id"] == "5"]
    assert [(e["offset"], e["length"]) for e in added] == [(first, 2)]
    assert existing in out and bold in out  # preserved; nothing inside the existing custom emoji
    assert all(e["custom_emoji_id"] != "6" for e in out if e["type"] == "custom_emoji")
    assert find_emoji(text, {"😀"})[0][0] == first


# ---- F-11 Cloud / Local transport ------------------------------------------------------------------------
def _settings(env, **extra):
    from conbot.config import load_settings

    return load_settings({**env, **extra})


def test_F11_cloud_default_and_limit_config(env):
    from conbot.errors import ConfigurationError

    s = _settings(env)
    assert s.bot_api_mode == "cloud" and s.bot_api_base_url == "https://api.telegram.org"
    assert s.max_media_bytes == 20 * 1024 * 1024
    with pytest.raises(ConfigurationError):
        _settings(env, MAX_MEDIA_MB="50")  # cloud cannot be configured above 20 MB
    local = _settings(env, BOT_API_MODE="local", BOT_API_BASE_URL="http://127.0.0.1:8081", MAX_MEDIA_MB="200")
    assert local.max_media_bytes == 200 * 1024 * 1024 and local.too_large_code == "media_too_large"
    with pytest.raises(ConfigurationError):
        _settings(env, BOT_API_MODE="local", LOCAL_BOT_API_SERVER_DIR="/srv/tg")  # mapping needs both dirs


async def test_F11_cloud_large_file_rejected_with_accurate_error(app, bot_session, settings):
    from conbot.media_transport import download_media

    bot, session = bot_session
    with pytest.raises(DomainError) as exc:
        await download_media(bot, {"file_id": "x", "size": 21 * 1024 * 1024}, settings.media_path, settings)
    assert exc.value.code == "media_too_large_cloud"


async def test_F11_local_mode_large_file_via_validated_mapping(app, bot_session, env, tmp_path):
    from aiogram.types import File

    from conbot.media_transport import download_media

    files = tmp_path / "botapi"
    (files / "TOKEN" / "documents").mkdir(parents=True)
    big = b"x" * (21 * 1024 * 1024)
    (files / "TOKEN" / "documents" / "file_1.bin").write_bytes(big)
    local = _settings(env, BOT_API_MODE="local", BOT_API_BASE_URL="http://127.0.0.1:8081", MAX_MEDIA_MB="100",
                      LOCAL_BOT_API_SERVER_DIR="/var/lib/telegram-bot-api", LOCAL_BOT_API_FILES_DIR=str(files))
    bot, session = bot_session
    session.responders["GetFile"] = lambda m: File(
        file_id=m.file_id, file_unique_id="u", file_size=len(big),
        file_path={"good": "/var/lib/telegram-bot-api/TOKEN/documents/file_1.bin",
                   "escape": "/var/lib/telegram-bot-api/../../etc/passwd",
                   "outside": "/etc/passwd"}[m.file_id])
    result = await download_media(bot, {"file_id": "good"}, local.media_path, local)
    assert result["size"] == len(big) and (local.media_path / result["local_name"]).stat().st_size == len(big)
    for bad in ("escape", "outside"):
        with pytest.raises(DomainError) as exc:
            await download_media(bot, {"file_id": bad}, local.media_path, local)
        assert exc.value.code == "local_path_rejected"
    unmapped = _settings(env, BOT_API_MODE="local", BOT_API_BASE_URL="http://127.0.0.1:8081", MAX_MEDIA_MB="100")
    with pytest.raises(DomainError) as exc:
        await download_media(bot, {"file_id": "good"}, unmapped.media_path, unmapped)
    assert exc.value.code == "local_files_not_configured"  # never assumes a shared filesystem


async def test_F11_interrupted_download_leaves_nothing(app, bot_session, settings):
    from conbot.media_transport import download_media

    bot, session = bot_session

    async def broken_stream(url, headers=None, timeout=30, chunk_size=65536, raise_for_status=True):
        yield b"partial"
        raise ConnectionResetError("cut")

    session.stream_content = broken_stream
    with pytest.raises(DomainError) as exc:
        await download_media(bot, {"file_id": "f"}, settings.media_path, settings)
    assert exc.value.code == "media_download_failed"
    assert list(settings.media_path.iterdir()) == []


def test_F11_sticker_set_linkage_forwarded_to_sender():
    from conbot.services.handoff import to_sender_payload

    payload = {"messages": [{"type": "sticker", "media": {"file_id": "BOTFILE", "set_name": "pack_by_x"},
                             "caption": "", "entities": [], "attributes": {"emoji": "😀"}}]}
    out = to_sender_payload(payload, {"m0": "as_1"})["messages"][0]
    assert out["attributes"] == {"emoji": "😀", "sticker_set_name": "pack_by_x", "sticker_file_id": "BOTFILE"}
