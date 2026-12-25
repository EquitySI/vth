"""The clock of a harness that cannot reach its model service (Spec 29 sections 2.2 and 6.2).

Some CLIs try again without an end, or for many minutes, while they print nothing. A driver starts
the clock at the first connection failure its harness reports and clears it when the harness gets
an answer. The driver's watcher thread reads the clock, because no record arrives during a wait.
"""

from __future__ import annotations

import threading
import time

from vector_trading.services.chat.redact import error_detail

__all__ = ["CONNECT_LIMIT_SECONDS", "ConnectionClock"]

#: How long a harness may try to connect, from the first failure it reports.
CONNECT_LIMIT_SECONDS = 60.0


class ConnectionClock:
    """Runs from the first connection failure of a turn until the harness gets an answer."""

    def __init__(self, limit: float) -> None:
        self._limit = limit
        self._lock = threading.Lock()
        self._since: float | None = None
        self._last = ""
        self._ran_out = False

    def fail(self, error: str) -> None:
        """The harness could not connect. A later failure keeps the start of the first one."""
        with self._lock:
            self._last = error
            if self._since is None:
                self._since = time.monotonic()

    def clear(self) -> None:
        """The harness got an answer."""
        with self._lock:
            self._since = None

    def ran_out(self) -> bool:
        """True once the limit passed; it stays true, because the turn is being ended."""
        with self._lock:
            if self._since is not None and time.monotonic() - self._since > self._limit:
                self._ran_out = True
            return self._ran_out

    def message(self, harness: str) -> str:
        """The error of the turn that was ended."""
        detail = error_detail(self._last, limit=200)
        suffix = f" ({detail})" if detail else ""
        return (
            f"Harness '{harness}' failed: could not reach the model service for "
            f"{self._limit:g} s{suffix}"
        )
