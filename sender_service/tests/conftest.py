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
