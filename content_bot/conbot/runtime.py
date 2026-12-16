from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.fsm.storage.base import DefaultKeyBuilder
from aiogram.fsm.storage.redis import RedisStorage
from redis.asyncio import Redis

from conbot.app import AppContext
from conbot.bot.redis_runtime import FSM_TTL_SECONDS, PollerLease, UpdateIdempotency, bot_identity
from conbot.bot.routing import build_dispatcher
from conbot.config import load_settings
from conbot.errors import ConfigurationError
from conbot.logging_setup import configure_logging

LOGGER = logging.getLogger("conbot")


def schema_is_current(database_url: str) -> bool:
    from pathlib import Path

    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine, text

    root = Path(__file__).resolve().parent.parent
    script = ScriptDirectory.from_config(Config(str(root / "alembic.ini"),
                                                attributes={"script_location": str(root / "alembic")}))
    engine = create_engine(database_url)
    try:
        with engine.connect() as conn:
            current = {row[0] for row in conn.execute(text("SELECT version_num FROM alembic_version"))}
    except Exception:
        current = set()
    finally:
        engine.dispose()
    return current == set(script.get_heads())


def _secure_dirs(app: AppContext) -> None:
    media = app.settings.media_path
    media.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(media, 0o700)


async def run() -> int:
    try:
        settings = load_settings()
    except ConfigurationError as exc:
        print(f"configuration error: {exc}")
        return 2
    configure_logging(settings.log_level)
    if not schema_is_current(settings.database_url):
        LOGGER.error("database schema is not at the latest migration; run: alembic upgrade head")
        return 2
    app = AppContext.build(settings)
    _secure_dirs(app)
    redis = Redis.from_url(settings.redis_url)
    identity = bot_identity(settings.telegram_bot_token)
    lease = PollerLease(redis, identity)
    if not await lease.acquire():
        LOGGER.error("another CONBOT poller holds the lease; refusing to start")
        await redis.aclose()
        return 3
    storage = RedisStorage(redis, key_builder=DefaultKeyBuilder(prefix=f"conbot:fsm:{identity}"),
                           state_ttl=FSM_TTL_SECONDS, data_ttl=FSM_TTL_SECONDS)
    app.services["redis"] = redis
    from aiogram.client.session.aiohttp import AiohttpSession
    from aiogram.client.telegram import TelegramAPIServer

    from conbot.media_transport import cleanup_partial

    cleanup_partial(settings.media_path)
    # is_local=False on purpose: CONBOT never lets aiogram read the Local Bot API server's filesystem
    # implicitly; local file retrieval goes through conbot.media_transport with explicit, validated mapping.
    session = AiohttpSession(api=TelegramAPIServer.from_base(settings.bot_api_base_url, is_local=False))
    bot = Bot(settings.telegram_bot_token, session=session, default=DefaultBotProperties(parse_mode="HTML"))
    from conbot.bot.icon_fallback import IconFallbackMiddleware

    bot.session.middleware(IconFallbackMiddleware(app.theme))
    await app.ui_pack.load(bot)
    from conbot.workers import start_background_workers

    dp = build_dispatcher(app, storage, UpdateIdempotency(redis, identity))
    stop = asyncio.Event()
    lost = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop.set)
    renewal = asyncio.create_task(lease.run_renewal(stop, lost))
    workers = await start_background_workers(app, bot, stop)
    polling = asyncio.create_task(dp.start_polling(bot, handle_signals=False))
    waiter = asyncio.create_task(stop.wait())
    lost_waiter = asyncio.create_task(lost.wait())
    try:
        await asyncio.wait({polling, waiter, lost_waiter}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        stop.set()
        with contextlib.suppress(Exception):
            await dp.stop_polling()
        for task in (polling, renewal, waiter, lost_waiter, *workers):
            task.cancel()
        await asyncio.gather(polling, renewal, waiter, lost_waiter, *workers, return_exceptions=True)
        with contextlib.suppress(Exception):
            await lease.release()
        await storage.close()
        await bot.session.close()
        if app.sender is not None:
            with contextlib.suppress(Exception):
                await app.sender.aclose()
        app.db.dispose()
    return 1 if lost.is_set() else 0
