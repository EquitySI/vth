"""The streaming calls of a server that still run, so its shutdown can end them."""

from __future__ import annotations

import threading
import time
from typing import Any

__all__ = ["RunningCalls", "stop_running_calls"]


class RunningCalls:
    """The streaming calls of one server that still run: their cancel token and worker thread.

    A chat turn belongs to the server, not to the request that started it, so a turn can outlive
    its client. The server's shutdown cancels every call that still runs and waits for it, which
    ends the program of a turn nobody reads any more.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._calls: dict[str, tuple[Any, threading.Thread]] = {}

    def add(self, call_id: str, token: Any, worker: threading.Thread) -> None:
        with self._lock:
            self._calls[call_id] = (token, worker)

    def done(self, call_id: str) -> None:
        with self._lock:
            self._calls.pop(call_id, None)

    def stop_all(self, timeout: float) -> list[str]:
        """Cancel every running call and wait up to ``timeout`` seconds for them to end.

        Returns the ids of the calls that did not end in time.
        """
        with self._lock:
            calls = dict(self._calls)
        for token, _worker in calls.values():
            token.cancel()
        deadline = time.monotonic() + timeout
        for _token, worker in calls.values():
            worker.join(max(0.0, deadline - time.monotonic()))
        return [call_id for call_id, (_t, worker) in calls.items() if worker.is_alive()]


def stop_running_calls(app: Any, timeout: float = 15.0) -> list[str]:
    """Stop the streaming calls of ``app`` that still run (the server's shutdown)."""
    running: RunningCalls | None = getattr(app.state, "running_calls", None)
    return running.stop_all(timeout) if running is not None else []
