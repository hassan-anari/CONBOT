"""Export the versioned OpenAPI document: ``python -m sender.openapi_export > openapi/v1.json``."""
from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path

from sender.api.app import create_app
from sender.config import load_settings
from sender.transport.fake import FakeTransport


def build_openapi() -> dict:
    tmp = Path(tempfile.mkdtemp())
    settings = load_settings({"DATABASE_URL": f"sqlite:///{tmp}/x.db", "SPOOL_PATH": str(tmp / "s"),
                              "SENDER_TRANSPORT": "fake", "SENDER_ALLOW_FAKE_TRANSPORT": "1",
                              "SENDER_CLIENTS": "doc:" + hashlib.sha256(b"doc").hexdigest()})
    return create_app(settings, transport=FakeTransport(), run_background=False).openapi()


if __name__ == "__main__":
    print(json.dumps(build_openapi(), indent=1, ensure_ascii=False, sort_keys=True))
