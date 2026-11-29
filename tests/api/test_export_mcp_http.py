"""Spec 38 sections 7 and 8: ``/api/v1/export/mcp`` over HTTP, the OAuth discovery paths and
the ``serve`` banner line.

The app is called without its lifespan so the test's feed stays in place; nothing listens on a
port and no server starts (``uvicorn.run`` is replaced for the banner).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from vector_trading.cli.main import app as cli_app
from vector_trading.host import registry
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig
from vector_trading.server.routes.mcp import MAX_BODY
from vector_trading.services.export import Feed
from vector_trading.services.export.events import Change
from vector_trading.services.export_keys import KeyStore, export_dir
from vector_trading.services.settings import load_settings
from vector_trading.ta import clear_custom

MCP = "/api/v1/export/mcp"
MODERN = "2026-07-28"
AT = "2026-11-29T12:00:00Z"
APP_ORIGIN = "https://app.example"
EVIL = "http://evil.example"
WRONG = "vtk_" + "w" * 43
DISCOVERY = [
    "/.well-known/oauth-protected-resource",
    "/.well-known/oauth-protected-resource/api/v1/export/mcp",
    "/.well-known/oauth-authorization-server",
    "/.well-known/oauth-authorization-server/api/v1/export/mcp",
]


class FakeSource:
    def __init__(self, topic: str, rows: list[Change]) -> None:
        self.topic = topic
        self.interval_s = 0.0
        self.rows = rows
        self.calls = 0

    def poll(self, now: datetime) -> list[Change]:
        return []

    def recent(self, limit: int, account: str | None) -> list[Change]:
        self.calls += 1
        return self.rows[-limit:]

    def snapshot(self) -> list[Change]:
        return []


@dataclass
class Setup:
    app: Any
    client: TestClient
    store: KeyStore
    keys: dict[str, str]
    ids: dict[str, str]
    runs: FakeSource
    feed: Feed


def _build(home: Path, remote: bool = False, web_dist: Path | None = None) -> Setup:
    registry.clear()
    clear_custom()
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    config = RemoteConfig(name="pc", host="127.0.0.1", port=8765) if remote else None
    app = create_app(settings, web_dist=web_dist or home / "no_ui", remote=config, scheduler=False)
    store = KeyStore(export_dir(home) / "keys.sqlite3")
    keys: dict[str, str] = {}
    ids: dict[str, str] = {}
    for name, topics, origins in (("all", None, [APP_ORIGIN]), ("orders", ["orders"], [])):
        key, plain = store.create(name, topics, origins, None, datetime.now(UTC))
        keys[name] = plain
        ids[name] = key.id
    runs = FakeSource("runs", [("run.created", AT, {"id": "r-1", "state": "done"})])
    feed = Feed([FakeSource("orders", []), runs], boot="b0b0b0")
    app.state.export_feed = feed
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    return Setup(app, client, store, keys, ids, runs, feed)


@pytest.fixture
def setup(tmp_path: Path) -> Iterator[Setup]:
    built = _build(tmp_path)
    yield built
    built.feed.stop()
    registry.clear()


def _bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def _modern(method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    meta = {
        "io.modelcontextprotocol/protocolVersion": MODERN,
        "io.modelcontextprotocol/clientCapabilities": {},
    }
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": method,
        "params": {**(params or {}), "_meta": meta},
    }


def _modern_headers(key: str, method: str, name: str | None = None) -> dict[str, str]:
    headers = {
        **_bearer(key),
        "MCP-Protocol-Version": MODERN,
        "Mcp-Method": method,
        "Accept": "application/json, text/event-stream",
    }
    if name is not None:
        headers["Mcp-Name"] = name
    return headers


def _nothing_started(setup: Setup) -> None:
    assert setup.feed._thread is None
    assert setup.runs.calls == 0
    assert all(not setup.store.uses(k.id) for k in setup.store.list())


# ---------------------------------------------------------------------------- the route


def test_modern_tools_call_over_http(setup: Setup) -> None:
    key = setup.keys["all"]
    resp = setup.client.post(
        MCP,
        json=_modern("tools/call", {"name": "list_runs", "arguments": {}}),
        headers={**_modern_headers(key, "tools/call", "list_runs"), "Mcp-Session-Id": "s-9"},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/json"
    assert resp.headers["mcp-protocol-version"] == MODERN
    assert resp.headers["cache-control"] == "no-store"
    assert "mcp-session-id" not in resp.headers
    result = resp.json()["result"]
    assert result["resultType"] == "complete"
    assert result["structuredContent"] == {"runs": [{"id": "r-1", "state": "done"}]}
    assert key not in resp.text
    assert setup.feed._thread is not None
    assert len(setup.store.uses(setup.ids["all"])) == 1


def test_legacy_initialize_then_notification_then_tools_list(setup: Setup) -> None:
    key = setup.keys["orders"]
    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {}},
    }
    resp = setup.client.post(MCP, json=init, headers=_bearer(key))
    assert resp.status_code == 200
    assert resp.json()["result"]["protocolVersion"] == "2025-06-18"
    assert "mcp-session-id" not in resp.headers

    note = {"jsonrpc": "2.0", "method": "notifications/initialized"}
    headers = {**_bearer(key), "MCP-Protocol-Version": "2025-06-18"}
    resp = setup.client.post(MCP, json=note, headers=headers)
    assert resp.status_code == 202
    assert resp.content == b""
    assert resp.headers["mcp-protocol-version"] == "2025-06-18"

    listed = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
    resp = setup.client.post(MCP, json=listed, headers=headers)
    names = [tool["name"] for tool in resp.json()["result"]["tools"]]
    assert names == ["list_topics", "recent_events", "list_orders"]


def test_invalid_json_is_32700_with_400(setup: Setup) -> None:
    for raw in (b"{not json", b"\xff\xfe\x00", b'{"a": NaN}', b"[" * 50000 + b"]" * 50000):
        resp = setup.client.post(
            MCP, content=raw[:MAX_BODY], headers={**_bearer(setup.keys["all"])}
        )
        assert resp.status_code == 400, raw[:20]
        assert resp.json()["error"]["code"] == -32700


def test_a_batch_is_32600(setup: Setup) -> None:
    resp = setup.client.post(
        MCP,
        json=[{"jsonrpc": "2.0", "id": 1, "method": "ping"}],
        headers=_bearer(setup.keys["all"]),
    )
    assert resp.status_code == 400
    assert resp.json()["error"] == {"code": -32600, "message": "batches are not supported"}


def test_header_mismatch_and_unknown_method_over_http(setup: Setup) -> None:
    key = setup.keys["all"]
    resp = setup.client.post(
        MCP, json=_modern("tools/list"), headers=_modern_headers(key, "tools/call")
    )
    assert resp.status_code == 400 and resp.json()["error"]["code"] == -32020
    resp = setup.client.post(
        MCP, json=_modern("nope/nope"), headers=_modern_headers(key, "nope/nope")
    )
    assert resp.status_code == 404 and resp.json()["error"]["code"] == -32601
    resp = setup.client.post(
        MCP,
        json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
        headers={**_bearer(key), "MCP-Protocol-Version": "2099-01-01"},
    )
    assert resp.status_code == 400 and resp.json()["error"]["code"] == -32022
    assert "mcp-protocol-version" not in resp.headers


def test_a_body_over_the_limit_is_refused_unread(setup: Setup) -> None:
    pad = "x" * (MAX_BODY + 1)
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping", "pad": pad})
    resp = setup.client.post(MCP, content=body, headers=_bearer(setup.keys["all"]))
    assert resp.status_code == 413
    assert resp.json()["error"]["code"] == -32600
    assert setup.feed._thread is None


def test_a_streamed_body_over_the_limit_is_refused(setup: Setup) -> None:
    def chunks() -> Iterator[bytes]:
        for _ in range(MAX_BODY // 1024 + 2):
            yield b" " * 1024

    resp = setup.client.post(MCP, content=chunks(), headers=_bearer(setup.keys["all"]))
    assert resp.status_code == 413


@pytest.mark.parametrize("method", ["GET", "DELETE"])
def test_get_and_delete_are_401_without_a_key_and_405_with_one(setup: Setup, method: str) -> None:
    resp = setup.client.request(method, MCP)
    assert resp.status_code == 401
    assert resp.json()["error"]["kind"] == "EXPORT_KEY_REQUIRED"
    resp = setup.client.request(method, MCP, headers=_bearer(setup.keys["all"]))
    assert resp.status_code == 405
    assert resp.headers["allow"] == "POST"
    assert resp.json()["error"]["kind"] == "METHOD_NOT_ALLOWED"
    assert setup.feed._thread is None


def test_post_without_a_key_or_with_a_wrong_one_is_401_and_starts_nothing(setup: Setup) -> None:
    body = _modern("tools/call", {"name": "list_runs"})
    for headers in ({}, _bearer(WRONG), {"Authorization": "Basic abc"}):
        resp = setup.client.post(MCP, json=body, headers=headers)
        assert resp.status_code == 401
        assert resp.json()["error"]["kind"] in {"EXPORT_KEY_REQUIRED", "EXPORT_KEY_INVALID"}
        assert resp.headers["www-authenticate"] == "Bearer"
    # The key check runs before the body is read: garbage gets 401, not a JSON-RPC error.
    resp = setup.client.post(MCP, content=b"{not json")
    assert resp.status_code == 401
    _nothing_started(setup)


def test_a_key_in_the_url_is_400(setup: Setup) -> None:
    resp = setup.client.post(
        f"{MCP}?key={setup.keys['all']}", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["kind"] == "KEY_IN_URL_REFUSED"
    assert setup.keys["all"] not in resp.text
    _nothing_started(setup)


def test_a_listed_foreign_origin_gets_cors_and_an_unlisted_one_403(setup: Setup) -> None:
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    resp = setup.client.post(
        MCP, json=ping, headers={**_bearer(setup.keys["all"]), "Origin": APP_ORIGIN}
    )
    assert resp.status_code == 200
    assert resp.headers["access-control-allow-origin"] == APP_ORIGIN
    assert "access-control-allow-credentials" not in resp.headers

    resp = setup.client.post(
        MCP, json=ping, headers={**_bearer(setup.keys["orders"]), "Origin": APP_ORIGIN}
    )
    assert resp.status_code == 403
    assert resp.json()["error"]["kind"] == "ORIGIN_NOT_ALLOWED"

    resp = setup.client.post(MCP, json=ping, headers={**_bearer(setup.keys["all"]), "Origin": EVIL})
    assert resp.status_code == 403
    assert resp.json()["error"]["kind"] == "ORIGIN_NOT_ALLOWED"
    assert "access-control-allow-origin" not in resp.headers

    preflight = setup.client.options(
        MCP,
        headers={
            "Origin": APP_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization, mcp-protocol-version",
        },
    )
    assert preflight.status_code == 204
    assert "mcp-protocol-version" in preflight.headers["access-control-allow-headers"]


def test_the_mcp_routes_answer_before_the_catch_all_and_stay_out_of_the_schema(
    setup: Setup,
) -> None:
    paths = [ctx.path for ctx in iter_route_contexts(setup.app.routes)]
    assert paths.index(MCP) < paths.index("/api/v1/export/{rest:path}")
    assert MCP not in setup.app.openapi()["paths"]


def test_remote_mode_serves_mcp_with_an_export_key_only(tmp_path: Path) -> None:
    setup = _build(tmp_path, remote=True)
    try:
        ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        assert setup.client.post(MCP, json=ping).status_code == 401
        resp = setup.client.post(MCP, json=ping, headers=_bearer(setup.keys["all"]))
        assert resp.status_code == 200
        assert resp.json() == {"jsonrpc": "2.0", "id": 1, "result": {}}
        resp = setup.client.get(MCP, headers=_bearer(setup.keys["all"]))
        assert resp.status_code == 405
    finally:
        setup.feed.stop()
        registry.clear()


# ---------------------------------------------------------------------- OAuth discovery


def _web_dist(home: Path) -> Path:
    dist = home / "web_dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>ui</title>")
    return dist


def _assert_not_found_json(resp: Any) -> None:
    assert resp.status_code == 404, resp.text
    assert resp.headers["content-type"] == "application/json"
    assert resp.json()["error"]["kind"] == "NOT_FOUND"
    assert "<title>" not in resp.text


@pytest.mark.parametrize("remote", [False, True])
def test_discovery_paths_answer_404_json(tmp_path: Path, remote: bool) -> None:
    setup = _build(tmp_path, remote=remote, web_dist=_web_dist(tmp_path))
    try:
        for path in DISCOVERY:
            _assert_not_found_json(setup.client.get(path))
            _assert_not_found_json(setup.client.get(path, headers={"Sec-Fetch-Site": "cross-site"}))
        if not remote:
            assert "<title>ui</title>" in setup.client.get("/runs/x").text
    finally:
        setup.feed.stop()
        registry.clear()


# ------------------------------------------------------------------------------ banner


@pytest.mark.parametrize(
    ("args", "url"),
    [
        (["serve", "--port", "8123", "--no-scheduler"], "http://127.0.0.1:8123"),
        (["serve", "--host", "::1", "--no-scheduler"], "http://[::1]:8000"),
        (
            ["serve", "--remote", "--host", "127.0.0.1", "--port", "8766", "--no-scheduler"],
            "http://127.0.0.1:8766",
        ),
    ],
)
def test_serve_prints_the_mcp_line_after_the_export_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: list[str], url: str
) -> None:
    started: list[dict[str, Any]] = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **options: started.append(options))
    for name in (
        "VT_SCHEDULER",
        "VT_HOME",
        "VT_ALLOWED_HOSTS",
        "VT_ALLOWED_ORIGINS",
        "VT_REMOTE",
        "VT_REMOTE_NAME",
        "VT_REMOTE_HOST",
        "VT_REMOTE_PORT",
    ):
        monkeypatch.setenv(name, "")
    home = tmp_path / "home"
    result = CliRunner().invoke(cli_app, [*args, "--home", str(home)])
    assert result.exit_code == 0, result.stderr
    lines = result.stderr.splitlines()
    export = (
        f"  live export: {url}/api/v1/export/events (create a key: vth export keys create NAME)"
    )
    mcp = f"  MCP: {url}/api/v1/export/mcp (header Authorization: Bearer <key>)"
    assert lines.index(mcp) == lines.index(export) + 1
    assert "MCP:" not in result.stdout
    assert len(started) == 1
