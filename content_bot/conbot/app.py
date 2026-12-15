from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from conbot.bot.ui import UiTheme
from conbot.config import Settings
from conbot.database import Database
from conbot.services.access import ActorResolver


@dataclass
class AppContext:
    """Composition root shared by handlers and workers (injected as ``app``)."""

    settings: Settings
    db: Database
    resolver: ActorResolver
    theme: UiTheme = field(default_factory=UiTheme)
    sender: Any = None
    services: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def build(cls, settings: Settings, db: Database | None = None, sender: Any = None) -> "AppContext":
        db = db or Database(settings.database_url)
        return cls(settings=settings, db=db, resolver=ActorResolver(settings, db), sender=sender)
