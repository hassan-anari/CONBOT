"""Remediation regression tests (Sender): hold/release boundary (F-02), key reconciliation (F-03),
late due_at (F-04), error classification (F-08), destination slow mode (F-09), Premium refresh (F-10),
spool limits / interrupted uploads (F-11). Fake Telegram transport only."""
from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone

import pytest

from sender.db import utcnow
from tests.conftest import KEY_A, KEY_B, text_job

CE = [{"type": "custom_emoji", "offset": 0, "length": 2, "custom_emoji_id": "5"}]


def states(view):
    return {t["chat_id"]: t["state"] for t in view["targets"]}


# ---- F-02 hold / release ----------------------------------------------------------------------
def test_held_job_is_never_dispatched_before_release(harness):
    job = harness.job({**text_job(targets=[-1001, -1002]), "hold": True}, "h1").json()
    assert job["hold"] is True and set(states(job).values()) == {"held"}
    harness.drain()
    assert harness.transport.sent_log() == []
    r = harness.client.post(f"/v1/jobs/{job['id']}/release", headers=harness.h(), json={"cancel_targets": [-1002]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["cancelled"] == [-1002] and body["released"] == [-1001]
    harness.drain()
    view = harness.get(job["id"])
    assert states(view) == {-1001: "sent", -1002: "cancelled"}
    assert [s["chat_id"] for s in harness.transport.sent_log()] == [-1001]
    # idempotent second release: nothing re-released, cancellation of a sent target is refused
    again = harness.client.post(f"/v1/jobs/{job['id']}/release", headers=harness.h(),
                                json={"cancel_targets": [-1001]}).json()
    assert again["released"] == [] and again["not_cancellable"] == [-1001]


def test_held_job_full_cancel_and_foreign_release(harness):
    job = harness.job({**text_job(targets=[-1001]), "hold": True}, "h2").json()
    assert harness.client.post(f"/v1/jobs/{job['id']}/release", headers=harness.h(KEY_B)).status_code == 404
    c = harness.client.post(f"/v1/jobs/{job['id']}/cancel", headers=harness.h()).json()
    assert c["cancelled"] == [-1001]
    harness.client.post(f"/v1/jobs/{job['id']}/release", headers=harness.h())
    harness.drain()
    assert harness.get(job["id"])["state"] == "cancelled" and harness.transport.sent_log() == []


def test_hold_is_part_of_the_idempotent_request(harness):
    body = {**text_job(), "hold": True}
    first = harness.job(body, "h3").json()
    assert harness.job(body, "h3", expect=200).json()["id"] == first["id"]
    assert harness.job(text_job(), "h3", expect=409).json()["error"]["code"] == "idempotency_conflict"


# ---- F-03 reconciliation by key ---------------------------------------------------------------
def test_lookup_job_by_idempotency_key_regardless_of_body(harness):
    job = harness.job(text_job(), "k-lookup").json()
    found = harness.client.get("/v1/jobs", headers=harness.h(), params={"idempotency_key": "k-lookup"}).json()
    assert found["total"] == 1 and found["items"][0]["id"] == job["id"]
    other = harness.client.get("/v1/jobs", headers=harness.h(KEY_B), params={"idempotency_key": "k-lookup"}).json()
    assert other["total"] == 0
    none = harness.client.get("/v1/jobs", headers=harness.h(), params={"idempotency_key": "absent"}).json()
    assert none["total"] == 0


# ---- F-04 original due_at kept when retried late ------------------------------------------------
def test_replay_with_original_past_due_at_returns_same_job_and_delivers(harness):
    due = (datetime.now(timezone.utc) + timedelta(seconds=30)).isoformat()
    body = {**text_job(), "due_at": due}
    job = harness.job(body, "late").json()
    with harness.core.sessions.begin() as s:  # simulate the clock crossing the due time
        from sender.models import Job, JobTarget

        s.get(Job, job["id"]).due_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        for t in s.query(JobTarget).filter(JobTarget.job_id == job["id"]):
            t.next_attempt_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    replay = harness.job(body, "late", expect=200).json()  # exact same body (original due_at)
    assert replay["id"] == job["id"]
    harness.drain()
    view = harness.get(job["id"])
    assert view["state"] == "sent" and view["due_at"] and view["targets"][0]["sent_at"]


# ---- F-08 classification in the worker ------------------------------------------------------------
def test_dispatch_timeout_is_delivery_unknown_and_never_resent(harness):
    harness.transport.add_rule(chat_id=-1001, action="timeout")
    job = harness.job(text_job(), "to").json()
    harness.drain()
    t = harness.get(job["id"])["targets"][0]
    assert t["state"] == "delivery_unknown" and t["error"]["code"] == "dispatch_timeout"
    assert t["attempt_log"][-1]["stage"] == "dispatch"
    harness.drain()
    assert harness.get(job["id"])["targets"][0]["attempts"] == 1


def test_session_unavailable_at_dispatch_is_no_send_hold(harness):
    harness.transport.add_rule(chat_id=-1001, action="session")
    job = harness.job(text_job(), "sess").json()
    harness.run(harness.worker.tick)
    harness.run(harness.worker.drain)
    t = harness.get(job["id"])["targets"][0]
    assert t["state"] == "retry_wait" and t["error"]["code"] == "session_unavailable"
    assert harness.monitor.status.ready is False  # dispatching stops until the session is healthy again
    harness.run(harness.monitor.refresh)
    from sqlalchemy import update

    from sender.models import JobTarget

    with harness.core.sessions.begin() as s:
        s.execute(update(JobTarget).values(next_attempt_at=utcnow()))
    harness.drain()
    assert harness.get(job["id"])["state"] == "sent"
    assert len(harness.transport.sent_log()) == 1


def test_upload_stage_failure_recorded_with_stage(harness):
    asset = harness.upload(b"bytes")
    harness.transport.add_rule(chat_id=-1001, phase="prepare", action="nosend", code="upload_timeout")
    job = harness.job({"payload": {"messages": [{"type": "photo", "asset_id": asset["id"]}]}, "targets": [-1001]},
                      "up").json()
    harness.run(harness.worker.tick)
    harness.run(harness.worker.drain)
    t = harness.get(job["id"])["targets"][0]
    assert t["state"] == "retry_wait" and t["attempt_log"][0]["stage"] == "prepare"
    assert t["attempt_log"][0]["error_code"] == "upload_timeout"


# ---- F-09 slow mode --------------------------------------------------------------------------------
def test_slow_mode_delays_only_that_destination_for_all_clients(harness):
    harness.transport.add_rule(chat_id=-1001, action="slowmode", seconds=60)
    a = harness.job(text_job(targets=[-1001, -1002]), "sm-a").json()
    harness.drain()
    assert states(harness.get(a["id"])) == {-1001: "retry_wait", -1002: "sent"}
    assert harness.core.flood_wait_until() is None  # never account-wide
    assert -1001 in harness.core.throttled_chats(utcnow())
    # another client targeting the same slow-mode chat waits too; its other destination continues
    b = harness.job(text_job(targets=[-1001, -1003]), "sm-b", key=KEY_B).json()
    harness.drain()
    assert states(harness.get(b["id"], key=KEY_B)) == {-1001: "queued", -1003: "sent"}
    sent_chats = [s["chat_id"] for s in harness.transport.sent_log()]
    assert sent_chats.count(-1001) == 0


def test_slow_mode_throttle_survives_restart_and_expires(harness):
    from sender.models import DestinationThrottle

    harness.core.set_destination_throttle(-1001, utcnow() + timedelta(seconds=60))
    harness.core.set_destination_throttle(-1001, utcnow() + timedelta(seconds=5))  # overlapping: longest wins
    job = harness.job(text_job(targets=[-1001]), "sm-r").json()
    harness.core.recover_interrupted()  # restart path
    harness.drain()
    assert harness.get(job["id"])["state"] == "queued"
    with harness.core.sessions.begin() as s:
        row = s.get(DestinationThrottle, -1001)
        assert row.until > utcnow() + timedelta(seconds=30)
        row.until = utcnow() - timedelta(seconds=1)
    harness.drain()
    assert harness.get(job["id"])["state"] == "sent"


def test_flood_wait_still_account_wide(harness):
    harness.transport.add_rule(chat_id=-1001, action="flood", seconds=30)
    job = harness.job(text_job(targets=[-1001, -1002]), "fw2").json()
    harness.drain()
    view = harness.get(job["id"])
    assert harness.core.flood_wait_until() is not None and states(view)[-1001] == "retry_wait"
    assert -1001 not in harness.core.throttled_chats(utcnow())


# ---- F-10 Premium readiness ------------------------------------------------------------------------
def test_premium_lost_after_cached_check_is_detected_before_custom_emoji_send(harness):
    harness.run(harness.monitor.refresh)
    assert harness.monitor.status.premium
    harness.transport.set_account(premium=False)  # lost after the periodic (cached) check
    from dataclasses import replace

    harness.core.settings = replace(harness.core.settings, premium_recheck_seconds=0.001)
    job = harness.job(text_job("😀 x", entities=CE), "prem-lost").json()
    import time

    time.sleep(0.01)
    harness.drain()
    t = harness.get(job["id"])["targets"][0]
    assert t["state"] == "failed" and t["error"]["code"] == "premium_unavailable"
    assert harness.transport.sent_log() == []  # never stripped / downgraded


def test_premium_unverifiable_holds_custom_emoji_without_stripping(harness, monkeypatch):
    async def broken():
        raise RuntimeError("network")

    harness.run(harness.monitor.refresh)
    from dataclasses import replace

    harness.core.settings = replace(harness.core.settings, premium_recheck_seconds=0.001)
    monkeypatch.setattr(harness.transport, "get_account", broken)
    job = harness.job(text_job("😀 x", entities=CE), "prem-unk").json()
    import time

    time.sleep(0.01)
    harness.run(harness.worker.tick)
    harness.run(harness.worker.drain)
    t = harness.get(job["id"])["targets"][0]
    assert t["state"] == "retry_wait" and t["error"]["code"] == "premium_unverified"
    assert t["attempt_log"][-1]["outcome"] == "held"
    assert harness.transport.sent_log() == []


# ---- F-11 limits / interrupted transfer -------------------------------------------------------------
def test_interrupted_upload_leaves_no_publishable_asset(harness):
    class Broken(io.RawIOBase):
        def __init__(self):
            self.n = 0

        def readable(self):
            return True

        def read(self, size=-1):
            self.n += 1
            if self.n > 2:
                raise ConnectionResetError("client went away")
            return b"x" * 1024

    from sender.config import ClientConfig

    client = ClientConfig("alpha", "0" * 64, 10 ** 9, 10)
    with pytest.raises(ConnectionResetError):
        harness.core.create_asset(client, Broken(), mime_type=None, file_name=None, expected_sha256=None)
    assert list(harness.core.spool.incoming.iterdir()) == []
    assert list(harness.core.spool.objects.iterdir()) == []


def test_spool_total_limit(harness):
    from dataclasses import replace

    harness.core.settings = replace(harness.core.settings, spool_max_total_bytes=10)
    harness.upload(b"x" * 8)
    r = harness.client.post("/v1/assets", headers=harness.h(KEY_A), files={"file": ("a.bin", b"y" * 8)})
    assert r.status_code == 413 and r.json()["error"]["code"] == "quota_exceeded"
