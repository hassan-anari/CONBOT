"""Final live-acceptance remediation (S01-S05, U01-U10, F04, E02, E03). Mock Bot API only: proves the bot's
logic and the Bot API requests it builds, never real Telegram client rendering."""
from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.types import PhotoSize
from sqlalchemy import select

from conbot.bot import texts
from conbot.bot.states import AdminReg, BuildFlow, Compose, DestReg, PackReg, ReviewFlow, UiPackFlow
from conbot.models import AlbumCollection, Content, PackBuildEntry
from tests.conftest import ADMIN_1, AUTHOR, STRANGER
from tests.fakes import sticker_set
from tests.helpers import CHAT_A, register_pack, setup_author
from tests.tg import (
    BOT_ID,
    callback_datas,
    callback_update,
    last_markup,
    last_reply_keyboard,
    message_update,
    reply_labels,
    texts_sent,
)

MAIN_LABELS = ["مقصدها", "پک‌های ایموجی", "مدیران محتوا", "صف بررسی", "کارهای جاری", "تاریخچه ارسال",
               "وضعیت سیستم"]
CONTENT_LABELS = ["محتوای جدید", "در انتظار بررسی", "نیازمند اصلاح", "محتوای پذیرفته‌شده"]


def ctx(dp, uid) -> FSMContext:
    return FSMContext(dp.storage, StorageKey(bot_id=BOT_ID, chat_id=uid, user_id=uid))


def _cb(session, prefix):
    return next(d for d in callback_datas(last_markup(session)) if d.startswith(prefix))


def _bare(label: str) -> str:
    return label.split(" ", 1)[1] if " " in label and not label[0].isalnum() else label


def contents(app):
    with app.db.tx() as s:
        return [(c.id, c.status) for c in s.scalars(select(Content).order_by(Content.id))]


async def press(dp, bot, uid, label):
    await dp.feed_update(bot, message_update(uid, label))


async def submit_text(dp, bot, session, text, *, via_menu=True):
    if via_menu:
        await press(dp, bot, AUTHOR, "محتوای جدید")
    else:
        await dp.feed_update(bot, callback_update(AUTHOR, "ct:new:0:0:0:1"))
    await dp.feed_update(bot, message_update(AUTHOR, text))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:pk")))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:ok")))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:now")))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:sub")))


# ---- U01 / U02 / U03 ---------------------------------------------------------------------------
async def test_U01_main_admin_home_is_persistent_reply_keyboard_with_all_sections(app, dp, bot_session):
    bot, session = bot_session
    await dp.feed_update(bot, message_update(ADMIN_1, "/start"))
    kb = last_reply_keyboard(session)
    assert [_bare(x) for x in reply_labels(kb)] == MAIN_LABELS
    assert kb.is_persistent and kb.resize_keyboard
    assert all(b.style is None for row in kb.keyboard for b in row)  # U04: navigation is unstyled
    home = session.calls("SendMessage")[-1]
    assert "پنل مدیریت محتوا" in home.text and "مقصدها" in home.text  # U06 guidance
    assert not hasattr(home.reply_markup, "inline_keyboard")  # no redundant inline home copy


async def test_U02_content_admin_home_reply_keyboard_and_guidance_without_destination_data(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app)
    await dp.feed_update(bot, message_update(AUTHOR, "/start"))
    kb = last_reply_keyboard(session)
    assert [_bare(x) for x in reply_labels(kb)] == CONTENT_LABELS
    body = session.calls("SendMessage")[-1].text
    assert "محتوای جدید" in body and "پیش‌نمایش" in body and "زمان‌بندی" in body  # U07 guidance
    assert "قطعی نیست" in body  # never promises publication
    assert str(CHAT_A) not in body and "مقصد" not in body and "کانال" not in body


