from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone

import fakeredis
import pytest

from conbot.bot.redis_runtime import ClaimResult, PollerLease, UpdateIdempotency, bot_identity
from conbot.config import load_settings
from conbot.errors import ConfigurationError
from conbot.formatting import copy_id, fa, tehran_datetime
from conbot.jalali import (
    JalaliDate,
    JalaliError,
    gregorian_to_jalali,
    is_jalali_leap,
    jalali_to_gregorian,
    parse_jalali_date,
    parse_time,
    tehran_to_utc,
    validate_future,
)
from conbot.models import ADMIN_ACTIVE, ADMIN_INACTIVE, ContentAdmin
from conbot.services.access import ActorKind
from tests.conftest import ADMIN_1, ADMIN_2, AUTHOR, ROOT, STRANGER
from tests.tg import BOT_TOKEN, callback_update, message_update, texts_sent


def test_settings_parse_multiple_admins_and_loopback(settings):
    assert settings.main_admin_ids == frozenset({ADMIN_1, ADMIN_2})
    assert settings.sender_api_url == "http://127.0.0.1:18080"
    assert "test-sender-api-key" not in repr(settings)
    assert BOT_TOKEN not in repr(settings)


def test_remote_https_sender_url_accepted(env):
    assert load_settings({**env, "SENDER_API_URL": "https://sender.example.org/"}).sender_api_url == \
        "https://sender.example.org"


@pytest.mark.parametrize("key,value", [("MAIN_ADMIN_TELEGRAM_IDS", ""), ("MAIN_ADMIN_TELEGRAM_IDS", "1,x"),
                                       ("TELEGRAM_BOT_TOKEN", "bad"), ("SENDER_API_URL", "ftp://x"),
                                       ("SENDER_API_URL", "http://u:p@h"), ("SENDER_API_KEY", "short"),
                                       ("DATABASE_URL", "postgresql://x"), ("PREMIUM_PACK_OWNER_TELEGRAM_ID", "-1")])
def test_invalid_settings_rejected_without_secret_echo(env, key, value):
    with pytest.raises(ConfigurationError) as caught:
        load_settings({**env, key: value})
    assert BOT_TOKEN not in str(caught.value)


def test_jalali_round_trip_known_dates():
    assert gregorian_to_jalali(2025, 3, 21) == (1404, 1, 1)
    assert jalali_to_gregorian(1404, 1, 1) == (2025, 3, 21)
    assert gregorian_to_jalali(2026, 12, 16) == (1405, 9, 25)
    for y in range(1380, 1430):
        for m, d in ((1, 1), (6, 31), (7, 1), (12, 29)):
            assert gregorian_to_jalali(*jalali_to_gregorian(y, m, d)) == (y, m, d)


def test_jalali_leap_years():
    assert is_jalali_leap(1399) and is_jalali_leap(1403)
    assert not is_jalali_leap(1402) and not is_jalali_leap(1404)
    assert parse_jalali_date("1403/12/30") == JalaliDate(1403, 12, 30)
    with pytest.raises(JalaliError) as caught:
        parse_jalali_date("1404/12/30")
    assert caught.value.code == "invalid_day"


@pytest.mark.parametrize("raw,code", [("1405/13/01", "invalid_month"), ("1405/07/31", "invalid_day"),
                                      ("14050101", "invalid_format"), ("abc", "invalid_format"),
                                      ("1405/00/10", "invalid_month")])
def test_jalali_invalid_dates(raw, code):
    with pytest.raises(JalaliError) as caught:
        parse_jalali_date(raw)
    assert caught.value.code == code


def test_persian_digits_and_tehran_conversion():
    d = parse_jalali_date("۱۴۰۵/۰۹/۲۵")
    t = parse_time("۱۴:۳۰")
    utc = tehran_to_utc(d, t)
    assert utc == datetime(2026, 12, 16, 11, 0, tzinfo=timezone.utc)
    assert tehran_datetime(utc) == fa("1405/09/25 ساعت 14:30")
    with pytest.raises(JalaliError):
        parse_time("24:00")


def test_past_time_rejected():
    now = datetime(2026, 12, 16, 11, 0, tzinfo=timezone.utc)
    with pytest.raises(JalaliError):
        validate_future(now, now)
    with pytest.raises(JalaliError):
        validate_future(datetime(2026, 12, 16, 11, 0, 30, tzinfo=timezone.utc), now)


def test_copy_id_isolated_ltr():
    assert copy_id(-1001234) == "\u2066<code>-1001234</code>\u2069"
    with pytest.raises(ValueError):
        copy_id("12a")


async def test_redis_lease_and_idempotency():
    redis = fakeredis.FakeAsyncRedis()
    identity = bot_identity(BOT_TOKEN)
    assert BOT_TOKEN not in identity
    first, second = PollerLease(redis, identity), PollerLease(redis, identity)
    assert await first.acquire() and not await second.acquire()
    assert await first.renew() and not await second.release() and await first.release()
    service = UpdateIdempotency(redis, identity)
    result, owner = await service.claim(5)
    assert result is ClaimResult.CLAIMED
    assert (await service.claim(5))[0] is ClaimResult.PROCESSING
    assert await service.finish(5, owner)
    assert (await service.claim(5))[0] is ClaimResult.PROCESSED


