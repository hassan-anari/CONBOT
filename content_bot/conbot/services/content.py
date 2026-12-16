"""Content lifecycle: draft -> pack/conversion -> exact preview -> schedule -> submit ->
(review: first atomic valid decision wins | Fast Forward bypass) -> approved (immutable) -> handoff."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update

from conbot.database import Database
from conbot.db import utcnow
from conbot.errors import DomainError, NotFound, StaleAction
from conbot.jalali import MIN_SCHEDULE_LEAD
from conbot.models import (
    ADMIN_ACTIVE,
    C_ABANDONED,
    C_APPROVED,
    C_AWAITING_NEW_TIME,
    C_CANCELLED,
    C_DRAFT,
    C_PENDING_REVIEW,
    C_REVISION_REQUIRED,
    MODE_FAST_FORWARD,
    PACK_ACTIVE,
    R_APPROVED,
    R_DRAFT,
    R_REJECTED,
    R_SUBMITTED,
    R_SUPERSEDED,
    Content,
    ContentAdmin,
    ContentRevision,
    EmojiPack,
    ReviewMessage,
)
from conbot.pagination import PAGE_SIZE, Page, clamp_page
from conbot.payload import convert_payload
from conbot.services.admins import AdminService
from conbot.services.audit import audit
from conbot.services.events import content_approved, content_cancelled, on_author_revoked
from conbot.services.packs import PackService

AUTHOR_LISTS = {
    "p": (C_PENDING_REVIEW,),
    "r": (C_REVISION_REQUIRED, C_AWAITING_NEW_TIME),
    "a": (C_APPROVED,),
}
MAX_REASON = 1000


@dataclass(frozen=True, slots=True)
class ContentView:
    id: int
    author_id: int
    author_telegram_id: int
    author_name: str
    mode: str
    status: str
    author_status: str
    revision_id: int | None
    revision_number: int | None
    schedule_kind: str | None
    due_at: datetime | None
    reject_reason: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Decision:
    outcome: str  # approved | awaiting_new_time | rejected
    content_id: int
    revision_id: int
    author_telegram_id: int


def author_visible(content: Content) -> str:
    """The lifecycle state the author is allowed to know. A silent cancellation is never visible: every
    author-facing decision (edit, submit, pack, preview, schedule, revision, lists) is based on this."""
    if content.status == C_CANCELLED:
        return content.author_visible_status or C_APPROVED
    return content.status


def effective_due(content: Content, revision: ContentRevision) -> datetime | None:
    if content.due_override_kind == "immediate":
        return None
    if content.due_override_kind == "scheduled":
        return content.due_override_at
    return revision.requested_due_at if revision.schedule_kind == "scheduled" else None


class ContentService:
    def __init__(self, db: Database, admins: AdminService, packs: PackService) -> None:
        self.db = db
        self.admins = admins
        self.packs = packs

    # ---- helpers ------------------------------------------------------------------------------
    def _author_content(self, s, author_id: int, content_id: int) -> Content:
        content = s.get(Content, content_id)
        if content is None or content.author_id != author_id:
            raise NotFound("content")
        return content

    def _revision(self, s, content: Content, revision_id: int) -> ContentRevision:
        rev = s.get(ContentRevision, revision_id)
        if rev is None or rev.content_id != content.id or content.current_revision_id != revision_id:
            raise StaleAction()
        return rev

    def _view(self, s, content: Content) -> ContentView:
        rev = s.get(ContentRevision, content.current_revision_id) if content.current_revision_id else None
        admin = s.get(ContentAdmin, content.author_id)
        author_status = author_visible(content)
        due = effective_due(content, rev) if rev else None
        last_rejected = s.scalar(select(ContentRevision.reject_reason).where(
            ContentRevision.content_id == content.id, ContentRevision.status == R_REJECTED)
            .order_by(ContentRevision.number.desc()))
        return ContentView(content.id, content.author_id, content.author_telegram_id, admin.display_name if admin else "",
                           content.mode, content.status, author_status, rev.id if rev else None,
                           rev.number if rev else None,
                           (content.due_override_kind or (rev.schedule_kind if rev else None)), due, last_rejected,
                           content.created_at)

    def get(self, content_id: int) -> ContentView:
        with self.db.tx() as s:
            content = s.get(Content, content_id)
            if content is None:
                raise NotFound("content")
            return self._view(s, content)

    def get_for_author(self, author_id: int, content_id: int) -> ContentView:
        with self.db.tx() as s:
            return self._view(s, self._author_content(s, author_id, content_id))

    def revision_payloads(self, revision_id: int) -> tuple[dict, dict | None]:
        with self.db.tx() as s:
            rev = s.get(ContentRevision, revision_id)
            if rev is None:
                raise NotFound("revision")
            return (json.loads(rev.original_payload_json),
                    json.loads(rev.final_payload_json) if rev.final_payload_json else None)

    def revision(self, revision_id: int) -> ContentRevision:
        with self.db.tx() as s:
            rev = s.get(ContentRevision, revision_id)
            if rev is None:
                raise NotFound("revision")
            s.expunge(rev)
            return rev

    # ---- author: compose -------------------------------------------------------------------
    def create_draft(self, author_id: int, payload: dict, source_chat_id: int, source_message_ids: list[int]) -> tuple[int, int]:
        with self.db.tx() as s:
            return self.create_draft_in(s, author_id, payload, source_chat_id, source_message_ids)

    def create_draft_in(self, s, author_id: int, payload: dict, source_chat_id: int,
                        source_message_ids: list[int]) -> tuple[int, int]:
        admin = s.get(ContentAdmin, author_id)
        if admin is None or admin.status != ADMIN_ACTIVE:
            raise NotFound("content_admin")
        content = Content(author_id=admin.id, author_telegram_id=admin.telegram_user_id, mode=admin.mode,
                          status=C_DRAFT)
        s.add(content)
        s.flush()
        rev = ContentRevision(content_id=content.id, number=1, status=R_DRAFT,
                              original_payload_json=json.dumps(payload, ensure_ascii=False),
                              source_chat_id=source_chat_id, source_message_ids_json=json.dumps(source_message_ids))
        s.add(rev)
        s.flush()
        content.current_revision_id = rev.id
        return content.id, rev.id

    def replace_draft_payload(self, author_id: int, content_id: int, payload: dict, source_chat_id: int,
                              source_message_ids: list[int]) -> int:
        """Edit before submission (draft) or start a new revision after rejection. Returns revision id."""
        with self.db.tx() as s:
            return self.replace_draft_payload_in(s, author_id, content_id, payload, source_chat_id,
                                                 source_message_ids)

    def replace_draft_payload_in(self, s, author_id: int, content_id: int, payload: dict, source_chat_id: int,
                                 source_message_ids: list[int], *, new_revision: bool = False) -> int:
        """``new_revision``: an UNSUBMITTED draft changed (late album component) -> supersede it with a new
        revision so every preview/confirmation bound to the old revision id becomes stale."""
        content = self._author_content(s, author_id, content_id)
        rev = s.get(ContentRevision, content.current_revision_id)
        if content.status == C_DRAFT and rev.status == R_DRAFT and not new_revision:
            rev.original_payload_json = json.dumps(payload, ensure_ascii=False)
            rev.final_payload_json, rev.pack_id, rev.conversion = None, None, None
            rev.schedule_kind, rev.requested_due_at = None, None
            rev.source_chat_id, rev.source_message_ids_json = source_chat_id, json.dumps(source_message_ids)
            rev.preview_message_ids_json = "[]"
            return rev.id
        if author_visible(content) == C_REVISION_REQUIRED and rev.status in (R_REJECTED, R_SUBMITTED, R_DRAFT):
            if rev.status == R_DRAFT and not new_revision:  # unsubmitted revision of the cycle: edit in place
                rev.original_payload_json = json.dumps(payload, ensure_ascii=False)
                rev.final_payload_json, rev.pack_id, rev.conversion = None, None, None
                rev.schedule_kind, rev.requested_due_at = None, None
                rev.source_chat_id, rev.source_message_ids_json = source_chat_id, json.dumps(source_message_ids)
                return rev.id
            if rev.status == R_DRAFT:
                rev.status = R_SUPERSEDED
            number = (s.scalar(select(func.max(ContentRevision.number)).where(
                ContentRevision.content_id == content.id)) or 0) + 1
            new = ContentRevision(content_id=content.id, number=number, status=R_DRAFT,
                                  original_payload_json=json.dumps(payload, ensure_ascii=False),
                                  source_chat_id=source_chat_id,
                                  source_message_ids_json=json.dumps(source_message_ids))
            s.add(new)
            s.flush()
            content.current_revision_id = new.id
            content.updated_at = utcnow()
            return new.id
        if new_revision and author_visible(content) == C_DRAFT and rev.status == R_DRAFT:
            rev.status = R_SUPERSEDED
            new = ContentRevision(content_id=content.id, number=rev.number + 1, status=R_DRAFT,
                                  original_payload_json=json.dumps(payload, ensure_ascii=False),
                                  source_chat_id=source_chat_id,
                                  source_message_ids_json=json.dumps(source_message_ids))
            s.add(new)
            s.flush()
            content.current_revision_id = new.id
            content.updated_at = utcnow()
            return new.id
        raise StaleAction()

    def set_pack(self, author_id: int, content_id: int, revision_id: int, pack_id: int | None) -> dict:
        with self.db.tx() as s:
            content = self._author_content(s, author_id, content_id)
            rev = self._revision(s, content, revision_id)
            if rev.status != R_DRAFT:
                raise StaleAction()
            mapping = None
            if pack_id is not None:
                pack = s.get(EmojiPack, pack_id)
                if pack is None or pack.status != PACK_ACTIVE:
                    raise DomainError("pack_unavailable")
            original = json.loads(rev.original_payload_json)
        if pack_id is not None:
            mapping = self.packs.mapping(pack_id)
        final = convert_payload(original, mapping)
        with self.db.tx() as s:
            content = self._author_content(s, author_id, content_id)
            rev = self._revision(s, content, revision_id)
            if rev.status != R_DRAFT:
                raise StaleAction()
            rev.final_payload_json = json.dumps(final, ensure_ascii=False)
            rev.pack_id, rev.conversion = pack_id, "pack" if pack_id else "none"
        return final

    def set_preview(self, revision_id: int, chat_id: int, message_ids: list[int]) -> None:
        with self.db.tx() as s:
            rev = s.get(ContentRevision, revision_id)
            if rev is not None and rev.status == R_DRAFT:
                rev.preview_chat_id, rev.preview_message_ids_json = chat_id, json.dumps(message_ids)

    def set_schedule(self, author_id: int, content_id: int, revision_id: int, kind: str,
                     due_at: datetime | None, now: datetime | None = None) -> None:
        now = now or utcnow()
        if kind not in ("immediate", "scheduled"):
            raise DomainError("invalid_schedule")
        if kind == "scheduled" and (due_at is None or due_at <= now + MIN_SCHEDULE_LEAD):
            raise DomainError("past_time")
        with self.db.tx() as s:
            content = self._author_content(s, author_id, content_id)
            rev = self._revision(s, content, revision_id)
            if rev.status != R_DRAFT or rev.final_payload_json is None:
                raise StaleAction()
            rev.schedule_kind = kind
            rev.requested_due_at = due_at.astimezone(timezone.utc) if kind == "scheduled" else None

    def can_edit(self, author_id: int, content_id: int) -> bool:
        with self.db.tx() as s:
            content = self._author_content(s, author_id, content_id)
            return author_visible(content) in (C_DRAFT, C_REVISION_REQUIRED)

    def abandon_by_telegram(self, author_telegram_id: int, content_id: int) -> None:
        """Abandon a never-submitted draft identified by its author's Telegram id (album cleanup)."""
        from conbot.models import ContentAdmin

        with self.db.tx() as s:
            content = s.get(Content, content_id)
            admin = s.scalar(select(ContentAdmin).where(ContentAdmin.telegram_user_id == author_telegram_id))
            if content is None or admin is None or content.author_id != admin.id:
                return
            if content.status == C_DRAFT:
                content.status, content.updated_at = C_ABANDONED, utcnow()

    def abandon(self, author_id: int, content_id: int) -> None:
        with self.db.tx() as s:
            content = self._author_content(s, author_id, content_id)
            if content.status == C_DRAFT:
                content.status, content.updated_at = C_ABANDONED, utcnow()

    # ---- author: submit --------------------------------------------------------------------
    def submit(self, author_id: int, content_id: int, revision_id: int, now: datetime | None = None) -> str:
        """Returns 'pending_review' | 'approved'. Raises DomainError('no_eligible_target'|'past_time')."""
        now = now or utcnow()
        targets = self.admins.eligible_targets(author_id)
        with self.db.tx() as s:
            content = self._author_content(s, author_id, content_id)
            rev = self._revision(s, content, revision_id)
            if rev.status != R_DRAFT or rev.final_payload_json is None or rev.schedule_kind is None:
                raise StaleAction()
            if rev.schedule_kind == "scheduled" and rev.requested_due_at <= now:
                raise DomainError("past_time")
            silently_cancelled = content.status == C_CANCELLED
            if author_visible(content) not in (C_DRAFT, C_REVISION_REQUIRED):
                raise StaleAction()
            if not targets:  # identical for cancelled content: no oracle
                raise DomainError("no_eligible_target")
            snapshot = [{"destination_id": d, "chat_id": c} for d, c in targets]
            rev.target_snapshot_json = json.dumps(snapshot)
            rev.status, rev.submitted_at = R_SUBMITTED, now
            for older in s.scalars(select(ContentRevision).where(ContentRevision.content_id == content.id,
                                                                  ContentRevision.id != rev.id,
                                                                  ContentRevision.status == R_DRAFT)):
                older.status = R_SUPERSEDED
            content.updated_at = now
            fast = content.mode == MODE_FAST_FORWARD
            if silently_cancelled:
                # Never disclose a silent cancellation: same neutral acknowledgment, nothing proceeds.
                content.author_visible_status = C_APPROVED if fast else C_PENDING_REVIEW
                audit(s, None, "content.submit_after_cancel", "content", content.id, revision=rev.number)
                return C_APPROVED if fast else C_PENDING_REVIEW
            if fast:
                rev.status, rev.decided_at = R_APPROVED, now
                content.status, content.approved_at = C_APPROVED, now
                audit(s, content.author_telegram_id, "content.fast_forward", "content", content.id, revision=rev.number,
                      targets=len(snapshot))
                content_approved(s, content, rev)
                return C_APPROVED
            content.status = C_PENDING_REVIEW
            audit(s, content.author_telegram_id, "content.submit", "content", content.id, revision=rev.number,
                  targets=len(snapshot))
            return C_PENDING_REVIEW

    # ---- review ------------------------------------------------------------------------------
    def decide(self, admin_telegram_id: int, content_id: int, revision_id: int, approve: bool,
               reason: str | None = None, now: datetime | None = None) -> Decision:
        now = now or utcnow()
        if not approve:
            reason = (reason or "").strip()
            if not reason:
                raise DomainError("reason_required")
            reason = reason[:MAX_REASON]
        with self.db.tx() as s:
            content = s.get(Content, content_id)
            rev = s.get(ContentRevision, revision_id)
            if content is None or rev is None or rev.content_id != content_id:
                raise StaleAction()
            late = (approve and rev.schedule_kind == "scheduled" and rev.requested_due_at is not None
                    and rev.requested_due_at <= now + MIN_SCHEDULE_LEAD)
            new_status = (C_AWAITING_NEW_TIME if late else C_APPROVED) if approve else C_REVISION_REQUIRED
            # Atomic compare-and-set: only the current pending revision can be decided, once.
            won = s.execute(update(Content).where(Content.id == content_id, Content.status == C_PENDING_REVIEW,
                                                  Content.current_revision_id == revision_id)
                            .values(status=new_status, updated_at=now,
                                    approved_at=now if new_status == C_APPROVED else None)).rowcount
            if not won:
                raise StaleAction()
            s.refresh(content)
            rev.status = R_APPROVED if approve else R_REJECTED
            rev.decided_by, rev.decided_at = admin_telegram_id, now
            if not approve:
                rev.reject_reason = reason
            audit(s, admin_telegram_id, "review.approve" if approve else "review.reject", "content", content_id,
                  revision=rev.number, late=bool(late))
            if new_status == C_APPROVED:
                content_approved(s, content, rev)
            outcome = "awaiting_new_time" if late else ("approved" if approve else "rejected")
            return Decision(outcome, content_id, revision_id, content.author_telegram_id)

    def choose_new_time(self, author_id: int, content_id: int, kind: str, due_at: datetime | None,
                        now: datetime | None = None) -> str:
        now = now or utcnow()
        if kind == "scheduled" and (due_at is None or due_at <= now + MIN_SCHEDULE_LEAD):
            raise DomainError("past_time")
        if kind not in ("immediate", "scheduled"):
            raise DomainError("invalid_schedule")
        with self.db.tx() as s:
            content = self._author_content(s, author_id, content_id)
            if content.status == C_CANCELLED and content.author_visible_status == C_AWAITING_NEW_TIME:
                content.author_visible_status = C_APPROVED
                return C_APPROVED
            if content.status != C_AWAITING_NEW_TIME:
                raise StaleAction()
            content.due_override_kind = kind
            content.due_override_at = due_at if kind == "scheduled" else None
            content.status, content.approved_at, content.updated_at = C_APPROVED, now, now
            rev = s.get(ContentRevision, content.current_revision_id)
            audit(s, content.author_telegram_id, "content.new_time", "content", content.id, kind=kind)
            content_approved(s, content, rev)
            return C_APPROVED

    def record_review_message(self, revision_id: int, admin_id: int, chat_id: int, preview_ids: list[int],
                              card_id: int | None) -> None:
        with self.db.tx() as s:
            s.add(ReviewMessage(revision_id=revision_id, admin_telegram_id=admin_id, chat_id=chat_id,
                                preview_message_ids_json=json.dumps(preview_ids), card_message_id=card_id))

    def review_messages(self, revision_id: int) -> list[tuple[int, int, int | None]]:
        with self.db.tx() as s:
            return [(r.admin_telegram_id, r.chat_id, r.card_message_id)
                    for r in s.scalars(select(ReviewMessage).where(ReviewMessage.revision_id == revision_id))]

    # ---- Main Admin: silent cancellation -------------------------------------------------------
    def cancel(self, admin_telegram_id: int, content_id: int) -> bool:
        with self.db.tx() as s:
            content = s.get(Content, content_id)
            if content is None:
                return False
            return silent_cancel(s, content, admin_telegram_id, "admin")

    # ---- lists ---------------------------------------------------------------------------------
    def author_list(self, author_id: int, code: str, page: int) -> Page[ContentView]:
        statuses = AUTHOR_LISTS.get(code, AUTHOR_LISTS["p"])
        page = clamp_page(page)
        with self.db.tx() as s:
            where = [Content.author_id == author_id,
                     (Content.status.in_(statuses)) |
                     ((Content.status == C_CANCELLED) & Content.author_visible_status.in_(statuses))]
            total = s.scalar(select(func.count()).select_from(Content).where(*where)) or 0
            rows = s.scalars(select(Content).where(*where).order_by(Content.id.desc())
                             .offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE)).all()
            return Page(tuple(self._view(s, r) for r in rows), page, total)

    def admin_list(self, statuses: tuple[str, ...], page: int) -> Page[ContentView]:
        page = clamp_page(page)
        with self.db.tx() as s:
            where = Content.status.in_(statuses)
            total = s.scalar(select(func.count()).select_from(Content).where(where)) or 0
            rows = s.scalars(select(Content).where(where).order_by(Content.id.desc())
                             .offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE)).all()
            return Page(tuple(self._view(s, r) for r in rows), page, total)

    def target_snapshot(self, revision_id: int) -> list[dict]:
        with self.db.tx() as s:
            rev = s.get(ContentRevision, revision_id)
            return json.loads(rev.target_snapshot_json or "[]") if rev else []


