"""Redis ephemeral runtime: poller lease and update idempotency (SIGBOT pattern). Not a source of truth."""
from __future__ import annotations

import asyncio
import hashlib
import secrets
from enum import Enum
from typing import Any

LEASE_TTL_MS = 30_000
LEASE_RENEW_SECONDS = 10
RENEW_COMMAND_TIMEOUT_SECONDS = 5
PROCESSING_TTL_MS = 60_000
PROCESSED_TTL_SECONDS = 7 * 24 * 60 * 60
FSM_TTL_SECONDS = 24 * 60 * 60

OWNER_RENEW = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('pexpire', KEYS[1], ARGV[2]) else return 0 end"
OWNER_DELETE = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"
CLAIM_UPDATE = """
if redis.call('exists', KEYS[2]) == 1 then return 2 end
if redis.call('exists', KEYS[1]) == 1 then return 1 end
redis.call('psetex', KEYS[1], ARGV[2], ARGV[1]); return 0
"""
FINISH_UPDATE = """
if redis.call('get', KEYS[1]) ~= ARGV[1] then return 0 end
redis.call('set', KEYS[2], '1', 'EX', ARGV[2])
redis.call('del', KEYS[1])
return 1
"""


class RuntimeLeaseError(RuntimeError):
    pass


def bot_identity(token: str) -> str:
    """Stable, non-reversible namespace for a bot token (the token never appears in Redis keys)."""
    return hashlib.sha256(token.encode()).hexdigest()[:16]


class ClaimResult(str, Enum):
    CLAIMED = "claimed"
    PROCESSING = "processing"
    PROCESSED = "processed"


class PollerLease:
    """Guarantee a single polling process per bot token."""

    def __init__(self, redis: Any, identity: str, *, namespace: str = "conbot") -> None:
        self.redis = redis
        self.key = f"{namespace}:tg:{identity}:poller"
        self.owner = secrets.token_urlsafe(24)

    async def acquire(self) -> bool:
        return bool(await self.redis.set(self.key, self.owner, nx=True, px=LEASE_TTL_MS))

    async def renew(self) -> bool:
        return bool(await self.redis.eval(OWNER_RENEW, 1, self.key, self.owner, LEASE_TTL_MS))

    async def release(self) -> bool:
        return bool(await self.redis.eval(OWNER_DELETE, 1, self.key, self.owner))

    async def run_renewal(self, stop: asyncio.Event, lost: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), LEASE_RENEW_SECONDS)
                return
            except asyncio.TimeoutError:
                try:
                    renewed = await asyncio.wait_for(self.renew(), RENEW_COMMAND_TIMEOUT_SECONDS)
                except Exception as exc:
                    lost.set()
                    raise RuntimeLeaseError("poller lease renewal failed") from exc
                if not renewed:
                    lost.set()
                    raise RuntimeLeaseError("poller lease ownership was lost")


class UpdateIdempotency:
    """Process each Telegram update at most once across restarts/duplicates."""

    def __init__(self, redis: Any, identity: str, *, namespace: str = "conbot") -> None:
        self.redis = redis
        self.prefix = f"{namespace}:tg:{identity}"

    def keys(self, update_id: int) -> tuple[str, str]:
        base = f"{self.prefix}:update:{update_id}"
        return f"{base}:processing", f"{base}:processed"

    async def claim(self, update_id: int) -> tuple[ClaimResult, str]:
        owner = secrets.token_urlsafe(18)
        processing, processed = self.keys(update_id)
        result = int(await self.redis.eval(CLAIM_UPDATE, 2, processing, processed, owner, PROCESSING_TTL_MS))
        return {0: ClaimResult.CLAIMED, 1: ClaimResult.PROCESSING, 2: ClaimResult.PROCESSED}[result], owner

    async def finish(self, update_id: int, owner: str) -> bool:
        processing, processed = self.keys(update_id)
        return bool(await self.redis.eval(FINISH_UPDATE, 2, processing, processed, owner, PROCESSED_TTL_SECONDS))

    async def release(self, update_id: int, owner: str) -> bool:
        processing, _ = self.keys(update_id)
        return bool(await self.redis.eval(OWNER_DELETE, 1, processing, owner))
