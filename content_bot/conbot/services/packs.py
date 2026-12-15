"""Registry of real Telegram custom emoji packs (validated through the Bot API)."""
from __future__ import annotations

import re
from dataclasses import dataclass

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import StickerSet
from sqlalchemy import func, select, update

from conbot.database import Database
from conbot.db import utcnow
from conbot.emoji import normalize
from conbot.errors import Conflict, DomainError, NotFound
from conbot.models import (
    KIND_ADAPTIVE,
    KIND_NON_ADAPTIVE,
    PACK_ACTIVE,
    PACK_INACTIVE,
    PACK_REMOVED,
    EmojiPack,
    PackEmoji,
)
from conbot.pagination import PAGE_SIZE, Page, clamp_page
from conbot.services.audit import audit

_LINK = re.compile(r"^(?:https?://)?(?:t\.me|telegram\.me)/(?:addemoji|addstickers)/([A-Za-z0-9_]{1,64})/?$")
_NAME = re.compile(r"^[A-Za-z0-9_]{1,64}$")
FILTERS = {"a": (PACK_ACTIVE,), "i": (PACK_INACTIVE,), "r": (PACK_REMOVED,)}


def parse_pack_link(raw: str) -> str:
    value = (raw or "").strip()
    match = _LINK.match(value)
    if match:
        return match.group(1)
    if _NAME.match(value):
        return value
    raise DomainError("invalid_pack_link")


def pack_link(short_name: str) -> str:
    return f"https://t.me/addemoji/{short_name}"


def sticker_format(sticker) -> str:
    if getattr(sticker, "is_video", False):
        return "video"
    if getattr(sticker, "is_animated", False):
        return "animated"
    return "static"


def classify(sticker_set: StickerSet) -> str:
    """Adaptive (needs_repainting) vs Non-Adaptive; a set mixing both is rejected."""
    flags = {bool(getattr(s, "needs_repainting", False)) for s in sticker_set.stickers}
    if len(flags) != 1:
        raise DomainError("mixed_pack")
    return KIND_ADAPTIVE if flags.pop() else KIND_NON_ADAPTIVE


async def fetch_custom_emoji_set(bot: Bot, short_name: str) -> StickerSet:
    try:
        sticker_set = await bot.get_sticker_set(short_name)
    except TelegramAPIError:
        raise DomainError("pack_not_found")
    if sticker_set.sticker_type != "custom_emoji":
        raise DomainError("not_custom_emoji_pack")
    if not sticker_set.stickers or any(not s.custom_emoji_id for s in sticker_set.stickers):
        raise DomainError("pack_empty")
    return sticker_set


@dataclass(frozen=True, slots=True)
class PackView:
    id: int
    short_name: str
    title: str
    label: str
    kind: str
    origin: str
    status: str
    is_default: bool
    emoji_count: int

    @property
    def link(self) -> str:
        return pack_link(self.short_name)


def _view(row: EmojiPack) -> PackView:
    return PackView(row.id, row.short_name, row.title, row.label, row.kind, row.origin, row.status, row.is_default,
                    row.emoji_count)


