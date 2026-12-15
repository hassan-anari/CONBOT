"""Button construction with semantic icons and restrained Bot API styles.

Icons resolve as: active UI pack custom emoji -> default UI pack -> ordinary Unicode.
Styles: primary (navigation/selection), success (confirm), danger (reject/cancel/destructive),
None (ordinary). No arbitrary colors; the Telegram client decides actual rendering.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

PRIMARY = "primary"
SUCCESS = "success"
DANGER = "danger"

# Semantic UI icon keys -> ordinary Unicode fallback (also the matching candidates for packs).
SEMANTIC_ICONS: dict[str, tuple[str, ...]] = {
    "home": ("🏠", "🏡"),
    "back": ("🔙", "⬅️", "◀️", "↩️"),
    "next": ("▶️", "➡️", "⏩"),
    "prev": ("◀️", "⬅️", "⏪"),
    "confirm": ("✅", "✔️", "☑️"),
    "cancel": ("❌", "✖️", "🚫"),
    "reject": ("⛔", "❌", "🚫"),
    "approve": ("✅", "👍", "✔️"),
    "status": ("📊", "📈", "ℹ️"),
    "packs": ("😀", "😊", "🎨"),
    "destinations": ("📢", "📣", "📡"),
    "admins": ("👥", "👤", "🧑‍💻"),
    "review": ("📝", "🔍", "👀"),
    "jobs": ("🗓", "📅", "⏰"),
    "history": ("📜", "🗂", "📚"),
    "new_content": ("✍️", "📝", "➕"),
    "add": ("➕", "🆕", "✳️"),
    "edit": ("✏️", "📝", "🖊"),
    "delete": ("🗑", "❌", "🚮"),
    "schedule": ("⏰", "🕒", "📅"),
    "now": ("⚡", "🚀", "▶️"),
    "settings": ("⚙️", "🛠", "🔧"),
    "on": ("🟢", "✅", "🔛"),
    "off": ("🔴", "⏸", "⛔"),
    "archive": ("🗄", "📦", "🗃"),
    "pending": ("⏳", "⌛", "🕒"),
    "done": ("✅", "🏁", "✔️"),
    "refresh": ("🔄", "🔃", "♻️"),
    "builder": ("🧩", "🛠", "🎨"),
    "search": ("🔍", "🔎", "👀"),
}


@dataclass
class UiTheme:
    """Resolved semantic icon mapping. ``active`` comes from the configured UI pack, ``fallback``
    from the default pack (https://t.me/addemoji/tgmacicons). Missing keys fall back to Unicode."""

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


def markup(rows: list[list[InlineKeyboardButton]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[row for row in rows if row])


def strip_custom_icons(keyboard: InlineKeyboardMarkup, theme: UiTheme) -> InlineKeyboardMarkup:
    """Graceful fallback when Telegram rejects icon_custom_emoji_id: Unicode prefix instead."""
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
