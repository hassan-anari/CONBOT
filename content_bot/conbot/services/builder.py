"""Custom pack builder: select emoji from homogeneous source packs, resolve duplicate Unicode
mappings explicitly, then create a REAL Telegram custom emoji set via the Bot API under the
configured Premium owner, verify it and register it automatically. Safe to retry."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import InputSticker
from sqlalchemy import select

from conbot.database import Database
from conbot.db import utcnow
from conbot.emoji import normalize
from conbot.errors import DomainError, NotFound
from conbot.models import PACK_ACTIVE, EmojiPack, PackBuild, PackEmoji
from conbot.services.audit import audit
from conbot.services.packs import PackService, fetch_custom_emoji_set

MAX_SET_SIZE = 200          # Telegram limit for custom emoji sets
INITIAL_BATCH = 50          # createNewStickerSet accepts at most 50 stickers
BUILDER_PAGE = 10
_SHORT = re.compile(r"^[A-Za-z](?!.*__)[A-Za-z0-9_]*$")


@dataclass
class BuildState:
    id: int
    kind: str
    status: str
    sources: list[int]
    selected: list[int]
    resolutions: dict[str, int]
    title: str | None
    short_name: str | None
    result_pack_id: int | None
    last_error: str | None
    added_count: int
    created_set: bool


def _state(row: PackBuild) -> BuildState:
    return BuildState(row.id, row.kind, row.status, json.loads(row.source_pack_ids_json), json.loads(row.selected_json),
                      json.loads(row.resolutions_json), row.title, row.short_name, row.result_pack_id, row.last_error,
                      row.added_count, row.created_set)


def full_set_name(base: str, bot_username: str) -> str:
    return f"{base}_by_{bot_username}"


def validate_short_name(base: str, bot_username: str) -> str:
    base = (base or "").strip()
    name = full_set_name(base, bot_username)
    if not base or not _SHORT.match(base) or len(name) > 64 or base.endswith("_"):
        raise DomainError("invalid_short_name")
    return base


def validate_title(title: str) -> str:
    title = " ".join((title or "").split())
    if not 1 <= len(title) <= 64:
        raise DomainError("invalid_title")
    return title


class BuilderService:
    def __init__(self, db: Database, packs: PackService, owner_id: int) -> None:
        self.db = db
        self.packs = packs
        self.owner_id = owner_id

    def _row(self, s, build_id: int, actor: int) -> PackBuild:
        row = s.get(PackBuild, build_id)
        if row is None or row.actor_telegram_id != actor:
            raise NotFound("build")
        return row

    def start(self, actor: int, kind: str) -> BuildState:
        if kind not in ("adaptive", "non_adaptive"):
            raise DomainError("invalid_kind")
        with self.db.tx() as s:
            row = PackBuild(actor_telegram_id=actor, kind=kind)
            s.add(row)
            s.flush()
            return _state(row)

    def get(self, actor: int, build_id: int) -> BuildState:
        with self.db.tx() as s:
            return _state(self._row(s, build_id, actor))

    def toggle_source(self, actor: int, build_id: int, pack_id: int) -> BuildState:
        with self.db.tx() as s:
            row = self._row(s, build_id, actor)
            if row.status != "draft":
                raise DomainError("build_locked")
            pack = s.get(EmojiPack, pack_id)
            if pack is None or pack.status != PACK_ACTIVE:
                raise NotFound("pack")
            if pack.kind != row.kind:
                raise DomainError("mixed_kinds")  # Adaptive and Non-Adaptive are never mixed
            sources = json.loads(row.source_pack_ids_json)
            if pack_id in sources:
                sources.remove(pack_id)
                selected = [e for e in json.loads(row.selected_json)
                            if s.get(PackEmoji, e) is not None and s.get(PackEmoji, e).pack_id != pack_id]
                row.selected_json = json.dumps(selected)
            else:
                sources.append(pack_id)
            row.source_pack_ids_json = json.dumps(sources)
            row.updated_at = utcnow()
            return _state(row)

    def candidates(self, actor: int, build_id: int, page: int) -> tuple[list[PackEmoji], int]:
        with self.db.tx() as s:
            row = self._row(s, build_id, actor)
            sources = json.loads(row.source_pack_ids_json)
            if not sources:
                return [], 1
            q = (select(PackEmoji).join(EmojiPack, EmojiPack.id == PackEmoji.pack_id)
                 .where(PackEmoji.pack_id.in_(sources), EmojiPack.kind == row.kind)
                 .order_by(PackEmoji.pack_id, PackEmoji.position))
            items = s.scalars(q).all()
            pages = max(1, (len(items) + BUILDER_PAGE - 1) // BUILDER_PAGE)
            page = min(max(1, page), pages)
            chunk = items[(page - 1) * BUILDER_PAGE: page * BUILDER_PAGE]
            for item in chunk:
                s.expunge(item)
            return chunk, pages

    def toggle_emoji(self, actor: int, build_id: int, emoji_id: int) -> BuildState:
        with self.db.tx() as s:
            row = self._row(s, build_id, actor)
            if row.status != "draft":
                raise DomainError("build_locked")
            emoji = s.get(PackEmoji, emoji_id)
            sources = json.loads(row.source_pack_ids_json)
            if emoji is None or emoji.pack_id not in sources:
                raise NotFound("emoji")
            selected = json.loads(row.selected_json)
            if emoji_id in selected:
                selected.remove(emoji_id)
            else:
                if len(selected) >= MAX_SET_SIZE:
                    raise DomainError("too_many")
                selected.append(emoji_id)
            row.selected_json = json.dumps(selected)
            resolutions = {k: v for k, v in json.loads(row.resolutions_json).items() if v in selected}
            row.resolutions_json = json.dumps(resolutions)
            row.updated_at = utcnow()
            return _state(row)

    def conflicts(self, actor: int, build_id: int) -> dict[str, list[tuple[int, str]]]:
        """Unicode emoji with more than one selected custom emoji: {unicode: [(PackEmoji.id, custom_id)]}."""
        with self.db.tx() as s:
            row = self._row(s, build_id, actor)
            groups: dict[str, list[tuple[int, str]]] = {}
            for emoji_id in json.loads(row.selected_json):
                e = s.get(PackEmoji, emoji_id)
                if e is not None:
                    groups.setdefault(normalize(e.emoji), []).append((e.id, e.custom_emoji_id))
            return {k: v for k, v in groups.items() if len(v) > 1}

    def unresolved(self, actor: int, build_id: int) -> dict[str, list[tuple[int, str]]]:
        state = self.get(actor, build_id)
        return {k: v for k, v in self.conflicts(actor, build_id).items()
                if state.resolutions.get(k) not in {i for i, _ in v}}

    def resolve(self, actor: int, build_id: int, emoji_id: int) -> BuildState:
        with self.db.tx() as s:
            row = self._row(s, build_id, actor)
            e = s.get(PackEmoji, emoji_id)
            if e is None or emoji_id not in json.loads(row.selected_json):
                raise NotFound("emoji")
            resolutions = json.loads(row.resolutions_json)
            resolutions[normalize(e.emoji)] = emoji_id
            row.resolutions_json = json.dumps(resolutions, ensure_ascii=False)
            row.updated_at = utcnow()
            return _state(row)

    def set_identity(self, actor: int, build_id: int, *, title: str | None = None, short_name: str | None = None,
                     bot_username: str | None = None) -> BuildState:
        with self.db.tx() as s:
            row = self._row(s, build_id, actor)
            if row.status not in ("draft", "failed") or row.created_set:
                raise DomainError("build_locked")
            if title is not None:
                row.title = validate_title(title)
            if short_name is not None:
                row.short_name = validate_short_name(short_name, bot_username or "")
            row.updated_at = utcnow()
            return _state(row)

    def abandon(self, actor: int, build_id: int) -> None:
        with self.db.tx() as s:
            row = self._row(s, build_id, actor)
            if row.status in ("draft", "failed") and not row.created_set:
                row.status = "abandoned"

    def _ordered_selection(self, s, row: PackBuild) -> list[PackEmoji]:
        return [e for e in (s.get(PackEmoji, i) for i in json.loads(row.selected_json)) if e is not None]

    async def create(self, bot: Bot, actor: int, build_id: int) -> BuildState:
        """Create/continue the real set; network calls happen outside DB transactions."""
        me = await bot.get_me()
        with self.db.tx() as s:
            row = self._row(s, build_id, actor)
            if row.status in ("created", "abandoned"):
                return _state(row)
            selection = self._ordered_selection(s, row)
            if not selection:
                raise DomainError("empty_selection")
            if self.unresolved_rows(s, row):
                raise DomainError("unresolved_conflicts")
            if not row.title or not row.short_name:
                raise DomainError("missing_identity")
            kinds = {s.get(EmojiPack, e.pack_id).kind for e in selection}
            if kinds != {row.kind}:
                raise DomainError("mixed_kinds")
            row.status, row.attempts, row.updated_at = "creating", row.attempts + 1, utcnow()
            name = full_set_name(row.short_name, me.username or "")
            stickers = [InputSticker(sticker=e.file_id, format=e.sticker_format, emoji_list=[e.emoji or "⭐"])
                        for e in selection]
            created_set, added, title, kind = row.created_set, row.added_count, row.title, row.kind
            resolutions = json.loads(row.resolutions_json)
            primary_positions = self._primary_positions(selection, resolutions)
        try:
            existing = await self._existing(bot, name)
            if existing is None and not created_set:
                await bot.create_new_sticker_set(user_id=self.owner_id, name=name, title=title,
                                                 stickers=stickers[:INITIAL_BATCH], sticker_type="custom_emoji",
                                                 needs_repainting=(kind == "adaptive"))
                added = min(INITIAL_BATCH, len(stickers))
            else:
                added = len(existing.stickers) if existing is not None else added
            self._progress(build_id, created=True, added=added)
            while added < len(stickers):
                await bot.add_sticker_to_set(user_id=self.owner_id, name=name, sticker=stickers[added])
                added += 1
                self._progress(build_id, created=True, added=added)
            result = await fetch_custom_emoji_set(bot, name)
        except TelegramAPIError as exc:
            return self._fail(build_id, f"telegram:{type(exc).__name__}")
        except DomainError as exc:
            return self._fail(build_id, exc.code)
        if len(result.stickers) != len(stickers) or [normalize(x.emoji or "") for x in result.stickers] != \
                [normalize(x.emoji_list[0]) for x in stickers]:
            return self._fail(build_id, "verification_mismatch")
        view = self.packs.register(actor, result, origin="built", primaries=primary_positions)
        with self.db.tx() as s:
            row = s.get(PackBuild, build_id)
            row.status, row.result_pack_id, row.last_error, row.updated_at = "created", view.id, None, utcnow()
            audit(s, actor, "pack.build", "emoji_pack", view.id, build_id=build_id, count=len(stickers))
            return _state(row)

    def unresolved_rows(self, s, row: PackBuild) -> dict[str, list[int]]:
        groups: dict[str, list[int]] = {}
        for e in self._ordered_selection(s, row):
            groups.setdefault(normalize(e.emoji), []).append(e.id)
        resolutions = json.loads(row.resolutions_json)
        return {k: v for k, v in groups.items() if len(v) > 1 and resolutions.get(k) not in v}

    @staticmethod
    def _primary_positions(selection: list[PackEmoji], resolutions: dict[str, int]) -> dict[str, int]:
        positions: dict[str, int] = {}
        for index, e in enumerate(selection):
            key = normalize(e.emoji)
            if resolutions.get(key) == e.id or (key not in resolutions and key not in positions):
                positions[key] = index
        return positions

    async def _existing(self, bot: Bot, name: str):
        try:
            return await bot.get_sticker_set(name)
        except TelegramBadRequest:
            return None

    def _progress(self, build_id: int, *, created: bool, added: int) -> None:
        with self.db.tx() as s:
            row = s.get(PackBuild, build_id)
            row.created_set, row.added_count, row.updated_at = created, added, utcnow()

    def _fail(self, build_id: int, code: str) -> BuildState:
        with self.db.tx() as s:
            row = s.get(PackBuild, build_id)
            row.status, row.last_error, row.updated_at = "failed", code[:128], utcnow()
            return _state(row)

    def selected_rows(self, actor: int, build_id: int) -> list[tuple[str, str]]:
        with self.db.tx() as s:
            row = self._row(s, build_id, actor)
            return [(e.emoji, e.custom_emoji_id) for e in self._ordered_selection(s, row)]

    def latest_open(self, actor: int) -> BuildState | None:
        with self.db.tx() as s:
            row = s.scalar(select(PackBuild).where(PackBuild.actor_telegram_id == actor,
                                                   PackBuild.status.in_(("draft", "failed")))
                           .order_by(PackBuild.id.desc()))
            return _state(row) if row else None
