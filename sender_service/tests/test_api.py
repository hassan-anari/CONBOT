from __future__ import annotations

import hashlib

from tests.conftest import KEY_A, KEY_B, text_job


def test_auth_required_and_error_envelope(harness):
    r = harness.client.get("/v1/jobs")
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"
    r = harness.client.get("/v1/jobs", headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 401
    assert "wrong" not in r.text


def test_openapi_documents_all_endpoints(harness):
    spec = harness.client.get("/openapi.json").json()
    for path in ("/health", "/v1/account/status", "/v1/destinations/inspect", "/v1/assets", "/v1/jobs",
                 "/v1/jobs/{job_id}", "/v1/jobs/{job_id}/cancel"):
        assert path in spec["paths"], path
    assert "409" in spec["paths"]["/v1/jobs"]["post"]["responses"]


def test_asset_upload_checksum_and_limits(harness):
    data = b"hello media bytes"
    asset = harness.upload(data, sha256=hashlib.sha256(data).hexdigest(), mime_type="image/png")
    assert asset["sha256"] == hashlib.sha256(data).hexdigest() and asset["size_bytes"] == len(data)
    r = harness.client.post("/v1/assets", headers=harness.h(), files={"file": ("a", b"xyz")}, data={"sha256": "0" * 64})
    assert r.status_code == 422 and r.json()["error"]["code"] == "checksum_mismatch"
    r = harness.client.post("/v1/assets", headers=harness.h(), files={"file": ("a", b"")})
    assert r.status_code == 422
    # beta has a 1 MiB quota
    r = harness.client.post("/v1/assets", headers=harness.h(KEY_B), files={"file": ("big", b"x" * (1024 * 1024 + 1))})
    assert r.status_code == 413 and r.json()["error"]["code"] == "quota_exceeded"


def test_idempotency_replay_and_conflict(harness):
    first = harness.job(text_job(), "k1").json()
    replay = harness.job(text_job(), "k1", expect=200).json()
    assert replay["id"] == first["id"]
    conflict = harness.job(text_job("changed"), "k1", expect=409).json()
    assert conflict["error"]["code"] == "idempotency_conflict"
    r = harness.client.post("/v1/jobs", headers=harness.h(), json=text_job())
    assert r.status_code == 400 and r.json()["error"]["code"] == "idempotency_key_required"
    # same key, other client => independent job
    other = harness.job(text_job(), "k1", key=KEY_B).json()
    assert other["id"] != first["id"]


def test_payload_validation(harness):
    bad = [
        ({"payload": {"messages": [{"type": "poll", "question": "?"}]}, "targets": [-1001]}, "unsupported_message_type"),
        ({"payload": {"messages": [{"type": "text", "text": "😀", "entities": [
            {"type": "bold", "offset": 0, "length": 3}]}]}, "targets": [-1001]}, "validation_error"),
        ({"payload": {"messages": [{"type": "text", "text": "x"}]}, "targets": [-1001, -1001]}, "validation_error"),
        ({"payload": {"messages": [{"type": "text", "text": "x"}]}, "targets": []}, "validation_error"),
        ({"payload": {"messages": [{"type": "sticker", "asset_id": "as_x", "caption": "no"}]}, "targets": [-1]},
         "validation_error"),
        ({"payload": {"messages": [{"type": "text", "text": "x", "entities": [
            {"type": "text_mention", "offset": 0, "length": 1}]}]}, "targets": [-1]}, "unsupported_entity"),
    ]
    for i, (body, code) in enumerate(bad):
        r = harness.job(body, f"bad-{i}", expect=422)
        assert r.json()["error"]["code"] == code, (body, r.text)


def test_album_composition_rules(harness):
    a, b = harness.upload(b"one")["id"], harness.upload(b"two")["id"]
    mixed = {"payload": {"messages": [{"type": "album", "items": [
        {"type": "photo", "asset_id": a}, {"type": "document", "asset_id": b}]}]}, "targets": [-1001]}
    assert harness.job(mixed, "alb-1", expect=422).json()["error"]["code"] == "invalid_album"
    ok = {"payload": {"messages": [{"type": "album", "items": [
        {"type": "photo", "asset_id": a, "caption": "c"}, {"type": "video", "asset_id": b}]}]}, "targets": [-1001]}
    harness.job(ok, "alb-2")


def test_multi_client_isolation(harness):
    asset = harness.upload(b"alpha-only")["id"]
    job = harness.job(text_job(), "iso").json()
    assert harness.client.get(f"/v1/jobs/{job['id']}", headers=harness.h(KEY_B)).status_code == 404
    assert harness.client.post(f"/v1/jobs/{job['id']}/cancel", headers=harness.h(KEY_B)).status_code == 404
    body = {"payload": {"messages": [{"type": "photo", "asset_id": asset}]}, "targets": [-1001]}
    r = harness.job(body, "steal", key=KEY_B, expect=422)
    assert r.json()["error"]["code"] == "asset_not_found"
    listing = harness.client.get("/v1/jobs", headers=harness.h(KEY_B)).json()
    assert listing["total"] == 0
    assert harness.client.get("/v1/jobs", headers=harness.h(KEY_A)).json()["total"] == 1


def test_active_job_quota(harness):
    for i in range(3):
        harness.job(text_job(), f"q{i}", key=KEY_B)
    r = harness.job(text_job(), "q3", key=KEY_B, expect=429)
    assert r.json()["error"]["code"] == "quota_exceeded" and r.headers.get("Retry-After")


def test_list_pagination(harness):
    for i in range(5):
        harness.job(text_job(f"m{i}"), f"p{i}")
    page = harness.client.get("/v1/jobs?page=2&per_page=2", headers=harness.h()).json()
    assert page["total"] == 5 and len(page["items"]) == 2 and page["page"] == 2


def test_account_status_and_inspect(harness):
    status = harness.client.get("/v1/account/status", headers=harness.h()).json()
    assert status["ready"] and status["premium_ready"]
    harness.transport.add_chat(-1009, title="Main channel", is_admin=True, can_post=True)
    r = harness.client.post("/v1/destinations/inspect", headers=harness.h(), json={"chat": "-1009"})
    assert r.status_code == 200 and r.json() == {"chat_id": -1009, "title": "Main channel", "type": "channel",
                                                 "sender_is_admin": True, "sender_can_post": True, "usable": True}
    harness.transport.add_chat(-1010, is_admin=False, can_post=False)
    assert harness.client.post("/v1/destinations/inspect", headers=harness.h(), json={"chat": -1010}).json()["usable"] is False
    harness.transport.add_chat(55, type="private")
    r = harness.client.post("/v1/destinations/inspect", headers=harness.h(), json={"chat": 55})
    assert r.status_code == 422 and r.json()["error"]["code"] == "private_chat_not_allowed"
    r = harness.client.post("/v1/destinations/inspect", headers=harness.h(), json={"chat": -404})
    assert r.json()["error"]["code"] == "chat_not_found"
    assert harness.client.post("/v1/destinations/inspect", headers=harness.h(), json={"chat": True}).status_code == 422


def test_account_not_ready_blocks_inspect(harness):
    harness.transport.set_account(user_id=1)
    harness.transport.expected = 2  # wrong account
    status = harness.client.get("/v1/account/status?refresh=true", headers=harness.h()).json()
    assert status["ready"] is False and status["error"] == "wrong_account"
    r = harness.client.post("/v1/destinations/inspect", headers=harness.h(), json={"chat": -1001})
    assert r.status_code == 503 and r.json()["error"]["code"] == "account_not_ready"


def test_health_is_non_sensitive(harness):
    body = harness.client.get("/health").json()
    assert set(body) == {"status", "api_version", "version", "sender_ready"}


def test_committed_openapi_document_is_current():
    import json

    from sender.openapi_export import build_openapi
    from tests.conftest import ROOT

    committed = json.loads((ROOT / "openapi" / "v1.json").read_text(encoding="utf-8"))
    assert committed == json.loads(json.dumps(build_openapi(), sort_keys=True)), \
        "regenerate with: python -m sender.openapi_export > openapi/v1.json"
