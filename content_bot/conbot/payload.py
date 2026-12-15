"""Content payload: exact extraction from Telegram messages, media ingestion, conversion and
Bot API preview rendering. Offsets are Telegram's UTF-16 offsets and are preserved verbatim."""
from __future__ import annotations

import contextlib
import copy
import hashlib
import os
import secrets
from pathlib import Path
from typing import Any

from aiogram import Bot
from aiogram.types import (
    InputMediaAudio,
    InputMediaDocument,
    InputMediaPhoto,
    InputMediaVideo,
    LinkPreviewOptions,
    Message,
    MessageEntity,
)

from conbot.emoji import convert_entities
from conbot.errors import DomainError

SUPPORTED_ENTITIES = {"bold", "italic", "underline", "strikethrough", "spoiler", "code", "pre", "text_link",
                      "custom_emoji", "blockquote", "expandable_blockquote", "url", "email", "mention", "hashtag",
                      "cashtag", "bot_command", "phone_number", "bank_card"}
ALBUM_TYPES = {"photo", "video", "document", "audio"}
# Message content we cannot reproduce exactly through the Sender API: rejected explicitly.
UNSUPPORTED_FIELDS = ("poll", "location", "venue", "contact", "dice", "game", "invoice", "story", "paid_media",
                      "giveaway", "checklist")
STICKER_MIME = {"static": "image/webp", "animated": "application/x-tgsticker", "video": "video/webm"}


def entity_dicts(entities: list[MessageEntity] | None) -> list[dict]:
    out = []
    for e in entities or []:
        if e.type not in SUPPORTED_ENTITIES:
            raise DomainError("unsupported_entity")
        d: dict[str, Any] = {"type": e.type, "offset": e.offset, "length": e.length}
        if e.type == "text_link":
            d["url"] = e.url
        if e.type == "pre" and e.language:
            d["language"] = e.language
        if e.type == "custom_emoji":
            d["custom_emoji_id"] = e.custom_emoji_id
        out.append(d)
    return out


def to_aiogram_entities(entities: list[dict]) -> list[MessageEntity] | None:
    if not entities:
        return None
    return [MessageEntity(type=e["type"], offset=e["offset"], length=e["length"], url=e.get("url"),
                          language=e.get("language"), custom_emoji_id=e.get("custom_emoji_id")) for e in entities]


def _media_item(message: Message) -> dict:
    if any(getattr(message, f, None) for f in UNSUPPORTED_FIELDS):
        raise DomainError("unsupported_type")
    if getattr(message, "show_caption_above_media", False):
        raise DomainError("unsupported_layout")
    caption = message.caption or ""
    entities = entity_dicts(message.caption_entities)
    spoiler = bool(getattr(message, "has_media_spoiler", False))
    if message.photo:
        p = message.photo[-1]
        return {"type": "photo", "media": {"file_id": p.file_id, "file_unique_id": p.file_unique_id,
                                           "size": p.file_size or 0, "mime_type": "image/jpeg", "file_name": None},
                "caption": caption, "entities": entities, "attributes": {"has_spoiler": spoiler} if spoiler else {}}
    if message.animation:
        a = message.animation
        attrs = {"duration": a.duration, "width": a.width, "height": a.height,
                 "mime_type": a.mime_type or "video/mp4", "file_name": a.file_name or "animation.mp4"}
        if spoiler:
            attrs["has_spoiler"] = True
        return {"type": "animation", "media": _file(a, a.mime_type, a.file_name), "caption": caption,
                "entities": entities, "attributes": _clean(attrs)}
    if message.video:
        v = message.video
        attrs = {"duration": v.duration, "width": v.width, "height": v.height, "supports_streaming": True,
                 "mime_type": v.mime_type or "video/mp4", "file_name": v.file_name}
        if spoiler:
            attrs["has_spoiler"] = True
        return {"type": "video", "media": _file(v, v.mime_type, v.file_name), "caption": caption,
                "entities": entities, "attributes": _clean(attrs)}
    if message.audio:
        a = message.audio
        attrs = {"duration": a.duration, "title": a.title, "performer": a.performer,
                 "mime_type": a.mime_type or "audio/mpeg", "file_name": a.file_name}
        return {"type": "audio", "media": _file(a, a.mime_type, a.file_name), "caption": caption,
                "entities": entities, "attributes": _clean(attrs)}
    if message.voice:
        v = message.voice
        return {"type": "voice", "media": _file(v, v.mime_type, None), "caption": caption, "entities": entities,
                "attributes": _clean({"duration": v.duration, "mime_type": v.mime_type or "audio/ogg"})}
    if message.video_note:
        v = message.video_note
        return {"type": "video_note", "media": _file(v, "video/mp4", None), "caption": "", "entities": [],
                "attributes": _clean({"duration": v.duration, "length": v.length, "mime_type": "video/mp4"})}
    if message.sticker:
        s = message.sticker
        fmt = "video" if s.is_video else ("animated" if s.is_animated else "static")
        return {"type": "sticker", "media": _file(s, STICKER_MIME[fmt], None), "caption": "", "entities": [],
                "attributes": _clean({"emoji": s.emoji or "", "mime_type": STICKER_MIME[fmt], "width": s.width,
                                      "height": s.height})}
    if message.document:
        d = message.document
        return {"type": "document", "media": _file(d, d.mime_type, d.file_name), "caption": caption,
                "entities": entities, "attributes": _clean({"mime_type": d.mime_type or "application/octet-stream",
                                                            "file_name": d.file_name})}
    raise DomainError("unsupported_type")


def _file(obj, mime: str | None, name: str | None) -> dict:
    return {"file_id": obj.file_id, "file_unique_id": obj.file_unique_id, "size": obj.file_size or 0,
            "mime_type": mime, "file_name": name}


