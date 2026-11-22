"""Tests for pairing protocol: Crockford base32 codes, pair execution, and rate limiting."""

from pathlib import Path

import pytest

from vector_trading.services.remote.errors import PairCodeInvalidError, PairRateLimitedError
from vector_trading.services.remote.pairing import (
    CROCKFORD_ALPHABET,
    RateLimiter,
    format_code,
    generate_code,
    generate_pair_code,
    normalize_code,
    pair,
)
from vector_trading.services.remote.store import RemoteStore


def test_crockford_base32_code_generation_and_normalization() -> None:
    code = generate_code()
    assert len(code) == 8
    assert all(c in CROCKFORD_ALPHABET for c in code)

    formatted = format_code(code)
    assert len(formatted) == 9
    assert formatted[4] == "-"

    # Normalization strips dashes, spaces, uppercases, and translates I,L->1 and O->0
    assert normalize_code("abcd-efgh") == "ABCDEFGH"
    assert normalize_code(" ab cd - ef gh ") == "ABCDEFGH"
    assert normalize_code("OIL") == "011"


def test_pairing_happy_path(tmp_path: Path) -> None:
    store = RemoteStore(tmp_path / "remote.sqlite3")
    formatted_code, _code_row = generate_pair_code(store, ttl_seconds=300)

    server_info = {"name": "TestPC", "version": "0.1.0", "home_label": "test"}
    result = pair(
        store=store,
        code=formatted_code,
        device_name="Kim's Phone",
        platform="ios",
        client_ip="192.168.1.50",
        server_info=server_info,
    )

    assert result.device_id.startswith("d_")
    # Token is 43 chars urlsafe
    assert len(result.token) == 43
    assert result.scope == "mobile"
    assert result.server == server_info

    # Device session exists in store
    dev = store.get_device(result.device_id)
    assert dev is not None
    assert dev.name == "Kim's Phone"
    assert dev.platform == "ios"
    assert dev.scope == "mobile"


def test_wrong_used_and_expired_codes_give_same_error(tmp_path: Path) -> None:
    store = RemoteStore(tmp_path / "remote.sqlite3")
    server_info = {"name": "TestPC", "version": "0.1.0", "home_label": "test"}
    limiter = RateLimiter(max_failures=10)

    # 1. Unknown / wrong code
    with pytest.raises(PairCodeInvalidError) as exc_info1:
        pair(
            store=store,
            code="NONEXIST",
            device_name="Phone",
            platform="ios",
            client_ip="1.1.1.1",
            server_info=server_info,
            rate_limiter=limiter,
        )
    assert exc_info1.value.kind == "PAIR_CODE_INVALID"
    assert str(exc_info1.value) == "invalid, expired, or already used pairing code."

    # 2. Used code
    code, _ = generate_pair_code(store)
    pair(
        store=store,
        code=code,
        device_name="Phone",
        platform="ios",
        client_ip="1.1.1.1",
        server_info=server_info,
        rate_limiter=limiter,
    )
    with pytest.raises(PairCodeInvalidError) as exc_info2:
        pair(
            store=store,
            code=code,
            device_name="Phone 2",
            platform="android",
            client_ip="1.1.1.1",
            server_info=server_info,
            rate_limiter=limiter,
        )
    assert str(exc_info2.value) == "invalid, expired, or already used pairing code."

    # 3. Expired code
    expired_code = "EXPIRED9"
    store.create_pair_code(expired_code, ttl_seconds=-10)
    with pytest.raises(PairCodeInvalidError) as exc_info3:
        pair(
            store=store,
            code=expired_code,
            device_name="Phone 3",
            platform="ios",
            client_ip="1.1.1.1",
            server_info=server_info,
            rate_limiter=limiter,
        )
    assert str(exc_info3.value) == "invalid, expired, or already used pairing code."

    # All three give the EXACT same error kind and message
    assert exc_info1.value.kind == exc_info2.value.kind == exc_info3.value.kind
    assert str(exc_info1.value) == str(exc_info2.value) == str(exc_info3.value)


def test_pairing_rate_limit_5_failures_locks_ip(tmp_path: Path) -> None:
    store = RemoteStore(tmp_path / "remote.sqlite3")
    server_info = {"name": "TestPC", "version": "0.1.0", "home_label": "test"}
    limiter = RateLimiter(max_failures=5, window_seconds=60.0, lock_seconds=60.0)
    attacker_ip = "192.168.1.99"
    legit_ip = "192.168.1.100"

    # First 5 failures raise PairCodeInvalidError
    for _ in range(5):
        with pytest.raises(PairCodeInvalidError):
            pair(
                store=store,
                code="WRONGCOD",
                device_name="Attacker",
                platform="android",
                client_ip=attacker_ip,
                server_info=server_info,
                rate_limiter=limiter,
            )

    # 6th attempt is locked: raises PairRateLimitedError (HTTP 429)
    with pytest.raises(PairRateLimitedError) as exc_info:
        pair(
            store=store,
            code="WRONGCOD",
            device_name="Attacker",
            platform="android",
            client_ip=attacker_ip,
            server_info=server_info,
            rate_limiter=limiter,
        )
    assert exc_info.value.kind == "PAIR_RATE_LIMITED"
    assert exc_info.value.status_code == 429
    assert "too many failed pairing attempts" in str(exc_info.value)

    # Meanwhile, legitimate IP is unaffected and can pair successfully
    code, _ = generate_pair_code(store)
    res = pair(
        store=store,
        code=code,
        device_name="Legit",
        platform="ios",
        client_ip=legit_ip,
        server_info=server_info,
        rate_limiter=limiter,
    )
    assert res.scope == "mobile"
