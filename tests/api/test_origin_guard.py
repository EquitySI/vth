"""The Host and Origin guard on the real application in local mode (Spec 26 section 4.7)."""

from __future__ import annotations

import logging
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import anyio
import pytest
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from vector_trading.errors import ConfigError
from vector_trading.host import registry
from vector_trading.server import origin_guard
from vector_trading.server.app import create_app
from vector_trading.server.origin_guard import OriginGuardMiddleware
from vector_trading.server.remote import RemoteConfig
from vector_trading.services.origins import CallerRules
from vector_trading.services.settings import load_settings
from vector_trading.ta import clear_custom

REPO = Path(__file__).resolve().parents[2]
REBOUND = "rebind.example:8000"
EVIL = "http://evil.example"
LOCAL_HOST = "127.0.0.1:8000"
WS = "ws://127.0.0.1"  # websocket_connect does not use the client's base URL
METHODS = ("get", "put", "post", "delete", "patch", "options", "head")


def _web_dist(home: Path) -> Path:
    dist = home / "web_dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>ui</title>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    return dist


@pytest.fixture
def app(home: Path) -> Iterator[Any]:
    registry.clear()
    clear_custom()
    yield create_app(load_settings({"VT_HOME": str(home)}), web_dist=_web_dist(home))
    registry.clear()


@pytest.fixture
def ui(app: Any) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


@pytest.fixture
def fresh_log(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(origin_guard, "_REFUSALS", origin_guard._RefusalLog())


def _operations(app: Any) -> list[tuple[str, str]]:
    ops: list[tuple[str, str]] = []
    for path, item in app.openapi()["paths"].items():
        concrete = re.sub(r"\{[^}]+\}", "x", path)
        ops.extend((method.upper(), concrete) for method in METHODS if method in item)
    ops += [("GET", p) for p in ("/docs", "/redoc", "/openapi.json", "/assets/app.js", "/runs/x")]
    return ops


def _error(resp: Any) -> dict[str, Any]:
    error: dict[str, Any] = resp.json()["error"]
    return error


# ---------------------------------------------------------------- refused


def test_every_route_refuses_a_rebound_host_and_a_foreign_origin(ui: TestClient) -> None:
    ops = _operations(ui.app)
    assert len(ops) > 60
    for method, path in ops:
        resp = ui.request(method, path, headers={"Host": REBOUND})
        assert resp.status_code == 400, (method, path, resp.status_code)
        if method != "HEAD":
            error = _error(resp)
            assert error["kind"] == "HOST_NOT_ALLOWED"
            assert error["details"] == {"reason": "host_not_listed", "host": REBOUND}
            assert error["message"] == (
                "this server does not answer to the host name 'rebind.example'; "
                "to use it, start it with: pbt serve --allow-host rebind.example"
            )
        resp = ui.request(method, path, headers={"Origin": EVIL})
        assert resp.status_code == 403, (method, path, resp.status_code)
        if method != "HEAD":
            error = _error(resp)
            assert error["kind"] == "ORIGIN_NOT_ALLOWED"
            assert error["details"] == {"reason": "origin_not_listed", "origin": EVIL}
            assert error["message"] == (
                "this server takes no requests from pages on http://evil.example; "
                "to allow it, start it with: pbt serve --allow-origin http://evil.example"
            )


def _fake_harness(home: Path) -> Path:
    fake = home / "fake-agy"
    fake.write_text("#!/bin/sh\necho ok\n")
    fake.chmod(0o755)
    return fake


@pytest.mark.parametrize("route", ["/api/v1/cli", "/api/v1/cli/stream"])
def test_a_rebound_host_cannot_write(ui: TestClient, home: Path, route: str) -> None:
    harnesses = home / "chat" / "harnesses.json"
    argv = ["chat", "harnesses", "set", "agy", "--path", str(_fake_harness(home))]
    resp = ui.post(route, json={"argv": argv}, headers={"Host": REBOUND})
    assert resp.status_code == 400
    assert not harnesses.exists()
    # The same call from loopback writes the file (positive control).
    resp = ui.post(route, json={"argv": argv})
    assert resp.status_code == 200, resp.text
    assert harnesses.is_file()


def test_a_foreign_upload_writes_nothing(ui: TestClient, home: Path) -> None:
    datasets = home / "data"
    resp = ui.post("/api/v1/datasets/sample", json={"symbols": 2, "bars": 50})
    assert resp.status_code == 201, resp.text
    dataset_id = resp.json()["id"]
    before = {p: p.read_bytes() for p in datasets.rglob("*") if p.is_file()}
    for target in (dataset_id, "brand-new"):
        resp = ui.post(
            "/api/v1/datasets/upload",
            data={"dataset_id": target},
            files={"file": ("x.csv", b"datetime,symbol,close\n", "text/csv")},
            headers={"Origin": EVIL},
        )
        assert resp.status_code == 403
    after = {p: p.read_bytes() for p in datasets.rglob("*") if p.is_file()}
    assert after == before


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/v1/ohlcv/sync"),
        ("POST", "/api/v1/cli/c_1234567890/cancel"),
        ("POST", "/api/v1/jobs/x/cancel"),
        ("GET", "/api/v1/jobs/x/events"),
        ("DELETE", "/api/v1/runs/x"),
    ],
)
def test_foreign_origin_on_acting_routes(ui: TestClient, method: str, path: str) -> None:
    resp = ui.request(method, path, headers={"Origin": EVIL})
    assert resp.status_code == 403
    assert _error(resp)["kind"] == "ORIGIN_NOT_ALLOWED"


