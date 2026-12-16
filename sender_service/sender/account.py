"""Account health and Premium readiness of the single Sender account."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from sender.db import iso, utcnow
from sender.service import SenderCore
from sender.transport.base import SessionUnavailable, Transport

LOGGER = logging.getLogger("sender.account")


@dataclass
class AccountStatus:
    connected: bool = False
    authorized: bool = False
    account_matches: bool = False
    premium: bool = False
    error_code: str | None = "not_checked"
    checked_at: datetime | None = None

    @property
    def ready(self) -> bool:
        return self.connected and self.authorized and self.account_matches

    def view(self, flood_until: datetime | None) -> dict:
        return {"ready": self.ready, "connected": self.connected, "authorized": self.authorized,
                "account_matches": self.account_matches, "premium": self.premium,
                "premium_ready": self.ready and self.premium, "error": self.error_code,
                "checked_at": iso(self.checked_at) if self.checked_at else None,
                "flood_wait_until": iso(flood_until) if flood_until and flood_until > utcnow() else None}


class AccountMonitor:
    def __init__(self, transport: Transport, core: SenderCore, interval_seconds: float) -> None:
        self.transport = transport
        self.core = core
        self.interval = interval_seconds
        self.status = AccountStatus()
        self._started = False
        self._lock = asyncio.Lock()

    async def ensure_started(self) -> bool:
        if self._started:
            return True
        try:
            await self.transport.start()
            self._started = True
            return True
        except SessionUnavailable as exc:
            self._set(AccountStatus(connected=False, error_code=exc.code))
            LOGGER.error("sender session unavailable code=%s (no interactive login is attempted)", exc.code)
        except Exception as exc:  # network etc.
            self._set(AccountStatus(connected=False, error_code="connect_failed"))
            LOGGER.error("sender transport start failed: %s", type(exc).__name__)
        return False

    def _set(self, status: AccountStatus) -> None:
        status.checked_at = utcnow()
        self.status = status
        self.core.save_account_state(connected=status.connected, authorized=status.authorized,
                                     account_matches=status.account_matches, premium=status.premium,
                                     last_error_code=status.error_code, checked_at=status.checked_at)

    async def refresh(self) -> AccountStatus:
        async with self._lock:
            if not await self.ensure_started():
                return self.status
            try:
                info = await self.transport.get_account()
                self._set(AccountStatus(True, True, True, info.premium, None if info.premium else "premium_unavailable"))
            except SessionUnavailable as exc:
                authorized = exc.code == "wrong_account"
                self._set(AccountStatus(True, authorized, False, False, exc.code))
                if exc.code == "wrong_account":
                    LOGGER.error("sender session belongs to an unexpected account; sending disabled")
            except Exception as exc:
                self._set(AccountStatus(False, self.status.authorized, self.status.account_matches,
                                        self.status.premium, "check_failed"))
                LOGGER.warning("account check failed: %s", type(exc).__name__)
            return self.status

    def mark_unavailable(self, code: str) -> None:
        """A send reported the session unusable: stop dispatching until the next successful check."""
        self._set(AccountStatus(False, False, self.status.account_matches, self.status.premium, code))

    async def fresh(self, max_age_seconds: float | None = None) -> AccountStatus:
        max_age = self.interval if max_age_seconds is None else max_age_seconds
        checked = self.status.checked_at
        if checked is None or max_age <= 0 or utcnow() - checked > timedelta(seconds=max_age):
            return await self.refresh()
        return self.status

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            await self.refresh()
            try:
                await asyncio.wait_for(stop.wait(), self.interval)
            except asyncio.TimeoutError:
                pass
