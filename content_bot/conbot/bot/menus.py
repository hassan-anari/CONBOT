"""Role-specific home menus.

Home screens use a persistent Telegram Reply Keyboard (one per role). Internal pages keep Inline Keyboards.
A Reply Keyboard press arrives as an ordinary text message, so menu routing is explicit and role-checked:
a label only resolves to an entry of the actor's OWN role (a Content Admin typing a Main Admin label gets
nothing from it), and the menu router runs before every workflow input handler so a menu press is never
consumed as content, a link, an ID or another workflow value.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Awaitable, Callable

from aiogram.types import InlineKeyboardButton, KeyboardButton, ReplyKeyboardMarkup

from conbot.bot import texts
from conbot.bot.cb import Nav
from conbot.bot.ui import button, icon_html
from conbot.services.access import Actor

Action = Callable[..., Awaitable[None]]  # action(message, app, actor, state)


@dataclass(frozen=True)
class MenuEntry:
    order: int
    key: str
    label: str
    icon: str
    action: Action


# Feature modules register their home-menu entries here.
MAIN_ADMIN_ENTRIES: list[MenuEntry] = []
CONTENT_ADMIN_ENTRIES: list[MenuEntry] = []


def _register(target: list[MenuEntry], entry: MenuEntry) -> None:
    target[:] = [e for e in target if e.key != entry.key] + [entry]
    target.sort(key=lambda e: e.order)


def register_main_admin_entry(order: int, key: str, label: str, icon: str, action: Action) -> None:
    _register(MAIN_ADMIN_ENTRIES, MenuEntry(order, key, label, icon, action))


def register_content_admin_entry(order: int, key: str, label: str, icon: str, action: Action) -> None:
    _register(CONTENT_ADMIN_ENTRIES, MenuEntry(order, key, label, icon, action))


def entries_for(actor: Actor) -> list[MenuEntry]:
    if actor.is_main_admin:
        return MAIN_ADMIN_ENTRIES
    if actor.is_content_admin:
        return CONTENT_ADMIN_ENTRIES
    return []


def home_text(app, actor: Actor) -> str:
    if actor.is_main_admin:
        return texts.MAIN_ADMIN_HOME_INTRO.format(icon=icon_html(app.theme, "settings"))
    return texts.CONTENT_ADMIN_HOME_INTRO.format(icon=icon_html(app.theme, "new_content"))


def reply_button(theme, label: str, icon: str) -> KeyboardButton:
    custom = theme.custom_icon(icon)
    if custom:
        return KeyboardButton(text=label, icon_custom_emoji_id=custom)
    return KeyboardButton(text=f"{theme.unicode_icon(icon)} {label}")


def home_keyboard(app, actor: Actor) -> ReplyKeyboardMarkup:
    buttons = [reply_button(app.theme, e.label, e.icon) for e in entries_for(actor)]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    return ReplyKeyboardMarkup(keyboard=rows, is_persistent=True, resize_keyboard=True,
                               input_field_placeholder=texts.MENU_PLACEHOLDER)


def match_entry(actor: Actor, text: str | None) -> MenuEntry | None:
    """Resolve a Reply Keyboard press. Accepts the bare label (custom-emoji icon is not part of the text)
    and the ordinary-emoji fallback form "<icon> <label>". Only the actor's own role entries match."""
    value = " ".join((text or "").split())
    if not value or value.startswith("/"):
        return None
    for entry in entries_for(actor):
        if value == entry.label:
            return entry
        head, _, tail = value.partition(" ")
        if tail == entry.label and len(head) <= 8 and not any(ch.isalnum() for ch in head):
            return entry
    return None


def back_home_row(app) -> list[InlineKeyboardButton]:
    return [button(app.theme, texts.BTN_HOME, Nav(to="home").pack(), icon="home")]


def pager_row(app, make: Callable[[int], str], page: int, pages: int) -> list[InlineKeyboardButton]:
    row: list[InlineKeyboardButton] = []
    if page > 1:
        row.append(button(app.theme, texts.BTN_PREV, make(page - 1), icon="prev"))
    if page < pages:
        row.append(button(app.theme, texts.BTN_NEXT, make(page + 1), icon="next"))
    return row
