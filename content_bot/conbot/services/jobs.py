"""Main Admin read models: current jobs (review, scheduled, in delivery) and read-only history."""
from __future__ import annotations

from sqlalchemy import exists, func, or_, select

from conbot.database import Database
from conbot.models import (
    C_APPROVED,
    C_AWAITING_NEW_TIME,
    C_CANCELLED,
    C_PENDING_REVIEW,
    C_REVISION_REQUIRED,
    H_ACCEPTED,
    H_PENDING,
    H_RECONCILE,
    Content,
    Handoff,
)
from conbot.pagination import PAGE_SIZE, Page, clamp_page

CURRENT_STATUSES = (C_PENDING_REVIEW, C_REVISION_REQUIRED, C_AWAITING_NEW_TIME)


class JobsQuery:
    def __init__(self, db: Database, content_service) -> None:
        self.db = db
        self.content = content_service

    def _open_handoff(self):
        return exists().where(Handoff.content_id == Content.id, Handoff.finalized.is_(False),
                              Handoff.state.in_((H_PENDING, H_ACCEPTED, H_RECONCILE)))

    def _page(self, where, page: int) -> Page:
        page = clamp_page(page)
        with self.db.tx() as s:
            total = s.scalar(select(func.count()).select_from(Content).where(where)) or 0
            ids = list(s.scalars(select(Content.id).where(where).order_by(Content.id.desc())
                                 .offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE)))
        return Page(tuple(self.content.get(i) for i in ids), page, total)

    def current(self, page: int) -> Page:
        where = or_(Content.status.in_(CURRENT_STATUSES),
                    (Content.status.in_((C_APPROVED, C_CANCELLED))) & self._open_handoff())
        return self._page(where, page)

    def history(self, page: int) -> Page:
        where = Content.status.in_((C_APPROVED, C_CANCELLED)) & ~self._open_handoff()
        return self._page(where, page)

    def cancellable(self, content_id: int) -> bool:
        with self.db.tx() as s:
            content = s.get(Content, content_id)
            if content is None:
                return False
            if content.status in CURRENT_STATUSES:
                return True
            if content.status == C_APPROVED:
                return bool(s.scalar(select(self._open_handoff().where(Handoff.content_id == content_id))))
            return False
