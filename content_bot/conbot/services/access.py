from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from sqlalchemy import select

from conbot.config import Settings
from conbot.database import Database
from conbot.models import ADMIN_ACTIVE, ADMIN_ARCHIVED, ADMIN_INACTIVE, ContentAdmin


class ActorKind(str, Enum):
    MAIN_ADMIN = "main_admin"
    CONTENT_ADMIN = "content_admin"
    INACTIVE_CONTENT_ADMIN = "inactive_content_admin"
    ARCHIVED_CONTENT_ADMIN = "archived_content_admin"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class Actor:
    kind: ActorKind
    telegram_user_id: int
    content_admin_id: int | None = None
    display_name: str | None = None

    @property
    def authorized(self) -> bool:
        return self.kind in {ActorKind.MAIN_ADMIN, ActorKind.CONTENT_ADMIN}

    @property
    def is_main_admin(self) -> bool:
        return self.kind is ActorKind.MAIN_ADMIN

    @property
    def is_content_admin(self) -> bool:
        return self.kind is ActorKind.CONTENT_ADMIN


class ActorResolver:
    """Resolve the role on every update; Main Admins come only from configuration."""

    def __init__(self, settings: Settings, db: Database) -> None:
        self.settings = settings
        self.db = db

    def resolve(self, telegram_user_id: int) -> Actor:
        if self.settings.is_main_admin(telegram_user_id):
            return Actor(ActorKind.MAIN_ADMIN, telegram_user_id)
        with self.db.tx() as s:
            row = s.scalar(select(ContentAdmin).where(ContentAdmin.telegram_user_id == telegram_user_id))
            if row is None:
                return Actor(ActorKind.UNKNOWN, telegram_user_id)
            kind = {ADMIN_ACTIVE: ActorKind.CONTENT_ADMIN, ADMIN_INACTIVE: ActorKind.INACTIVE_CONTENT_ADMIN,
                    ADMIN_ARCHIVED: ActorKind.ARCHIVED_CONTENT_ADMIN}[row.status]
            return Actor(kind, telegram_user_id, row.id, row.display_name)
