"""Tests for the pair page, the pairing endpoint and idle revocation (Spec 30 §3.4, §3.5, §12.6)."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services.remote.pairing import RateLimiter
from vector_trading.services.remote.server_json import write_server_json
from vector_trading.services.remote.store import RemoteStore
from vector_trading.services.settings import load_settings


def test_pairing_happy_path_and_normalization(tmp_path: Path) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    app = create_app(settings, remote=cfg)

    with TestClient(app) as client:
        st: RemoteState = app.state.remote

        # Create code "ABCD-EFGH"
        st.store.create_code(ttl_seconds=300, new_code=lambda: "ABCDEFGH")

        # Send with lowercase, spaces and dashes
        resp = client.post(
            "/api/v1/remote/pair",
            json={"code": "  abcd-efgh  ", "device_name": "Alex's Phone", "platform": "ios"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["device_id"].startswith("d_")
        assert len(data["device_id"]) == 12
        assert len(data["token"]) == 43
        assert data["scope"] == "mobile"
        assert data["server"]["name"] == "workstation"
        assert data["server"]["version"] == "0.1.0"
        assert data["server"]["home_label"] == tmp_path.name


def test_wrong_used_and_expired_codes_give_same_error(tmp_path: Path) -> None:
    """Spec 30 §3.3, §3.4: All pairing code failures return 401 PAIR_CODE_INVALID with one message."""
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    app = create_app(settings, remote=cfg)

    with TestClient(app) as client:
        st: RemoteState = app.state.remote
        expected_msg = "the pairing code is wrong, used or expired; create a new one on the PC with: vth remote pair"

        # 1. Wrong code
        r1 = client.post(
            "/api/v1/remote/pair",
            json={"code": "WRONG123", "device_name": "Phone", "platform": "android"},
        )
        assert r1.status_code == 401
        b1 = r1.json()
        assert b1["error"]["kind"] == "PAIR_CODE_INVALID"
        assert b1["error"]["message"] == expected_msg

        # 2. Used code
        pc = st.store.create_code(ttl_seconds=300)
        client.post(
            "/api/v1/remote/pair",
            json={"code": pc.code, "device_name": "Phone", "platform": "ios"},
        )
        r2 = client.post(
            "/api/v1/remote/pair",
            json={"code": pc.code, "device_name": "Phone", "platform": "ios"},
        )
        assert r2.status_code == 401
        b2 = r2.json()
        assert b2["error"]["kind"] == "PAIR_CODE_INVALID"
        assert b2["error"]["message"] == expected_msg

        # 3. Expired code
        past = datetime.now(UTC) - timedelta(seconds=400)
        pc_exp = RemoteStore(st.store.path, clock=lambda: past).create_code(ttl_seconds=300)
        r3 = client.post(
            "/api/v1/remote/pair",
            json={"code": pc_exp.code, "device_name": "Phone", "platform": "ios"},
        )
        assert r3.status_code == 401
        b3 = r3.json()
        assert b3["error"]["kind"] == "PAIR_CODE_INVALID"
        assert b3["error"]["message"] == expected_msg


def test_pairing_rate_limit_locks_after_five_failures(tmp_path: Path) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    app = create_app(settings, remote=cfg)

    sim_time = 1000.0
    st: RemoteState = app.state.remote
    st.rate_limiter = RateLimiter(
        clock=lambda: sim_time, per_address=5, window=60.0, lock=60.0, server_limit=30
    )

    with TestClient(app) as client:
        # 4 failed attempts: each returns 401
        for _ in range(4):
            r = client.post(
                "/api/v1/remote/pair",
                json={"code": "BADCODE1", "device_name": "Attacker", "platform": "ios"},
            )
            assert r.status_code == 401
            assert r.json()["error"]["kind"] == "PAIR_CODE_INVALID"

        # 5th failed attempt: still returns 401, but triggers lock for next requests
        r5 = client.post(
            "/api/v1/remote/pair",
            json={"code": "BADCODE1", "device_name": "Attacker", "platform": "ios"},
        )
        assert r5.status_code == 401

        # 6th attempt during lock: returns 429 PAIR_RATE_LIMITED
        r6 = client.post(
            "/api/v1/remote/pair",
            json={"code": "BADCODE1", "device_name": "Attacker", "platform": "ios"},
        )
        assert r6.status_code == 429
        assert r6.headers.get("retry-after") == "60"
        b6 = r6.json()
        assert b6["error"]["kind"] == "PAIR_RATE_LIMITED"
        assert b6["error"]["message"] == "too many wrong pairing codes; try again in 60 s"
        assert b6["error"]["details"] == {"retry_after": "60"}

        # Advance time 30s: still locked with 30s remaining
        sim_time += 30.0
        r7 = client.post(
            "/api/v1/remote/pair",
            json={"code": "BADCODE1", "device_name": "Attacker", "platform": "ios"},
        )
        assert r7.status_code == 429
        assert r7.headers.get("retry-after") == "30"

        # Advance past 60s total: unlocked
        sim_time += 31.0
        r8 = client.post(
            "/api/v1/remote/pair",
            json={"code": "BADCODE1", "device_name": "Attacker", "platform": "ios"},
        )
        assert r8.status_code == 401


def test_successful_pairing_clears_address_failures(tmp_path: Path) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    app = create_app(settings, remote=cfg)

    with TestClient(app) as client:
        st: RemoteState = app.state.remote

        # 4 failures recorded
        for _ in range(4):
            client.post(
                "/api/v1/remote/pair",
                json={"code": "BADCODE1", "device_name": "User", "platform": "ios"},
            )

        # Successful pairing
        pc = st.store.create_code(ttl_seconds=300)
        ok_res = client.post(
            "/api/v1/remote/pair",
            json={"code": pc.code, "device_name": "User", "platform": "ios"},
        )
        assert ok_res.status_code == 200

        # Now 2 failures should not trigger lock (failure counter was reset)
        client.post(
            "/api/v1/remote/pair",
            json={"code": "BADCODE1", "device_name": "User", "platform": "ios"},
        )
        r = client.post(
            "/api/v1/remote/pair",
            json={"code": "BADCODE1", "device_name": "User", "platform": "ios"},
        )
        assert r.status_code == 401


def test_pairing_request_validation_errors(tmp_path: Path) -> None:
    """Invalid body fields return 422 ConfigError."""
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    app = create_app(settings, remote=cfg)

    with TestClient(app) as client:
        # 1. Invalid platform
        r1 = client.post(
            "/api/v1/remote/pair",
            json={"code": "ABCDEFGH", "device_name": "My Phone", "platform": "windows"},
        )
        assert r1.status_code == 422

        # 2. Empty/whitespace device_name
        r2 = client.post(
            "/api/v1/remote/pair",
            json={"code": "ABCDEFGH", "device_name": "   ", "platform": "ios"},
        )
        assert r2.status_code == 422

        # 3. Control character in device_name
        r3 = client.post(
            "/api/v1/remote/pair",
            json={"code": "ABCDEFGH", "device_name": "Alex\x00Phone", "platform": "ios"},
        )
        assert r3.status_code == 422

        # 4. Too long device_name (> 64 chars)
        r4 = client.post(
            "/api/v1/remote/pair",
            json={"code": "ABCDEFGH", "device_name": "A" * 65, "platform": "ios"},
        )
        assert r4.status_code == 422


# -- GET /pair (Spec 30 section 12.6) --------------------------------------------------------------

FP = "0123456789abcdef" * 4


def _app(tmp_path: Path, **config: Any) -> Any:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    values: dict[str, Any] = {"name": "workstation", "host": "100.101.102.103", "port": 8765}
    values.update(config)
    return create_app(settings, remote=RemoteConfig(**values))


def _audit(tmp_path: Path) -> list[dict[str, Any]]:
    lines = (tmp_path / "remote" / "audit.log").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def test_pair_page_without_a_token(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        app.state.remote.store.create_code(ttl_seconds=300, new_code=lambda: "QRSTVWXY")
        resp = client.get("/pair")

    assert resp.status_code == 200
    assert resp.headers["content-type"] == "text/html; charset=utf-8"
    assert resp.headers["cache-control"] == "no-store"
    assert resp.headers["content-security-policy"] == (
        "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"
    )
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["referrer-policy"] == "no-referrer"
    page = resp.text
    assert "<title>Pair a phone with workstation</title>" in page
    assert "Open the app on this phone. You will type the code shown on the PC." in page
    assert 'href="vtpair://100.101.102.103:8765?name=workstation">Open the app</a>' in page
    assert "Or, in the app, tap Pair with a PC and type: <code>100.101.102.103:8765</code>" in page
    assert "No app yet? Install the Vector Trading Harness app, then open this page again." in page
    # No secret and nothing that runs, submits or loads.
    assert "QRSTVWXY" not in page
    assert "QRST-VWXY" not in page
    assert "code=" not in page
    for tag in ("<script", "<form", "<input", "<img", "<link", "<iframe", "http://", "https://"):
        assert tag not in page


def test_pair_page_ignores_the_host_header_and_the_query(tmp_path: Path) -> None:
    with TestClient(_app(tmp_path)) as client:
        plain = client.get("/pair")
        forged = client.get(
            "/pair?host=evil.example&port=1&name=evil&code=ABCDEFGH",
            headers={"Host": "evil.example:1", "X-Forwarded-Host": "evil.example"},
        )

    assert forged.status_code == 200
    assert forged.content == plain.content
    assert "evil" not in forged.text


def test_pair_page_writes_one_audit_line(tmp_path: Path) -> None:
    with TestClient(_app(tmp_path)) as client:
        client.get("/pair")

    lines = _audit(tmp_path)
    assert len(lines) == 1
    line = lines[0]
    assert (line["route"], line["device_id"], line["command"]) == ("pair_page", None, None)
    assert (line["status"], line["ok"], line["code"], line["reason"]) == (200, True, None, None)


def _serve_json(tmp_path: Path, **changes: Any) -> None:
    """The ``server.json`` that ``vth serve --remote --tls`` writes before the app starts."""
    data = {"host": "100.101.102.103", "port": 8765, "scheme": "https", "fp": FP}
    write_server_json(tmp_path, {**data, **changes})


def test_pair_page_of_a_tls_server_carries_the_fingerprint(tmp_path: Path) -> None:
    _serve_json(tmp_path)
    with TestClient(_app(tmp_path)) as client:
        page = client.get("/pair").text

    assert f"vtpair://100.101.102.103:8765?name=workstation&amp;fp={FP}" in page
    # A typed address has no fingerprint, so the page does not invite typing one.
    assert "type:" not in page


@pytest.mark.parametrize("other", [{"scheme": "http"}, {"port": 9999}, {"host": "192.168.1.20"}])
def test_pair_page_takes_no_fingerprint_of_another_server(
    tmp_path: Path, other: dict[str, Any]
) -> None:
    _serve_json(tmp_path, **other)
    with TestClient(_app(tmp_path)) as client:
        page = client.get("/pair").text

    assert FP not in page
    assert "<code>100.101.102.103:8765</code>" in page


def test_pair_page_escapes_the_name_and_brackets_ipv6(tmp_path: Path) -> None:
    name = '<script>"x"</script>'
    with TestClient(_app(tmp_path, name=name, host="fd7a:115c:a1e0::1")) as client:
        page = client.get("/pair").text

    assert "<script" not in page
    assert "&lt;script&gt;&quot;x&quot;&lt;/script&gt;" in page
    assert "<code>[fd7a:115c:a1e0::1]:8765</code>" in page
    assert 'href="vtpair://[fd7a:115c:a1e0::1]:8765?name=%3Cscript%3E' in page


@pytest.mark.parametrize(
    ("method", "path"), [("POST", "/pair"), ("HEAD", "/pair"), ("GET", "/pair/")]
)
def test_only_get_pair_is_public(tmp_path: Path, method: str, path: str) -> None:
    with TestClient(_app(tmp_path)) as client:
        assert client.request(method, path).status_code == 401


# -- idle devices (Spec 30 section 3.9) ------------------------------------------------------------


def test_a_device_unused_for_90_days_is_revoked_by_its_next_request(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        st: RemoteState = app.state.remote
        code = st.store.create_code(ttl_seconds=300)
        paired = client.post(
            "/api/v1/remote/pair",
            json={"code": code.code, "device_name": "Old phone", "platform": "ios"},
        ).json()
        headers = {"Authorization": f"Bearer {paired['token']}"}
        assert client.get("/api/v1/remote/me", headers=headers).status_code == 200

        long_ago = (datetime.now(UTC) - timedelta(days=90)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with sqlite3.connect(st.store.path) as conn:
            conn.execute("UPDATE devices SET last_seen = ?", (long_ago,))

        idle = client.get("/api/v1/remote/me", headers=headers)
        again = client.get("/api/v1/remote/me", headers=headers)

    assert idle.status_code == 401
    assert idle.json()["error"]["kind"] == "UNAUTHORIZED"
    assert idle.headers["www-authenticate"] == "Bearer"
    assert again.status_code == 401
    device = st.store.devices()[0]
    assert device.revoked == 1
    assert device.revoked_at is not None
    refused = [line for line in _audit(tmp_path) if line["status"] == 401]
    assert [line["reason"] for line in refused] == ["idle", None]
    assert refused[0]["device_id"] is None


# -- distinct answers and the worker's check (UX11-02) ---------------------------------------------


def _clocked_app(tmp_path: Path, now: list[datetime]) -> Any:
    """A remote app whose store and rate limiter read ``now``."""
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    app = create_app(settings, remote=RemoteConfig("workstation", "127.0.0.1", 8765))
    st: RemoteState = app.state.remote
    st.store = RemoteStore(st.store.path, clock=lambda: now[0])
    st.rate_limiter = RateLimiter(clock=lambda: now[0].timestamp())
    return app


def _post(client: TestClient, code: str, platform: str, **extra: Any) -> Any:
    body = {"code": code, "device_name": "Desk", "platform": platform, **extra}
    if platform == "worker":
        body.update(node_id="n_0123456789abcdef", protocol=1, nonce="nonce-0123456789abcdef")
    return client.post("/api/v1/remote/pair", json=body)


@pytest.mark.parametrize(("platform", "scope"), [("desktop", "operator"), ("worker", "worker")])
def test_a_code_that_does_not_redeem_says_why(tmp_path: Path, platform: str, scope: str) -> None:
    now = [datetime(2026, 12, 19, 8, 0, 0, tzinfo=UTC)]
    app = _clocked_app(tmp_path, now)
    st: RemoteState = app.state.remote
    with TestClient(app) as client:
        wrong = _post(client, "ABCD-EFGH", platform)
        assert wrong.status_code == 401
        assert wrong.json()["error"]["kind"] == "PAIR_CODE_WRONG"
        assert wrong.json()["error"]["details"] == {"tries_left": 4}
        assert _post(client, "??", platform).json()["error"]["details"] == {"tries_left": 3}

        used = st.store.create_code(ttl_seconds=60, scope=scope)
        assert _post(client, used.code, platform).status_code == 200  # clears the failures
        again = _post(client, used.code, platform)
        assert again.json()["error"]["kind"] == "PAIR_CODE_USED"
        assert again.json()["error"]["details"] == {"tries_left": 4}

        late = st.store.create_code(ttl_seconds=60, scope=scope)
        now[0] += timedelta(seconds=61)
        expired = _post(client, late.code, platform)
        assert expired.json()["error"]["kind"] == "PAIR_CODE_EXPIRED"
        assert "expired" in expired.json()["error"]["message"]
        # 61 s later the failure of the used code left the window: the expired one is the first
        left = [_post(client, "ABCD-EFGH", platform).json()["error"]["details"] for _ in range(4)]
        assert [d["tries_left"] for d in left] == [3, 2, 1, 0]
        locked = _post(client, "ABCD-EFGH", platform)
        assert locked.status_code == 429
        assert locked.json()["error"]["kind"] == "PAIR_RATE_LIMITED"
        assert locked.json()["error"]["details"] == {"retry_after": "60"}
    codes = [json.loads(line)["code"] for line in (st.store.path.parent / "audit.log").open()]
    assert codes == [
        "PAIR_CODE_WRONG",
        "PAIR_CODE_WRONG",
        None,
        "PAIR_CODE_USED",
        "PAIR_CODE_EXPIRED",
        "PAIR_CODE_WRONG",
        "PAIR_CODE_WRONG",
        "PAIR_CODE_WRONG",
        "PAIR_CODE_WRONG",
        "PAIR_RATE_LIMITED",
    ]


def test_a_phone_keeps_the_one_answer_and_gets_the_reason_in_details(tmp_path: Path) -> None:
    now = [datetime(2026, 12, 19, 8, 0, 0, tzinfo=UTC)]
    app = _clocked_app(tmp_path, now)
    st: RemoteState = app.state.remote
    with TestClient(app) as client:
        code = st.store.create_code(ttl_seconds=60)
        assert _post(client, code.code, "ios").status_code == 200
        used = _post(client, code.code, "android").json()["error"]
    assert used["kind"] == "PAIR_CODE_INVALID"
    assert used["message"].startswith("the pairing code is wrong, used or expired")
    assert used["details"] == {"answer": "PAIR_CODE_USED", "tries_left": 4}


def test_a_main_checks_a_worker_code_and_nothing_is_used(tmp_path: Path) -> None:
    from vector_trading.services.remote import nodes

    now = [datetime(2026, 12, 19, 8, 0, 0, tzinfo=UTC)]
    app = _clocked_app(tmp_path, now)
    st: RemoteState = app.state.remote
    code = st.store.create_code(ttl_seconds=300, scope="worker")
    now[0] += timedelta(seconds=20)
    with TestClient(app) as client:
        checked = _post(client, code.code, "worker", check=True)
        assert checked.status_code == 200, checked.text
        probe = checked.json()["probe"]
        me = nodes.identity(tmp_path)
        assert probe["node_id"] == me.node_id
        assert nodes.verify(
            probe["public_key"], me.node_id, "nonce-0123456789abcdef", probe["signature"]
        )
        assert (probe["hostname"], probe["os"], probe["code_seconds_left"]) == (
            "workstation",
            nodes.os_name(),
            280,
        )
        assert "token" not in checked.json()
        assert (st.store.pending_codes(), st.store.devices()) == (1, [])

        wrong = _post(client, "ABCD-EFGH", "worker", check=True)
        assert wrong.json()["error"] == {**wrong.json()["error"], "kind": "PAIR_CODE_WRONG"}
        assert wrong.json()["error"]["details"] == {"tries_left": 4}  # a check counts as a try
        phone = _post(client, code.code, "ios", check=True)
        assert phone.status_code == 422
        # The checked code still pairs.
        assert _post(client, code.code, "worker").status_code == 200


# -- the laptop's pairing page shares the answers and the rate limit (UX11-30) ----------------------


def test_the_laptop_page_and_the_pair_api_count_one_rate_limit(tmp_path: Path) -> None:
    now = [datetime(2026, 12, 19, 8, 0, 0, tzinfo=UTC)]
    app = _clocked_app(tmp_path, now)
    st: RemoteState = app.state.remote
    code = st.store.create_code(ttl_seconds=300, scope="operator")
    form = {"code": "AAAA-AAAA", "device_name": "Desk"}
    with TestClient(app) as client:
        api = [_post(client, "AAAA-AAAA", "desktop").json()["error"] for _ in range(3)]
        page = client.post("/pair/laptop", data=form)
        locked = client.post("/pair/laptop", data=form)
        refused_api = _post(client, code.code, "desktop")
        now[0] += timedelta(seconds=30)
        later = client.post("/pair/laptop", data={**form, "code": code.code})
        now[0] += timedelta(seconds=31)
        paired = client.post("/pair/laptop", data={**form, "code": code.code})
    assert [error["details"]["tries_left"] for error in api] == [4, 3, 2]
    assert page.status_code == 401 and "1 try left before workstation stops" in page.text
    assert locked.status_code == 401 and locked.headers["retry-after"] == "60"
    assert "Pair is off for 60 s." in locked.text
    assert refused_api.status_code == 429
    assert refused_api.json()["error"]["kind"] == "PAIR_RATE_LIMITED"
    assert later.status_code == 429 and "Pair is off for 30 s." in later.text
    assert paired.status_code == 200 and "This laptop is paired with workstation" in paired.text
    assert [device.name for device in st.store.devices()] == ["Desk"]
    statuses = [line["status"] for line in _audit(tmp_path) if line["route"] == "pair"]
    assert statuses == [401, 401, 401, 401, 401, 429, 429, 200]
