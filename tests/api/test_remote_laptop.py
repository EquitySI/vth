"""Laptop operator access to ``vth serve --remote`` (DIST-03): the web UI behind the paired token.

Every route family needs a token, the web UI's files and websockets included; a laptop pairs on
the sign-in page and holds its token in an HttpOnly, SameSite=Strict cookie that counts only for
scope ``operator`` and, on ``/api/``, only with ``X-Requested-By``; a missing, wrong, revoked or
idle token never reaches the UI or a command.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import re
import socket
import sqlite3
import ssl
import threading
import time
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.server.remote_access import COOKIE_NAME, MARK_MSG
from vector_trading.services.remote import remote_dir
from vector_trading.services.settings import load_settings
from vector_trading.version import __version__

INDEX = "<!doctype html><title>vth web ui</title>"
MARK = {"X-Requested-By": "vth-web"}
PAGE = {"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}  # a browser loading a page


def _app(tmp_path: Path, node: bool = False) -> Any:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(INDEX)
    (dist / "assets" / "app.js").write_text("console.log('ui')")
    settings = load_settings({"VT_HOME": str(tmp_path / "home")}).ensure()
    remote = RemoteConfig(name="main", host="127.0.0.1", port=8765)
    return create_app(settings, web_dist=dist, remote=remote, node=node)


def _state(app: Any) -> RemoteState:
    state: RemoteState = app.state.remote
    return state


def _pair_laptop(client: TestClient, app: Any, name: str = "Kim's laptop") -> tuple[str, Any]:
    """Pairs on the sign-in form; returns the cookie's token and the paired page."""
    code = _state(app).store.create_code(ttl_seconds=300, scope="operator")
    resp = client.post(
        "/pair/laptop", data={"code": code.code, "device_name": name}, follow_redirects=False
    )
    assert resp.status_code == 200, resp.text
    client.cookies.clear()  # every test names the cookie it sends
    cookie = resp.headers["set-cookie"]
    token = cookie.split(";", 1)[0].removeprefix(f"{COOKIE_NAME}=")
    return token, resp


def _pair_phone(client: TestClient, app: Any) -> str:
    code = _state(app).store.create_code(ttl_seconds=300)
    resp = client.post(
        "/api/v1/remote/pair",
        json={"code": code.code, "device_name": "Alex's phone", "platform": "ios"},
    )
    assert resp.status_code == 200, resp.text
    return str(resp.json()["token"])


def _english(page: str) -> str:
    """The pairing page as its English choice shows it: both languages are in the page."""
    page = re.sub(r'<span class="vi" lang="vi">.*?</span>', "", page, flags=re.DOTALL)
    return re.sub(r'<span class="en">(.*?)</span>', r"\1", page, flags=re.DOTALL)


def _cookie(token: str) -> dict[str, str]:
    return {"Cookie": f"{COOKIE_NAME}={token}"}


def _audit_text(tmp_path: Path) -> str:
    path = remote_dir(tmp_path / "home") / "audit.log"
    return path.read_text() if path.is_file() else ""


HTTP_FAMILIES = [
    ("GET", "/"),
    ("GET", "/index.html"),
    ("GET", "/assets/app.js"),
    ("GET", "/runs/r_123"),
    ("GET", "/docs"),
    ("GET", "/api/v1/cli/commands"),
    ("POST", "/api/v1/cli"),
    ("POST", "/api/v1/cli/stream"),
    ("POST", "/api/v1/cli/c_1234567890/cancel"),
    ("GET", "/api/v1/remote/me"),
    ("POST", "/api/v1/remote/unpair"),
    ("GET", "/api/v1/jobs"),
    ("GET", "/api/v1/alphas"),
]


