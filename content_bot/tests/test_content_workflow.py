from __future__ import annotations

import asyncio
import json
import threading
from datetime import datetime, timedelta, timezone

import pytest
from aiogram.types import Location, MessageEntity, PhotoSize
from sqlalchemy import select

from conbot.errors import StaleAction
from conbot.jalali import TEHRAN, gregorian_to_jalali
from conbot.models import AuditLog, Content, ContentRevision
from tests.conftest import ADMIN_1, ADMIN_2, AUTHOR
from tests.helpers import CHAT_A, CHAT_B, register_pack, setup_author
from tests.tg import callback_datas, callback_update, last_markup, message_update, texts_sent

TEXT = "سلام 😀 دنیا ❤️ 👋🏽"


def _content(app) -> Content:
    with app.db.tx() as s:
        row = s.scalar(select(Content).order_by(Content.id.desc()))
        s.expunge(row)
        return row


def _rev(app, rid) -> ContentRevision:
    with app.db.tx() as s:
        row = s.get(ContentRevision, rid)
        s.expunge(row)
        return row


async def compose_text(dp, bot, session, text=TEXT, entities=None, uid=AUTHOR):
    await dp.feed_update(bot, callback_update(uid, "ct:new:0:0:0:1"))
    await dp.feed_update(bot, message_update(uid, text, entities=entities))


def _cb(session, prefix):
    return next(d for d in callback_datas(last_markup(session)) if d.startswith(prefix))


async def test_fast_forward_text_flow_with_conversion_and_exact_preview(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app, mode="FAST_FORWARD", chats=(CHAT_A, CHAT_B))
    pack = register_pack(app)
    bold = MessageEntity(type="bold", offset=0, length=4)
    await compose_text(dp, bot, session, entities=[bold])
    choose = texts_sent(session)[-1]
    assert '<tg-emoji emoji-id="101">😀</tg-emoji>' in choose  # actual samples
    c = _content(app)
    assert c.mode == "FAST_FORWARD" and c.status == "draft"
    await dp.feed_update(bot, callback_update(AUTHOR, f"ct:pk:{c.id}:{c.current_revision_id}:{pack.id}:1"))
    preview = [r for r in session.calls("SendMessage") if r.text == TEXT][-1]
    assert preview.parse_mode is None
    rev = _rev(app, c.current_revision_id)
    final = json.loads(rev.final_payload_json)["messages"][0]
    sent_entities = [e.model_dump(exclude_none=True) for e in preview.entities]
    assert sent_entities == final["entities"]  # preview == publication payload
    customs = [e for e in final["entities"] if e["type"] == "custom_emoji"]
    assert [e["custom_emoji_id"] for e in customs] == ["101", "102"]  # 👋🏽 unmatched & preserved
    assert json.loads(rev.original_payload_json)["messages"][0]["entities"] == [
        {"type": "bold", "offset": 0, "length": 4}]
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:ok")))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:now")))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:sub")))
    c = _content(app)
    assert c.status == "approved"
    rev = _rev(app, c.current_revision_id)
    assert {t["chat_id"] for t in json.loads(rev.target_snapshot_json)} == {CHAT_A, CHAT_B}
    assert texts_sent(session)[-1].endswith("محتوای شما ثبت شد.")  # neutral ack (now with a UI icon)
    # nothing about destinations reached the author
    assert all(str(CHAT_A) not in t and "کانال" not in t for t in texts_sent(session))
    with pytest.raises(StaleAction):
        app.content.set_pack(c.author_id, c.id, rev.id, None)  # immutable after submission


async def _submit_for_review(app, dp, bot, session, *, schedule_due=None):
    await compose_text(dp, bot, session)
    c = _content(app)
    await dp.feed_update(bot, callback_update(AUTHOR, f"ct:pk:{c.id}:{c.current_revision_id}:0:1"))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:ok")))
    if schedule_due is None:
        await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:now")))
    else:
        await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:sch")))
        local = schedule_due.astimezone(TEHRAN)
        jy, jm, jd = gregorian_to_jalali(local.year, local.month, local.day)
        await dp.feed_update(bot, message_update(AUTHOR, f"{jy}/{jm}/{jd}"))
        await dp.feed_update(bot, message_update(AUTHOR, f"{local.hour:02d}:{local.minute:02d}"))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:sub")))
    return _content(app)