async def test_U01_each_main_menu_label_opens_its_section_from_any_state(app, dp, bot_session):
    bot, session = bot_session
    expected = {"مقصدها": "مقصدها", "پک‌های ایموجی": "پک‌های ایموجی", "مدیران محتوا": "مدیران محتوا",
                "صف بررسی": "صف بررسی", "کارهای جاری": "کارهای جاری", "تاریخچه ارسال": "تاریخچه ارسال",
                "وضعیت سیستم": "وضعیت سیستم"}
    for label, needle in expected.items():
        await ctx(dp, ADMIN_1).set_state(AdminReg.waiting_id)
        session.clear()
        await press(dp, bot, ADMIN_1, label)
        assert needle in texts_sent(session)[-1], label
        assert await ctx(dp, ADMIN_1).get_state() is None
    assert app.admins.list("a", 1).total == 0  # the label was never consumed as an administrator ID


async def test_U01_menu_label_with_unicode_icon_prefix_also_routes(app, dp, bot_session):
    bot, session = bot_session
    await press(dp, bot, ADMIN_1, "📢 مقصدها")
    assert "مقصدها" in texts_sent(session)[-1]


async def test_U01_typed_label_never_bypasses_authorization(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app)
    for label in ("مقصدها", "مدیران محتوا", "وضعیت سیستم"):
        session.clear()
        await press(dp, bot, AUTHOR, label)  # a Content Admin typing a Main Admin label
        sent = " ".join(texts_sent(session))
        assert str(CHAT_A) not in sent and "پایگاه داده" not in sent
        assert texts.HINT_HOME_CONTENT in sent
    session.clear()
    await press(dp, bot, STRANGER, "مقصدها")
    assert texts_sent(session) == [texts.NO_ACCESS]


async def test_U03_internal_pages_keep_inline_keyboards(app, dp, bot_session):
    bot, session = bot_session
    await press(dp, bot, ADMIN_1, "مقصدها")
    assert any(d.startswith("ds:new") for d in callback_datas(last_markup(session)))


# ---- S01 -------------------------------------------------------------------------------------------
async def test_S01_content_outside_the_workflow_is_answered_not_dropped(app, dp, bot_session):
    """Defect reproduction: before the fix a message outside Compose.waiting_content matched no handler and
    was silently ignored (the owner's 'bot stopped responding')."""
    bot, session = bot_session
    setup_author(app)
    await dp.feed_update(bot, message_update(AUTHOR, "متن بدون شروع"))
    assert texts_sent(session)[-1] == texts.HINT_HOME_CONTENT and contents(app) == []
    await press(dp, bot, AUTHOR, "محتوای جدید")
    await dp.feed_update(bot, message_update(AUTHOR, "اولی"))
    assert await ctx(dp, AUTHOR).get_state() == Compose.choosing_pack.state
    session.clear()
    await dp.feed_update(bot, message_update(AUTHOR, "دومی وسط کار"))
    assert texts_sent(session) == [texts.HINT_IN_WORKFLOW]
    assert len(contents(app)) == 1  # nothing created or replaced implicitly


async def test_S01_album_outside_the_workflow_gets_one_hint(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app)
    for i in range(3):
        session.files[f"h{i}"] = b"x"
        await dp.feed_update(bot, message_update(AUTHOR, None, media_group_id="HG", photo=[
            PhotoSize(file_id=f"h{i}", file_unique_id=f"hu{i}", width=1, height=1)]))
    assert texts_sent(session).count(texts.HINT_HOME_CONTENT) == 1


# ---- S02: consecutive operations ---------------------------------------------------------------------
async def test_S02_consecutive_fast_forward_submissions_without_cancel(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app, mode="FAST_FORWARD")
    register_pack(app)
    for i in range(3):
        await submit_text(dp, bot, session, f"محتوای {i}")
        assert await ctx(dp, AUTHOR).get_state() is None  # coherent state after completion
    assert [s for _i, s in contents(app)] == ["approved"] * 3


async def test_S02_review_required_submission_then_immediately_new_content(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app)
    await submit_text(dp, bot, session, "برای بررسی")
    assert contents(app)[-1][1] == "pending_review"
    # the success screen offers a direct new-content action (inline) besides the persistent menu
    ack = [r for r in session.requests if (getattr(r, "text", None) or "").endswith(texts.SUBMITTED_REVIEW)][-1]
    assert any(d.startswith("ct:new") for d in callback_datas(ack.reply_markup))
    await submit_text(dp, bot, session, "بعدی", via_menu=False)
    assert [s for _i, s in contents(app)] == ["pending_review", "pending_review"]


