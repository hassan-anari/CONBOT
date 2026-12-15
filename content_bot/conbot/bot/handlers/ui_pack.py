"""`set-new-botui-emoji-pack`: Main Admin private chat only. Invalid input never changes the active pack."""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from conbot.bot import texts
from conbot.bot.cb import Nav, UiPackCb
from conbot.bot.filters import MainAdminOnly
from conbot.bot.handlers.admin_management import error_text
from conbot.bot.menus import home_keyboard, home_text
from conbot.bot.middlewares import respond
from conbot.bot.states import UiPackFlow
from conbot.bot.ui import DANGER, PRIMARY, SUCCESS, UiTheme, button, markup
from conbot.emoji import tg_emoji
from conbot.errors import DomainError
from conbot.formatting import fa
from conbot.services.access import Actor

router = Router(name="ui_pack")
router.message.filter(MainAdminOnly())
router.callback_query.filter(MainAdminOnly())

COMMAND_TEXTS = {"/set-new-botui-emoji-pack", "set-new-botui-emoji-pack"}


@router.message(F.text.func(lambda t: (t or "").strip().split("@")[0] in COMMAND_TEXTS))
async def command(message: Message, app, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(UiPackFlow.waiting_link)
    await message.answer(texts.UI_ASK_LINK, reply_markup=markup([
        [button(app.theme, texts.BTN_RESET_DEFAULT, UiPackCb(a="reset").pack(), icon="refresh")],
        [button(app.theme, texts.BTN_CANCEL, Nav(to="cancel").pack(), icon="cancel", style=DANGER)]]))


@router.message(UiPackFlow.waiting_link)
async def link_received(message: Message, bot: Bot, app, state: FSMContext) -> None:
    try:
        short_name, mapping = await app.ui_pack.validate(bot, message.text or "")
    except DomainError as exc:
        await message.answer(texts.UI_INVALID + "\n" + error_text(exc))
        return
    await state.update_data(ui_short_name=short_name, ui_mapping=mapping)
    await state.set_state(UiPackFlow.preview)
    lines = "\n".join(f"{tg_emoji(cid, '⭐')} {key}" for key, cid in mapping.items())
    preview_theme = UiTheme(active=mapping, fallback=app.theme.fallback)
    await message.answer(texts.UI_PREVIEW.format(count=fa(len(mapping)), lines=lines), reply_markup=markup([
        [button(preview_theme, texts.BTN_CONFIRM, UiPackCb(a="confirm").pack(), icon="confirm", style=SUCCESS),
         button(preview_theme, texts.BTN_CANCEL, Nav(to="cancel").pack(), icon="cancel", style=DANGER)],
        [button(preview_theme, texts.BTN_HOME, Nav(to="home").pack(), icon="home", style=PRIMARY)]]))


@router.callback_query(UiPackFlow.preview, UiPackCb.filter(F.a == "confirm"))
async def confirm(callback: CallbackQuery, actor: Actor, app, state: FSMContext) -> None:
    data = await state.get_data()
    await state.clear()
    if not data.get("ui_short_name"):
        await callback.answer(texts.STALE)
        return
    app.ui_pack.apply(actor.telegram_user_id, data["ui_short_name"], data["ui_mapping"])
    await callback.answer(texts.UI_APPLIED)
    await respond(callback, texts.UI_APPLIED + "\n\n" + home_text(actor), home_keyboard(app, actor))


@router.callback_query(UiPackCb.filter(F.a == "reset"))
async def reset(callback: CallbackQuery, actor: Actor, app, state: FSMContext) -> None:
    await state.clear()
    app.ui_pack.reset(actor.telegram_user_id)
    await callback.answer(texts.UI_RESET_DONE)
    await respond(callback, texts.UI_RESET_DONE + "\n\n" + home_text(actor), home_keyboard(app, actor))


@router.callback_query(UiPackCb.filter(F.a == "confirm"))
async def stale_confirm(callback: CallbackQuery) -> None:
    await callback.answer(texts.STALE)
