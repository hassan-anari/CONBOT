"""Durable album (media group) assembly.

SQLite is the source of truth: every component is persisted (deduplicated by a unique constraint on
collection + Telegram message id) BEFORE Redis is touched, together with its extracted metadata, order
(Telegram message id), download state and durable media reference. Media bytes live on CONBOT's own
filesystem, never in Redis.

Redis coordinates only: a per-album lock with an owner token and a lease (PX), and a debounce marker
refreshed by every component. Losing Redis (restart, eviction, key expiry) only delays assembly: the
quiet period is re-derived from ``last_received_at`` and every decision is re-checked in SQLite with a
generation compare-and-set, so an expired lock or two concurrent handlers can never replace a draft with
a partial payload or regress it to an older generation.

Debounce does NOT guarantee completeness (Telegram gives no "album complete" signal). Components that
arrive after a draft was built extend the UNSUBMITTED draft as a NEW revision (every older preview or
confirmation becomes stale); components that arrive after submission are recorded and reported to the
author explicitly; nothing is dropped silently.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import secrets
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from conbot.db import utcnow
from conbot.errors import DomainError, StaleAction
from conbot.media_transport import download_media as _download_media
from conbot.models import (
    ALB_COLLECTING,
    ALB_FAILED,
    ALB_SUBMITTED,
    R_DRAFT,
    AlbumCollection,
    AlbumComponent,
    Content,
    ContentRevision,
)
from conbot.services.audit import audit

LOGGER = logging.getLogger("conbot.albums")
MAX_DOWNLOAD_ATTEMPTS = 3
RELEASE_LOCK = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"


async def download_media(bot, media, media_root, settings):  # indirection: patched by slow-download tests
    return await _download_media(bot, media, media_root, settings)


class AlbumService:
    def __init__(self, app) -> None:
        self.app = app
        self.db = app.db
        self._downloading: set[int] = set()
        self._local_locks: dict[int, asyncio.Lock] = {}

    # ---- configuration / redis ---------------------------------------------------------------
    @property
    def quiet(self) -> float:
        return float(self.app.services.get("album_wait_seconds", self.app.settings.album_quiet_seconds))

    @property
    def redis(self):
        return self.app.services.get("redis")

    def _key(self, collection_id: int, kind: str) -> str:
        return f"conbot:album:{collection_id}:{kind}"

    async def _redis_call(self, coro_factory, default=None):
        redis = self.redis
        if redis is None:
            return default
        try:
            return await coro_factory(redis)
        except Exception as exc:  # Redis outage never loses data: SQLite decides
            LOGGER.warning("album redis operation failed (%s); falling back to SQLite", type(exc).__name__)
            return default

    async def _acquire(self, collection_id: int) -> str | None | bool:
        owner = secrets.token_urlsafe(12)
        ttl = int(self.app.settings.album_lock_ttl_seconds * 1000)
        got = await self._redis_call(lambda r: r.set(self._key(collection_id, "lock"), owner, nx=True, px=ttl),
                                     default="unavailable")
        if got == "unavailable":
            return "local"
        return owner if got else None

    async def _release(self, collection_id: int, owner: str) -> None:
        if owner != "local":
            await self._redis_call(lambda r: r.eval(RELEASE_LOCK, 1, self._key(collection_id, "lock"), owner))

    # ---- recording -----------------------------------------------------------------------------
    def find(self, chat_id: int, media_group_id: str) -> int | None:
        with self.db.tx() as s:
            return s.scalar(select(AlbumCollection.id).where(AlbumCollection.chat_id == chat_id,
                                                             AlbumCollection.media_group_id == media_group_id))

    async def record(self, message, actor, target_content_id: int | None) -> tuple[int, int | None]:
        """Persist one component durably. Returns (collection_id, component_id or None if duplicate)."""
        from conbot.payload import media_item

        item = media_item(message)  # explicit DomainError for unsupported parts (nothing recorded)
        chat_id, group = message.chat.id, str(message.media_group_id)
        now = utcnow()
        for _ in range(2):
            try:
                with self.db.tx() as s:
                    coll = s.scalar(select(AlbumCollection).where(AlbumCollection.chat_id == chat_id,
                                                                  AlbumCollection.media_group_id == group))
                    if coll is None:
                        coll = AlbumCollection(chat_id=chat_id, media_group_id=group, author_id=actor.content_admin_id,
                                               author_telegram_id=actor.telegram_user_id,
                                               target_content_id=target_content_id, state=ALB_COLLECTING,
                                               generation=0, built_generation=0, last_received_at=now)
                        s.add(coll)
                        s.flush()
                    exists = s.scalar(select(AlbumComponent.id).where(AlbumComponent.collection_id == coll.id,
                                                                      AlbumComponent.message_id == message.message_id))
                    if exists is not None:
                        return coll.id, None  # duplicate update: idempotent
                    comp = AlbumComponent(collection_id=coll.id, message_id=message.message_id,
                                          item_json=json.dumps(item, ensure_ascii=False), download_state="pending",
                                          late=coll.state == ALB_SUBMITTED, received_at=now)
                    s.add(comp)
                    coll.generation += 1
                    coll.last_received_at, coll.updated_at = now, now
                    s.flush()
                    collection_id, component_id = coll.id, comp.id
                break
            except IntegrityError:
                continue  # concurrent first component / duplicate: re-read
        else:
            return self.find(chat_id, group), None
        quiet_ms = max(1, int(self.quiet * 1000))
        await self._redis_call(lambda r: r.set(self._key(collection_id, "debounce"), str(now.timestamp()),
                                               px=quiet_ms))
        return collection_id, component_id

    async def download_component(self, bot, component_id: int) -> None:
        if component_id in self._downloading:
            return
        self._downloading.add(component_id)
        try:
            with self.db.tx() as s:
                comp = s.get(AlbumComponent, component_id)
                if comp is None or comp.download_state != "pending":
                    return
                comp.download_attempts += 1
                media = json.loads(comp.item_json)["media"]
            try:
                result = await download_media(bot, media, self.app.settings.media_path, self.app.settings)
                state, code = "done", None
            except DomainError as exc:
                result, code = {}, exc.code
                state = "failed" if exc.code != "media_download_failed" else "pending"
            with self.db.tx() as s:
                comp = s.get(AlbumComponent, component_id)
                if state == "pending" and comp.download_attempts >= MAX_DOWNLOAD_ATTEMPTS:
                    state = "failed"
                comp.download_state = state
                if result:
                    comp.local_name, comp.sha256, comp.size = result["local_name"], result["sha256"], result["size"]
                if state == "failed":
                    coll = s.get(AlbumCollection, comp.collection_id)
                    coll.error = code
        finally:
            self._downloading.discard(component_id)

    # ---- processing ----------------------------------------------------------------------------
    async def flush_due(self, bot, *, force: bool = False) -> None:
        with self.db.tx() as s:
            recent = utcnow() - timedelta(days=1)
            ids = list(s.scalars(select(AlbumCollection.id).where(
                AlbumCollection.state.in_((ALB_COLLECTING, ALB_SUBMITTED)), AlbumCollection.last_received_at >= recent)
                .order_by(AlbumCollection.id)))
        for collection_id in ids:
            await self.process(bot, collection_id, force=force)

    async def sweep(self, bot) -> None:
        """Restart/interruption recovery: retry interrupted downloads, then assemble due collections."""
        with self.db.tx() as s:
            pending = list(s.scalars(select(AlbumComponent.id).join(
                AlbumCollection, AlbumCollection.id == AlbumComponent.collection_id).where(
                AlbumCollection.state.in_((ALB_COLLECTING, ALB_SUBMITTED)),
                AlbumComponent.download_state == "pending")))
        for component_id in pending:
            await self.download_component(bot, component_id)
        await self.flush_due(bot)

    async def process(self, bot, collection_id: int, *, force: bool = False) -> None:
        if not force:
            debounced = await self._redis_call(lambda r: r.exists(self._key(collection_id, "debounce")), default=0)
            if debounced:
                return
        owner = await self._acquire(collection_id)
        if owner is None:
            return  # another handler holds the album lock; it (or the sweeper) will finish
        lock = self._local_locks.setdefault(collection_id, asyncio.Lock())
        try:
            async with lock:
                outcome = self._assemble(collection_id, force)
            if outcome is not None:
                await self._notify(bot, outcome)
        finally:
            await self._release(collection_id, owner)

    def _assemble(self, collection_id: int, force: bool) -> dict | None:
        """One SQLite transaction: generation CAS + draft creation/regeneration. No network."""
        from conbot.payload import album_payload

        now = utcnow()
        with self.db.tx() as s:
            coll = s.get(AlbumCollection, collection_id)
            if coll is None or coll.state == ALB_FAILED:
                return None
            if not force and now - coll.last_received_at < timedelta(seconds=self.quiet):
                return None
            comps = s.scalars(select(AlbumComponent).where(AlbumComponent.collection_id == coll.id)
                              .order_by(AlbumComponent.message_id)).all()
            late = [c for c in comps if c.late and not c.late_notified]
            if coll.state == ALB_SUBMITTED:
                for c in late:
                    c.late_notified = True
                return {"kind": "late", "author": coll.author_telegram_id, "count": len(late),
                        "content_id": coll.content_id} if late else None
            if any(c.download_state == "pending" for c in comps):
                return None  # still downloading (or retried by the sweeper)
            generation = coll.generation
            if coll.built_generation >= generation:
                return None
            failed = [c for c in comps if c.download_state == "failed"]
            if failed:
                coll.state, coll.updated_at = ALB_FAILED, now
                audit(s, coll.author_telegram_id, "album.failed", "album", coll.id, code=coll.error)
                return {"kind": "failed", "author": coll.author_telegram_id, "code": coll.error or "media_download_failed"}
            items = []
            for c in comps:
                item = json.loads(c.item_json)
                item["media"].update({"local_name": c.local_name, "sha256": c.sha256, "size": c.size})
                items.append(item)
            message_ids = [c.message_id for c in comps]
            try:
                payload = album_payload(items)
            except DomainError as exc:
                coll.state, coll.error, coll.updated_at = ALB_FAILED, exc.code, now
                return {"kind": "failed", "author": coll.author_telegram_id, "code": exc.code}
            content_svc = self.app.content
            regenerated = coll.content_id is not None
            try:
                if coll.content_id is None and coll.target_content_id:
                    revision_id = content_svc.replace_draft_payload_in(s, coll.author_id, coll.target_content_id,
                                                                       payload, coll.chat_id, message_ids)
                    content_id = coll.target_content_id
                elif coll.content_id is None:
                    content_id, revision_id = content_svc.create_draft_in(s, coll.author_id, payload, coll.chat_id,
                                                                          message_ids)
                else:
                    content_id = coll.content_id
                    current = s.get(Content, content_id)
                    rev = s.get(ContentRevision, current.current_revision_id) if current else None
                    if rev is None or rev.id != coll.revision_id or rev.status != R_DRAFT:
                        raise StaleAction()
                    revision_id = content_svc.replace_draft_payload_in(s, coll.author_id, content_id, payload,
                                                                       coll.chat_id, message_ids, new_revision=True)
            except StaleAction:
                # The draft built from this album was already submitted (or moved on): later parts are late.
                coll.state, coll.updated_at = ALB_SUBMITTED, now
                included = set()
                if coll.revision_id:
                    rev = s.get(ContentRevision, coll.revision_id)
                    included = set(json.loads(rev.source_message_ids_json or "[]")) if rev else set()
                late = [c for c in comps if c.message_id not in included and not c.late_notified]
                for c in late:
                    c.late, c.late_notified = True, True
                audit(s, coll.author_telegram_id, "album.late_components", "album", coll.id, count=len(late))
                return {"kind": "late", "author": coll.author_telegram_id, "count": len(late),
                        "content_id": coll.content_id} if late else None
            except DomainError as exc:
                coll.state, coll.error, coll.updated_at = ALB_FAILED, exc.code, now
                return {"kind": "failed", "author": coll.author_telegram_id, "code": exc.code}
            coll.content_id, coll.revision_id, coll.built_generation = content_id, revision_id, generation
            coll.updated_at = now
            audit(s, coll.author_telegram_id, "album.built", "album", coll.id, content=content_id,
                  revision=revision_id, items=len(items), generation=generation)
            return {"kind": "built", "author": coll.author_telegram_id, "chat_id": coll.chat_id,
                    "target": coll.target_content_id,
                    "content_id": content_id, "revision_id": revision_id, "count": len(items),
                    "regenerated": regenerated}

    async def _notify(self, bot, outcome: dict) -> None:
        from aiogram.exceptions import TelegramAPIError

        from conbot.bot import texts
        from conbot.formatting import fa

        author = outcome["author"]
        try:
            if outcome["kind"] == "failed":
                await bot.send_message(author, texts.ERRORS.get(outcome["code"], texts.ALBUM_FAILED))
                return
            if outcome["kind"] == "late":
                await bot.send_message(author, texts.ALBUM_LATE.format(count=fa(outcome["count"])))
                return
            adopted = await self._set_fsm(bot, outcome)
            if adopted is False:
                # The author left this workflow meanwhile: the draft built from the album is abandoned
                # (never submitted) and no stale pack choice is offered.
                with contextlib.suppress(Exception):
                    self.app.content.abandon_by_telegram(author, outcome["content_id"])
                return
            notice = texts.ALBUM_UPDATED if outcome["regenerated"] else texts.ALBUM_RECEIVED
            await bot.send_message(author, notice.format(count=fa(outcome["count"])))
            from conbot.bot.handlers.content import pack_choice_view

            body, keyboard = pack_choice_view(self.app, outcome["content_id"], outcome["revision_id"])
            await bot.send_message(author, body, reply_markup=keyboard)
        except TelegramAPIError:
            LOGGER.warning("album notice delivery failed")

    def abandon_collecting(self, author_telegram_id: int) -> int:
        """/start, /cancel, menu navigation: albums of this author still being collected or awaiting a pack
        choice are closed, so delayed components can never reopen a workflow the author left."""
        now = utcnow()
        with self.db.tx() as s:
            rows = s.scalars(select(AlbumCollection).where(AlbumCollection.author_telegram_id == author_telegram_id,
                                                           AlbumCollection.state == ALB_COLLECTING)).all()
            for coll in rows:
                coll.state, coll.error, coll.updated_at = ALB_FAILED, "abandoned", now
            return len(rows)

    async def _set_fsm(self, bot, outcome: dict) -> bool | None:
        storage = self.app.services.get("fsm_storage")
        if storage is None:
            return None
        from aiogram.fsm.context import FSMContext
        from aiogram.fsm.storage.base import StorageKey

        from conbot.bot.states import Compose

        ctx = FSMContext(storage, StorageKey(bot_id=bot.id, chat_id=outcome["chat_id"], user_id=outcome["author"]))
        data = await ctx.get_data()
        state = await ctx.get_state()
        # Adopt the built album only into the workflow that is still collecting it: the author is waiting for
        # content and either has no draft yet or this album's draft. Any other state (home after /start or
        # /cancel, another workflow, a newer draft) is never overwritten by a delayed album (S01/S02).
        current = data.get("content_id")
        if state == Compose.waiting_content.state and (current is None or int(current) == outcome["content_id"]
                                                       or int(current) == (outcome.get("target") or -1)):
            await ctx.set_state(Compose.choosing_pack)
            await ctx.update_data(content_id=outcome["content_id"], revision_id=outcome["revision_id"])
            return True
        if state in (Compose.choosing_pack.state, Compose.previewing.state) and current is not None \
                and int(current) == outcome["content_id"]:
            await ctx.update_data(revision_id=outcome["revision_id"])  # regenerated draft of this workflow
            await ctx.set_state(Compose.choosing_pack)
            return True
        return False
