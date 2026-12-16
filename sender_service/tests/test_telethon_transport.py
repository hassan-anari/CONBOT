"""Telethon transport safety without network: never logs in interactively."""
from __future__ import annotations

import os
import types as pytypes

import pytest

from sender.transport.base import SessionUnavailable
from sender.transport.telethon_transport import TelethonTransport


class FakeClient:
    instances: list["FakeClient"] = []
    authorized = False

    def __init__(self, session, api_id, api_hash, **kwargs):
        self.session = session
        self.calls: list[str] = []
        FakeClient.instances.append(self)

    async def connect(self):
        self.calls.append("connect")

    async def is_user_authorized(self):
        self.calls.append("is_user_authorized")
        return FakeClient.authorized

    async def disconnect(self):
        self.calls.append("disconnect")

    async def get_me(self):
        return pytypes.SimpleNamespace(id=42, premium=True)

    def __getattr__(self, name):  # start(), sign_in(), send_code_request() must never be used
        raise AssertionError(f"interactive/unsupported call: {name}")


@pytest.fixture
def fake_telethon(monkeypatch):
    import telethon

    FakeClient.instances.clear()
    monkeypatch.setattr(telethon, "TelegramClient", FakeClient)
    yield FakeClient


async def test_missing_session_file_fails_without_creating_it(tmp_path, fake_telethon):
    path = tmp_path / "missing.session"
    transport = TelethonTransport(1, "hash", path, 42)
    with pytest.raises(SessionUnavailable) as caught:
        await transport.start()
    assert caught.value.code == "session_missing"
    assert not path.exists() and fake_telethon.instances == []


async def test_unauthorized_session_fails_clearly_without_login(tmp_path, fake_telethon):
    path = tmp_path / "s.session"
    path.write_bytes(b"sqlite")
    path.chmod(0o644)
    fake_telethon.authorized = False
    transport = TelethonTransport(1, "hash", path, 42)
    with pytest.raises(SessionUnavailable) as caught:
        await transport.start()
    assert caught.value.code == "session_unauthorized"
    assert fake_telethon.instances[0].calls == ["connect", "is_user_authorized", "disconnect"]
    if os.name == "posix":
        assert oct(path.stat().st_mode & 0o777) == "0o600"


async def test_valid_session_reused_and_account_checked(tmp_path, fake_telethon):
    path = tmp_path / "s.session"
    path.write_bytes(b"sqlite")
    fake_telethon.authorized = True
    ok = TelethonTransport(1, "hash", path, 42)
    await ok.start()
    assert fake_telethon.instances[0].session == str(tmp_path / "s")
    assert (await ok.get_account()).premium is True
    wrong = TelethonTransport(1, "hash", path, 43)
    await wrong.start()
    with pytest.raises(SessionUnavailable) as caught:
        await wrong.get_account()
    assert caught.value.code == "wrong_account"


def test_entity_conversion_preserves_custom_emoji():
    from telethon import types

    from sender.transport.telethon_transport import _entity_objects

    out = _entity_objects(types, [{"type": "custom_emoji", "offset": 3, "length": 2, "custom_emoji_id": "5368"},
                                  {"type": "expandable_blockquote", "offset": 0, "length": 5},
                                  {"type": "text_link", "offset": 0, "length": 1, "url": "https://t.me"}])
    assert isinstance(out[0], types.MessageEntityCustomEmoji) and out[0].document_id == 5368
    assert out[1].collapsed is True and out[2].url == "https://t.me"


def test_runtime_single_owner_lock(tmp_path):
    from sender.errors import ConfigurationError
    from sender.runtime import acquire_single_owner_lock

    first = acquire_single_owner_lock(tmp_path / "x.session")
    with pytest.raises(ConfigurationError):
        acquire_single_owner_lock(tmp_path / "x.session")
    first.close()
    acquire_single_owner_lock(tmp_path / "x.session").close()


def test_cli_new_client_key_outputs_digest(capsys):
    from sender.__main__ import main

    assert main(["new-client-key", "conbot"]) == 0
    out = capsys.readouterr().out.splitlines()
    key, entry = out[1], out[3]
    import hashlib

    assert entry == f"conbot:{hashlib.sha256(key.encode()).hexdigest()}"


