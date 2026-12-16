from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from sender.db import Base, UTCDateTime, utcnow

# Target (per destination) states. Aggregate job state is derived from these.
QUEUED = "queued"
SCHEDULED = "scheduled"
SENDING = "sending"
RETRY_WAIT = "retry_wait"
SENT = "sent"
FAILED = "failed"
CANCELLED = "cancelled"
DELIVERY_UNKNOWN = "delivery_unknown"
# Accepted durably but NOT dispatchable until the client releases it (authorization boundary).
HELD = "held"

TARGET_STATES = (HELD, QUEUED, SCHEDULED, SENDING, RETRY_WAIT, SENT, FAILED, CANCELLED, DELIVERY_UNKNOWN)
PENDING_STATES = (QUEUED, SCHEDULED, RETRY_WAIT)
CANCELLABLE_STATES = (HELD, *PENDING_STATES)
TERMINAL_STATES = (SENT, FAILED, CANCELLED, DELIVERY_UNKNOWN)


class Asset(Base):
    __tablename__ = "assets"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(String(32), index=True)
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    storage_name: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (UniqueConstraint("client_id", "idempotency_key", name="uq_jobs_client_idempotency"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(String(32), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(128))
    request_hash: Mapped[str] = mapped_column(String(64))
    payload_json: Mapped[str] = mapped_column(Text)
    correlation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    has_custom_emoji: Mapped[bool] = mapped_column(Boolean, default=False)
    # hold=True: targets stay HELD (never dispatched) until POST /v1/jobs/{id}/release.
    hold: Mapped[bool] = mapped_column(Boolean, default=False)
    released_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class JobAsset(Base):
    __tablename__ = "job_assets"

    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True)
    asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"), primary_key=True)


class JobTarget(Base):
    __tablename__ = "job_targets"
    __table_args__ = (
        UniqueConstraint("job_id", "chat_id", name="uq_job_targets_job_chat"),
        Index("ix_job_targets_state_next", "state", "next_attempt_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    client_id: Mapped[str] = mapped_column(String(32), index=True)
    chat_id: Mapped[int] = mapped_column(BigInteger)
    state: Mapped[str] = mapped_column(String(24))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    # JSON list of per-message progress: [{"index": i, "random_ids": [...], "message_ids": [...]}]
    progress_json: Mapped[str] = mapped_column(Text, default="[]")
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error_message: Mapped[str | None] = mapped_column(String(255), nullable=True)
    intent_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class DeliveryAttempt(Base):
    __tablename__ = "delivery_attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    target_id: Mapped[int] = mapped_column(ForeignKey("job_targets.id", ondelete="CASCADE"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # prepare (upload, nothing published) | dispatch (the request that may publish)
    stage: Mapped[str | None] = mapped_column(String(16), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    flood_wait_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)


class AccountState(Base):
    """Singleton row (id=1) with the last observed account health and shared rate-limit window."""

    __tablename__ = "account_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    connected: Mapped[bool] = mapped_column(Boolean, default=False)
    authorized: Mapped[bool] = mapped_column(Boolean, default=False)
    account_matches: Mapped[bool] = mapped_column(Boolean, default=False)
    premium: Mapped[bool] = mapped_column(Boolean, default=False)
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    flood_wait_until: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class DestinationThrottle(Base):
    """Per-destination wait (Telegram slow mode). Applies to every client targeting the chat; durable."""

    __tablename__ = "destination_throttles"

    chat_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    until: Mapped[datetime] = mapped_column(UTCDateTime)
    reason: Mapped[str] = mapped_column(String(32), default="slow_mode")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
