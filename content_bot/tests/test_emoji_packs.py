from __future__ import annotations

import json

from sqlalchemy import select

from conbot.app import AppContext
from conbot.config import DEFAULT_UI_EMOJI_PACK
from conbot.database import Database
from conbot.models import EmojiPack, PackEmoji, UiPackSetting
from tests.conftest import ADMIN_1, AUTHOR
from tests.fakes import FakeSender, StickerRegistry, sticker_set
from tests.tg import (
    callback_update,
    last_markup,
    last_reply_keyboard,
    message_update,
    texts_sent,
)


def _reg(session):
    return StickerRegistry(session)


async def _register_pack(app, dp, bot, name, emojis, adaptive=False):
    await dp.feed_update(bot, callback_update(ADMIN_1, "pk:new:0:1:a"))
    await dp.feed_update(bot, message_update(ADMIN_1, f"https://t.me/addemoji/{name}"))
    await dp.feed_update(bot, callback_update(ADMIN_1, "pk:ok:0:1:a"))


async def test_register_real_pack_with_preview_samples(app, dp, bot_session):
    bot, session = bot_session
    reg = _reg(session)
    reg.put(sticker_set("happy", [("101", "😀"), ("102", "❤️"), ("103", "😀")]))
    await dp.feed_update(bot, callback_update(ADMIN_1, "pk:new:0:1:a"))
    await dp.feed_update(bot, message_update(ADMIN_1, "https://t.me/addemoji/happy"))
    preview = texts_sent(session)[-1]
    assert '<tg-emoji emoji-id="101">😀</tg-emoji>' in preview
    assert app.packs.list("a", 1).total == 0
    await dp.feed_update(bot, callback_update(ADMIN_1, "pk:ok:0:1:a"))
    view = app.packs.list("a", 1).items[0]
    assert (view.short_name, view.kind, view.emoji_count) == ("happy", "non_adaptive", 3)
    # duplicate Unicode inside a registered pack: deterministic first-position mapping
    assert app.packs.mapping(view.id) == {"😀": "101", "❤": "102"}
    session.clear()
    await _register_pack(app, dp, bot, "happy", [])
    assert any("قبلاً ثبت" in t for t in texts_sent(session))


async def test_reject_non_custom_and_mixed_packs(app, dp, bot_session):
    bot, session = bot_session
    reg = _reg(session)
    reg.put(sticker_set("regular", [("1", "😀")], kind="regular"))
    from aiogram.types import StickerSet

    from tests.fakes import sticker

    reg.put(StickerSet(name="mixed", title="m", sticker_type="custom_emoji",
                       stickers=[sticker("1", "😀"), sticker("2", "😁", adaptive=True)]))
    for name, needle in (("regular", "سفارشی نیست"), ("mixed", "ترکیبی"), ("missing", "یافت نشد")):
        session.clear()
        await dp.feed_update(bot, callback_update(ADMIN_1, "pk:new:0:1:a"))
        await dp.feed_update(bot, message_update(ADMIN_1, f"https://t.me/addemoji/{name}"))
        assert any(needle in t for t in texts_sent(session)), name
    assert app.packs.list("a", 1).total == 0


async def test_pack_lifecycle_rename_default_remove_preserves_history(app, dp, bot_session):
    bot, session = bot_session
    reg = _reg(session)
    reg.put(sticker_set("p1", [("1", "😀")]))
    await _register_pack(app, dp, bot, "p1", [])
    pid = app.packs.list("a", 1).items[0].id
    await dp.feed_update(bot, callback_update(ADMIN_1, f"pk:df:{pid}:1:a"))
    assert app.packs.get(pid).is_default
    await dp.feed_update(bot, callback_update(ADMIN_1, f"pk:rn:{pid}:1:a"))
    await dp.feed_update(bot, message_update(ADMIN_1, "برچسب جدید"))
    assert app.packs.get(pid).label == "برچسب جدید"
    await dp.feed_update(bot, callback_update(ADMIN_1, f"pk:st:{pid}:1:i"))
    assert app.packs.get(pid).status == "inactive" and not app.packs.get(pid).is_default
    await dp.feed_update(bot, callback_update(ADMIN_1, f"pk:rmy:{pid}:1:a"))
    assert app.packs.get(pid).status == "removed"
    with app.db.tx() as s:
        assert s.scalar(select(PackEmoji.custom_emoji_id).where(PackEmoji.pack_id == pid)) == "1"


