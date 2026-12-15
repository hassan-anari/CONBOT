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