def test_actor_resolution(app):
    with app.db.tx() as s:
        s.add(ContentAdmin(telegram_user_id=AUTHOR, display_name="نویسنده", status=ADMIN_ACTIVE, created_by=ADMIN_1))
        s.add(ContentAdmin(telegram_user_id=AUTHOR + 1, display_name="غیرفعال", status=ADMIN_INACTIVE,
                           created_by=ADMIN_1))
    assert app.resolver.resolve(ADMIN_2).kind is ActorKind.MAIN_ADMIN
    assert app.resolver.resolve(AUTHOR).kind is ActorKind.CONTENT_ADMIN
    assert app.resolver.resolve(AUTHOR + 1).kind is ActorKind.INACTIVE_CONTENT_ADMIN
    assert app.resolver.resolve(STRANGER).kind is ActorKind.UNKNOWN


async def test_closed_access_unknown_user_gets_no_menu(dp, bot_session):
    bot, session = bot_session
    await dp.feed_update(bot, message_update(STRANGER, "/start"))
    sends = session.calls("SendMessage")
    assert len(sends) == 1 and sends[0].reply_markup is None
    session.clear()
    await dp.feed_update(bot, callback_update(STRANGER, "n:status"))
    assert session.calls("EditMessageText") == [] and session.calls("SendMessage") == []


async def test_group_updates_ignored(dp, bot_session):
    bot, session = bot_session
    await dp.feed_update(bot, message_update(ADMIN_1, "/start", chat_type="supergroup"))
    assert session.requests == []


async def test_main_admins_get_menu_and_status(dp, bot_session):
    bot, session = bot_session
    for admin in (ADMIN_1, ADMIN_2):
        await dp.feed_update(bot, message_update(admin, "/start"))
    assert len(session.calls("SendMessage")) == 2
    assert all(m.reply_markup is not None for m in session.calls("SendMessage"))
    await dp.feed_update(bot, callback_update(ADMIN_1, "n:status"))
    assert any("پایگاه داده" in t for t in texts_sent(session))


async def test_forged_callback_is_neutral(dp, bot_session):
    bot, session = bot_session
    await dp.feed_update(bot, callback_update(ADMIN_1, "zz:forged:1"))
    answers = session.calls("AnswerCallbackQuery")
    assert answers and answers[-1].text


def _alembic(env, *args):
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=ROOT, env=env,
                          capture_output=True, text=True, check=False)


def test_migrations_fresh_sqlite_upgrade_check_downgrade(env):
    full = {**os.environ, **env}
    for args in (("upgrade", "head"), ("check",), ("downgrade", "base"), ("upgrade", "head")):
        result = _alembic(full, *args)
        assert result.returncode == 0, (args, result.stderr, result.stdout)


def test_migration_0008_upgrade_with_existing_records_preserves_data_and_open_builds(env, tmp_path):
    """Upgrade from the previously accepted schema (0007) with representative owner data."""
    import sqlite3

    full = {**os.environ, **env}
    assert _alembic(full, "upgrade", "0007").returncode == 0
    db = env["DATABASE_URL"].removeprefix("sqlite:///")
    con = sqlite3.connect(db)
    now = "2026-12-01T10:00:00+00:00"
    con.executescript(f"""
        INSERT INTO emoji_packs (id, short_name, title, label, kind, origin, status, is_default, emoji_count,
                                 registered_by, created_at, updated_at)
            VALUES (1, 'srcA', 'Source A', 'A', 'non_adaptive', 'registered', 'active', 1, 2, 1001, '{now}', '{now}');
        INSERT INTO pack_emojis (id, pack_id, position, custom_emoji_id, emoji, file_id, sticker_format, "primary")
            VALUES (11, 1, 0, '501', '😀', 'f501', 'static', 1), (12, 1, 1, '502', '🔥', 'f502', 'static', 1);
        INSERT INTO pack_builds (id, actor_telegram_id, kind, status, source_pack_ids_json, selected_json,
                                 resolutions_json, created_set, added_count, attempts, created_at, updated_at)
            VALUES (5, 1001, 'non_adaptive', 'draft', '[1]', '[12, 11]', '{{"😀": 11}}', 0, 0, 0, '{now}', '{now}'),
                   (6, 1001, 'non_adaptive', 'created', '[1]', '[11]', '{{}}', 1, 1, 1, '{now}', '{now}');
    """)
    con.commit()
    con.close()
    result = _alembic(full, "upgrade", "head")
    assert result.returncode == 0, result.stderr
    assert _alembic(full, "check").returncode == 0
    con = sqlite3.connect(db)
    entries = dict(con.execute("SELECT custom_emoji_id, id FROM pack_build_entries WHERE build_id = 5").fetchall())
    selected, resolutions = con.execute("SELECT selected_json, resolutions_json FROM pack_builds WHERE id = 5").fetchone()
    assert json.loads(selected) == [entries["502"], entries["501"]]  # selection order kept, ids remapped
    assert json.loads(resolutions) == {"😀": entries["501"]}
    assert con.execute("SELECT count(*) FROM pack_build_entries WHERE build_id = 6").fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM emoji_packs").fetchone()[0] == 1  # library untouched
    assert con.execute("SELECT count(*) FROM pack_emojis").fetchone()[0] == 2
    con.close()
    assert _alembic(full, "downgrade", "0007").returncode == 0
