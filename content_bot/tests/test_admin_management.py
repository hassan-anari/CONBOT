from __future__ import annotations

import json

from sqlalchemy import select

from conbot.models import AuditLog, ContentAdmin, Destination
from conbot.services.destinations import normalize_chat_ref
from tests.conftest import ADMIN_1, ADMIN_2, AUTHOR, AUTHOR_2, STRANGER
from tests.fakes import admin_member, full_chat, install_chats, plain_member
from tests.tg import callback_datas, callback_update, last_markup, message_update, texts_sent

CHAT = -1001234567890


async def _feed(dp, bot, *updates):
    for update in updates:
        await dp.feed_update(bot, update)


async def register_admin(dp, bot, admin=ADMIN_1, uid=AUTHOR, name="نویسنده"):
    await _feed(dp, bot, callback_update(admin, "ca:new:0:1:a"), message_update(admin, str(uid)),
                message_update(admin, name))


async def test_register_content_admin_flow_and_audit(app, dp, bot_session):
    bot, session = bot_session
    await register_admin(dp, bot)
    with app.db.tx() as s:
        row = s.scalar(select(ContentAdmin))
        assert (row.telegram_user_id, row.display_name, row.status, row.mode) == (AUTHOR, "نویسنده", "active",
                                                                                     "REVIEW_REQUIRED")
        assert s.scalar(select(AuditLog.action)) == "content_admin.register"
    # duplicate rejected, by the other (equal) Main Admin too
    session.clear()
    await register_admin(dp, bot, admin=ADMIN_2)
    assert any("قبلاً ثبت" in t for t in texts_sent(session))
    # main admin id rejected
    session.clear()
    await _feed(dp, bot, callback_update(ADMIN_1, "ca:new:0:1:a"), message_update(ADMIN_1, str(ADMIN_2)))
    assert any("مدیران اصلی" in t for t in texts_sent(session))


async def test_lifecycle_active_inactive_archive(app, dp, bot_session):
    bot, session = bot_session
    await register_admin(dp, bot)
    admin_id = app.admins.list("a", 1).items[0].id
    await dp.feed_update(bot, callback_update(ADMIN_1, f"ca:st:{admin_id}:1:i"))
    assert app.admins.get(admin_id).status == "inactive"
    # inactive content admin has no functional access
    session.clear()
    await dp.feed_update(bot, message_update(AUTHOR, "/start"))
    assert session.calls("SendMessage")[0].reply_markup is None
    await dp.feed_update(bot, callback_update(ADMIN_1, f"ca:st:{admin_id}:1:a"))
    assert app.admins.get(admin_id).status == "active"
    await dp.feed_update(bot, callback_update(ADMIN_1, f"ca:ar:{admin_id}:1:a"))
    assert app.admins.get(admin_id).status == "active"  # confirmation required
    await dp.feed_update(bot, callback_update(ADMIN_1, f"ca:ary:{admin_id}:1:a"))
    assert app.admins.get(admin_id).status == "archived"
    session.clear()
    await dp.feed_update(bot, callback_update(ADMIN_1, f"ca:st:{admin_id}:1:a"))
    assert app.admins.get(admin_id).status == "archived"  # archived is terminal; history preserved
    with app.db.tx() as s:
        actions = [a.action for a in s.scalars(select(AuditLog).order_by(AuditLog.id))]
    assert actions.count("content_admin.status") == 3


async def test_mode_toggle_audited(app, dp, bot_session):
    bot, _ = bot_session
    await register_admin(dp, bot)
    admin_id = app.admins.list("a", 1).items[0].id
    await dp.feed_update(bot, callback_update(ADMIN_1, f"ca:md:{admin_id}:1:f"))
    assert app.admins.get(admin_id).mode == "FAST_FORWARD"
    with app.db.tx() as s:
        details = json.loads(s.scalar(select(AuditLog.details_json).where(AuditLog.action == "content_admin.mode")))
    assert details == {"after": "FAST_FORWARD", "before": "REVIEW_REQUIRED"}


async def test_content_admin_cannot_use_admin_callbacks(app, dp, bot_session):
    bot, session = bot_session
    app.admins.register(ADMIN_1, AUTHOR, "نویسنده")
    session.clear()
    await dp.feed_update(bot, callback_update(AUTHOR, "ca:l:0:1:a"))
    await dp.feed_update(bot, callback_update(AUTHOR, "ds:new:0:1:a"))
    assert session.calls("EditMessageText") == [] and session.calls("SendMessage") == []
    assert all(a.text for a in session.calls("AnswerCallbackQuery"))
    await dp.feed_update(bot, callback_update(STRANGER, "ca:l:0:1:a"))
    assert session.calls("EditMessageText") == []


def test_normalize_chat_ref():
    assert normalize_chat_ref("-1001234567890") == -1001234567890
    assert normalize_chat_ref("1001234567890") == -1001234567890
    assert normalize_chat_ref("1234567890") == -1001234567890
    assert normalize_chat_ref("۱۲۳۴۵۶۷۸۹۰") == -1001234567890
    assert normalize_chat_ref("https://t.me/my_channel") == "@my_channel"
    assert normalize_chat_ref("@my_channel") == "@my_channel"


async def _register_destination(app, dp, bot, session, chat=CHAT, bot_post=True, sender_post=True):
    install_chats(session, {chat: (full_chat(chat), admin_member(bot_post))})
    app.sender.add(chat, post=sender_post)
    await _feed(dp, bot, callback_update(ADMIN_1, "ds:new:0:1:a"), message_update(ADMIN_1, str(chat)))


