from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject, Update

from conbot.bot import texts
from conbot.bot.redis_runtime import ClaimResult, UpdateIdempotency

LOGGER = logging.getLogger("conbot.telegram")
Handler = Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]]


def _message(update: Update) -> Message | None:
    if update.message:
        return update.message
    if update.callback_query and isinstance(update.callback_query.message, Message):
        return update.callback_query.message
    return None


class ErrorBoundary(BaseMiddleware):
    """Never leak internals; log redacted exception and give neutral feedback."""

    async def __call__(self, handler: Handler, event: Update, data: dict[str, Any]) -> Any:
        try:
            return await handler(event, data)
        except Exception:
            LOGGER.exception("update failed update_id=%s", event.update_id)
            try:
                if event.callback_query:
                    await event.callback_query.answer(texts.TEMPORARY_ERROR)
                elif event.message:
                    await event.message.answer(texts.TEMPORARY_ERROR)
            except Exception:
                LOGGER.warning("error response failed update_id=%s", event.update_id)
            return None


class PrivateChatGate(BaseMiddleware):
    """Only private chats are served; group/channel updates are ignored silently."""

    async def __call__(self, handler: Handler, event: Update, data: dict[str, Any]) -> Any:
        message = _message(event)
        if message is None or message.chat.type != "private":
            return None
        return await handler(event, data)


class IdempotencyMiddleware(BaseMiddleware):
    def __init__(self, service: UpdateIdempotency) -> None:
        self.service = service

    async def __call__(self, handler: Handler, event: Update, data: dict[str, Any]) -> Any:
        result, owner = await self.service.claim(event.update_id)
        if result is not ClaimResult.CLAIMED:
            if event.callback_query:
                await event.callback_query.answer(texts.ALREADY_HANDLED)
            return None
        try:
            value = await handler(event, data)
        except Exception:
            await self.service.release(event.update_id, owner)
            raise
        await self.service.finish(event.update_id, owner)
        return value


class ActorMiddleware(BaseMiddleware):
    """Resolve role for every update and enforce closed access before any handler."""

    async def __call__(self, handler: Handler, event: Update, data: dict[str, Any]) -> Any:
        user = data.get("event_from_user")
        app = data["app"]
        if user is None:
            return None
        actor = app.resolver.resolve(user.id)
        data["actor"] = actor
        if not actor.authorized:
            LOGGER.info("closed access denied kind=%s", actor.kind.value)
            if event.callback_query:
                await event.callback_query.answer(texts.NO_ACCESS)
            elif event.message:
                await event.message.answer(texts.NO_ACCESS, reply_markup=None)
            return None
        return await handler(event, data)


async def respond(event: Message | CallbackQuery, text: str, reply_markup=None, **kwargs) -> Message | None:
    """Edit the callback's message in place when possible; otherwise send a new message."""
    if isinstance(event, CallbackQuery):
        message = event.message
        if isinstance(message, Message) and (message.text is not None):
            try:
                return await message.edit_text(text, reply_markup=reply_markup, **kwargs)
            except Exception:
                LOGGER.debug("edit failed; sending new message")
        if isinstance(message, Message):
            return await message.answer(text, reply_markup=reply_markup, **kwargs)
        return None
    return await event.answer(text, reply_markup=reply_markup, **kwargs)
