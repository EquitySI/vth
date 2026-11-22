"""Exceptions for remote mode operations."""

from __future__ import annotations

from typing import Any


class RemoteError(Exception):
    """Base class for remote service exceptions."""

    def __init__(
        self,
        kind: str,
        message: str,
        status_code: int,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.status_code = status_code
        self.details = details or {}


class UnauthorizedError(RemoteError):
    """Raised when authentication fails (HTTP 401)."""

    def __init__(self, message: str = "unauthorized: valid device token required.") -> None:
        super().__init__(kind="UNAUTHORIZED", message=message, status_code=401)


class ForbiddenCommandError(RemoteError):
    """Raised when a command or option is not allowed under the scope (HTTP 403)."""

    def __init__(self, command: str, message: str = "") -> None:
        msg = message or f"command '{command}' is not allowed in remote mode."
        super().__init__(
            kind="FORBIDDEN_COMMAND",
            message=msg,
            status_code=403,
            details={"command": command},
        )
        self.command = command


class PairCodeInvalidError(RemoteError):
    """Raised when a pairing code is unknown, expired, or already used (HTTP 401)."""

    def __init__(self, message: str = "invalid, expired, or already used pairing code.") -> None:
        super().__init__(kind="PAIR_CODE_INVALID", message=message, status_code=401)


class PairRateLimitedError(RemoteError):
    """Raised when pairing attempts exceed the rate limit (HTTP 429)."""

    def __init__(
        self, message: str = "too many failed pairing attempts. Try again in 60 seconds."
    ) -> None:
        super().__init__(kind="PAIR_RATE_LIMITED", message=message, status_code=429)


__all__ = [
    "ForbiddenCommandError",
    "PairCodeInvalidError",
    "PairRateLimitedError",
    "RemoteError",
    "UnauthorizedError",
]
