from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy import text

from conbot.bot import texts
from conbot.bot.cb import Nav
from conbot.bot.menus import home_keyboard, home_text
from conbot.bot.middlewares import respond
from conbot.bot.ui import PRIMARY, button, markup
from conbot.services.access import Actor

router = Router(name="common")


@router.message(CommandStart())
@router.message(Command("menu"))
async def start(message: Message, actor: Actor, app, state: FSMContext) -> None:
    await state.clear()
    await message.answer(home_text(actor), reply_markup=home_keyboard(app, actor))


@router.callback_query(Nav.filter(F.to == "home"))
async def go_home(callback: CallbackQuery, actor: Actor, app, state: FSMContext) -> None:
    await state.clear()
    await callback.answer()
    await respond(callback, home_text(actor), home_keyboard(app, actor))


@router.callback_query(Nav.filter(F.to == "cancel"))
async def cancel_flow(callback: CallbackQuery, actor: Actor, app, state: FSMContext) -> None:
    await state.clear()
    await callback.answer(texts.CANCELLED_FLOW)
    await respond(callback, home_text(actor), home_keyboard(app, actor))


@router.message(Command("cancel"))
async def cancel_command(message: Message, actor: Actor, app, state: FSMContext) -> None:
    await state.clear()
    await message.answer(texts.CANCELLED_FLOW, reply_markup=home_keyboard(app, actor))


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
            rows.append(("Redis", texts.STATUS_OK))
        except Exception:
            rows.append(("Redis", texts.STATUS_FAIL))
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


@router.callback_query(Nav.filter(F.to == "status"))
async def system_status(callback: CallbackQuery, actor: Actor, app) -> None:
    if not actor.is_main_admin:
        await callback.answer(texts.DENIED)
        return
    await callback.answer()
    rows = await collect_status(app)
    body = "\n".join(f"• {name}: {value}" for name, value in rows)
    kb = markup([[button(app.theme, texts.BTN_REFRESH, Nav(to="status").pack(), icon="refresh"),
                  button(app.theme, texts.BTN_HOME, Nav(to="home").pack(), icon="home", style=PRIMARY)]])
    await respond(callback, f"<b>{texts.SYSTEM_STATUS_TITLE}</b>\n{body}", kb)


fallback_router = Router(name="fallback")


@fallback_router.callback_query()
async def unknown_callback(callback: CallbackQuery) -> None:
    """Forged, foreign-role or outdated callback data: neutral, no state change."""
    await callback.answer(texts.STALE)
