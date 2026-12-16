from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from conbot.errors import ConfigurationError

DEFAULT_UI_EMOJI_PACK = "https://t.me/addemoji/tgmacicons"
DEFAULT_BOT_API_BASE_URL = "https://api.telegram.org"
CLOUD_MAX_MEDIA_MB = 20
LOCAL_MAX_MEDIA_MB = 2000
_TOKEN = re.compile(r"^\d{5,}:[A-Za-z0-9_-]{30,}$")


@dataclass(frozen=True, slots=True)
class Settings:
    telegram_bot_token: str = field(repr=False)
    main_admin_ids: frozenset[int]
    premium_pack_owner_id: int
    sender_api_url: str
    sender_api_key: str = field(repr=False)
    database_url: str = "sqlite:///./runtime/conbot.db"
    redis_url: str = "redis://127.0.0.1:6379/0"
    media_path: Path = Path("./runtime/media")
    max_media_bytes: int = 20 * 1024 * 1024
    outbox_poll_seconds: float = 2.0
    reconcile_poll_seconds: float = 10.0
    sender_timeout_seconds: float = 30.0
    log_level: str = "INFO"
    default_ui_pack_link: str = DEFAULT_UI_EMOJI_PACK
    bot_api_base_url: str = DEFAULT_BOT_API_BASE_URL
    bot_api_mode: str = "cloud"  # cloud | local
    local_bot_api_server_dir: Path | None = None
    local_bot_api_files_dir: Path | None = None
    media_download_timeout_seconds: float = 300.0
    album_quiet_seconds: float = 2.0
    album_lock_ttl_seconds: float = 30.0

    @property
    def too_large_code(self) -> str:
        return "media_too_large_cloud" if self.bot_api_mode == "cloud" else "media_too_large"

    def is_main_admin(self, telegram_user_id: int) -> bool:
        return telegram_user_id in self.main_admin_ids


def parse_admin_ids(raw: str) -> frozenset[int]:
    ids: set[int] = set()
    for part in raw.replace(" ", "").split(","):
        if not part:
            continue
        if not part.isascii() or not part.isdigit() or int(part) <= 0 or part != str(int(part)):
            raise ConfigurationError("MAIN_ADMIN_TELEGRAM_IDS must be comma-separated positive integers")
        ids.add(int(part))
    if not ids:
        raise ConfigurationError("MAIN_ADMIN_TELEGRAM_IDS must contain at least one Telegram user ID")
    return frozenset(ids)


def _positive_int(raw: str, key: str) -> int:
    raw = raw.strip()
    if not raw.isascii() or not raw.isdigit() or int(raw) <= 0:
        raise ConfigurationError(f"{key} must be a positive integer")
    return int(raw)


