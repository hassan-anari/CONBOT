"""A13: migrations on fresh SQLite for BOTH services (each with its own interpreter), repository
hygiene (no sessions/env/db files, no real-looking secrets) and no cross-service imports."""
from __future__ import annotations

import os
import re
import subprocess
import sys

import pytest

from integration_tests.conftest import BOT_DIR, REPO, SENDER_DIR, SENDER_PYTHON


@pytest.mark.parametrize("service_dir,python", [(SENDER_DIR, SENDER_PYTHON), (BOT_DIR, sys.executable)])
def test_fresh_sqlite_upgrade_check_downgrade(tmp_path, service_dir, python):
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{tmp_path}/fresh.db"}
    for args in (("upgrade", "head"), ("check",), ("current",), ("downgrade", "base"), ("upgrade", "head")):
        result = subprocess.run([python, "-m", "alembic", *args], cwd=service_dir, env=env, capture_output=True,
                                text=True)
        assert result.returncode == 0, (service_dir.name, args, result.stderr)
    tables = subprocess.run([python, "-c", "import sqlite3,sys;c=sqlite3.connect(sys.argv[1]);"
                             "print(c.execute('PRAGMA journal_mode').fetchone()[0])", f"{tmp_path}/fresh.db"],
                            capture_output=True, text=True)
    assert tables.returncode == 0


def _tracked_files() -> list[str]:
    try:
        out = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True).stdout
        files = [f for f in out.splitlines() if f]
        if files:
            return files
    except (OSError, subprocess.CalledProcessError):
        pass
    skip = {".git", "__pycache__", ".pytest_cache", ".ruff_cache", ".venv", "venv", "runtime"}
    result = []
    for root, dirs, names in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in skip]
        result.extend(os.path.relpath(os.path.join(root, n), REPO) for n in names)
    return result


FORBIDDEN = re.compile(r"(\.session$|\.session-journal$|(^|/)\.env$|\.db$|\.sqlite3?$|-wal$|-shm$)")
SECRET_PATTERNS = [re.compile(r"\b\d{8,10}:AA[A-Za-z0-9_-]{33}\b"),  # real-looking bot token
                   re.compile(r"(?i)api_hash\s*=\s*[0-9a-f]{32}\b")]


def test_no_sessions_env_or_databases_committed():
    assert [f for f in _tracked_files() if FORBIDDEN.search(f)] == []


def test_no_real_looking_secrets_in_sources():
    offenders = []
    for rel in _tracked_files():
        if not rel.endswith((".py", ".md", ".example", ".ini", ".yml", ".toml", ".txt", ".json")):
            continue
        text = (REPO / rel).read_text(encoding="utf-8", errors="ignore")
        for pattern in SECRET_PATTERNS:
            for match in pattern.findall(text):
                placeholder = "AAAAAAAAAAAAAAAA" in str(match) or "0123456789abcdef0123456789abcdef" in str(match)
                if not placeholder:  # obvious test placeholders are allowed
                    offenders.append(rel)
    assert offenders == []


def test_no_cross_service_imports():
    pattern_bot = re.compile(r"^\s*(from|import)\s+sender(\.|\s|$)", re.M)
    pattern_sender = re.compile(r"^\s*(from|import)\s+conbot", re.M)
    for path in BOT_DIR.rglob("*.py"):
        assert not pattern_bot.search(path.read_text(encoding="utf-8")), path
    for path in SENDER_DIR.rglob("*.py"):
        assert not pattern_sender.search(path.read_text(encoding="utf-8")), path


def test_env_examples_have_placeholders_only():
    bot = (BOT_DIR / ".env.example").read_text()
    sender = (SENDER_DIR / ".env.example").read_text()
    for key in ("TELEGRAM_BOT_TOKEN", "MAIN_ADMIN_TELEGRAM_IDS", "PREMIUM_PACK_OWNER_TELEGRAM_ID", "SENDER_API_URL",
                "SENDER_API_KEY", "DATABASE_URL", "REDIS_URL", "MEDIA_PATH"):
        assert f"{key}=" in bot
    for key in ("TELEGRAM_API_ID", "TELEGRAM_API_HASH", "TELEGRAM_SESSION_PATH", "EXPECTED_SENDER_TELEGRAM_ID",
                "SENDER_CLIENTS", "HOST=127.0.0.1", "PORT=8080", "DATABASE_URL", "SPOOL_PATH"):
        assert key in sender
    assert "-100" not in bot and "-100" not in sender  # no destination IDs in ENV
