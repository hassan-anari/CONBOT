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


# ---- Remediation F-06: album coordination against a REAL Redis server -----------------------------------
@pytest.fixture
async def real_redis_app(app):
    from redis.asyncio import Redis

    redis = Redis.from_url(URL)
    await redis.flushdb()
    app.services["redis"] = redis
    yield app
    await redis.flushdb()
    await redis.aclose()


def _album_updates(session, group, n):
    from aiogram.types import PhotoSize

    from tests.conftest import AUTHOR
    from tests.tg import message_update

    ups = []
    for i in range(n):
        session.files[f"{group}{i}"] = bytes([i + 1]) * 7
        ups.append(message_update(AUTHOR, None, media_group_id=group,
                                  photo=[PhotoSize(file_id=f"{group}{i}", file_unique_id=f"{group}u{i}",
                                                   width=1, height=1)]))
    return ups


def _items(app):
    import json

    from sqlalchemy import select

    from conbot.models import Content, ContentRevision

    with app.db.tx() as s:
        contents = s.scalars(select(Content)).all()
        c = contents[-1]
        msgs = json.loads(s.get(ContentRevision, c.current_revision_id).original_payload_json)["messages"]
        return len(contents), (msgs[0]["items"] if msgs[0]["type"] == "album" else [msgs[0]])


async def test_real_redis_album_concurrent_handlers_and_debounce(real_redis_app, dp, bot_session):
    import asyncio

    from tests.conftest import AUTHOR
    from tests.helpers import setup_author
    from tests.tg import callback_update

    app = real_redis_app
    bot, session = bot_session
    setup_author(app)
    app.services["album_wait_seconds"] = 0.1
    await dp.feed_update(bot, callback_update(AUTHOR, "ct:new:0:0:0:1"))
    ups = _album_updates(session, "RG", 6)
    await asyncio.gather(*(dp.feed_update(bot, u) for u in ups))
    count, items = _items(app)
    assert count == 1 and len(items) == 6
    keys = [k async for k in app.services["redis"].scan_iter(match="conbot:album:*")]
    for k in keys:
        assert await app.services["redis"].pttl(k) != -1  # every album key is ephemeral (lease/debounce)


async def test_real_redis_restart_during_collection_rebuilds_from_sqlite(real_redis_app, dp, bot_session, settings):
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import select

    from conbot.models import AlbumCollection
    from conbot.services.access import ActorResolver
    from conbot.services.albums import AlbumService
    from tests.conftest import AUTHOR
    from tests.helpers import setup_author

    app = real_redis_app
    bot, session = bot_session
    setup_author(app)
    actor = ActorResolver(settings, app.db).resolve(AUTHOR)
    ups = _album_updates(session, "RR", 4)
    for u in ups[:3]:
        await app.albums.record(u.message, actor, None)
    await app.services["redis"].flushdb()          # Redis restart / eviction: all coordination keys gone
    await app.albums.record(ups[3].message, actor, None)
    with app.db.tx() as s:
        for c in s.scalars(select(AlbumCollection)):
            c.last_received_at = datetime.now(timezone.utc) - timedelta(seconds=10)
    restarted = AlbumService(app)
    app.services["albums"] = restarted
    await app.services["redis"].flushdb()
    await restarted.sweep(bot)
    count, items = _items(app)
    assert count == 1 and len(items) == 4


async def test_real_redis_lock_lease_expiry_does_not_duplicate_draft(real_redis_app, dp, bot_session, settings):
    import asyncio
    from dataclasses import replace
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import select

    from conbot.models import AlbumCollection, Content
    from conbot.services.access import ActorResolver
    from tests.conftest import AUTHOR
    from tests.helpers import setup_author

    app = real_redis_app
    bot, session = bot_session
    setup_author(app)
    app.settings = replace(app.settings, album_lock_ttl_seconds=0.05)
    actor = ActorResolver(settings, app.db).resolve(AUTHOR)
    ups = _album_updates(session, "RL", 3)
    for u in ups:
        _cid, comp = await app.albums.record(u.message, actor, None)
        await app.albums.download_component(bot, comp)
    with app.db.tx() as s:
        coll = s.scalar(select(AlbumCollection))
        coll.last_received_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        coll_id = coll.id
    # a stale holder took the lock and its lease expired mid-processing
    assert await app.services["redis"].set(f"conbot:album:{coll_id}:lock", "stale-owner", nx=True, px=50)
    await asyncio.sleep(0.1)
    await asyncio.gather(app.albums.process(bot, coll_id, force=True), app.albums.process(bot, coll_id, force=True))
    with app.db.tx() as s:
        assert s.query(Content).count() == 1
    # the stale owner can no longer release someone else's lock
    from conbot.services.albums import RELEASE_LOCK

    assert await app.services["redis"].eval(RELEASE_LOCK, 1, f"conbot:album:{coll_id}:lock", "stale-owner") == 0


# ---- Final live remediation S01-S04 with the REAL Redis-backed FSM -------------------------------------------
async def test_redis_fsm_consecutive_submissions_commands_and_stale_callbacks(app, bot_session):
    from aiogram.fsm.storage.base import DefaultKeyBuilder
    from aiogram.fsm.storage.redis import RedisStorage
    from redis.asyncio import Redis

    from conbot.bot.routing import build_dispatcher
    from conbot.runtime import make_redis
    from tests.conftest import AUTHOR
    from tests.helpers import setup_author
    from tests.test_live_delta import _cb, contents, ctx, press, submit_text
    from tests.tg import callback_update, message_update

    redis: Redis = make_redis(URL)
    namespace = f"conbot-test-{secrets.token_hex(4)}"
    storage = RedisStorage(redis, key_builder=DefaultKeyBuilder(prefix=f"{namespace}:fsm"))
    dp = build_dispatcher(app, storage)
    bot, session = bot_session
    try:
        setup_author(app, mode="FAST_FORWARD")
        for i in range(2):
            await submit_text(dp, bot, session, f"ردیس {i}")
            assert await ctx(dp, AUTHOR).get_state() is None
        await press(dp, bot, AUTHOR, "محتوای جدید")
        await dp.feed_update(bot, message_update(AUTHOR, "پیش‌نویس"))
        old = _cb(session, "ct:pk")
        await dp.feed_update(bot, message_update(AUTHOR, "/cancel"))
        assert await ctx(dp, AUTHOR).get_state() is None and await ctx(dp, AUTHOR).get_data() == {}
        await dp.feed_update(bot, callback_update(AUTHOR, old))
        assert await ctx(dp, AUTHOR).get_state() is None  # stale callback did not revive the workflow
        assert [s for _i, s in contents(app)] == ["approved", "approved", "abandoned"]
        # only this user's FSM keys exist; nothing else was deleted or flushed
        keys = [k async for k in redis.scan_iter(match=f"{namespace}:*")]
        assert all(str(AUTHOR) in k.decode() for k in keys)
    finally:
        async for k in redis.scan_iter(match=f"{namespace}:*"):
            await redis.delete(k)
        await redis.aclose()
