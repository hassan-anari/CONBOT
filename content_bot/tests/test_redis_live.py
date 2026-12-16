"""Optional: real Redis (CI service container). Skipped unless TEST_REDIS_URL points to a disposable DB."""
from __future__ import annotations

import os
import secrets

import pytest

URL = os.environ.get("TEST_REDIS_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_REDIS_URL not set")


async def test_real_redis_lease_idempotency_and_fsm_ttl():
    from aiogram.fsm.storage.base import DefaultKeyBuilder, StorageKey
    from aiogram.fsm.storage.redis import RedisStorage
    from redis.asyncio import Redis

    from conbot.bot.redis_runtime import FSM_TTL_SECONDS, ClaimResult, PollerLease, UpdateIdempotency

    redis = Redis.from_url(URL)
    namespace = f"conbot-test-{secrets.token_hex(4)}"
    try:
        lease_a, lease_b = PollerLease(redis, "id", namespace=namespace), PollerLease(redis, "id", namespace=namespace)
        assert await lease_a.acquire() and not await lease_b.acquire()
        assert await lease_a.renew() and await lease_a.release()
        idem = UpdateIdempotency(redis, "id", namespace=namespace)
        result, owner = await idem.claim(1)
        assert result is ClaimResult.CLAIMED and await idem.finish(1, owner)
        assert (await idem.claim(1))[0] is ClaimResult.PROCESSED
        storage = RedisStorage(redis, key_builder=DefaultKeyBuilder(prefix=f"{namespace}:fsm"),
                               state_ttl=FSM_TTL_SECONDS, data_ttl=FSM_TTL_SECONDS)
        key = StorageKey(bot_id=1, chat_id=2, user_id=2)
        await storage.set_state(key, "Compose:waiting_content")
        await storage.set_data(key, {"content_id": 1})
        assert await storage.get_state(key) == "Compose:waiting_content"
        ttls = [await redis.ttl(k) async for k in redis.scan_iter(match=f"{namespace}:*")]
        assert ttls and all(t > 0 for t in ttls)
    finally:
        async for k in redis.scan_iter(match=f"{namespace}:*"):
            await redis.delete(k)
        await redis.aclose()
