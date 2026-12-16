"""Final owner acceptance polish (DELTA-01..04). Mock Bot API only: proves the requests the bot builds,
never real Telegram rendering."""
from __future__ import annotations

import string

import pytest
from sqlalchemy import select

from conbot.bot import texts
from conbot.bot.handlers import packs as packs_handlers
from conbot.bot.states import DestReg
from conbot.bot.ui import SEMANTIC_ICONS, icons
from conbot.models import Destination
from tests.conftest import ADMIN_1, AUTHOR
from tests.fakes import StickerRegistry, admin_member, full_chat, install_chats, sticker_set
from tests.helpers import setup_author
from tests.test_live_delta import MAIN_LABELS, _bare, ctx, press
from tests.tg import (
    callback_datas,
    callback_update,
    last_markup,
    last_reply_keyboard,
    message_update,
    reply_labels,
    texts_sent,
)

CHAT = -1001234567890
ALL_CUSTOM = {key: str(9000 + i) for i, key in enumerate(SEMANTIC_ICONS)}


def _cb(session, prefix):
    return next(d for d in callback_datas(last_markup(session)) if d.startswith(prefix))


def _buttons(session):
    return [b for row in last_markup(session).inline_keyboard for b in row]


# ---- DELTA-01: system templates -------------------------------------------------------------------------
def _templates():
    for name in dir(texts):
        value = getattr(texts, name)
        if isinstance(value, str) and "{" in value:
            yield name, value
        elif isinstance(value, dict):
            for k, v in value.items():
                if isinstance(v, str) and "{" in v:
                    yield f"{name}[{k}]", v


def test_DELTA01_every_icon_placeholder_in_every_system_template_has_a_semantic_icon(app):
    required = {"label", "type", "id", "info", "user", "warning", "link"}
    assert required <= set(SEMANTIC_ICONS)
    available = set(icons(app))
    for name, template in _templates():
        fields = {f for _, f, _, _ in string.Formatter().parse(template) if f}
        missing = {f for f in fields if f.startswith("i_")} - available
        assert not missing, (name, missing)


async def _build_via_ui(app, dp, bot, session):
    StickerRegistry(session).put(sticker_set("srcpack", [("501", "😀"), ("502", "🔥")]))
    await dp.feed_update(bot, callback_update(ADMIN_1, "pb:new:0:0:1"))
    await dp.feed_update(bot, message_update(ADMIN_1, "https://t.me/addemoji/srcpack"))
    to_selection = _cb(session, "pb:pg:")
    build_id = int(to_selection.split(":")[2])
    await dp.feed_update(bot, callback_update(ADMIN_1, to_selection))
    for d in [d for d in callback_datas(last_markup(session)) if d.startswith("pb:te:")]:
        await dp.feed_update(bot, callback_update(ADMIN_1, d))
    await dp.feed_update(bot, callback_update(ADMIN_1, f"pb:nx:{build_id}:0:1"))
    await dp.feed_update(bot, message_update(ADMIN_1, "پک نتیجه"))
    await dp.feed_update(bot, message_update(ADMIN_1, "resultpack"))
    return build_id


async def test_DELTA01_pack_creation_result_renders_with_full_active_ui_pack(app, dp, bot_session):
    bot, session = bot_session
    app.theme.replace(ALL_CUSTOM)
    build_id = await _build_via_ui(app, dp, bot, session)
    assert len(app.builder.get(ADMIN_1, build_id).selected) == 2
    await dp.feed_update(bot, callback_update(ADMIN_1, f"pb:go:{build_id}:0:1"))
    state = app.builder.get(ADMIN_1, build_id)
    assert state.status == "created", state.last_error
    body = texts_sent(session)[-1]
    # the real PACK_VIEW rendering path, with every semantic icon coming from the active UI pack
    assert "resultpack_by_conbot_test_bot" in body and "{" not in body
    assert f'<tg-emoji emoji-id="{ALL_CUSTOM["label"]}">' in body and f'emoji-id="{ALL_CUSTOM["done"]}"' in body
    # and the pack detail card renders on its own as well
    await dp.feed_update(bot, callback_update(ADMIN_1, f"pk:v:{state.result_pack_id}:1:a"))
    assert "resultpack_by_conbot_test_bot" in texts_sent(session)[-1]


