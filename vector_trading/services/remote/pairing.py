"""Pairing protocol: code generation, normalization, rate limiting, and verification."""

from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any

from vector_trading.services.remote.errors import PairCodeInvalidError, PairRateLimitedError
from vector_trading.services.remote.store import PairCodeRow, RemoteStore

CROCKFORD_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def normalize_code(code: str) -> str:
    """Normalize a pairing code: remove dashes/spaces, uppercase, map I/L->1 and O->0."""
    cleaned = code.strip().replace("-", "").replace(" ", "").upper()
    trans = str.maketrans({"I": "1", "L": "1", "O": "0"})
    return cleaned.translate(trans)


def generate_code() -> str:
    """Generate an 8-character Crockford base32 code."""
    return "".join(secrets.choice(CROCKFORD_ALPHABET) for _ in range(8))


def format_code(code: str) -> str:
    """Format an 8-char code as ABCD-EFGH for readability."""
    norm = normalize_code(code)
    if len(norm) == 8:
        return f"{norm[:4]}-{norm[4:]}"
    return norm


def generate_pair_code(
    store: RemoteStore, ttl_seconds: int = 300, label: str | None = None
) -> tuple[str, PairCodeRow]:
    """Generate and store a new pairing code. Returns (formatted_code, row)."""
    code = generate_code()
    row = store.create_pair_code(code, ttl_seconds=ttl_seconds, label=label)
    return format_code(code), row


class RateLimiter:
    """In-memory rate limiter per client IP: 5 failures per minute, then 60s lock."""

    def __init__(
        self,
        max_failures: int = 5,
        window_seconds: float = 60.0,
        lock_seconds: float = 60.0,
    ) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self.lock_seconds = lock_seconds
        self._lock = threading.Lock()
        self._failures: dict[str, list[float]] = {}
        self._locks: dict[str, float] = {}

    def check(self, client_ip: str) -> None:
        now = time.monotonic()
        with self._lock:
            locked_until = self._locks.get(client_ip, 0.0)
            if now < locked_until:
                remaining = max(1, int(locked_until - now))
                raise PairRateLimitedError(
                    f"too many failed pairing attempts. Locked for {remaining} seconds."
                )
            if client_ip in self._locks and now >= locked_until:
                del self._locks[client_ip]
                self._failures.pop(client_ip, None)

    def record_failure(self, client_ip: str) -> None:
        now = time.monotonic()
        with self._lock:
            failures = self._failures.setdefault(client_ip, [])
            failures = [t for t in failures if t > now - self.window_seconds]
            failures.append(now)
            self._failures[client_ip] = failures
            if len(failures) >= self.max_failures:
                self._locks[client_ip] = now + self.lock_seconds

    def record_success(self, client_ip: str) -> None:
        with self._lock:
            self._failures.pop(client_ip, None)
            self._locks.pop(client_ip, None)

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()
            self._locks.clear()


PAIR_RATE_LIMITER = RateLimiter()


@dataclass(frozen=True)
class PairResult:
    device_id: str
    token: str
    scope: str
    server: dict[str, Any]


def pair(
    store: RemoteStore,
    code: str,
    device_name: str,
    platform: str,
    client_ip: str,
    server_info: dict[str, Any],
    rate_limiter: RateLimiter | None = None,
) -> PairResult:
    """Pair a device with the server using a one-time pairing code."""
    limiter = rate_limiter or PAIR_RATE_LIMITER
    limiter.check(client_ip)

    norm_code = normalize_code(code)
    code_row = store.consume_pair_code(norm_code)
    if code_row is None:
        limiter.record_failure(client_ip)
        raise PairCodeInvalidError()

    limiter.record_success(client_ip)
    # Generate a 43-character URL-safe token (32 bytes)
    token = secrets.token_urlsafe(32)
    device = store.create_device(
        name=device_name,
        platform=platform,
        scope="mobile",
        token=token,
        client_ip=client_ip,
    )
    return PairResult(
        device_id=device.id,
        token=token,
        scope="mobile",
        server=server_info,
    )


__all__ = [
    "CROCKFORD_ALPHABET",
    "PAIR_RATE_LIMITER",
    "PairResult",
    "RateLimiter",
    "format_code",
    "generate_code",
    "generate_pair_code",
    "normalize_code",
    "pair",
]