async def test_S02_scheduled_submission_then_new_content(app, dp, bot_session):
    from datetime import datetime, timedelta, timezone

    from conbot.jalali import TEHRAN, gregorian_to_jalali

    bot, session = bot_session
    setup_author(app, mode="FAST_FORWARD")
    await press(dp, bot, AUTHOR, "محتوای جدید")
    await dp.feed_update(bot, message_update(AUTHOR, "زمان‌دار"))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:pk")))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:ok")))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:sch")))
    local = (datetime.now(timezone.utc) + timedelta(days=2)).astimezone(TEHRAN)
    jy, jm, jd = gregorian_to_jalali(local.year, local.month, local.day)
    await dp.feed_update(bot, message_update(AUTHOR, f"{jy}/{jm}/{jd}"))
    await dp.feed_update(bot, message_update(AUTHOR, "10:30"))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:sub")))
    assert contents(app)[-1][1] == "approved" and await ctx(dp, AUTHOR).get_state() is None
    await submit_text(dp, bot, session, "فوری بعدی")
    assert [s for _i, s in contents(app)] == ["approved", "approved"]


async def test_S02_consecutive_main_admin_operations(app, dp, bot_session):
    bot, session = bot_session
    for uid in (3001, 3002):
        await press(dp, bot, ADMIN_1, "مدیران محتوا")
        await dp.feed_update(bot, callback_update(ADMIN_1, "ca:new:0:1:a"))
        await dp.feed_update(bot, message_update(ADMIN_1, str(uid)))
        await dp.feed_update(bot, message_update(ADMIN_1, f"مدیر {uid}"))
        assert await ctx(dp, ADMIN_1).get_state() is None
    assert app.admins.list("a", 1).total == 2


# ---- S03 / S04 ----------------------------------------------------------------------------------------
CONTENT_STATES = [Compose.waiting_content, Compose.choosing_pack, Compose.previewing, Compose.choosing_time,
                  Compose.waiting_date, Compose.waiting_time, Compose.confirming]
ADMIN_STATES = [AdminReg.waiting_id, AdminReg.waiting_name, DestReg.waiting_chat, DestReg.preview, DestReg.renaming,
                PackReg.waiting_link, PackReg.preview, PackReg.renaming, BuildFlow.waiting_links,
                BuildFlow.waiting_title, BuildFlow.waiting_short_name, UiPackFlow.waiting_link, UiPackFlow.preview,
                ReviewFlow.waiting_reason]


@pytest.mark.parametrize("command", ["/start", "/cancel"])
@pytest.mark.parametrize("st", CONTENT_STATES, ids=lambda s: s.state)
async def test_S03_S04_commands_from_every_content_admin_state(app, dp, bot_session, command, st):
    bot, session = bot_session
    setup_author(app)
    await ctx(dp, AUTHOR).set_state(st)
    await dp.feed_update(bot, message_update(AUTHOR, command))
    assert await ctx(dp, AUTHOR).get_state() is None and await ctx(dp, AUTHOR).get_data() == {}
    assert [_bare(x) for x in reply_labels(last_reply_keyboard(session))] == CONTENT_LABELS
    assert contents(app) == []  # the command was never consumed as content


@pytest.mark.parametrize("command", ["/start", "/cancel"])
@pytest.mark.parametrize("st", ADMIN_STATES, ids=lambda s: s.state)
async def test_S03_S04_commands_from_every_main_admin_state(app, dp, bot_session, command, st):
    bot, session = bot_session
    await ctx(dp, ADMIN_1).set_state(st)
    await ctx(dp, ADMIN_1).update_data(build_id=0, pack_id=0, destination_id=0)
    await dp.feed_update(bot, message_update(ADMIN_1, command))
    assert await ctx(dp, ADMIN_1).get_state() is None
    assert [_bare(x) for x in reply_labels(last_reply_keyboard(session))] == MAIN_LABELS
    assert app.admins.list("a", 1).total == 0 and app.destinations.list("a", 1).total == 0


