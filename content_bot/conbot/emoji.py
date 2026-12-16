"""Premium custom emoji conversion on UTF-16 entity offsets.

Conversion never changes the text: it overlays ``custom_emoji`` entities on Unicode emoji that have a
mapping in the selected pack. Existing custom emoji and unmatched emoji are preserved; nothing is
converted inside code/pre entities; partial grapheme matches (e.g. a base emoji followed by a skin
tone modifier or ZWJ) are never converted: matching works on extended grapheme clusters.
"""
from __future__ import annotations

from html import escape

import regex

_GRAPHEME = regex.compile(r"\X")

VS16 = "\ufe0f"
ZWJ = "\u200d"
KEYCAP = "\u20e3"
NO_CONVERT_ENTITY_TYPES = {"code", "pre", "custom_emoji"}


def normalize(emoji: str) -> str:
    return emoji.replace(VS16, "").replace("\ufe0e", "")


def utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _utf16_prefix(text: str) -> list[int]:
    prefix = [0]
    for ch in text:
        prefix.append(prefix[-1] + (2 if ord(ch) > 0xFFFF else 1))
    return prefix


def find_emoji(text: str, keys: set[str]) -> list[tuple[int, int, str]]:
    """Return (utf16_offset, utf16_length, normalized_key) for WHOLE extended grapheme clusters equal to
    a key (ignoring variation selectors). A component inside an unmatched compound emoji (ZWJ sequence,
    flag, skin-tone or keycap sequence) is never matched, because matching is per grapheme cluster
    (Unicode UAX #29 via ``regex`` ``\\X``)."""
    if not keys or not text:
        return []
    prefix = _utf16_prefix(text)
    out = []
    for m in _GRAPHEME.finditer(text):
        norm = normalize(m.group())
        if norm and norm in keys:
            out.append((prefix[m.start()], prefix[m.end()] - prefix[m.start()], norm))
    return out


def _covered(offset: int, length: int, entities: list[dict]) -> bool:
    for e in entities:
        if e["type"] in NO_CONVERT_ENTITY_TYPES:
            if offset < e["offset"] + e["length"] and e["offset"] < offset + length:
                return True
    return False


def convert_entities(text: str, entities: list[dict], mapping: dict[str, str]) -> list[dict]:
    """Return a new entity list with custom_emoji entities added for mapped emoji (text unchanged)."""
    normalized = {normalize(k): v for k, v in mapping.items()}
    added = []
    for offset, length, key in find_emoji(text, set(normalized)):
        if _covered(offset, length, entities):
            continue
        added.append({"type": "custom_emoji", "offset": offset, "length": length,
                      "custom_emoji_id": normalized[key]})
    merged = [dict(e) for e in entities] + added
    merged.sort(key=lambda e: (e["offset"], -e["length"]))
    return merged


def tg_emoji(custom_emoji_id: str, fallback: str) -> str:
    return f'<tg-emoji emoji-id="{escape(str(custom_emoji_id))}">{escape(fallback)}</tg-emoji>'


def samples_html(samples: list[tuple[str, str]]) -> str:
    """Render actual custom emoji samples [(unicode, custom_emoji_id), ...] as Telegram HTML."""
    return " ".join(tg_emoji(cid, emoji or "⭐") for emoji, cid in samples)
