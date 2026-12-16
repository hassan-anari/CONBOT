from __future__ import annotations

import sys
from pathlib import Path

import pytest
from aiogram.fsm.storage.memory import MemoryStorage

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from conbot.app import AppContext  # noqa: E402
from conbot.bot.routing import build_dispatcher  # noqa: E402
from conbot.config import load_settings  # noqa: E402
from conbot.database import Database  # noqa: E402
from tests.tg import BOT_TOKEN, make_bot  # noqa: E402

ADMIN_1 = 1001
ADMIN_2 = 1002
OWNER = 1001
AUTHOR = 2001
AUTHOR_2 = 2002
STRANGER = 9999


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    return {
        "TELEGRAM_BOT_TOKEN": BOT_TOKEN,
        "MAIN_ADMIN_TELEGRAM_IDS": f"{ADMIN_1},{ADMIN_2}",
        "PREMIUM_PACK_OWNER_TELEGRAM_ID": str(OWNER),
        "SENDER_API_URL": "http://127.0.0.1:18080",
        "SENDER_API_KEY": "test-sender-api-key-0001",
        "DATABASE_URL": f"sqlite:///{tmp_path}/conbot.db",
        "REDIS_URL": "redis://127.0.0.1:6379/15",
        "MEDIA_PATH": str(tmp_path / "media"),
    }


@pytest.fixture
def settings(env):
    return load_settings(env)


@pytest.fixture
def app(settings):
    from tests.fakes import FakeSenderJobs

    db = Database(settings.database_url)
    db.create_all_for_tests()
    context = AppContext.build(settings, db=db, sender=FakeSenderJobs())
    from fakeredis import FakeAsyncRedis

    context.services["redis"] = FakeAsyncRedis()  # real-Redis variants: tests/test_redis_live.py
    yield context
    db.dispose()


@pytest.fixture
def bot_session():
    return make_bot()


@pytest.fixture
def dp(app):
    return build_dispatcher(app, MemoryStorage())
