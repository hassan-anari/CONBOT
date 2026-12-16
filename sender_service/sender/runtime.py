from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

import uvicorn
from sqlalchemy import create_engine, text

from sender.api.app import create_app
from sender.config import Settings, load_settings
from sender.errors import ConfigurationError
from sender.logging_setup import configure_logging

LOGGER = logging.getLogger("sender")
SERVICE_ROOT = Path(__file__).resolve().parent.parent


def schema_is_current(settings: Settings) -> bool:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(Config(str(SERVICE_ROOT / "alembic.ini"),
                                                attributes={"script_location": str(SERVICE_ROOT / "alembic")}))
    cfg_heads = set(script.get_heads())
    engine = create_engine(settings.database_url)
    try:
        with engine.connect() as conn:
            current = {row[0] for row in conn.execute(text("SELECT version_num FROM alembic_version"))}
    except Exception:
        current = set()
    finally:
        engine.dispose()
    return current == cfg_heads


if sys.platform == "win32":  # pragma: no cover - exercised by the Windows CI job
    import msvcrt

    def _try_lock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)  # byte 0, non-blocking; raises OSError when held

    def _unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _try_lock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


class OwnerLock:
    """An OS-level exclusive lock on ``<path>.lock`` (flock on Unix, msvcrt byte-range lock on byte 0 on
    Windows). The kernel releases it when the process ends, however it ends; the file's existence alone
    means nothing (no stale-file locking)."""

    def __init__(self, lock_path: Path, fd: int) -> None:
        self.path = lock_path
        self._fd: int | None = fd

    def close(self) -> None:
        if self._fd is None:
            return
        fd, self._fd = self._fd, None
        try:
            _unlock(fd)
        except OSError:
            pass
        finally:
            os.close(fd)

    def __enter__(self) -> "OwnerLock":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def acquire_single_owner_lock(path: Path) -> OwnerLock:
    """One process owns the Telethon session (and the spool). Non-blocking: refuses if another owns it."""
    lock_path = Path(str(path) + ".lock")
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0)
        fd = os.open(lock_path, flags, 0o600)
    except OSError as exc:
        raise ConfigurationError(f"cannot open lock file {lock_path.name}: {exc.strerror or exc}") from None
    try:
        if os.fstat(fd).st_size == 0:
            os.write(fd, b"\0")  # Windows locks a byte range; give the file the byte it locks
        _try_lock(fd)
    except OSError:
        os.close(fd)
        raise ConfigurationError("another Sender process already owns this session/spool (stop it first)") from None
    if os.name == "posix":
        try:
            os.chmod(lock_path, 0o600)
        except OSError:
            LOGGER.warning("could not restrict lock file permissions")
    return OwnerLock(lock_path, fd)


def acquire_locks(paths: list[Path]) -> list[OwnerLock]:
    """Acquire all locks or none: a failure releases the locks already taken."""
    taken: list[OwnerLock] = []
    try:
        for path in paths:
            taken.append(acquire_single_owner_lock(path))
    except BaseException:
        for lock in reversed(taken):
            lock.close()
        raise
    return taken


def serve() -> int:
    try:
        settings = load_settings()
    except ConfigurationError as exc:
        print(f"configuration error: {exc}")
        return 2
    configure_logging(settings.log_level)
    if not schema_is_current(settings):
        LOGGER.error("database schema is not at the latest migration; run: alembic upgrade head")
        return 2
    try:
        paths = [settings.spool_path / "sender"]
        if settings.transport == "telethon" and settings.telegram_session_path:
            paths.append(settings.telegram_session_path)
        locks = acquire_locks(paths)
    except ConfigurationError as exc:
        LOGGER.error("%s", exc)
        return 3
    try:
        app = create_app(settings)
    except BaseException:
        for handle in locks:
            handle.close()
        raise
    if settings.host not in ("127.0.0.1", "localhost", "::1"):
        LOGGER.warning("binding to non-loopback host; use an HTTPS reverse proxy for remote access")
    try:
        uvicorn.run(app, host=settings.host, port=settings.port, log_config=None, access_log=False)
    finally:
        for handle in reversed(locks):
            handle.close()
    return 0