CANCELLABLE_CONTENT = (C_PENDING_REVIEW, C_REVISION_REQUIRED, C_AWAITING_NEW_TIME, C_APPROVED)


def silent_cancel(s, content: Content, actor: int | None, reason: str) -> bool:
    """Silently cancel one content item inside the caller's transaction (no network, no author notice).

    The author keeps seeing the lifecycle state they last saw (``author_visible_status``)."""
    if content.status not in CANCELLABLE_CONTENT:
        return False
    previous = content.status
    content.author_visible_status = previous
    content.status, content.cancelled_at, content.cancelled_by = C_CANCELLED, utcnow(), actor
    content.cancel_reason = reason
    content.updated_at = content.cancelled_at
    audit(s, actor, "content.cancel", "content", content.id, before=previous, reason=reason)
    content_cancelled(s, content, actor)
    return True


def _cancel_author_content(s, content_admin_id: int, new_status: str, actor: int) -> None:
    """Content Admin deactivated/archived: cancel ALL their unsent publications (review, approved,
    scheduled, accepted by Sender, partially published). Published messages are never touched."""
    reason = "author_archived" if new_status == "archived" else "author_inactive"
    rows = s.scalars(select(Content).where(Content.author_id == content_admin_id,
                                           Content.status.in_(CANCELLABLE_CONTENT))).all()
    for content in rows:
        silent_cancel(s, content, actor, reason)
    audit(s, actor, "content_admin.revocation", "content_admin", content_admin_id, cancelled=len(rows),
          reason=reason)


on_author_revoked(_cancel_author_content)


def parse_due(kind: str, due: datetime | None) -> datetime | None:
    return due if kind == "scheduled" else None


__all__ = ["ContentService", "ContentView", "Decision", "effective_due", "timedelta"]
