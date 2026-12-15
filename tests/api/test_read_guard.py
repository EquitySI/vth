"""The read rule, as a gate over every route (Spec 26 section 4.7).

Every ``GET`` or ``HEAD`` under ``/api/`` in local mode is refused cross-site, so a new one is
covered with no edit here. The routes outside ``/api/`` are listed, and each must only serve: a
new one fails until a reviewer adds it here with a purity case.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.routing import Mount
from starlette.websockets import WebSocketDisconnect

from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.service import ConnectorService
from vector_trading.host import registry
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig
from vector_trading.server.routes import service as service_routes
from vector_trading.services import completion
from vector_trading.services.settings import load_settings
from vector_trading.ta import clear_custom

OUTSIDE_API = {
    "/healthz",
    "/openapi.json",
    "/docs",
    "/docs/oauth2-redirect",
    "/redoc",
    "/assets",
    "/plugins-static/{owner}/{name}/{version}/{path:path}",
    "/plugins-static/{name}/{version}/{path:path}",
    "/{path:path}",
    "/.well-known/oauth-protected-resource",
    "/.well-known/oauth-protected-resource/{rest:path}",
    "/.well-known/oauth-authorization-server",
    "/.well-known/oauth-authorization-server/{rest:path}",
}
SERVED = [
    "/healthz",
    "/openapi.json",
    "/docs",
    "/docs/oauth2-redirect",
    "/redoc",
    "/assets/app.js",
    "/",
    "/runs/some-run",
]
#: The OAuth discovery routes, as concrete paths: 404 JSON in both modes (Spec 38 section 7.3).
DISCOVERY = [
    "/.well-known/oauth-protected-resource",
    "/.well-known/oauth-protected-resource/x",
    "/.well-known/oauth-authorization-server",
    "/.well-known/oauth-authorization-server/x",
]
FETCH_SITES = {
    "cross-site": "fetch_site_cross_site",
    "same-site": "fetch_site_same_site",
    "none": "fetch_site_none",
    "bogus": "fetch_site_invalid",
}
NO_METADATA_HOSTS = ["192.168.1.5:8000", "localhost:8000", "0.0.0.0:8000", "[::ffff:7f00:1]:8000"]
CROSS = {"Sec-Fetch-Site": "cross-site"}

# A process-wide audit hook cannot be removed, so it records only while this flag is set.
_WATCH: dict[str, Any] = {"on": False, "events": []}


def _audit(event: str, args: tuple[Any, ...]) -> None:
    if not _WATCH["on"]:
        return
    if event in ("subprocess.Popen", "os.system", "os.exec", "os.posix_spawn"):
        _WATCH["events"].append((event, repr(args)[:200]))
    elif event == "socket.connect":
        address = args[1]
        host = address[0] if isinstance(address, tuple) else address
        if host not in ("127.0.0.1", "::1"):
            _WATCH["events"].append((event, repr(address)))


sys.addaudithook(_audit)


def _concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "x", path)


def _web_dist(home: Path) -> Path:
    dist = home / "web_dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>ui</title>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    return dist


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Any request through httpx's real transports fails the test."""
    calls: list[str] = []

    def refuse(self: Any, request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        raise AssertionError(f"outbound request: {request.method} {request.url}")

    async def refuse_async(self: Any, request: httpx.Request) -> httpx.Response:
        return refuse(self, request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", refuse_async)
    return calls


@pytest.fixture
def app(home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    monkeypatch.setattr(completion, "warm_up", lambda: None)
    monkeypatch.delenv("VT_SCHEDULER", raising=False)
    registry.clear()
    clear_custom()
    yield create_app(load_settings({"VT_HOME": str(home)}), web_dist=_web_dist(home))
    registry.clear()


@pytest.fixture
def ui(app: Any) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


def _api_reads(app: Any) -> list[str]:
    paths = []
    for ctx in iter_route_contexts(app.routes):
        methods = ctx.methods or set()
        if methods & {"GET", "HEAD"} and ctx.path.startswith("/api/"):
            paths.append(_concrete(ctx.path))
    return sorted(set(paths))


def _assert_read_refused(resp: httpx.Response, method: str, reason: str, value: str) -> None:
    assert resp.status_code == 403, (method, resp.request.url, resp.status_code)
    if method == "GET":
        error = resp.json()["error"]
        assert error["kind"] == "CROSS_SITE_REQUEST"
        assert error["details"] == {"reason": reason, "sec_fetch_site": value}


def test_every_api_read_is_refused_cross_site(ui: TestClient, no_network: list[str]) -> None:
    paths = _api_reads(ui.app)
    assert len(paths) >= 40
    for path in paths:
        for method in ("GET", "HEAD"):
            for site, reason in FETCH_SITES.items():
                resp = ui.request(
                    method, path, headers={"Host": "127.0.0.1:8000", "Sec-Fetch-Site": site}
                )
                _assert_read_refused(resp, method, reason, site)
            for host in NO_METADATA_HOSTS:
                resp = ui.request(method, path, headers={"Host": host})
                _assert_read_refused(resp, method, "no_fetch_metadata", "")
    assert no_network == []


def test_every_api_read_is_refused_under_a_root_path(app: Any, no_network: list[str]) -> None:
    """The router matches the path without ``root_path`` (``uvicorn --root-path``)."""
    with TestClient(app, root_path="/sub") as client:
        for path in _api_reads(app):
            for method in ("GET", "HEAD"):
                resp = client.request(method, f"/sub{path}", headers=CROSS)
                _assert_read_refused(resp, method, "fetch_site_cross_site", "cross-site")
        # Positive control: the server's own page reads through the same prefix.
        resp = client.get("/sub/api/v1/runs", headers={"Sec-Fetch-Site": "same-origin"})
        assert resp.status_code == 200, resp.text
        assert resp.json()["runs"] == []
    assert no_network == []


def test_a_cross_site_read_is_refused_when_the_app_is_mounted(app: Any) -> None:
    client = TestClient(Starlette(routes=[Mount("/vt", app=app)]))
    resp = client.get("/vt/api/v1/runs", headers=CROSS)
    _assert_read_refused(resp, "GET", "fetch_site_cross_site", "cross-site")


def test_a_cross_site_websocket_is_refused_under_a_root_path(app: Any) -> None:
    headers = {"Host": "127.0.0.1:8000", **CROSS}
    with (
        TestClient(app, root_path="/sub") as client,
        pytest.raises(WebSocketDisconnect) as closed,
        client.websocket_connect("/sub/api/v1/runs", headers=headers),
    ):
        pass
    assert closed.value.code == 1008


def test_the_routes_outside_api_are_listed(app: Any) -> None:
    outside = set()
    for ctx in iter_route_contexts(app.routes):
        path = ctx.path
        if path.startswith("/api/"):
            continue
        if isinstance(ctx.route, Mount) or (ctx.methods or set()) & {"GET", "HEAD"}:
            outside.add(path)
    assert outside == OUTSIDE_API


def _snapshot(home: Path) -> dict[Path, tuple[int, int]]:
    files = [p for p in home.rglob("*") if p.is_file()]
    return {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in files}


def test_the_routes_outside_api_only_serve(
    ui: TestClient, home: Path, no_network: list[str]
) -> None:
    before = _snapshot(home)
    _WATCH["events"] = []
    _WATCH["on"] = True
    try:
        answers = {path: ui.get(path, headers=CROSS).status_code for path in [*SERVED, *DISCOVERY]}
    finally:
        _WATCH["on"] = False
    assert answers == {**dict.fromkeys(SERVED, 200), **dict.fromkeys(DISCOVERY, 404)}
    assert _WATCH["events"] == []
    assert no_network == []
    assert _snapshot(home) == before


def test_the_audit_hook_sees_a_process(tmp_path: Path) -> None:
    """Positive control for the purity case."""
    import subprocess

    _WATCH["events"] = []
    _WATCH["on"] = True
    try:
        subprocess.run([sys.executable, "-c", "pass"], check=True)
    finally:
        _WATCH["on"] = False
    assert [e for e, _ in _WATCH["events"]] == ["subprocess.Popen"]


def test_a_cross_site_read_reaches_no_account(
    home: Path, ui: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ui.app.state.connectors = ConnectorService(home, connectors={"fake": FakeConnector})
    base = "/api/v1/connectors/accounts"
    added = ui.post(
        base,
        json={"connector": "fake", "account": "a", "fields": {"api_key": "k", "api_secret": "s"}},
    )
    assert added.status_code == 200, added.text
    authed = ui.post(f"{base}/fake/a/auth", json={"fields": {}})
    assert authed.status_code == 200, authed.text
    files = list(home.rglob("fake-a.enc"))
    assert len(files) == 1
    stored = files[0].read_bytes()

    calls: list[str] = []
    original = ConnectorService.account_snapshot

    async def snapshot(self: ConnectorService, target: str) -> dict[str, Any]:
        calls.append(target)
        return await original(self, target)

    monkeypatch.setattr(ConnectorService, "account_snapshot", snapshot)
    resp = ui.get(f"{base}/fake/a/account", headers=CROSS)
    assert resp.status_code == 403
    assert resp.json()["error"]["kind"] == "CROSS_SITE_REQUEST"
    assert calls == []
    assert files[0].read_bytes() == stored
    # Positive control: the same read from the server's own page runs the handler.
    resp = ui.get(f"{base}/fake/a/account", headers={"Sec-Fetch-Site": "same-origin"})
    assert resp.status_code == 200, resp.text
    assert calls == ["fake:a"]


def test_a_cross_site_read_checks_no_update(
    ui: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[bool] = []

    def check_update(http: Any, force: bool = False, include_prerelease: bool = False) -> Any:
        calls.append(force)
        raise AssertionError("the update check ran")

    monkeypatch.setattr(service_routes.updater, "check_update", check_update)
    resp = ui.get("/api/v1/system/update?force=true", headers=CROSS)
    assert resp.status_code == 403
    assert calls == []


@pytest.mark.parametrize(
    "headers",
    [
        {"Sec-Fetch-Site": "same-origin", "Host": "127.0.0.1:8000"},
        {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"},
        {"Sec-Fetch-Site": "same-origin", "Host": "192.168.1.5:8000"},
        {"Host": "127.0.0.1:8000"},
        {"Host": "127.0.0.2:8000"},
        {"Host": "[::1]:8000"},
        {"X-Requested-By": "x", "Host": "192.168.1.5:8000"},
        {"X-Requested-By": "x", "Host": "localhost:8000"},
        {"Origin": "http://localhost:5173", "Sec-Fetch-Site": "same-site"},
    ],
)
def test_reads_that_pass(ui: TestClient, headers: dict[str, str]) -> None:
    resp = ui.get("/api/v1/runs", headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["runs"] == []


def test_what_the_vite_proxy_forwards(ui: TestClient) -> None:
    host = {"Host": "127.0.0.1:8000"}
    assert (
        ui.get("/api/v1/runs", headers={**host, "Sec-Fetch-Site": "same-origin"}).status_code == 200
    )
    assert (
        ui.get("/api/v1/runs", headers={**host, "Sec-Fetch-Site": "cross-site"}).status_code == 403
    )


def test_refusal_bodies(ui: TestClient) -> None:
    resp = ui.get("/api/v1/runs", headers={"Host": "localhost:8000"})
    error = resp.json()["error"]
    assert error["details"] == {"reason": "no_fetch_metadata", "sec_fetch_site": ""}
    assert error["message"] == (
        "a read of /api/ needs the header X-Requested-By (any value), "
        "or a call to 127.0.0.1 or [::1]"
    )
    resp = ui.get(
        "/api/v1/runs", headers=[("Sec-Fetch-Site", "cross-site"), ("Sec-Fetch-Site", "none")]
    )
    error = resp.json()["error"]
    assert error["details"] == {
        "reason": "fetch_site_invalid",
        "sec_fetch_site": "cross-site, none",
    }
    assert error["message"] == "the Sec-Fetch-Site header is not one valid value"
    resp = ui.get("/api/v1/runs", headers=CROSS)
    assert resp.json()["error"]["message"] == (
        "this server takes no reads of /api/ from other sites or from the address bar; "
        "use the web UI or /docs on this server"
    )


def test_every_remote_read_needs_a_token(home: Path) -> None:
    app = create_app(
        load_settings({"VT_HOME": str(home)}),
        remote=RemoteConfig(name="pc", host="127.0.0.1", port=8765),
    )
    reads = sorted(
        {
            _concrete(ctx.path)
            for ctx in iter_route_contexts(app.routes)
            if "GET" in (ctx.methods or set()) and ctx.path != "/healthz"
        }
    )
    assert "/api/v1/remote/me" in reads and "/api/v1/cli/commands" in reads
    assert set(DISCOVERY) <= set(reads)
    with TestClient(app) as client:
        for path in reads:
            if path in DISCOVERY:
                continue
            assert client.get(path, headers=CROSS).status_code == 401, path
        for path in DISCOVERY:
            resp = client.get(path, headers=CROSS)
            assert resp.status_code == 404, path
            assert resp.headers["content-type"] == "application/json"
            assert resp.json()["error"]["kind"] == "NOT_FOUND"
