"""Telethon (MTProto user account) transport.

Reuses an EXISTING authorized session file. It never calls ``start()``/``sign_in`` and therefore never
prompts for a phone number or code. Live behavior is NOT verified by automated tests.
"""
from __future__ import annotations

import asyncio
import logging
import os
import stat
from pathlib import Path
from typing import Any

from sender.transport.base import (
    AccountInfo,
    AmbiguousError,
    ChatInfo,
    FloodWait,
    NoSendError,
    OutgoingMessage,
    PermanentError,
    SessionUnavailable,
    SlowModeWait,
)

LOGGER = logging.getLogger("sender.telethon")

_IMAGE_SIGNATURES = ((b"\xff\xd8\xff", ".jpg"), (b"\x89PNG\r\n\x1a\n", ".png"))

# Telegram rejects a photo whose uploaded InputFile name has no image extension (PHOTO_EXT_INVALID) or whose
# bytes cannot be processed as an image. These are confirmed no-send payload errors, never ambiguous.
PHOTO_ERRORS = ("PhotoExtInvalidError", "PhotoInvalidDimensionsError", "PhotoInvalidError", "ImageProcessFailedError",
                "PhotoSaveFileInvalidError", "PhotoContentTypeInvalidError", "PhotoFileMissingError")


def upload_name(item: OutgoingMessage) -> str:
    """Name of the uploaded InputFile.

    Spool objects are stored under random names WITHOUT an extension, and Telethon only appends an extension
    taken from that name. Telegram requires an image extension for InputMediaUploadedPhoto, so a photo gets one
    from its actual bytes (no conversion: the original bytes are uploaded unchanged). Documents keep their
    original file name when there is one."""
    path = Path(item.asset_path)
    if item.type == "photo":
        with open(path, "rb") as fh:
            head = fh.read(16)
        ext = next((e for sig, e in _IMAGE_SIGNATURES if head.startswith(sig)), None)
        if ext is None and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
            ext = ".webp"
        return "photo" + (ext or ".jpg")
    name = (item.attributes or {}).get("file_name")
    return str(name) if name else path.name


def _entity_objects(types, entities: list[dict]) -> list[Any]:
    simple = {
        "bold": types.MessageEntityBold, "italic": types.MessageEntityItalic,
        "underline": types.MessageEntityUnderline, "strikethrough": types.MessageEntityStrike,
        "spoiler": types.MessageEntitySpoiler, "code": types.MessageEntityCode,
        "url": types.MessageEntityUrl, "email": types.MessageEntityEmail,
        "mention": types.MessageEntityMention, "hashtag": types.MessageEntityHashtag,
        "cashtag": types.MessageEntityCashtag, "bot_command": types.MessageEntityBotCommand,
        "phone_number": types.MessageEntityPhone, "bank_card": types.MessageEntityBankCard,
    }
    out = []
    for e in entities:
        t, off, ln = e["type"], e["offset"], e["length"]
        if t in simple:
            out.append(simple[t](off, ln))
        elif t == "pre":
            out.append(types.MessageEntityPre(off, ln, e.get("language", "")))
        elif t == "text_link":
            out.append(types.MessageEntityTextUrl(off, ln, e["url"]))
        elif t == "custom_emoji":
            out.append(types.MessageEntityCustomEmoji(off, ln, int(e["custom_emoji_id"])))
        elif t == "blockquote":
            out.append(types.MessageEntityBlockquote(off, ln))
        elif t == "expandable_blockquote":
            out.append(types.MessageEntityBlockquote(off, ln, collapsed=True))
    return out


