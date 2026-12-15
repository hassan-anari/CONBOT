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


# ---- Emoji packs (Phase 04) ----
PACK_ACTIVE = "active"
PACK_INACTIVE = "inactive"
PACK_REMOVED = "removed"
KIND_ADAPTIVE = "adaptive"
KIND_NON_ADAPTIVE = "non_adaptive"


class EmojiPack(Base):
    """Registry entry for a real Telegram custom emoji set. Never hard-deleted (history)."""

    __tablename__ = "emoji_packs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    short_name: Mapped[str] = mapped_column(String(64), unique=True)
    title: Mapped[str] = mapped_column(String(128))
    label: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(16))
    origin: Mapped[str] = mapped_column(String(16), default="registered")
    status: Mapped[str] = mapped_column(String(16), default=PACK_ACTIVE)
    is_default: Mapped[bool] = mapped_column(default=False)
    emoji_count: Mapped[int] = mapped_column(Integer, default=0)
    registered_by: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class PackEmoji(Base):
    __tablename__ = "pack_emojis"
    __table_args__ = (Index("ix_pack_emojis_pack_pos", "pack_id", "position", unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pack_id: Mapped[int] = mapped_column(ForeignKey("emoji_packs.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    custom_emoji_id: Mapped[str] = mapped_column(String(32))
    emoji: Mapped[str] = mapped_column(String(32))
    file_id: Mapped[str] = mapped_column(String(255))
    sticker_format: Mapped[str] = mapped_column(String(16), default="static")
    # The one custom emoji used for conversion of its Unicode emoji (duplicates resolved explicitly).
    primary: Mapped[bool] = mapped_column(default=False)


class PackBuild(Base):
    """Durable custom pack builder session (selection survives FSM/Redis loss; safe retry)."""

    __tablename__ = "pack_builds"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor_telegram_id: Mapped[int] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft|creating|created|failed|abandoned
    source_pack_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    selected_json: Mapped[str] = mapped_column(Text, default="[]")       # PackEmoji ids, in selection order
    resolutions_json: Mapped[str] = mapped_column(Text, default="{}")    # unicode -> PackEmoji id
    title: Mapped[str | None] = mapped_column(String(64), nullable=True)
    short_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_set: Mapped[bool] = mapped_column(default=False)
    added_count: Mapped[int] = mapped_column(Integer, default=0)
    result_pack_id: Mapped[int | None] = mapped_column(ForeignKey("emoji_packs.id"), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class UiPackSetting(Base):
    """Singleton (id=1): bot UI icon pack, independent of content packs."""

    __tablename__ = "ui_pack_setting"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    short_name: Mapped[str | None] = mapped_column(String(64), nullable=True)  # None = default pack
    mapping_json: Mapped[str] = mapped_column(Text, default="{}")
    updated_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class UiPackCache(Base):
    """Last known semantic mapping of a UI pack (used for the default/fallback pack across restarts)."""

    __tablename__ = "ui_pack_cache"

    short_name: Mapped[str] = mapped_column(String(64), primary_key=True)
    mapping_json: Mapped[str] = mapped_column(Text, default="{}")
    fetched_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# ---- Content workflow (Phase 05) ----
C_DRAFT = "draft"
C_PENDING_REVIEW = "pending_review"
C_REVISION_REQUIRED = "revision_required"
C_AWAITING_NEW_TIME = "awaiting_new_time"
C_APPROVED = "approved"          # approved/bypassed; immutable payload + targets ready for handoff
C_CANCELLED = "cancelled"        # silently cancelled by a Main Admin (never disclosed to the author)
C_ABANDONED = "abandoned"        # abandoned by the author before submission

R_DRAFT = "draft"
R_SUBMITTED = "submitted"
R_APPROVED = "approved"
R_REJECTED = "rejected"
R_SUPERSEDED = "superseded"


class Content(Base):
    __tablename__ = "contents"
    __table_args__ = (Index("ix_contents_author_status", "author_id", "status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("content_admins.id"))
    author_telegram_id: Mapped[int] = mapped_column(BigInteger)
    mode: Mapped[str] = mapped_column(String(24))  # frozen at draft creation
    status: Mapped[str] = mapped_column(String(24), default=C_DRAFT)
    author_visible_status: Mapped[str | None] = mapped_column(String(24), nullable=True)  # status shown after silent cancel
    current_revision_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    due_override_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)  # after late approval
    due_override_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    cancelled_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ContentRevision(Base):
    __tablename__ = "content_revisions"
    __table_args__ = (Index("ix_revisions_content_number", "content_id", "number", unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    content_id: Mapped[int] = mapped_column(ForeignKey("contents.id", ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default=R_DRAFT)
    original_payload_json: Mapped[str] = mapped_column(Text)
    final_payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    pack_id: Mapped[int | None] = mapped_column(ForeignKey("emoji_packs.id"), nullable=True)
    conversion: Mapped[str | None] = mapped_column(String(16), nullable=True)  # none | pack
    schedule_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)  # immediate | scheduled
    requested_due_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    target_snapshot_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_chat_id: Mapped[int] = mapped_column(BigInteger)
    source_message_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    preview_chat_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    preview_message_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    submitted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    decided_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    reject_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ReviewMessage(Base):
    """Where each Main Admin received the review card for a revision (tracking + stale-card edits)."""

    __tablename__ = "review_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    revision_id: Mapped[int] = mapped_column(ForeignKey("content_revisions.id", ondelete="CASCADE"), index=True)
    admin_telegram_id: Mapped[int] = mapped_column(BigInteger)
    chat_id: Mapped[int] = mapped_column(BigInteger)
    preview_message_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    card_message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# ---- Handoff to the Sender Service (Phase 06) ----
H_PENDING = "pending"        # durable intent; not yet accepted by Sender
H_ACCEPTED = "accepted"      # Sender durably accepted the job (sender_job_id set)
H_CANCELLED = "cancelled"    # cancelled (before or after handoff); unsent portions stopped
H_EXPIRED = "expired"        # scheduled time passed before Sender accepted; author chooses again
H_FAILED = "failed"          # permanently rejected by Sender (validation/conflict); admins alerted


class Handoff(Base):
    """Outbox row: immutable approved payload + frozen targets handed to Sender with a stable key."""

    __tablename__ = "handoffs"
    __table_args__ = (Index("ix_handoffs_state_next", "state", "next_attempt_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    content_id: Mapped[int] = mapped_column(ForeignKey("contents.id"), index=True)
    revision_id: Mapped[int] = mapped_column(ForeignKey("content_revisions.id"))
    idempotency_key: Mapped[str] = mapped_column(String(80), unique=True)
    payload_json: Mapped[str] = mapped_column(Text)
    targets_json: Mapped[str] = mapped_column(Text)
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    state: Mapped[str] = mapped_column(String(16), default=H_PENDING)
    sender_job_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sender_state: Mapped[str | None] = mapped_column(String(24), nullable=True)
    finalized: Mapped[bool] = mapped_column(default=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    cancel_synced_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    revoked_pending_json: Mapped[str] = mapped_column(Text, default="[]")  # chat ids awaiting subset cancel
    accepted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_polled_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class HandoffAsset(Base):
    __tablename__ = "handoff_assets"

    handoff_id: Mapped[int] = mapped_column(ForeignKey("handoffs.id", ondelete="CASCADE"), primary_key=True)
    item_key: Mapped[str] = mapped_column(String(16), primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64))
    sender_asset_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class DeliveryRecord(Base):
    """Per-destination delivery outcome mirrored from Sender (separate from content records)."""

    __tablename__ = "delivery_records"
    __table_args__ = (Index("ix_delivery_handoff_chat", "handoff_id", "chat_id", unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    handoff_id: Mapped[int] = mapped_column(ForeignKey("handoffs.id", ondelete="CASCADE"))
    destination_id: Mapped[int] = mapped_column(ForeignKey("destinations.id"))
    chat_id: Mapped[int] = mapped_column(BigInteger)
    state: Mapped[str] = mapped_column(String(24), default="pending")
    message_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