async def test_DELTA01_presentation_failure_after_creation_never_creates_twice(app, dp, bot_session, monkeypatch):
    bot, session = bot_session
    build_id = await _build_via_ui(app, dp, bot, session)

    async def broken(*args, **kwargs):
        raise KeyError("i_label")

    monkeypatch.setattr(packs_handlers, "show_pack", broken)
    await dp.feed_update(bot, callback_update(ADMIN_1, f"pb:go:{build_id}:0:1"))
    assert app.builder.get(ADMIN_1, build_id).status == "created"
    assert "resultpack_by_conbot_test_bot" in texts_sent(session)[-1]  # plain confirmation, not "failed"
    await dp.feed_update(bot, callback_update(ADMIN_1, f"pb:go:{build_id}:0:1"))  # user taps again
    assert len(session.calls("CreateNewStickerSet")) == 1
    assert [p.short_name for p in app.packs.list("a", 1).items] == ["resultpack_by_conbot_test_bot"]


# ---- DELTA-02: neutral list filters ---------------------------------------------------------------------
@pytest.mark.parametrize("label,prefix", [("مقصدها", "ds:l:"), ("مدیران محتوا", "ca:l:"), ("پک‌های ایموجی", "pk:l:")])
@pytest.mark.parametrize("current", ["a", "i", "r"])
async def test_DELTA02_list_filters_are_default_style_without_bullets(app, dp, bot_session, label, prefix, current):
    bot, session = bot_session
    await press(dp, bot, ADMIN_1, label)
    await dp.feed_update(bot, callback_update(ADMIN_1, f"{prefix.rstrip(':')}:0:1:{current}"))
    filters = [b for b in _buttons(session) if (b.callback_data or "").startswith(prefix)
               and b.callback_data.endswith((":a", ":i", ":r", ":d")) and b.text.strip("• ") in
               {"فعال", "غیرفعال", "بایگانی", "غیرفعال‌شده", "حذف‌شده"} | set(texts.FILTER_PACK.values())]
    assert len(filters) >= 3
    assert all(b.style is None and not b.text.startswith("•") for b in filters)
    heading = texts_sent(session)[-1].split("\n")[0]
    options = texts.FILTER_PACK if prefix == "pk:l:" else texts.FILTER_LABELS
    assert options.get(current, options["a"]) in heading  # the active filter is named by the heading


async def test_DELTA02_genuine_selection_controls_keep_their_selected_style(app, dp, bot_session):
    bot, session = bot_session
    dest = setup_author(app)[1][0]
    await dp.feed_update(bot, callback_update(ADMIN_1, f"as:dst:{dest}:0:1:d"))
    assigned = [b for b in _buttons(session) if (b.callback_data or "").startswith("as:t:")]
    assert assigned and any(b.style is not None or "✓" in b.text or "✅" in b.text for b in assigned)


# ---- DELTA-03 / DELTA-04: destination registration --------------------------------------------------------
async def _start_registration(app, dp, bot, session, chat=CHAT, post=True):
    install_chats(session, {chat: (full_chat(chat), admin_member(post))})
    app.sender.add(chat, post=post)
    await dp.feed_update(bot, callback_update(ADMIN_1, "ds:new:0:1:a"))
    await dp.feed_update(bot, message_update(ADMIN_1, str(chat)))


def _dests(app):
    with app.db.tx() as s:
        return [(d.chat_id, d.label, d.title) for d in s.scalars(select(Destination).order_by(Destination.id))]


async def test_DELTA03_destination_preview_uses_active_ui_pack_icons_once_per_state(app, dp, bot_session):
    bot, session = bot_session
    app.theme.replace(ALL_CUSTOM)
    await _start_registration(app, dp, bot, session)
    await dp.feed_update(bot, message_update(ADMIN_1, "کانال اصلی"))
    body = texts_sent(session)[-1]
    for key in ("destinations", "label", "info", "type", "id", "on"):
        assert f'<tg-emoji emoji-id="{ALL_CUSTOM[key]}">' in body, key
    assert "✅" not in body.replace(f'<tg-emoji emoji-id="{ALL_CUSTOM["on"]}">🟢</tg-emoji>', "")
    for state_text in (texts.RIGHT_OK, texts.RIGHT_NONE, texts.RIGHT_UNKNOWN, texts.RIGHT_ADMIN_NO_POST):
        assert not any(ch in state_text for ch in "✅❌")  # one status icon only, supplied by the UI pack
    # ordinary-Unicode fallback when the active pack has no such icon (no tg-emoji markup at all)
    app.theme.replace({}, {})
    await dp.feed_update(bot, message_update(ADMIN_1, "/cancel"))
    await _start_registration(app, dp, bot, session, chat=CHAT - 1)
    body = texts_sent(session)[-1]
    assert "<tg-emoji" not in body and "🟢 ربات" in body and "📢 <b>پیش‌نمایش مقصد</b>" in body