def _float(env: dict[str, str], key: str, default: float) -> float:
    raw = env.get(key, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ConfigurationError(f"{key} must be a number")
    if value <= 0:
        raise ConfigurationError(f"{key} must be positive")
    return value


def validate_sender_url(raw: str) -> str:
    parsed = urlparse(raw.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ConfigurationError("SENDER_API_URL must be an http(s) URL")
    if parsed.query or parsed.fragment or parsed.username or parsed.password:
        raise ConfigurationError("SENDER_API_URL must not contain credentials, query or fragment")
    return raw.strip().rstrip("/")


def validate_bot_api_url(raw: str) -> str:
    parsed = urlparse(raw.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ConfigurationError("BOT_API_BASE_URL must be an http(s) URL")
    if parsed.query or parsed.fragment or parsed.username or parsed.password or parsed.path not in ("", "/"):
        raise ConfigurationError("BOT_API_BASE_URL must be a bare server URL (no path, credentials or query)")
    return raw.strip().rstrip("/")


def load_settings(environ: dict[str, str] | None = None) -> Settings:
    env = dict(os.environ if environ is None else environ)
    token = env.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not _TOKEN.match(token):
        raise ConfigurationError("TELEGRAM_BOT_TOKEN is missing or malformed")
    admins = parse_admin_ids(env.get("MAIN_ADMIN_TELEGRAM_IDS", ""))
    owner = _positive_int(env.get("PREMIUM_PACK_OWNER_TELEGRAM_ID", ""), "PREMIUM_PACK_OWNER_TELEGRAM_ID")
    sender_url = validate_sender_url(env.get("SENDER_API_URL", "http://127.0.0.1:8080"))
    sender_key = env.get("SENDER_API_KEY", "").strip()
    if len(sender_key) < 16:
        raise ConfigurationError("SENDER_API_KEY is missing or too short")
    database_url = env.get("DATABASE_URL", "sqlite:///./runtime/conbot.db").strip()
    if not database_url.startswith("sqlite"):
        raise ConfigurationError("DATABASE_URL must be a SQLite URL")
    redis_url = env.get("REDIS_URL", "redis://127.0.0.1:6379/0").strip()
    if not redis_url.startswith(("redis://", "rediss://", "unix://")):
        raise ConfigurationError("REDIS_URL must be a redis:// URL")
    media = env.get("MEDIA_PATH", "./runtime/media").strip() or "./runtime/media"
    max_media_mb = env.get("MAX_MEDIA_MB", "20").strip() or "20"
    mode = (env.get("BOT_API_MODE", "cloud").strip().lower() or "cloud")
    if mode not in ("cloud", "local"):
        raise ConfigurationError("BOT_API_MODE must be 'cloud' or 'local'")
    base_url = validate_bot_api_url(env.get("BOT_API_BASE_URL", DEFAULT_BOT_API_BASE_URL))
    media_mb = _positive_int(max_media_mb, "MAX_MEDIA_MB")
    if mode == "cloud" and media_mb > CLOUD_MAX_MEDIA_MB:
        raise ConfigurationError("MAX_MEDIA_MB > 20 requires BOT_API_MODE=local (cloud Bot API downloads are "
                                 "limited to 20 MB)")
    if mode == "local" and media_mb > LOCAL_MAX_MEDIA_MB:
        raise ConfigurationError("MAX_MEDIA_MB must be <= 2000 (Bot API upload limit)")
    server_dir = env.get("LOCAL_BOT_API_SERVER_DIR", "").strip()
    files_dir = env.get("LOCAL_BOT_API_FILES_DIR", "").strip()
    if bool(server_dir) != bool(files_dir):
        raise ConfigurationError("LOCAL_BOT_API_SERVER_DIR and LOCAL_BOT_API_FILES_DIR must be set together")
    if server_dir and (mode != "local" or not server_dir.startswith("/") or not Path(files_dir).is_absolute()):
        raise ConfigurationError("local Bot API file mapping requires BOT_API_MODE=local and absolute paths")
    return Settings(
        telegram_bot_token=token,
        main_admin_ids=admins,
        premium_pack_owner_id=owner,
        sender_api_url=sender_url,
        sender_api_key=sender_key,
        database_url=database_url,
        redis_url=redis_url,
        media_path=Path(media),
        max_media_bytes=media_mb * 1024 * 1024,
        bot_api_base_url=base_url,
        bot_api_mode=mode,
        local_bot_api_server_dir=Path(server_dir) if server_dir else None,
        local_bot_api_files_dir=Path(files_dir) if files_dir else None,
        media_download_timeout_seconds=_float(env, "MEDIA_DOWNLOAD_TIMEOUT_SECONDS", 300.0),
        album_quiet_seconds=_float(env, "ALBUM_QUIET_SECONDS", 2.0),
        album_lock_ttl_seconds=_float(env, "ALBUM_LOCK_TTL_SECONDS", 30.0),
        outbox_poll_seconds=_float(env, "OUTBOX_POLL_SECONDS", 2.0),
        reconcile_poll_seconds=_float(env, "RECONCILE_POLL_SECONDS", 10.0),
        sender_timeout_seconds=_float(env, "SENDER_TIMEOUT_SECONDS", 30.0),
        log_level=env.get("LOG_LEVEL", "INFO").upper(),
    )
