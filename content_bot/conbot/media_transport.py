"""Bot API media retrieval for Cloud (default) and an optional self-hosted Local Bot API server.

* Cloud (``BOT_API_MODE=cloud``): Telegram's cloud Bot API serves downloads only up to 20 MB. The
  application limit can only be lower; a larger configured limit is rejected at startup so the
  configuration never implies that the cloud supports more.
* Local (``BOT_API_MODE=local``): a Local Bot API server returns ABSOLUTE ``file_path`` values on its own
  filesystem. CONBOT never assumes it can read that filesystem: it does so only when the operator
  explicitly maps the server's directory (``LOCAL_BOT_API_SERVER_DIR``) to a directory visible to CONBOT
  (``LOCAL_BOT_API_FILES_DIR``); the resolved path must stay inside that directory (no traversal or
  symlink escape). Relative paths are downloaded over HTTP from ``BOT_API_BASE_URL``.

Downloads stream to a temporary file with a running size check and SHA-256 (bounded memory), are fsynced
and atomically renamed. An interrupted or oversized transfer leaves nothing behind and is never
referenced by a payload, so it can never be published. Media bytes then travel to Sender only through
the Sender asset HTTP API (no shared filesystem with Sender).
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import os
import secrets
from pathlib import Path

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest

from conbot.errors import DomainError

CLOUD_MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024
CHUNK = 64 * 1024


def _resolve_local(file_path: str, settings) -> Path:
    server_dir = settings.local_bot_api_server_dir
    files_dir = settings.local_bot_api_files_dir
    if server_dir is None or files_dir is None:
        raise DomainError("local_files_not_configured")
    server_root = Path(os.path.normpath(str(server_dir)))
    requested = Path(os.path.normpath(file_path))
    try:
        relative = requested.relative_to(server_root)
    except ValueError:
        raise DomainError("local_path_rejected")
    if any(part in ("..", "") for part in relative.parts):
        raise DomainError("local_path_rejected")
    root = Path(files_dir).resolve()
    candidate = (root / relative).resolve()
    if candidate != root and root not in candidate.parents:
        raise DomainError("local_path_rejected")  # symlink or traversal escape
    if not candidate.is_file():
        raise DomainError("media_download_failed")
    return candidate


async def _write_stream(chunks, tmp: Path, limit: int) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with open(tmp, "wb") as out:
        os.chmod(tmp, 0o600)
        async for chunk in chunks:
            if not chunk:
                continue
            size += len(chunk)
            if size > limit:
                raise DomainError("media_too_large")
            digest.update(chunk)
            out.write(chunk)
        out.flush()
        os.fsync(out.fileno())
    return digest.hexdigest(), size


async def _file_chunks(path: Path):
    with open(path, "rb") as fh:
        while True:
            chunk = await asyncio.to_thread(fh.read, CHUNK)
            if not chunk:
                return
            yield chunk


async def download_media(bot: Bot, media: dict, media_root: Path, settings) -> dict:
    """Download one Bot API file into CONBOT's own media store. Returns local_name/sha256/size."""
    limit = settings.max_media_bytes
    if media.get("size") and media["size"] > limit:
        raise DomainError(settings.too_large_code)
    media_root.mkdir(parents=True, exist_ok=True)
    try:
        file = await bot.get_file(media["file_id"])
    except TelegramBadRequest as exc:
        if "too big" in str(exc).lower():
            raise DomainError(settings.too_large_code)
        raise DomainError("media_download_failed")
    except TelegramAPIError:
        raise DomainError("media_download_failed")
    if file.file_size and file.file_size > limit:
        raise DomainError(settings.too_large_code)
    name = secrets.token_hex(16)
    tmp = media_root / f".{name}.part"
    final = media_root / f"{name}.bin"
    try:
        path = file.file_path or ""
        if settings.bot_api_mode == "local" and os.path.isabs(path):
            chunks = _file_chunks(_resolve_local(path, settings))
        else:
            url = bot.session.api.file_url(bot.token, path)
            chunks = bot.session.stream_content(url, timeout=int(settings.media_download_timeout_seconds),
                                                chunk_size=CHUNK, raise_for_status=True)
        digest, size = await _write_stream(chunks, tmp, limit)
        if size == 0:
            raise DomainError("media_download_failed")
        os.replace(tmp, final)
    except DomainError as exc:
        with contextlib.suppress(OSError):
            tmp.unlink()
        if exc.code == "media_too_large":
            raise DomainError(settings.too_large_code)
        raise
    except Exception:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise DomainError("media_download_failed")
    except BaseException:  # cancellation/shutdown: never leave a partial file
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise
    return {"local_name": final.name, "sha256": digest, "size": size}


def cleanup_partial(media_root: Path) -> int:
    """Remove interrupted transfers left by a crash (never referenced by any payload)."""
    removed = 0
    if media_root.is_dir():
        for leftover in media_root.glob(".*.part"):
            with contextlib.suppress(OSError):
                leftover.unlink()
                removed += 1
    return removed
