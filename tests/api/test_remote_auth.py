"""Tests for remote mode authentication, route table, reduced healthz, and token rules (Spec 30 §3.2, §8.1)."""

from __future__ import annotations

import asyncio
import contextlib
import http.client
import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

from vector_trading.server.app import create_app
from vector_trading.server.remote import (
    UNAUTH_MSG,
    RemoteAuthMiddleware,
    RemoteConfig,
    RemoteState,
)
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
                == "a valid device token is required; pair this phone again with: vth remote pair"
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

        # Next request with this token gets 401, saying the device was revoked (UX11-02)
        next_resp = client.get("/api/v1/remote/me", headers=headers)
        assert next_resp.status_code == 401
        assert next_resp.json()["error"]["kind"] == "DEVICE_REVOKED"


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


# -- the exact header form (Spec 30 §3.2): one space, the whole rest is the token ------------------

ME = "/api/v1/remote/me"

# Each form holds ``{token}`` and is filled with a freshly paired token, so no test id or failure
# message shows a token.
ASCII_MALFORMED_FORMS = [
    pytest.param("Bearer  {token}", id="two-spaces"),
    pytest.param("Bearer\t{token}", id="tab"),
    pytest.param("Bearer \t{token}", id="space-tab"),
    pytest.param("Bearer {token} ", id="trailing-space"),
    pytest.param(" Bearer {token}", id="leading-space"),
    pytest.param("Bearer {token}\t", id="trailing-tab"),
    pytest.param("Bearer {token}\n", id="trailing-newline"),
    pytest.param("Bearer {token}\x0b", id="trailing-vt"),
    pytest.param("Bearer {token}\x0c", id="trailing-ff"),
    pytest.param("Bearer {token}\x1f", id="trailing-us"),
    pytest.param("Bearer {token}{token}", id="token-twice"),
    pytest.param("Bearer {token} x", id="token-then-word"),
    pytest.param("Bearer", id="scheme-only"),
    pytest.param("Bearer ", id="scheme-and-space"),
]

# Characters above 0x7f that ``str.strip()`` removes. The test client sends header values as
# UTF-8, so these reach the middleware byte for byte only when a test calls it directly.
LATIN1_MALFORMED_FORMS = [
    pytest.param("Bearer {token}\xa0", id="trailing-nbsp"),
    pytest.param("Bearer {token}\x85", id="trailing-nel"),
    pytest.param("\xa0Bearer {token}", id="leading-nbsp"),
    pytest.param("Bearer\xa0{token}", id="nbsp-separator"),
]

ACCEPTED_FORMS = [
    pytest.param("Bearer {token}", id="Bearer"),
    pytest.param("bearer {token}", id="bearer"),
    pytest.param("BEARER {token}", id="BEARER"),
]


def _remote_app(tmp_path: Path) -> Any:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    return create_app(settings, remote=cfg)


def _audit_lines(tmp_path: Path) -> list[dict[str, Any]]:
    path = tmp_path / "remote" / "audit.log"
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _header(form: str, token: str) -> bytes:
    return form.format(token=token).encode("latin-1")


class _LookupSpy:
    """Counts the store lookups and answers them with the real store."""

    def __init__(self, lookup: Callable[[str], Any]) -> None:
        self.lookup = lookup
        self.calls = 0

    def __call__(self, token: str) -> Any:
        self.calls += 1
        return self.lookup(token)


def _spy_on_lookup(app: Any, monkeypatch: pytest.MonkeyPatch) -> _LookupSpy:
    state: RemoteState = app.state.remote
    spy = _LookupSpy(state.store.device_for_token)
    monkeypatch.setattr(state.store, "device_for_token", spy)
    return spy


def _assert_unauthorized(resp: Any) -> None:
    assert resp.status_code == 401
    assert resp.headers.get("www-authenticate") == "Bearer"
    body = resp.json()
    assert body["error"]["kind"] == "UNAUTHORIZED"
    assert body["error"]["message"] == UNAUTH_MSG
    assert body["error"]["details"] == {}
    assert body["error"]["problems"] == []


def test_two_spaces_after_the_scheme_is_401_with_one_audit_line(tmp_path: Path) -> None:
    app = _remote_app(tmp_path)
    with TestClient(app) as client:
        _, token = _pair_device(client, app)
        before = len(_audit_lines(tmp_path))

        resp = client.get(ME, headers={"Authorization": _header("Bearer  {token}", token)})

        _assert_unauthorized(resp)
        added = _audit_lines(tmp_path)[before:]
        assert len(added) == 1
        line = added[0]
        assert line["device_id"] is None
        assert line["route"] == "other"
        assert line["status"] == 401
        assert line["ok"] is False
        assert line["code"] == "UNAUTHORIZED"
        leaked = token in json.dumps(line)
        assert not leaked


