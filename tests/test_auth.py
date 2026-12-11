"""Sign-in gate: needs no policy files."""
import base64
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from itsdangerous import TimestampSigner

from policy_viewer import auth

SECRET = "x" * 48


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("PV_AUTH", "azure")
    monkeypatch.setenv("AZURE_AD_TENANT_ID", "11111111-1111-1111-1111-111111111111")
    monkeypatch.setenv("AZURE_AD_CLIENT_ID", "22222222-2222-2222-2222-222222222222")
    monkeypatch.setenv("AZURE_AD_CLIENT_SECRET", "test-secret")
    monkeypatch.setenv("SESSION_SECRET", SECRET)
    monkeypatch.setenv("PUBLIC_URL", "https://policy-trace.test")
    app = FastAPI()

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/page")
    def page():
        return {"page": True}

    auth.install(app)
    yield TestClient(app, base_url="https://policy-trace.test")
    auth.CONFIG = None


def cookie(user: dict) -> str:
    return TimestampSigner(SECRET).sign(base64.b64encode(json.dumps({"user": user}).encode())).decode()


def test_health_is_public(client):
    assert client.get("/health").status_code == 200


def test_pages_redirect_to_sign_in(client):
    r = client.get("/page", headers={"Accept": "text/html"}, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/auth/login"


def test_other_requests_get_401(client):
    assert client.get("/page").status_code == 401
    assert client.get("/_nicegui/client/abc/upload/1").status_code == 401


def test_signed_in_session_passes(client):
    client.cookies.set("pv_session", cookie({"oid": "o1", "tid": "t1", "name": "A", "email": "a@x"}))
    assert client.get("/page").status_code == 200


def test_forged_cookie_is_rejected(client):
    forged = base64.b64encode(json.dumps({"user": {"oid": "o1"}}).encode()).decode() + ".AAAA.BBBB"
    client.cookies.set("pv_session", forged)
    assert client.get("/page").status_code == 401


def test_missing_config_stops_start(monkeypatch):
    monkeypatch.setenv("PV_AUTH", "azure")
    monkeypatch.delenv("AZURE_AD_CLIENT_SECRET", raising=False)
    with pytest.raises(SystemExit):
        auth.install(FastAPI())
    auth.CONFIG = None