async def test_DELTA03_unusable_destination_shows_failure_icon_and_no_label_step(app, dp, bot_session):
    bot, session = bot_session
    app.theme.replace(ALL_CUSTOM)
    await _start_registration(app, dp, bot, session, post=False)
    body = texts_sent(session)[-1]
    assert f'emoji-id="{ALL_CUSTOM["off"]}"' in body and f'emoji-id="{ALL_CUSTOM["warning"]}"' in body
    assert not any(d.startswith(("ds:lt:", "ds:ok:")) for d in callback_datas(last_markup(session)))
    assert await ctx(dp, ADMIN_1).get_state() is None and _dests(app) == []


async def test_DELTA04_custom_label_registration(app, dp, bot_session):
    bot, session = bot_session
    await _start_registration(app, dp, bot, session)
    assert await ctx(dp, ADMIN_1).get_state() == DestReg.waiting_label.state
    assert _dests(app) == []
    await dp.feed_update(bot, message_update(ADMIN_1, "  Main   <b>کانال</b>  "))
    preview = texts_sent(session)[-1]
    assert "برچسب داخلی: Main &lt;b&gt;کانال&lt;/b&gt;" in preview and "عنوان تلگرام: کانال تست" in preview
    assert _dests(app) == []  # nothing before confirmation
    datas = callback_datas(last_markup(session))
    assert any(d.startswith("ds:ok:") for d in datas) and any(d.startswith("ds:lb:") for d in datas)
    await dp.feed_update(bot, callback_update(ADMIN_1, _cb(session, "ds:ok:")))
    assert _dests(app) == [(CHAT, "Main <b>کانال</b>", "کانال تست")]  # Telegram title untouched
    assert await ctx(dp, ADMIN_1).get_state() is None


async def test_DELTA04_default_title_registration(app, dp, bot_session):
    bot, session = bot_session
    await _start_registration(app, dp, bot, session)
    await dp.feed_update(bot, callback_update(ADMIN_1, _cb(session, "ds:lt:")))
    assert "برچسب داخلی: کانال تست" in texts_sent(session)[-1]
    await dp.feed_update(bot, callback_update(ADMIN_1, _cb(session, "ds:ok:")))
    assert _dests(app) == [(CHAT, "کانال تست", "کانال تست")]


async def test_DELTA04_change_label_returns_to_label_step_without_reinspection(app, dp, bot_session):
    bot, session = bot_session
    await _start_registration(app, dp, bot, session)
    await dp.feed_update(bot, message_update(ADMIN_1, "اول"))
    inspections = len(session.calls("GetChat"))
    await dp.feed_update(bot, callback_update(ADMIN_1, _cb(session, "ds:lb:")))
    assert await ctx(dp, ADMIN_1).get_state() == DestReg.waiting_label.state
    await dp.feed_update(bot, message_update(ADMIN_1, "دوم"))
    assert len(session.calls("GetChat")) == inspections
    assert "برچسب داخلی: دوم" in texts_sent(session)[-1]
    await dp.feed_update(bot, callback_update(ADMIN_1, _cb(session, "ds:ok:")))
    assert _dests(app) == [(CHAT, "دوم", "کانال تست")]


async def test_DELTA04_invalid_label_is_explained_and_state_kept(app, dp, bot_session):
    bot, session = bot_session
    await _start_registration(app, dp, bot, session)
    await dp.feed_update(bot, message_update(ADMIN_1, "x" * 65))
    assert texts.ERRORS["invalid_label"] in texts_sent(session)[-1]
    await dp.feed_update(bot, message_update(ADMIN_1, "   "))
    assert texts.ERRORS["invalid_label"] in texts_sent(session)[-1]
    assert await ctx(dp, ADMIN_1).get_state() == DestReg.waiting_label.state and _dests(app) == []
    await dp.feed_update(bot, message_update(ADMIN_1, "معتبر"))
    await dp.feed_update(bot, callback_update(ADMIN_1, _cb(session, "ds:ok:")))
    assert _dests(app) == [(CHAT, "معتبر", "کانال تست")]


