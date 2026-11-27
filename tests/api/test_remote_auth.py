"""Tests for remote mode authentication, route table, reduced healthz, and token rules (Spec 30 §3.2, §8.1)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services.settings import load_settings


def _pair_device(client: TestClient, app: Any) -> tuple[str, str]:
    state: RemoteState = app.state.remote
    pcode = state.store.create_code(ttl_seconds=300)
    resp = client.post(
        "/api/v1/remote/pair",
        json={"code": pcode.code, "device_name": "Alex's Phone", "platform": "ios"},
    )
    assert resp.status_code == 200
    data = resp.json()
    return data["device_id"], data["token"]


def test_reduced_healthz_in_remote_mode(tmp_path: Path) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    app = create_app(settings, remote=cfg)
    with TestClient(app) as client:
        resp = client.get("/healthz")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok", "version": "0.1.0", "remote": True}


def test_normal_mode_healthz_unchanged(tmp_path: Path) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    app = create_app(settings)
    assert app.state.remote is None
    with TestClient(app) as client:
        resp = client.get("/healthz")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert "remote" not in data


def test_no_token_on_every_route_class_is_401(tmp_path: Path) -> None:
    """Every route outside public healthz and pair without a token is 401 with WWW-Authenticate: Bearer."""
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    app = create_app(settings, remote=cfg)

    paths_to_test = [
        ("GET", "/"),
        ("GET", "/docs"),
        ("GET", "/openapi.json"),
        ("GET", "/assets/main.js"),
        ("GET", "/api/v1/alphas"),
        ("GET", "/api/v1/remote/me"),
        ("POST", "/api/v1/remote/unpair"),
        ("GET", "/api/v1/cli/commands"),
        ("POST", "/api/v1/cli"),
        ("POST", "/api/v1/cli/stream"),
        ("POST", "/api/v1/cli/c_1234567890/cancel"),
        ("GET", "/some/unknown/path"),
        ("OPTIONS", "/api/v1/cli"),
    ]

    with TestClient(app) as client:
        for method, path in paths_to_test:
            resp = client.request(method, path)
            assert resp.status_code == 401, f"{method} {path} returned {resp.status_code}"
            assert resp.headers.get("www-authenticate") == "Bearer"
            body = resp.json()
            assert body["error"]["kind"] == "UNAUTHORIZED"
            assert (
                body["error"]["message"]
                == "a valid device token is required; pair this phone again with: pbt remote pair"
            )


def test_authenticated_unknown_route_is_404(tmp_path: Path) -> None:
    """With a valid token, routes outside Table 3.2 return 404 NOT_FOUND in Spec 26 envelope."""
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    app = create_app(settings, remote=cfg)

    with TestClient(app) as client:
        _, token = _pair_device(client, app)
        headers = {"Authorization": f"Bearer {token}"}

        resp = client.get("/api/v1/unknown_route", headers=headers)
        assert resp.status_code == 404
        body = resp.json()
        assert body["error"]["kind"] == "NOT_FOUND"
        assert body["error"]["message"] == "not found"


def test_no_cors_headers_in_remote_mode(tmp_path: Path) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    app = create_app(settings, remote=cfg)

    with TestClient(app) as client:
        resp = client.get("/healthz", headers={"Origin": "http://evil.example.com"})
        assert "access-control-allow-origin" not in resp.headers


def test_loopback_and_forwarded_for_rules(tmp_path: Path) -> None:
    """No loopback exemption; X-Forwarded-For is ignored for peer address."""
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    app = create_app(settings, remote=cfg)

    with TestClient(app) as client:
        # Loopback without token still gets 401
        resp = client.get("/api/v1/cli/commands")
        assert resp.status_code == 401

        # X-Forwarded-For is ignored (client IP remains peer)
        _, token = _pair_device(client, app)
        resp = client.get(
            "/api/v1/remote/me",
            headers={"Authorization": f"Bearer {token}", "X-Forwarded-For": "8.8.8.8"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["device_id"]
        # In SQLite store, device last_ip is the TestClient peer ('testclient'), NOT 8.8.8.8
        st: RemoteState = app.state.remote
        dev = st.store.device_for_token(token)
        assert dev is not None
        assert dev.last_ip != "8.8.8.8"


def test_me_and_unpair_flow(tmp_path: Path) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    cfg = RemoteConfig(name="my-laptop", host="127.0.0.1", port=8765)
    app = create_app(settings, remote=cfg)

    with TestClient(app) as client:
        dev_id, token = _pair_device(client, app)
        headers = {"Authorization": f"Bearer {token}"}

        # GET /api/v1/remote/me
        resp = client.get("/api/v1/remote/me", headers=headers)
        assert resp.status_code == 200
        me_data = resp.json()
        assert me_data["device_id"] == dev_id
        assert me_data["name"] == "Alex's Phone"
        assert me_data["platform"] == "ios"
        assert me_data["scope"] == "mobile"
        assert me_data["created"]
        assert me_data["last_seen"]
        assert me_data["server"]["name"] == "my-laptop"
        assert me_data["server"]["version"] == "0.1.0"

        # POST /api/v1/remote/unpair
        unpair_resp = client.post("/api/v1/remote/unpair", headers=headers)
        assert unpair_resp.status_code == 200
        assert unpair_resp.json() == {"device_id": dev_id, "revoked": True}

        # Next request with this token gets 401
        next_resp = client.get("/api/v1/remote/me", headers=headers)
        assert next_resp.status_code == 401
        assert next_resp.json()["error"]["kind"] == "UNAUTHORIZED"


def test_malformed_token_rejected_without_db_lookup(tmp_path: Path) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    app = create_app(settings, remote=cfg)

    with TestClient(app) as client:
        # Not matching 43 char URL-safe regex
        for bad_header in [
            "Bearer short",
            "Bearer this-token-is-way-too-long-to-be-a-valid-43-character-token-12345",
            "Bearer invalid!chars#in*token=================",
            "Basic username:password",
            "Token 12345",
        ]:
            resp = client.get("/api/v1/remote/me", headers={"Authorization": bad_header})
            assert resp.status_code == 401
            assert resp.headers.get("www-authenticate") == "Bearer"
            assert resp.json()["error"]["kind"] == "UNAUTHORIZED"
