from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from sender.errors import ConfigurationError

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_CLIENT_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


@dataclass(frozen=True, slots=True)
class ClientConfig:
    client_id: str
    api_key_sha256: str
    storage_quota_bytes: int
    max_active_jobs: int


@dataclass(frozen=True, slots=True)
class Settings:
    database_url: str
    spool_path: Path
    host: str = "127.0.0.1"
    port: int = 8080
    transport: str = "telethon"
    telegram_api_id: int | None = None
    telegram_api_hash: str | None = field(default=None, repr=False)
    telegram_session_path: Path | None = None
    expected_sender_telegram_id: int | None = None
    fake_transport_state: Path | None = None
    clients: tuple[ClientConfig, ...] = ()
    max_asset_bytes: int = 50 * 1024 * 1024
    max_targets_per_job: int = 100
    max_items_per_job: int = 10
    worker_concurrency: int = 2
    max_send_attempts: int = 5
    retry_base_seconds: float = 5.0
    retry_max_seconds: float = 600.0
    account_check_interval_seconds: float = 300.0
    asset_retention_hours: int = 72
    spool_max_total_bytes: int | None = None
    premium_recheck_seconds: float = 0.0  # 0 = always re-check right before a custom-emoji send
    poll_interval_seconds: float = 1.0
    log_level: str = "INFO"

    def client_by_hash(self, digest: str) -> ClientConfig | None:
        import hmac

        found = None
        for client in self.clients:
            if hmac.compare_digest(client.api_key_sha256, digest):
                found = client
        return found


