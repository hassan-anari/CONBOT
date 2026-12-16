"""Durable media spool owned exclusively by the Sender Service (never a shared filesystem)."""
from __future__ import annotations

import contextlib
import hashlib
import os
import secrets
from pathlib import Path
from typing import BinaryIO

from sender.errors import ApiError

CHUNK = 1024 * 1024


class Spool:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.objects = self.root / "objects"
        self.incoming = self.root / "incoming"

    def init(self) -> None:
        for path in (self.root, self.objects, self.incoming):
            path.mkdir(parents=True, exist_ok=True)
            with contextlib.suppress(OSError):
                os.chmod(path, 0o700)
        # Partial uploads from a crash are never referenced; remove them.
        for leftover in self.incoming.iterdir():
            with contextlib.suppress(OSError):
                leftover.unlink()

    def path_for(self, storage_name: str) -> Path:
        if not storage_name or "/" in storage_name or "\\" in storage_name or storage_name.startswith("."):
            raise ValueError("invalid storage name")
        return self.objects / storage_name

    def write_stream(self, source: BinaryIO, max_bytes: int) -> tuple[str, str, int]:
        """Stream into the spool; returns (storage_name, sha256, size). fsync before rename."""
        storage_name = secrets.token_hex(16)
        tmp = self.incoming / storage_name
        digest = hashlib.sha256()
        size = 0
        try:
            with open(tmp, "wb") as out:
                os.chmod(tmp, 0o600)
                while True:
                    chunk = source.read(CHUNK)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > max_bytes:
                        raise ApiError(413, "payload_too_large", f"asset exceeds {max_bytes} bytes")
                    digest.update(chunk)
                    out.write(chunk)
                out.flush()
                os.fsync(out.fileno())
            if size == 0:
                raise ApiError(422, "validation_error", "asset is empty")
            os.replace(tmp, self.objects / storage_name)
        except BaseException:
            with contextlib.suppress(OSError):
                tmp.unlink()
            raise
        return storage_name, digest.hexdigest(), size

    def delete(self, storage_name: str) -> None:
        with contextlib.suppress(FileNotFoundError):
            self.path_for(storage_name).unlink()