def _clean(attrs: dict) -> dict:
    return {k: v for k, v in attrs.items() if v is not None and v != ""}


def extract_payload(messages: list[Message]) -> dict:
    """One content = one message or one album. Raises DomainError for anything not reproducible."""
    if not messages:
        raise DomainError("empty_content")
    messages = sorted(messages, key=lambda m: m.message_id)
    if len(messages) > 1:
        group = {m.media_group_id for m in messages}
        if len(group) != 1 or None in group:
            raise DomainError("multiple_messages")
        items = [_media_item(m) for m in messages]
        kinds = {i["type"] for i in items}
        if not kinds <= ALBUM_TYPES or not (kinds <= {"photo", "video"} or kinds in ({"document"}, {"audio"})):
            raise DomainError("unsupported_album")
        if len(items) > 10:
            raise DomainError("unsupported_album")
        return {"messages": [{"type": "album", "items": items}]}
    m = messages[0]
    if m.text is not None:
        if any(getattr(m, f, None) for f in UNSUPPORTED_FIELDS):
            raise DomainError("unsupported_type")
        lp = m.link_preview_options
        return {"messages": [{"type": "text", "text": m.text, "entities": entity_dicts(m.entities),
                              "link_preview": not (lp is not None and lp.is_disabled)}]}
    return {"messages": [_media_item(m)]}


def iter_media(payload: dict):
    for msg in payload["messages"]:
        if msg["type"] == "album":
            yield from msg["items"]
        elif msg["type"] != "text":
            yield msg


def has_media(payload: dict) -> bool:
    return any(True for _ in iter_media(payload))


async def ingest_media(bot: Bot, payload: dict, media_root: Path, max_bytes: int) -> dict:
    """Download every media file once into CONBOT's own storage (never shared with Sender)."""
    payload = copy.deepcopy(payload)
    media_root.mkdir(parents=True, exist_ok=True)
    for item in iter_media(payload):
        media = item["media"]
        if media.get("size") and media["size"] > max_bytes:
            raise DomainError("media_too_large")
        local = f"{secrets.token_hex(16)}.bin"
        path = media_root / local
        try:
            await bot.download(media["file_id"], destination=path)
        except DomainError:
            raise
        except Exception:
            with contextlib.suppress(OSError):
                path.unlink()
            raise DomainError("media_download_failed")
        size = path.stat().st_size
        if size == 0 or size > max_bytes:
            path.unlink()
            raise DomainError("media_too_large" if size else "media_download_failed")
        os.chmod(path, 0o600)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        media.update({"local_name": local, "sha256": digest, "size": size})
    return payload


def convert_payload(payload: dict, mapping: dict[str, str] | None) -> dict:
    out = copy.deepcopy(payload)
    if not mapping:
        return out
    for msg in out["messages"]:
        if msg["type"] == "text":
            msg["entities"] = convert_entities(msg["text"], msg["entities"], mapping)
        elif msg["type"] == "album":
            for item in msg["items"]:
                if item["caption"]:
                    item["entities"] = convert_entities(item["caption"], item["entities"], mapping)
        elif msg.get("caption"):
            msg["entities"] = convert_entities(msg["caption"], msg["entities"], mapping)
    return out


async def send_payload(bot: Bot, chat_id: int, payload: dict) -> list[int]:
    """Render the exact payload via the Bot API (preview / review copy). parse_mode disabled: entities only."""
    ids: list[int] = []
    for msg in payload["messages"]:
        t = msg["type"]
        if t == "text":
            sent = await bot.send_message(chat_id, msg["text"], entities=to_aiogram_entities(msg["entities"]),
                                          parse_mode=None,
                                          link_preview_options=LinkPreviewOptions(is_disabled=not msg.get("link_preview")))
            ids.append(sent.message_id)
            continue
        if t == "album":
            media = []
            for item in msg["items"]:
                kwargs = dict(media=item["media"]["file_id"], caption=item["caption"] or None, parse_mode=None,
                              caption_entities=to_aiogram_entities(item["entities"]))
                cls = {"photo": InputMediaPhoto, "video": InputMediaVideo, "document": InputMediaDocument,
                       "audio": InputMediaAudio}[item["type"]]
                if item["type"] in ("photo", "video") and item["attributes"].get("has_spoiler"):
                    kwargs["has_spoiler"] = True
                media.append(cls(**kwargs))
            sent_group = await bot.send_media_group(chat_id, media)
            ids.extend(m.message_id for m in sent_group)
            continue
        file_id = msg["media"]["file_id"]
        cap = dict(caption=msg["caption"] or None, caption_entities=to_aiogram_entities(msg["entities"]), parse_mode=None)
        spoiler = bool(msg["attributes"].get("has_spoiler")) or None
        if t == "photo":
            sent = await bot.send_photo(chat_id, file_id, has_spoiler=spoiler, **cap)
        elif t == "video":
            sent = await bot.send_video(chat_id, file_id, has_spoiler=spoiler, supports_streaming=True, **cap)
        elif t == "animation":
            sent = await bot.send_animation(chat_id, file_id, has_spoiler=spoiler, **cap)
        elif t == "document":
            sent = await bot.send_document(chat_id, file_id, **cap)
        elif t == "audio":
            sent = await bot.send_audio(chat_id, file_id, **cap)
        elif t == "voice":
            sent = await bot.send_voice(chat_id, file_id, **cap)
        elif t == "video_note":
            sent = await bot.send_video_note(chat_id, file_id)
        elif t == "sticker":
            sent = await bot.send_sticker(chat_id, file_id)
        else:
            raise DomainError("unsupported_type")
        ids.append(sent.message_id)
    return ids
