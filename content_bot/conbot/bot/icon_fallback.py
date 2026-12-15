"""Bot API request middleware: if Telegram rejects a keyboard (e.g. icon_custom_emoji_id unsupported
for this bot/client), retry once with ordinary Unicode icons instead of failing the screen."""
from __future__ import annotations

import logging

from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardMarkup

from conbot.bot.ui import UiTheme, strip_custom_icons

LOGGER = logging.getLogger("conbot.ui")


def _has_icons(markup) -> bool:
    return isinstance(markup, InlineKeyboardMarkup) and any(
        b.icon_custom_emoji_id for row in markup.inline_keyboard for b in row)


class IconFallbackMiddleware(BaseRequestMiddleware):
    def __init__(self, theme: UiTheme) -> None:
        self.theme = theme

    async def __call__(self, make_request, bot, method):
        try:
            return await make_request(bot, method)
        except TelegramBadRequest:
            markup = getattr(method, "reply_markup", None)
            if not _has_icons(markup):
                raise
            LOGGER.warning("keyboard rejected; retrying with Unicode icons method=%s", type(method).__name__)
            method.reply_markup = strip_custom_icons(markup, self.theme)
            return await make_request(bot, method)