def test_a_foreign_preflight_is_refused(ui: TestClient) -> None:
    resp = ui.options(
        "/api/v1/cli",
        headers={"Origin": EVIL, "Access-Control-Request-Method": "POST"},
    )
    assert resp.status_code == 403
    assert "access-control-allow-origin" not in resp.headers


@pytest.mark.parametrize(
    ("origins", "reason", "value"),
    [
        (["null"], "origin_null", "null"),
        (["http://x.example/path"], "origin_malformed", "http://x.example/path"),
        (["ftp://x.example"], "origin_malformed", "ftp://x.example"),
        (
            ["http://a.example", "http://b.example"],
            "origin_repeated",
            "http://a.example, http://b.example",
        ),
        (["http://127.0.0.1:3000"], "origin_not_listed", "http://127.0.0.1:3000"),
    ],
)
def test_bad_origins(app: Any, origins: list[str], reason: str, value: str) -> None:
    headers = [(b"host", LOCAL_HOST.encode())] + [(b"origin", o.encode()) for o in origins]
    status, body = anyio.run(_raw, app, headers, "POST", "/api/v1/cli")
    assert status == 403
    assert body["error"]["details"] == {"reason": reason, "origin": value}
    if reason != "origin_not_listed":
        assert body["error"]["message"] == "the Origin header is not one valid origin"


async def _raw(
    app: Any, headers: list[tuple[bytes, bytes]], method: str = "GET", path: str = "/healthz"
) -> tuple[int, dict[str, Any]]:
    import json

    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": headers,
        "client": ("127.0.0.1", 5000),
        "server": ("127.0.0.1", 8000),
    }
    await app(scope, receive, send)
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return int(sent[0]["status"]), (json.loads(body) if body.startswith(b"{") else {})


@pytest.mark.parametrize(
    ("hosts", "reason", "value"),
    [
        ([], "host_missing", ""),
        ([b"a.example", b"b.example"], "host_repeated", "a.example, b.example"),
        ([b"127.0.0.1", b"127.0.0.1"], "host_repeated", "127.0.0.1, 127.0.0.1"),
        ([b"a b"], "host_malformed", "a b"),
        ([b"[::1"], "host_malformed", "[::1"),
        ([b"testserver"], "host_not_listed", "testserver"),
    ],
)
def test_bad_hosts_as_raw_scopes(app: Any, hosts: list[bytes], reason: str, value: str) -> None:
    status, body = anyio.run(_raw, app, [(b"host", h) for h in hosts])
    assert status == 400
    assert body["error"]["kind"] == "HOST_NOT_ALLOWED"
    assert body["error"]["details"] == {"reason": reason, "host": value}
    if reason != "host_not_listed":
        assert body["error"]["message"] == "the request needs exactly one valid Host header"


def test_forwarded_headers_are_never_read(app: Any) -> None:
    headers = [
        (b"host", REBOUND.encode()),
        (b"x-forwarded-host", LOCAL_HOST.encode()),
        (b"forwarded", b"host=127.0.0.1:8000"),
    ]
    status, _body = anyio.run(_raw, app, headers)
    assert status == 400


