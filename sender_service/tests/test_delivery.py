from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import update

from sender.models import JobTarget
from tests.conftest import KEY_B, text_job

TEXT = "سلام 👋🏽 دنیا 😀"  # surrogate pairs + modifier


def _utf16_offset(text: str, sub: str) -> int:
    return len(text[: text.index(sub)].encode("utf-16-le")) // 2


def test_text_with_entities_roundtrip_exact(harness):
    off = _utf16_offset(TEXT, "😀")
    entities = [{"type": "bold", "offset": 0, "length": 4},
                {"type": "custom_emoji", "offset": off, "length": 2, "custom_emoji_id": "5368324170671202286"}]
    job = harness.job(text_job(TEXT, entities=entities), "t1").json()
    assert job["state"] == "queued"
    harness.drain()
    view = harness.get(job["id"])
    assert view["state"] == "sent"
    target = view["targets"][0]
    assert target["message_ids"] and target["attempt_log"][0]["outcome"] == "sent"
    sent = harness.transport.sent_log()
    assert len(sent) == 1 and sent[0]["text"] == TEXT and sent[0]["entities"] == entities


def test_media_types_and_album_ids(harness):
    ids = [harness.upload(bytes([i]) * 10)["id"] for i in range(1, 4)]
    messages = [
        {"type": "photo", "asset_id": ids[0], "caption": "عکس", "entities": [{"type": "italic", "offset": 0, "length": 3}]},
        {"type": "voice", "asset_id": ids[1], "attributes": {"duration": 3}},
        {"type": "album", "items": [{"type": "photo", "asset_id": ids[0]}, {"type": "video", "asset_id": ids[1]},
                                    {"type": "photo", "asset_id": ids[2], "caption": "آخر"}]},
        {"type": "video_note", "asset_id": ids[2], "attributes": {"length": 240, "duration": 2}},
        {"type": "sticker", "asset_id": ids[2], "attributes": {"emoji": "😀"}},
    ]
    job = harness.job({"payload": {"messages": messages}, "targets": [-1001]}, "media").json()
    harness.drain()
    view = harness.get(job["id"])
    t = view["targets"][0]
    assert view["state"] == "sent"
    assert [len(m["message_ids"]) for m in t["messages"]] == [1, 1, 3, 1, 1]
    sent = harness.transport.sent_log()
    assert [s["type"] for s in sent] == ["photo", "voice", "album", "video_note", "sticker"]
    assert sent[2]["items"][2]["text"] == "آخر"


