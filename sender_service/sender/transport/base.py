"""Transport contract between the delivery worker and Telegram (Telethon or the test fake).

Send is split into ``prepare`` (uploads only; failures are *confirmed no-send*) and ``dispatch``
(the request that may publish; failures are classified as no-send, permanent or ambiguous).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class AccountInfo:
    user_id: int
    premium: bool


@dataclass(frozen=True, slots=True)
class ChatInfo:
    chat_id: int
    title: str
    chat_type: str  # channel | supergroup | group
    is_admin: bool
    can_post: bool


@dataclass(slots=True)
class OutgoingMessage:
    """One logical message (text, single media, or album) with resolved local asset files."""

    type: str
    text: str = ""
    entities: list[dict] = field(default_factory=list)
    link_preview: bool = False
    asset_path: Path | None = None
    attributes: dict = field(default_factory=dict)
    items: list["OutgoingMessage"] = field(default_factory=list)


class TransportError(Exception):
    code = "transport_error"

    def __init__(self, code: str | None = None, message: str = "") -> None:
        super().__init__(message or code or self.code)
        if code:
            self.code = code


class FloodWait(TransportError):
    """Telegram refused the request with FLOOD_WAIT/SLOWMODE: confirmed not sent."""

    code = "flood_wait"

    def __init__(self, seconds: int) -> None:
        super().__init__("flood_wait", f"flood wait {seconds}s")
        self.seconds = max(1, int(seconds))


class SlowModeWait(TransportError):
    """SLOWMODE_WAIT: only this destination must wait; confirmed not sent. Never account-wide."""

    code = "slow_mode"

    def __init__(self, seconds: int) -> None:
        super().__init__("slow_mode", f"slow mode {seconds}s")
        self.seconds = max(1, int(seconds))


class NoSendError(TransportError):
    """Transient failure where the message was definitely not published (e.g. upload failed)."""

    code = "transient_no_send"


class PermanentError(TransportError):
    """Telegram rejected the request (rights, invalid peer/payload): not sent, do not retry."""

    code = "permanent_error"


class AmbiguousError(TransportError):
    """The request may or may not have been published. Never retried blindly."""

    code = "delivery_unknown"


class SessionUnavailable(TransportError):
    """The session is missing/unauthorized/revoked. Telegram did not execute the request."""

    code = "session_unavailable"


class Transport(Protocol):
    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def get_account(self) -> AccountInfo: ...

    async def inspect(self, chat_ref: int | str) -> ChatInfo: ...

    async def prepare(self, chat_id: int, message: OutgoingMessage) -> Any: ...

    async def dispatch(self, chat_id: int, message: OutgoingMessage, prepared: Any,
                       random_ids: list[int]) -> list[int]: ...
