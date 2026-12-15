from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from conbot.db import Base, UTCDateTime, utcnow

# ---- Content admin lifecycle (SIGBOT active/inactive/archived) ----
ADMIN_ACTIVE = "active"
ADMIN_INACTIVE = "inactive"
ADMIN_ARCHIVED = "archived"

MODE_REVIEW_REQUIRED = "REVIEW_REQUIRED"
MODE_FAST_FORWARD = "FAST_FORWARD"


class ContentAdmin(Base):
    __tablename__ = "content_admins"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    display_name: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16), default=ADMIN_ACTIVE)
    mode: Mapped[str] = mapped_column(String(24), default=MODE_REVIEW_REQUIRED)
    created_by: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    archived_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class AuditLog(Base):
    """Internal, append-only audit of administrative actions (never shown to content admins)."""

    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_entity", "entity_type", "entity_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor_telegram_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    action: Mapped[str] = mapped_column(String(64))
    entity_type: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    details_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# ---- Destinations (Phase 03) ----
DEST_ACTIVE = "active"
DEST_INACTIVE = "inactive"
DEST_ARCHIVED = "archived"


class Destination(Base):
    __tablename__ = "destinations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    chat_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    title: Mapped[str] = mapped_column(String(255))
    chat_type: Mapped[str] = mapped_column(String(16))
    label: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16), default=DEST_ACTIVE)
    has_avatar: Mapped[bool] = mapped_column(default=False)
    bot_can_post: Mapped[bool] = mapped_column(default=False)
    sender_can_post: Mapped[bool] = mapped_column(default=False)
    verified_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    created_by: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    archived_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class DestinationAssignment(Base):
    """Many-to-many: which content admin's content is published to which destination."""

    __tablename__ = "destination_assignments"

    destination_id: Mapped[int] = mapped_column(ForeignKey("destinations.id", ondelete="CASCADE"), primary_key=True)
    content_admin_id: Mapped[int] = mapped_column(ForeignKey("content_admins.id", ondelete="CASCADE"),
                                                  primary_key=True)
    created_by: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