def test_scheduled_job_waits_for_due_time(harness):
    due = (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat()
    job = harness.job({**text_job(), "due_at": due}, "sch").json()
    assert job["state"] == "scheduled" and job["due_at"]
    harness.drain()
    assert harness.get(job["id"])["state"] == "scheduled"
    time.sleep(1.1)
    harness.drain()
    assert harness.get(job["id"])["state"] == "sent"


def test_past_due_at_is_sent_immediately(harness):
    due = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    job = harness.job({**text_job(), "due_at": due}, "past").json()
    assert job["state"] == "queued"


def test_flood_wait_is_honored_account_wide(harness):
    harness.transport.add_rule(chat_id=-1001, action="flood", seconds=1)
    job = harness.job(text_job(targets=[-1001, -1002]), "fw").json()
    harness.run(harness.worker.tick)
    harness.run(harness.worker.drain)
    view = harness.get(job["id"])
    states = {t["chat_id"]: t["state"] for t in view["targets"]}
    assert states[-1001] == "retry_wait"
    assert harness.core.flood_wait_until() is not None
    assert harness.run(harness.worker.tick) == 0  # nothing starts during the shared flood window
    time.sleep(1.1)
    harness.drain()
    view = harness.get(job["id"])
    assert view["state"] == "sent"
    flood_target = next(t for t in view["targets"] if t["chat_id"] == -1001)
    assert flood_target["attempt_log"][0]["flood_wait_seconds"] == 1
    assert len([s for s in harness.transport.sent_log() if s["chat_id"] == -1001]) == 1


def test_confirmed_no_send_is_retried_then_succeeds(harness):
    harness.transport.add_rule(chat_id=-1001, phase="prepare", action="nosend", times=2)
    job = harness.job(text_job(), "ns").json()
    for _ in range(3):
        harness.drain()
        time.sleep(0.25)
    view = harness.get(job["id"])
    assert view["state"] == "sent" and view["targets"][0]["attempts"] == 3
    assert len(harness.transport.sent_log()) == 1


def test_retry_limit_fails(harness):
    harness.transport.add_rule(chat_id=-1001, phase="prepare", action="nosend", times=99)
    job = harness.job(text_job(), "nsf").json()
    deadline = time.time() + 10
    while time.time() < deadline:
        harness.drain()
        t = harness.get(job["id"])["targets"][0]
        if t["state"] == "failed":
            break
        time.sleep(0.1)
    assert t["state"] == "failed" and t["attempts"] == 5 and t["error"]["code"] == "upload_failed"


def test_permanent_error_not_retried_and_partial_aggregate(harness):
    harness.transport.add_rule(chat_id=-1002, action="permanent", code="no_post_rights")
    job = harness.job(text_job(targets=[-1001, -1002]), "perm").json()
    harness.drain()
    view = harness.get(job["id"])
    assert view["state"] == "partial"
    bad = next(t for t in view["targets"] if t["chat_id"] == -1002)
    assert bad["state"] == "failed" and bad["error"]["code"] == "no_post_rights" and bad["attempts"] == 1


def test_ambiguous_send_never_resent(harness):
    harness.transport.add_rule(chat_id=-1001, action="ambiguous")
    job = harness.job(text_job(), "amb").json()
    for _ in range(3):
        harness.drain()
    t = harness.get(job["id"])["targets"][0]
    assert t["state"] == "delivery_unknown" and t["attempts"] == 1
    assert harness.transport.sent_log() == []


def test_multi_message_resume_does_not_resend_published(harness):
    harness.transport.add_rule(chat_id=-1001, action="nosend")  # first message fails (no-send) ...
    payload = {"payload": {"messages": [{"type": "text", "text": "one"}, {"type": "text", "text": "two"}]},
               "targets": [-1001]}
    job = harness.job(payload, "mm").json()
    harness.drain()
    time.sleep(0.15)
    harness.drain()
    t = harness.get(job["id"])["targets"][0]
    assert t["state"] == "sent" and len(t["message_ids"]) == 2
    assert [s["text"] for s in harness.transport.sent_log()] == ["one", "two"]


def test_premium_required_never_strips_custom_emoji(harness):
    harness.transport.set_account(premium=False)
    harness.run(harness.monitor.refresh)
    entities = [{"type": "custom_emoji", "offset": 0, "length": 2, "custom_emoji_id": "1"}]
    job = harness.job(text_job("😀 x", entities=entities), "prem").json()
    harness.drain()
    t = harness.get(job["id"])["targets"][0]
    assert t["state"] == "failed" and t["error"]["code"] == "premium_unavailable"
    assert harness.transport.sent_log() == []
    # plain text still works without Premium
    plain = harness.job(text_job("plain"), "plain").json()
    harness.drain()
    assert harness.get(plain["id"])["state"] == "sent"


def test_lost_session_stops_sending(harness):
    harness.transport.set_account(authorized=False)
    harness.run(harness.monitor.refresh)
    job = harness.job(text_job(), "lost").json()
    harness.drain()
    assert harness.get(job["id"])["state"] == "queued"
    assert harness.transport.sent_log() == []


def test_cancel_unsent_subset_and_idempotent(harness):
    due = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    job = harness.job({**text_job(targets=[-1001, -1002, -1003]), "due_at": due}, "c1").json()
    r = harness.client.post(f"/v1/jobs/{job['id']}/cancel", headers=harness.h(), json={"targets": [-1002, -5]})
    body = r.json()
    assert body["cancelled"] == [-1002] and body["not_in_job"] == [-5]
    assert body["job"]["state"] == "in_progress"
    full = harness.client.post(f"/v1/jobs/{job['id']}/cancel", headers=harness.h()).json()
    assert sorted(full["cancelled"]) == [-1003, -1002, -1001]
    again = harness.client.post(f"/v1/jobs/{job['id']}/cancel", headers=harness.h()).json()
    assert sorted(again["cancelled"]) == [-1003, -1002, -1001] and again["job"]["state"] == "cancelled"
    harness.drain()
    assert harness.transport.sent_log() == []


def test_cancel_after_sent_reports_already_sent_and_never_deletes(harness):
    job = harness.job(text_job(), "c2").json()
    harness.drain()
    body = harness.client.post(f"/v1/jobs/{job['id']}/cancel", headers=harness.h()).json()
    assert body["already_sent"] == [-1001] and body["job"]["state"] == "sent"


def test_cancel_during_in_flight_stops_remaining_messages(harness):
    payload = {"payload": {"messages": [{"type": "text", "text": "one"}, {"type": "text", "text": "two"}]},
               "targets": [-1001]}
    job = harness.job(payload, "c3").json()
    core = harness.core
    from sender.db import utcnow

    target_id = core.due_candidates(utcnow())[0][0]
    claimed = core.claim(target_id, utcnow())
    body = harness.client.post(f"/v1/jobs/{job['id']}/cancel", headers=harness.h()).json()
    assert body["in_flight"] == [-1001]
    harness.run(harness.worker.deliver, claimed)
    t = harness.get(job["id"])["targets"][0]
    assert t["state"] == "cancelled" and harness.transport.sent_log() == []


def test_restart_recovery_conservative(harness):
    core = harness.core
    from sender.db import utcnow

    a = harness.job(text_job(targets=[-1001]), "r1").json()
    b = harness.job(text_job(targets=[-1002]), "r2").json()
    cands = {chat: tid for tid, _c, chat in core.due_candidates(utcnow())}
    ca = core.claim(cands[-1001], utcnow())
    core.persist_intent(ca, 0)          # dispatched, then "crash" before the result
    core.claim(cands[-1002], utcnow())  # claimed but crashed before dispatch
    stats = core.recover_interrupted()
    assert stats == {"requeued": 1, "unknown": 1, "cancelled": 0}
    harness.drain()
    assert harness.get(a["id"])["targets"][0]["state"] == "delivery_unknown"
    assert harness.get(b["id"])["state"] == "sent"
    assert [s["chat_id"] for s in harness.transport.sent_log()] == [-1002]


def test_random_ids_persisted_before_dispatch_and_stable(harness):
    harness.transport.add_rule(chat_id=-1001, action="nosend")
    job = harness.job(text_job(), "rid").json()
    harness.drain()
    with harness.core.sessions() as s:
        t = s.query(JobTarget).filter_by(job_id=job["id"]).one()
        first = json.loads(t.progress_json)[0]["random_ids"]
    time.sleep(0.15)
    harness.drain()
    assert harness.transport.sent_log()[0]["random_ids"] == first


def test_fair_scheduling_across_clients(harness):
    harness.worker.concurrency = 1
    for i in range(4):
        harness.job(text_job(f"a{i}", targets=[-1001 - (i % 3)]), f"fa{i}")
    harness.job(text_job("b0", targets=[-1003]), "fb0", key=KEY_B)
    order = []
    for _ in range(6):
        harness.run(harness.worker.tick)
        harness.run(harness.worker.drain)
        order = [s["text"] for s in harness.transport.sent_log()]
    assert "b0" in order[:2], order


def test_asset_cleanup_respects_active_jobs(harness):
    keep = harness.upload(b"keep")["id"]
    drop = harness.upload(b"drop")["id"]
    harness.job({"payload": {"messages": [{"type": "photo", "asset_id": keep}]},
                 "targets": [-1001], "due_at": (datetime.now(timezone.utc) + timedelta(days=9)).isoformat()}, "cl")
    from sender.models import Asset

    with harness.core.sessions.begin() as s:
        s.execute(update(Asset).values(created_at=datetime.now(timezone.utc) - timedelta(days=10)))
    removed = harness.core.cleanup_assets()
    assert removed == 1
    assert harness.core.asset_path(drop, "alpha") is None and harness.core.asset_path(keep, "alpha") is not None


def test_entities_on_caption_require_caption(harness):
    asset = harness.upload(b"p")["id"]
    body = {"payload": {"messages": [{"type": "photo", "asset_id": asset,
                                      "entities": [{"type": "bold", "offset": 0, "length": 1}]}]}, "targets": [-1001]}
    harness.job(body, "cap", expect=422)


def test_update_targets_ignored_for_retry_of_foreign_state(harness):
    # Confirms CAS claim: a target already sent cannot be claimed again.
    job = harness.job(text_job(), "cas").json()
    harness.drain()
    from sender.db import utcnow

    with harness.core.sessions() as s:
        tid = s.query(JobTarget).filter_by(job_id=job["id"]).one().id
    assert harness.core.claim(tid, utcnow()) is None
