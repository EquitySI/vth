"""The guard in remote mode (Spec 26 section 4.7, Spec 30 sections 3.2 and 3.10): names are not
checked, there is no read rule, pages of other sites are refused (its own web UI is not) and
refusals are audited."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_remote_auth import _pair_device

from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig
from vector_trading.services.remote import remote_dir
from vector_trading.services.settings import load_settings

REMOTE_MSG = "remote mode takes no requests from pages of other sites, only from its own web UI"


def _app(home: Path) -> Any:
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    return create_app(settings, remote=RemoteConfig(name="pc", host="127.0.0.1", port=8765))


def _audit(home: Path) -> list[dict[str, Any]]:
    path = remote_dir(home) / "audit.log"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def test_a_name_with_a_token_and_pairing_by_name(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app, base_url="http://mypc.local:8765") as client:
        _device, token = _pair_device(client, app)  # pairs with Host mypc.local and no Origin
        resp = client.get("/api/v1/remote/me", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200, resp.text


@pytest.mark.parametrize("origin", ["http://evil.example", "null"])
def test_a_web_page_is_refused_with_a_token(tmp_path: Path, origin: str) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        _device, token = _pair_device(client, app)
        resp = client.get(
            "/api/v1/remote/me",
            headers={"Authorization": f"Bearer {token}", "Origin": origin},
        )
        assert resp.status_code == 403
        error = resp.json()["error"]
        assert error["kind"] == "ORIGIN_NOT_ALLOWED"
        assert error["message"] == REMOTE_MSG
        assert error["details"] == {
            "reason": "origin_not_listed" if origin != "null" else "origin_null",
            "origin": origin,
        }


def test_listed_origins_are_not_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VT_ALLOWED_ORIGINS", "https://dash.example")
    monkeypatch.setenv("VT_ALLOWED_HOSTS", "*.not-even-valid")
    app = _app(tmp_path)  # remote mode reads neither variable, so the bad one is ignored
    with TestClient(app) as client:
        _device, token = _pair_device(client, app)
        resp = client.get(
            "/api/v1/remote/me",
            headers={"Authorization": f"Bearer {token}", "Origin": "https://dash.example"},
        )
        assert resp.status_code == 403
        assert resp.json()["error"]["message"] == REMOTE_MSG


async def _raw(app: Any, headers: list[tuple[bytes, bytes]], path: str = "/healthz") -> int:
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": headers,
        "client": ("127.0.0.1", 5000),
        "server": ("127.0.0.1", 8765),
    }
    await app(scope, receive, send)
    return int(sent[0]["status"])


def test_no_host_is_400(tmp_path: Path) -> None:
    import anyio

    app = _app(tmp_path)
    assert anyio.run(_raw, app, []) == 400
    assert anyio.run(_raw, app, [(b"host", b"127.0.0.1:8765")]) == 200


def test_refusals_are_audited_except_healthz(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        before = len(_audit(tmp_path))
        resp = client.post(
            "/api/v1/cli",
            json={"argv": ["runs", "list"]},
            headers={"Origin": "http://evil.example"},
        )
        assert resp.status_code == 403
        lines = _audit(tmp_path)[before:]
        assert len(lines) == 1
        line = lines[0]
        assert line["device_id"] is None
        assert line["route"] == "other"
        assert line["command"] is None
        assert line["status"] == 403
        assert line["ok"] is False
        assert line["code"] == "ORIGIN_NOT_ALLOWED"
        assert line["reason"] == "origin_not_listed"
        assert line["client"] == "testclient"
        assert isinstance(line["duration_ms"], int)

        resp = client.get("/healthz", headers={"Origin": "http://evil.example"})
        assert resp.status_code == 403
        assert len(_audit(tmp_path)) == before + 1


def test_no_read_rule_in_remote_mode(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        resp = client.get("/api/v1/remote/me", headers={"Sec-Fetch-Site": "cross-site"})
        assert resp.status_code == 401
        assert resp.json()["error"]["kind"] == "UNAUTHORIZED"
        resp = client.get(
            "/api/v1/remote/me",
            headers={"Sec-Fetch-Site": "cross-site", "Host": "lan.example:8765"},
        )
        assert resp.status_code == 401
