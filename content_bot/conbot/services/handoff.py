"""Durable handoff (transactional outbox) to the Sender Service, cancellation/revocation
propagation and result reconciliation by polling. Sender alone schedules and delivers."""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from conbot.database import Database
from conbot.db import iso, utcnow
from conbot.models import (
    ADMIN_ACTIVE,
    C_CANCELLED,
    DEST_ACTIVE,
    H_ACCEPTED,
    H_CANCELLED,
    H_EXPIRED,
    H_FAILED,
    H_PENDING,
    Content,
    ContentAdmin,
    ContentRevision,
    DeliveryRecord,
    Destination,
    DestinationAssignment,
    Handoff,
    HandoffAsset,
)
from conbot.sender_client import SenderApiError, SenderUnavailable
from conbot.services.audit import audit
from conbot.services.content import effective_due
from conbot.services.events import on_content_approved, on_content_cancelled, on_target_revoked

LOGGER = logging.getLogger("conbot.handoff")
SENDER_TERMINAL = {"sent", "failed", "cancelled", "delivery_unknown", "partial", "mixed"}
TARGET_TERMINAL = {"sent", "failed", "cancelled", "delivery_unknown"}
SENDER_ATTRIBUTE_KEYS = {"duration", "width", "height", "supports_streaming", "title", "performer", "file_name",
                         "mime_type", "length", "has_spoiler", "emoji"}
EXPIRY_GRACE = timedelta(minutes=2)


# ---- transactional listeners (run inside the caller's transaction; no network) ----------------
def _still_eligible(s: Session, author_id: int, destination_id: int) -> bool:
    dest = s.get(Destination, destination_id)
    admin = s.get(ContentAdmin, author_id)
    return (dest is not None and dest.status == DEST_ACTIVE and admin is not None and admin.status == ADMIN_ACTIVE
            and s.get(DestinationAssignment, (destination_id, author_id)) is not None)


def enqueue_handoff(s: Session, content: Content, revision: ContentRevision) -> None:
    snapshot = json.loads(revision.target_snapshot_json or "[]")
    # Revocation/deactivation since submission stops those targets; new assignments never expand it.
    targets = [t for t in snapshot if _still_eligible(s, content.author_id, t["destination_id"])]
    now = utcnow()
    handoff = Handoff(content_id=content.id, revision_id=revision.id,
                      idempotency_key=f"conbot-{content.id}-{revision.id}-{uuid.uuid4().hex[:16]}",
                      payload_json=revision.final_payload_json, targets_json=json.dumps(targets),
                      due_at=effective_due(content, revision), state=H_PENDING if targets else H_CANCELLED,
                      next_attempt_at=now, last_error=None if targets else "no_targets_left")
    s.add(handoff)
    s.flush()
    for t in targets:
        s.add(DeliveryRecord(handoff_id=handoff.id, destination_id=t["destination_id"], chat_id=t["chat_id"]))
    audit(s, None, "handoff.enqueue", "content", content.id, handoff=handoff.id, targets=len(targets))


def cancel_for_content(s: Session, content: Content, actor: int) -> None:
    now = utcnow()
    for h in s.scalars(select(Handoff).where(Handoff.content_id == content.id,
                                             Handoff.state.in_((H_PENDING, H_ACCEPTED)))).all():
        h.cancel_requested_at = h.cancel_requested_at or now
        if h.state == H_PENDING:
            h.state = H_CANCELLED  # cancel-before-handoff: nothing reaches Sender (unless a POST is in flight)
            s.execute(update(DeliveryRecord).where(DeliveryRecord.handoff_id == h.id, DeliveryRecord.state == "pending")
                      .values(state="cancelled", updated_at=now))
        h.updated_at = now


def revoke_target(s: Session, destination_id: int, content_admin_id: int | None, actor: int) -> None:
    q = (select(Handoff, DeliveryRecord).join(DeliveryRecord, DeliveryRecord.handoff_id == Handoff.id)
         .join(Content, Content.id == Handoff.content_id)
         .where(DeliveryRecord.destination_id == destination_id, Handoff.state.in_((H_PENDING, H_ACCEPTED)),
                DeliveryRecord.state.not_in(tuple(TARGET_TERMINAL))))
    if content_admin_id is not None:
        q = q.where(Content.author_id == content_admin_id)
    now = utcnow()
    for h, record in s.execute(q).all():
        if h.state == H_PENDING:
            targets = [t for t in json.loads(h.targets_json) if t["destination_id"] != destination_id]
            h.targets_json = json.dumps(targets)
            record.state, record.error_code, record.updated_at = "cancelled", "revoked", now
            if not targets:
                h.state, h.last_error = H_CANCELLED, "no_targets_left"
        elif h.cancel_requested_at is None:
            pending = json.loads(h.revoked_pending_json or "[]")
            if record.chat_id not in pending:
                pending.append(record.chat_id)
            h.revoked_pending_json = json.dumps(pending)
        h.updated_at = now