# ---------------------------------------------------------------- allowed


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1:8000",
        "localhost:8000",
        "LOCALHOST.:8000",
        "[::1]:8000",
        "0.0.0.0:8000",
        "192.168.1.5:8000",
    ],
)
def test_allowed_hosts(ui: TestClient, host: str) -> None:
    assert ui.get("/healthz", headers={"Host": host}).status_code == 200
    resp = ui.post("/api/v1/cli", json={"argv": ["runs", "list"]}, headers={"Host": host})
    assert resp.status_code == 200, resp.text


@pytest.mark.parametrize(
    ("host", "origin"),
    [("127.0.0.1:8000", "http://127.0.0.1:8000"), ("[::1]:8000", "http://[::1]:8000")],
)
def test_same_origin_posts(ui: TestClient, host: str, origin: str) -> None:
    resp = ui.post(
        "/api/v1/cli", json={"argv": ["runs", "list"]}, headers={"Host": host, "Origin": origin}
    )
    assert resp.status_code == 200, resp.text


@pytest.mark.parametrize("origin", ["http://localhost:5173", "http://127.0.0.1:5173"])
def test_what_the_vite_proxy_sends(ui: TestClient, origin: str) -> None:
    resp = ui.post(
        "/api/v1/cli",
        json={"argv": ["runs", "list"]},
        headers={"Host": LOCAL_HOST, "Origin": origin},
    )
    assert resp.status_code == 200, resp.text
    pre = ui.options(
        "/api/v1/cli",
        headers={"Host": LOCAL_HOST, "Origin": origin, "Access-Control-Request-Method": "POST"},
    )
    assert pre.status_code == 200
    assert pre.headers["access-control-allow-origin"] == origin


