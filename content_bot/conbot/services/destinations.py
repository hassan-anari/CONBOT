"""Destination registration (bot UI only), verification of bot AND Sender rights, assignments."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from sqlalchemy import func, select

from conbot.database import Database
from conbot.db import utcnow
from conbot.errors import Conflict, DomainError, NotFound
from conbot.jalali import normalize_digits
from conbot.models import (
    ADMIN_ACTIVE,
    DEST_ACTIVE,
    DEST_ARCHIVED,
    DEST_INACTIVE,
    ContentAdmin,
    Destination,
    DestinationAssignment,
)
from conbot.pagination import PAGE_SIZE, Page, clamp_page
from conbot.sender_client import SenderApiError, SenderClient, SenderUnavailable
from conbot.services.audit import audit
from conbot.services.events import target_revoked

FILTERS = {"a": (DEST_ACTIVE,), "i": (DEST_INACTIVE,), "r": (DEST_ARCHIVED,)}
_USERNAME = re.compile(r"^@?([A-Za-z][A-Za-z0-9_]{3,31})$")
_LINK = re.compile(r"^(?:https?://)?(?:t\.me|telegram\.me)/([A-Za-z][A-Za-z0-9_]{3,31})/?$")


@dataclass(frozen=True, slots=True)
class Inspection:
    chat_id: int
    title: str
    chat_type: str
    photo_file_id: str | None
    bot_is_admin: bool
    bot_can_post: bool
    sender_is_admin: bool
    sender_can_post: bool
    sender_error: str | None = None

    @property
    def usable(self) -> bool:
        return self.bot_can_post and self.sender_can_post

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class DestinationView:
    id: int
    chat_id: int
    title: str
    chat_type: str
    label: str
    status: str
    admin_count: int


def normalize_chat_ref(raw: str) -> int | str:
    """Accept -100… ids, bare channel ids, @username or t.me links. Returns int id or '@username'."""
    value = normalize_digits((raw or "").strip())
    if re.fullmatch(r"-?\d{1,20}", value):
        number = int(value)
        if number > 0:
            if value.startswith("100") and len(value) >= 13:
                number = -number  # "100…" pasted without the minus sign
            else:
                number = int(f"-100{value}")
        if number == 0 or abs(number) >= 2**63:
            raise DomainError("invalid_chat_id")
        return number
    for pattern in (_LINK, _USERNAME):
        match = pattern.match(value)
        if match:
            return "@" + match.group(1)
    raise DomainError("invalid_chat_id")


class DestinationService:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def inspect(self, bot: Bot, sender: SenderClient, chat_ref: int | str) -> Inspection:
        """Network only; nothing is written. Raises DomainError with a safe code."""
        try:
            chat = await bot.get_chat(chat_ref)
        except TelegramAPIError:
            raise DomainError("bot_cannot_access")
        if chat.type == "private":
            raise DomainError("private_chat")
        chat_type = "channel" if chat.type == "channel" else ("supergroup" if chat.type == "supergroup" else "group")
        try:
            me = await bot.get_me()
            member = await bot.get_chat_member(chat.id, me.id)
        except TelegramAPIError:
            raise DomainError("bot_cannot_access")
        bot_is_admin = member.status in ("administrator", "creator")
        if chat_type == "channel":
            bot_can_post = member.status == "creator" or bool(getattr(member, "can_post_messages", False))
        else:
            bot_can_post = bot_is_admin
        sender_is_admin = sender_can_post = False
        sender_error = None
        try:
            result = await sender.inspect(chat.id)
            if int(result["chat_id"]) != int(chat.id):
                sender_error = "sender_chat_mismatch"
            else:
                sender_is_admin = bool(result.get("sender_is_admin"))
                sender_can_post = bool(result.get("sender_can_post"))
        except SenderApiError as exc:
            sender_error = exc.code
        except SenderUnavailable:
            sender_error = "sender_unavailable"
        photo = chat.photo.big_file_id if chat.photo else None
        return Inspection(chat.id, chat.title or "", chat_type, photo, bot_is_admin, bot_can_post,
                          sender_is_admin, sender_can_post, sender_error)

    def is_registered(self, chat_id: int) -> bool:
        with self.db.tx() as s:
            return s.scalar(select(Destination.id).where(Destination.chat_id == chat_id)) is not None

    @staticmethod
    def clean_label(label: str | None) -> str:
        """The destination label rule (registration and rename): whitespace-normalised, 1..64 characters."""
        label = " ".join((label or "").split())
        if not 1 <= len(label) <= 64:
            raise DomainError("invalid_label")
        return label

    @staticmethod
    def default_label(inspection: Inspection) -> str:
        return (inspection.title or str(inspection.chat_id))[:128]

    def register(self, actor: int, inspection: Inspection, label: str | None = None) -> DestinationView:
        """``label`` None -> the Telegram title (previous behaviour); otherwise validated by ``clean_label``.
        Posting rights and duplicates are re-checked here at confirmation time."""
        final_label = self.default_label(inspection) if label is None else self.clean_label(label)
        if not inspection.usable:
            raise DomainError("insufficient_rights")
        with self.db.tx() as s:
            if s.scalar(select(Destination.id).where(Destination.chat_id == inspection.chat_id)):
                raise Conflict("duplicate_destination")
            row = Destination(chat_id=inspection.chat_id, title=inspection.title[:255], chat_type=inspection.chat_type,
                              label=final_label, status=DEST_ACTIVE,
                              has_avatar=bool(inspection.photo_file_id), bot_can_post=True, sender_can_post=True,
                              verified_at=utcnow(), created_by=actor)
            s.add(row)
            s.flush()
            audit(s, actor, "destination.register", "destination", row.id, chat_id=row.chat_id, type=row.chat_type)
            return self._view(s, row)

    def reverify(self, actor: int, destination_id: int, inspection: Inspection) -> DestinationView:
        with self.db.tx() as s:
            row = s.get(Destination, destination_id)
            if row is None or row.chat_id != inspection.chat_id:
                raise NotFound("destination")
            row.title = inspection.title[:255] or row.title
            row.bot_can_post, row.sender_can_post = inspection.bot_can_post, inspection.sender_can_post
            row.verified_at = row.updated_at = utcnow()
            audit(s, actor, "destination.reverify", "destination", row.id, usable=inspection.usable)
            return self._view(s, row)

    def _view(self, s, row: Destination) -> DestinationView:
        count = s.scalar(select(func.count()).select_from(DestinationAssignment).where(
            DestinationAssignment.destination_id == row.id)) or 0
        return DestinationView(row.id, row.chat_id, row.title, row.chat_type, row.label, row.status, count)

    def get(self, destination_id: int) -> DestinationView:
        with self.db.tx() as s:
            row = s.get(Destination, destination_id)
            if row is None:
                raise NotFound("destination")
            return self._view(s, row)

    def list(self, filter_code: str, page: int) -> Page[DestinationView]:
        statuses = FILTERS.get(filter_code, FILTERS["a"])
        page = clamp_page(page)
        with self.db.tx() as s:
            where = Destination.status.in_(statuses)
            total = s.scalar(select(func.count()).select_from(Destination).where(where)) or 0
            rows = s.scalars(select(Destination).where(where).order_by(Destination.id)
                             .offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE)).all()
            return Page(tuple(self._view(s, r) for r in rows), page, total)

    def rename(self, actor: int, destination_id: int, label: str) -> DestinationView:
        label = self.clean_label(label)
        with self.db.tx() as s:
            row = s.get(Destination, destination_id)
            if row is None or row.status == DEST_ARCHIVED:
                raise NotFound("destination")
            previous, row.label, row.updated_at = row.label, label, utcnow()
            audit(s, actor, "destination.rename", "destination", row.id, before=previous, after=label)
            return self._view(s, row)

    def set_status(self, actor: int, destination_id: int, target: str) -> DestinationView:
        if target not in (DEST_ACTIVE, DEST_INACTIVE, DEST_ARCHIVED):
            raise DomainError("invalid_status")
        with self.db.tx() as s:
            row = s.get(Destination, destination_id)
            if row is None:
                raise NotFound("destination")
            if row.status == DEST_ARCHIVED or row.status == target:
                raise DomainError("invalid_transition")
            previous, row.status, row.updated_at = row.status, target, utcnow()
            if target == DEST_ARCHIVED:
                row.archived_at = row.updated_at
            audit(s, actor, "destination.status", "destination", row.id, before=previous, after=target)
            if target != DEST_ACTIVE:
                target_revoked(s, row.id, None, actor)
            return self._view(s, row)

    # ---- assignments ---------------------------------------------------------------------------
    def is_assigned(self, destination_id: int, admin_id: int) -> bool:
        with self.db.tx() as s:
            return s.get(DestinationAssignment, (destination_id, admin_id)) is not None

    def assign(self, actor: int, destination_id: int, admin_id: int) -> None:
        with self.db.tx() as s:
            dest = s.get(Destination, destination_id)
            admin = s.get(ContentAdmin, admin_id)
            if dest is None or dest.status == DEST_ARCHIVED or admin is None or admin.status != ADMIN_ACTIVE:
                raise NotFound("assignment")
            if s.get(DestinationAssignment, (destination_id, admin_id)) is not None:
                return
            s.add(DestinationAssignment(destination_id=destination_id, content_admin_id=admin_id, created_by=actor))
            audit(s, actor, "assignment.add", "destination", destination_id, content_admin_id=admin_id)

    def unassign(self, actor: int, destination_id: int, admin_id: int) -> bool:
        with self.db.tx() as s:
            row = s.get(DestinationAssignment, (destination_id, admin_id))
            if row is None:
                return False
            s.delete(row)
            audit(s, actor, "assignment.remove", "destination", destination_id, content_admin_id=admin_id)
            target_revoked(s, destination_id, admin_id, actor)
            return True

    def assigned_admin_ids(self, destination_id: int) -> set[int]:
        with self.db.tx() as s:
            return set(s.scalars(select(DestinationAssignment.content_admin_id).where(
                DestinationAssignment.destination_id == destination_id)))

    def assignable_destinations(self, page: int) -> Page[DestinationView]:
        return self.list("a", page)