async def test_DELTA04_duplicate_detected_at_inspection_and_at_confirmation(app, dp, bot_session):
    bot, session = bot_session
    await _start_registration(app, dp, bot, session)
    await dp.feed_update(bot, message_update(ADMIN_1, "الف"))
    ok = _cb(session, "ds:ok:")
    # someone registers the same chat meanwhile (e.g. a second Main Admin)
    from conbot.services.destinations import Inspection

    app.destinations.register(ADMIN_1 + 1, Inspection(CHAT, "کانال تست", "channel", None, True, True, True, True))
    await dp.feed_update(bot, callback_update(ADMIN_1, ok))
    assert texts.ERRORS["duplicate_destination"] in texts_sent(session)[-1]
    assert len(_dests(app)) == 1 and await ctx(dp, ADMIN_1).get_state() is None
    session.clear()
    await _start_registration(app, dp, bot, session)
    assert texts.ERRORS["duplicate_destination"] in texts_sent(session)[-1]


@pytest.mark.parametrize("command", ["/start", "/cancel"])
async def test_DELTA04_commands_during_label_input(app, dp, bot_session, command):
    bot, session = bot_session
    await _start_registration(app, dp, bot, session)
    ok_label = _cb(session, "ds:lt:")
    await dp.feed_update(bot, message_update(ADMIN_1, command))
    assert await ctx(dp, ADMIN_1).get_state() is None
    assert [_bare(x) for x in reply_labels(last_reply_keyboard(session))] == MAIN_LABELS
    assert _dests(app) == []
    await dp.feed_update(bot, callback_update(ADMIN_1, ok_label))  # old button after reset
    assert session.calls("AnswerCallbackQuery")[-1].text == texts.STALE and _dests(app) == []


async def test_DELTA04_stale_and_repeated_confirmation_register_once(app, dp, bot_session):
    bot, session = bot_session
    await _start_registration(app, dp, bot, session)
    await dp.feed_update(bot, message_update(ADMIN_1, "یک"))
    ok = _cb(session, "ds:ok:")
    await dp.feed_update(bot, callback_update(ADMIN_1, ok))
    await dp.feed_update(bot, callback_update(ADMIN_1, ok))
    assert session.calls("AnswerCallbackQuery")[-1].text == texts.STALE
    assert len(_dests(app)) == 1
    # a confirmation button from an earlier, abandoned registration cannot confirm a newer one
    other = CHAT - 7
    await _start_registration(app, dp, bot, session, chat=other)
    await dp.feed_update(bot, message_update(ADMIN_1, "دو"))
    await dp.feed_update(bot, callback_update(ADMIN_1, ok))
    assert session.calls("AnswerCallbackQuery")[-1].text == texts.STALE
    assert len(_dests(app)) == 1
    await dp.feed_update(bot, callback_update(ADMIN_1, _cb(session, "ds:ok:")))
    assert [d[:2] for d in _dests(app)] == [(CHAT, "یک"), (other, "دو")]


async def test_DELTA04_registration_then_immediately_another_admin_operation(app, dp, bot_session):
    bot, session = bot_session
    await _start_registration(app, dp, bot, session)
    await dp.feed_update(bot, callback_update(ADMIN_1, _cb(session, "ds:lt:")))
    await dp.feed_update(bot, callback_update(ADMIN_1, _cb(session, "ds:ok:")))
    assert await ctx(dp, ADMIN_1).get_state() is None
    await press(dp, bot, ADMIN_1, "مدیران محتوا")
    await dp.feed_update(bot, callback_update(ADMIN_1, "ca:new:0:1:a"))
    await dp.feed_update(bot, message_update(ADMIN_1, str(AUTHOR)))
    await dp.feed_update(bot, message_update(ADMIN_1, "نویسنده"))
    assert app.admins.list("a", 1).total == 1
    # post-registration rename still works and the registered destination is otherwise unchanged
    dest = app.destinations.list("a", 1).items[0]
    app.destinations.rename(ADMIN_1, dest.id, "تغییر بعدی")
    assert _dests(app) == [(CHAT, "تغییر بعدی", "کانال تست")]
