import importlib
import os

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_needs_no_key():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_unknown_route_returns_code_and_message():
    r = client.get("/nope")
    assert r.status_code == 404
    assert r.json() == {"code": "not_found", "message": "Not Found"}


def test_missing_key_is_401():
    r = client.get("/auth/check")
    assert r.status_code == 401
    assert r.json()["code"] == "unauthorized"


def test_wrong_key_is_401():
    r = client.get("/auth/check", headers={"X-API-Key": "wrong"})
    assert r.status_code == 401
    assert set(r.json()) == {"code", "message"}


def test_right_key_passes():
    r = client.get("/auth/check", headers={"X-API-Key": os.environ["API_KEY"]})
    assert r.status_code == 200


def test_app_refuses_to_start_without_key(monkeypatch):
    import app.config

    monkeypatch.delenv("API_KEY")
    with pytest.raises(RuntimeError):
        importlib.reload(app.config)
    monkeypatch.setenv("API_KEY", "test-key")
    importlib.reload(app.config)


def test_app_refuses_to_start_without_database_url(monkeypatch):
    import app.config

    url = os.environ["DATABASE_URL"]
    monkeypatch.delenv("DATABASE_URL")
    with pytest.raises(RuntimeError):
        importlib.reload(app.config)
    monkeypatch.setenv("DATABASE_URL", url)
    importlib.reload(app.config)


@pytest.mark.parametrize(
    "env",
    [
        {"GHL_MODE": "sometimes"},
        {"MESSAGE_CHANNEL": "fax"},
        {"GHL_MODE": "live", "GHL_API_TOKEN": ""},
        {"BUSINESS_NAME": ""},
        {"OPT_OUT_TEMPLATE": "- {business}"},  # no STOP instruction
    ],
)
def test_app_refuses_to_start_with_unsafe_send_settings(monkeypatch, env):
    import app.config

    for k, v in env.items():
        monkeypatch.setenv(k, v)
    with pytest.raises(RuntimeError):
        importlib.reload(app.config)
    monkeypatch.undo()
    importlib.reload(app.config)