async def test_S04_cancel_without_active_workflow(app, dp, bot_session):
    bot, session = bot_session
    await dp.feed_update(bot, message_update(ADMIN_1, "/cancel"))
    assert texts.NOTHING_TO_CANCEL in texts_sent(session)[-1]


async def test_S03_start_preserves_submitted_content_and_abandons_only_the_open_draft(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app)
    await submit_text(dp, bot, session, "ثبت‌شده")
    await press(dp, bot, AUTHOR, "محتوای جدید")
    await dp.feed_update(bot, message_update(AUTHOR, "پیش‌نویس"))
    await dp.feed_update(bot, message_update(AUTHOR, "/start"))
    assert [s for _i, s in contents(app)] == ["pending_review", "abandoned"]


async def test_S04_inline_cancel_uses_the_same_cleanup(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app)
    await press(dp, bot, AUTHOR, "محتوای جدید")
    await dp.feed_update(bot, message_update(AUTHOR, "پیش‌نویس"))
    await ctx(dp, AUTHOR).set_state(Compose.confirming)
    await dp.feed_update(bot, callback_update(AUTHOR, "n:cancel"))
    assert [s for _i, s in contents(app)] == ["abandoned"] and await ctx(dp, AUTHOR).get_state() is None


async def test_S03_commands_during_pack_creation_clean_builder_scoped_sources(app, dp, bot_session):
    from tests.fakes import StickerRegistry

    bot, session = bot_session
    StickerRegistry(session).put(sticker_set("srcX", [("41", "😀")]))
    await dp.feed_update(bot, callback_update(ADMIN_1, "pb:new:0:0:1"))
    build = app.builder.latest_open(ADMIN_1)
    await dp.feed_update(bot, message_update(ADMIN_1, "srcX"))
    await dp.feed_update(bot, message_update(ADMIN_1, "/start"))  # not consumed as a pack link
    assert app.builder.get(ADMIN_1, build.id).status == "abandoned"
    with app.db.tx() as s:
        assert s.query(PackBuildEntry).count() == 0
    assert app.packs.list("a", 1).total == 0


# ---- S02: delayed updates / stale callbacks / concurrency ---------------------------------------------------
def _photo(session, group, i):
    session.files[f"{group}{i}"] = bytes([i + 1]) * 5
    return message_update(AUTHOR, None, media_group_id=group, photo=[
        PhotoSize(file_id=f"{group}{i}", file_unique_id=f"{group}u{i}", width=1, height=1)])


async def test_S02_album_components_after_cancel_never_reopen_the_workflow(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app)
    app.services["album_wait_seconds"] = 30  # collection still open when the user cancels
    await press(dp, bot, AUTHOR, "محتوای جدید")
    first = asyncio.create_task(dp.feed_update(bot, _photo(session, "AC", 0)))
    await asyncio.sleep(0.05)
    await dp.feed_update(bot, message_update(AUTHOR, "/cancel"))
    await press(dp, bot, AUTHOR, "محتوای جدید")  # a newer workflow
    app.services["album_wait_seconds"] = 0.01
    await dp.feed_update(bot, _photo(session, "AC", 1))  # delayed component of the old album
    first.cancel()
    await app.albums.flush_due(bot, force=True)
    assert await ctx(dp, AUTHOR).get_state() == Compose.waiting_content.state
    assert contents(app) == []
    with app.db.tx() as s:
        assert s.scalar(select(AlbumCollection.error)) == "abandoned"
    # the newer workflow still accepts content normally
    await dp.feed_update(bot, message_update(AUTHOR, "متن جدید"))
    assert await ctx(dp, AUTHOR).get_state() == Compose.choosing_pack.state and len(contents(app)) == 1


async def test_S02_built_album_does_not_hijack_a_newer_workflow(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app)
    app.services["album_wait_seconds"] = 0.01
    await press(dp, bot, AUTHOR, "محتوای جدید")
    await dp.feed_update(bot, _photo(session, "BH", 0))
    await app.albums.flush_due(bot, force=True)
    cid = contents(app)[-1][0]
    await ctx(dp, AUTHOR).set_state(None)  # e.g. home reached without the reset (old client / restart)
    await dp.feed_update(bot, _photo(session, "BH", 1))  # late part regenerates the album
    await app.albums.flush_due(bot, force=True)
    assert await ctx(dp, AUTHOR).get_state() is None  # not pulled back into the old album
    assert dict(contents(app))[cid] in ("draft", "abandoned")


