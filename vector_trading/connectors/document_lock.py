"""One change of an account document as one step under the account lock (Spec 33 section 5.6).

``enable``, ``disable``, the ``updated_at`` stamp of ``halt`` and every save of ``auth`` read the
account document, apply their one change and save it while they hold the account's file lock
(``<home>/connectors/locks/<stem>.lock``, the lock ``submit`` and ``cancel`` hold). So two
processes that change one document each keep their own change.

The wait polls every 50 ms for up to ``lock_wait`` seconds on the service's monotonic clock, and
for no more than ``lock_wait`` seconds of polls when that clock does not move; a longer wait is
``CONNECTOR_RATE_LIMITED`` with ``retry_after`` 1 and nothing is changed. A call
made while its own context already holds the lock (``submit``, ``cancel`` and the sign-in inside
them) does not take it again, so no call waits for itself. A call on the event loop of a process
whose other task holds the account cannot see that task move on while it waits, so it is refused
at once.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import math
import time
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Final

from vector_trading.connectors import account_files
from vector_trading.connectors.errors import RateLimited
from vector_trading.services.bots._lock import FileLock

__all__ = ["DocumentLock"]

_POLL_SECONDS: Final = 0.05

#: The account lock files the current context holds, by resolved path.
_held: contextvars.ContextVar[frozenset[str]] = contextvars.ContextVar(
    "account_locks_held", default=frozenset()
)


def _busy(key: str) -> RateLimited:
    return RateLimited(
        f"another call is using account '{key}'. Retry in a second.",
        retry_after=1,
    )


def _on_event_loop() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


class DocumentLock:
    """The account lock of one home, for a load-change-save of an account document.

    ``tasks`` is the service's map of in-process ``asyncio.Lock`` objects by account key.
    """

    def __init__(
        self,
        root: Path,
        *,
        lock_wait: float,
        monotonic: Callable[[], float],
        tasks: Mapping[str, asyncio.Lock],
    ) -> None:
        self._root = root
        self._lock_wait = lock_wait
        self._monotonic = monotonic
        self._tasks = tasks

    def _path(self, connector: str, account: str) -> Path:
        return account_files.lock_file(self._root, connector, account)

    @contextlib.contextmanager
    def marked(self, connector: str, account: str) -> Iterator[None]:
        """Record that the current context holds the account lock it has just taken."""
        token = _held.set(_held.get() | {str(self._path(connector, account).resolve())})
        try:
            yield
        finally:
            _held.reset(token)

    @contextlib.contextmanager
    def hold(self, connector: str, account: str) -> Iterator[None]:
        """Hold the account's file lock for one load-change-save; raise ``RateLimited`` on a wait
        longer than ``lock_wait``. A context that holds it already goes on without waiting."""
        path = self._path(connector, account)
        if str(path.resolve()) in _held.get():
            yield
            return
        key = f"{connector}:{account}"
        task_lock = self._tasks.get(key)
        if task_lock is not None and task_lock.locked() and _on_event_loop():
            raise _busy(key)
        lock = FileLock(path)
        deadline = self._monotonic() + self._lock_wait
        polls = math.ceil(max(0.0, self._lock_wait) / _POLL_SECONDS)
        while not lock.try_acquire():
            if polls <= 0 or self._monotonic() >= deadline:
                raise _busy(key)
            polls -= 1
            time.sleep(_POLL_SECONDS)
        try:
            with self.marked(connector, account):
                yield
        finally:
            lock.release()
