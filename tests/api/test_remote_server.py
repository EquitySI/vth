"""Server tests for remote mode: auth enforcement, healthz, pairing, gateway scope, and cancel."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vector_trading.host import registry
from vector_trading.server.app import create_app
from vector_trading.services.remote.pairing import generate_pair_code
from vector_trading.services.remote.store import RemoteStore
from vector_trading.services.settings import load_settings
from vector_trading.ta import clear_custom
from vector_trading.version import __version__


@pytest.fixture
def remote_app_and_client(tmp_path: Path):
    registry.clear()
    clear_custom()
    settings = load_settings({"VT_HOME": str(tmp_path)})
    app = create_app(settings, remote=True, server_name="TestPC")
    with TestClient(app) as c:
        yield app, c, tmp_path
    registry.clear()


def test_healthz_reduced_body_in_remote_mode(remote_app_and_client) -> None:
    _, client, _ = remote_app_and_client
    resp = client.get("/healthz")
    assert resp.status_code == 200
    data = resp.json()
    assert data == {"status": "ok", "version": __version__}
    # Verify omitted fields from reduced body
    assert "service" not in data
    assert "engine_version" not in data
    assert "python" not in data


def test_remote_mode_without_token_is_401_on_protected_endpoints(remote_app_and_client) -> None:
    _, client, _ = remote_app_and_client

    # Gateway
    r = client.post("/api/v1/cli", json={"argv": ["version"]})
    assert r.status_code == 401
    assert r.json()["error"]["kind"] == "UNAUTHORIZED"

    # Streaming
    r = client.post("/api/v1/cli/stream", json={"argv": ["version"]})
    assert r.status_code == 401
    assert r.json()["error"]["kind"] == "UNAUTHORIZED"

    # Cancel
    r = client.post("/api/v1/cli/c_test/cancel")
    assert r.status_code == 401
    assert r.json()["error"]["kind"] == "UNAUTHORIZED"

    # Old REST routes
    r = client.get("/api/v1/alphas")
    assert r.status_code == 401
    assert r.json()["error"]["kind"] == "UNAUTHORIZED"

    r = client.get("/api/v1/runs")
    assert r.status_code == 401
    assert r.json()["error"]["kind"] == "UNAUTHORIZED"

    r = client.get("/api/v1/meta")
    assert r.status_code == 401
    assert r.json()["error"]["kind"] == "UNAUTHORIZED"

    # Static routes
    r = client.get("/")
    assert r.status_code == 401
    assert r.json()["error"]["kind"] == "UNAUTHORIZED"

    r = client.get("/assets/app.js")
    assert r.status_code == 401
    assert r.json()["error"]["kind"] == "UNAUTHORIZED"


def test_pairing_happy_path_and_device_me_unpair(remote_app_and_client) -> None:
    app, client, _tmp_path = remote_app_and_client
    store: RemoteStore = app.state.remote_store
    code, _ = generate_pair_code(store)

    # Pair device
    pair_res = client.post(
        "/api/v1/remote/pair",
        json={"code": code, "device_name": "iPhone", "platform": "ios"},
    )
    assert pair_res.status_code == 200
    data = pair_res.json()
    assert data["device_id"].startswith("d_")
    assert len(data["token"]) == 43
    assert data["scope"] == "mobile"
    assert data["server"]["name"] == "TestPC"
    assert data["server"]["version"] == __version__

    token = data["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # me endpoint
    me_res = client.get("/api/v1/remote/me", headers=headers)
    assert me_res.status_code == 200
    me_data = me_res.json()
    assert me_data["device_id"] == data["device_id"]
    assert me_data["name"] == "iPhone"
    assert me_data["platform"] == "ios"
    assert me_data["scope"] == "mobile"
    assert me_data["server"]["name"] == "TestPC"

    # Unpair
    unpair_res = client.post("/api/v1/remote/unpair", headers=headers)
    assert unpair_res.status_code == 200
    assert unpair_res.json()["revoked"] is True

    # After unpair, token is revoked at once
    after_res = client.get("/api/v1/remote/me", headers=headers)
    assert after_res.status_code == 401
    assert after_res.json()["error"]["kind"] == "UNAUTHORIZED"


def test_cli_allowed_command_runs_and_audits(remote_app_and_client) -> None:
    app, client, tmp_path = remote_app_and_client
    store: RemoteStore = app.state.remote_store
    code, _ = generate_pair_code(store)

    pair_res = client.post(
        "/api/v1/remote/pair",
        json={"code": code, "device_name": "iPhone", "platform": "ios"},
    )
    token = pair_res.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Run allowed command
    res = client.post("/api/v1/cli", json={"argv": ["version"]}, headers=headers)
    assert res.status_code == 200
    out = res.json()
    assert out["ok"] is True
    assert out["schema"] == "vt.version.v1"

    # Verify audit log
    audit_file = tmp_path / "remote" / "audit.log"
    assert audit_file.is_file()
    lines = audit_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) >= 1
    audit_entry = json.loads(lines[-1])
    assert audit_entry["command_path"] == "version"
    assert audit_entry["ok"] is True


def test_cli_forbidden_command_is_403(remote_app_and_client) -> None:
    app, client, _tmp_path = remote_app_and_client
    store: RemoteStore = app.state.remote_store
    code, _ = generate_pair_code(store)

    pair_res = client.post(
        "/api/v1/remote/pair",
        json={"code": code, "device_name": "iPhone", "platform": "ios"},
    )
    token = pair_res.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Backtest is forbidden in mobile scope
    res = client.post(
        "/api/v1/cli",
        json={"argv": ["backtest", "--alpha", "mom"]},
        headers=headers,
    )
    assert res.status_code == 403
    err = res.json()["error"]
    assert err["kind"] == "FORBIDDEN_COMMAND"
    assert err["details"]["command"] == "backtest"

    # Forbidden options: --home
    res2 = client.post(
        "/api/v1/cli",
        json={"argv": ["runs", "list", "--home", "/var/custom"]},
        headers=headers,
    )
    assert res2.status_code == 403
    assert res2.json()["error"]["kind"] == "FORBIDDEN_COMMAND"

    # Forbidden options: --db
    res3 = client.post(
        "/api/v1/cli",
        json={"argv": ["paper", "status", "--db", "/var/custom/p.db"]},
        headers=headers,
    )
    assert res3.status_code == 403
    assert res3.json()["error"]["kind"] == "FORBIDDEN_COMMAND"


def test_cli_commands_lists_only_mobile_scope(remote_app_and_client) -> None:
    app, client, _ = remote_app_and_client
    store: RemoteStore = app.state.remote_store
    code, _ = generate_pair_code(store)

    pair_res = client.post(
        "/api/v1/remote/pair",
        json={"code": code, "device_name": "iPhone", "platform": "ios"},
    )
    token = pair_res.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    res = client.get("/api/v1/cli/commands", headers=headers)
    assert res.status_code == 200
    names = {row["name"] for row in res.json()}

    # Allowed commands are present
    assert "runs list" in names
    assert "version" in names
    assert "chat send" in names

    # Forbidden commands are filtered out
    assert "backtest" not in names
    assert "optimize" not in names
    assert "data download" not in names
    assert "paper start" not in names
    assert "doctor" not in names


def test_cancel_only_by_owning_device(remote_app_and_client) -> None:
    app, client, _ = remote_app_and_client
    store: RemoteStore = app.state.remote_store

    # Device A
    code_a, _ = generate_pair_code(store)
    token_a = client.post(
        "/api/v1/remote/pair",
        json={"code": code_a, "device_name": "Dev A", "platform": "ios"},
    ).json()["token"]

    # Device B
    code_b, _ = generate_pair_code(store)
    token_b = client.post(
        "/api/v1/remote/pair",
        json={"code": code_b, "device_name": "Dev B", "platform": "android"},
    ).json()["token"]

    # Device A starts streaming command
    res = client.post(
        "/api/v1/cli/stream",
        json={"argv": ["runs", "list"]},
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert res.status_code == 200
    first_line = json.loads(res.text.splitlines()[0])
    assert first_line["event"] == "start"
    call_id = first_line["call_id"]

    # Device B attempts to cancel call_id -> 403 FORBIDDEN_COMMAND
    cancel_res_b = client.post(
        f"/api/v1/cli/{call_id}/cancel",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert cancel_res_b.status_code == 403
    assert cancel_res_b.json()["error"]["kind"] == "FORBIDDEN_COMMAND"
    assert "cannot be cancelled by another device" in cancel_res_b.json()["error"]["message"]

    # Device A cancels call_id -> 200 OK
    cancel_res_a = client.post(
        f"/api/v1/cli/{call_id}/cancel",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert cancel_res_a.status_code == 200
    assert cancel_res_a.json()["call_id"] == call_id


def test_non_remote_mode_unchanged(tmp_path: Path) -> None:
    registry.clear()
    clear_custom()
    settings = load_settings({"VT_HOME": str(tmp_path)})
    app = create_app(settings, remote=False)
    with TestClient(app) as client:
        # Full healthz
        h = client.get("/healthz").json()
        assert "service" in h
        assert "engine_version" in h
        assert "python" in h

        # Loopback without auth works
        r = client.post("/api/v1/cli", json={"argv": ["version"]})
        assert r.status_code == 200
        assert r.json()["ok"] is True

        # CLI commands list includes all commands
        names = {row["name"] for row in client.get("/api/v1/cli/commands").json()}
        assert "backtest" in names
        assert "data download" in names
    registry.clear()
