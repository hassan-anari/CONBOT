"""Sender core: assets, jobs, cancellation, views and worker persistence steps.

Every function opens its own short transaction; no network call ever happens inside one.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, BinaryIO

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from sender.config import ClientConfig, Settings
from sender.db import iso, utcnow
from sender.errors import ApiError
from sender.models import (
    CANCELLABLE_STATES,
    CANCELLED,
    DELIVERY_UNKNOWN,
    FAILED,
    HELD,
    PENDING_STATES,
    QUEUED,
    RETRY_WAIT,
    SCHEDULED,
    SENDING,
    SENT,
    TERMINAL_STATES,
    AccountState,
    Asset,
    DeliveryAttempt,
    DestinationThrottle,
    Job,
    JobAsset,
    JobTarget,
)
from sender.payload import asset_ids, has_custom_emoji, random_id_count, validate_payload
from sender.spool import Spool

MAX_IDEMPOTENCY_KEY = 128


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def parse_due_at(raw: Any) -> datetime | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ApiError(422, "validation_error", "due_at must be an ISO-8601 string")
    try:
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        raise ApiError(422, "validation_error", "due_at must be an ISO-8601 timestamp")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ApiError(422, "validation_error", "due_at must include a UTC offset")
    return value.astimezone(timezone.utc)


def aggregate_state(states: list[str]) -> str:
    unique = set(states)
    if len(unique) == 1:
        return states[0]
    if unique - set(TERMINAL_STATES):
        return "in_progress"
    return "partial" if SENT in unique else "mixed"


def random_id() -> int:
    # Signed 64-bit, non-zero (MTProto random_id is a long).
    value = 0
    while value == 0:
        value = int.from_bytes(secrets.token_bytes(8), "big", signed=True)
    return value


@dataclass
class ClaimedTarget:
    target_id: int
    job_id: str
    client_id: str
    chat_id: int
    attempt_number: int
    payload: dict
    progress: list[dict]
    has_custom_emoji: bool


class SenderCore:
    def __init__(self, settings: Settings, sessions: sessionmaker, spool: Spool) -> None:
        self.settings = settings
        self.sessions = sessions
        self.spool = spool

    def _tx(self) -> Session:
        return self.sessions.begin()

    # ---- assets ------------------------------------------------------------------------------
    def create_asset(self, client: ClientConfig, stream: BinaryIO, *, mime_type: str | None,
                     file_name: str | None, expected_sha256: str | None) -> dict:
        with self.sessions() as s:
            used = s.scalar(select(func.coalesce(func.sum(Asset.size_bytes), 0)).where(
                Asset.client_id == client.client_id, Asset.deleted_at.is_(None))) or 0
        remaining = client.storage_quota_bytes - int(used)
        if self.settings.spool_max_total_bytes:
            with self.sessions() as s:
                total = s.scalar(select(func.coalesce(func.sum(Asset.size_bytes), 0)).where(
                    Asset.deleted_at.is_(None))) or 0
            if int(total) >= self.settings.spool_max_total_bytes:
                raise ApiError(413, "quota_exceeded", "spool capacity exhausted")
            remaining = min(remaining, self.settings.spool_max_total_bytes - int(total))
        if remaining <= 0:
            raise ApiError(413, "quota_exceeded", "client storage quota exhausted")
        limit = min(self.settings.max_asset_bytes, remaining)
        try:
            storage_name, digest, size = self.spool.write_stream(stream, limit)
        except ApiError as exc:
            if exc.code == "payload_too_large" and limit < self.settings.max_asset_bytes:
                raise ApiError(413, "quota_exceeded", "client storage quota would be exceeded")
            raise
        if expected_sha256 and expected_sha256.lower() != digest:
            self.spool.delete(storage_name)
            raise ApiError(422, "checksum_mismatch", "uploaded bytes do not match sha256")
        asset = Asset(id="as_" + uuid.uuid4().hex, client_id=client.client_id, sha256=digest, size_bytes=size,
                      mime_type=(mime_type or None) and mime_type[:128],
                      file_name=(file_name or None) and file_name[:255], storage_name=storage_name)
        with self._tx() as s:
            s.add(asset)
        return self.asset_view(asset)

    @staticmethod
    def asset_view(asset: Asset) -> dict:
        return {"id": asset.id, "sha256": asset.sha256, "size_bytes": asset.size_bytes,
                "mime_type": asset.mime_type, "file_name": asset.file_name, "created_at": iso(asset.created_at)}

    # ---- jobs --------------------------------------------------------------------------------
    def create_job(self, client: ClientConfig, idempotency_key: str | None, body: Any) -> tuple[dict, bool]:
        if not idempotency_key or len(idempotency_key) > MAX_IDEMPOTENCY_KEY or not idempotency_key.isprintable():
            raise ApiError(400, "idempotency_key_required", "Idempotency-Key header is required (<=128 chars)")
        if not isinstance(body, dict) or set(body) - {"payload", "targets", "due_at", "correlation_id", "hold"}:
            raise ApiError(422, "validation_error",
                           "body must contain payload, targets, due_at?, correlation_id?, hold?")
        hold = body.get("hold", False)
        if not isinstance(hold, bool):
            raise ApiError(422, "validation_error", "hold must be a boolean")
        payload = validate_payload(body.get("payload"))
        targets = body.get("targets")
        if not isinstance(targets, list) or not 1 <= len(targets) <= self.settings.max_targets_per_job:
            raise ApiError(422, "validation_error",
                           f"targets must contain 1..{self.settings.max_targets_per_job} chat ids")
        if any(isinstance(t, bool) or not isinstance(t, int) or t == 0 for t in targets):
            raise ApiError(422, "validation_error", "targets must be non-zero integer chat ids")
        if len(set(targets)) != len(targets):
            raise ApiError(422, "validation_error", "targets must be unique")
        due_at = parse_due_at(body.get("due_at"))
        correlation = body.get("correlation_id")
        if correlation is not None and (not isinstance(correlation, str) or len(correlation) > 128):
            raise ApiError(422, "validation_error", "correlation_id must be a string (<=128)")
        request_hash = hashlib.sha256(_canonical({"payload": payload, "targets": targets,
                                                  "due_at": iso(due_at) if due_at else None,
                                                  "correlation_id": correlation,
                                                  **({"hold": True} if hold else {})}).encode()).hexdigest()

        existing = self._existing_job(client.client_id, idempotency_key, request_hash)
        if existing is not None:
            return existing, False

        refs = asset_ids(payload)
        now = utcnow()
        job_id = "jb_" + uuid.uuid4().hex
        try:
            with self._tx() as s:
                if refs:
                    found = set(s.scalars(select(Asset.id).where(Asset.id.in_(refs), Asset.client_id == client.client_id,
                                                                  Asset.deleted_at.is_(None))))
                    missing = sorted(set(refs) - found)
                    if missing:
                        raise ApiError(422, "asset_not_found", "referenced asset does not exist",
                                       details={"asset_ids": missing})
                active = s.scalar(select(func.count(func.distinct(JobTarget.job_id))).where(
                    JobTarget.client_id == client.client_id, JobTarget.state.not_in(TERMINAL_STATES))) or 0
                if active >= client.max_active_jobs:
                    raise ApiError(429, "quota_exceeded", "too many active jobs for this client", retry_after=30)
                scheduled = due_at is not None and due_at > now
                job = Job(id=job_id, client_id=client.client_id, idempotency_key=idempotency_key,
                          request_hash=request_hash, payload_json=_canonical(payload), correlation_id=correlation,
                          due_at=due_at, created_at=now, updated_at=now, has_custom_emoji=has_custom_emoji(payload),
                          hold=hold)
                s.add(job)
                s.flush()
                for asset_id in sorted(set(refs)):
                    s.add(JobAsset(job_id=job_id, asset_id=asset_id))
                for chat_id in targets:
                    s.add(JobTarget(job_id=job_id, client_id=client.client_id, chat_id=chat_id,
                                    state=HELD if hold else (SCHEDULED if scheduled else QUEUED),
                                    next_attempt_at=None if hold else (due_at if scheduled else now),
                                    progress_json="[]", updated_at=now))
        except IntegrityError:
            existing = self._existing_job(client.client_id, idempotency_key, request_hash)
            if existing is None:
                raise
            return existing, False
        return self.get_job(client, job_id), True

    def _existing_job(self, client_id: str, key: str, request_hash: str) -> dict | None:
        with self.sessions() as s:
            job = s.scalar(select(Job).where(Job.client_id == client_id, Job.idempotency_key == key))
            if job is None:
                return None
            if job.request_hash != request_hash:
                raise ApiError(409, "idempotency_conflict", "Idempotency-Key was already used with a different request")
            return self._job_view(s, job)

    def _job(self, s: Session, client: ClientConfig, job_id: str) -> Job:
        job = s.get(Job, job_id)
        if job is None or job.client_id != client.client_id:
            raise ApiError(404, "not_found", "job not found")
        return job

    def get_job(self, client: ClientConfig, job_id: str) -> dict:
        with self.sessions() as s:
            return self._job_view(s, self._job(s, client, job_id))

    def list_jobs(self, client: ClientConfig, page: int, per_page: int, idempotency_key: str | None = None) -> dict:
        if page < 1 or not 1 <= per_page <= 100:
            raise ApiError(422, "validation_error", "page >= 1 and 1 <= per_page <= 100")
        where = [Job.client_id == client.client_id]
        if idempotency_key is not None:
            # Authenticated reconciliation: find the job a key created regardless of its body.
            where.append(Job.idempotency_key == idempotency_key)
        with self.sessions() as s:
            total = s.scalar(select(func.count()).select_from(Job).where(*where)) or 0
            jobs = s.scalars(select(Job).where(*where)
                             .order_by(Job.created_at.desc(), Job.id.desc())
                             .offset((page - 1) * per_page).limit(per_page)).all()
            return {"items": [self._job_view(s, j, include_attempts=False) for j in jobs],
                    "page": page, "per_page": per_page, "total": total}

    def _job_view(self, s: Session, job: Job, include_attempts: bool = True) -> dict:
        targets = s.scalars(select(JobTarget).where(JobTarget.job_id == job.id).order_by(JobTarget.id)).all()
        attempts: dict[int, list[DeliveryAttempt]] = {}
        if include_attempts and targets:
            for a in s.scalars(select(DeliveryAttempt).where(DeliveryAttempt.target_id.in_([t.id for t in targets]))
                               .order_by(DeliveryAttempt.id)):
                attempts.setdefault(a.target_id, []).append(a)
        views = []
        for t in targets:
            progress = json.loads(t.progress_json or "[]")
            view = {
                "chat_id": t.chat_id, "state": t.state, "attempts": t.attempts,
                "next_attempt_at": iso(t.next_attempt_at) if t.next_attempt_at and t.state in PENDING_STATES else None,
                "sent_at": iso(t.sent_at) if t.sent_at else None,
                "cancelled_at": iso(t.cancelled_at) if t.cancelled_at else None,
                "messages": [{"index": i, "message_ids": p.get("message_ids") or []} for i, p in enumerate(progress)],
                "message_ids": [mid for p in progress for mid in (p.get("message_ids") or [])],
                "error": ({"code": t.last_error_code, "message": t.last_error_message}
                          if t.last_error_code else None),
                "retryable": t.state == RETRY_WAIT,
            }
            if include_attempts:
                view["attempt_log"] = [{"number": a.number, "started_at": iso(a.started_at),
                                        "finished_at": iso(a.finished_at) if a.finished_at else None,
                                        "outcome": a.outcome, "stage": a.stage, "error_code": a.error_code,
                                        "flood_wait_seconds": a.flood_wait_seconds}
                                       for a in attempts.get(t.id, [])]
            views.append(view)
        counts: dict[str, int] = {}
        for t in targets:
            counts[t.state] = counts.get(t.state, 0) + 1
        return {"id": job.id, "correlation_id": job.correlation_id, "created_at": iso(job.created_at),
                "updated_at": iso(job.updated_at), "due_at": iso(job.due_at) if job.due_at else None,
                "cancel_requested_at": iso(job.cancel_requested_at) if job.cancel_requested_at else None,
                "hold": bool(job.hold), "released_at": iso(job.released_at) if job.released_at else None,
                "state": aggregate_state([t.state for t in targets]) if targets else "failed",
                "counts": counts, "targets": views}

    def cancel_job(self, client: ClientConfig, job_id: str, body: Any) -> dict:
        subset = None
        if body:
            if not isinstance(body, dict) or set(body) - {"targets"}:
                raise ApiError(422, "validation_error", "body may only contain 'targets'")
            subset = body.get("targets")
            if subset is not None and (not isinstance(subset, list) or not subset or
                                       any(isinstance(t, bool) or not isinstance(t, int) for t in subset)):
                raise ApiError(422, "validation_error", "targets must be a non-empty list of chat ids")
        now = utcnow()
        result = {"cancelled": [], "in_flight": [], "already_sent": [], "not_cancellable": [], "not_in_job": []}
        with self._tx() as s:
            job = self._job(s, client, job_id)
            targets = s.scalars(select(JobTarget).where(JobTarget.job_id == job.id).order_by(JobTarget.id)).all()
            by_chat = {t.chat_id: t for t in targets}
            scope = targets if subset is None else [by_chat[c] for c in subset if c in by_chat]
            if subset is not None:
                result["not_in_job"] = [c for c in subset if c not in by_chat]
            else:
                job.cancel_requested_at = job.cancel_requested_at or now
            for t in scope:
                if t.state in CANCELLABLE_STATES:
                    changed = s.execute(update(JobTarget).where(JobTarget.id == t.id,
                                                                JobTarget.state.in_(CANCELLABLE_STATES))
                                        .values(state=CANCELLED, cancelled_at=now, updated_at=now,
                                                next_attempt_at=None)).rowcount
                    result["cancelled" if changed else "in_flight"].append(t.chat_id)
                elif t.state == CANCELLED:
                    result["cancelled"].append(t.chat_id)
                elif t.state == SENDING:
                    # Cannot recall a request already handed to Telegram; stop further messages.
                    s.execute(update(JobTarget).where(JobTarget.id == t.id).values(cancelled_at=now))
                    result["in_flight"].append(t.chat_id)
                elif t.state == SENT:
                    result["already_sent"].append(t.chat_id)
                else:
                    result["not_cancellable"].append(t.chat_id)
            job.updated_at = now
        view = self.get_job(client, job_id)
        return {"job": view, **result}

    def release_job(self, client: ClientConfig, job_id: str, body: Any) -> dict:
        """Authorization boundary for held jobs: atomically cancel ``cancel_targets`` and make the rest
        dispatchable. Idempotent; a second call only applies further cancellations."""
        cancel: list[int] = []
        if body:
            if not isinstance(body, dict) or set(body) - {"cancel_targets"}:
                raise ApiError(422, "validation_error", "body may only contain 'cancel_targets'")
            cancel = body.get("cancel_targets") or []
            if not isinstance(cancel, list) or any(isinstance(t, bool) or not isinstance(t, int) for t in cancel):
                raise ApiError(422, "validation_error", "cancel_targets must be a list of chat ids")
        now = utcnow()
        result: dict[str, list[int]] = {"cancelled": [], "released": [], "not_cancellable": []}
        with self._tx() as s:
            job = self._job(s, client, job_id)
            targets = s.scalars(select(JobTarget).where(JobTarget.job_id == job.id).order_by(JobTarget.id)).all()
            for t in targets:
                if t.chat_id in cancel:
                    if t.state in CANCELLABLE_STATES:
                        t.state, t.cancelled_at, t.next_attempt_at, t.updated_at = CANCELLED, now, None, now
                    if t.state == CANCELLED:
                        result["cancelled"].append(t.chat_id)
                    else:
                        result["not_cancellable"].append(t.chat_id)
                elif t.state == HELD:
                    if job.cancel_requested_at is not None:
                        t.state, t.cancelled_at, t.next_attempt_at = CANCELLED, now, None
                    else:
                        scheduled = job.due_at is not None and job.due_at > now
                        t.state = SCHEDULED if scheduled else QUEUED
                        t.next_attempt_at = job.due_at if scheduled else now
                        result["released"].append(t.chat_id)
                    t.updated_at = now
            job.released_at = job.released_at or now
            job.updated_at = now
        return {"job": self.get_job(client, job_id), **result}

    # ---- destination throttles (slow mode) ----------------------------------------------------
    def set_destination_throttle(self, chat_id: int, until: datetime, reason: str = "slow_mode") -> None:
        with self._tx() as s:
            row = s.get(DestinationThrottle, chat_id)
            if row is None:
                s.add(DestinationThrottle(chat_id=chat_id, until=until, reason=reason, updated_at=utcnow()))
            elif row.until < until:
                row.until, row.reason, row.updated_at = until, reason, utcnow()

    def throttled_chats(self, now: datetime) -> dict[int, datetime]:
        with self.sessions() as s:
            return {r.chat_id: r.until for r in s.scalars(select(DestinationThrottle)
                                                          .where(DestinationThrottle.until > now))}

    # ---- account state -----------------------------------------------------------------------
    def save_account_state(self, **values: Any) -> None:
        with self._tx() as s:
            row = s.get(AccountState, 1)
            if row is None:
                row = AccountState(id=1)
                s.add(row)
            for key, value in values.items():
                setattr(row, key, value)

    def flood_wait_until(self) -> datetime | None:
        with self.sessions() as s:
            row = s.get(AccountState, 1)
            return row.flood_wait_until if row else None

    def extend_flood_wait(self, until: datetime) -> None:
        with self._tx() as s:
            row = s.get(AccountState, 1)
            if row is None:
                s.add(AccountState(id=1, flood_wait_until=until))
            elif row.flood_wait_until is None or row.flood_wait_until < until:
                row.flood_wait_until = until

    # ---- worker persistence ------------------------------------------------------------------
    def recover_interrupted(self) -> dict[str, int]:
        """Called at startup before the worker runs. Conservative: in-flight dispatch => unknown."""
        now = utcnow()
        stats = {"requeued": 0, "unknown": 0, "cancelled": 0}
        with self._tx() as s:
            for t in s.scalars(select(JobTarget).where(JobTarget.state == SENDING)).all():
                progress = json.loads(t.progress_json or "[]")
                ambiguous = any(p.get("dispatched") and not p.get("message_ids") for p in progress)
                open_attempt = s.scalar(select(DeliveryAttempt).where(DeliveryAttempt.target_id == t.id,
                                                                      DeliveryAttempt.finished_at.is_(None))
                                        .order_by(DeliveryAttempt.id.desc()))
                if ambiguous:
                    t.state, t.last_error_code = DELIVERY_UNKNOWN, "interrupted_after_dispatch"
                    t.last_error_message = "process stopped after the send request; not retried"
                    stats["unknown"] += 1
                elif t.cancelled_at is not None:
                    t.state = CANCELLED
                    stats["cancelled"] += 1
                else:
                    for p in progress:
                        p["dispatched"] = False if not p.get("message_ids") else p.get("dispatched")
                    t.progress_json = _canonical(progress)
                    t.state, t.next_attempt_at = RETRY_WAIT, now
                    t.last_error_code, t.last_error_message = "interrupted_before_dispatch", "requeued after restart"
                    stats["requeued"] += 1
                if open_attempt is not None:
                    open_attempt.finished_at = now
                    open_attempt.outcome = "interrupted"
                t.updated_at = now
        return stats

    def due_candidates(self, now: datetime, limit: int = 200) -> list[tuple[int, str, int]]:
        with self.sessions() as s:
            rows = s.execute(select(JobTarget.id, JobTarget.client_id, JobTarget.chat_id)
                             .where(JobTarget.state.in_(PENDING_STATES),
                                    or_(JobTarget.next_attempt_at.is_(None), JobTarget.next_attempt_at <= now),
                                    JobTarget.chat_id.not_in(select(DestinationThrottle.chat_id)
                                                             .where(DestinationThrottle.until > now)))
                             .order_by(JobTarget.next_attempt_at, JobTarget.id).limit(limit)).all()
        return [(r[0], r[1], r[2]) for r in rows]

    def claim(self, target_id: int, now: datetime) -> ClaimedTarget | None:
        with self._tx() as s:
            changed = s.execute(update(JobTarget).where(
                JobTarget.id == target_id, JobTarget.state.in_(PENDING_STATES),
                or_(JobTarget.next_attempt_at.is_(None), JobTarget.next_attempt_at <= now))
                .values(state=SENDING, attempts=JobTarget.attempts + 1, intent_at=now, updated_at=now)).rowcount
            if not changed:
                return None
            t = s.get(JobTarget, target_id)
            job = s.get(Job, t.job_id)
            s.add(DeliveryAttempt(target_id=t.id, number=t.attempts, started_at=now))
            payload = json.loads(job.payload_json)
            progress = json.loads(t.progress_json or "[]")
            while len(progress) < len(payload["messages"]):
                progress.append({"random_ids": [], "dispatched": False, "message_ids": []})
            t.progress_json = _canonical(progress)
            return ClaimedTarget(t.id, job.id, job.client_id, t.chat_id, t.attempts, payload, progress,
                                 job.has_custom_emoji)

    def persist_intent(self, claimed: ClaimedTarget, index: int) -> list[int] | None:
        """Persist stable random ids and the dispatched marker BEFORE the send request.

        Returns None when the target was cancelled meanwhile (no further messages are sent)."""
        entry = claimed.progress[index]
        if not entry["random_ids"]:
            entry["random_ids"] = [random_id() for _ in range(random_id_count(claimed.payload["messages"][index]))]
        entry["dispatched"] = True
        with self._tx() as s:
            t = s.get(JobTarget, claimed.target_id)
            job = s.get(Job, claimed.job_id)
            if t.cancelled_at is not None or job.cancel_requested_at is not None:
                entry["dispatched"] = False
                return None
            t.progress_json = _canonical(claimed.progress)
            t.updated_at = utcnow()
        return entry["random_ids"]

    def persist_sent_message(self, claimed: ClaimedTarget, index: int, message_ids: list[int]) -> None:
        claimed.progress[index]["message_ids"] = message_ids
        with self._tx() as s:
            t = s.get(JobTarget, claimed.target_id)
            t.progress_json = _canonical(claimed.progress)
            t.updated_at = utcnow()

    def finish(self, claimed: ClaimedTarget, *, state: str, outcome: str, error_code: str | None = None,
               error_message: str | None = None, next_attempt_at: datetime | None = None,
               flood_wait: int | None = None, revert_dispatch_index: int | None = None,
               stage: str | None = None) -> None:
        now = utcnow()
        if revert_dispatch_index is not None:
            claimed.progress[revert_dispatch_index]["dispatched"] = False
        with self._tx() as s:
            t = s.get(JobTarget, claimed.target_id)
            t.state = state
            t.progress_json = _canonical(claimed.progress)
            t.last_error_code = error_code
            t.last_error_message = (error_message or None) and error_message[:255]
            t.next_attempt_at = next_attempt_at
            t.updated_at = now
            if state == SENT:
                t.sent_at = now
            if state == CANCELLED:
                t.cancelled_at = t.cancelled_at or now
            attempt = s.scalar(select(DeliveryAttempt).where(DeliveryAttempt.target_id == t.id)
                               .order_by(DeliveryAttempt.id.desc()))
            if attempt is not None:
                attempt.finished_at, attempt.outcome = now, outcome
                attempt.error_code, attempt.flood_wait_seconds = error_code, flood_wait
                attempt.stage = stage
            job = s.get(Job, t.job_id)
            job.updated_at = now

    def transient_failures(self, target_id: int) -> int:
        with self.sessions() as s:
            return s.scalar(select(func.count()).select_from(DeliveryAttempt).where(
                DeliveryAttempt.target_id == target_id, DeliveryAttempt.outcome == "transient")) or 0

    def backoff(self, failures: int) -> timedelta:
        seconds = min(self.settings.retry_base_seconds * (2 ** max(0, failures - 1)), self.settings.retry_max_seconds)
        return timedelta(seconds=seconds)

    # ---- cleanup -----------------------------------------------------------------------------
    def cleanup_assets(self, now: datetime | None = None) -> int:
        now = now or utcnow()
        cutoff = now - timedelta(hours=self.settings.asset_retention_hours)
        removed: list[str] = []
        with self._tx() as s:
            active_refs = select(JobAsset.asset_id).join(JobTarget, JobTarget.job_id == JobAsset.job_id).where(
                JobTarget.state.not_in(TERMINAL_STATES))
            recent_refs = select(JobAsset.asset_id).join(Job, Job.id == JobAsset.job_id).where(Job.updated_at > cutoff)
            rows = s.scalars(select(Asset).where(and_(Asset.deleted_at.is_(None), Asset.created_at < cutoff,
                                                      Asset.id.not_in(active_refs), Asset.id.not_in(recent_refs)))).all()
            for asset in rows:
                asset.deleted_at = now
                removed.append(asset.storage_name)
        for name in removed:
            self.spool.delete(name)
        return len(removed)

    def asset_path(self, asset_id: str, client_id: str):
        with self.sessions() as s:
            asset = s.get(Asset, asset_id)
            if asset is None or asset.client_id != client_id or asset.deleted_at is not None:
                return None
            return self.spool.path_for(asset.storage_name)


__all__ = ["SenderCore", "ClaimedTarget", "aggregate_state", "FAILED", "RETRY_WAIT", "SENT", "CANCELLED",
           "DELIVERY_UNKNOWN"]
