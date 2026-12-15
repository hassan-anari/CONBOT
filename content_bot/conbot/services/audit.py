from __future__ import annotations

import json

from sqlalchemy.orm import Session

from conbot.models import AuditLog


def audit(session: Session, actor_telegram_id: int | None, action: str, entity_type: str,
          entity_id: object | None = None, **details: object) -> None:
    """Append an internal audit row inside the caller's transaction."""
    session.add(AuditLog(actor_telegram_id=actor_telegram_id, action=action, entity_type=entity_type,
                         entity_id=None if entity_id is None else str(entity_id),
                         details_json=json.dumps(details, ensure_ascii=False, default=str, sort_keys=True)))
