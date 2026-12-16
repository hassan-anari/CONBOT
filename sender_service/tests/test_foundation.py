from __future__ import annotations

import logging
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from sender.api.app import create_app
from sender.config import load_settings, parse_clients
from sender.errors import ConfigurationError
from sender.logging_setup import RedactingFilter, redact
from tests.conftest import ROOT, digest


def test_settings_defaults_to_loopback(base_env):
    settings = load_settings(base_env)
    assert settings.host == "127.0.0.1"
    assert settings.port == 8080
    assert [c.client_id for c in settings.clients] == ["alpha", "beta"]
    assert settings.clients[1].storage_quota_bytes == 1024 * 1024
    assert settings.clients[1].max_active_jobs == 3


def test_host_and_port_configurable(base_env):
    settings = load_settings({**base_env, "HOST": "0.0.0.0", "PORT": "9001"})
    assert (settings.host, settings.port) == ("0.0.0.0", 9001)


def test_fake_transport_requires_explicit_test_flag(base_env):
    env = dict(base_env)
    env.pop("SENDER_ALLOW_FAKE_TRANSPORT")
    with pytest.raises(ConfigurationError):
        load_settings(env)


def test_telethon_transport_requires_session_settings_without_leaking(base_env):
    env = {**base_env, "SENDER_TRANSPORT": "telethon", "TELEGRAM_API_HASH": "supersecrethash"}
    with pytest.raises(ConfigurationError) as caught:
        load_settings(env)
    assert "supersecrethash" not in str(caught.value)
    assert "TELEGRAM_SESSION_PATH" in str(caught.value)


@pytest.mark.parametrize("raw", ["alpha", "alpha:nothex", "Alpha:" + "0" * 64,
                                 f"a:{'0'*64};a:{'1'*64}", f"a:{'0'*64};b:{'0'*64}"])
def test_invalid_clients_rejected(raw):
    with pytest.raises(ConfigurationError):
        parse_clients(raw, default_quota=1, default_jobs=1)


def test_client_lookup_by_digest(base_env):
    settings = load_settings(base_env)
    assert settings.client_by_hash(digest("client-a-test-key-0123456789abcdef")).client_id == "alpha"
    assert settings.client_by_hash(digest("nope")) is None


def test_redaction_of_secrets():
    text = "token 123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA Bearer abc.def api_hash=0123456789abcdef0123456789abcdef"
    out = redact(text)
    assert "AAAAAAAA" not in out and "abc.def" not in out and "0123456789abcdef0123" not in out


def test_logging_filter_redacts_args():
    record = logging.LogRecord("x", logging.INFO, "f", 1, "key %s", ("Bearer secretvalue",), None)
    RedactingFilter().filter(record)
    assert "secretvalue" not in record.getMessage()


def test_health_endpoint(base_env):
    client = TestClient(create_app(load_settings(base_env)))
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["api_version"] == "v1"


def _alembic(env, *args):
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=ROOT, env=env,
                          capture_output=True, text=True, check=False)


def test_migrations_upgrade_check_downgrade_on_fresh_sqlite(base_env, tmp_path):
    import os

    env = {**os.environ, **base_env}
    up = _alembic(env, "upgrade", "head")
    assert up.returncode == 0, up.stderr
    check = _alembic(env, "check")
    assert check.returncode == 0, check.stderr + check.stdout
    down = _alembic(env, "downgrade", "base")
    assert down.returncode == 0, down.stderr
    again = _alembic(env, "upgrade", "head")
    assert again.returncode == 0, again.stderr
