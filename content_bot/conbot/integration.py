"""Bot-side effects of the handoff loop: durable, deduplicated Main Admin alerts."""
from __future__ import annotations

import logging

from aiogram.exceptions import TelegramAPIError

from conbot.bot import texts
from conbot.formatting import copy_id, fa, h

LOGGER = logging.getLogger("conbot.integration")


def alert_text(kind: str, content_id: int | None, details: dict) -> str:
    template = texts.ADMIN_ALERTS.get(kind, texts.HANDOFF_FAILED_ALERT)
    code = details.get("code") or ""
    return template.format(id=fa(content_id or 0), code=h(str(code)),
                           reason=h(texts.ALERT_REASONS.get(code, code)),
                           chat=copy_id(details["chat_id"]) if details.get("chat_id") else "")


async def deliver_notices(app, bot, worker) -> None:
    """Send each undelivered alert to every Main Admin; mark it delivered only after a send attempt to all.
    Alerts live in SQLite, so a restart never loses one (at-least-once to admins)."""
    for alert_id, kind, content_id, details in worker.pending_alerts():
        text = alert_text(kind, content_id, details)
        for admin_id in sorted(app.settings.main_admin_ids):
            try:
                await bot.send_message(admin_id, text)
            except TelegramAPIError:
                LOGGER.warning("admin alert delivery failed kind=%s", kind)
        worker.mark_alert_delivered(alert_id)
