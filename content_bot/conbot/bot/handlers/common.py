from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import BaseFilter, Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy import text

from conbot.bot import texts
from conbot.bot.cb import Nav
from conbot.bot.menus import home_keyboard, home_text, match_entry
from conbot.bot.middlewares import respond
from conbot.bot.ui import button, line, markup, titled
from conbot.services.access import Actor

LOGGER = logging.getLogger("conbot.workflow")
router = Router(name="common")

# Reset semantics (S02-S04): leaving a temporary interaction clears ONLY that user's FSM state/data and the
# temporary resources the interaction owns: an unsubmitted draft (status draft -> abandoned), the author's
# albums still being collected (so delayed parts cannot reopen it), and a Main Admin's unstarted pack builder
# draft with its builder-scoped source entries. Submitted/scheduled content, reviews, handoffs, Sender jobs,
# publication results and audit history are never touched. No broad Redis key deletion.


async def reset_workflow(app, actor: Actor, state: FSMContext, chat_id: int | None = None) -> None:
    data = await state.get_data()
    try:
        if actor.is_content_admin:
            if data.get("content_id"):
                try:
                    app.content.abandon(actor.content_admin_id, int(data["content_id"]))  # drafts only
                except Exception:  # not the author's / already moved on: nothing to clean
                    LOGGER.debug("no draft to abandon")
            albums = getattr(app, "albums", None)
            if albums is not None:
                albums.abandon_collecting(actor.telegram_user_id)
        if actor.is_main_admin:
            builder = getattr(app, "builder", None)
            if builder is not None:
                builder.abandon_unstarted(actor.telegram_user_id)
    finally:
        await state.clear()


async def send_home(message: Message, app, actor: Actor, prefix: str | None = None) -> None:
    body = home_text(app, actor)
    if prefix:
        body = f"{prefix}\n\n{body}"
    await message.answer(body, reply_markup=home_keyboard(app, actor))


@router.message(CommandStart())
@router.message(Command("menu"))
async def start(message: Message, actor: Actor, app, state: FSMContext) -> None:
    await reset_workflow(app, actor, state)
    await send_home(message, app, actor)


@router.message(Command("cancel"))
async def cancel_command(message: Message, actor: Actor, app, state: FSMContext) -> None:
    active = await state.get_state() is not None
    await reset_workflow(app, actor, state)
    await send_home(message, app, actor, texts.CANCELLED_FLOW if active else texts.NOTHING_TO_CANCEL)


class MenuLabel(BaseFilter):
    """Matches only a home-menu label of the actor's own role; injects ``menu_entry``."""

    async def __call__(self, message: Message, actor: Actor | None = None):
        if actor is None or message.media_group_id:
            return False
        entry = match_entry(actor, message.text)
        return {"menu_entry": entry} if entry is not None else False


@router.message(F.text, MenuLabel())
async def menu_press(message: Message, actor: Actor, app, state: FSMContext, menu_entry) -> None:
    """Persistent Reply Keyboard routing. Runs before every workflow input handler."""
    entry = menu_entry
    await reset_workflow(app, actor, state)
    await entry.action(message, app, actor, state)


@router.callback_query(Nav.filter(F.to == "home"))
async def go_home(callback: CallbackQuery, actor: Actor, app, state: FSMContext) -> None:
    await reset_workflow(app, actor, state)
    await callback.answer()
    await _close_inline(callback)
    if isinstance(callback.message, Message):
        await send_home(callback.message, app, actor)


@router.callback_query(Nav.filter(F.to == "cancel"))
async def cancel_flow(callback: CallbackQuery, actor: Actor, app, state: FSMContext) -> None:
    await reset_workflow(app, actor, state)
    await callback.answer(texts.CANCELLED_FLOW)
    await _close_inline(callback)
    if isinstance(callback.message, Message):
        await send_home(callback.message, app, actor, texts.CANCELLED_FLOW)


async def home_after(callback: CallbackQuery, app, actor: Actor, prefix: str | None = None) -> None:
    """Finish an internal-page operation: close its inline keyboard and show the role home again."""
    await _close_inline(callback)
    if isinstance(callback.message, Message):
        await send_home(callback.message, app, actor, prefix)


async def _close_inline(callback: CallbackQuery) -> None:
    """Remove the inline keyboard of the screen being left (its buttons would be stale anyway)."""
    if isinstance(callback.message, Message) and callback.message.reply_markup is not None:
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            LOGGER.debug("could not remove inline keyboard")


async def collect_status(app) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    try:
        with app.db.tx() as s:
            s.execute(text("SELECT 1"))
        rows.append(("پایگاه داده", texts.STATUS_OK))
    except Exception:
        rows.append(("پایگاه داده", texts.STATUS_FAIL))
    redis = app.services.get("redis")
    if redis is not None:
        try:
            await redis.ping()
            rows.append(("سرویس کش", texts.STATUS_OK))
        except Exception:
            rows.append(("سرویس کش", texts.STATUS_FAIL))
    if app.sender is not None:
        try:
            status = await app.sender.account_status()
            rows.append(("سرویس ارسال", texts.STATUS_OK))
            rows.append(("حساب ارسال‌کننده", texts.STATUS_OK if status.get("ready") else texts.STATUS_FAIL))
            rows.append(("پریمیوم", texts.STATUS_OK if status.get("premium_ready") else texts.STATUS_FAIL))
        except Exception:
            rows.append(("سرویس ارسال", texts.STATUS_FAIL))
    for provider in app.services.get("status_providers", []):
        rows.extend(await provider(app))
    return rows


async def show_status(event, app) -> None:
    rows = await collect_status(app)
    body = "\n".join(line(app.theme, "on" if value == texts.STATUS_OK else "off", name, value)
                     for name, value in rows)
    kb = markup([[button(app.theme, texts.BTN_REFRESH, Nav(to="status").pack(), icon="refresh")]])
    await respond(event, f"{titled(app.theme, 'status', texts.SYSTEM_STATUS_TITLE)}\n\n{body}", kb)


@router.callback_query(Nav.filter(F.to == "status"))
async def system_status(callback: CallbackQuery, actor: Actor, app) -> None:
    if not actor.is_main_admin:
        await callback.answer(texts.DENIED)
        return
    await callback.answer()
    await show_status(callback, app)


async def _status_action(message: Message, app, actor: Actor, state: FSMContext) -> None:
    await show_status(message, app)


from conbot.bot.menus import register_main_admin_entry  # noqa: E402

register_main_admin_entry(70, "status", texts.BTN_STATUS, "status", _status_action)


fallback_router = Router(name="fallback")


@fallback_router.callback_query()
async def unknown_callback(callback: CallbackQuery) -> None:
    """Forged, foreign-role or outdated callback data: neutral, no state change."""
    await callback.answer(texts.STALE)


@fallback_router.message()
async def unexpected_message(message: Message, actor: Actor, app, state: FSMContext) -> None:
    """S01: no authorized message is ever dropped silently. Nothing is created or changed here: the user
    gets a neutral hint for the step they are in (and the persistent home keyboard at home)."""
    if message.media_group_id:
        seen = app.services.setdefault("hinted_media_groups", {})
        key = (message.chat.id, str(message.media_group_id))
        if key in seen:
            return
        if len(seen) > 1000:
            seen.clear()
        seen[key] = True
    current = await state.get_state()
    if current is None:
        hint = texts.HINT_HOME_CONTENT if actor.is_content_admin else texts.HINT_HOME_ADMIN
        await message.answer(hint, reply_markup=home_keyboard(app, actor))
        return
    await message.answer(texts.HINT_IN_WORKFLOW)
