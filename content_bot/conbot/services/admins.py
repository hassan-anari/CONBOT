"""Content admin registration and lifecycle (Main Admin only)."""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select

from conbot.database import Database
from conbot.db import utcnow
from conbot.errors import Conflict, DomainError, NotFound
from conbot.models import (
    ADMIN_ACTIVE,
    ADMIN_ARCHIVED,
    ADMIN_INACTIVE,
    MODE_FAST_FORWARD,
    MODE_REVIEW_REQUIRED,
    ContentAdmin,
    Destination,
    DestinationAssignment,
)
from conbot.pagination import PAGE_SIZE, Page, clamp_page
from conbot.services.audit import audit
from conbot.services.events import author_revoked

FILTERS = {"a": (ADMIN_ACTIVE,), "i": (ADMIN_INACTIVE,), "r": (ADMIN_ARCHIVED,)}


@dataclass(frozen=True, slots=True)
class AdminView:
    id: int
    telegram_user_id: int
    display_name: str
    status: str
    mode: str
    destination_count: int


def parse_telegram_user_id(raw: str) -> int:
    from conbot.jalali import normalize_digits

    value = normalize_digits((raw or "").strip())
    if not value.isascii() or not value.isdigit() or value != str(int(value)) or not 0 < int(value) < 2**63:
        raise DomainError("invalid_user_id")
    return int(value)


def validate_display_name(raw: str) -> str:
    name = " ".join((raw or "").split())
    if not 1 <= len(name) <= 64:
        raise DomainError("invalid_name")
    return name


class AdminService:
    def __init__(self, db: Database, main_admin_ids: frozenset[int]) -> None:
        self.db = db
        self.main_admin_ids = main_admin_ids

    def _view(self, s, row: ContentAdmin) -> AdminView:
        count = s.scalar(select(func.count()).select_from(DestinationAssignment).where(
            DestinationAssignment.content_admin_id == row.id)) or 0
        return AdminView(row.id, row.telegram_user_id, row.display_name, row.status, row.mode, count)

    def register(self, actor: int, telegram_user_id: int, display_name: str) -> AdminView:
        if telegram_user_id in self.main_admin_ids:
            raise Conflict("is_main_admin")
        name = validate_display_name(display_name)
        with self.db.tx() as s:
            if s.scalar(select(ContentAdmin.id).where(ContentAdmin.telegram_user_id == telegram_user_id)):
                raise Conflict("duplicate_admin")
            row = ContentAdmin(telegram_user_id=telegram_user_id, display_name=name, status=ADMIN_ACTIVE,
                               mode=MODE_REVIEW_REQUIRED, created_by=actor)
            s.add(row)
            s.flush()
            audit(s, actor, "content_admin.register", "content_admin", row.id, telegram_user_id=telegram_user_id)
            return self._view(s, row)

    def get(self, admin_id: int) -> AdminView:
        with self.db.tx() as s:
            row = s.get(ContentAdmin, admin_id)
            if row is None:
                raise NotFound("content_admin")
            return self._view(s, row)

    def list(self, filter_code: str, page: int) -> Page[AdminView]:
        statuses = FILTERS.get(filter_code, FILTERS["a"])
        page = clamp_page(page)
        with self.db.tx() as s:
            where = ContentAdmin.status.in_(statuses)
            total = s.scalar(select(func.count()).select_from(ContentAdmin).where(where)) or 0
            rows = s.scalars(select(ContentAdmin).where(where).order_by(ContentAdmin.id)
                             .offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE)).all()
            return Page(tuple(self._view(s, r) for r in rows), page, total)

    def set_status(self, actor: int, admin_id: int, target: str) -> AdminView:
        if target not in (ADMIN_ACTIVE, ADMIN_INACTIVE, ADMIN_ARCHIVED):
            raise DomainError("invalid_status")
        with self.db.tx() as s:
            row = s.get(ContentAdmin, admin_id)
            if row is None:
                raise NotFound("content_admin")
            if row.status == ADMIN_ARCHIVED or row.status == target:
                raise DomainError("invalid_transition")
            previous = row.status
            row.status = target
            row.updated_at = utcnow()
            if target == ADMIN_ARCHIVED:
                row.archived_at = row.updated_at
            audit(s, actor, "content_admin.status", "content_admin", row.id, before=previous, after=target)
            if target in (ADMIN_INACTIVE, ADMIN_ARCHIVED):
                # Revocation: stop every unsent publication of this admin (reactivation never restores them).
                author_revoked(s, row.id, target, actor)
            return self._view(s, row)

    def set_mode(self, actor: int, admin_id: int, mode: str) -> AdminView:
        if mode not in (MODE_REVIEW_REQUIRED, MODE_FAST_FORWARD):
            raise DomainError("invalid_mode")
        with self.db.tx() as s:
            row = s.get(ContentAdmin, admin_id)
            if row is None or row.status == ADMIN_ARCHIVED:
                raise NotFound("content_admin")
            if row.mode == mode:
                return self._view(s, row)
            previous, row.mode, row.updated_at = row.mode, mode, utcnow()
            # Mode is snapshotted onto each draft at creation; this only affects new content.
            audit(s, actor, "content_admin.mode", "content_admin", row.id, before=previous, after=mode)
            return self._view(s, row)

    def assigned_destination_ids(self, admin_id: int) -> set[int]:
        with self.db.tx() as s:
            return set(s.scalars(select(DestinationAssignment.destination_id).where(
                DestinationAssignment.content_admin_id == admin_id)))

    def active_admins_page(self, page: int) -> Page[AdminView]:
        return self.list("a", page)

    def eligible_targets(self, admin_id: int) -> list[tuple[int, int]]:
        """(destination_id, chat_id) of ACTIVE destinations currently assigned to an ACTIVE admin."""
        with self.db.tx() as s:
            rows = s.execute(select(Destination.id, Destination.chat_id)
                             .join(DestinationAssignment, DestinationAssignment.destination_id == Destination.id)
                             .join(ContentAdmin, ContentAdmin.id == DestinationAssignment.content_admin_id)
                             .where(DestinationAssignment.content_admin_id == admin_id,
                                    ContentAdmin.status == ADMIN_ACTIVE,
                                    Destination.status == "active").order_by(Destination.id)).all()
            return [(r[0], r[1]) for r in rows]
