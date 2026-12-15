"""Bot UI icon pack: deterministic semantic mapping, atomic switch, default fallback, reset.

Independent of content conversion packs and never touches historical content."""
from __future__ import annotations

import json
import logging

from aiogram import Bot
from aiogram.types import StickerSet

from conbot.bot.ui import SEMANTIC_ICONS, UiTheme
from conbot.database import Database
from conbot.db import utcnow
from conbot.emoji import normalize
from conbot.errors import DomainError
from conbot.models import UiPackCache, UiPackSetting
from conbot.services.audit import audit
from conbot.services.packs import fetch_custom_emoji_set, parse_pack_link

LOGGER = logging.getLogger("conbot.ui_pack")


def semantic_mapping(sticker_set: StickerSet) -> dict[str, str]:
    """For each semantic key (fixed order) pick the first sticker (by position) matching the key's
    ordered Unicode candidates. Deterministic for a given set."""
    by_emoji: dict[str, str] = {}
    for sticker in sticker_set.stickers:
        key = normalize(sticker.emoji or "")
        if key and key not in by_emoji and sticker.custom_emoji_id:
            by_emoji[key] = sticker.custom_emoji_id
    mapping: dict[str, str] = {}
    for semantic, candidates in SEMANTIC_ICONS.items():
        for candidate in candidates:
            found = by_emoji.get(normalize(candidate))
            if found:
                mapping[semantic] = found
                break
    return mapping


class UiPackService:
    def __init__(self, db: Database, theme: UiTheme, default_link: str) -> None:
        self.db = db
        self.theme = theme
        self.default_short_name = parse_pack_link(default_link)

    async def validate(self, bot: Bot, link: str) -> tuple[str, dict[str, str]]:
        short_name = parse_pack_link(link)
        sticker_set = await fetch_custom_emoji_set(bot, short_name)
        mapping = semantic_mapping(sticker_set)
        if not mapping:
            raise DomainError("ui_pack_no_icons")
        return short_name, mapping

    def apply(self, actor: int, short_name: str, mapping: dict[str, str]) -> None:
        """Atomic persistence, then refresh the in-memory theme (new and edited menus use it at once)."""
        with self.db.tx() as s:
            row = s.get(UiPackSetting, 1) or UiPackSetting(id=1)
            before = row.short_name
            row.short_name, row.mapping_json = short_name, json.dumps(mapping, sort_keys=True)
            row.updated_by, row.updated_at = actor, utcnow()
            s.merge(row)
            audit(s, actor, "ui_pack.set", "ui_pack", 1, before=before, after=short_name, icons=len(mapping))
        self.theme.replace(mapping)

    def reset(self, actor: int) -> None:
        with self.db.tx() as s:
            row = s.get(UiPackSetting, 1) or UiPackSetting(id=1)
            before = row.short_name
            row.short_name, row.mapping_json, row.updated_by, row.updated_at = None, "{}", actor, utcnow()
            s.merge(row)
            audit(s, actor, "ui_pack.reset", "ui_pack", 1, before=before)
        self.theme.replace({})

    def active_short_name(self) -> str:
        with self.db.tx() as s:
            row = s.get(UiPackSetting, 1)
            return row.short_name if row and row.short_name else self.default_short_name

    def _cached(self, short_name: str) -> dict[str, str]:
        with self.db.tx() as s:
            row = s.get(UiPackCache, short_name)
            return json.loads(row.mapping_json) if row else {}

    def _cache(self, short_name: str, mapping: dict[str, str]) -> None:
        with self.db.tx() as s:
            s.merge(UiPackCache(short_name=short_name, mapping_json=json.dumps(mapping, sort_keys=True),
                                fetched_at=utcnow()))

    async def load(self, bot: Bot | None) -> None:
        """Startup: active mapping from DB; fallback = default pack (fetched, else last cached)."""
        with self.db.tx() as s:
            row = s.get(UiPackSetting, 1)
            active = json.loads(row.mapping_json) if row and row.short_name else {}
        fallback = self._cached(self.default_short_name)
        if bot is not None:
            try:
                sticker_set = await fetch_custom_emoji_set(bot, self.default_short_name)
                fallback = semantic_mapping(sticker_set)
                self._cache(self.default_short_name, fallback)
            except Exception:
                LOGGER.warning("default UI pack unavailable; using cached mapping (%s icons)", len(fallback))
        self.theme.replace(active, fallback)