async def test_S02_old_callbacks_after_a_new_workflow_begins_are_stale(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app, mode="FAST_FORWARD")
    await press(dp, bot, AUTHOR, "محتوای جدید")
    await dp.feed_update(bot, message_update(AUTHOR, "قدیمی"))
    old_pick = _cb(session, "ct:pk")
    await press(dp, bot, AUTHOR, "محتوای جدید")
    session.clear()
    await dp.feed_update(bot, callback_update(AUTHOR, old_pick))
    assert session.calls("AnswerCallbackQuery")[-1].text == texts.STALE
    assert await ctx(dp, AUTHOR).get_state() == Compose.waiting_content.state
    for action in ("ok", "now", "sch", "cp", "ed", "sub", "ab", "pl"):
        cid = old_pick.split(":")[2]
        await dp.feed_update(bot, callback_update(AUTHOR, f"ct:{action}:{cid}:0:0:1"))
        assert await ctx(dp, AUTHOR).get_state() == Compose.waiting_content.state, action


async def test_S02_failure_inside_a_step_keeps_a_recoverable_state(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app)
    from aiogram.exceptions import TelegramNetworkError

    await press(dp, bot, AUTHOR, "محتوای جدید")
    await dp.feed_update(bot, message_update(AUTHOR, "متن"))
    session.failures["SendMessage"] = [TelegramNetworkError(method=None, message="down")]
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:pk")))  # preview send fails
    await dp.feed_update(bot, message_update(AUTHOR, "/cancel"))
    assert await ctx(dp, AUTHOR).get_state() is None
    await submit_text(dp, bot, session, "بعد از خطا")
    assert contents(app)[-1][1] == "pending_review"


async def test_S02_concurrent_new_content_presses_yield_one_coherent_workflow(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app)
    await asyncio.gather(*(press(dp, bot, AUTHOR, "محتوای جدید") for _ in range(3)))
    assert await ctx(dp, AUTHOR).get_state() == Compose.waiting_content.state
    await dp.feed_update(bot, message_update(AUTHOR, "یک"))
    assert len(contents(app)) == 1


async def test_role_isolation_content_admin_cannot_reach_main_admin_callbacks(app, dp, bot_session):
    bot, session = bot_session
    setup_author(app)
    for data in ("ds:l:0:1:a", "pb:new:0:0:1", "n:status", "jb:cur:0:1:c"):
        session.clear()
        await dp.feed_update(bot, callback_update(AUTHOR, data))
        assert session.calls("AnswerCallbackQuery")[-1].text in (texts.STALE, texts.DENIED)
        assert session.calls("SendMessage") == [] and session.calls("EditMessageText") == []


# ---- S05 ----------------------------------------------------------------------------------------------
async def test_S05_only_start_and_cancel_are_registered_for_private_chats(bot_session):
    from conbot.runtime import register_commands

    bot, session = bot_session
    await register_commands(bot)
    call = session.calls("SetMyCommands")[0]
    assert [(c.command, c.description) for c in call.commands] == [
        ("start", "شروع و بازگشت به منوی اصلی"), ("cancel", "انصراف از عملیات جاری")]
    assert call.scope.type == "all_private_chats"
    assert session.calls("SetChatMenuButton")[0].menu_button.type == "commands"


# ---- U04 / U05 / U08 / U09 ---------------------------------------------------------------------------
async def test_U04_semantic_colors(app, dp, bot_session):
    bot, session = bot_session
    for i in range(10):
        app.admins.register(ADMIN_1, 4000 + i, f"م{i}")
    await press(dp, bot, ADMIN_1, "مدیران محتوا")
    buttons = {b.callback_data: b for row in last_markup(session).inline_keyboard for b in row}
    assert buttons["ca:l:0:2:a"].style is None and buttons["n:home"].style is None  # navigation
    assert all(b.style is None for d, b in buttons.items() if d.startswith("ca:v:"))  # details
    setup_author(app, uid=AUTHOR)
    await submit_text(dp, bot, session, "برای بررسی")
    card = [r for r in session.calls("SendMessage") if r.chat_id == ADMIN_1][-1].reply_markup
    styles = {b.callback_data.split(":")[1]: b.style for row in card.inline_keyboard for b in row}
    assert styles == {"ok": "success", "no": "danger"}