async def test_review_cards_to_all_admins_and_first_decision_wins(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app)
    c = await _submit_for_review(app, dp, bot, session)
    assert c.status == "pending_review"
    cards = [r for r in session.calls("SendMessage") if "بازبینی محتوا" in (r.text or "")]
    assert sorted(r.chat_id for r in cards) == sorted([ADMIN_1, ADMIN_2])
    assert all("ارسال فوری" not in r.text and str(CHAT_A) not in r.text for r in cards)
    assert "\u2066<code>2001</code>\u2069" in cards[0].text
    # the exact revision copy precedes each card
    assert len([r for r in session.calls("SendMessage") if r.text == TEXT]) >= 3
    ok = f"rv:ok:{c.id}:{c.current_revision_id}"
    await dp.feed_update(bot, callback_update(ADMIN_1, ok))
    await dp.feed_update(bot, callback_update(ADMIN_2, ok))
    answers = [a.text for a in session.calls("AnswerCallbackQuery")]
    assert answers[-2:] == ["تأیید شد.", "این مورد قبلاً رسیدگی شده است."]
    assert _content(app).status == "approved"
    with app.db.tx() as s:
        assert [a.action for a in s.scalars(select(AuditLog).where(AuditLog.action.like("review.%")))] == ["review.approve"]


def test_concurrent_decisions_exactly_one_wins(app):
    admin, _ = setup_author(app)
    payload = {"messages": [{"type": "text", "text": "x", "entities": [], "link_preview": False}]}
    cid, rid = app.content.create_draft(admin.id, payload, AUTHOR, [1])
    app.content.set_pack(admin.id, cid, rid, None)
    app.content.set_schedule(admin.id, cid, rid, "immediate", None)
    app.content.submit(admin.id, cid, rid)
    results: list[str] = []
    barrier = threading.Barrier(4)

    def worker(admin_id, approve):
        barrier.wait()
        try:
            app.content.decide(admin_id, cid, rid, approve, None if approve else "دلیل")
            results.append("won")
        except StaleAction:
            results.append("stale")

    threads = [threading.Thread(target=worker, args=(a, ap)) for a, ap in
               ((ADMIN_1, True), (ADMIN_2, True), (ADMIN_1, False), (ADMIN_2, False))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["stale", "stale", "stale", "won"]


async def test_reject_requires_reason_then_revision_cycle_and_stale_old_card(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app)
    c = await _submit_for_review(app, dp, bot, session)
    rev1 = c.current_revision_id
    await dp.feed_update(bot, callback_update(ADMIN_2, f"rv:no:{c.id}:{rev1}"))
    await dp.feed_update(bot, message_update(ADMIN_2, "   "))
    assert _content(app).status == "pending_review"
    assert any("الزامی" in t for t in texts_sent(session))
    await dp.feed_update(bot, message_update(ADMIN_2, "عنوان را اصلاح کنید"))
    assert _content(app).status == "revision_required"
    note = [r for r in session.calls("SendMessage") if r.chat_id == AUTHOR and "نیاز به اصلاح" in (r.text or "")][-1]
    assert "عنوان را اصلاح کنید" in note.text
    revise = next(d for d in callback_datas(note.reply_markup) if d.startswith("ct:rev"))
    await dp.feed_update(bot, callback_update(AUTHOR, revise))
    await dp.feed_update(bot, message_update(AUTHOR, "نسخه دوم 😀"))
    c2 = _content(app)
    assert c2.current_revision_id != rev1 and _rev(app, c2.current_revision_id).number == 2
    await dp.feed_update(bot, callback_update(AUTHOR, f"ct:pk:{c2.id}:{c2.current_revision_id}:0:1"))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:ok")))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:now")))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:sub")))
    assert _content(app).status == "pending_review"
    # stale approval of revision 1 cannot approve
    await dp.feed_update(bot, callback_update(ADMIN_1, f"rv:ok:{c.id}:{rev1}"))
    assert _content(app).status == "pending_review"
    assert session.calls("AnswerCallbackQuery")[-1].text == "این مورد قبلاً رسیدگی شده است."
    await dp.feed_update(bot, callback_update(ADMIN_1, f"rv:ok:{c.id}:{c2.current_revision_id}"))
    assert _content(app).status == "approved"
    assert _rev(app, rev1).reject_reason == "عنوان را اصلاح کنید" and _rev(app, rev1).decided_by == ADMIN_2


