"""The export key check and CORS on export paths, local and remote (Spec 38 section 5).

Probe routes exist only here: the test puts them ahead of the app's own routes.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import anyio
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from test_remote_auth import _pair_device

from vector_trading.host import registry
from vector_trading.server import origin_guard
from vector_trading.server.app import create_app
from vector_trading.server.export_auth import (
    EVENTS_PATH,
    ExportAuth,
    FailureLimiter,
    get_key_store,
    require_key,
)
from vector_trading.server.remote import RemoteConfig
from vector_trading.services.export_keys import ExportKey, KeyStore, export_dir
from vector_trading.services.remote import remote_dir
from vector_trading.services.settings import load_settings
from vector_trading.ta import clear_custom

PROBE = "/api/v1/export/probe"
APP_ORIGIN = "https://app.example"
OTHER_ORIGIN = "https://other.example"
UNLISTED = "https://evil.example"
NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
WRONG = "vtk_" + "w" * 43


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


@dataclass
class Setup:
    app: Any
    home: Path
    clock: Clock
    keys: dict[str, str]

    @property
    def auth(self) -> ExportAuth:
        auth: ExportAuth = self.app.state.export_auth
        return auth

    def key_file(self) -> Path:
        return export_dir(self.home) / "keys.sqlite3"


def _add_probes(app: FastAPI) -> None:
    async def probe(key: ExportKey = Depends(require_key)) -> dict[str, str]:
        return {"id": key.id}

    before = len(app.router.routes)
    app.router.add_api_route(PROBE, probe, methods=["GET", "POST"])
    app.router.add_api_route(EVENTS_PATH, probe, methods=["GET", "POST"])
    added = app.router.routes[before:]
    del app.router.routes[before:]
    app.router.routes[0:0] = added


def _build(home: Path, remote: bool, keys: bool = True) -> Setup:
    registry.clear()
    clear_custom()
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    config = RemoteConfig(name="pc", host="127.0.0.1", port=8765) if remote else None
    app = create_app(settings, web_dist=home / "no_ui", remote=config)
    _add_probes(app)
    clock = Clock()
    auth = ExportAuth(export_dir(home) / "keys.sqlite3", now=lambda: NOW, monotonic=clock)
    app.state.export_auth = auth
    for middleware in app.user_middleware:
        if "auth" in middleware.kwargs:
            middleware.kwargs["auth"] = auth
    plain: dict[str, str] = {}
    if keys:
        store = KeyStore(export_dir(home) / "keys.sqlite3")
        _, plain["app"] = store.create("app", None, [APP_ORIGIN], None, NOW)
        _, plain["other"] = store.create("other", None, [OTHER_ORIGIN], None, NOW)
        _, plain["plain"] = store.create("plain", None, [], NOW + timedelta(days=2), NOW)
        revoked, plain["revoked"] = store.create("revoked", None, [], None, NOW)
        store.revoke(revoked.id, NOW)
    return Setup(app, home, clock, plain)


@pytest.fixture(params=["local", "remote"])
def mode(request: pytest.FixtureRequest) -> str:
    return str(request.param)


@pytest.fixture
def setup(tmp_path: Path, mode: str) -> Iterator[Setup]:
    built = _build(tmp_path, mode == "remote")
    yield built
    registry.clear()


@pytest.fixture
def client(setup: Setup) -> Iterator[TestClient]:
    with TestClient(setup.app) as c:
        yield c


def _bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def _error(resp: Any) -> dict[str, Any]:
    error: dict[str, Any] = resp.json()["error"]
    return error


def _without_id(resp: Any) -> dict[str, Any]:
    error = dict(_error(resp))
    assert error.pop("request_id").startswith("q_")
    return error


# ---------------------------------------------------------------- the key


def test_no_key_is_401(client: TestClient) -> None:
    resp = client.get(PROBE)
    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == "Bearer"
    assert _without_id(resp) == {
        "kind": "EXPORT_KEY_REQUIRED",
        "message": "an export key is required; create one with: vth export keys create NAME",
        "details": {},
        "problems": [],
    }


def test_bad_revoked_and_expired_keys_get_one_answer(setup: Setup, client: TestClient) -> None:
    answers = []
    for key in (WRONG, "not-a-key", setup.keys["revoked"], "vtk_short", ""):
        answers.append(client.get(PROBE, headers=_bearer(key)))
    setup.auth.now = lambda: NOW + timedelta(days=3)
    answers.append(client.get(PROBE, headers=_bearer(setup.keys["plain"])))
    for resp in answers:
        assert resp.status_code == 401
        assert resp.headers["www-authenticate"] == "Bearer"
        assert _without_id(resp) == {
            "kind": "EXPORT_KEY_INVALID",
            "message": "the export key is not valid",
            "details": {},
            "problems": [],
        }


@pytest.mark.parametrize(
    "headers",
    [
        [("authorization", "Basic abc")],
        [("authorization", "Bearer")],
        [("authorization", "Bearer ")],
        [("authorization", "Token x")],
    ],
)
def test_a_malformed_authorization_header_is_an_invalid_key(
    client: TestClient, headers: list[tuple[str, str]]
) -> None:
    resp = client.get(PROBE, headers=headers)
    assert resp.status_code == 401
    assert _error(resp)["kind"] == "EXPORT_KEY_INVALID"


def test_a_repeated_authorization_header_is_an_invalid_key(
    setup: Setup, client: TestClient
) -> None:
    key = setup.keys["plain"]
    resp = client.get(
        PROBE, headers=[("authorization", f"Bearer {key}"), ("authorization", f"Bearer {key}")]
    )
    assert resp.status_code == 401
    assert _error(resp)["kind"] == "EXPORT_KEY_INVALID"


@pytest.mark.parametrize("scheme", ["Bearer", "bearer", "BEARER"])
def test_a_header_key_opens_the_probe(setup: Setup, client: TestClient, scheme: str) -> None:
    resp = client.post(
        PROBE,
        headers={"Authorization": f"{scheme} {setup.keys['plain']}", "User-Agent": "probe/1"},
    )
    assert resp.status_code == 200, resp.text
    store = get_key_store(setup.app)
    assert store is not None
    key = next(k for k in store.list() if k.name == "plain")
    assert resp.json() == {"id": key.id}
    uses = store.uses(key.id)
    assert [(u.ip, u.origin, u.user_agent, u.route) for u in uses] == [
        ("testclient", "", "probe/1", PROBE)
    ]
    assert all(setup.keys["plain"] not in str(u) for u in uses)


def test_a_query_key_on_the_probe_is_400(setup: Setup, client: TestClient) -> None:
    for method, path in [("GET", PROBE), ("POST", PROBE), ("POST", EVENTS_PATH)]:
        resp = client.request(method, path, params={"key": setup.keys["plain"]})
        assert resp.status_code == 400
        assert _without_id(resp) == {
            "kind": "KEY_IN_URL_REFUSED",
            "message": "send the key in the Authorization header",
            "details": {},
            "problems": [],
        }
        assert setup.keys["plain"] not in resp.text


def test_a_percent_encoded_key_name_is_a_query_key(setup: Setup, client: TestClient) -> None:
    resp = client.get(f"{PROBE}?%6Bey={setup.keys['plain']}")
    assert resp.status_code == 400
    assert _error(resp)["kind"] == "KEY_IN_URL_REFUSED"


def test_a_query_key_opens_get_events(setup: Setup, client: TestClient) -> None:
    resp = client.get(EVENTS_PATH, params={"key": setup.keys["plain"]})
    assert resp.status_code == 200, resp.text
    resp = client.get(EVENTS_PATH, params={"key": WRONG})
    assert resp.status_code == 401


def test_header_and_query_keys(setup: Setup, client: TestClient) -> None:
    plain = setup.keys["plain"]
    same = client.get(EVENTS_PATH, params={"key": plain}, headers=_bearer(plain))
    assert same.status_code == 200
    for params, headers in [
        ({"key": plain}, _bearer(setup.keys["app"])),
        ({"key": WRONG}, _bearer(plain)),
        ([("key", plain), ("key", plain)], {}),
        ([("key", plain), ("key", WRONG)], {}),
    ]:
        resp = client.get(EVENTS_PATH, params=params, headers=headers)
        assert resp.status_code == 400
        assert _without_id(resp) == {
            "kind": "EXPORT_KEY_CONFLICT",
            "message": "the key in the URL and the key in the Authorization header differ",
            "details": {},
            "problems": [],
        }
        assert plain not in resp.text


# ---------------------------------------------------------------- origins and CORS


def test_a_foreign_origin_not_on_the_key_is_403(setup: Setup, client: TestClient) -> None:
    resp = client.get(PROBE, headers={**_bearer(setup.keys["app"]), "Origin": OTHER_ORIGIN})
    assert resp.status_code == 403
    assert _without_id(resp) == {
        "kind": "ORIGIN_NOT_ALLOWED",
        "message": f"this key does not allow requests from pages on {OTHER_ORIGIN}",
        "details": {"origin": OTHER_ORIGIN},
        "problems": [],
    }
    # The other key lists the origin, so CORS lets the page read the refusal.
    assert resp.headers["access-control-allow-origin"] == OTHER_ORIGIN
    assert "access-control-allow-credentials" not in resp.headers


def test_an_origin_no_key_lists_is_403_before_the_key_is_read(
    setup: Setup, client: TestClient
) -> None:
    resp = client.get(PROBE, headers={**_bearer(setup.keys["plain"]), "Origin": UNLISTED})
    assert resp.status_code == 403
    assert _without_id(resp) == {
        "kind": "ORIGIN_NOT_ALLOWED",
        "message": f"no export key allows requests from pages on {UNLISTED}",
        "details": {"origin": UNLISTED},
        "problems": [],
    }
    assert "access-control-allow-origin" not in resp.headers
    for _ in range(20):
        resp = client.post(PROBE, headers={**_bearer(WRONG), "Origin": UNLISTED})
        assert resp.status_code == 403
    assert len(setup.auth.limiter) == 0
    resp = client.get(PROBE, headers=_bearer(setup.keys["plain"]))
    assert resp.status_code == 200
    store = get_key_store(setup.app)
    assert store is not None
    assert all(u.origin != UNLISTED for k in store.list() for u in store.uses(k.id))


def test_a_listed_origin_on_its_key_gets_cors(setup: Setup, client: TestClient) -> None:
    resp = client.get(PROBE, headers={**_bearer(setup.keys["app"]), "Origin": APP_ORIGIN})
    assert resp.status_code == 200, resp.text
    assert resp.headers["access-control-allow-origin"] == APP_ORIGIN
    assert resp.headers["vary"] == "Origin"
    assert resp.headers["access-control-expose-headers"] == "mcp-protocol-version"
    assert "access-control-allow-credentials" not in resp.headers
    store = get_key_store(setup.app)
    assert store is not None
    key = next(k for k in store.list() if k.name == "app")
    assert [u.origin for u in store.uses(key.id)] == [APP_ORIGIN]


def test_an_origin_is_matched_as_the_guard_reads_it(setup: Setup, client: TestClient) -> None:
    resp = client.get(
        PROBE, headers={**_bearer(setup.keys["app"]), "Origin": "HTTPS://APP.example:443"}
    )
    assert resp.status_code == 200
    assert resp.headers["access-control-allow-origin"] == APP_ORIGIN


def test_preflight_allowed(client: TestClient) -> None:
    resp = client.options(
        PROBE,
        headers={
            "Origin": APP_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert resp.status_code == 204
    assert resp.headers["access-control-allow-origin"] == APP_ORIGIN
    assert resp.headers["access-control-allow-methods"] == "GET, POST, OPTIONS"
    assert resp.headers["access-control-allow-headers"] == (
        "authorization, content-type, accept, last-event-id, mcp-protocol-version, mcp-method, "
        "mcp-name"
    )
    assert resp.headers["access-control-max-age"] == "600"
    assert resp.headers["vary"] == "Origin"
    assert "access-control-allow-credentials" not in resp.headers
    assert resp.content == b""


def test_preflight_refused(setup: Setup, client: TestClient) -> None:
    resp = client.options(
        PROBE, headers={"Origin": UNLISTED, "Access-Control-Request-Method": "POST"}
    )
    assert resp.status_code == 403
    assert _without_id(resp) == {
        "kind": "ORIGIN_NOT_ALLOWED",
        "message": f"no export key allows requests from pages on {UNLISTED}",
        "details": {"origin": UNLISTED},
        "problems": [],
    }
    assert not any(h.startswith("access-control-") for h in resp.headers)
    assert len(setup.auth.limiter) == 0


def test_a_preflight_outside_the_prefix_is_unchanged(client: TestClient, mode: str) -> None:
    resp = client.options(
        "/api/v1/cli", headers={"Origin": APP_ORIGIN, "Access-Control-Request-Method": "POST"}
    )
    assert resp.status_code == 403
    assert _error(resp)["details"] == {"reason": "origin_not_listed", "origin": APP_ORIGIN}
    assert not any(h.startswith("access-control-") for h in resp.headers)


def test_a_revoked_key_drops_its_origin_within_the_cache_time(setup: Setup) -> None:
    store = KeyStore(setup.key_file())
    with TestClient(setup.app) as client:
        headers = {**_bearer(setup.keys["app"]), "Origin": APP_ORIGIN}
        assert client.get(PROBE, headers=headers).status_code == 200
        store.revoke("app", NOW)
        resp = client.get(PROBE, headers=headers)
        assert resp.status_code == 401  # cached origins, but the key no longer verifies
        setup.clock.t += 2.0
        resp = client.get(PROBE, headers=headers)
        assert resp.status_code == 403
        assert _error(resp)["message"].startswith("no export key allows")


# ---------------------------------------------------------------- the failure limit


def test_ten_failures_give_429(setup: Setup, client: TestClient) -> None:
    for _ in range(10):
        assert client.get(PROBE, headers=_bearer(WRONG)).status_code == 401
    resp = client.get(PROBE, headers=_bearer(setup.keys["plain"]))
    assert resp.status_code == 429
    assert resp.headers["retry-after"] == "60"
    assert _without_id(resp) == {
        "kind": "EXPORT_RATE_LIMITED",
        "message": "too many invalid export keys from this address; try again in 60 s",
        "details": {"retry_after": "60"},
        "problems": [],
    }
    setup.clock.t += 59.5
    assert client.get(PROBE, headers=_bearer(setup.keys["plain"])).status_code == 429
    setup.clock.t += 0.5
    assert client.get(PROBE, headers=_bearer(setup.keys["plain"])).status_code == 200


def test_failures_outside_the_window_do_not_lock(setup: Setup, client: TestClient) -> None:
    for _ in range(9):
        assert client.get(PROBE, headers=_bearer(WRONG)).status_code == 401
    setup.clock.t += 61.0
    for _ in range(9):
        assert client.get(PROBE, headers=_bearer(WRONG)).status_code == 401
    assert client.get(PROBE, headers=_bearer(setup.keys["plain"])).status_code == 200


def test_forwarded_headers_do_not_change_the_address(setup: Setup, client: TestClient) -> None:
    for i in range(10):
        headers = {
            **_bearer(WRONG),
            "X-Forwarded-For": f"10.0.0.{i}",
            "Forwarded": f"for=10.0.1.{i}",
            "X-Real-IP": f"10.0.2.{i}",
        }
        assert client.get(PROBE, headers=headers).status_code == 401
    assert client.get(PROBE, headers=_bearer(setup.keys["plain"])).status_code == 429


@pytest.mark.parametrize(
    "sites", [["cross-site"], ["same-site"], ["none"], ["bogus"], ["same-origin", "same-origin"]]
)
def test_cross_site_failures_by_fetch_metadata_are_not_counted(
    setup: Setup, client: TestClient, sites: list[str]
) -> None:
    headers = [("authorization", f"Bearer {WRONG}")] + [("sec-fetch-site", s) for s in sites]
    for _ in range(20):
        assert client.post(PROBE, headers=headers).status_code == 401
    assert len(setup.auth.limiter) == 0
    assert client.get(PROBE, headers=_bearer(setup.keys["plain"])).status_code == 200


@pytest.mark.parametrize(
    "extra",
    [
        [],
        [("sec-fetch-site", "same-origin")],
        [("sec-fetch-site", "cross-site"), ("origin", APP_ORIGIN)],
    ],
)
def test_failures_without_cross_site_fetch_metadata_are_counted(
    setup: Setup, client: TestClient, extra: list[tuple[str, str]]
) -> None:
    headers = [("authorization", f"Bearer {WRONG}"), *extra]
    for _ in range(10):
        assert client.post(PROBE, headers=headers).status_code == 401
    assert client.get(PROBE, headers=_bearer(setup.keys["plain"])).status_code == 429


def test_the_limiter_forgets_what_is_over() -> None:
    clock = Clock()
    limiter = FailureLimiter(clock=clock, max_addresses=100)
    for i in range(1000):
        limiter.failure(f"10.0.{i // 256}.{i % 256}")
    assert len(limiter) == 100
    clock.t += 61.0
    limiter.failure("192.0.2.1")
    assert len(limiter) == 1
    for _ in range(10):
        limiter.failure("192.0.2.2")
    assert limiter.retry_after("192.0.2.2") == 60
    clock.t += 60.0
    assert limiter.retry_after("192.0.2.2") == 0
    limiter.failure("192.0.2.3")
    assert len(limiter) == 1


# ---------------------------------------------------------------- no key file


def test_no_request_creates_the_key_file(tmp_path: Path, mode: str) -> None:
    built = _build(tmp_path, mode == "remote", keys=False)
    path = built.key_file()
    with TestClient(built.app) as client:
        assert get_key_store(built.app) is None
        cases = [
            ("GET", PROBE, {}, 401),
            ("POST", PROBE, _bearer(WRONG), 401),
            ("GET", EVENTS_PATH, {}, 401),
            ("GET", f"{EVENTS_PATH}?key={WRONG}", {}, 401),
            ("GET", PROBE, {"Origin": UNLISTED}, 403),
            ("POST", PROBE, {**_bearer(WRONG), "Origin": UNLISTED}, 403),
            ("OPTIONS", PROBE, {"Origin": UNLISTED, "Access-Control-Request-Method": "GET"}, 403),
            ("GET", "/api/v1/export/other", _bearer(WRONG), 401),
        ]
        for method, url, headers, status in cases:
            resp = client.request(method, url, headers=headers)
            assert resp.status_code == status, (method, url, resp.status_code)
            assert not path.exists()
        assert get_key_store(built.app) is None
        KeyStore(path).create("late", None, [], None, NOW)
        assert get_key_store(built.app) is not None
    registry.clear()


# ---------------------------------------------------------------- outside the prefix


def test_an_export_key_from_a_foreign_origin_does_not_open_cli(
    setup: Setup, client: TestClient
) -> None:
    resp = client.post(
        "/api/v1/cli",
        json={"argv": ["runs", "list"]},
        headers={**_bearer(setup.keys["app"]), "Origin": APP_ORIGIN},
    )
    assert resp.status_code == 403
    assert _error(resp)["details"] == {"reason": "origin_not_listed", "origin": APP_ORIGIN}


@pytest.mark.parametrize(
    "path", ["/api/v1/exportx", "/api/v1/export", "/API/v1/export/probe", "/api/v1/Export/probe"]
)
def test_near_misses_get_the_guards_answer(client: TestClient, path: str) -> None:
    resp = client.get(path, headers={"Origin": APP_ORIGIN})
    assert resp.status_code == 403
    assert _error(resp)["details"] == {"reason": "origin_not_listed", "origin": APP_ORIGIN}


@pytest.mark.parametrize(
    ("origins", "reason"),
    [
        (["null"], "origin_null"),
        ([APP_ORIGIN, APP_ORIGIN], "origin_repeated"),
        (["https://app.example/x"], "origin_malformed"),
        (["app.example"], "origin_malformed"),
    ],
)
def test_bad_origins_on_export_paths_get_the_guards_403(
    setup: Setup, client: TestClient, origins: list[str], reason: str
) -> None:
    headers = [("authorization", f"Bearer {setup.keys['app']}")]
    headers += [("origin", o) for o in origins]
    resp = client.get(PROBE, headers=headers)
    assert resp.status_code == 403
    error = _error(resp)
    assert error["kind"] == "ORIGIN_NOT_ALLOWED"
    assert error["details"]["reason"] == reason
    assert setup.keys["app"] not in resp.text


def test_a_trailing_slash_gets_the_key_check_without_running_the_route(
    setup: Setup, client: TestClient
) -> None:
    resp = client.get(PROBE + "/", headers={"Origin": APP_ORIGIN}, follow_redirects=False)
    assert resp.status_code == 401
    assert _error(resp)["kind"] == "EXPORT_KEY_REQUIRED"
    store = setup.auth.get_key_store()
    assert store is not None
    assert all(not store.uses(k.id) for k in store.list())


# ---------------------------------------------------------------- raw ASGI


async def _raw(
    app: Any,
    path: str,
    headers: list[tuple[bytes, bytes]],
    kind: str = "http",
    method: str = "POST",
    root_path: str = "",
    raw_path: bytes | None = None,
) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []
    messages = [{"type": "http.request", "body": b"", "more_body": False}]
    if kind == "websocket":
        messages = [{"type": "websocket.connect"}]

    async def receive() -> dict[str, Any]:
        if messages:
            return messages.pop(0)
        return {"type": "http.disconnect" if kind == "http" else "websocket.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    scope: dict[str, Any] = {
        "type": kind,
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "scheme": "http" if kind == "http" else "ws",
        "path": path,
        "raw_path": raw_path if raw_path is not None else path.encode(),
        "root_path": root_path,
        "query_string": b"",
        "headers": [(b"host", b"127.0.0.1"), *headers],
        "client": ("127.0.0.1", 5000),
        "server": ("127.0.0.1", 8765),
    }
    if kind == "http":
        scope["method"] = method
    await app(scope, receive, send)
    return sent


def _status(sent: list[dict[str, Any]]) -> int:
    return int(sent[0]["status"])


def test_a_websocket_on_the_prefix_is_judged_as_elsewhere(setup: Setup) -> None:
    sent = anyio.run(_raw, setup.app, PROBE, [(b"origin", APP_ORIGIN.encode())], "websocket")
    assert sent == [{"type": "websocket.close", "code": 1008}]


def test_dot_segments_reach_no_route_outside_the_prefix(setup: Setup) -> None:
    headers = [(b"origin", APP_ORIGIN.encode()), (b"content-type", b"application/json")]
    sent = anyio.run(_raw, setup.app, "/api/v1/export/../cli", headers)
    assert _status(sent) == 401
    assert json.loads(sent[1]["body"])["error"]["kind"] == "EXPORT_KEY_REQUIRED"


def test_a_percent_encoded_prefix_is_judged_on_the_decoded_path(setup: Setup) -> None:
    """A server decodes ``/api/v1/%65xport/probe`` into ``path``; the key check decides."""
    sent = anyio.run(
        lambda: _raw(
            setup.app,
            PROBE,
            [(b"origin", APP_ORIGIN.encode())],
            raw_path=b"/api/v1/%65xport/probe",
        )
    )
    assert _status(sent) == 401
    assert json.loads(sent[1]["body"])["error"]["kind"] == "EXPORT_KEY_REQUIRED"


# ---------------------------------------------------------------- remote mode


def _audit(home: Path) -> list[dict[str, Any]]:
    path = remote_dir(home) / "audit.log"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def test_remote_an_export_key_opens_the_probe_only(tmp_path: Path) -> None:
    built = _build(tmp_path, remote=True)
    with TestClient(built.app) as client:
        _device, token = _pair_device(client, built.app)
        before = len(_audit(tmp_path))
        key = built.keys["plain"]
        assert client.get(PROBE, headers=_bearer(key)).status_code == 200
        assert client.get(PROBE).status_code == 401
        assert client.get(PROBE, headers={"Origin": UNLISTED}).status_code == 403
        assert _audit(tmp_path)[before:] == []

        resp = client.post("/api/v1/cli", json={"argv": ["runs", "list"]}, headers=_bearer(key))
        assert resp.status_code == 401
        assert _error(resp)["kind"] == "UNAUTHORIZED"
        assert client.get("/api/v1/remote/me", headers=_bearer(key)).status_code == 401

        resp = client.get(PROBE, headers=_bearer(token))
        assert resp.status_code == 401
        assert _error(resp)["kind"] == "EXPORT_KEY_INVALID"
        assert client.get("/api/v1/remote/me", headers=_bearer(token)).status_code == 200
        assert key not in (remote_dir(tmp_path) / "audit.log").read_text()
    registry.clear()


@pytest.mark.parametrize(
    "path", ["/.well-known/oauth-protected-resource", "/.well-known/oauth-authorization-server"]
)
def test_remote_discovery_paths_need_no_device_token(tmp_path: Path, path: str) -> None:
    built = _build(tmp_path, remote=True)
    with TestClient(built.app) as client:
        before = len(_audit(tmp_path))
        resp = client.get(path)
        assert resp.status_code == 404
        assert _audit(tmp_path)[before:] == []
    registry.clear()


def test_remote_under_the_export_root_path_the_gateway_needs_a_device_token(
    tmp_path: Path,
) -> None:
    built = _build(tmp_path, remote=True)
    sent = anyio.run(
        lambda: _raw(
            built.app,
            "/api/v1/export/api/v1/cli",
            [(b"content-type", b"application/json")],
            root_path="/api/v1/export",
        )
    )
    assert _status(sent) == 401
    assert json.loads(sent[1]["body"])["error"]["kind"] == "UNAUTHORIZED"
    registry.clear()


def test_a_deferred_request_is_not_logged_as_a_refusal(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    fresh = origin_guard._RefusalLog()
    monkeypatch.setattr(origin_guard, "_REFUSALS", fresh)
    client.get(PROBE, headers={"Origin": UNLISTED})
    assert fresh._seen == set()
