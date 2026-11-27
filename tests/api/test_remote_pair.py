"""Tests for remote pairing endpoint, rate limiting, and code normalization (Spec 30 §3.4, §3.5, §8.1)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services.remote.pairing import RateLimiter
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
        expected_msg = "the pairing code is wrong, used or expired; create a new one on the PC with: pbt remote pair"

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
        pc_exp = st.store.create_code(ttl_seconds=-10)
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
