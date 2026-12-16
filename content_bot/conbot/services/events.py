"""In-process domain hooks fired inside the caller's transaction (no network calls allowed)."""
from __future__ import annotations

from typing import Callable

from sqlalchemy.orm import Session

# listener(session, destination_id, content_admin_id_or_None, actor_telegram_id)
_target_revoked: list[Callable[[Session, int, int | None, int], None]] = []


def on_target_revoked(listener: Callable[[Session, int, int | None, int], None]) -> None:
    if listener not in _target_revoked:
        _target_revoked.append(listener)


def target_revoked(session: Session, destination_id: int, content_admin_id: int | None, actor: int) -> None:
    """A destination was deactivated/archived (content_admin_id None) or an assignment was removed."""
    for listener in list(_target_revoked):
        listener(session, destination_id, content_admin_id, actor)


# listener(session, content, revision): approved/bypassed content is ready for durable handoff.
_content_approved: list[Callable] = []
# listener(session, content, actor_telegram_id): silent Main Admin cancellation.
_content_cancelled: list[Callable] = []


def on_content_approved(listener: Callable) -> None:
    if listener not in _content_approved:
        _content_approved.append(listener)


def on_content_cancelled(listener: Callable) -> None:
    if listener not in _content_cancelled:
        _content_cancelled.append(listener)


def content_approved(session: Session, content, revision) -> None:
    for listener in list(_content_approved):
        listener(session, content, revision)


def content_cancelled(session: Session, content, actor: int) -> None:
    for listener in list(_content_cancelled):
        listener(session, content, actor)


# listener(session, content_admin_id, new_status, actor_telegram_id): a content admin was deactivated or
# archived. Every unsent publication of that admin is cancelled durably in the same transaction.
_author_revoked: list[Callable] = []


def on_author_revoked(listener: Callable) -> None:
    if listener not in _author_revoked:
        _author_revoked.append(listener)


def author_revoked(session: Session, content_admin_id: int, new_status: str, actor: int) -> None:
    for listener in list(_author_revoked):
        listener(session, content_admin_id, new_status, actor)
