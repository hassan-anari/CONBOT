"""Bot API request middleware: if Telegram rejects a keyboard (e.g. icon_custom_emoji_id unsupported
for this bot/client), retry once with ordinary Unicode icons instead of failing the screen."""
from __future__ import annotations

import logging

from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardMarkup, ReplyKeyboardMarkup

from conbot.bot.ui import UiTheme, strip_custom_icons, strip_tg_emoji

LOGGER = logging.getLogger("conbot.ui")


def _has_icons(markup) -> bool:
    if isinstance(markup, InlineKeyboardMarkup):
        return any(b.icon_custom_emoji_id for row in markup.inline_keyboard for b in row)
    if isinstance(markup, ReplyKeyboardMarkup):
        return any(getattr(b, "icon_custom_emoji_id", None) for row in markup.keyboard for b in row)
    return False


def _has_ui_emoji(method) -> bool:
    text = getattr(method, "text", None)
    return (isinstance(text, str) and "<tg-emoji" in text and getattr(method, "entities", None) is None
            and getattr(method, "parse_mode", "default") is not None)  # never user content (sent as entities)


class IconFallbackMiddleware(BaseRequestMiddleware):
    def __init__(self, theme: UiTheme) -> None:
        self.theme = theme

    async def __call__(self, make_request, bot, method):
        try:
            return await make_request(bot, method)
        except TelegramBadRequest:
            markup = getattr(method, "reply_markup", None)
            icons, emoji = _has_icons(markup), _has_ui_emoji(method)
            if not icons and not emoji:
                raise
            LOGGER.warning("UI custom emoji rejected; retrying with ordinary emoji method=%s", type(method).__name__)
            if icons:
                method.reply_markup = strip_custom_icons(markup, self.theme)
            if emoji:
                method.text = strip_tg_emoji(method.text)
            return await make_request(bot, method)