def _entry_ids(app, build_id):
    from conbot.models import PackBuildEntry

    with app.db.tx() as s:
        return {r.custom_emoji_id: r.id for r in s.scalars(select(PackBuildEntry).where(
            PackBuildEntry.build_id == build_id))}


async def test_builder_full_flow_with_conflict_resolution(app, dp, bot_session):
    """F04: sources are given as links (no prior registration); only the result is registered."""
    bot, session = bot_session
    reg = _reg(session)
    reg.put(sticker_set("srcA", [("11", "😀"), ("12", "😎")]))
    reg.put(sticker_set("srcB", [("21", "😀"), ("22", "🔥")]))
    reg.put(sticker_set("ad", [("31", "⭐")], adaptive=True))
    await dp.feed_update(bot, callback_update(ADMIN_1, "pb:new:0:0:1"))
    build = app.builder.latest_open(ADMIN_1)
    # several links in one message, one per line; adaptive source rejected after the first fixes the kind
    await dp.feed_update(bot, message_update(ADMIN_1, "https://t.me/addemoji/srcA\nt.me/addemoji/srcB\nad"))
    state = app.builder.get(ADMIN_1, build.id)
    assert [n for n, _t, _c in state.sources] == ["srcA", "srcB"] and state.kind == "non_adaptive"
    assert "ترکیب پک‌های تطبیقی" in texts_sent(session)[-1]
    assert app.packs.list("a", 1).total == 0  # sources are NOT registered
    await dp.feed_update(bot, callback_update(ADMIN_1, f"pb:pg:{build.id}:0:1"))
    rows = _entry_ids(app, build.id)
    keyboard = last_markup(session)
    # U10: each selection button is the source custom emoji itself, with the stable entry id as callback
    toggles = [b for row in keyboard.inline_keyboard for b in row if (b.callback_data or "").startswith("pb:te:")]
    assert {b.icon_custom_emoji_id for b in toggles} == {"11", "12", "21", "22"}
    assert all(b.callback_data == f"pb:te:{build.id}:{rows[b.icon_custom_emoji_id]}:1" for b in toggles)
    assert all(b.style is None for b in toggles) and "۱." not in texts_sent(session)[-1]
    for cid in ("11", "12", "21", "22"):
        await dp.feed_update(bot, callback_update(ADMIN_1, f"pb:te:{build.id}:{rows[cid]}:1"))
    toggles = [b for row in last_markup(session).inline_keyboard for b in row
               if (b.callback_data or "").startswith("pb:te:")]
    assert all(b.style == "primary" for b in toggles)  # selected state visible
    assert len(app.builder.get(ADMIN_1, build.id).selected) == 4
    await dp.feed_update(bot, callback_update(ADMIN_1, f"pb:nx:{build.id}:0:1"))
    assert "تداخل" in texts_sent(session)[-1]
    await dp.feed_update(bot, callback_update(ADMIN_1, f"pb:go:{build.id}:0:1"))
    assert app.builder.get(ADMIN_1, build.id).status == "draft"  # blocked: unresolved + no identity
    await dp.feed_update(bot, callback_update(ADMIN_1, f"pb:rs:{build.id}:{rows['21']}:1"))
    await dp.feed_update(bot, message_update(ADMIN_1, "پک من"))
    await dp.feed_update(bot, message_update(ADMIN_1, "mypack"))
    assert "mypack_by_conbot_test_bot" in texts_sent(session)[-1]
    await dp.feed_update(bot, callback_update(ADMIN_1, f"pb:go:{build.id}:0:1"))
    final = app.builder.get(ADMIN_1, build.id)
    assert final.status == "created", final.last_error
    created = session.calls("CreateNewStickerSet")
    assert len(created) == 1 and created[0].user_id == app.settings.premium_pack_owner_id
    assert created[0].sticker_type == "custom_emoji" and created[0].needs_repainting is False
    built = app.packs.get(final.result_pack_id)
    assert built.short_name == "mypack_by_conbot_test_bot" and built.origin == "built" and built.emoji_count == 4
    assert [p.short_name for p in app.packs.list("a", 1).items] == ["mypack_by_conbot_test_bot"]
    assert _entry_ids(app, build.id) == {}  # builder-scoped source metadata cleaned up
    mapping = app.packs.mapping(built.id)
    new_set = reg.sets["mypack_by_conbot_test_bot"]
    assert mapping["😀"] == new_set.stickers[2].custom_emoji_id
    assert set(mapping) == {"😀", "😎", "🔥"}


