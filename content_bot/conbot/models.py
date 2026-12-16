from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, ForeignKey, Index, Integer, String, Text, UniqueConstraint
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
    kind: Mapped[str] = mapped_column(String(16))  # adaptive | non_adaptive | unset (until the first source)
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft|creating|created|failed|abandoned
    source_pack_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    selected_json: Mapped[str] = mapped_column(Text, default="[]")       # PackBuildEntry ids, in selection order
    resolutions_json: Mapped[str] = mapped_column(Text, default="{}")    # unicode -> PackBuildEntry id
    title: Mapped[str | None] = mapped_column(String(64), nullable=True)
    short_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_set: Mapped[bool] = mapped_column(default=False)
    added_count: Mapped[int] = mapped_column(Integer, default=0)
    result_pack_id: Mapped[int | None] = mapped_column(ForeignKey("emoji_packs.id"), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class PackBuildEntry(Base):
    """Builder-scoped copy of one source custom emoji (F04). Lives only as long as its build's workflow:
    deleted when the build is created or abandoned. Source packs are never registered in the library."""

    __tablename__ = "pack_build_entries"
    __table_args__ = (Index("ix_pack_build_entries_build_source", "build_id", "source_name", "position", unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    build_id: Mapped[int] = mapped_column(ForeignKey("pack_builds.id", ondelete="CASCADE"), index=True)
    source_name: Mapped[str] = mapped_column(String(64))
    source_title: Mapped[str] = mapped_column(String(128), default="")
    position: Mapped[int] = mapped_column(Integer)
    custom_emoji_id: Mapped[str] = mapped_column(String(32))
    emoji: Mapped[str] = mapped_column(String(32))
    file_id: Mapped[str] = mapped_column(String(255))
    sticker_format: Mapped[str] = mapped_column(String(16), default="static")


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
    # admin | author_inactive | author_archived (internal only; never shown to the author)
    cancel_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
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
H_PENDING = "pending"        # durable intent; not yet accepted by Sender (a POST may be in flight/unknown)
H_ACCEPTED = "accepted"      # Sender durably accepted the (held) job; released once targets are reconciled
H_CANCELLED = "cancelled"    # cancelled (before or after handoff); unsent portions stopped
H_RECONCILE = "reconcile"    # Sender reported an idempotency conflict: Main Admin action required
H_FAILED = "failed"          # permanently rejected by Sender validation (no job exists); admins alerted
H_EXPIRED = "expired"        # legacy (<= 0005 rows only): the 2-minute handoff expiry was removed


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
    # Immutable Sender request, frozen before the first POST and replayed byte-for-byte on every retry.
    request_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    request_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    request_frozen_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    first_post_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)  # a POST may have arrived
    released_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    cancelled_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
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


class AdminAlert(Base):
    """Durable outbox of actionable Main Admin alerts (deduplicated by key, survives restarts)."""

    __tablename__ = "admin_alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dedupe_key: Mapped[str] = mapped_column(String(128), unique=True)
    kind: Mapped[str] = mapped_column(String(32))
    content_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    details_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    delivered_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


# ---- Durable album assembly (remediation F-06) ----
ALB_COLLECTING = "collecting"   # components arriving; draft (re)built after the quiet period
ALB_SUBMITTED = "submitted"     # the draft revision built from it was submitted: later parts are "late"
ALB_FAILED = "failed"           # could not be assembled (download failure / unsupported); author told


class AlbumCollection(Base):
    """One Telegram media group (stable identity: chat + media_group_id). SQLite is the source of truth;
    Redis only holds the per-album lock/lease and debounce marker."""

    __tablename__ = "album_collections"
    __table_args__ = (UniqueConstraint("chat_id", "media_group_id", name="uq_album_chat_group"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    chat_id: Mapped[int] = mapped_column(BigInteger)
    media_group_id: Mapped[str] = mapped_column(String(64))
    author_id: Mapped[int] = mapped_column(ForeignKey("content_admins.id"))
    author_telegram_id: Mapped[int] = mapped_column(BigInteger)
    target_content_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # edit/revision of content
    state: Mapped[str] = mapped_column(String(16), default=ALB_COLLECTING)
    generation: Mapped[int] = mapped_column(Integer, default=0)        # +1 per distinct component
    built_generation: Mapped[int] = mapped_column(Integer, default=0)  # generation of the current draft
    content_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    revision_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # current preview revision
    last_received_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    error: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class AlbumComponent(Base):
    __tablename__ = "album_components"
    __table_args__ = (UniqueConstraint("collection_id", "message_id", name="uq_album_component_message"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    collection_id: Mapped[int] = mapped_column(ForeignKey("album_collections.id", ondelete="CASCADE"), index=True)
    message_id: Mapped[int] = mapped_column(BigInteger)       # Telegram order
    item_json: Mapped[str] = mapped_column(Text)              # extracted media item (caption/entities/attrs)
    download_state: Mapped[str] = mapped_column(String(16), default="pending")  # pending|done|failed
    download_attempts: Mapped[int] = mapped_column(Integer, default=0)
    local_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    late: Mapped[bool] = mapped_column(default=False)         # arrived after the draft was submitted
    late_notified: Mapped[bool] = mapped_column(default=False)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
