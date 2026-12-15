"""Bot-side effects of the handoff loop (author re-time prompts, admin failure alerts)."""
from __future__ import annotations

import logging

from aiogram.exceptions import TelegramAPIError

from conbot.bot import texts
from conbot.bot.cb import ContentCb
from conbot.bot.ui import PRIMARY, button, markup
from conbot.formatting import fa

LOGGER = logging.getLogger("conbot.integration")


async def deliver_notices(app, bot, worker) -> None:
    while worker.expired_notices:
        notice = worker.expired_notices.pop(0)
        try:
            await bot.send_message(notice.author_telegram_id, texts.AUTHOR_NEW_TIME.format(id=fa(notice.content_id)),
                                   reply_markup=markup([[button(app.theme, texts.BTN_NEW_TIME,
                                                                ContentCb(a="nt", id=notice.content_id).pack(),
                                                                icon="schedule", style=PRIMARY)]]))
        except TelegramAPIError:
            LOGGER.warning("expired-schedule notice failed content=%s", notice.content_id)
    while worker.failure_alerts:
        content_id = worker.failure_alerts.pop(0)
        for admin_id in sorted(app.settings.main_admin_ids):
            try:
                await bot.send_message(admin_id, texts.HANDOFF_FAILED_ALERT.format(id=fa(content_id)))
            except TelegramAPIError:
                LOGGER.warning("handoff failure alert failed")