def test_a_tab_after_the_scheme_is_401(tmp_path: Path) -> None:
    app = _remote_app(tmp_path)
    with TestClient(app) as client:
        _, token = _pair_device(client, app)
        resp = client.get(ME, headers={"Authorization": _header("Bearer\t{token}", token)})
        _assert_unauthorized(resp)


@pytest.mark.parametrize("form", ASCII_MALFORMED_FORMS)
def test_a_malformed_header_is_401_without_a_store_lookup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    app = _remote_app(tmp_path)
    with TestClient(app) as client:
        _, token = _pair_device(client, app)
        spy = _spy_on_lookup(app, monkeypatch)
        before = len(_audit_lines(tmp_path))

        resp = client.get(ME, headers={"Authorization": _header(form, token)})

        _assert_unauthorized(resp)
        assert spy.calls == 0
        assert len(_audit_lines(tmp_path)) == before + 1


@pytest.mark.parametrize("form", ACCEPTED_FORMS)
def test_the_scheme_without_case_and_one_space_is_200(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    app = _remote_app(tmp_path)
    with TestClient(app) as client:
        dev_id, token = _pair_device(client, app)
        spy = _spy_on_lookup(app, monkeypatch)

        resp = client.get(ME, headers={"Authorization": _header(form, token)})

        assert resp.status_code == 200
        assert resp.json()["device_id"] == dev_id
        assert spy.calls == 1


async def _reached(scope: Scope, receive: Receive, send: Send) -> None:
    await send({"type": "http.response.start", "status": 204, "headers": []})
    await send({"type": "http.response.body", "body": b""})


def _call_middleware(app: Any, value: bytes) -> list[Message]:
    """Send one request with this exact header value straight to the auth middleware."""
    middleware = RemoteAuthMiddleware(_reached, app.state.remote)
    sent: list[Message] = []

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        sent.append(message)

    scope: Scope = {
        "type": "http",
        "method": "GET",
        "path": ME,
        "headers": [(b"authorization", value)],
        "client": ("127.0.0.1", 50000),
    }
    asyncio.run(middleware(scope, receive, send))
    return sent


@pytest.mark.parametrize("form", ASCII_MALFORMED_FORMS + LATIN1_MALFORMED_FORMS)
def test_the_middleware_refuses_the_exact_bytes_without_a_store_lookup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    app = _remote_app(tmp_path)
    with TestClient(app) as client:
        _, token = _pair_device(client, app)
    spy = _spy_on_lookup(app, monkeypatch)
    before = len(_audit_lines(tmp_path))

    sent = _call_middleware(app, _header(form, token))

    start = sent[0]
    assert start["status"] == 401
    assert (b"www-authenticate", b"Bearer") in start["headers"]
    body = json.loads(sent[1]["body"])
    assert body["error"]["kind"] == "UNAUTHORIZED"
    assert body["error"]["message"] == UNAUTH_MSG
    assert spy.calls == 0
    added = _audit_lines(tmp_path)[before:]
    assert len(added) == 1
    assert added[0]["code"] == "UNAUTHORIZED"


@pytest.mark.parametrize("form", ACCEPTED_FORMS)
def test_the_middleware_passes_one_space_and_a_whole_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    app = _remote_app(tmp_path)
    with TestClient(app) as client:
        _, token = _pair_device(client, app)
    spy = _spy_on_lookup(app, monkeypatch)

    sent = _call_middleware(app, _header(form, token))

    assert sent[0]["status"] == 204
    assert spy.calls == 1


# -- through a real HTTP server on loopback -------------------------------------------------------


@contextlib.contextmanager
def _serve(app: Any, impl: str) -> Iterator[int]:
    """Run ``app`` under uvicorn on a loopback port in this process; yield the port."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    config = uvicorn.Config(app, http=impl, log_level="warning", lifespan="on")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 15.0
        while not server.started:
            assert thread.is_alive(), "the server stopped before it started"
            assert time.monotonic() < deadline, "the server did not start within 15 s"
            time.sleep(0.05)
        yield port
    finally:
        server.should_exit = True
        thread.join(timeout=15.0)
        sock.close()


def _http_get(port: int, form: str, token: str) -> int:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10.0)
    try:
        conn.request("GET", ME, headers={"Authorization": form.format(token=token)})
        resp = conn.getresponse()
        resp.read()
        return resp.status
    finally:
        conn.close()


@pytest.mark.integration
@pytest.mark.parametrize("impl", ["h11", "httptools"])
def test_the_header_rule_over_a_real_http_server(tmp_path: Path, impl: str) -> None:
    app = _remote_app(tmp_path)
    with _serve(app, impl) as port:
        state: RemoteState = app.state.remote
        pcode = state.store.create_code(ttl_seconds=300)
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10.0)
        try:
            body = json.dumps({"code": pcode.code, "device_name": "Phone", "platform": "ios"})
            conn.request(
                "POST",
                "/api/v1/remote/pair",
                body=body,
                headers={"Content-Type": "application/json"},
            )
            resp = conn.getresponse()
            assert resp.status == 200
            token = json.loads(resp.read())["token"]
        finally:
            conn.close()

        for form, expected in [
            ("Bearer {token}", 200),
            ("bearer {token}", 200),
            ("Bearer  {token}", 401),
            ("Bearer \t{token}", 401),
            ("Bearer {token}\xa0", 401),
            ("Bearer {token}\x85", 401),
        ]:
            status = _http_get(port, form, token)
            assert status == expected, repr(form)


# -- pairing a worker or a laptop (Spec 28 section 3.2, DIST-02) ----------------------------------


def test_a_phone_pairing_answer_is_unchanged_and_platforms_are_checked(tmp_path: Path) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    app = create_app(settings, remote=RemoteConfig("workstation", "127.0.0.1", 8765))
    state: RemoteState = app.state.remote
    with TestClient(app) as client:
        phone = client.post(
            "/api/v1/remote/pair",
            json={
                "code": state.store.create_code(ttl_seconds=300).code,
                "device_name": "Phone",
                "platform": "android",
            },
        )
        assert phone.status_code == 200
        assert set(phone.json()) == {"device_id", "token", "scope", "server"}
        unknown = client.post(
            "/api/v1/remote/pair",
            json={"code": "ABCD-EFGH", "device_name": "PC", "platform": "windows"},
        )
        assert unknown.status_code == 422
        # A phone code does not pair a laptop: the same answer as a wrong code (UX11-02).
        laptop = client.post(
            "/api/v1/remote/pair",
            json={
                "code": state.store.create_code(ttl_seconds=300).code,
                "device_name": "Laptop",
                "platform": "laptop",
            },
        )
        assert laptop.status_code == 401
        assert laptop.json()["error"]["kind"] == "PAIR_CODE_WRONG"


def test_a_worker_code_pairs_a_main_and_proves_the_workers_id(tmp_path: Path) -> None:
    from vector_trading.services.remote import nodes

    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    app = create_app(settings, remote=RemoteConfig("worker", "127.0.0.1", 8765))
    state: RemoteState = app.state.remote
    nonce = "nonce-0123456789abcdef"
    with TestClient(app) as client:
        code = state.store.create_code(ttl_seconds=300, scope="worker")
        old = client.post(
            "/api/v1/remote/pair",
            json={"code": code.code, "device_name": "main", "platform": "worker"},
        )
        assert old.status_code == 409  # a main with no protocol: refused, the code unused
        assert "update the main" in old.json()["error"]["message"]
        body = {
            "code": code.code,
            "device_name": "main",
            "platform": "worker",
            "node_id": "n_0123456789abcdef",
            "protocol": nodes.PROTOCOL,
            "nonce": nonce,
        }
        resp = client.post("/api/v1/remote/pair", json=body)
        assert resp.status_code == 200
        data = resp.json()
        assert data["scope"] == "worker"
        node = data["node"]
        assert node["node_id"] == nodes.identity(tmp_path).node_id
        assert nodes.verify(node["public_key"], node["node_id"], nonce, node["signature"])
        headers = {"Authorization": f"Bearer {data['token']}"}
        names = {c["name"] for c in client.get("/api/v1/cli/commands", headers=headers).json()}
        assert names == {"version", "nodes ready"}
        ready = client.post("/api/v1/cli", headers=headers, json={"argv": ["nodes", "ready"]})
        assert ready.json()["data"]["node_id"] == node["node_id"]
        refused = client.post("/api/v1/cli", headers=headers, json={"argv": ["runs", "list"]})
        assert refused.status_code == 403