def _data(session, prefix: str) -> str:
    return next(d for d in callback_datas(last_markup(session)) if d.startswith(prefix))


async def _confirm_destination(dp, bot, session, label: str | None = None):
    """DELTA-04: label step (custom text or the Telegram title), then the final preview's confirmation."""
    if label is None:
        await dp.feed_update(bot, callback_update(ADMIN_1, _data(session, "ds:lt:")))
    else:
        await dp.feed_update(bot, message_update(ADMIN_1, label))
    await dp.feed_update(bot, callback_update(ADMIN_1, _data(session, "ds:ok:")))


def _no_register_controls(session) -> bool:
    return not any(d.startswith(("ds:ok:", "ds:lt:")) for d in callback_datas(last_markup(session)))


async def test_destination_registration_preview_confirm(app, dp, bot_session):
    bot, session = bot_session
    await _register_destination(app, dp, bot, session)
    preview = [t for t in texts_sent(session) if "پیش‌نمایش مقصد" in t]
    assert preview and "\u2066<code>-1001234567890</code>\u2069" in preview[0]
    assert any(d.startswith("ds:lt:") for d in callback_datas(last_markup(session)))
    with app.db.tx() as s:
        assert s.scalar(select(Destination)) is None  # nothing persisted before confirmation
    await _confirm_destination(dp, bot, session)
    view = app.destinations.list("a", 1).items[0]
    assert (view.chat_id, view.label, view.status) == (CHAT, "کانال تست", "active")
    # duplicate registration rejected
    session.clear()
    await _register_destination(app, dp, bot, session)
    assert any("قبلاً ثبت" in t for t in texts_sent(session))


async def test_insufficient_rights_rejected(app, dp, bot_session):
    bot, session = bot_session
    await _register_destination(app, dp, bot, session, bot_post=False)
    assert _no_register_controls(session)
    await dp.feed_update(bot, callback_update(ADMIN_1, "ds:ok:0:1:a"))
    assert app.destinations.list("a", 1).total == 0
    session.clear()
    await _register_destination(app, dp, bot, session, chat=-1009, sender_post=False)
    assert _no_register_controls(session)
    session.clear()
    install_chats(session, {-1008: (full_chat(-1008), plain_member())})
    app.sender.add(-1008)
    await _feed(dp, bot, callback_update(ADMIN_1, "ds:new:0:1:a"), message_update(ADMIN_1, "-1008"))
    assert _no_register_controls(session)


async def test_private_chat_rejected(app, dp, bot_session):
    bot, session = bot_session
    install_chats(session, {-5: (full_chat(-5, chat_type="private"), plain_member())})
    await _feed(dp, bot, callback_update(ADMIN_1, "ds:new:0:1:a"), message_update(ADMIN_1, "-5"))
    assert any("خصوصی" in t for t in texts_sent(session))


async def test_many_to_many_assignment_with_confirmed_revocation(app, dp, bot_session):
    bot, session = bot_session
    a1 = app.admins.register(ADMIN_1, AUTHOR, "الف").id
    a2 = app.admins.register(ADMIN_1, AUTHOR_2, "ب").id
    for chat in (CHAT, CHAT - 1):
        await _register_destination(app, dp, bot, session, chat=chat)
        await _confirm_destination(dp, bot, session)
    d1, d2 = [d.id for d in app.destinations.list("a", 1).items]
    for d in (d1, d2):
        await dp.feed_update(bot, callback_update(ADMIN_1, f"as:t:{d}:{a1}:1:d"))
    await dp.feed_update(bot, callback_update(ADMIN_1, f"as:t:{d1}:{a2}:1:c"))
    assert app.admins.assigned_destination_ids(a1) == {d1, d2}
    assert app.destinations.assigned_admin_ids(d1) == {a1, a2}
    # removal asks for confirmation first
    await dp.feed_update(bot, callback_update(ADMIN_1, f"as:t:{d1}:{a1}:1:d"))
    assert app.destinations.is_assigned(d1, a1)
    await dp.feed_update(bot, callback_update(ADMIN_1, f"as:ry:{d1}:{a1}:1:d"))
    assert not app.destinations.is_assigned(d1, a1)
    assert app.admins.eligible_targets(a1) == [(d2, CHAT - 1)]
    app.destinations.set_status(ADMIN_1, d2, "inactive")
    assert app.admins.eligible_targets(a1) == []


async def test_content_admin_never_sees_destination_data(app, dp, bot_session):
    bot, session = bot_session
    app.admins.register(ADMIN_1, AUTHOR, "الف")
    await _register_destination(app, dp, bot, session)
    await _confirm_destination(dp, bot, session)
    session.clear()
    await dp.feed_update(bot, message_update(AUTHOR, "/start"))
    for t in texts_sent(session):
        assert "1234567890" not in t and "کانال تست" not in t and "مقصد" not in t
    datas = callback_datas(last_markup(session))
    assert not any(d.startswith(("ds:", "as:", "ca:")) for d in datas)


async def test_pagination_of_admins(app, dp, bot_session):
    bot, session = bot_session
    for i in range(10):
        app.admins.register(ADMIN_1, 3000 + i, f"مدیر {i}")
    await dp.feed_update(bot, callback_update(ADMIN_1, "ca:l:0:1:a"))
    datas = callback_datas(last_markup(session))
    assert "ca:l:0:2:a" in datas and sum(d.startswith("ca:v:") for d in datas) == 8
    await dp.feed_update(bot, callback_update(ADMIN_1, "ca:l:0:2:a"))
    datas = callback_datas(last_markup(session))
    assert sum(d.startswith("ca:v:") for d in datas) == 2 and "ca:l:0:1:a" in datas