async def test_mode_snapshot_frozen_at_draft_creation(app, dp, bot_session):
    bot, session = bot_session
    admin, _ = setup_author(app)
    await compose_text(dp, bot, session)
    app.admins.set_mode(ADMIN_1, admin.id, "FAST_FORWARD")
    c = _content(app)
    await dp.feed_update(bot, callback_update(AUTHOR, f"ct:pk:{c.id}:{c.current_revision_id}:0:1"))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:ok")))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:now")))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:sub")))
    assert _content(app).status == "pending_review"  # still REVIEW_REQUIRED for this content


async def test_scheduled_jalali_input_and_late_approval_requires_new_choice(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app)
    due = (datetime.now(timezone.utc) + timedelta(days=2)).replace(second=0, microsecond=0)
    c = await _submit_for_review(app, dp, bot, session, schedule_due=due)
    rev = _rev(app, c.current_revision_id)
    assert rev.schedule_kind == "scheduled" and rev.requested_due_at == due
    card = [r for r in session.calls("SendMessage") if "بازبینی محتوا" in (r.text or "")][-1]
    assert "۱۴" in card.text or "ساعت" in card.text
    decision = app.content.decide(ADMIN_1, c.id, rev.id, True, now=due + timedelta(minutes=5))
    assert decision.outcome == "awaiting_new_time" and _content(app).status == "awaiting_new_time"
    await dp.feed_update(bot, callback_update(AUTHOR, f"ct:nt:{c.id}:0:0:1"))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:nt0")))
    c = _content(app)
    assert c.status == "approved" and c.due_override_kind == "immediate"


async def test_jalali_validation_errors_in_flow(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app)
    await compose_text(dp, bot, session)
    c = _content(app)
    await dp.feed_update(bot, callback_update(AUTHOR, f"ct:pk:{c.id}:{c.current_revision_id}:0:1"))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:ok")))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:sch")))
    await dp.feed_update(bot, message_update(AUTHOR, "1404/12/30"))
    assert "روز در این ماه وجود ندارد." in texts_sent(session)[-1]
    await dp.feed_update(bot, message_update(AUTHOR, "1400/01/01"))
    await dp.feed_update(bot, message_update(AUTHOR, "10:00"))
    assert "گذشته" in texts_sent(session)[-1]
    assert _rev(app, c.current_revision_id).schedule_kind is None


async def test_no_eligible_target_neutral_feedback_and_admin_alert(app, dp, bot_session):
    bot, session = bot_session
    admin, dests = setup_author(app)
    app.destinations.set_status(ADMIN_1, dests[0], "inactive")
    await compose_text(dp, bot, session)
    c = _content(app)
    await dp.feed_update(bot, callback_update(AUTHOR, f"ct:pk:{c.id}:{c.current_revision_id}:0:1"))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:ok")))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:now")))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:sub")))
    author_msgs = [r.text for r in session.calls("EditMessageText") + session.calls("SendMessage") if r.chat_id == AUTHOR]
    assert any("امکان ثبت" in t for t in author_msgs) and not any("مقصد" in t for t in author_msgs)
    alerts = [r for r in session.calls("SendMessage") if r.chat_id in (ADMIN_1, ADMIN_2) and "مقصد فعال" in r.text]
    assert len(alerts) == 2
    assert _content(app).status == "draft"


async def test_photo_with_caption_media_ingestion(app, dp, bot_session, settings):
    bot, session = bot_session
    setup_author(app)
    session.files["ph-big"] = b"JPEGDATA" * 10
    photo = [PhotoSize(file_id="ph-small", file_unique_id="s", width=90, height=90),
             PhotoSize(file_id="ph-big", file_unique_id="b", width=900, height=900, file_size=80)]
    await dp.feed_update(bot, callback_update(AUTHOR, "ct:new:0:0:0:1"))
    await dp.feed_update(bot, message_update(AUTHOR, None, photo=photo, caption="کپشن 😀",
                                             caption_entities=[MessageEntity(type="italic", offset=0, length=4)]))
    c = _content(app)
    item = json.loads(_rev(app, c.current_revision_id).original_payload_json)["messages"][0]
    assert item["type"] == "photo" and item["media"]["file_id"] == "ph-big"
    import hashlib

    assert item["media"]["sha256"] == hashlib.sha256(b"JPEGDATA" * 10).hexdigest()
    assert (settings.media_path / item["media"]["local_name"]).read_bytes() == b"JPEGDATA" * 10
    await dp.feed_update(bot, callback_update(AUTHOR, f"ct:pk:{c.id}:{c.current_revision_id}:0:1"))
    sent = session.calls("SendPhoto")[-1]
    assert sent.photo == "ph-big" and sent.caption == "کپشن 😀" and sent.caption_entities[0].type == "italic"