async def _link_build(app, bot, reg, name, emojis):
    reg.put(sticker_set(name, emojis))
    build = app.builder.start(ADMIN_1)
    report = await app.builder.add_links(bot, ADMIN_1, build.id, name)
    assert report.errors == []
    return build


async def test_builder_safe_retry_and_large_sets(app, dp, bot_session):
    bot, session = bot_session
    reg = _reg(session)
    build = await _link_build(app, bot, reg, "big", [(str(500 + i), chr(0x1F600 + i)) for i in range(60)])
    for i in sorted(_entry_ids(app, build.id).values()):
        app.builder.toggle_emoji(ADMIN_1, build.id, i)
    app.builder.set_identity(ADMIN_1, build.id, title="Big", short_name="bigpack", bot_username="conbot_test_bot")
    reg.fail_add_once = True
    first = await app.builder.create(bot, ADMIN_1, build.id)
    assert first.status == "failed" and first.created_set and first.added_count == 50
    assert len(_entry_ids(app, build.id)) == 60  # kept for the retry
    second = await app.builder.create(bot, ADMIN_1, build.id)
    assert second.status == "created"
    assert len(session.calls("CreateNewStickerSet")) == 1
    assert len(reg.sets["bigpack_by_conbot_test_bot"].stickers) == 60


async def test_builder_verification_mismatch_fails_without_registering(app, dp, bot_session):
    bot, session = bot_session
    reg = _reg(session)
    build = await _link_build(app, bot, reg, "v", [("1", "😀"), ("2", "😎")])
    for i in _entry_ids(app, build.id).values():
        app.builder.toggle_emoji(ADMIN_1, build.id, i)
    app.builder.set_identity(ADMIN_1, build.id, title="V", short_name="vpack", bot_username="conbot_test_bot")
    original = reg.create

    def broken(method):
        original(method)
        reg.sets[method.name].stickers.pop()
        return True

    session.responders["CreateNewStickerSet"] = broken
    result = await app.builder.create(bot, ADMIN_1, build.id)
    assert result.status == "failed" and result.last_error == "verification_mismatch"
    assert app.packs.list("a", 1).total == 0


# ---- UI pack ---------------------------------------------------------------------------------
async def test_ui_pack_command_restricted_to_main_admin(app, dp, bot_session):
    bot, session = bot_session
    app.admins.register(ADMIN_1, AUTHOR, "الف")
    await dp.feed_update(bot, message_update(AUTHOR, "/set-new-botui-emoji-pack"))
    assert not any("آیکون‌های ربات" in t for t in texts_sent(session))
    await dp.feed_update(bot, message_update(ADMIN_1, "/set-new-botui-emoji-pack", chat_type="supergroup"))
    assert not any("آیکون‌های ربات" in t for t in texts_sent(session))
    await dp.feed_update(bot, message_update(ADMIN_1, "/set-new-botui-emoji-pack"))
    assert any("آیکون‌های ربات" in t for t in texts_sent(session))