async def test_U05_U09_active_ui_pack_icons_in_buttons_and_message_bodies_not_in_user_content(
        app, dp, bot_session):
    bot, session = bot_session
    app.theme.replace({"destinations": "7001", "home": "7002", "label": "7003"})
    dest = setup_author(app, mode="FAST_FORWARD")[1][0]
    await dp.feed_update(bot, callback_update(ADMIN_1, f"ds:v:{dest}:1:a"))
    body = texts_sent(session)[-1]
    assert '<tg-emoji emoji-id="7001">📢</tg-emoji> <b>اطلاعات مقصد</b>' in body
    assert '<tg-emoji emoji-id="7003">' in body  # semantic line icons from the active pack
    # changing the UI pack changes subsequent message rendering too
    app.theme.replace({"destinations": "7101"})
    await dp.feed_update(bot, callback_update(ADMIN_1, f"ds:v:{dest}:1:a"))
    assert 'emoji-id="7101"' in texts_sent(session)[-1] and 'emoji-id="7001"' not in texts_sent(session)[-1]
    # user-authored content is never decorated: the exact preview carries only the author's own text
    session.clear()
    await press(dp, bot, AUTHOR, "محتوای جدید")
    await dp.feed_update(bot, message_update(AUTHOR, "متن کاربر 📢"))
    await dp.feed_update(bot, callback_update(AUTHOR, _cb(session, "ct:pk")))
    preview = [r for r in session.calls("SendMessage") if r.text and "متن کاربر" in r.text][-1]
    assert preview.text == "متن کاربر 📢" and preview.parse_mode is None and not preview.entities


async def test_U08_destination_card_has_no_duplicate_title(app, dp, bot_session):
    bot, session = bot_session
    dest = setup_author(app)[1][0]
    await dp.feed_update(bot, callback_update(ADMIN_1, f"ds:v:{dest}:1:a"))
    body = texts_sent(session)[-1]
    title = f"کانال {CHAT_A}"
    assert body.count(title) == 1 and "برچسب داخلی" not in body
    app.destinations.rename(ADMIN_1, dest, "برچسب من")
    await dp.feed_update(bot, callback_update(ADMIN_1, f"ds:v:{dest}:1:a"))
    body = texts_sent(session)[-1]
    assert body.count(title) == 1 and "برچسب داخلی: برچسب من" in body


async def test_U09_rejected_custom_emoji_falls_back_to_ordinary_emoji(app, bot_session):
    from aiogram.exceptions import TelegramBadRequest
    from aiogram.types import KeyboardButton, ReplyKeyboardMarkup

    from conbot.bot.icon_fallback import IconFallbackMiddleware

    bot, session = bot_session
    app.theme.replace({"home": "7002"})
    bot.session.middleware(IconFallbackMiddleware(app.theme))
    session.failures["SendMessage"] = [TelegramBadRequest(method=None, message="DOCUMENT_INVALID")]
    kb = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="خانه", icon_custom_emoji_id="7002")]])
    await bot.send_message(1, '<tg-emoji emoji-id="7002">🏠</tg-emoji> خانه', reply_markup=kb)
    retried = session.calls("SendMessage")[-1]
    assert retried.text == "🏠 خانه" and retried.reply_markup.keyboard[0][0].text == "🏠 خانه"
    assert retried.reply_markup.keyboard[0][0].icon_custom_emoji_id is None


