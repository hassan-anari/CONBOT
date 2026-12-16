"""E01/E05: real `python -m sender serve` process start with the fake transport (no Telegram), health check,
exclusive spool ownership against a second process, clean stop. Runs on Linux and on the Windows CI job."""
from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _env(tmp_path: Path, port: int) -> dict[str, str]:
    state = tmp_path / "fake.json"
    state.write_text(json.dumps({"account": {"user_id": 42, "premium": True, "authorized": True}, "chats": {},
                                 "rules": []}))
    return {**{k: v for k, v in os.environ.items() if k != "DATABASE_URL"},
            "DATABASE_URL": f"sqlite:///{(tmp_path / 'sender.db').as_posix()}",
            "SPOOL_PATH": str(tmp_path / "spool"), "SENDER_TRANSPORT": "fake", "SENDER_ALLOW_FAKE_TRANSPORT": "1",
            "FAKE_TRANSPORT_STATE": str(state), "EXPECTED_SENDER_TELEGRAM_ID": "42",
            "SENDER_CLIENTS": f"conbot:{hashlib.sha256(b'smoke-key-0123456789').hexdigest()}",
            "HOST": "127.0.0.1", "PORT": str(port), "LOG_LEVEL": "WARNING"}


def test_sender_process_starts_serves_health_and_refuses_a_second_owner(tmp_path):
    port = _port()
    env = _env(tmp_path, port)
    migrate = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env,
                             capture_output=True, text=True, timeout=120)
    assert migrate.returncode == 0, migrate.stderr
    log = open(tmp_path / "sender.log", "wb")
    proc = subprocess.Popen([sys.executable, "-m", "sender", "--env-file", str(tmp_path / "none.env"), "serve"],
                            cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        deadline = time.time() + 30
        while True:
            assert proc.poll() is None, (tmp_path / "sender.log").read_text(errors="replace")
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never via a proxy
                with opener.open(f"http://127.0.0.1:{port}/health", timeout=1) as resp:
                    if resp.status == 200:
                        break
            except OSError:
                pass
            assert time.time() < deadline, "sender did not start"
            time.sleep(0.2)
        second = subprocess.run([sys.executable, "-m", "sender", "--env-file", str(tmp_path / "none.env"), "serve"],
                                cwd=ROOT, env={**env, "PORT": str(_port())}, capture_output=True, text=True,
                                timeout=60)
        assert second.returncode == 3  # exclusive spool/session ownership, non-blocking refusal
    finally:
        proc.terminate()
        try:
            proc.wait(20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(10)
        log.close()
