"""F01-F03: real Telethon adapter (``TelethonTransport`` + Telethon's own ``upload_file``/request objects) with a
controlled double at the network boundary (``TelegramClient.__call__``).

The double enforces Telegram's documented server rules that matter here:
- ``InputMediaUploadedPhoto`` whose InputFile name has no image extension -> PHOTO_EXT_INVALID (Telethon's own
  ``upload_file`` notes this rule). This is the owner's live symptom: ``rpc_error`` at SendMedia (single photo)
  and ``upload_failed`` at UploadMedia (albums).
- ``SendMultiMediaRequest`` accepts only already-uploaded media (InputMediaPhoto / InputMediaDocument).
No real Telegram is contacted; real Telegram confirmation remains an owner live check."""
from __future__ import annotations

import os
import secrets
import struct
import zlib
from pathlib import Path

import pytest
from telethon import TelegramClient, errors, functions, types
from telethon.sessions import StringSession

from sender.transport.base import AmbiguousError, NoSendError, OutgoingMessage, PermanentError
from sender.transport.telethon_transport import TelethonTransport

PEER = types.InputPeerChannel(777, 888)
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01" + os.urandom(2048) + b"\xff\xd9"


def png_bytes() -> bytes:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00")) + chunk(b"IEND", b""))


class NetworkDouble(TelegramClient):
    """Real TelegramClient; only the network call is replaced."""

    def __init__(self):
        super().__init__(StringSession(), 1, "0" * 32)
        self.requests: list = []
        self.fail: dict[type, Exception] = {}
        self._next = 5000

    async def get_input_entity(self, peer):
        return PEER

    @staticmethod
    def _check_photo(media):
        if isinstance(media, types.InputMediaUploadedPhoto):
            name = media.file.name
            if os.path.splitext(name)[1].lower() not in (".jpg", ".jpeg", ".png", ".webp"):
                raise errors.PhotoExtInvalidError(request=None)

    async def __call__(self, request, ordered=False, flood_sleep_threshold=None):
        self.requests.append(request)
        for kind, exc in list(self.fail.items()):
            if isinstance(request, kind):
                raise exc
        if isinstance(request, (functions.upload.SaveFilePartRequest, functions.upload.SaveBigFilePartRequest)):
            return True
        if isinstance(request, functions.messages.UploadMediaRequest):
            media = request.media
            self._check_photo(media)
            self._next += 1
            if isinstance(media, types.InputMediaUploadedPhoto):
                return types.MessageMediaPhoto(photo=types.Photo(self._next, 1, b"ref", None, [], 2))
            return types.MessageMediaDocument(document=types.Document(
                self._next, 1, b"ref", None, media.mime_type, 10, 2, media.attributes))
        if isinstance(request, functions.messages.SendMediaRequest):
            self._check_photo(request.media)
            return self._updates([request.random_id])
        if isinstance(request, functions.messages.SendMultiMediaRequest):
            for single in request.multi_media:
                assert isinstance(single.media, (types.InputMediaPhoto, types.InputMediaDocument)), single.media
            return self._updates([m.random_id for m in request.multi_media])
        raise AssertionError(f"unexpected request {type(request).__name__}")

    def _updates(self, random_ids):
        ups = []
        for rid in random_ids:
            self._next += 1
            ups.append(types.UpdateMessageID(self._next, rid))
        return types.Updates(updates=ups, users=[], chats=[], date=None, seq=0)

    def of(self, kind):
        return [r for r in self.requests if isinstance(r, kind)]


@pytest.fixture
def net():
    return NetworkDouble()


@pytest.fixture
def transport(net, tmp_path):
    t = TelethonTransport(1, "0" * 32, tmp_path / "x.session", 42)
    t._client = net
    return t


def spool(tmp_path: Path, data: bytes) -> Path:
    """Sender spool objects have random names WITHOUT extension (sender.spool.Spool.write_stream)."""
    path = tmp_path / secrets.token_hex(16)
    path.write_bytes(data)
    return path


