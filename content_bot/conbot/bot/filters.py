from __future__ import annotations

from aiogram.filters import BaseFilter
from aiogram.types import TelegramObject

from conbot.services.access import Actor


class MainAdminOnly(BaseFilter):
    async def __call__(self, event: TelegramObject, actor: Actor | None = None) -> bool:
        return actor is not None and actor.is_main_admin


class ContentAdminOnly(BaseFilter):
    async def __call__(self, event: TelegramObject, actor: Actor | None = None) -> bool:
        return actor is not None and actor.is_content_admin