@pytest.mark.parametrize(("method", "path"), HTTP_FAMILIES)
@pytest.mark.parametrize("credential", ["none", "wrong_cookie", "two_cookies", "bad_bearer"])
def test_every_route_family_needs_a_token(
    tmp_path: Path, method: str, path: str, credential: str
) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        token, _ = _pair_laptop(client, app)
        headers = {
            "none": {},
            "wrong_cookie": _cookie("x" * 43),
            "two_cookies": {"Cookie": f"{COOKIE_NAME}={token}; {COOKIE_NAME}={token}"},
            "bad_bearer": {"Authorization": "Bearer nope", **_cookie(token)},
        }[credential]
        for accept in ({}, PAGE):
            resp = client.request(method, path, headers={**headers, **MARK, **accept})
            assert resp.status_code == 401, (method, path, resp.status_code)
            assert resp.headers["www-authenticate"] == "Bearer"
            assert INDEX not in resp.text
            assert "console.log" not in resp.text
            assert token not in resp.text
            if accept and method == "GET" and not path.startswith("/api/"):
                # A browser loading the web UI gets the sign-in page instead.
                assert resp.headers["content-type"].startswith("text/html")
                assert 'action="/pair/laptop"' in resp.text
            else:
                assert resp.json()["error"]["kind"] == "UNAUTHORIZED"


@pytest.mark.parametrize("path", ["/", "/api/v1/cli", "/api/v1/cli/stream", "/ws"])
def test_a_websocket_is_refused_with_or_without_a_token(tmp_path: Path, path: str) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        token, _ = _pair_laptop(client, app)
        for headers in ({}, _cookie(token)):
            with (
                pytest.raises(WebSocketDisconnect) as closed,
                client.websocket_connect(path, headers=headers),
            ):
                pass
            assert closed.value.code == 1008


