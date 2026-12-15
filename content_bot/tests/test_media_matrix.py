from __future__ import annotations

from datetime import datetime, timezone

import pytest
from aiogram.types import (
    Animation,
    Audio,
    Chat,
    Dice,
    Document,
    Message,
    MessageEntity,
    PhotoSize,
    Sticker,
    Video,
    VideoNote,
    Voice,
)

from conbot.errors import DomainError
from conbot.payload import extract_payload

_ids = iter(range(1, 10_000))


def msg(**fields) -> Message:
    return Message(message_id=next(_ids), date=datetime.now(timezone.utc), chat=Chat(id=1, type="private"), **fields)


CAP = {"caption": "متن 😀", "caption_entities": [MessageEntity(type="bold", offset=0, length=3)]}


@pytest.mark.parametrize("fields,kind", [
    ({"video": Video(file_id="v", file_unique_id="v", width=640, height=360, duration=5, mime_type="video/mp4"), **CAP},
     "video"),
    ({"document": Document(file_id="d", file_unique_id="d", file_name="a.pdf", mime_type="application/pdf"), **CAP},
     "document"),
    ({"audio": Audio(file_id="a", file_unique_id="a", duration=60, title="T", performer="P"), **CAP}, "audio"),
    ({"voice": Voice(file_id="o", file_unique_id="o", duration=3), **CAP}, "voice"),
    ({"animation": Animation(file_id="g", file_unique_id="g", width=1, height=1, duration=1),
      "document": Document(file_id="g", file_unique_id="g"), **CAP}, "animation"),
    ({"sticker": Sticker(file_id="s", file_unique_id="s", type="regular", width=512, height=512, is_animated=True,
                         is_video=False, emoji="😀")}, "sticker"),
    ({"video_note": VideoNote(file_id="n", file_unique_id="n", length=240, duration=4)}, "video_note"),
    ({"photo": [PhotoSize(file_id="p", file_unique_id="p", width=1, height=1)], **CAP}, "photo"),
])
def test_media_matrix_extraction_preserves_caption_and_entities(fields, kind):
    payload = extract_payload([msg(**fields)])
    item = payload["messages"][0]
    assert item["type"] == kind
    if "caption" in fields:
        assert item["caption"] == "متن 😀" and item["entities"] == [{"type": "bold", "offset": 0, "length": 3}]
    if kind == "sticker":
        assert item["attributes"]["mime_type"] == "application/x-tgsticker"
    if kind == "video_note":
        assert item["attributes"]["length"] == 240 and item["caption"] == ""


def test_spoiler_and_link_preview_preserved():
    p = extract_payload([msg(photo=[PhotoSize(file_id="p", file_unique_id="p", width=1, height=1)],
                             has_media_spoiler=True)])
    assert p["messages"][0]["attributes"]["has_spoiler"] is True
    from aiogram.types import LinkPreviewOptions

    t = extract_payload([msg(text="https://example.org", link_preview_options=LinkPreviewOptions(is_disabled=True))])
    assert t["messages"][0]["link_preview"] is False


def test_album_rules_and_order():
    a = msg(media_group_id="g", photo=[PhotoSize(file_id="1", file_unique_id="1", width=1, height=1)])
    b = msg(media_group_id="g", video=Video(file_id="2", file_unique_id="2", width=1, height=1, duration=1))
    payload = extract_payload([b, a])
    assert [i["media"]["file_id"] for i in payload["messages"][0]["items"]] == ["1", "2"]
    c = msg(media_group_id="g", document=Document(file_id="3", file_unique_id="3"))
    with pytest.raises(DomainError):
        extract_payload([a, c])


def test_unsupported_rejected():
    with pytest.raises(DomainError) as caught:
        extract_payload([msg(dice=Dice(emoji="🎲", value=3))])
    assert caught.value.code == "unsupported_type"
    with pytest.raises(DomainError):
        extract_payload([msg(text="a"), msg(text="b")])