async def test_album_collected_into_one_content(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app)
    app.services["album_wait_seconds"] = 0.05
    await dp.feed_update(bot, callback_update(AUTHOR, "ct:new:0:0:0:1"))
    updates = []
    for i in range(3):
        session.files[f"a{i}"] = bytes([i + 1]) * 5
        updates.append(message_update(AUTHOR, None, media_group_id="G1", caption="آلبوم" if i == 0 else None,
                                      photo=[PhotoSize(file_id=f"a{i}", file_unique_id=f"u{i}", width=1, height=1)]))
    await asyncio.gather(*(dp.feed_update(bot, u) for u in updates))
    with app.db.tx() as s:
        assert s.query(Content).count() == 1
    c = _content(app)
    rev = _rev(app, c.current_revision_id)
    album = json.loads(rev.original_payload_json)["messages"][0]
    assert album["type"] == "album" and [i["media"]["file_id"] for i in album["items"]] == ["a0", "a1", "a2"]
    assert json.loads(rev.source_message_ids_json) == sorted(u.message.message_id for u in updates)
    await dp.feed_update(bot, callback_update(AUTHOR, f"ct:pk:{c.id}:{c.current_revision_id}:0:1"))
    assert len(session.calls("SendMediaGroup")[-1].media) == 3


async def test_unsupported_types_rejected_explicitly(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app)
    await dp.feed_update(bot, callback_update(AUTHOR, "ct:new:0:0:0:1"))
    await dp.feed_update(bot, message_update(AUTHOR, None, location=Location(latitude=35.7, longitude=51.4)))
    assert "قابل بازتولید دقیق نیست" in texts_sent(session)[-1]
    from aiogram.types import User

    await dp.feed_update(bot, message_update(AUTHOR, "hi Ali", entities=[
        MessageEntity(type="text_mention", offset=3, length=3, user=User(id=5, is_bot=False, first_name="A"))]))
    assert "غیرقابل بازتولید" in texts_sent(session)[-1]
    with app.db.tx() as s:
        assert s.query(Content).count() == 0


async def test_silent_cancellation_is_not_disclosed(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app)
    c = await _submit_for_review(app, dp, bot, session)
    session.clear()
    assert app.content.cancel(ADMIN_1, c.id)
    assert [r for r in session.requests if getattr(r, "chat_id", None) == AUTHOR] == []
    await dp.feed_update(bot, callback_update(AUTHOR, "ct:l:0:0:0:1"))
    listing = texts_sent(session)[-1]
    assert "موردی وجود ندارد" not in listing
    view = app.content.get_for_author(c.author_id, c.id)
    assert view.author_status == "pending_review" and view.status == "cancelled"
    # review cards become stale
    await dp.feed_update(bot, callback_update(ADMIN_2, f"rv:ok:{c.id}:{c.current_revision_id}"))
    assert _content(app).status == "cancelled"


async def test_main_admin_cannot_compose(app, dp, bot_session):
    bot, session = bot_session
    await dp.feed_update(bot, callback_update(ADMIN_1, "ct:new:0:0:0:1"))
    assert session.calls("EditMessageText") == []
    await dp.feed_update(bot, message_update(ADMIN_1, "/start"))
    assert not any(d.startswith("ct:") for d in callback_datas(last_markup(session)))


async def test_author_cannot_touch_foreign_content(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app)
    other, _ = setup_author(app, uid=2002, name="دیگری")
    await compose_text(dp, bot, session)
    c = _content(app)
    await dp.feed_update(bot, callback_update(2002, f"ct:pk:{c.id}:{c.current_revision_id}:0:1"))
    assert _rev(app, c.current_revision_id).final_payload_json is None