def test_the_export_family_needs_its_own_key(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        token, _ = _pair_laptop(client, app)
        for headers in ({}, _cookie(token), {"Authorization": f"Bearer {token}"}):
            resp = client.get("/api/v1/export/events", headers=headers)
            assert resp.status_code in (401, 403), resp.status_code


def test_a_laptop_pairs_on_the_sign_in_page_and_gets_the_ui(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        page = client.get("/", headers=PAGE)
        assert page.status_code == 401
        assert "Pair this laptop with main" in page.text
        assert "default-src 'none'" in page.headers["content-security-policy"]
        assert "<script" not in page.text
        assert page.headers["referrer-policy"] == "same-origin"  # no-referrer sends Origin: null

        token, resp = _pair_laptop(client, app)
        assert "location" not in resp.headers
        assert "This laptop is paired with main" in resp.text
        assert "as Kim&#x27;s laptop" in resp.text
        assert '<a class="button" href="/">Open main</a>' in _english(resp.text)
        assert token not in resp.text and "<script" not in resp.text
        attributes = [part.strip() for part in resp.headers["set-cookie"].split(";")]
        assert attributes[0] == f"{COOKIE_NAME}={token}"
        assert {"HttpOnly", "SameSite=Strict", "Path=/"} <= set(attributes)
        assert "Secure" not in attributes  # plain http here; a TLS server adds it

        assert client.get("/", headers=_cookie(token)).text == INDEX
        assert client.get("/runs/r_1", headers=_cookie(token)).text == INDEX
        assert client.get("/assets/app.js", headers=_cookie(token)).text == "console.log('ui')"

        me = client.get("/api/v1/remote/me", headers={**_cookie(token), **MARK})
        assert me.status_code == 200, me.text
        assert (me.json()["platform"], me.json()["scope"]) == ("laptop", "operator")
        version = client.post(
            "/api/v1/cli", json={"argv": ["version"]}, headers={**_cookie(token), **MARK}
        )
        assert version.status_code == 200, version.text
        assert version.json()["ok"] is True


def test_an_operator_bearer_reads_the_ui_and_a_phone_does_not(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        laptop, _ = _pair_laptop(client, app)
        phone = _pair_phone(client, app)
        assert client.get("/", headers={"Authorization": f"Bearer {laptop}"}).text == INDEX
        assert client.get("/", headers={"Authorization": f"Bearer {phone}"}).status_code == 404
        # The cookie is a laptop's only: a phone's token there is no token at all.
        resp = client.post(
            "/api/v1/cli", json={"argv": ["version"]}, headers={**_cookie(phone), **MARK}
        )
        assert resp.status_code == 401


def test_a_call_on_the_cookie_needs_the_mark(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        token, _ = _pair_laptop(client, app)
        for method, path in (("POST", "/api/v1/cli"), ("GET", "/api/v1/remote/me")):
            resp = client.request(method, path, json={"argv": ["version"]}, headers=_cookie(token))
            assert resp.status_code == 403
            assert resp.json()["error"] == {
                **resp.json()["error"],
                "kind": "CROSS_SITE_REQUEST",
                "message": MARK_MSG,
            }


def test_a_page_of_another_site_is_refused(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        token, _ = _pair_laptop(client, app)
        code = _state(app).store.create_code(ttl_seconds=300, scope="operator")
        evil = {"Origin": "http://evil.example"}
        pair = client.post(
            "/pair/laptop",
            data={"code": code.code, "device_name": "x"},
            headers=evil,
            follow_redirects=False,
        )
        assert pair.status_code == 403
        assert "set-cookie" not in pair.headers
        call = client.post(
            "/api/v1/cli", json={"argv": ["version"]}, headers={**_cookie(token), **MARK, **evil}
        )
        assert call.status_code == 403
        own = client.post(
            "/api/v1/cli",
            json={"argv": ["version"]},
            headers={**_cookie(token), **MARK, "Origin": str(client.base_url).rstrip("/")},
        )
        assert own.status_code == 200


@pytest.mark.parametrize(
    ("argv", "allowed"),
    [
        (["live", "run", "x"], False),
        (["remote", "devices"], False),
        (["remote", "pair"], False),
        (["nodes", "list"], False),
        (["connectors", "add", "x"], False),
        (["jobs", "retry", "j_1"], False),
        (["bots", "create", "--name", "Scout"], False),
        (["bots", "delete", "--", "scout"], False),
        (["bots", "schedules", "list"], True),
        (["connectors", "halt", "fake-main"], True),
        (["jobs", "list"], True),
    ],
)
def test_the_operator_scope_holds(tmp_path: Path, argv: list[str], allowed: bool) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        token, _ = _pair_laptop(client, app)
        resp = client.post("/api/v1/cli", json={"argv": argv}, headers={**_cookie(token), **MARK})
        forbidden = resp.status_code == 403
        assert forbidden is not allowed, (argv, resp.status_code, resp.text)
        if forbidden:
            assert resp.json()["error"]["kind"] == "FORBIDDEN_COMMAND"


@pytest.mark.parametrize("route", ["/api/v1/cli", "/api/v1/cli/stream"])
def test_a_laptop_sends_no_standard_input(tmp_path: Path, route: str) -> None:
    """PHR-R13: the two rows with standard input are the phone's; a laptop's schedule row has none."""
    app = _app(tmp_path)
    argv = ["bots", "schedules", "add", "--name", "A", "--every", "1h", "--", "father", "-"]
    with TestClient(app) as client:
        token, _ = _pair_laptop(client, app)
        headers = {**_cookie(token), **MARK}
        for words, reason in ((argv, "stdin"), (["bots", "soul", "set", "father", "-"], "command")):
            answer = client.post(route, json={"argv": words, "stdin": "x"}, headers=headers)
            assert answer.status_code == 403
            assert answer.json()["error"]["details"]["reason"] == reason
        listed = {"argv": ["bots", "schedules", "list"]}
        found = client.post("/api/v1/cli", json=listed, headers=headers).json()["data"]
    assert found["total"] == 0


def test_a_revoked_or_idle_laptop_gets_the_sign_in_page_again(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        revoked, _ = _pair_laptop(client, app, "first")
        idle, _ = _pair_laptop(client, app, "second")
        store = _state(app).store
        first = next(device for device in store.devices() if device.name == "first")
        store.revoke(first.id)
        with sqlite3.connect(store.path) as conn:
            conn.execute(
                "UPDATE devices SET last_seen = ? WHERE name = ?",
                ("2020-01-01T00:00:00Z", "second"),
            )
        for token in (revoked, idle):
            page = client.get("/", headers={**_cookie(token), **PAGE})
            assert page.status_code == 401
            assert "Pair this laptop with main" in page.text
            assert INDEX not in page.text
            call = client.post(
                "/api/v1/cli", json={"argv": ["version"]}, headers={**_cookie(token), **MARK}
            )
            assert call.status_code == 401


def test_a_wrong_or_phone_code_pairs_nothing_and_is_rate_limited(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        phone_code = _state(app).store.create_code(ttl_seconds=300)  # scope mobile
        resp = client.post(
            "/pair/laptop",
            data={"code": phone_code.code, "device_name": "x"},
            follow_redirects=False,
        )
        assert resp.status_code == 401
        assert "set-cookie" not in resp.headers
        assert "The code is wrong" in resp.text
        assert "4 tries left before main stops taking codes" in resp.text
        statuses = [
            client.post(
                "/pair/laptop",
                data={"code": "AAAA-AAAA", "device_name": "x"},
                follow_redirects=False,
            ).status_code
            for _ in range(6)
        ]
        assert statuses[-1] == 429
        assert _state(app).store.devices() == []


@pytest.mark.parametrize(
    ("body", "kind"),
    [
        ("code=ABCD-EFGH&device_name=", "application/x-www-form-urlencoded"),
        ("code=ABCD-EFGH&device_name=%07bell", "application/x-www-form-urlencoded"),
        ('{"code": "ABCD-EFGH", "device_name": "x"}', "application/json"),
        ("code=" + "A" * 5000 + "&device_name=x", "application/x-www-form-urlencoded"),
        ("&".join(f"f{i}=1" for i in range(12)), "application/x-www-form-urlencoded"),
    ],
)
def test_a_bad_form_is_400(tmp_path: Path, body: str, kind: str) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        resp = client.post(
            "/pair/laptop", content=body, headers={"Content-Type": kind}, follow_redirects=False
        )
        assert resp.status_code == 400
        assert "set-cookie" not in resp.headers


def test_no_token_or_code_reaches_the_audit_log(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        code = _state(app).store.create_code(ttl_seconds=300, scope="operator")
        resp = client.post(
            "/pair/laptop", data={"code": code.code, "device_name": "x"}, follow_redirects=False
        )
        token = resp.headers["set-cookie"].split(";", 1)[0].removeprefix(f"{COOKIE_NAME}=")
        client.cookies.clear()
        client.get("/", headers=_cookie(token))
        client.get("/", headers=_cookie("y" * 43))
    text = _audit_text(tmp_path)
    lines = [json.loads(line) for line in text.splitlines()]
    assert {"route": "pair", "status": 200, "ok": True}.items() <= lines[0].items()
    assert lines[-1]["status"] == 401
    assert token not in text
    assert code.code not in text
    assert code.code.replace("-", "") not in text


def test_a_worker_node_serves_no_web_ui(tmp_path: Path) -> None:
    """Laptops pair with the main only: ``serve --node`` mounts no UI, even for an operator."""
    app = _app(tmp_path, node=True)
    with TestClient(app) as client:
        token, _ = _pair_laptop(client, app)
        for path in ("/", "/assets/app.js", "/runs/r_1"):
            resp = client.get(path, headers=_cookie(token))
            assert resp.status_code == 404, (path, resp.status_code)
            assert INDEX not in resp.text


# -- the laptop's answers, its versions and a revoked laptop (UX11-02) -----------------------------


def test_a_laptop_reads_me_on_its_cookie_with_the_accepted_versions(tmp_path: Path) -> None:
    from vector_trading.services.remote import nodes
    from vector_trading.version import __version__

    app = _app(tmp_path)
    with TestClient(app) as client:
        token, _ = _pair_laptop(client, app)
        me = client.get("/api/v1/remote/me", headers={**_cookie(token), **MARK})
        assert me.status_code == 200, me.text
        body = me.json()
        unmarked = client.get("/api/v1/remote/me", headers=_cookie(token))
    major, minor = __version__.split(".")[:2]
    assert body["accepts"] == {"min": f"{major}.{minor}.0", "max": f"{major}.{minor}.x"}
    assert body["protocol_range"] == {"min": nodes.MIN_PROTOCOL, "max": nodes.MAX_PROTOCOL}
    assert (body["scope"], body["platform"], body["server"]["version"]) == (
        "operator",
        "laptop",
        __version__,
    )
    assert unmarked.status_code == 403


def test_the_sign_in_page_says_whether_the_code_was_used_or_expired(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        code = _state(app).store.create_code(ttl_seconds=300, scope="operator")
        form = {"code": code.code, "device_name": "x"}
        assert client.post("/pair/laptop", data=form, follow_redirects=False).status_code == 200
        client.cookies.clear()
        used = client.post("/pair/laptop", data=form, follow_redirects=False)
        with sqlite3.connect(_state(app).store.path) as conn:
            conn.execute("UPDATE pair_codes SET used = 0, expires = '2020-01-01T00:00:00Z'")
        expired = client.post("/pair/laptop", data=form, follow_redirects=False)
    assert used.status_code == 401 and "The code was used already" in used.text
    assert expired.status_code == 401 and "The code expired" in expired.text
    audit = [json.loads(line)["code"] for line in _audit_text(tmp_path).splitlines()]
    assert audit[-2:] == ["PAIR_CODE_USED", "PAIR_CODE_EXPIRED"]


def test_a_revoked_laptop_is_told_when_and_its_refusal_is_kept(tmp_path: Path) -> None:
    from vector_trading.services.remote import store_v3

    app = _app(tmp_path)
    with TestClient(app) as client:
        token, _ = _pair_laptop(client, app)
        store = _state(app).store
        device = store.devices()[0]
        revoked_at = store.revoke(device.id).revoked_at
        assert revoked_at is not None
        page = client.get("/", headers={**_cookie(token), **PAGE})
        call = client.post(
            "/api/v1/cli", json={"argv": ["version"]}, headers={**_cookie(token), **MARK}
        )
        stranger = client.get("/api/v1/remote/me", headers={"Authorization": "Bearer " + "a" * 43})
    assert page.status_code == 401 and INDEX not in page.text
    assert f"this device was revoked on {revoked_at[:10]}" in page.text
    assert call.status_code == 401
    error = call.json()["error"]
    assert (error["kind"], error["details"]) == ("DEVICE_REVOKED", {"revoked_at": revoked_at})
    assert stranger.json()["error"]["kind"] == "UNAUTHORIZED"
    assert store_v3.refused_times(store)[device.id] is not None
    lines = [json.loads(line) for line in _audit_text(tmp_path).splitlines()]
    assert [(x["device_id"], x["code"]) for x in lines if x["code"] == "DEVICE_REVOKED"] == [
        (device.id, "DEVICE_REVOKED"),
        (device.id, "DEVICE_REVOKED"),
    ]


# -- the pairing page: fingerprint, They match / They differ, Pair off, paired (UX11-30) -----------


def _tls_app(tmp_path: Path) -> tuple[Any, str, int]:
    """A remote app over the certificate ``vth serve --remote --tls`` makes, with its
    ``server.json``; returns the app, the certificate file and a free loopback port."""
    from vector_trading.services.remote.server_json import write_server_json
    from vector_trading.services.remote.tls import ensure_tls

    home = tmp_path / "home"
    cert = ensure_tls(home, ["127.0.0.1"])
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = int(probe.getsockname()[1])
    served = {"host": "127.0.0.1", "port": port, "scheme": "https", "fp": cert.fingerprint}
    write_server_json(home, served)
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    remote = RemoteConfig(name="main", host="127.0.0.1", port=port)
    return create_app(settings, remote=remote), str(cert.cert_path), port


def _shown_fingerprint(page: str) -> str:
    found = re.search(r'<span class="whole" translate="no">([0-9A-F:]+)</span>', page)
    assert found is not None, page
    return found.group(1)


def test_the_shown_fingerprint_is_the_served_certificates(tmp_path: Path) -> None:
    app, cert_path, port = _tls_app(tmp_path)
    key_path = str(Path(cert_path).with_name("key.pem"))
    config = uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="warning",
        ssl_certfile=cert_path, ssl_keyfile=key_path,
    )  # fmt: skip
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 15.0
        while not server.started:
            assert thread.is_alive() and time.monotonic() < deadline
            time.sleep(0.05)
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE  # the test reads the certificate it is served
        conn = http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=10.0)
        conn.request("GET", "/", headers=PAGE)
        resp = conn.getresponse()
        page = resp.read().decode()
        assert conn.sock is not None
        served = conn.sock.getpeercert(binary_form=True)
        conn.close()
    finally:
        server.should_exit = True
        thread.join(timeout=15.0)
    assert resp.status == 401
    digest = hashlib.sha256(served or b"").hexdigest().upper()
    assert _shown_fingerprint(page) == ":".join(digest[at : at + 2] for at in range(0, 64, 2))
    assert f"https://127.0.0.1:{port}" in page
    assert "Network</dt><dd>This computer, encrypted (TLS)" in _english(page)


def test_they_differ_sends_nothing_and_only_they_match_opens_the_form(tmp_path: Path) -> None:
    from vector_trading.server.laptop_page import LAPTOP_PAGE_HEADERS

    with TestClient(_app(tmp_path)) as client:
        resp = client.get("/runs", headers=PAGE)
    page = _english(resp.text)
    assert resp.status_code == 401
    assert [(k, resp.headers[k]) for k, _ in LAPTOP_PAGE_HEADERS] == list(LAPTOP_PAGE_HEADERS)
    assert "<script" not in page and 'src="' not in page and 'href="http' not in page
    assert '<a class="button danger" href="#differ">They differ</a>' in page
    assert '<a class="button" href="#match">They match</a>' in page
    parts = {
        name: page.split(f'<div id="{name}">', 1)[1].split('</div>\n<div id="', 1)[0]
        for name in ("differ", "match")
    }
    assert "Stop: do not pair" in parts["differ"] and "Nothing was sent" in parts["differ"]
    assert "<form" not in parts["differ"] and "<form" not in page.split('<div id="match">')[0]
    assert page.count("<form") == 1 and '<form method="post" action="/pair/laptop">' in page
    # The compare step opens the page; the other two show only while targeted.
    assert "#differ, #match { display: none; }" in page
    assert "#differ:target ~ #compare, #match:target ~ #compare { display: none; }" in page
    # Plain HTTP: no fingerprint, and the page says so.
    assert "No fingerprint to compare" in page and 'class="whole"' not in page
    assert "Address</dt><dd>http://127.0.0.1:8765</dd>" in page
    assert f"Version</dt><dd>{__version__}</dd>" in page


def test_pair_is_off_until_retry_after_then_a_code_pairs(tmp_path: Path) -> None:
    from vector_trading.services.remote.pairing import RateLimiter

    now = [1000.0]
    app = _app(tmp_path)
    _state(app).rate_limiter = RateLimiter(clock=lambda: now[0])
    wrong = {"code": "AAAA-AAAA", "device_name": "Desk <b>"}
    with TestClient(app) as client:
        answers = [client.post("/pair/laptop", data=wrong) for _ in range(5)]
        reload = client.get("/", headers=PAGE)
        refused = client.post("/pair/laptop", data=wrong)
        now[0] += 61
        after = client.get("/", headers=PAGE)
        token, paired = _pair_laptop(client, app)
    assert "1 try left" in answers[3].text and '<button type="submit">Pair' in _english(
        answers[3].text
    )
    last = answers[4]
    assert (last.status_code, last.headers["retry-after"]) == (401, "60")
    assert "Too many tries: wait 60 s" in last.text and "Pair is off for 60 s." in last.text
    assert '<button type="submit" disabled>Pair</button>' in _english(last.text)
    assert '<meta http-equiv="refresh" content="60; url=/pair/laptop#match">' in last.text
    assert 'value="Desk &lt;b&gt;"' in last.text  # the typed name, escaped
    assert "#differ, #compare { display: none; }" in last.text  # opens on the code step
    assert reload.status_code == 401 and "disabled>Pair</button>" in _english(reload.text)
    assert '<meta http-equiv="refresh" content="60; url=/pair/laptop">' in reload.text
    assert refused.status_code == 429 and "disabled>Pair</button>" in _english(refused.text)
    assert "disabled>Pair" not in _english(after.text) and "http-equiv" not in after.text
    assert paired.status_code == 200 and token


def test_the_pages_escape_the_main_name(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(INDEX)
    settings = load_settings({"VT_HOME": str(tmp_path / "home")}).ensure()
    remote = RemoteConfig(name='<script>"x"</script>', host="fd7a:115c:a1e0::1", port=8765)
    app = create_app(settings, web_dist=dist, remote=remote)
    with TestClient(app) as client:
        page = client.get("/", headers=PAGE).text
        code = _state(app).store.create_code(ttl_seconds=300, scope="operator")
        paired = client.post("/pair/laptop", data={"code": code.code, "device_name": "x"}).text
    for text in (page, paired):
        assert "<script" not in text and "&lt;script&gt;&quot;x&quot;&lt;/script&gt;" in text
    assert "http://[fd7a:115c:a1e0::1]:8765" in page and "VPN, not encrypted" in page


# -- the pairing page: two languages, the empty code and the wait, without a script -----------------


def _page_texts(page: str) -> list[tuple[str, str]]:
    """Every text of the page's body as ``(language, text)``: ``both`` is outside a language."""
    from html.parser import HTMLParser

    class Reader(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.stack: list[str] = []
            self.found: list[tuple[str, str]] = []

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            if tag not in ("input", "meta"):
                self.stack.append(dict(attrs).get("class") or tag)

        def handle_endtag(self, tag: str) -> None:
            self.stack.pop()

        def handle_data(self, data: str) -> None:
            if data.strip() and not {"style", "title"} & set(self.stack):
                kind = next((name for name in ("en", "vi") if name in self.stack), "both")
                self.found.append((kind, data.strip()))

    reader = Reader()
    reader.feed(page)
    return reader.found


def test_the_laptop_page_holds_every_text_in_vietnamese() -> None:
    from vector_trading.server import laptop_page as page
    from vector_trading.server import remote_access

    facts = page.MainFacts("desk", "1.2.3", "https://10.0.0.2:8765", "VPN", "4f" * 32)
    plain = page.MainFacts("desk", "1.2.3", "http://10.0.0.2:8765", "VPN", None)
    notices = [
        remote_access.lock_notice(42, "desk"),
        *(
            remote_access.refusal_notice({"kind": kind, "tries_left": left}, "desk")
            for kind, left in (
                ("PAIR_CODE_USED", 3),
                ("PAIR_CODE_EXPIRED", 3),
                ("PAIR_CODE_WRONG", 1),
                ("PAIR_CODE_WRONG", 4),
            )
        ),
    ]
    pages = [
        page.render_laptop_page(facts),
        page.render_laptop_page(plain),
        page.render_paired_page(facts, "My laptop"),
        *(page.render_laptop_page(facts, notice=one, matched=True, locked=42) for one in notices),
    ]
    for text in (raw.decode("utf-8") for raw in pages):
        assert "<script" not in text
        assert text.count('<span class="en">') == text.count('<span class="vi" lang="vi">') > 10
        # What is outside the two languages is a name, an address, a number or the choice itself.
        rest = {found for kind, found in _page_texts(text) if kind == "both"}
        rest -= {"desk", "1.2.3", facts.address, plain.address, "VPN", "operator"}
        rest -= {"English", "Tiếng Việt", "1.", "2."}
        assert not {found for found in rest if not re.fullmatch(r"[0-9A-F:]+", found)}, rest
    # A notice nobody translated is shown as it is, in both languages.
    odd = page.render_laptop_page(facts, notice=page.PageNotice("New <words>", "Never seen."))
    assert b"<strong>New &lt;words&gt;</strong>Never seen." in odd


def test_the_laptop_page_names_an_empty_code_and_counts_the_wait_down() -> None:
    from vector_trading.server import laptop_page as page

    facts = page.MainFacts("desk", "1.2.3", "https://10.0.0.2:8765", "VPN", "4f" * 32)
    text = page.render_laptop_page(facts, matched=True).decode("utf-8")
    assert "Type the 8-character code shown on the main." in text
    assert "input:user-invalid ~ .problem { display: block; }" in text
    assert "--wait" not in text.split("</style>")[1]
    locked = page.render_laptop_page(facts, matched=True, locked=42).decode("utf-8")
    assert 'style="--left: 42; --wait: 42s"' in locked
    assert ".left::after { content: counter(left); }" in locked


def test_the_laptop_page_uses_the_colours_of_the_web_ui() -> None:
    from vector_trading.server import laptop_page as page

    tokens = Path(__file__).parents[2] / "web" / "src" / "design" / "tokens" / "tokens.ts"
    known = set(re.findall(r"#[0-9a-f]{6}", tokens.read_text(encoding="utf-8")))
    facts = page.MainFacts("desk", "1.2.3", "https://10.0.0.2:8765", "VPN", None)
    style = page.render_laptop_page(facts).decode("utf-8").split("</style>")[0]
    used = set(re.findall(r"#[0-9a-f]{3,6}\b", style))
    assert used and used <= known, used - known
