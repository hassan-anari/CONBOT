"""Custom pack builder: source packs are given directly as Telegram links (registered library packs may
also be used), individual emoji are selected, duplicate Unicode mappings are resolved explicitly, then a
REAL Telegram custom emoji set is created via the Bot API under the configured Premium owner, verified and
registered. Only the resulting pack is registered; source packs never are. Safe to retry."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import InputSticker
from sqlalchemy import func, select

from conbot.database import Database
from conbot.db import utcnow
from conbot.emoji import normalize
from conbot.errors import DomainError, NotFound
from conbot.models import PACK_ACTIVE, EmojiPack, PackBuild, PackBuildEntry, PackEmoji
from conbot.services.audit import audit
from conbot.services.packs import (
    PackService,
    classify,
    fetch_custom_emoji_set,
    parse_pack_link,
    sticker_format,
)

MAX_SET_SIZE = 200          # Telegram limit for custom emoji sets
INITIAL_BATCH = 50          # createNewStickerSet accepts at most 50 stickers
BUILDER_PAGE = 20          # selectable emoji per page (4 rows of 5 buttons)
_SHORT = re.compile(r"^[A-Za-z](?!.*__)[A-Za-z0-9_]*$")


MAX_SOURCES = 20             # source packs per build (each holds at most 200 custom emoji)
KIND_UNSET = "unset"


@dataclass
class BuildState:
    id: int
    kind: str
    status: str
    sources: list[tuple[str, str, int]]   # (short name, title, entries)
    selected: list[int]
    resolutions: dict[str, int]
    title: str | None
    short_name: str | None
    result_pack_id: int | None
    last_error: str | None
    added_count: int
    created_set: bool


@dataclass
class AddReport:
    added: list[tuple[str, int]]          # (short name, emoji count)
    errors: list[tuple[str, str]]         # (raw link, error code)


def _sources(s, build_id: int) -> list[tuple[str, str, int]]:
    rows = s.execute(select(PackBuildEntry.source_name, PackBuildEntry.source_title, func.count(PackBuildEntry.id),
                            func.min(PackBuildEntry.id))
                     .where(PackBuildEntry.build_id == build_id)
                     .group_by(PackBuildEntry.source_name, PackBuildEntry.source_title)).all()
    return [(n, t, c) for n, t, c, _first in sorted(rows, key=lambda r: r[3])]


def _state(row: PackBuild, s) -> BuildState:
    return BuildState(row.id, row.kind, row.status, _sources(s, row.id), json.loads(row.selected_json),
                      json.loads(row.resolutions_json), row.title, row.short_name, row.result_pack_id, row.last_error,
                      row.added_count, row.created_set)


def split_links(raw: str) -> list[str]:
    """Several links per message: one per line, or separated by spaces/commas."""
    return [part for part in re.split(r"[\s,،]+", raw or "") if part]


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
    """Builder workflow. Sources are given as Telegram links (or picked from the library); their emoji are
    copied into builder-scoped ``PackBuildEntry`` rows that are deleted on completion or abandonment. Only
    the resulting pack is ever registered in the library."""

    def __init__(self, db: Database, packs: PackService, owner_id: int) -> None:
        self.db = db
        self.packs = packs
        self.owner_id = owner_id

    def _row(self, s, build_id: int, actor: int) -> PackBuild:
        row = s.get(PackBuild, build_id)
        if row is None or row.actor_telegram_id != actor:
            raise NotFound("build")
        return row

    @staticmethod
    def _editable(row: PackBuild) -> None:
        if row.status != "draft":
            raise DomainError("build_locked")

    def start(self, actor: int, kind: str = KIND_UNSET) -> BuildState:
        if kind not in ("adaptive", "non_adaptive", KIND_UNSET):
            raise DomainError("invalid_kind")
        self.abandon_unstarted(actor)  # one open builder workflow per Main Admin
        with self.db.tx() as s:
            row = PackBuild(actor_telegram_id=actor, kind=kind)
            s.add(row)
            s.flush()
            return _state(row, s)

    def get(self, actor: int, build_id: int) -> BuildState:
        with self.db.tx() as s:
            return _state(self._row(s, build_id, actor), s)

    # ---- sources -----------------------------------------------------------------------------
    def _add_stickers(self, s, row: PackBuild, name: str, title: str, kind: str, stickers) -> int:
        if row.kind == KIND_UNSET:
            row.kind = kind
        elif kind != row.kind:
            raise DomainError("mixed_kinds")  # Adaptive and Non-Adaptive are never mixed
        if len(_sources(s, row.id)) >= MAX_SOURCES:
            raise DomainError("too_many_sources")
        for position, st in enumerate(stickers):
            s.add(PackBuildEntry(build_id=row.id, source_name=name, source_title=(title or name)[:128],
                                 position=position, custom_emoji_id=str(st["custom_emoji_id"]),
                                 emoji=(st["emoji"] or "")[:32], file_id=st["file_id"], sticker_format=st["format"]))
        row.updated_at = utcnow()
        return len(stickers)

    def _has_source(self, s, build_id: int, name: str) -> bool:
        return s.scalar(select(PackBuildEntry.id).where(PackBuildEntry.build_id == build_id,
                                                        func.lower(PackBuildEntry.source_name) == name.lower())
                        .limit(1)) is not None

    async def add_links(self, bot: Bot, actor: int, build_id: int, raw: str) -> AddReport:
        """Validate and ingest one or more source links. Network calls happen outside DB transactions."""
        report = AddReport([], [])
        links = split_links(raw)
        if not links:
            report.errors.append(("", "invalid_pack_link"))
            return report
        seen: set[str] = set()
        for link in links:
            try:
                name = parse_pack_link(link)
            except DomainError as exc:
                report.errors.append((link, exc.code))
                continue
            if name.lower() in seen:
                report.errors.append((link, "duplicate_source"))
                continue
            seen.add(name.lower())
            with self.db.tx() as s:
                row = self._row(s, build_id, actor)
                self._editable(row)
                if self._has_source(s, build_id, name):
                    report.errors.append((link, "duplicate_source"))
                    continue
            try:
                sticker_set = await fetch_custom_emoji_set(bot, name)
                kind = classify(sticker_set)
            except DomainError as exc:
                report.errors.append((link, exc.code))
                continue
            stickers = [{"custom_emoji_id": st.custom_emoji_id, "emoji": st.emoji, "file_id": st.file_id,
                         "format": sticker_format(st)} for st in sticker_set.stickers]
            try:
                with self.db.tx() as s:
                    row = self._row(s, build_id, actor)
                    self._editable(row)
                    if self._has_source(s, build_id, sticker_set.name):
                        report.errors.append((link, "duplicate_source"))
                        continue
                    count = self._add_stickers(s, row, sticker_set.name, sticker_set.title, kind, stickers)
            except DomainError as exc:
                report.errors.append((link, exc.code))
                continue
            report.added.append((sticker_set.name, count))
        return report

    def add_library_pack(self, actor: int, build_id: int, pack_id: int) -> BuildState:
        """A registered library pack may still be used as a source (copied into builder entries)."""
        with self.db.tx() as s:
            row = self._row(s, build_id, actor)
            self._editable(row)
            pack = s.get(EmojiPack, pack_id)
            if pack is None or pack.status != PACK_ACTIVE:
                raise NotFound("pack")
            if self._has_source(s, build_id, pack.short_name):
                raise DomainError("duplicate_source")
            emojis = s.scalars(select(PackEmoji).where(PackEmoji.pack_id == pack_id)
                               .order_by(PackEmoji.position)).all()
            stickers = [{"custom_emoji_id": e.custom_emoji_id, "emoji": e.emoji, "file_id": e.file_id,
                         "format": e.sticker_format} for e in emojis]
            self._add_stickers(s, row, pack.short_name, pack.title, pack.kind, stickers)
            return _state(row, s)

    def remove_source(self, actor: int, build_id: int, name: str) -> BuildState:
        with self.db.tx() as s:
            row = self._row(s, build_id, actor)
            self._editable(row)
            ids = set(s.scalars(select(PackBuildEntry.id).where(PackBuildEntry.build_id == build_id,
                                                                PackBuildEntry.source_name == name)).all())
            s.query(PackBuildEntry).filter(PackBuildEntry.id.in_(ids)).delete(synchronize_session=False)
            row.selected_json = json.dumps([i for i in json.loads(row.selected_json) if i not in ids])
            row.resolutions_json = json.dumps({k: v for k, v in json.loads(row.resolutions_json).items()
                                               if v not in ids}, ensure_ascii=False)
            if not _sources(s, build_id):
                row.kind = KIND_UNSET
            row.updated_at = utcnow()
            return _state(row, s)

    # ---- selection ---------------------------------------------------------------------------
    def candidates(self, actor: int, build_id: int, page: int) -> tuple[list[PackBuildEntry], int]:
        with self.db.tx() as s:
            self._row(s, build_id, actor)
            items = s.scalars(select(PackBuildEntry).where(PackBuildEntry.build_id == build_id)
                              .order_by(PackBuildEntry.id)).all()
            pages = max(1, (len(items) + BUILDER_PAGE - 1) // BUILDER_PAGE)
            page = min(max(1, page), pages)
            chunk = items[(page - 1) * BUILDER_PAGE: page * BUILDER_PAGE]
            for item in chunk:
                s.expunge(item)
            return chunk, pages

    def toggle_emoji(self, actor: int, build_id: int, entry_id: int) -> BuildState:
        with self.db.tx() as s:
            row = self._row(s, build_id, actor)
            self._editable(row)
            entry = s.get(PackBuildEntry, entry_id)
            if entry is None or entry.build_id != build_id:
                raise NotFound("emoji")
            selected = json.loads(row.selected_json)
            if entry_id in selected:
                selected.remove(entry_id)
            else:
                if len(selected) >= MAX_SET_SIZE:
                    raise DomainError("too_many")
                chosen = {e.custom_emoji_id for e in (s.get(PackBuildEntry, i) for i in selected) if e is not None}
                if entry.custom_emoji_id in chosen:
                    raise DomainError("duplicate_emoji")  # the same custom emoji from two sources
                selected.append(entry_id)
            row.selected_json = json.dumps(selected)
            resolutions = {k: v for k, v in json.loads(row.resolutions_json).items() if v in selected}
            row.resolutions_json = json.dumps(resolutions, ensure_ascii=False)
            row.updated_at = utcnow()
            return _state(row, s)

    def conflicts(self, actor: int, build_id: int) -> dict[str, list[tuple[int, str]]]:
        """Unicode emoji with more than one selected custom emoji: {unicode: [(entry id, custom_id)]}."""
        with self.db.tx() as s:
            row = self._row(s, build_id, actor)
            groups: dict[str, list[tuple[int, str]]] = {}
            for e in self._ordered_selection(s, row):
                groups.setdefault(normalize(e.emoji), []).append((e.id, e.custom_emoji_id))
            return {k: v for k, v in groups.items() if len(v) > 1}

    def unresolved(self, actor: int, build_id: int) -> dict[str, list[tuple[int, str]]]:
        state = self.get(actor, build_id)
        return {k: v for k, v in self.conflicts(actor, build_id).items()
                if state.resolutions.get(k) not in {i for i, _ in v}}

    def resolve(self, actor: int, build_id: int, entry_id: int) -> BuildState:
        with self.db.tx() as s:
            row = self._row(s, build_id, actor)
            e = s.get(PackBuildEntry, entry_id)
            if e is None or e.build_id != build_id or entry_id not in json.loads(row.selected_json):
                raise NotFound("emoji")
            resolutions = json.loads(row.resolutions_json)
            resolutions[normalize(e.emoji)] = entry_id
            row.resolutions_json = json.dumps(resolutions, ensure_ascii=False)
            row.updated_at = utcnow()
            return _state(row, s)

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
            return _state(row, s)

    def abandon(self, actor: int, build_id: int) -> None:
        with self.db.tx() as s:
            row = self._row(s, build_id, actor)
            if row.status in ("draft", "failed") and not row.created_set:
                row.status, row.updated_at = "abandoned", utcnow()
                self._cleanup(s, build_id)

    def abandon_unstarted(self, actor: int) -> int:
        """/start, /cancel, menu navigation: drop this Main Admin's open builder drafts that have not created
        anything on Telegram yet (a partially created set stays retryable)."""
        with self.db.tx() as s:
            rows = s.scalars(select(PackBuild).where(PackBuild.actor_telegram_id == actor,
                                                     PackBuild.status.in_(("draft", "failed")),
                                                     PackBuild.created_set.is_(False))).all()
            for row in rows:
                row.status, row.updated_at = "abandoned", utcnow()
                self._cleanup(s, row.id)
            return len(rows)

    @staticmethod
    def _cleanup(s, build_id: int) -> None:
        """Temporary source metadata is scoped to the builder workflow (F04)."""
        s.query(PackBuildEntry).filter(PackBuildEntry.build_id == build_id).delete(synchronize_session=False)

    def _ordered_selection(self, s, row: PackBuild) -> list[PackBuildEntry]:
        return [e for e in (s.get(PackBuildEntry, i) for i in json.loads(row.selected_json))
                if e is not None and e.build_id == row.id]

    async def create(self, bot: Bot, actor: int, build_id: int) -> BuildState:
        """Create/continue the real set; network calls happen outside DB transactions."""
        me = await bot.get_me()
        with self.db.tx() as s:
            row = self._row(s, build_id, actor)
            if row.status in ("created", "abandoned"):
                return _state(row, s)
            selection = self._ordered_selection(s, row)
            if not selection:
                raise DomainError("empty_selection")
            if self.unresolved_rows(s, row):
                raise DomainError("unresolved_conflicts")
            if not row.title or not row.short_name:
                raise DomainError("missing_identity")
            if row.kind not in ("adaptive", "non_adaptive"):
                raise DomainError("mixed_kinds")  # every entry was admitted under the build's single kind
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
            self._cleanup(s, build_id)
            audit(s, actor, "pack.build", "emoji_pack", view.id, build_id=build_id, count=len(stickers))
            return _state(row, s)

    def unresolved_rows(self, s, row: PackBuild) -> dict[str, list[int]]:
        groups: dict[str, list[int]] = {}
        for e in self._ordered_selection(s, row):
            groups.setdefault(normalize(e.emoji), []).append(e.id)
        resolutions = json.loads(row.resolutions_json)
        return {k: v for k, v in groups.items() if len(v) > 1 and resolutions.get(k) not in v}

    @staticmethod
    def _primary_positions(selection: list[PackBuildEntry], resolutions: dict[str, int]) -> dict[str, int]:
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
            return _state(row, s)

    def selected_rows(self, actor: int, build_id: int) -> list[tuple[str, str]]:
        with self.db.tx() as s:
            row = self._row(s, build_id, actor)
            return [(e.emoji, e.custom_emoji_id) for e in self._ordered_selection(s, row)]

    def latest_open(self, actor: int) -> BuildState | None:
        with self.db.tx() as s:
            row = s.scalar(select(PackBuild).where(PackBuild.actor_telegram_id == actor,
                                                   PackBuild.status.in_(("draft", "failed")))
                           .order_by(PackBuild.id.desc()))
            return _state(row, s) if row else None
