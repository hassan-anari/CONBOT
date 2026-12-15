"""Runtime composition smoke test: Redis lease + FSM storage + workers + shutdown (no network)."""
from __future__ import annotations

import asyncio

import fakeredis

from tests.tg import MockSession


async def test_runtime_starts_and_shuts_down_cleanly(env, monkeypatch):
    import subprocess
    import sys

    from tests.conftest import ROOT

    result = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT,
                            env={**__import__("os").environ, **env}, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    from aiogram import Bot, Dispatcher

    import conbot.runtime as runtime

    redis = fakeredis.FakeAsyncRedis()
    monkeypatch.setattr(runtime.Redis, "from_url", staticmethod(lambda url: redis))
    session = MockSession()
    real_bot = Bot

    def make_bot(token, default=None):
        return real_bot(token, session=session, default=default)

    monkeypatch.setattr(runtime, "Bot", make_bot)
    polled = asyncio.Event()

    async def fake_polling(self, bot, handle_signals=False):
        polled.set()
        await asyncio.sleep(0.3)

    monkeypatch.setattr(Dispatcher, "start_polling", fake_polling)
    monkeypatch.setattr(Dispatcher, "stop_polling", lambda self: asyncio.sleep(0))
    code = await asyncio.wait_for(runtime.run(), timeout=10)
    assert code == 0 and polled.is_set()
    # lease released on shutdown; a second instance could start
    assert not [k async for k in redis.scan_iter(match="conbot:tg:*:poller")]
    assert session.calls("GetStickerSet")  # default UI pack looked up at startup


async def test_second_instance_refused_while_lease_held(env, monkeypatch):
    import subprocess
    import sys

    from tests.conftest import ROOT

    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT,
                   env={**__import__("os").environ, **env}, check=True, capture_output=True)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    import conbot.runtime as runtime
    from conbot.bot.redis_runtime import PollerLease, bot_identity

    redis = fakeredis.FakeAsyncRedis()
    holder = PollerLease(redis, bot_identity(env["TELEGRAM_BOT_TOKEN"]))
    assert await holder.acquire()
    monkeypatch.setattr(runtime.Redis, "from_url", staticmethod(lambda url: redis))
    assert await runtime.run() == 3


async def test_refuses_to_start_on_outdated_schema(env, monkeypatch):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    import conbot.runtime as runtime

    assert await runtime.run() == 2
