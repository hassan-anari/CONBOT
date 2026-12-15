from __future__ import annotations

import fcntl
import logging
import os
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


def acquire_single_owner_lock(path: Path):
    """One process owns the Telethon session (and the spool). Returns the open lock handle."""
    lock_path = Path(str(path) + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(lock_path, "a+")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise ConfigurationError("another Sender process already owns this session/spool (stop it first)")
    os.chmod(lock_path, 0o600)
    return handle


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
        locks = [acquire_single_owner_lock(settings.spool_path / "sender")]
        if settings.transport == "telethon" and settings.telegram_session_path:
            locks.append(acquire_single_owner_lock(settings.telegram_session_path))
    except ConfigurationError as exc:
        LOGGER.error("%s", exc)
        return 3
    app = create_app(settings)
    if settings.host not in ("127.0.0.1", "localhost", "::1"):
        LOGGER.warning("binding to non-loopback host; use an HTTPS reverse proxy for remote access")
    try:
        uvicorn.run(app, host=settings.host, port=settings.port, log_config=None, access_log=False)
    finally:
        for handle in locks:
            handle.close()
    return 0
