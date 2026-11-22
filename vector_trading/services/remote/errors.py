"""Exceptions for remote mode operations (Spec 30 section 3.12)."""

from __future__ import annotations


class PairCodeInvalid(Exception):
    """Raised when a pairing code is unknown, used, expired, or malformed."""


class PairRateLimited(Exception):
    """Raised when pairing attempts exceed the rate limit (HTTP 429)."""

    def __init__(self, retry_after: int) -> None:
        super().__init__(f"too many wrong pairing codes; try again in {retry_after} s")
        self.retry_after = retry_after


class CommandForbidden(Exception):
    """Raised when the scope refuses an argv or stdin (HTTP 403)."""

    def __init__(self, command: str, reason: str, option: str | None = None) -> None:
        if command:
            msg = f"'{command}' is not allowed from a phone ({reason})"
        else:
            msg = f"this command is not allowed from a phone ({reason})"
        super().__init__(msg)
        self.command = command
        self.reason = reason
        self.option = option


__all__ = [
    "CommandForbidden",
    "PairCodeInvalid",
    "PairRateLimited",
]
