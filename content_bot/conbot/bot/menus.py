from __future__ import annotations

from typing import Callable

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from conbot.bot import texts
from conbot.bot.cb import Nav
from conbot.bot.ui import PRIMARY, button, markup
from conbot.services.access import Actor

# Feature modules register their home-menu entries here: (order, builder(app) -> button).
MAIN_ADMIN_ENTRIES: list[tuple[int, Callable]] = []
CONTENT_ADMIN_ENTRIES: list[tuple[int, Callable]] = []


def register_main_admin_entry(order: int, builder: Callable) -> None:
    MAIN_ADMIN_ENTRIES.append((order, builder))
    MAIN_ADMIN_ENTRIES.sort(key=lambda item: item[0])


def register_content_admin_entry(order: int, builder: Callable) -> None:
    CONTENT_ADMIN_ENTRIES.append((order, builder))
    CONTENT_ADMIN_ENTRIES.sort(key=lambda item: item[0])


def home_text(actor: Actor) -> str:
    return f"<b>{texts.MAIN_ADMIN_HOME if actor.is_main_admin else texts.CONTENT_ADMIN_HOME}</b>"


def home_keyboard(app, actor: Actor) -> InlineKeyboardMarkup:
    entries = MAIN_ADMIN_ENTRIES if actor.is_main_admin else CONTENT_ADMIN_ENTRIES
    buttons: list[InlineKeyboardButton] = [builder(app) for _, builder in entries]
    if actor.is_main_admin:
        buttons.append(button(app.theme, texts.BTN_STATUS, Nav(to="status").pack(), icon="status"))
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    return markup(rows)


def back_home_row(app) -> list[InlineKeyboardButton]:
    return [button(app.theme, texts.BTN_HOME, Nav(to="home").pack(), icon="home", style=PRIMARY)]


def pager_row(app, make: Callable[[int], str], page: int, pages: int) -> list[InlineKeyboardButton]:
    row: list[InlineKeyboardButton] = []
    if page > 1:
        row.append(button(app.theme, texts.BTN_PREV, make(page - 1), icon="prev", style=PRIMARY))
    if page < pages:
        row.append(button(app.theme, texts.BTN_NEXT, make(page + 1), icon="next", style=PRIMARY))
    return row
