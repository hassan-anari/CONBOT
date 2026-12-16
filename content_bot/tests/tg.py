"""Mock Telegram Bot API transport for aiogram (no network). Never proves real Telegram behavior."""
from __future__ import annotations

import itertools
from datetime import datetime, timezone
from typing import Any, AsyncGenerator

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.methods import TelegramMethod
from aiogram.types import CallbackQuery, Chat, File, Message, MessageId, Update, User

BOT_TOKEN = "123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
BOT_ID = 123456789


class MockSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.requests: list[TelegramMethod] = []
        self.responders: dict[str, Any] = {}
        self.files: dict[str, bytes] = {}
        self.failures: dict[str, list[Exception]] = {}
        self._ids = itertools.count(1000)

    async def close(self) -> None:
        return None

    def calls(self, name: str) -> list[TelegramMethod]:
        return [r for r in self.requests if type(r).__name__ == name]

    def clear(self) -> None:
        self.requests.clear()

    async def make_request(self, bot: Bot, method: TelegramMethod, timeout: int | None = None) -> Any:
        name = type(method).__name__
        self.requests.append(method)
        queue = self.failures.get(name)
        if queue:
            raise queue.pop(0)
        responder = self.responders.get(name)
        if responder is not None:
            value = responder(method) if callable(responder) else responder
            return value
        return self._default(bot, method, name)

    def _message(self, method: TelegramMethod, **extra: Any) -> Message:
        chat_id = getattr(method, "chat_id", None) or 1
        return Message(message_id=next(self._ids), date=datetime.now(timezone.utc),
                       chat=Chat(id=int(chat_id), type="private"),
                       text=getattr(method, "text", None), caption=getattr(method, "caption", None),
                       **extra)

    def _default(self, bot: Bot, method: TelegramMethod, name: str) -> Any:
        if name in {"SendMessage", "SendPhoto", "SendVideo", "SendDocument", "SendAudio", "SendVoice",
                    "SendAnimation", "SendSticker", "SendVideoNote", "EditMessageText",
                    "EditMessageCaption", "EditMessageReplyMarkup"}:
            return self._message(method)
        if name == "SendMediaGroup":
            return [self._message(method) for _ in method.media]
        if name == "CopyMessage":
            return MessageId(message_id=next(self._ids))
        if name == "GetMe":
            return User(id=BOT_ID, is_bot=True, first_name="CONBOT", username="conbot_test_bot")
        if name == "GetFile":
            return File(file_id=method.file_id, file_unique_id=f"u-{method.file_id}",
                        file_path=f"files/{method.file_id}", file_size=len(self.files.get(method.file_id, b"")))
        return True

    async def stream_content(self, url: str, headers: dict | None = None, timeout: int = 30,
                             chunk_size: int = 65536, raise_for_status: bool = True
                             ) -> AsyncGenerator[bytes, None]:
        key = url.rsplit("/", 1)[-1]
        yield self.files.get(key, b"")


def make_bot() -> tuple[Bot, MockSession]:
    session = MockSession()
    bot = Bot(BOT_TOKEN, session=session, default=DefaultBotProperties(parse_mode="HTML"))
    return bot, session


_update_ids = itertools.count(1)
_message_ids = itertools.count(1)


def user(uid: int, name: str = "کاربر") -> User:
    return User(id=uid, is_bot=False, first_name=name)


def message_update(uid: int, text: str | None = None, *, chat_type: str = "private", **fields: Any) -> Update:
    chat = Chat(id=uid if chat_type == "private" else -100500, type=chat_type)
    msg = Message(message_id=next(_message_ids), date=datetime.now(timezone.utc), chat=chat,
                  from_user=user(uid), text=text, **fields)
    return Update(update_id=next(_update_ids), message=msg)


def callback_update(uid: int, data: str, *, message_text: str = "منو") -> Update:
    msg = Message(message_id=next(_message_ids), date=datetime.now(timezone.utc),
                  chat=Chat(id=uid, type="private"), from_user=User(id=BOT_ID, is_bot=True, first_name="b"),
                  text=message_text)
    cq = CallbackQuery(id=str(next(_update_ids)), from_user=user(uid), chat_instance="ci", data=data, message=msg)
    return Update(update_id=next(_update_ids), callback_query=cq)


def texts_sent(session: MockSession) -> list[str]:
    out = []
    for r in session.requests:
        name = type(r).__name__
        if name in {"SendMessage", "EditMessageText"}:
            out.append(r.text)
        elif name == "AnswerCallbackQuery" and r.text:
            out.append(r.text)
    return out


def last_markup(session: MockSession):
    for r in reversed(session.requests):
        markup = getattr(r, "reply_markup", None)
        if markup is not None:
            return markup
    return None


def callback_datas(markup) -> list[str]:
    if markup is None or not hasattr(markup, "inline_keyboard"):
        return []
    return [b.callback_data for row in markup.inline_keyboard for b in row if b.callback_data]


def reply_labels(markup) -> list[str]:
    """Labels of a persistent Reply Keyboard (home menus)."""
    if markup is None or not hasattr(markup, "keyboard"):
        return []
    return [b.text for row in markup.keyboard for b in row]


def last_reply_keyboard(session: MockSession):
    for r in reversed(session.requests):
        markup = getattr(r, "reply_markup", None)
        if markup is not None and hasattr(markup, "keyboard"):
            return markup
    return None