CE = [{"type": "bold", "offset": 0, "length": 2},
      {"type": "custom_emoji", "offset": 3, "length": 2, "custom_emoji_id": "5368324170671202286"},
      {"type": "text_link", "offset": 6, "length": 4, "url": "https://example.org"}]
CAPTION = "Hi 🙂 link"


async def send(transport, message):
    prepared = await transport.prepare(-1001, message)
    rids = [secrets.randbits(63) for _ in (message.items or [message])]
    return prepared, rids, await transport.dispatch(-1001, message, prepared, rids)


@pytest.mark.parametrize("data,ext", [(JPEG, ".jpg"), (png_bytes(), ".png")])
async def test_single_photo_without_caption_is_a_real_photo(transport, net, tmp_path, data, ext):
    path = spool(tmp_path, data)
    _p, _r, ids = await send(transport, OutgoingMessage("photo", asset_path=path))
    req = net.of(functions.messages.SendMediaRequest)[0]
    assert isinstance(req.media, types.InputMediaUploadedPhoto)       # a Photo, not a Document
    assert req.media.file.name == "photo" + ext and req.message == "" and len(ids) == 1
    sent = b"".join(r.bytes for r in net.of(functions.upload.SaveFilePartRequest))
    assert sent == data and path.read_bytes() == data                  # original bytes, no conversion


async def test_photo_with_premium_emoji_caption_preserves_entities(transport, net, tmp_path):
    await send(transport, OutgoingMessage("photo", CAPTION, CE, asset_path=spool(tmp_path, JPEG)))
    req = net.of(functions.messages.SendMediaRequest)[0]
    assert isinstance(req.media, types.InputMediaUploadedPhoto) and req.message == CAPTION
    kinds = [type(e).__name__ for e in req.entities]
    assert kinds == ["MessageEntityBold", "MessageEntityCustomEmoji", "MessageEntityTextUrl"]
    assert req.entities[1].document_id == 5368324170671202286 and req.entities[2].url == "https://example.org"


async def test_document_with_same_image_unchanged(transport, net, tmp_path):
    msg = OutgoingMessage("document", "cap", [], asset_path=spool(tmp_path, JPEG),
                          attributes={"mime_type": "image/jpeg", "file_name": "pic.jpg"})
    await send(transport, msg)
    req = net.of(functions.messages.SendMediaRequest)[0]
    assert isinstance(req.media, types.InputMediaUploadedDocument) and req.media.force_file is True
    assert req.media.mime_type == "image/jpeg" and req.media.file.name == "pic.jpg"


async def test_photo_album_is_a_real_photo_album_in_order(transport, net, tmp_path):
    items = [OutgoingMessage("photo", CAPTION if i == 0 else "", CE if i == 0 else [],
                             asset_path=spool(tmp_path, JPEG)) for i in range(3)]
    _p, rids, ids = await send(transport, OutgoingMessage("album", items=items))
    uploads = net.of(functions.messages.UploadMediaRequest)
    assert [type(u.media).__name__ for u in uploads] == ["InputMediaUploadedPhoto"] * 3
    req = net.of(functions.messages.SendMultiMediaRequest)[0]
    assert [type(m.media).__name__ for m in req.multi_media] == ["InputMediaPhoto"] * 3
    assert [m.random_id for m in req.multi_media] == rids
    assert req.multi_media[0].message == CAPTION and [m.message for m in req.multi_media[1:]] == ["", ""]
    assert type(req.multi_media[0].entities[1]).__name__ == "MessageEntityCustomEmoji"
    assert len(ids) == 3 and ids == sorted(ids)                        # ordered message-id mapping


