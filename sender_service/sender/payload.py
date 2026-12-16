"""Validation of the immutable job payload (see docs/SENDER_API.md and the OpenAPI schema)."""
from __future__ import annotations

from typing import Any

from sender.errors import ApiError

SINGLE_MEDIA_TYPES = ("photo", "video", "document", "audio", "voice", "animation", "sticker", "video_note")
MESSAGE_TYPES = ("text", "album", *SINGLE_MEDIA_TYPES)
ALBUM_ITEM_TYPES = ("photo", "video", "document", "audio")
NO_CAPTION_TYPES = ("sticker", "video_note")
ENTITY_TYPES = ("bold", "italic", "underline", "strikethrough", "spoiler", "code", "pre", "text_link",
                "custom_emoji", "blockquote", "expandable_blockquote", "url", "email", "mention", "hashtag",
                "cashtag", "bot_command", "phone_number", "bank_card")
ATTRIBUTE_KEYS = {"duration": int, "width": int, "height": int, "supports_streaming": bool, "title": str,
                  "performer": str, "file_name": str, "mime_type": str, "length": int, "has_spoiler": bool,
                  "emoji": str, "sticker_set_name": str, "sticker_file_id": str}
MAX_TEXT_UTF16 = 4096
MAX_CAPTION_UTF16 = 2048  # Premium accounts; the worker also enforces 1024 without Premium.
MAX_CAPTION_UTF16_NON_PREMIUM = 1024
MAX_MESSAGES = 10
MAX_ENTITIES = 100


def utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _fail(message: str, code: str = "validation_error", **details: Any) -> ApiError:
    return ApiError(422, code, message, details=details)


def _entities(raw: Any, text: str, where: str) -> list[dict]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_ENTITIES:
        raise _fail(f"{where}.entities must be a list (max {MAX_ENTITIES})")
    limit = utf16_len(text)
    out = []
    for i, ent in enumerate(raw):
        if not isinstance(ent, dict):
            raise _fail(f"{where}.entities[{i}] must be an object")
        etype = ent.get("type")
        if etype not in ENTITY_TYPES:
            raise _fail(f"{where}.entities[{i}].type is not supported", "unsupported_entity", type=str(etype))
        offset, length = ent.get("offset"), ent.get("length")
        if (not isinstance(offset, int) or isinstance(offset, bool) or not isinstance(length, int)
                or isinstance(length, bool) or offset < 0 or length <= 0 or offset + length > limit):
            raise _fail(f"{where}.entities[{i}] offset/length out of UTF-16 bounds")
        clean: dict[str, Any] = {"type": etype, "offset": offset, "length": length}
        if etype == "text_link":
            url = ent.get("url")
            if not isinstance(url, str) or not url or len(url) > 2048:
                raise _fail(f"{where}.entities[{i}].url is required")
            clean["url"] = url
        if etype == "pre" and ent.get("language") is not None:
            if not isinstance(ent["language"], str) or len(ent["language"]) > 64:
                raise _fail(f"{where}.entities[{i}].language is invalid")
            clean["language"] = ent["language"]
        if etype == "custom_emoji":
            cid = ent.get("custom_emoji_id")
            if not isinstance(cid, str) or not cid.isdigit() or len(cid) > 20:
                raise _fail(f"{where}.entities[{i}].custom_emoji_id must be a numeric string")
            clean["custom_emoji_id"] = cid
        out.append(clean)
    return out


def _attributes(raw: Any, where: str) -> dict:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise _fail(f"{where}.attributes must be an object")
    out = {}
    for key, value in raw.items():
        expected = ATTRIBUTE_KEYS.get(key)
        if expected is None:
            raise _fail(f"{where}.attributes.{key} is not supported")
        if expected is int and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
            raise _fail(f"{where}.attributes.{key} must be a non-negative integer")
        if expected is not int and not isinstance(value, expected):
            raise _fail(f"{where}.attributes.{key} has the wrong type")
        if expected is str and len(value) > 255:
            raise _fail(f"{where}.attributes.{key} is too long")
        out[key] = value
    return out


