"""Premium custom emoji conversion on UTF-16 entity offsets.

Conversion never changes the text: it overlays ``custom_emoji`` entities on Unicode emoji that have a
mapping in the selected pack. Existing custom emoji and unmatched emoji are preserved; nothing is
converted inside code/pre entities; partial grapheme matches (e.g. a base emoji followed by a skin
tone modifier or ZWJ) are never converted.
"""
from __future__ import annotations

from html import escape

VS16 = "\ufe0f"
ZWJ = "\u200d"
KEYCAP = "\u20e3"
_EXTENDERS = {VS16, ZWJ, KEYCAP, "\ufe0e"}
NO_CONVERT_ENTITY_TYPES = {"code", "pre", "custom_emoji"}


def normalize(emoji: str) -> str:
    return emoji.replace(VS16, "").replace("\ufe0e", "")


def _is_extender(ch: str) -> bool:
    cp = ord(ch)
    return ch in _EXTENDERS or 0x1F3FB <= cp <= 0x1F3FF or 0xE0020 <= cp <= 0xE007F


def utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _utf16_prefix(text: str) -> list[int]:
    prefix = [0]
    for ch in text:
        prefix.append(prefix[-1] + (2 if ord(ch) > 0xFFFF else 1))
    return prefix


def find_emoji(text: str, keys: set[str]) -> list[tuple[int, int, str]]:
    """Return (utf16_offset, utf16_length, normalized_key) for full-grapheme matches of ``keys``."""
    if not keys or not text:
        return []
    max_len = max(len(k) for k in keys) + 4
    prefix = _utf16_prefix(text)
    out = []
    i = 0
    n = len(text)
    while i < n:
        matched = 0
        for length in range(min(max_len, n - i), 0, -1):
            segment = text[i:i + length]
            if segment[0] == VS16:
                break
            norm = normalize(segment)
            if norm and norm in keys:
                end = i + length
                while end < n and text[end] == VS16:
                    end += 1
                if end < n and _is_extender(text[end]):
                    continue  # would split a grapheme (modifier/ZWJ sequence)
                out.append((prefix[i], prefix[end] - prefix[i], norm))
                matched = end - i
                break
        i += matched or 1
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