def test_listed_host_and_origin(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VT_ALLOWED_HOSTS", "mypc.lan")
    monkeypatch.setenv("VT_ALLOWED_ORIGINS", "https://dash.example")
    app = create_app(load_settings({"VT_HOME": str(home)}), web_dist=home / "no_ui")
    body = {"argv": ["runs", "list"]}
    with TestClient(app) as client:
        for origin in ("http://mypc.lan:8000", "https://mypc.lan:8000"):
            resp = client.post(
                "/api/v1/cli", json=body, headers={"Host": "mypc.lan:8000", "Origin": origin}
            )
            assert resp.status_code == 200, (origin, resp.text)
        resp = client.post("/api/v1/cli", json=body, headers={"Origin": "https://dash.example"})
        assert resp.status_code == 200, resp.text
        pre = client.options(
            "/api/v1/cli",
            headers={"Origin": "https://dash.example", "Access-Control-Request-Method": "POST"},
        )
        assert pre.status_code == 200
        assert pre.headers["access-control-allow-origin"] == "https://dash.example"
        assert client.get("/healthz", headers={"Host": "other.lan"}).status_code == 400


def test_parameters_win_over_the_variables(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VT_ALLOWED_HOSTS", "*.lan")
    app = create_app(
        load_settings({"VT_HOME": str(home)}),
        web_dist=home / "no_ui",
        allowed_hosts="mypc.lan",
        allowed_origins="",
    )
    with TestClient(app) as client:
        assert client.get("/healthz", headers={"Host": "mypc.lan"}).status_code == 200


# ---------------------------------------------------------------- structure


def test_the_guard_is_outermost(home: Path, app: Any) -> None:
    assert app.user_middleware[0].cls is OriginGuardMiddleware
    remote = create_app(
        load_settings({"VT_HOME": str(home)}),
        remote=RemoteConfig(name="pc", host="127.0.0.1", port=8765),
    )
    assert remote.user_middleware[0].cls is OriginGuardMiddleware


def test_json_routes_need_a_json_media_type(ui: TestClient) -> None:
    checked = 0
    for path, item in ui.app.openapi()["paths"].items():
        concrete = re.sub(r"\{[^}]+\}", "x", path)
        for method, op in item.items():
            content = op.get("requestBody", {}).get("content", {})
            if "application/json" not in content:
                continue
            checked += 1
            for headers in ({}, {"Content-Type": "text/plain"}):
                resp = ui.request(method.upper(), concrete, content=b"{}", headers=headers)
                assert resp.status_code == 422, (method, path, headers, resp.status_code)
    assert checked > 20


def test_no_route_turns_strict_content_type_off() -> None:
    found = subprocess.run(
        ["git", "grep", "-n", "strict_content_type", "vector_trading"],  # noqa: S607
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert found.returncode == 1, found.stdout
    assert found.stdout == ""


def test_a_bad_variable_raises(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VT_ALLOWED_HOSTS", "*.lan")
    with pytest.raises(ConfigError, match=r"'\*\.lan' is not an allowed host"):
        create_app(load_settings({"VT_HOME": str(home)}), web_dist=home / "no_ui")
    monkeypatch.setenv("VT_ALLOWED_HOSTS", "")
    monkeypatch.setenv("VT_ALLOWED_ORIGINS", "null")
    with pytest.raises(ConfigError, match="'null' is not an allowed origin"):
        create_app(load_settings({"VT_HOME": str(home)}), web_dist=home / "no_ui")


async def _echo(websocket: WebSocket) -> None:
    await websocket.accept()
    await websocket.send_text("hi")
    await websocket.close()


def _ws_app(rules: CallerRules) -> Any:
    inner = Starlette(routes=[WebSocketRoute("/api/v1/ws", _echo), WebSocketRoute("/ws", _echo)])
    return OriginGuardMiddleware(inner, rules=rules, remote=False)


LOCAL_RULES = CallerRules(
    check_names=True,
    names=frozenset({"localhost"}),
    origins=frozenset({"http://localhost:5173"}),
    check_reads=True,
)


@pytest.mark.parametrize(
    ("path", "headers"),
    [
        ("/ws", {"Origin": EVIL}),
        ("/ws", {"Host": REBOUND}),
        ("/api/v1/ws", {"Origin": EVIL}),
        ("/api/v1/ws", {"Sec-Fetch-Site": "cross-site"}),
        ("/api/v1/ws", {"Host": "localhost"}),
    ],
)
def test_a_refused_websocket_closes_with_1008(path: str, headers: dict[str, str]) -> None:
    with TestClient(_ws_app(LOCAL_RULES)) as client:
        with (
            pytest.raises(WebSocketDisconnect) as info,
            client.websocket_connect(WS + path, headers=headers),
        ):
            pass
        assert info.value.code == 1008


@pytest.mark.parametrize(
    ("path", "headers"),
    [
        ("/ws", {}),
        ("/ws", {"Sec-Fetch-Site": "cross-site"}),
        ("/api/v1/ws", {}),
        ("/api/v1/ws", {"Origin": "http://localhost:5173", "Sec-Fetch-Site": "same-site"}),
        ("/api/v1/ws", {"Host": "localhost", "X-Requested-By": "x"}),
        ("/api/v1/ws", {"Host": "localhost", "Sec-Fetch-Site": "same-origin"}),
    ],
)
def test_an_allowed_websocket_connects(path: str, headers: dict[str, str]) -> None:
    with (
        TestClient(_ws_app(LOCAL_RULES)) as client,
        client.websocket_connect(WS + path, headers=headers) as ws,
    ):
        assert ws.receive_text() == "hi"


def test_requested_by_needs_a_non_blank_value(ui: TestClient) -> None:
    host = ("Host", "localhost:8000")
    for marks, status in (
        ([], 403),
        ([" \t"], 403),
        ([""], 403),
        (["", "curl"], 200),
        (["curl"], 200),
    ):
        headers = [host, *(("X-Requested-By", mark) for mark in marks)]
        assert ui.get("/api/v1/runs", headers=headers).status_code == status, marks


# ---------------------------------------------------------------- logging


def test_one_value_is_logged_once(
    ui: TestClient, fresh_log: None, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="vector_trading.server"):
        for _ in range(2):
            ui.get("/healthz", headers={"Host": "once.example"})
    lines = [r.getMessage() for r in caplog.records if "refused" in r.getMessage()]
    assert lines == ["refused request: host_not_listed 'once.example'"]


def test_logging_stops_after_100_values(
    ui: TestClient, fresh_log: None, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="vector_trading.server"):
        for i in range(105):
            ui.get("/healthz", headers={"Host": f"h{i}.example"})
    lines = [r.getMessage() for r in caplog.records if r.name == "vector_trading.server"]
    assert len(lines) == 101
    assert lines[99] == "refused request: host_not_listed 'h99.example'"
    assert lines[100] == "further refused requests are not logged"