def _media(item: dict, where: str, allowed: tuple[str, ...]) -> dict:
    mtype = item.get("type")
    if mtype not in allowed:
        raise _fail(f"{where}.type '{mtype}' is not supported here", "unsupported_message_type", type=str(mtype))
    asset_id = item.get("asset_id")
    if not isinstance(asset_id, str) or not asset_id:
        raise _fail(f"{where}.asset_id is required")
    caption = item.get("caption") or ""
    if not isinstance(caption, str):
        raise _fail(f"{where}.caption must be a string")
    if caption and mtype in NO_CAPTION_TYPES:
        raise _fail(f"{where}: {mtype} cannot have a caption")
    if utf16_len(caption) > MAX_CAPTION_UTF16:
        raise _fail(f"{where}.caption is too long")
    if item.get("entities") and not caption:
        raise _fail(f"{where}.entities require a caption")
    return {"type": mtype, "asset_id": asset_id, "caption": caption,
            "entities": _entities(item.get("entities"), caption, where),
            "attributes": _attributes(item.get("attributes"), where)}


def validate_payload(payload: Any) -> dict:
    if not isinstance(payload, dict) or set(payload) - {"messages"}:
        raise _fail("payload must be an object with 'messages'")
    messages = payload.get("messages")
    if not isinstance(messages, list) or not 1 <= len(messages) <= MAX_MESSAGES:
        raise _fail(f"payload.messages must contain 1..{MAX_MESSAGES} messages")
    out = []
    for i, msg in enumerate(messages):
        where = f"messages[{i}]"
        if not isinstance(msg, dict):
            raise _fail(f"{where} must be an object")
        mtype = msg.get("type")
        if mtype not in MESSAGE_TYPES:
            raise _fail(f"{where}.type '{mtype}' is not supported", "unsupported_message_type", type=str(mtype))
        if mtype == "text":
            text = msg.get("text")
            if not isinstance(text, str) or not text.strip():
                raise _fail(f"{where}.text is required")
            if utf16_len(text) > MAX_TEXT_UTF16:
                raise _fail(f"{where}.text is too long")
            out.append({"type": "text", "text": text, "entities": _entities(msg.get("entities"), text, where),
                        "link_preview": bool(msg.get("link_preview", False))})
        elif mtype == "album":
            items = msg.get("items")
            if not isinstance(items, list) or not 2 <= len(items) <= 10:
                raise _fail(f"{where}.items must contain 2..10 media")
            clean = [_media(it if isinstance(it, dict) else {}, f"{where}.items[{j}]", ALBUM_ITEM_TYPES)
                     for j, it in enumerate(items)]
            kinds = {c["type"] for c in clean}
            if not (kinds <= {"photo", "video"} or kinds == {"document"} or kinds == {"audio"}):
                raise _fail(f"{where}: album may mix only photo+video, or contain only documents or only audio",
                            "invalid_album")
            out.append({"type": "album", "items": clean})
        else:
            out.append(_media(msg, where, SINGLE_MEDIA_TYPES))
    return {"messages": out}


def asset_ids(payload: dict) -> list[str]:
    ids: list[str] = []
    for msg in payload["messages"]:
        if msg["type"] == "album":
            ids.extend(item["asset_id"] for item in msg["items"])
        elif msg["type"] != "text":
            ids.append(msg["asset_id"])
    return ids


def has_custom_emoji(payload: dict) -> bool:
    def _any(entities: list[dict]) -> bool:
        return any(e["type"] == "custom_emoji" for e in entities)

    for msg in payload["messages"]:
        if msg["type"] == "album":
            if any(_any(item["entities"]) for item in msg["items"]):
                return True
        elif _any(msg["entities"]):
            return True
    return False


def max_caption_len(payload: dict) -> int:
    lengths = [0]
    for msg in payload["messages"]:
        if msg["type"] == "album":
            lengths.extend(utf16_len(item["caption"]) for item in msg["items"])
        elif msg["type"] != "text":
            lengths.append(utf16_len(msg["caption"]))
    return max(lengths)


def random_id_count(message: dict) -> int:
    return len(message["items"]) if message["type"] == "album" else 1
