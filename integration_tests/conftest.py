"""Run the Sender Service as a SEPARATE PROCESS (own interpreter, DB, spool, fake Telegram transport)
and drive it over HTTP from CONBOT's real client/outbox code. No shared files or databases."""
from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

REPO = Path(__file__).resolve().parent.parent
SENDER_DIR = REPO / "sender_service"
BOT_DIR = REPO / "content_bot"
if str(BOT_DIR) not in sys.path:
    sys.path.insert(0, str(BOT_DIR))

SENDER_PYTHON = os.environ.get("SENDER_PYTHON", sys.executable)
CONBOT_KEY = "integration-conbot-key-0123456789"
OTHER_KEY = "integration-other-key-9876543210"
ACCOUNT_ID = 777000111
BOT_TOKEN = "123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class SenderProcess:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.port = _free_port()
        self.state = root / "fake_telegram.json"
        self.state.write_text(json.dumps({"account": {"user_id": ACCOUNT_ID, "premium": True, "authorized": True},
                                          "chats": {}, "rules": []}))
        self.env = {
            **{k: v for k, v in os.environ.items() if k not in ("DATABASE_URL",)},
            "DATABASE_URL": f"sqlite:///{root}/sender/sender.db",
            "SPOOL_PATH": str(root / "sender" / "spool"),
            "SENDER_TRANSPORT": "fake", "SENDER_ALLOW_FAKE_TRANSPORT": "1",
            "FAKE_TRANSPORT_STATE": str(self.state), "EXPECTED_SENDER_TELEGRAM_ID": str(ACCOUNT_ID),
            "SENDER_CLIENTS": (f"conbot:{hashlib.sha256(CONBOT_KEY.encode()).hexdigest()};"
                               f"other:{hashlib.sha256(OTHER_KEY.encode()).hexdigest()}"),
            "HOST": "127.0.0.1", "PORT": str(self.port), "WORKER_POLL_SECONDS": "0.1",
            "RETRY_BASE_SECONDS": "0.2", "RETRY_MAX_SECONDS": "1", "ACCOUNT_CHECK_INTERVAL_SECONDS": "0.5",
            "LOG_LEVEL": "WARNING",
        }
        self.proc: subprocess.Popen | None = None
        self.log = root / "sender.log"
        migrate = subprocess.run([SENDER_PYTHON, "-m", "alembic", "upgrade", "head"], cwd=SENDER_DIR, env=self.env,
                                 capture_output=True, text=True)
        assert migrate.returncode == 0, migrate.stderr

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> None:
        self.proc = subprocess.Popen([SENDER_PYTHON, "-m", "sender", "--env-file", "/nonexistent", "serve"],
                                     cwd=SENDER_DIR, env=self.env, stdout=open(self.log, "ab"),
                                     stderr=subprocess.STDOUT)
        deadline = time.time() + 20
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("sender exited: " + self.log.read_text()[-2000:])
            try:
                if httpx.get(self.url + "/health", timeout=0.5, trust_env=False).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
        raise RuntimeError("sender did not start")

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None

    def wait_exit(self, timeout: float = 15) -> int:
        assert self.proc is not None
        code = self.proc.wait(timeout)
        self.proc = None
        return code

    # fake Telegram control (the fake transport re-reads this file on every call)
    def _mutate(self, fn) -> None:
        state = json.loads(self.state.read_text())
        fn(state)
        tmp = self.state.with_suffix(".tmp")
        tmp.write_text(json.dumps(state))
        os.replace(tmp, self.state)

    def add_chat(self, chat_id: int, **info) -> None:
        self._mutate(lambda s: s["chats"].__setitem__(str(chat_id), {"title": f"chat {chat_id}", "type": "channel",
                                                                    "is_admin": True, "can_post": True, **info}))

    def add_rule(self, **rule) -> None:
        self._mutate(lambda s: s["rules"].append({"times": 1, "phase": "dispatch", **rule}))

    def set_account(self, **values) -> None:
        self._mutate(lambda s: s["account"].update(values))

    def sent(self) -> list[dict]:
        log = self.state.with_suffix(".sent.jsonl")
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines() if line.strip()]


@pytest.fixture
def sender(tmp_path):
    proc = SenderProcess(tmp_path)
    proc.start()
    yield proc
    proc.stop()


@pytest.fixture
def conbot_app(tmp_path, sender):
    """CONBOT side: its own DB (migrated with Alembic), own media dir, real HTTP SenderClient."""
    env = {"TELEGRAM_BOT_TOKEN": BOT_TOKEN, "MAIN_ADMIN_TELEGRAM_IDS": "1001,1002",
           "PREMIUM_PACK_OWNER_TELEGRAM_ID": "1001", "SENDER_API_URL": sender.url, "SENDER_API_KEY": CONBOT_KEY,
           "DATABASE_URL": f"sqlite:///{tmp_path}/conbot/conbot.db", "REDIS_URL": "redis://127.0.0.1:6379/15",
           "MEDIA_PATH": str(tmp_path / "conbot" / "media"), "SENDER_TIMEOUT_SECONDS": "10"}
    migrate = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BOT_DIR,
                             env={**os.environ, **env}, capture_output=True, text=True)
    assert migrate.returncode == 0, migrate.stderr
    from conbot.app import AppContext
    from conbot.config import load_settings

    app = AppContext.build(load_settings(env))
    yield app
    app.db.dispose()


def wait_for(predicate, timeout: float = 15.0, interval: float = 0.1):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError(f"condition not met in {timeout}s (last={last!r})")
