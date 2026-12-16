"""Audit regression (originally audit patch 44e1248, defect reproductions F-08/F-09): Telethon error
classification with a simulated client (no Telegram). Assertions now state the corrected behavior."""
from __future__ import annotations

import pytest
from telethon import errors

from sender.transport.base import (
    AmbiguousError,
    FloodWait,
    NoSendError,
    OutgoingMessage,
    PermanentError,
    SessionUnavailable,
    SlowModeWait,
)
from sender.transport.telethon_transport import TelethonTransport


class Raising:
    def __init__(self, exc):
        self.exc = exc

    async def __call__(self, request):
        raise self.exc

    async def get_input_entity(self, ref):
        return object()

    async def upload_file(self, path, **kwargs):  # file_name= is passed since F01
        raise self.exc


def transport(exc):
    t = TelethonTransport(1, "x", "/nonexistent.session", 1)
    t._client = Raising(exc)
    return t


async def dispatch(exc):
    t = transport(exc)
    return await t.dispatch(-100, OutgoingMessage("text", "hi"), {"peer": object()}, [7])


async def prepare(exc, tmp_path):
    f = tmp_path / "a.bin"
    f.write_bytes(b"x")
    t = transport(exc)
    return await t.prepare(-100, OutgoingMessage("photo", asset_path=f))


async def test_posting_right_lost_is_permanent_not_retried():
    with pytest.raises(PermanentError) as e:
        await dispatch(errors.ChatWriteForbiddenError(request=None))
    assert e.value.code == "no_post_rights"


async def test_F08_rpc_timeout_503_at_dispatch_is_ambiguous_not_permanent():
    # Telegram -503 "Timeout": the request may have been executed -> delivery_unknown, never resent.
    with pytest.raises(AmbiguousError) as e:
        await dispatch(errors.TimedOutError(request=None, message="Timeout"))
    assert e.value.code == "dispatch_timeout"
    assert not isinstance(e.value, PermanentError)


@pytest.mark.parametrize("exc", [errors.AuthKeyUnregisteredError(request=None),
                                 errors.SessionRevokedError(request=None),
                                 errors.AuthKeyDuplicatedError(request=None)])
async def test_F08_unauthorized_and_auth_key_errors_are_session_unavailable(exc):
    with pytest.raises(SessionUnavailable) as e:
        await dispatch(exc)
    assert e.value.code == "session_unavailable"


async def test_F08_unknown_server_side_rpc_error_is_ambiguous():
    with pytest.raises(AmbiguousError):
        await dispatch(errors.RpcCallFailError(request=None))


async def test_F08_upload_stage_failures_are_confirmed_no_send(tmp_path):
    with pytest.raises(NoSendError) as e:
        await prepare(errors.TimedOutError(request=None, message="Timeout"), tmp_path)
    assert e.value.code == "upload_timeout"
    with pytest.raises(SessionUnavailable):
        await prepare(errors.AuthKeyUnregisteredError(request=None), tmp_path)


async def test_F09_slow_mode_is_destination_specific_not_account_flood_wait():
    with pytest.raises(SlowModeWait) as e:
        await dispatch(errors.SlowModeWaitError(request=None, capture=30))
    assert e.value.seconds == 30 and not isinstance(e.value, FloodWait)


async def test_account_flood_wait_still_flood_wait():
    with pytest.raises(FloodWait):
        await dispatch(errors.FloodWaitError(request=None, capture=12))
