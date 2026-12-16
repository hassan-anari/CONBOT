"""P1 closure (Sender side): effective cancellation boundary for released targets.

A target cancelled after release but before Telegram dispatch is never sent, including after the worker
claimed it (``persist_intent`` re-checks cancellation before every send request). Repeated release and
cancellation requests are idempotent."""
from __future__ import annotations

from tests.conftest import text_job


def states(view):
    return {t["chat_id"]: t["state"] for t in view["targets"]}


def _client(harness):
    return harness.core.settings.clients[0]


def test_subset_cancel_after_release_before_claim_is_never_sent(harness):
    job = harness.job({**text_job(targets=[-1001, -1002]), "hold": True}, "rr1").json()
    harness.client.post(f"/v1/jobs/{job['id']}/release", headers=harness.h(), json={"cancel_targets": []})
    c = harness.client.post(f"/v1/jobs/{job['id']}/cancel", headers=harness.h(), json={"targets": [-1002]}).json()
    assert c["cancelled"] == [-1002]
    harness.drain()
    assert states(harness.get(job["id"])) == {-1001: "sent", -1002: "cancelled"}
    assert [s["chat_id"] for s in harness.transport.sent_log()] == [-1001]


def test_subset_cancel_after_worker_claim_before_dispatch_is_never_sent(harness):
    job = harness.job({**text_job(targets=[-1002]), "hold": True}, "rr2").json()
    harness.client.post(f"/v1/jobs/{job['id']}/release", headers=harness.h())
    real_prepare = harness.transport.prepare
    seen = {}

    async def barrier(chat_id, message):
        # deterministic barrier: the target is claimed (state sending), no send request issued yet
        seen["result"] = harness.core.cancel_job(_client(harness), job["id"], {"targets": [chat_id]})
        return await real_prepare(chat_id, message)

    harness.transport.prepare = barrier
    harness.drain()
    harness.transport.prepare = real_prepare
    assert seen["result"]["in_flight"] == [-1002]          # honest: claimed, cannot promise yet
    assert states(harness.get(job["id"])) == {-1002: "cancelled"}
    assert harness.transport.sent_log() == []              # ...but nothing was dispatched


def test_repeated_release_and_cancel_are_idempotent(harness):
    job = harness.job({**text_job(targets=[-1001, -1002]), "hold": True}, "rr3").json()
    url = f"/v1/jobs/{job['id']}"
    first = harness.client.post(url + "/release", headers=harness.h(), json={"cancel_targets": [-1002]}).json()
    second = harness.client.post(url + "/release", headers=harness.h(), json={"cancel_targets": [-1002]}).json()
    assert first["released"] == [-1001] and second["released"] == [] and second["cancelled"] == [-1002]
    c1 = harness.client.post(url + "/cancel", headers=harness.h(), json={"targets": [-1002]}).json()
    c2 = harness.client.post(url + "/cancel", headers=harness.h(), json={"targets": [-1002]}).json()
    assert c1["cancelled"] == c2["cancelled"] == [-1002]
    harness.drain()
    assert states(harness.get(job["id"])) == {-1001: "sent", -1002: "cancelled"}
    assert [s["chat_id"] for s in harness.transport.sent_log()] == [-1001]