async def test_ui_pack_preview_confirm_invalid_reset_restart(app, dp, bot_session, settings):
    bot, session = bot_session
    reg = _reg(session)
    reg.put(sticker_set(DEFAULT_UI_EMOJI_PACK.rsplit("/", 1)[-1], [("900", "🏠"), ("901", "📊")]))
    reg.put(sticker_set("newicons", [("800", "🏠"), ("801", "✅"), ("802", "❌")]))
    reg.put(sticker_set("content", [("700", "🏠")]))
    await _register_pack(app, dp, bot, "content", [])
    await app.ui_pack.load(bot)
    assert app.theme.custom_icon("home") == "900" and app.theme.custom_icon("status") == "901"
    # invalid link leaves the active pack unchanged
    await dp.feed_update(bot, message_update(ADMIN_1, "/set-new-botui-emoji-pack"))
    await dp.feed_update(bot, message_update(ADMIN_1, "https://t.me/addemoji/doesnotexist"))
    assert any("بدون تغییر" in t for t in texts_sent(session))
    assert app.theme.custom_icon("home") == "900"
    await dp.feed_update(bot, message_update(ADMIN_1, "https://t.me/addemoji/newicons"))
    assert app.theme.custom_icon("home") == "900"  # preview does not apply
    await dp.feed_update(bot, callback_update(ADMIN_1, "ui:confirm"))
    assert app.theme.custom_icon("home") == "800" and app.theme.custom_icon("confirm") == "801"
    assert app.theme.custom_icon("status") == "901"  # missing icon -> default pack fallback
    assert app.theme.custom_icon("jobs") is None and app.theme.unicode_icon("jobs") == "🗓"
    # menus refreshed immediately with the new pack; styles restrained and valid
    home = last_reply_keyboard(session)  # U01: persistent Reply Keyboard with the active UI pack icons
    icons = [b.icon_custom_emoji_id for row in home.keyboard for b in row]
    assert "901" in icons
    assert all(b.style is None for row in home.keyboard for b in row)  # navigation: default appearance
    # restart: a fresh process loads the persisted pack
    db2 = Database(settings.database_url)
    app2 = AppContext.build(settings, db=db2, sender=FakeSender())
    await app2.ui_pack.load(None)
    assert app2.theme.custom_icon("home") == "800" and app2.theme.custom_icon("status") == "901"
    # content packs untouched
    with app.db.tx() as s:
        assert [p.short_name for p in s.scalars(select(EmojiPack))] == ["content"]
        assert json.loads(s.get(UiPackSetting, 1).mapping_json)["home"] == "800"
    await dp.feed_update(bot, message_update(ADMIN_1, "/set-new-botui-emoji-pack"))
    await dp.feed_update(bot, callback_update(ADMIN_1, "ui:reset"))
    assert app.theme.custom_icon("home") == "900"
    db2.dispose()


async def test_stale_ui_confirm_is_neutral(app, dp, bot_session):
    bot, session = bot_session
    await dp.feed_update(bot, callback_update(ADMIN_1, "ui:confirm"))
    assert session.calls("AnswerCallbackQuery")[-1].text


async def test_icon_fallback_middleware_retries_with_unicode(app, bot_session):
    from aiogram.exceptions import TelegramBadRequest

    from conbot.bot.icon_fallback import IconFallbackMiddleware
    from conbot.bot.ui import button, markup

    bot, session = bot_session
    bot.session.middleware(IconFallbackMiddleware(app.theme))
    app.theme.replace({"home": "555"})
    session.failures["SendMessage"] = [TelegramBadRequest(method=None, message="ICON_INVALID")]
    await bot.send_message(1, "x", reply_markup=markup([[button(app.theme, "خانه", "n:home", icon="home")]]))
    sent = session.calls("SendMessage")
    assert len(sent) == 2
    retried = sent[-1].reply_markup.inline_keyboard[0][0]
    assert retried.icon_custom_emoji_id is None and retried.text.startswith("🏠")
