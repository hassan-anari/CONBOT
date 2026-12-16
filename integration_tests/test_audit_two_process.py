"""Audit regression over HTTP against the real Sender process (fake Telegram transport). Converted from
the audit patch (conbot-audit-tests-44e1248-2ff4c2fa794e): the frozen request is replayed byte-for-byte,
so crossing due_at can no longer produce an idempotency conflict."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx

from integration_tests.conftest import CONBOT_KEY, OTHER_KEY
from integration_tests.test_two_services import CHAT_A, TEXT, drive, handoff_of, setup_author, submit


def _h(key):
    return {"Authorization": f"Bearer {key}"}


async def test_frozen_request_replay_after_due_time_returns_same_job(conbot_app, sender):
    app = conbot_app
    admin, _ = setup_author(app, sender, chats=(CHAT_A,))
    due = datetime.now(timezone.utc) + timedelta(hours=1)
    cid = submit(app, admin, TEXT, due=due)
    await drive(app, lambda: handoff_of(app, cid).released_at is not None)
    h = handoff_of(app, cid)
    with httpx.Client(base_url=sender.url, trust_env=False) as c:
        replay = c.post("/v1/jobs", content=h.request_json.encode(),
                        headers={**_h(CONBOT_KEY), "Idempotency-Key": h.idempotency_key,
                                 "Content-Type": "application/json"})
        assert replay.status_code == 200 and replay.json()["id"] == h.sender_job_id
        # Sender still protects the key: a body that drops due_at conflicts -- CONBOT never sends one now
        import json

        mutated = json.loads(h.request_json)
        mutated.pop("due_at")
        late_variant = c.post("/v1/jobs", json=mutated, headers={**_h(CONBOT_KEY), "Idempotency-Key": h.idempotency_key})
    assert late_variant.status_code == 409 and late_variant.json()["error"]["code"] == "idempotency_conflict"
    # CONBOT's own retry after the due time replays the frozen bytes: accepted, same job, no conflict
    from conbot.models import Handoff

    with app.db.tx() as s:
        row = s.get(Handoff, h.id)
        row.state, row.sender_job_id, row.released_at = "pending", None, None
        row.next_attempt_at = datetime.now(timezone.utc)
    await drive(app, lambda: handoff_of(app, cid).released_at is not None)
    assert handoff_of(app, cid).sender_job_id == h.sender_job_id and handoff_of(app, cid).state == "accepted"


async def test_cross_client_and_unauthenticated_access_denied(conbot_app, sender):
    app = conbot_app
    admin, _ = setup_author(app, sender, chats=(CHAT_A,))
    cid = submit(app, admin, TEXT, due=datetime.now(timezone.utc) + timedelta(hours=1))
    await drive(app, lambda: handoff_of(app, cid).released_at is not None)
    job_id = handoff_of(app, cid).sender_job_id
    with httpx.Client(base_url=sender.url, trust_env=False) as c:
        assert c.get(f"/v1/jobs/{job_id}", headers=_h(OTHER_KEY)).status_code == 404
        assert c.post(f"/v1/jobs/{job_id}/cancel", headers=_h(OTHER_KEY)).status_code == 404
        assert c.post(f"/v1/jobs/{job_id}/release", headers=_h(OTHER_KEY)).status_code == 404
        assert c.get("/v1/jobs", headers=_h(OTHER_KEY)).json()["total"] == 0
        assert c.get("/v1/jobs", headers=_h(OTHER_KEY),
                     params={"idempotency_key": handoff_of(app, cid).idempotency_key}).json()["total"] == 0
        assert c.get(f"/v1/jobs/{job_id}").status_code == 401
        assert c.get(f"/v1/jobs/{job_id}", headers=_h("wrong-key-000000000000")).status_code == 401
        assert c.get(f"/v1/jobs/{job_id}", headers=_h(CONBOT_KEY)).json()["state"] == "scheduled"
