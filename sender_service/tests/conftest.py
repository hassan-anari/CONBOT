from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

KEY_A = "client-a-test-key-0123456789abcdef"
KEY_B = "client-b-test-key-fedcba9876543210"


def digest(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


@pytest.fixture
def base_env(tmp_path: Path) -> dict[str, str]:
    return {
        "DATABASE_URL": f"sqlite:///{tmp_path}/sender.db",
        "SPOOL_PATH": str(tmp_path / "spool"),
        "SENDER_TRANSPORT": "fake",
        "SENDER_ALLOW_FAKE_TRANSPORT": "1",
        "SENDER_CLIENTS": f"alpha:{digest(KEY_A)};beta:{digest(KEY_B)}:1:3",
        "WORKER_POLL_SECONDS": "0.05",
        "RETRY_BASE_SECONDS": "0.1",
        "RETRY_MAX_SECONDS": "0.5",
    }


class Harness:
    """In-process Sender app with the fake transport; the worker is driven explicitly."""

    def __init__(self, settings, transport) -> None:
        from fastapi.testclient import TestClient

        from sender.api.app import create_app
        from sender.db import Base, create_db_engine

        engine = create_db_engine(settings.database_url)
        Base.metadata.create_all(engine)
        engine.dispose()
        self.transport = transport
        self.app = create_app(settings, transport=transport, run_background=False)
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.core = self.app.state.core
        self.worker = self.app.state.worker
        self.monitor = self.app.state.monitor

    def h(self, key: str = KEY_A, **extra) -> dict:
        return {"Authorization": f"Bearer {key}", **extra}

    def upload(self, data: bytes = b"\x89PNG fake image bytes", key: str = KEY_A, **form) -> dict:
        response = self.client.post("/v1/assets", headers=self.h(key), files={"file": ("a.bin", data)}, data=form)
        assert response.status_code == 201, response.text
        return response.json()

    def job(self, body: dict, idem: str, key: str = KEY_A, expect: int | None = 201):
        response = self.client.post("/v1/jobs", headers=self.h(key, **{"Idempotency-Key": idem}), json=body)
        if expect is not None:
            assert response.status_code == expect, response.text
        return response

    def get(self, job_id: str, key: str = KEY_A) -> dict:
        response = self.client.get(f"/v1/jobs/{job_id}", headers=self.h(key))
        assert response.status_code == 200, response.text
        return response.json()

    def run(self, coro_fn, *args):
        return self.client.portal.call(coro_fn, *args)

    def drain(self) -> None:
        self.run(self.worker.run_until_idle)

    def close(self) -> None:
        self.client.__exit__(None, None, None)


@pytest.fixture
def harness(base_env):
    from sender.config import load_settings
    from sender.transport.fake import FakeTransport

    transport = FakeTransport()
    for chat in (-1001, -1002, -1003):
        transport.add_chat(chat)
    h = Harness(load_settings(base_env), transport)
    yield h
    h.close()


def text_job(text: str = "سلام دنیا", targets=(-1001,), **extra) -> dict:
    return {"payload": {"messages": [{"type": "text", "text": text, **extra}]}, "targets": list(targets)}
