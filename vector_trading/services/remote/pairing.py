"""Pairing protocol: code generation, normalization, and rate limiting (Spec 30 section 3)."""

from __future__ import annotations

import math
import secrets
import threading
from collections.abc import Callable

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ALPHABET_SET = frozenset(ALPHABET)
_CROCKFORD_TRANS = str.maketrans({"I": "1", "L": "1", "O": "0"})


def new_code() -> str:
    """Generate an 8-character Crockford base32 pairing code."""
    return "".join(secrets.choice(ALPHABET) for _ in range(8))


def normalize_code(text: str) -> str | None:
    """Normalize a pairing code according to Spec 30 section 3.4.

    Upper-case; remove '-' and whitespace; map I and L to 1, and O to 0.
    Returns exactly 8 Crockford base32 characters, or None if invalid.
    """
    cleaned = text.strip().replace("-", "").replace(" ", "").upper()
    translated = cleaned.translate(_CROCKFORD_TRANS)
    if len(translated) != 8:
        return None
    if any(c not in _ALPHABET_SET for c in translated):
        return None
    return translated


def format_code(code: str) -> str:
    """Format an 8-character code as ABCD-EFGH for human display."""
    norm = normalize_code(code)
    if norm is not None and len(norm) == 8:
        return f"{norm[:4]}-{norm[4:]}"
    return code


def new_token() -> str:
    """Generate a 43-character URL-safe device token (32 bytes)."""
    return secrets.token_urlsafe(32)


class RateLimiter:
    """In-memory rate limiter per client address and server-wide (Spec 30 §3.5)."""

    def __init__(
        self,
        clock: Callable[[], float],
        per_address: int = 5,
        window: float = 60.0,
        lock: float = 60.0,
        server_limit: int = 30,
    ) -> None:
        self._clock = clock
        self._per_address = per_address
        self._window = window
        self._lock_time = lock
        self._server_limit = server_limit
        self._lock = threading.Lock()
        self._address_failures: dict[str, list[float]] = {}
        self._address_locked_until: dict[str, float] = {}
        self._server_failures: list[float] = []
        self._server_locked_until: float = 0.0

    def retry_after(self, address: str) -> int:
        """Return remaining lock seconds rounded up (at least 1), or 0 if not locked."""
        now = self._clock()
        with self._lock:
            # Check server-wide lock first
            remaining_server = self._server_locked_until - now
            remaining_address = self._address_locked_until.get(address, 0.0) - now
            remaining = max(remaining_server, remaining_address)
            if remaining > 0:
                return max(1, math.ceil(remaining))
            return 0

    def tries_left(self, address: str) -> int:
        """The wrong codes ``address`` may still send before it is locked (0 while locked)."""
        now = self._clock()
        with self._lock:
            if self._address_locked_until.get(address, 0.0) > now:
                return 0
            cutoff = now - self._window
            recent = [t for t in self._address_failures.get(address, []) if t > cutoff]
            return max(0, self._per_address - len(recent))

    def failure(self, address: str) -> None:
        """Record a pairing failure for an address and server-wide."""
        now = self._clock()
        with self._lock:
            cutoff = now - self._window

            # 1. Update address failures
            addr_list = [t for t in self._address_failures.get(address, []) if t > cutoff]
            addr_list.append(now)
            if len(addr_list) >= self._per_address:
                self._address_locked_until[address] = now + self._lock_time
                self._address_failures.pop(address, None)
            else:
                self._address_failures[address] = addr_list

            # 2. Update server-wide failures
            server_list = [t for t in self._server_failures if t > cutoff]
            server_list.append(now)
            if len(server_list) >= self._server_limit:
                self._server_locked_until = now + self._lock_time
                self._server_failures.clear()
            else:
                self._server_failures = server_list

    def success(self, address: str) -> None:
        """Record a successful pairing; clears failures for this address."""
        with self._lock:
            self._address_failures.pop(address, None)
            self._address_locked_until.pop(address, None)


__all__ = [
    "ALPHABET",
    "RateLimiter",
    "format_code",
    "new_code",
    "new_token",
    "normalize_code",
]