async def test_mixed_photo_video_album_keeps_types_and_video_attributes(transport, net, tmp_path):
    video = OutgoingMessage("video", "", [], asset_path=spool(tmp_path, b"\x00\x00\x00\x18ftypmp42" + b"0" * 64),
                            attributes={"mime_type": "video/mp4", "duration": 7, "width": 640, "height": 360,
                                        "supports_streaming": True, "file_name": "clip.mp4"})
    items = [OutgoingMessage("photo", "cap", [], asset_path=spool(tmp_path, JPEG)), video,
             OutgoingMessage("photo", asset_path=spool(tmp_path, png_bytes()))]
    _p, _r, ids = await send(transport, OutgoingMessage("album", items=items))
    req = net.of(functions.messages.SendMultiMediaRequest)[0]
    assert [type(m.media).__name__ for m in req.multi_media] == ["InputMediaPhoto", "InputMediaDocument",
                                                                  "InputMediaPhoto"]
    up = net.of(functions.messages.UploadMediaRequest)[1].media
    assert isinstance(up, types.InputMediaUploadedDocument) and up.mime_type == "video/mp4" and not up.force_file
    attr = next(a for a in up.attributes if isinstance(a, types.DocumentAttributeVideo))
    assert (attr.duration, attr.w, attr.h, attr.supports_streaming) == (7, 640, 360, True)
    assert len(ids) == 3


async def test_document_album_unchanged(transport, net, tmp_path):
    items = [OutgoingMessage("document", "", [], asset_path=spool(tmp_path, JPEG),
                             attributes={"mime_type": "image/jpeg", "file_name": f"p{i}.jpg"}) for i in range(2)]
    await send(transport, OutgoingMessage("album", items=items))
    uploads = net.of(functions.messages.UploadMediaRequest)
    assert all(isinstance(u.media, types.InputMediaUploadedDocument) and u.media.force_file for u in uploads)
    assert [u.media.file.name for u in uploads] == ["p0.jpg", "p1.jpg"]


async def test_ten_item_photo_album(transport, net, tmp_path):
    items = [OutgoingMessage("photo", asset_path=spool(tmp_path, JPEG)) for _ in range(10)]
    _p, rids, ids = await send(transport, OutgoingMessage("album", items=items))
    req = net.of(functions.messages.SendMultiMediaRequest)[0]
    assert len(req.multi_media) == 10 and [m.random_id for m in req.multi_media] == rids and len(ids) == 10


async def test_upload_stage_failure_is_confirmed_no_send_with_stage(transport, net, tmp_path):
    net.fail[functions.upload.SaveFilePartRequest] = errors.FilePartInvalidError(request=None)
    with pytest.raises(NoSendError) as caught:
        await transport.prepare(-1001, OutgoingMessage("album", items=[
            OutgoingMessage("photo", asset_path=spool(tmp_path, JPEG))]))
    assert caught.value.code == "upload_failed" and str(caught.value) == "prepare:FilePartInvalidError"
    assert net.of(functions.messages.SendMultiMediaRequest) == []


async def test_photo_refused_by_telegram_is_media_invalid_not_retried(transport, net, tmp_path):
    net.fail[functions.messages.UploadMediaRequest] = errors.PhotoInvalidDimensionsError(request=None)
    with pytest.raises(PermanentError) as caught:
        await transport.prepare(-1001, OutgoingMessage("album", items=[
            OutgoingMessage("photo", asset_path=spool(tmp_path, JPEG))]))
    assert caught.value.code == "media_invalid" and "PhotoInvalidDimensionsError" in str(caught.value)


async def test_dispatch_stage_timeout_is_ambiguous_never_blind_retried(transport, net, tmp_path):
    msg = OutgoingMessage("photo", asset_path=spool(tmp_path, JPEG))
    prepared = await transport.prepare(-1001, msg)
    net.fail[functions.messages.SendMediaRequest] = errors.TimedOutError(request=None, message="Timeout", code=-503)
    with pytest.raises(AmbiguousError):
        await transport.dispatch(-1001, msg, prepared, [1])
    assert len(net.of(functions.messages.SendMediaRequest)) == 1


def test_network_double_reproduces_owner_symptom_for_extensionless_photo(tmp_path):
    """Without an image extension the photo is refused exactly as observed live (defect reproduction)."""
    with pytest.raises(errors.PhotoExtInvalidError):
        NetworkDouble._check_photo(types.InputMediaUploadedPhoto(
            file=types.InputFile(1, 1, secrets.token_hex(16), "")))