# ---- F04 / U10 -----------------------------------------------------------------------------------------
async def test_F04_link_validation_and_duplicates(app, dp, bot_session):
    from tests.fakes import StickerRegistry

    bot, session = bot_session
    reg = StickerRegistry(session)
    reg.put(sticker_set("ok1", [("51", "😀"), ("52", "😎")]))
    reg.put(sticker_set("same", [("51", "😀")]))
    reg.put(sticker_set("regular", [("61", "😀")], kind="regular"))
    build = app.builder.start(ADMIN_1)
    report = await app.builder.add_links(bot, ADMIN_1, build.id,
                                         "ok1 https://t.me/addemoji/ok1\nnot a link!\nmissing\nregular, same")
    assert report.added == [("ok1", 2), ("same", 1)]
    assert dict(report.errors) == {"https://t.me/addemoji/ok1": "duplicate_source", "not": "pack_not_found",
                                   "a": "pack_not_found", "link!": "invalid_pack_link",
                                   "missing": "pack_not_found", "regular": "not_custom_emoji_pack"}
    again = await app.builder.add_links(bot, ADMIN_1, build.id, "t.me/addemoji/OK1")
    assert again.errors == [("t.me/addemoji/OK1", "duplicate_source")]  # incremental addition, deduplicated
    with app.db.tx() as s:
        entries = {e.custom_emoji_id: e.id for e in s.scalars(select(PackBuildEntry).where(
            PackBuildEntry.source_name == "same"))}
        first = s.scalar(select(PackBuildEntry.id).where(PackBuildEntry.source_name == "ok1",
                                                         PackBuildEntry.custom_emoji_id == "51"))
    app.builder.toggle_emoji(ADMIN_1, build.id, first)
    from conbot.errors import DomainError

    with pytest.raises(DomainError) as caught:  # the same custom emoji via a second source
        app.builder.toggle_emoji(ADMIN_1, build.id, entries["51"])
    assert caught.value.code == "duplicate_emoji"
    assert app.packs.list("a", 1).total == 0  # no source was registered


async def test_F04_registered_library_pack_still_usable_as_source(app, dp, bot_session):
    from tests.fakes import StickerRegistry

    bot, session = bot_session
    StickerRegistry(session)
    pack = register_pack(app, "libpack", (("71", "😀"), ("72", "🔥")))
    await dp.feed_update(bot, callback_update(ADMIN_1, "pb:new:0:0:1"))
    build = app.builder.latest_open(ADMIN_1)
    await dp.feed_update(bot, callback_update(ADMIN_1, f"pb:lib:{build.id}:0:1"))
    assert f"pb:ls:{build.id}:{pack.id}:1" in callback_datas(last_markup(session))
    await dp.feed_update(bot, callback_update(ADMIN_1, f"pb:ls:{build.id}:{pack.id}:1"))
    state = app.builder.get(ADMIN_1, build.id)
    assert state.sources == [("libpack", "Pack libpack", 2)] and state.kind == "non_adaptive"
    picked = [b for row in last_markup(session).inline_keyboard for b in row if b.callback_data.startswith("pb:ls")]
    assert picked[0].style == "primary"  # selection state visible


async def test_F04_adaptive_and_non_adaptive_never_mixed_and_size_limit(app, dp, bot_session):
    from conbot.errors import DomainError
    from conbot.services.builder import MAX_SET_SIZE
    from tests.fakes import StickerRegistry

    bot, session = bot_session
    reg = StickerRegistry(session)
    reg.put(sticker_set("ad1", [("81", "⭐")], adaptive=True))
    reg.put(sticker_set("na1", [("82", "⭐")]))
    for i in range(2):
        reg.put(sticker_set(f"bulk{i}", [(str(10000 + i * 200 + j), "😀") for j in range(150)]))
    build = app.builder.start(ADMIN_1)
    report = await app.builder.add_links(bot, ADMIN_1, build.id, "ad1\nna1")
    assert report.added == [("ad1", 1)] and report.errors == [("na1", "mixed_kinds")]
    build2 = app.builder.start(ADMIN_1)
    assert app.builder.get(ADMIN_1, build.id).status == "abandoned"  # one open builder workflow
    await app.builder.add_links(bot, ADMIN_1, build2.id, "bulk0 bulk1")
    with app.db.tx() as s:
        ids = s.scalars(select(PackBuildEntry.id).where(PackBuildEntry.build_id == build2.id)).all()
    for i in ids[:MAX_SET_SIZE]:
        app.builder.toggle_emoji(ADMIN_1, build2.id, i)
    with pytest.raises(DomainError) as caught:
        app.builder.toggle_emoji(ADMIN_1, build2.id, ids[MAX_SET_SIZE])
    assert caught.value.code == "too_many"