def _int(environ: dict[str, str], key: str, default: int | None = None, *, minimum: int = 0) -> int | None:
    raw = environ.get(key, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigurationError(f"{key} must be an integer")
    if value < minimum:
        raise ConfigurationError(f"{key} must be >= {minimum}")
    return value


def _float(environ: dict[str, str], key: str, default: float) -> float:
    raw = environ.get(key, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ConfigurationError(f"{key} must be a number")
    if value <= 0:
        raise ConfigurationError(f"{key} must be positive")
    return value


def _nonneg_float(environ: dict[str, str], key: str, default: float) -> float:
    raw = environ.get(key, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ConfigurationError(f"{key} must be a number")
    if value < 0:
        raise ConfigurationError(f"{key} must be >= 0")
    return value


def parse_clients(raw: str, *, default_quota: int, default_jobs: int) -> tuple[ClientConfig, ...]:
    """Parse ``SENDER_CLIENTS``: ``client_id:sha256hex[:quota_mb[:max_active_jobs]]`` separated by ``;``.

    Only SHA-256 digests of API keys are configured; plaintext keys never live in Sender config.
    """
    clients: list[ClientConfig] = []
    seen_ids: set[str] = set()
    seen_hashes: set[str] = set()
    for chunk in raw.split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        parts = chunk.split(":")
        if len(parts) < 2 or len(parts) > 4:
            raise ConfigurationError("SENDER_CLIENTS entry is malformed")
        client_id, digest = parts[0].strip(), parts[1].strip().lower()
        if not _CLIENT_ID.match(client_id):
            raise ConfigurationError("SENDER_CLIENTS client id is invalid")
        if not _HEX64.match(digest):
            raise ConfigurationError("SENDER_CLIENTS key digest must be 64 hex chars (sha256)")
        quota = default_quota
        jobs = default_jobs
        try:
            if len(parts) >= 3 and parts[2]:
                quota = int(parts[2]) * 1024 * 1024
            if len(parts) == 4 and parts[3]:
                jobs = int(parts[3])
        except ValueError:
            raise ConfigurationError("SENDER_CLIENTS quota values must be integers")
        if quota <= 0 or jobs <= 0:
            raise ConfigurationError("SENDER_CLIENTS quota values must be positive")
        if client_id in seen_ids or digest in seen_hashes:
            raise ConfigurationError("SENDER_CLIENTS contains duplicates")
        seen_ids.add(client_id)
        seen_hashes.add(digest)
        clients.append(ClientConfig(client_id, digest, quota, jobs))
    return tuple(clients)


def load_settings(environ: dict[str, str] | None = None) -> Settings:
    env = dict(os.environ if environ is None else environ)
    database_url = env.get("DATABASE_URL", "").strip()
    if not database_url:
        raise ConfigurationError("DATABASE_URL is required")
    if not database_url.startswith("sqlite"):
        raise ConfigurationError("DATABASE_URL must be a SQLite URL")
    spool = env.get("SPOOL_PATH", "").strip()
    if not spool:
        raise ConfigurationError("SPOOL_PATH is required")
    transport = env.get("SENDER_TRANSPORT", "telethon").strip().lower()
    if transport not in {"telethon", "fake"}:
        raise ConfigurationError("SENDER_TRANSPORT must be 'telethon' or 'fake'")
    if transport == "fake" and env.get("SENDER_ALLOW_FAKE_TRANSPORT") != "1":
        raise ConfigurationError("fake transport requires SENDER_ALLOW_FAKE_TRANSPORT=1 (tests only)")
    host = env.get("HOST", "127.0.0.1").strip() or "127.0.0.1"
    port = _int(env, "PORT", 8080, minimum=1)
    if port > 65535:
        raise ConfigurationError("PORT is out of range")
    default_quota = (_int(env, "CLIENT_STORAGE_QUOTA_MB", 2048, minimum=1) or 2048) * 1024 * 1024
    default_jobs = _int(env, "CLIENT_MAX_ACTIVE_JOBS", 500, minimum=1) or 500
    clients = parse_clients(env.get("SENDER_CLIENTS", ""), default_quota=default_quota, default_jobs=default_jobs)
    if not clients:
        raise ConfigurationError("SENDER_CLIENTS must configure at least one client")

    api_id = _int(env, "TELEGRAM_API_ID", None, minimum=1)
    api_hash = env.get("TELEGRAM_API_HASH", "").strip() or None
    session_raw = env.get("TELEGRAM_SESSION_PATH", "").strip()
    expected = _int(env, "EXPECTED_SENDER_TELEGRAM_ID", None, minimum=1)
    if transport == "telethon":
        missing = [name for name, value in (
            ("TELEGRAM_API_ID", api_id), ("TELEGRAM_API_HASH", api_hash),
            ("TELEGRAM_SESSION_PATH", session_raw), ("EXPECTED_SENDER_TELEGRAM_ID", expected),
        ) if not value]
        if missing:
            raise ConfigurationError("missing required settings: " + ", ".join(missing))
    fake_state = env.get("FAKE_TRANSPORT_STATE", "").strip()
    return Settings(
        database_url=database_url,
        spool_path=Path(spool),
        host=host,
        port=port,
        transport=transport,
        telegram_api_id=api_id,
        telegram_api_hash=api_hash,
        telegram_session_path=Path(session_raw) if session_raw else None,
        expected_sender_telegram_id=expected,
        fake_transport_state=Path(fake_state) if fake_state else None,
        clients=clients,
        max_asset_bytes=(_int(env, "MAX_ASSET_MB", 50, minimum=1) or 50) * 1024 * 1024,
        max_targets_per_job=_int(env, "MAX_TARGETS_PER_JOB", 100, minimum=1) or 100,
        worker_concurrency=_int(env, "WORKER_CONCURRENCY", 2, minimum=1) or 2,
        max_send_attempts=_int(env, "MAX_SEND_ATTEMPTS", 5, minimum=1) or 5,
        retry_base_seconds=_float(env, "RETRY_BASE_SECONDS", 5.0),
        retry_max_seconds=_float(env, "RETRY_MAX_SECONDS", 600.0),
        account_check_interval_seconds=_float(env, "ACCOUNT_CHECK_INTERVAL_SECONDS", 300.0),
        asset_retention_hours=_int(env, "ASSET_RETENTION_HOURS", 72, minimum=1) or 72,
        spool_max_total_bytes=((_int(env, "SPOOL_MAX_TOTAL_MB", None, minimum=1) or 0) * 1024 * 1024) or None,
        premium_recheck_seconds=_nonneg_float(env, "PREMIUM_RECHECK_SECONDS", 0.0),
        poll_interval_seconds=_float(env, "WORKER_POLL_SECONDS", 1.0),
        log_level=env.get("LOG_LEVEL", "INFO").upper(),
    )