def install_listeners() -> None:
    on_content_approved(enqueue_handoff)
    on_content_cancelled(cancel_for_content)
    on_target_revoked(revoke_target)


install_listeners()


# ---- payload translation -------------------------------------------------------------------
def media_keys(payload: dict) -> list[tuple[str, dict]]:
    keys = []
    for mi, msg in enumerate(payload["messages"]):
        if msg["type"] == "album":
            keys.extend((f"m{mi}i{ii}", item) for ii, item in enumerate(msg["items"]))
        elif msg["type"] != "text":
            keys.append((f"m{mi}", msg))
    return keys


def to_sender_payload(payload: dict, assets: dict[str, str]) -> dict:
    def media(key: str, item: dict) -> dict:
        return {"type": item["type"], "asset_id": assets[key], "caption": item.get("caption") or "",
                "entities": item.get("entities") or [],
                "attributes": {k: v for k, v in item.get("attributes", {}).items() if k in SENDER_ATTRIBUTE_KEYS}}

    out = []
    for mi, msg in enumerate(payload["messages"]):
        if msg["type"] == "text":
            out.append({"type": "text", "text": msg["text"], "entities": msg["entities"],
                        "link_preview": bool(msg.get("link_preview"))})
        elif msg["type"] == "album":
            out.append({"type": "album", "items": [media(f"m{mi}i{ii}", it) for ii, it in enumerate(msg["items"])]})
        else:
            out.append(media(f"m{mi}", msg))
    return {"messages": out}


@dataclass
class Notice:
    author_telegram_id: int
    content_id: int