async def test_U10_selection_survives_pages_and_sources_and_stale_clicks_are_safe(app, dp, bot_session):
    from tests.fakes import StickerRegistry

    bot, session = bot_session
    reg = StickerRegistry(session)
    reg.put(sticker_set("p1", [(str(900 + i), "😀") for i in range(15)]))
    reg.put(sticker_set("p2", [(str(950 + i), "🔥") for i in range(15)]))
    await dp.feed_update(bot, callback_update(ADMIN_1, "pb:new:0:0:1"))
    build = app.builder.latest_open(ADMIN_1)
    await dp.feed_update(bot, message_update(ADMIN_1, "p1\np2"))
    await dp.feed_update(bot, callback_update(ADMIN_1, f"pb:pg:{build.id}:0:1"))
    first = [b for row in last_markup(session).inline_keyboard for b in row if b.callback_data.startswith("pb:te")]
    assert len(first) == 20 and all(len(b.callback_data.encode()) <= 64 for b in first)
    await dp.feed_update(bot, callback_update(ADMIN_1, first[0].callback_data))
    await dp.feed_update(bot, callback_update(ADMIN_1, f"pb:pg:{build.id}:0:2"))
    page2 = [b for row in last_markup(session).inline_keyboard for b in row if b.callback_data.startswith("pb:te")]
    await dp.feed_update(bot, callback_update(ADMIN_1, page2[-1].callback_data))  # from the second source
    assert "انتخاب‌شده: ۲" in texts_sent(session)[-1] and "Pack p2" in texts_sent(session)[-1]
    await dp.feed_update(bot, callback_update(ADMIN_1, f"pb:pg:{build.id}:0:1"))
    again = [b for row in last_markup(session).inline_keyboard for b in row if b.callback_data.startswith("pb:te")]
    assert again[0].style == "primary" and again[0].text.startswith("✓")
    # concurrent double click on the same entry toggles twice, deterministically
    await asyncio.gather(dp.feed_update(bot, callback_update(ADMIN_1, again[1].callback_data)),
                         dp.feed_update(bot, callback_update(ADMIN_1, again[1].callback_data)))
    assert len(app.builder.get(ADMIN_1, build.id).selected) == 2
    # a stale click after the build was abandoned changes nothing
    app.builder.abandon(ADMIN_1, build.id)
    session.clear()
    await dp.feed_update(bot, callback_update(ADMIN_1, again[2].callback_data))
    assert session.calls("AnswerCallbackQuery")[-1].text in (texts.ERRORS["build_locked"], texts.ERRORS["not_found"],
                                                             texts.TEMPORARY_ERROR)


# ---- E02 / E03 -----------------------------------------------------------------------------------------
def test_E02_python_patch_level_guard():
    from conbot.__main__ import check_python

    assert "3.11.9" in check_python((3, 11, 8)) and "3.11.9" in check_python((3, 11, 2))
    assert check_python((3, 11, 9)) is None and check_python((3, 12, 10)) is None


def test_E02_startup_import_smoke_without_telegram(env, tmp_path):
    env_file = tmp_path / "smoke.env"
    env_file.write_text("\n".join(f"{k}={v}" for k, v in env.items()), encoding="utf-8")
    root = Path(__file__).resolve().parent.parent
    result = subprocess.run([sys.executable, "-m", "conbot", "--check", "--env-file", str(env_file)], cwd=root,
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "aiogram 3.34" in result.stdout and "configuration ok" in result.stdout


def test_E03_redis_client_uses_resp2_explicitly(monkeypatch):
    from conbot.runtime import make_redis

    monkeypatch.delenv("REDIS_PROTOCOL", raising=False)
    assert make_redis("redis://127.0.0.1:6379/0").connection_pool.connection_kwargs["protocol"] == 2
    monkeypatch.setenv("REDIS_PROTOCOL", "3")
    assert make_redis("redis://127.0.0.1:6379/0").connection_pool.connection_kwargs["protocol"] == 3
