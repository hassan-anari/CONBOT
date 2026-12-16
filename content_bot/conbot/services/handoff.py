"""Durable handoff (transactional outbox) to the Sender Service, cancellation/revocation propagation and
result reconciliation by polling. Sender alone schedules and delivers.

Handoff protocol (docs/ARCHITECTURE.md "Handoff and reconciliation"):

1. ``pending``: durable intent. Media assets are uploaded (each id persisted); then the COMPLETE Sender
   request is frozen (canonical JSON + fingerprint, original ``due_at``, ``hold: true``) before the first
   POST. Every retry replays exactly those bytes with the same Idempotency-Key, whatever the clock says.
   ``first_post_at`` is persisted before the first POST: from then on the job may exist at Sender.
2. ``accepted``: Sender durably accepted the job in ``held`` state; nothing can be dispatched yet. The
   worker reconciles the frozen targets against the targets authorized *now* and calls
   ``POST /v1/jobs/{id}/release`` with the revoked ones in ``cancel_targets`` (atomic at Sender). A late
   acceptance therefore never restores a revoked destination.
3. Revocation after release -> per-target cancel; full cancellation -> job cancel. In-flight Telegram
   requests cannot be recalled; that is reported, never hidden.
4. A lost response is recovered by idempotent replay (never by a replacement job). A 409 conflict becomes
   ``reconcile`` (Main Admin alert; the job found by key stays discoverable and cancellable).
There is no handoff expiry: approved content stays approved during Sender outages and is delivered late,
keeping its original scheduled time; the actual publication time and delay are recorded.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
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
    H_FAILED,
    H_PENDING,
    H_RECONCILE,
    AdminAlert,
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
OPEN_STATES = (H_PENDING, H_ACCEPTED, H_RECONCILE)
SENDER_ATTRIBUTE_KEYS = {"duration", "width", "height", "supports_streaming", "title", "performer", "file_name",
                         "mime_type", "length", "has_spoiler", "emoji", "sticker_set_name", "sticker_file_id"}
# Per-target outcomes that need a Main Admin's attention (alerted once per handoff/target/code).
ALERT_CODES = {"premium_unavailable", "premium_unverified", "session_unavailable", "no_post_rights",
               "chat_not_found", "dispatch_timeout", "connection_lost", "server_error", "interrupted_after_dispatch",
               "random_id_duplicate", "unexpected_error", "invalid_payload", "asset_missing"}


def canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


# ---- durable admin alerts ------------------------------------------------------------------------
def raise_alert(s: Session, kind: str, content_id: int | None, key: str, **details) -> None:
    """Insert an alert once (dedupe key); delivered to every Main Admin by the notice loop."""
    key = key[:128]
    if s.scalar(select(AdminAlert.id).where(AdminAlert.dedupe_key == key)) is not None:
        return
    s.add(AdminAlert(dedupe_key=key, kind=kind, content_id=content_id,
                     details_json=json.dumps(details, ensure_ascii=False)))
    s.flush()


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
                      next_attempt_at=now, last_error=None if targets else "no_targets_left", finalized=not targets)
    s.add(handoff)
    s.flush()
    for t in targets:
        s.add(DeliveryRecord(handoff_id=handoff.id, destination_id=t["destination_id"], chat_id=t["chat_id"]))
    audit(s, None, "handoff.enqueue", "content", content.id, handoff=handoff.id, targets=len(targets))


def _cancel_local_records(s: Session, handoff_id: int, code: str | None = None) -> None:
    s.execute(update(DeliveryRecord).where(DeliveryRecord.handoff_id == handoff_id,
                                           DeliveryRecord.state.not_in(tuple(TARGET_TERMINAL)))
              .values(state="cancelled", error_code=code, updated_at=utcnow()))


def cancel_for_content(s: Session, content: Content, actor: int | None) -> None:
    now = utcnow()
    for h in s.scalars(select(Handoff).where(Handoff.content_id == content.id,
                                             Handoff.state.in_(OPEN_STATES))).all():
        h.cancel_requested_at = h.cancel_requested_at or now
        h.cancelled_by = actor
        h.updated_at = now
        h.next_attempt_at = now
        if h.state == H_PENDING and h.first_post_at is None:
            # Nothing can exist at Sender: cancel locally, nothing is ever sent.
            h.state, h.finalized = H_CANCELLED, True
            _cancel_local_records(s, h.id, "cancelled")
        elif h.state == H_PENDING or (h.state == H_ACCEPTED and h.released_at is None):
            # A held job may exist (or a POST may be in flight): it can never dispatch before release, and
            # release is skipped once cancellation is requested. The worker recovers and cancels it.
            _cancel_local_records(s, h.id, "cancelled")
        # Released jobs: records follow Sender's authoritative per-target outcome after the cancel sync.
        audit(s, actor, "handoff.cancel_requested", "content", content.id, handoff=h.id, state=h.state)


def revoke_target(s: Session, destination_id: int, content_admin_id: int | None, actor: int) -> None:
    q = (select(Handoff, DeliveryRecord).join(DeliveryRecord, DeliveryRecord.handoff_id == Handoff.id)
         .join(Content, Content.id == Handoff.content_id)
         .where(DeliveryRecord.destination_id == destination_id, Handoff.state.in_(OPEN_STATES),
                DeliveryRecord.state.not_in(tuple(TARGET_TERMINAL))))
    if content_admin_id is not None:
        q = q.where(Content.author_id == content_admin_id)
    now = utcnow()
    for h, record in s.execute(q).all():
        if h.state == H_PENDING or (h.state == H_ACCEPTED and h.released_at is None):
            # Before release the target is simply excluded: from the frozen request if not frozen yet,
            # otherwise through release(cancel_targets) -- atomically at Sender.
            record.state, record.error_code, record.updated_at = "cancelled", "revoked", now
            if h.request_json is None:
                remaining = [t for t in json.loads(h.targets_json) if t["destination_id"] != destination_id]
                h.targets_json = json.dumps(remaining)
                if not remaining and h.first_post_at is None:
                    h.state, h.last_error, h.finalized = H_CANCELLED, "no_targets_left", True
        elif h.cancel_requested_at is None:
            pending = json.loads(h.revoked_pending_json or "[]")
            if record.chat_id not in pending:
                pending.append(record.chat_id)
            h.revoked_pending_json = json.dumps(pending)
        h.updated_at = now
        audit(s, actor, "handoff.target_revoked", "content", h.content_id, handoff=h.id, state=h.state)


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
        attrs = {k: v for k, v in item.get("attributes", {}).items() if k in SENDER_ATTRIBUTE_KEYS}
        if item["type"] == "sticker" and item.get("media", {}).get("set_name"):
            # Lets Sender send the original set document (sticker set linkage) where Telegram allows it.
            attrs["sticker_set_name"] = item["media"]["set_name"]
            attrs["sticker_file_id"] = item["media"]["file_id"]
        return {"type": item["type"], "asset_id": assets[key], "caption": item.get("caption") or "",
                "entities": item.get("entities") or [], "attributes": attrs}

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


def build_request(h: Handoff, payload: dict, assets: dict[str, str], targets: list[dict]) -> dict:
    """The complete, immutable Sender request. ``due_at`` is the ORIGINAL time even when already past."""
    body = {"payload": to_sender_payload(payload, assets), "targets": [t["chat_id"] for t in targets],
            "correlation_id": f"content-{h.content_id}-rev-{h.revision_id}-h-{h.id}", "hold": True}
    if h.due_at is not None:
        body["due_at"] = iso(h.due_at)
    return body


class HandoffWorker:
    def __init__(self, db: Database, sender, media_root, *, content_service, poll_seconds: float = 2.0,
                 reconcile_seconds: float = 10.0) -> None:
        self.db = db
        self.sender = sender
        self.media_root = media_root
        self.content = content_service
        self.poll_seconds = poll_seconds
        self.reconcile_seconds = reconcile_seconds

    # ---- helpers -------------------------------------------------------------------------------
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
            delay = seconds if seconds is not None else min(300.0, 2.0 * (2 ** min(h.attempts, 8)))
            h.next_attempt_at, h.last_error, h.updated_at = utcnow() + timedelta(seconds=delay), code, utcnow()

    def _fail(self, handoff_id: int, code: str) -> None:
        """Sender rejected the request in validation: no job exists for the key."""
        with self.db.tx() as s:
            h = s.get(Handoff, handoff_id)
            if h.state == H_PENDING:
                h.state, h.last_error, h.updated_at, h.finalized = H_FAILED, code, utcnow(), True
                if h.cancel_requested_at:
                    _cancel_local_records(s, h.id, "cancelled")
                else:
                    s.execute(update(DeliveryRecord).where(DeliveryRecord.handoff_id == h.id,
                                                           DeliveryRecord.state.not_in(tuple(TARGET_TERMINAL)))
                              .values(state="failed", error_code=code, updated_at=utcnow()))
                audit(s, None, "handoff.failed", "content", h.content_id, handoff=h.id, code=code)
                if not h.cancel_requested_at:
                    raise_alert(s, "handoff_failed", h.content_id, f"handoff-failed-{h.id}", code=code)

    # ---- pending -> accepted -----------------------------------------------------------------
    async def deliver_pending(self, handoff_id: int) -> None:
        with self.db.tx() as s:
            h = s.get(Handoff, handoff_id)
            if h is None or h.state != H_PENDING:
                return
            content = s.get(Content, h.content_id)
            if (content.status == C_CANCELLED or h.cancel_requested_at) and \
                    (h.first_post_at is None or h.request_json is None):
                # No job can exist for the key (never posted, or Sender proved it absent): cancel locally.
                h.state, h.finalized = H_CANCELLED, True
                h.cancel_requested_at = h.cancel_requested_at or utcnow()
                _cancel_local_records(s, h.id, "cancelled")
                return
            if content.status == C_CANCELLED and not h.cancel_requested_at:
                h.cancel_requested_at = utcnow()
                _cancel_local_records(s, h.id, "cancelled")
            frozen = h.request_json
            payload = json.loads(h.payload_json)
            key = h.idempotency_key
            uploaded = {a.item_key: a.sender_asset_id for a in
                        s.scalars(select(HandoffAsset).where(HandoffAsset.handoff_id == h.id))}
        try:
            if frozen is None:
                for item_key, item in media_keys(payload):
                    if item_key in uploaded:
                        continue
                    media = item["media"]
                    path = self.media_root / media["local_name"]
                    if not path.is_file():
                        self._fail(handoff_id, "local_media_missing")
                        return
                    result = await self.sender.upload_asset(path, sha256=media["sha256"],
                                                            mime_type=media.get("mime_type"),
                                                            file_name=media.get("file_name"))
                    with self.db.tx() as s:
                        s.merge(HandoffAsset(handoff_id=handoff_id, item_key=item_key, sha256=media["sha256"],
                                             sender_asset_id=result["id"]))
                    uploaded[item_key] = result["id"]
                frozen = self._freeze(handoff_id, payload, uploaded)
                if frozen is None:
                    return
            with self.db.tx() as s:  # durable marker BEFORE the network call: the job may exist from now on
                h = s.get(Handoff, handoff_id)
                if h.state != H_PENDING:
                    return
                h.first_post_at = h.first_post_at or utcnow()
                h.attempts += 1
            job = await self.sender.create_job(key, frozen)
        except SenderUnavailable:
            self._retry_later(handoff_id, "sender_unavailable")
            return
        except SenderApiError as exc:
            await self._post_rejected(handoff_id, key, exc)
            return
        self._accepted(handoff_id, job)

    def _freeze(self, handoff_id: int, payload: dict, uploaded: dict[str, str]) -> str | None:
        with self.db.tx() as s:
            h = s.get(Handoff, handoff_id)
            if h.state != H_PENDING:
                return None
            if h.request_json is not None:
                return h.request_json
            live = {r.chat_id for r in s.scalars(select(DeliveryRecord).where(
                DeliveryRecord.handoff_id == h.id, DeliveryRecord.state.not_in(tuple(TARGET_TERMINAL))))}
            content = s.get(Content, h.content_id)
            targets = [t for t in json.loads(h.targets_json)
                       if t["chat_id"] in live and _still_eligible(s, content.author_id, t["destination_id"])]
            if not targets:
                h.state, h.last_error, h.finalized = H_CANCELLED, "no_targets_left", True
                _cancel_local_records(s, h.id, "revoked")
                return None
            body = canonical(build_request(h, payload, uploaded, targets))
            h.targets_json = json.dumps(targets)
            h.request_json = body
            h.request_fingerprint = hashlib.sha256(body.encode("utf-8")).hexdigest()
            h.request_frozen_at = utcnow()
            audit(s, None, "handoff.frozen", "content", h.content_id, handoff=h.id, fingerprint=h.request_fingerprint)
            return body

    async def _post_rejected(self, handoff_id: int, key: str, exc: SenderApiError) -> None:
        if exc.status in (429, 503) or exc.code in ("quota_exceeded", "account_not_ready"):
            self._retry_later(handoff_id, exc.code, float(exc.retry_after or 30))
            return
        if exc.status == 409 or exc.code == "idempotency_conflict":
            # Never a confirmed failure: a job exists for this key with another body. Make it discoverable.
            try:
                found = await self.sender.find_job_by_key(key)
            except (SenderUnavailable, SenderApiError):
                found = None
            with self.db.tx() as s:
                h = s.get(Handoff, handoff_id)
                if h.state != H_PENDING:
                    return
                h.state, h.last_error, h.updated_at = H_RECONCILE, "idempotency_conflict", utcnow()
                if found is not None:
                    h.sender_job_id = found["id"]
                audit(s, None, "handoff.reconcile_required", "content", h.content_id, handoff=h.id,
                      sender_job_id=h.sender_job_id)
                raise_alert(s, "reconcile_required", h.content_id, f"handoff-reconcile-{h.id}",
                            sender_job_id=h.sender_job_id)
            return
        if exc.code == "asset_not_found":
            # Validation runs after the idempotency lookup, so no job exists for this key: re-upload and
            # re-freeze (same key; the previous body was never accepted).
            with self.db.tx() as s:
                s.query(HandoffAsset).filter(HandoffAsset.handoff_id == handoff_id).delete()
                h = s.get(Handoff, handoff_id)
                h.request_json = h.request_fingerprint = h.request_frozen_at = None
                audit(s, None, "handoff.unfrozen_asset_missing", "content", h.content_id, handoff=h.id)
            self._retry_later(handoff_id, exc.code, 1.0)
            return
        self._fail(handoff_id, exc.code)

    def _accepted(self, handoff_id: int, job: dict) -> None:
        now = utcnow()
        with self.db.tx() as s:
            h = s.get(Handoff, handoff_id)
            if h.state not in (H_PENDING, H_CANCELLED):
                return
            h.state, h.sender_job_id, h.accepted_at, h.updated_at, h.last_error = H_ACCEPTED, job["id"], now, now, None
            audit(s, None, "handoff.accepted", "content", h.content_id, handoff=h.id, sender_job_id=job["id"])
            self._apply_job(s, h, job)

    # ---- authorization boundary: release held jobs --------------------------------------------------
    async def release_accepted(self) -> None:
        with self.db.tx() as s:
            ids = list(s.scalars(select(Handoff.id).where(Handoff.state == H_ACCEPTED, Handoff.released_at.is_(None),
                                                          Handoff.cancel_requested_at.is_(None))))
        for handoff_id in ids:
            with self.db.tx() as s:
                h = s.get(Handoff, handoff_id)
                if h.state != H_ACCEPTED or h.released_at is not None or h.cancel_requested_at is not None:
                    continue
                content = s.get(Content, h.content_id)
                revoked = []
                for r in s.scalars(select(DeliveryRecord).where(DeliveryRecord.handoff_id == h.id)):
                    if r.state == "cancelled" or not _still_eligible(s, content.author_id, r.destination_id):
                        if r.state not in TARGET_TERMINAL:
                            r.state, r.error_code, r.updated_at = "cancelled", "revoked", utcnow()
                        revoked.append(r.chat_id)
                job_id = h.sender_job_id
            try:
                result = await self.sender.release_job(job_id, sorted(revoked))
            except (SenderUnavailable, SenderApiError) as exc:
                LOGGER.warning("release deferred handoff=%s (%s)", handoff_id, type(exc).__name__)
                continue
            with self.db.tx() as s:
                h = s.get(Handoff, handoff_id)
                h.released_at = utcnow()
                self._apply_job(s, h, result["job"])
                # A revocation committed after the authorization read above but before Sender
                # applied the release is locally cancelled yet released at Sender: queue its subset cancel.
                live = {t["chat_id"] for t in result["job"].get("targets", []) if t["state"] not in TARGET_TERMINAL}
                late = [r.chat_id for r in s.scalars(select(DeliveryRecord).where(DeliveryRecord.handoff_id == h.id))
                        if r.state == "cancelled" and r.chat_id in live]
                if late and h.cancel_requested_at is None:
                    pending = json.loads(h.revoked_pending_json or "[]")
                    h.revoked_pending_json = json.dumps(sorted(set(pending) | set(late)))
                    h.finalized = False
                audit(s, None, "handoff.released", "content", h.content_id, handoff=h.id,
                      revoked=len(result.get("cancelled", [])), released=len(result.get("released", [])))

    # ---- cancellation / revocation propagation ------------------------------------------------
    async def sync_cancellations(self) -> None:
        with self.db.tx() as s:
            rows = s.execute(select(Handoff.id, Handoff.sender_job_id, Handoff.cancel_requested_at,
                                    Handoff.cancel_synced_at, Handoff.revoked_pending_json, Handoff.released_at)
                             .where(Handoff.sender_job_id.is_not(None), Handoff.finalized.is_(False))).all()
        for handoff_id, job_id, requested, synced, revoked_raw, released in rows:
            revoked = json.loads(revoked_raw or "[]")
            try:
                if requested and not synced:
                    result = await self.sender.cancel_job(job_id)
                    with self.db.tx() as s:
                        h = s.get(Handoff, handoff_id)
                        h.cancel_synced_at, h.state = utcnow(), H_CANCELLED
                        h.revoked_pending_json = "[]"  # a full cancel supersedes pending subset revocations
                        self._apply_job(s, h, result["job"])
                        audit(s, h.cancelled_by, "handoff.cancel_synced", "content", h.content_id, handoff=h.id,
                              cancelled=len(result["cancelled"]), in_flight=len(result["in_flight"]),
                              already_sent=len(result["already_sent"]))
                elif revoked and not requested and released:
                    result = await self.sender.cancel_job(job_id, revoked)
                    with self.db.tx() as s:
                        h = s.get(Handoff, handoff_id)
                        remaining = [c for c in json.loads(h.revoked_pending_json or "[]") if c not in revoked]
                        h.revoked_pending_json = json.dumps(remaining)
                        self._apply_job(s, h, result["job"])
                        audit(s, None, "handoff.revocation_synced", "content", h.content_id, handoff=h.id,
                              targets=len(revoked), in_flight=len(result.get("in_flight", [])))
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
            new_state = t["state"]
            if record.state in TARGET_TERMINAL and new_state not in TARGET_TERMINAL:
                continue  # terminal states never regress (e.g. locally revoked while Sender still holds it)
            if record.state == "cancelled" and new_state == "sent":
                # Sender's outcome is authoritative for history accuracy; flagged for investigation.
                audit(s, None, "delivery.sent_after_local_cancel", "content", h.content_id, handoff=h.id,
                      chat_id=record.chat_id)
            if new_state == "held":
                new_state = record.state  # accepted but not released: keep the local state
            record.state = new_state
            record.attempts = t.get("attempts", record.attempts)
            record.message_ids_json = json.dumps(t.get("message_ids") or [])
            code = (t.get("error") or {}).get("code")
            if code or record.state != "cancelled":
                record.error_code = code
            if t.get("sent_at"):
                record.sent_at = datetime.fromisoformat(t["sent_at"])
            record.updated_at = now
            if code in ALERT_CODES and record.state in ("failed", "delivery_unknown", "retry_wait"):
                raise_alert(s, "target_" + record.state, h.content_id, f"target-{h.id}-{record.chat_id}-{code}",
                            chat_id=record.chat_id, code=code)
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

    # ---- alerts ---------------------------------------------------------------------------------
    def pending_alerts(self) -> list[tuple[int, str, int | None, dict]]:
        with self.db.tx() as s:
            return [(a.id, a.kind, a.content_id, json.loads(a.details_json or "{}"))
                    for a in s.scalars(select(AdminAlert).where(AdminAlert.delivered_at.is_(None))
                                       .order_by(AdminAlert.id).limit(50))]

    def mark_alert_delivered(self, alert_id: int) -> None:
        with self.db.tx() as s:
            row = s.get(AdminAlert, alert_id)
            if row is not None:
                row.delivered_at = utcnow()

    # ---- loop ---------------------------------------------------------------------------------
    async def run_once(self) -> None:
        for handoff_id in self._due_pending(utcnow()):
            await self.deliver_pending(handoff_id)
        await self.release_accepted()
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
                if on_notices is not None:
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
                    delay = None
                    if r.sent_at is not None and h.due_at is not None:
                        delay = max(0, int((r.sent_at - h.due_at).total_seconds()))
                    records.append({"label": dest.label if dest else str(r.chat_id), "chat_id": r.chat_id,
                                    "state": r.state, "message_ids": json.loads(r.message_ids_json),
                                    "attempts": r.attempts, "error": r.error_code, "sent_at": r.sent_at,
                                    "delay_seconds": delay})
                out.append({"id": h.id, "state": h.state, "sender_state": h.sender_state,
                            "sender_job_id": h.sender_job_id, "due_at": h.due_at, "error": h.last_error,
                            "attempts": h.attempts, "accepted_at": h.accepted_at, "released_at": h.released_at,
                            "records": records})
            return out
