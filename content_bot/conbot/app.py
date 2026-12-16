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
        from conbot.sender_client import SenderClient
        from conbot.services.admins import AdminService
        from conbot.services.destinations import DestinationService

        db = db or Database(settings.database_url)
        if sender is None:
            sender = SenderClient(settings.sender_api_url, settings.sender_api_key,
                                  timeout=settings.sender_timeout_seconds)
        app = cls(settings=settings, db=db, resolver=ActorResolver(settings, db), sender=sender)
        app.services["admins"] = AdminService(db, settings.main_admin_ids)
        app.services["destinations"] = DestinationService(db)
        from conbot.services.builder import BuilderService
        from conbot.services.packs import PackService
        from conbot.services.ui_pack import UiPackService

        app.services["packs"] = PackService(db)
        app.services["builder"] = BuilderService(db, app.services["packs"], settings.premium_pack_owner_id)
        app.services["ui_pack"] = UiPackService(db, app.theme, settings.default_ui_pack_link)
        from conbot.services.content import ContentService

        app.services["content"] = ContentService(db, app.services["admins"], app.services["packs"])
        from conbot.services.handoff import HandoffWorker
        from conbot.services.jobs import JobsQuery

        app.services["handoff"] = HandoffWorker(db, sender, settings.media_path, content_service=app.services["content"],
                                                poll_seconds=settings.outbox_poll_seconds,
                                                reconcile_seconds=settings.reconcile_poll_seconds)
        app.services["jobs"] = JobsQuery(db, app.services["content"])
        from conbot.services.albums import AlbumService

        app.services["albums"] = AlbumService(app)
        app.services["worker_factories"] = [_handoff_loop, _album_loop]
        return app

    @property
    def admins(self):
        return self.services["admins"]

    @property
    def destinations(self):
        return self.services["destinations"]

    @property
    def packs(self):
        return self.services["packs"]

    @property
    def builder(self):
        return self.services["builder"]

    @property
    def handoff(self):
        return self.services["handoff"]

    @property
    def jobs(self):
        return self.services["jobs"]

    @property
    def content(self):
        return self.services["content"]

    @property
    def albums(self):
        return self.services["albums"]

    @property
    def ui_pack(self):
        return self.services["ui_pack"]


async def _handoff_loop(app: "AppContext", bot, stop) -> None:
    from conbot.integration import deliver_notices

    async def notices(worker) -> None:
        await deliver_notices(app, bot, worker)

    await app.handoff.run(stop, on_notices=notices)


async def _album_loop(app: "AppContext", bot, stop) -> None:
    """Recover interrupted album collections/downloads and assemble due albums (restart-safe)."""
    import asyncio
    import logging

    while not stop.is_set():
        try:
            await app.albums.sweep(bot)
        except Exception:
            logging.getLogger("conbot.albums").exception("album sweep failed")
        try:
            await asyncio.wait_for(stop.wait(), max(0.5, app.settings.album_quiet_seconds / 2))
        except asyncio.TimeoutError:
            pass
