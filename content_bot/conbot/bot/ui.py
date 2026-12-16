"""Button construction with semantic icons and restrained Bot API styles.

Icons resolve as: active UI pack custom emoji -> default UI pack -> ordinary Unicode.
Semantic color policy (owner-approved, centralized here):
- static / navigational buttons (menus, home, back, pages, refresh, details): NO style (Telegram default);
- stateful selection: selected = ``primary``, unselected = default (``select_button``);
- operations: confirm/approve/submit = ``success``; reject/delete/destructive/cancellation = ``danger``;
  ``primary`` only for a meaningful operation, never as decoration.
No arbitrary colors; only the Bot API ``style`` values; the Telegram client decides actual rendering.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

PRIMARY = "primary"
SUCCESS = "success"
DANGER = "danger"

# Semantic UI icon keys -> ordinary Unicode fallback (also the matching candidates for packs).
SEMANTIC_ICONS: dict[str, tuple[str, ...]] = {
    "home": ("🏠", "🏡"),
    "back": ("➡️", "⬅️", "◀️", "↩️"),
    "next": ("🔼", "➡️", "⏩"),
    "prev": ("🔽", "⬅️", "⏪"),
    "confirm": ("✅", "✔️", "☑️"),
    "cancel": ("❌", "✖️", "🚫"),
    "reject": ("⛔️", "❌", "🚫"),
    "approve": ("✅", "👍", "✔️"),
    "status": ("📊", "📈", "ℹ️"),
    "packs": ("🙂", "😊", "🎨"),
    "destinations": ("📢", "📣", "📡"),
    "admins": ("💬", "👤", "🧑‍💻"),
    "review": ("📝", "🔍", "👀"),
    "jobs": ("🗓", "📅", "⏰"),
    "history": ("✉️", "🗂", "📚"),
    "new_content": ("✍️", "📝", "➕"),
    "add": ("➕", "🆕", "✳️"),
    "edit": ("✏️", "📝", "🖊"),
    "delete": ("🗑", "❌", "🚮"),
    "schedule": ("🔜", "🕒", "📅"),
    "now": ("⚡️", "🚀", "▶️"),
    "settings": ("⚙️", "🛠", "🔧"),
    "on": ("🟢", "✅", "🔛"),
    "off": ("🔴", "⏸️", "⛔️"),
    "archive": ("📎", "📦", "🗃"),
    "pending": ("⏳", "⌛️", "🕒"),
    "done": ("✅", "🏁", "✔️"),
    "refresh": ("🔄", "🔃", "♻️"),
    "builder": ("🎮", "🛠", "🎨"),
    "search": ("🔍", "🔎", "👀"),
    "label": ("🏷", "🔖", "📌"),
    "type": ("📌", "🗂", "📑"),
    "id": ("🔒", "🆔", "#️⃣"),
    "info": ("ℹ️", "📄", "📃"),
    "user": ("👤", "🧑", "🙂"),
    "warning": ("⚠️", "❗", "🚨"),
    "link": ("🔗", "🌐", "📎"),
}


@dataclass
class UiTheme:
    """Resolved semantic icon mapping. ``active`` comes from the configured UI pack, ``fallback``
    from the default pack (DEFAULT_UI_EMOJI_PACK, conbot.config). Missing keys fall back to Unicode."""

    active: dict[str, str] = field(default_factory=dict)
    fallback: dict[str, str] = field(default_factory=dict)
    version: int = 0

    def custom_icon(self, key: str) -> str | None:
        return self.active.get(key) or self.fallback.get(key)

    def unicode_icon(self, key: str) -> str:
        return SEMANTIC_ICONS.get(key, ("•",))[0]

    def replace(self, active: dict[str, str], fallback: dict[str, str] | None = None) -> None:
        self.active = dict(active)
        if fallback is not None:
            self.fallback = dict(fallback)
        self.version += 1


def button(theme: UiTheme, text: str, callback_data: str, *, icon: str | None = None,
           style: str | None = None) -> InlineKeyboardButton:
    kwargs: dict = {"text": text, "callback_data": callback_data}
    if style in (PRIMARY, SUCCESS, DANGER):
        kwargs["style"] = style
    if icon:
        custom = theme.custom_icon(icon)
        if custom:
            kwargs["icon_custom_emoji_id"] = custom
        else:
            kwargs["text"] = f"{theme.unicode_icon(icon)} {text}"
    return InlineKeyboardButton(**kwargs)


def select_button(theme: UiTheme, text: str, callback_data: str, selected: bool, *,
                  icon_custom_emoji_id: str | None = None) -> InlineKeyboardButton:
    """Multi-select control: the selected state is a visible style change (primary), unselected is default.
    A check mark is also prefixed so the state stays readable on clients that ignore button styles."""
    kwargs: dict = {"text": f"✓ {text}" if selected else text, "callback_data": callback_data}
    if selected:
        kwargs["style"] = PRIMARY
    if icon_custom_emoji_id:
        kwargs["icon_custom_emoji_id"] = icon_custom_emoji_id
    return InlineKeyboardButton(**kwargs)


def icon_html(theme: UiTheme, key: str) -> str:
    """Semantic UI icon for SYSTEM message bodies (never for user-authored content): a custom emoji from
    the active Bot UI pack as an HTML ``tg-emoji`` entity, else the ordinary Unicode fallback."""
    char = theme.unicode_icon(key)
    custom = theme.custom_icon(key)
    if custom and custom.isdigit():
        return f'<tg-emoji emoji-id="{custom}">{char}</tg-emoji>'
    return char


def icons(app_or_theme) -> dict[str, str]:
    """``{i_<key>: icon}`` for formatting system templates (values are trusted HTML)."""
    theme = getattr(app_or_theme, "theme", app_or_theme)
    return {f"i_{key}": icon_html(theme, key) for key in SEMANTIC_ICONS}


def titled(theme: UiTheme, key: str, title: str) -> str:
    """``<icon> <b>title</b>``; ``title`` must already be escaped HTML."""
    return f"{icon_html(theme, key)} <b>{title}</b>"


def line(theme: UiTheme, key: str, label: str, value: str) -> str:
    """One detail-card line ``<icon> label: value`` (value already escaped)."""
    return f"{icon_html(theme, key)} {label}: {value}"


def notice(app_or_theme, key: str, text: str) -> str:
    """A short system notice (success, warning, error, question) led by its semantic UI icon. ``text`` must be
    system copy or already-escaped HTML; never user-authored content."""
    theme = getattr(app_or_theme, "theme", app_or_theme)
    return f"{icon_html(theme, key)} {text}"


def empty(app_or_theme) -> str:
    """Empty-state line with its semantic icon."""
    from conbot.bot import texts

    theme = getattr(app_or_theme, "theme", app_or_theme)
    return f"{icon_html(theme, 'search')} {texts.EMPTY_LIST}"


_TG_EMOJI = re.compile(r'<tg-emoji emoji-id="\d+">(.*?)</tg-emoji>', re.S)


def strip_tg_emoji(text: str) -> str:
    """Fallback rendering of a system message without custom emoji (ordinary emoji kept)."""
    return _TG_EMOJI.sub(lambda m: m.group(1), text)


def markup(rows: list[list[InlineKeyboardButton]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[row for row in rows if row])


def strip_custom_icons(keyboard, theme: UiTheme):
    """Graceful fallback when Telegram rejects icon_custom_emoji_id: Unicode prefix instead (Inline and
    Reply Keyboards; a Reply button's label text is kept so menu routing still matches it)."""
    if isinstance(keyboard, ReplyKeyboardMarkup):
        rows = []
        for row in keyboard.keyboard:
            new_row = []
            for b in row:
                if isinstance(b, KeyboardButton) and b.icon_custom_emoji_id:
                    key = next((k for k, v in {**theme.fallback, **theme.active}.items()
                                if v == b.icon_custom_emoji_id), None)
                    prefix = theme.unicode_icon(key) if key else "•"
                    b = b.model_copy(update={"icon_custom_emoji_id": None, "text": f"{prefix} {b.text}"})
                new_row.append(b)
            rows.append(new_row)
        return keyboard.model_copy(update={"keyboard": rows})
    rows = []
    for row in keyboard.inline_keyboard:
        new_row = []
        for b in row:
            if b.icon_custom_emoji_id:
                key = next((k for k, v in {**theme.fallback, **theme.active}.items()
                            if v == b.icon_custom_emoji_id), None)
                prefix = theme.unicode_icon(key) if key else "•"
                b = b.model_copy(update={"icon_custom_emoji_id": None, "text": f"{prefix} {b.text}"})
            new_row.append(b)
        rows.append(new_row)
    return InlineKeyboardMarkup(inline_keyboard=rows)