class HandoffWorker:
    def __init__(self, db: Database, sender, media_root, *, content_service, poll_seconds: float = 2.0,
                 reconcile_seconds: float = 10.0) -> None:
        self.db = db
        self.sender = sender
        self.media_root = media_root
        self.content = content_service
        self.poll_seconds = poll_seconds
        self.reconcile_seconds = reconcile_seconds
        self.expired_notices: list[Notice] = []
        self.failure_alerts: list[int] = []

    # ---- pending -> accepted -----------------------------------------------------------------
    def _due_pending(self, now: datetime) -> list[int]:
        with self.db.tx() as s:
            return list(s.scalars(select(Handoff.id).where(
                Handoff.state == H_PENDING, or_(Handoff.next_attempt_at.is_(None), Handoff.next_attempt_at <= now))
                .order_by(Handoff.id).limit(20)))

    def _retry_later(self, handoff_id: int, code: str, seconds: float | None = None) -> None:
        with self.db.tx() as s:
            h = s.get(Handoff, handoff_id)
            if h.state != H_PENDING:
                return
            h.attempts += 1
            delay = seconds if seconds is not None else min(300.0, 2.0 * (2 ** min(h.attempts, 8)))
            h.next_attempt_at, h.last_error, h.updated_at = utcnow() + timedelta(seconds=delay), code, utcnow()

    def _fail(self, handoff_id: int, code: str) -> None:
        with self.db.tx() as s:
            h = s.get(Handoff, handoff_id)
            if h.state == H_PENDING:
                h.state, h.last_error, h.updated_at = H_FAILED, code, utcnow()
                s.execute(update(DeliveryRecord).where(DeliveryRecord.handoff_id == h.id)
                          .values(state="failed", error_code=code, updated_at=utcnow()))
                audit(s, None, "handoff.failed", "content", h.content_id, handoff=h.id, code=code)
                self.failure_alerts.append(h.content_id)

    async def deliver_pending(self, handoff_id: int) -> None:
        now = utcnow()
        with self.db.tx() as s:
            h = s.get(Handoff, handoff_id)
            if h is None or h.state != H_PENDING:
                return
            content = s.get(Content, h.content_id)
            if content.status == C_CANCELLED or h.cancel_requested_at:
                h.state = H_CANCELLED
                return
            if h.due_at is not None and h.due_at <= now - EXPIRY_GRACE:
                # Never auto-send an expired schedule: the author must choose again.
                h.state, h.last_error, h.updated_at = H_EXPIRED, "schedule_expired", now
                s.execute(update(DeliveryRecord).where(DeliveryRecord.handoff_id == h.id)
                          .values(state="cancelled", error_code="schedule_expired", updated_at=now))
                expired_content = h.content_id
            else:
                expired_content = None
            payload = json.loads(h.payload_json)
            targets = json.loads(h.targets_json)
            key = h.idempotency_key
            due = h.due_at
            correlation = f"content-{h.content_id}-rev-{h.revision_id}-h-{h.id}"
            uploaded = {a.item_key: a.sender_asset_id for a in
                        s.scalars(select(HandoffAsset).where(HandoffAsset.handoff_id == h.id))}
        if expired_content is not None:
            author = self.content.mark_awaiting_new_time(expired_content)
            if author:
                self.expired_notices.append(Notice(author, expired_content))
            return
        try:
            for item_key, item in media_keys(payload):
                if item_key in uploaded:
                    continue
                media = item["media"]
                path = self.media_root / media["local_name"]
                if not path.is_file():
                    self._fail(handoff_id, "local_media_missing")
                    return
                result = await self.sender.upload_asset(path, sha256=media["sha256"], mime_type=media.get("mime_type"),
                                                        file_name=media.get("file_name"))
                with self.db.tx() as s:
                    s.merge(HandoffAsset(handoff_id=handoff_id, item_key=item_key, sha256=media["sha256"],
                                         sender_asset_id=result["id"]))
                uploaded[item_key] = result["id"]
            body = {"payload": to_sender_payload(payload, uploaded), "targets": [t["chat_id"] for t in targets],
                    "correlation_id": correlation}
            if due is not None and due > utcnow():
                body["due_at"] = iso(due)
            with self.db.tx() as s:  # last check before the network call
                h = s.get(Handoff, handoff_id)
                if h.state != H_PENDING:
                    return
                if json.loads(h.targets_json) != targets:
                    return  # revoked meanwhile; retry with the new target set on the next pass
            job = await self.sender.create_job(key, body)
        except SenderUnavailable:
            self._retry_later(handoff_id, "sender_unavailable")
            return
        except SenderApiError as exc:
            if exc.status in (429, 503) or exc.code in ("quota_exceeded", "account_not_ready"):
                self._retry_later(handoff_id, exc.code, float(exc.retry_after or 30))
            elif exc.code == "asset_not_found":
                with self.db.tx() as s:
                    s.query(HandoffAsset).filter(HandoffAsset.handoff_id == handoff_id).delete()
                self._retry_later(handoff_id, exc.code, 1.0)
            else:
                self._fail(handoff_id, exc.code)
            return
        self._accepted(handoff_id, job)

    def _accepted(self, handoff_id: int, job: dict) -> None:
        now = utcnow()
        with self.db.tx() as s:
            won = s.execute(update(Handoff).where(Handoff.id == handoff_id, Handoff.state == H_PENDING)
                            .values(state=H_ACCEPTED, sender_job_id=job["id"], accepted_at=now, updated_at=now,
                                    last_error=None)).rowcount
            if not won:
                # Cancelled while the POST was in flight: keep the job id so the cancel is propagated.
                s.execute(update(Handoff).where(Handoff.id == handoff_id)
                          .values(sender_job_id=job["id"], cancel_requested_at=now, updated_at=now))
            h = s.get(Handoff, handoff_id)
            audit(s, None, "handoff.accepted", "content", h.content_id, handoff=h.id, sender_job_id=job["id"])
            self._apply_job(s, h, job)

    # ---- cancellation / revocation propagation ------------------------------------------------
    async def sync_cancellations(self) -> None:
        with self.db.tx() as s:
            rows = s.execute(select(Handoff.id, Handoff.sender_job_id, Handoff.cancel_requested_at,
                                    Handoff.cancel_synced_at, Handoff.revoked_pending_json)
                             .where(Handoff.sender_job_id.is_not(None), Handoff.finalized.is_(False))).all()
        for handoff_id, job_id, requested, synced, revoked_raw in rows:
            revoked = json.loads(revoked_raw or "[]")
            try:
                if requested and not synced:
                    result = await self.sender.cancel_job(job_id)
                    with self.db.tx() as s:
                        h = s.get(Handoff, handoff_id)
                        h.cancel_synced_at, h.state = utcnow(), H_CANCELLED
                        h.revoked_pending_json = "[]"  # a full cancel supersedes pending subset revocations
                        self._apply_job(s, h, result["job"])
                        audit(s, None, "handoff.cancel_synced", "content", h.content_id, handoff=h.id,
                              cancelled=len(result["cancelled"]), in_flight=len(result["in_flight"]),
                              already_sent=len(result["already_sent"]))
                elif revoked and not requested:
                    result = await self.sender.cancel_job(job_id, revoked)
                    with self.db.tx() as s:
                        h = s.get(Handoff, handoff_id)
                        remaining = [c for c in json.loads(h.revoked_pending_json or "[]") if c not in revoked]
                        h.revoked_pending_json = json.dumps(remaining)
                        self._apply_job(s, h, result["job"])
                        audit(s, None, "handoff.revocation_synced", "content", h.content_id, handoff=h.id,
                              targets=len(revoked))
            except SenderUnavailable:
                LOGGER.warning("cancel sync deferred handoff=%s", handoff_id)
            except SenderApiError as exc:
                LOGGER.warning("cancel sync rejected handoff=%s code=%s", handoff_id, exc.code)

    # ---- reconciliation (polling) -------------------------------------------------------------
    def _apply_job(self, s: Session, h: Handoff, job: dict) -> None:
        now = utcnow()
        by_chat = {r.chat_id: r for r in s.scalars(select(DeliveryRecord).where(DeliveryRecord.handoff_id == h.id))}
        for t in job.get("targets", []):
            record = by_chat.get(t["chat_id"])
            if record is None:
                continue
            record.state = t["state"]
            record.attempts = t.get("attempts", record.attempts)
            record.message_ids_json = json.dumps(t.get("message_ids") or [])
            record.error_code = (t.get("error") or {}).get("code")
            if t.get("sent_at"):
                record.sent_at = datetime.fromisoformat(t["sent_at"])
            record.updated_at = now
        h.sender_state = job.get("state")
        h.last_polled_at = now
        if h.sender_state in SENDER_TERMINAL and not json.loads(h.revoked_pending_json or "[]") and \
                (h.cancel_requested_at is None or h.cancel_synced_at is not None):
            h.finalized = True

    async def reconcile(self) -> None:
        with self.db.tx() as s:
            rows = s.execute(select(Handoff.id, Handoff.sender_job_id).where(
                Handoff.sender_job_id.is_not(None), Handoff.finalized.is_(False))).all()
        for handoff_id, job_id in rows:
            try:
                job = await self.sender.get_job(job_id)
            except (SenderUnavailable, SenderApiError):
                continue
            with self.db.tx() as s:
                self._apply_job(s, s.get(Handoff, handoff_id), job)

    # ---- loop ---------------------------------------------------------------------------------
    async def run_once(self) -> None:
        for handoff_id in self._due_pending(utcnow()):
            await self.deliver_pending(handoff_id)
        await self.sync_cancellations()

    async def run(self, stop: asyncio.Event, on_notices=None) -> None:
        last_reconcile = 0.0
        loop = asyncio.get_running_loop()
        while not stop.is_set():
            try:
                await self.run_once()
                if loop.time() - last_reconcile >= self.reconcile_seconds:
                    await self.reconcile()
                    last_reconcile = loop.time()
                if on_notices is not None and (self.expired_notices or self.failure_alerts):
                    await on_notices(self)
            except Exception:
                LOGGER.exception("handoff loop iteration failed")
            try:
                await asyncio.wait_for(stop.wait(), self.poll_seconds)
            except asyncio.TimeoutError:
                pass

    # ---- read models for Main Admin views --------------------------------------------------------
    def handoffs_for_content(self, content_id: int) -> list[dict]:
        with self.db.tx() as s:
            out = []
            for h in s.scalars(select(Handoff).where(Handoff.content_id == content_id).order_by(Handoff.id)):
                records = []
                for r in s.scalars(select(DeliveryRecord).where(DeliveryRecord.handoff_id == h.id).order_by(DeliveryRecord.id)):
                    dest = s.get(Destination, r.destination_id)
                    records.append({"label": dest.label if dest else str(r.chat_id), "chat_id": r.chat_id,
                                    "state": r.state, "message_ids": json.loads(r.message_ids_json),
                                    "attempts": r.attempts, "error": r.error_code})
                out.append({"id": h.id, "state": h.state, "sender_state": h.sender_state,
                            "sender_job_id": h.sender_job_id, "due_at": h.due_at, "error": h.last_error,
                            "records": records})
            return out
