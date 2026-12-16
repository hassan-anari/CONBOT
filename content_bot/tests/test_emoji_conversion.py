from __future__ import annotations

from conbot.emoji import convert_entities, find_emoji, normalize, utf16_len


def _off(text, sub):
    return utf16_len(text[: text.index(sub)])


def test_conversion_adds_entities_without_changing_text():
    text = "سلام 😀 و ❤️ پایان"
    out = convert_entities(text, [{"type": "bold", "offset": 0, "length": 4}], {"😀": "11", "❤️": "22"})
    customs = [e for e in out if e["type"] == "custom_emoji"]
    assert customs == [{"type": "custom_emoji", "offset": _off(text, "😀"), "length": 2, "custom_emoji_id": "11"},
                       {"type": "custom_emoji", "offset": _off(text, "❤"), "length": 2, "custom_emoji_id": "22"}]
    assert {"type": "bold", "offset": 0, "length": 4} in out


def test_existing_custom_emoji_and_code_preserved():
    text = "😀😀`😀`"
    existing = [{"type": "custom_emoji", "offset": 0, "length": 2, "custom_emoji_id": "999"},
                {"type": "code", "offset": 5, "length": 2}]
    out = convert_entities(text, existing, {"😀": "11"})
    assert [e.get("custom_emoji_id") for e in out if e["type"] == "custom_emoji"] == ["999", "11"]
    assert out[1]["offset"] == 2


def test_unmatched_and_partial_graphemes_untouched():
    text = "👋🏽 👨‍👩‍👧 1️⃣ 🙂"
    out = convert_entities(text, [], {"👋": "1", "👨": "2", "1": "3"})
    assert [e for e in out if e["type"] == "custom_emoji"] == []


def test_full_zwj_sequence_and_vs16_variants_match():
    text = "x ❤ y ❤️ z 👨‍👩‍👧"
    out = convert_entities(text, [], {"❤️": "7", "👨‍👩‍👧": "8"})
    customs = [(e["offset"], e["length"], e["custom_emoji_id"]) for e in out]
    assert customs == [(2, 1, "7"), (6, 2, "7"), (11, 8, "8")]
    assert normalize("❤️") == "❤"


def test_surrogate_pair_offsets():
    text = "𝐀😀"
    assert find_emoji(text, {"😀"}) == [(2, 2, "😀")]
