"""Tests for pairing: alphabet, normalization, and rate limiting (Spec 30 §3.4, §3.5, §8.1)."""

from __future__ import annotations

import re

from vector_trading.services.remote.pairing import (
    ALPHABET,
    RateLimiter,
    format_code,
    new_code,
    new_token,
    normalize_code,
)


def test_alphabet_and_code_generation() -> None:
    # 32 Crockford base32 characters: no I, L, O, U
    assert len(ALPHABET) == 32
    assert "I" not in ALPHABET
    assert "L" not in ALPHABET
    assert "O" not in ALPHABET
    assert "U" not in ALPHABET

    code = new_code()
    assert len(code) == 8
    assert all(c in ALPHABET for c in code)

    formatted = format_code(code)
    assert len(formatted) == 9
    assert formatted[4] == "-"
    assert formatted.replace("-", "") == code


def test_code_normalization_crockford() -> None:
    # Lowercase, spaces, dashes
    assert normalize_code("abcd-efgh") == "ABCDEFGH"
    assert normalize_code("  abcd efgh  ") == "ABCDEFGH"
    assert normalize_code("a-b-c-d-e-f-g-h") == "ABCDEFGH"

    # I, L -> 1, O -> 0
    assert normalize_code("ilo01234") == "11001234"
    assert normalize_code("ILO01234") == "11001234"

    # Invalid lengths return None
    assert normalize_code("ABC") is None
    assert normalize_code("123456789") is None

    # Invalid characters return None (e.g. 'U' which Crockford excludes)
    assert normalize_code("ABCDEFG!") is None
    assert normalize_code("ABCDEFGU") is None


def test_token_generation() -> None:
    token = new_token()
    assert len(token) == 43
    assert re.match(r"^[A-Za-z0-9_-]{43}$", token)


def test_rate_limiter_per_address_five_failures() -> None:
    current_time = 100.0

    def clock() -> float:
        return current_time

    limiter = RateLimiter(clock=clock, per_address=5, window=60.0, lock=60.0, server_limit=30)
    addr = "192.168.1.100"

    assert limiter.retry_after(addr) == 0

    # 4 failures: not locked
    for _ in range(4):
        limiter.failure(addr)
        assert limiter.retry_after(addr) == 0

    # 5th failure: locks for 60 s
    limiter.failure(addr)
    assert limiter.retry_after(addr) == 60

    # Advance 20.2 seconds
    current_time += 20.2
    assert limiter.retry_after(addr) == 40

    # Advance 40 seconds (total 60.2): unlocked
    current_time += 40.0
    assert limiter.retry_after(addr) == 0


def test_rate_limiter_success_clears_address() -> None:
    current_time = 100.0
    limiter = RateLimiter(clock=lambda: current_time, per_address=5, window=60.0, lock=60.0)
    addr = "10.0.0.5"

    for _ in range(4):
        limiter.failure(addr)
    assert limiter.retry_after(addr) == 0

    # Success clears address failure history
    limiter.success(addr)

    # 2 more failures do not lock
    limiter.failure(addr)
    limiter.failure(addr)
    assert limiter.retry_after(addr) == 0


def test_rate_limiter_server_wide_thirty_failures() -> None:
    current_time = 500.0
    limiter = RateLimiter(
        clock=lambda: current_time, per_address=5, window=60.0, lock=60.0, server_limit=30
    )

    # 29 failures across distinct addresses
    for i in range(29):
        limiter.failure(f"192.168.1.{i}")
        assert limiter.retry_after(f"192.168.1.{i}") == 0
        assert limiter.retry_after("10.0.0.1") == 0

    # 30th failure locks the ENTIRE server
    limiter.failure("192.168.1.99")

    # Even a brand new address is now locked
    assert limiter.retry_after("10.0.0.1") == 60
    assert limiter.retry_after("any.ip.address") == 60

    # After 60 seconds, server unlocks
    current_time += 60.1
    assert limiter.retry_after("10.0.0.1") == 0