class PackService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def _store_emojis(self, s, pack_id: int, stickers, primaries: dict[str, int] | None = None) -> int:
        s.query(PackEmoji).filter(PackEmoji.pack_id == pack_id).delete()
        seen: set[str] = set()
        for position, sticker in enumerate(stickers):
            emoji = sticker.emoji or ""
            key = normalize(emoji)
            if primaries is not None:
                primary = primaries.get(key) == position
            else:
                primary = key not in seen  # deterministic: first occurrence wins
            seen.add(key)
            s.add(PackEmoji(pack_id=pack_id, position=position, custom_emoji_id=str(sticker.custom_emoji_id),
                            emoji=emoji[:32], file_id=sticker.file_id, sticker_format=sticker_format(sticker),
                            primary=primary))
        return len(stickers)

    def register(self, actor: int, sticker_set: StickerSet, *, origin: str = "registered",
                 primaries: dict[str, int] | None = None) -> PackView:
        kind = classify(sticker_set)
        with self.db.tx() as s:
            row = s.scalar(select(EmojiPack).where(EmojiPack.short_name == sticker_set.name))
            if row is not None and row.status != PACK_REMOVED:
                raise Conflict("duplicate_pack")
            if row is None:
                row = EmojiPack(short_name=sticker_set.name, title=sticker_set.title[:128], label=sticker_set.title[:64],
                                kind=kind, origin=origin, status=PACK_ACTIVE, registered_by=actor)
                s.add(row)
                s.flush()
            else:
                row.status, row.kind, row.title, row.updated_at = PACK_ACTIVE, kind, sticker_set.title[:128], utcnow()
            row.emoji_count = self._store_emojis(s, row.id, sticker_set.stickers, primaries)
            audit(s, actor, "pack.register", "emoji_pack", row.id, short_name=row.short_name, kind=kind, origin=origin,
                  count=row.emoji_count)
            return _view(row)

    def get(self, pack_id: int) -> PackView:
        with self.db.tx() as s:
            row = s.get(EmojiPack, pack_id)
            if row is None:
                raise NotFound("pack")
            return _view(row)

    def list(self, filter_code: str, page: int, kind: str | None = None) -> Page[PackView]:
        statuses = FILTERS.get(filter_code, FILTERS["a"])
        page = clamp_page(page)
        with self.db.tx() as s:
            where = [EmojiPack.status.in_(statuses)]
            if kind:
                where.append(EmojiPack.kind == kind)
            total = s.scalar(select(func.count()).select_from(EmojiPack).where(*where)) or 0
            rows = s.scalars(select(EmojiPack).where(*where).order_by(EmojiPack.id)
                             .offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE)).all()
            return Page(tuple(_view(r) for r in rows), page, total)

    def rename(self, actor: int, pack_id: int, label: str) -> PackView:
        label = " ".join((label or "").split())
        if not 1 <= len(label) <= 64:
            raise DomainError("invalid_label")
        with self.db.tx() as s:
            row = s.get(EmojiPack, pack_id)
            if row is None or row.status == PACK_REMOVED:
                raise NotFound("pack")
            before, row.label, row.updated_at = row.label, label, utcnow()
            audit(s, actor, "pack.rename", "emoji_pack", row.id, before=before, after=label)
            return _view(row)

    def set_status(self, actor: int, pack_id: int, status: str) -> PackView:
        if status not in (PACK_ACTIVE, PACK_INACTIVE, PACK_REMOVED):
            raise DomainError("invalid_status")
        with self.db.tx() as s:
            row = s.get(EmojiPack, pack_id)
            if row is None or row.status == status or (row.status == PACK_REMOVED and status != PACK_ACTIVE):
                raise DomainError("invalid_transition")
            before, row.status, row.updated_at = row.status, status, utcnow()
            if status != PACK_ACTIVE:
                row.is_default = False
            audit(s, actor, "pack.status", "emoji_pack", row.id, before=before, after=status)
            return _view(row)

    def set_default(self, actor: int, pack_id: int) -> PackView:
        with self.db.tx() as s:
            row = s.get(EmojiPack, pack_id)
            if row is None or row.status != PACK_ACTIVE:
                raise DomainError("invalid_transition")
            s.execute(update(EmojiPack).where(EmojiPack.is_default.is_(True)).values(is_default=False))
            row.is_default = True
            audit(s, actor, "pack.default", "emoji_pack", row.id)
            return _view(row)

    def samples(self, pack_id: int, limit: int = 8, offset: int = 0) -> list[tuple[str, str]]:
        with self.db.tx() as s:
            rows = s.scalars(select(PackEmoji).where(PackEmoji.pack_id == pack_id).order_by(PackEmoji.position)
                             .offset(offset).limit(limit)).all()
            return [(r.emoji, r.custom_emoji_id) for r in rows]

    def mapping(self, pack_id: int) -> dict[str, str]:
        """Unicode -> custom_emoji_id using only the primary (explicitly resolved) entries."""
        with self.db.tx() as s:
            rows = s.scalars(select(PackEmoji).where(PackEmoji.pack_id == pack_id, PackEmoji.primary.is_(True))
                             .order_by(PackEmoji.position)).all()
            return {normalize(r.emoji): r.custom_emoji_id for r in rows if r.emoji}

    def active_for_selection(self) -> list[PackView]:
        with self.db.tx() as s:
            rows = s.scalars(select(EmojiPack).where(EmojiPack.status == PACK_ACTIVE)
                             .order_by(EmojiPack.is_default.desc(), EmojiPack.id)).all()
            return [_view(r) for r in rows]