class TelethonTransport:
    def __init__(self, api_id: int, api_hash: str, session_path: Path, expected_user_id: int) -> None:
        self._api_id = api_id
        self._api_hash = api_hash
        self._session_path = Path(session_path)
        self._expected = expected_user_id
        self._client = None
        self._lock = asyncio.Lock()
        self._dialogs_loaded = False

    # -- lifecycle -------------------------------------------------------------------------------
    async def start(self) -> None:
        from telethon import TelegramClient

        path = self._session_path
        if not path.is_file():
            # Never let Telethon create a fresh (unauthorized) session that would require a login.
            raise SessionUnavailable("session_missing", "configured session file does not exist")
        if os.name == "posix":  # Windows has no POSIX mode bits; protect the file with NTFS ACLs (docs)
            try:
                mode = path.stat().st_mode
                if mode & (stat.S_IRWXG | stat.S_IRWXO):
                    os.chmod(path, 0o600)
            except OSError:
                LOGGER.warning("could not restrict session file permissions")
        session_name = str(path)[:-len(".session")] if path.suffix == ".session" else str(path)
        client = TelegramClient(session_name, self._api_id, self._api_hash, receive_updates=False,
                                flood_sleep_threshold=0, request_retries=1, auto_reconnect=True)
        await client.connect()
        if not await client.is_user_authorized():
            await client.disconnect()
            raise SessionUnavailable("session_unauthorized", "session is not authorized; no login is attempted")
        self._client = client

    async def stop(self) -> None:
        if self._client is not None:
            await self._client.disconnect()
            self._client = None

    def _require(self):
        if self._client is None:
            raise SessionUnavailable("not_connected", "transport not connected")
        return self._client

    async def get_account(self) -> AccountInfo:
        client = self._require()
        me = await client.get_me()
        if me is None:
            raise SessionUnavailable("session_unauthorized")
        if int(me.id) != int(self._expected):
            raise SessionUnavailable("wrong_account", "session belongs to a different account")
        return AccountInfo(user_id=int(me.id), premium=bool(getattr(me, "premium", False)))

    async def _entity(self, chat_ref: int | str):
        client = self._require()
        try:
            return await client.get_input_entity(chat_ref)
        except ValueError:
            if not self._dialogs_loaded:
                await client.get_dialogs(limit=None)
                self._dialogs_loaded = True
                return await client.get_input_entity(chat_ref)
            raise

    async def inspect(self, chat_ref: int | str) -> ChatInfo:
        from telethon import errors, types, utils

        client = self._require()
        try:
            await self._entity(chat_ref)
            entity = await client.get_entity(chat_ref)
        except (ValueError, errors.ChannelPrivateError, errors.ChannelInvalidError, errors.PeerIdInvalidError,
                errors.UsernameInvalidError, errors.UsernameNotOccupiedError):
            raise PermanentError("chat_not_found", "chat is not accessible to the sender account")
        except errors.FloodWaitError as exc:
            raise FloodWait(exc.seconds)
        if isinstance(entity, types.User):
            raise PermanentError("private_chat_not_allowed", "private user chats are not destinations")
        if isinstance(entity, types.Channel):
            chat_type = "channel" if entity.broadcast else "supergroup"
        elif isinstance(entity, types.Chat):
            chat_type = "group"
        else:
            raise PermanentError("unsupported_chat_type")
        try:
            perms = await client.get_permissions(entity, "me")
            is_admin = bool(perms.is_admin or perms.is_creator)
            if chat_type == "channel":
                can_post = bool(perms.is_creator or (perms.is_admin and perms.post_messages))
            else:
                can_post = is_admin and not perms.is_banned
        except (errors.ChatAdminRequiredError, errors.UserNotParticipantError, errors.ChannelPrivateError):
            is_admin, can_post = False, False
        return ChatInfo(chat_id=int(utils.get_peer_id(entity)), title=getattr(entity, "title", "") or "",
                        chat_type=chat_type, is_admin=is_admin, can_post=can_post)

    # -- sending ---------------------------------------------------------------------------------
    def _input_media(self, types, item: OutgoingMessage, handle: Any):
        a = item.attributes
        spoiler = bool(a.get("has_spoiler")) or None
        if item.type == "photo":
            return types.InputMediaUploadedPhoto(file=handle, spoiler=spoiler)
        attrs: list[Any] = []
        if a.get("file_name"):
            attrs.append(types.DocumentAttributeFilename(a["file_name"]))
        mime = a.get("mime_type") or "application/octet-stream"
        force_file = None
        if item.type in ("video", "video_note", "animation"):
            size = a.get("length") or 0
            attrs.append(types.DocumentAttributeVideo(
                duration=float(a.get("duration") or 0), w=int(a.get("width") or size),
                h=int(a.get("height") or size), round_message=True if item.type == "video_note" else None,
                supports_streaming=True if a.get("supports_streaming") else None))
            if item.type == "animation":
                attrs.append(types.DocumentAttributeAnimated())
        elif item.type in ("audio", "voice"):
            attrs.append(types.DocumentAttributeAudio(duration=int(a.get("duration") or 0),
                                                      voice=True if item.type == "voice" else None,
                                                      title=a.get("title"), performer=a.get("performer")))
        elif item.type == "sticker":
            attrs.append(types.DocumentAttributeSticker(alt=a.get("emoji", ""), stickerset=types.InputStickerSetEmpty()))
        elif item.type == "document":
            force_file = True
        return types.InputMediaUploadedDocument(file=handle, mime_type=mime, attributes=attrs,
                                                force_file=force_file, spoiler=spoiler)

    async def _sticker_from_set(self, message: OutgoingMessage):
        """Send the original sticker document from its set (keeps set linkage) when it can be resolved.

        Uses the set short name and the Bot API file id only to identify the document id; the document is
        taken from the account's own getStickerSet result (account-specific access hash). Falls back to
        an upload (no linkage) when the set or document cannot be resolved. Not verified live."""
        from telethon import errors, functions, types, utils

        name = message.attributes.get("sticker_set_name")
        file_id = message.attributes.get("sticker_file_id")
        if not name or not file_id:
            return None
        try:
            resolved = utils.resolve_bot_file_id(file_id)
            if resolved is None:
                return None
            result = await self._require()(functions.messages.GetStickerSetRequest(
                stickerset=types.InputStickerSetShortName(name), hash=0))
        except (errors.RPCError, ValueError, TypeError, OSError) as exc:
            LOGGER.info("sticker set not resolvable (%s); uploading without set linkage", type(exc).__name__)
            return None
        for doc in getattr(result, "documents", []) or []:
            if int(doc.id) == int(resolved.id):
                return types.InputMediaDocument(id=types.InputDocument(doc.id, doc.access_hash, doc.file_reference))
        return None

    async def prepare(self, chat_id: int, message: OutgoingMessage) -> Any:
        """Upload files. Nothing is published here, so every failure is a confirmed no-send."""
        from telethon import errors, functions, types, utils

        client = self._require()
        try:
            peer = await self._entity(chat_id)
            if message.type == "text":
                return {"peer": peer}
            if message.type == "album":
                medias = []
                for item in message.items:
                    handle = await client.upload_file(str(item.asset_path), file_name=upload_name(item))
                    uploaded = await client(functions.messages.UploadMediaRequest(peer, self._input_media(types, item, handle)))
                    medias.append(utils.get_input_media(uploaded))
                return {"peer": peer, "medias": medias}
            if message.type == "sticker":
                linked = await self._sticker_from_set(message)
                if linked is not None:
                    return {"peer": peer, "media": linked, "sticker_linked": True}
            handle = await client.upload_file(str(message.asset_path), file_name=upload_name(message))
            return {"peer": peer, "media": self._input_media(types, message, handle), "sticker_linked": False}
        except (errors.FloodWaitError, errors.FloodPremiumWaitError) as exc:
            raise FloodWait(exc.seconds)
        except (errors.UnauthorizedError, errors.AuthKeyError) as exc:
            raise SessionUnavailable("session_unavailable", type(exc).__name__)
        except (errors.ChatWriteForbiddenError, errors.ChatAdminRequiredError, errors.ChannelPrivateError,
                errors.ChatSendMediaForbiddenError, errors.UserBannedInChannelError, errors.ChatRestrictedError):
            raise PermanentError("no_post_rights")
        except (ValueError, errors.PeerIdInvalidError, errors.ChannelInvalidError):
            raise PermanentError("chat_not_found")
        except errors.TimedOutError:
            raise NoSendError("upload_timeout", "TimedOutError")  # nothing is published by an upload
        except errors.RPCError as exc:
            if type(exc).__name__ in PHOTO_ERRORS:
                raise PermanentError("media_invalid", f"prepare:{type(exc).__name__}")
            raise NoSendError("upload_failed", f"prepare:{type(exc).__name__}")
        except (OSError, ConnectionError, asyncio.TimeoutError) as exc:
            raise NoSendError("upload_failed", f"prepare:{type(exc).__name__}")

    async def dispatch(self, chat_id: int, message: OutgoingMessage, prepared: Any,
                       random_ids: list[int]) -> list[int]:
        from telethon import errors, functions, types

        client = self._require()
        peer = prepared["peer"]
        try:
            if message.type == "text":
                request = functions.messages.SendMessageRequest(
                    peer, message.text, no_webpage=None if message.link_preview else True,
                    random_id=random_ids[0], entities=_entity_objects(types, message.entities) or None)
            elif message.type == "album":
                multi = [types.InputSingleMedia(media=m, message=item.text, random_id=rid,
                                                entities=_entity_objects(types, item.entities) or None)
                         for m, item, rid in zip(prepared["medias"], message.items, random_ids, strict=True)]
                request = functions.messages.SendMultiMediaRequest(peer, multi)
            else:
                request = functions.messages.SendMediaRequest(
                    peer, prepared["media"], message.text, random_id=random_ids[0],
                    entities=_entity_objects(types, message.entities) or None)
            result = await client(request)
        except errors.SlowModeWaitError as exc:
            # Destination-specific: only this chat waits (must be caught before generic flood errors).
            raise SlowModeWait(exc.seconds)
        except (errors.FloodWaitError, errors.FloodPremiumWaitError) as exc:
            raise FloodWait(exc.seconds)
        except (errors.UnauthorizedError, errors.AuthKeyError) as exc:
            # The server refused to execute the request because the session is not usable.
            raise SessionUnavailable("session_unavailable", type(exc).__name__)
        except (errors.ChatWriteForbiddenError, errors.ChatAdminRequiredError, errors.ChannelPrivateError,
                errors.ChatSendMediaForbiddenError, errors.UserBannedInChannelError, errors.ChatRestrictedError):
            raise PermanentError("no_post_rights")
        except (errors.PeerIdInvalidError, errors.ChannelInvalidError):
            raise PermanentError("chat_not_found")
        except errors.PremiumAccountRequiredError:
            raise PermanentError("premium_unavailable")
        except (errors.MessageTooLongError, errors.MediaCaptionTooLongError, errors.EntityBoundsInvalidError,
                errors.DocumentInvalidError):
            raise PermanentError("invalid_payload")
        except errors.RandomIdDuplicateError:
            raise AmbiguousError("random_id_duplicate", "a message with this random id already exists")
        except errors.TimedOutError:
            # -503 Timeout: Telegram may still have executed the request.
            raise AmbiguousError("dispatch_timeout", "TimedOutError")
        except errors.ServerError as exc:
            raise AmbiguousError("server_error", type(exc).__name__)
        except errors.RPCError as exc:
            if type(exc).__name__ in PHOTO_ERRORS:  # refused before anything was published
                raise PermanentError("media_invalid", f"dispatch:{type(exc).__name__}")
            if (getattr(exc, "code", None) or 0) >= 500 or (getattr(exc, "code", None) or 0) < 0:
                raise AmbiguousError("server_error", type(exc).__name__)
            raise PermanentError("rpc_error", f"dispatch:{type(exc).__name__}")
        except (OSError, ConnectionError, asyncio.TimeoutError, TimeoutError) as exc:
            raise AmbiguousError("connection_lost", type(exc).__name__)
        ids: dict[int, int] = {}
        for update in getattr(result, "updates", []) or []:
            if isinstance(update, types.UpdateMessageID):
                ids[update.random_id] = update.id
        message_ids = [ids[r] for r in random_ids if r in ids]
        if len(message_ids) != len(random_ids):
            # Published but the response did not map every random id; caller records partial ids.
            LOGGER.warning("send response did not include all message ids")
        return message_ids
