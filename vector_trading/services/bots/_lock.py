"""Cross-process write lock for the bots directory (Spec 31 section 2.6)."""

from __future__ import annotations

import contextlib
import os
import sys
import time
from collections.abc import Iterator
from pathlib import Path

from vector_trading.services.bots.errors import BotBusy

_POLL_INTERVAL_SECONDS = 0.05

if sys.platform == "win32":
    import msvcrt

    def _try_lock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

    def _unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _try_lock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


@contextlib.contextmanager
def bots_lock(root: Path, timeout: float = 5.0) -> Iterator[None]:
    """Acquire an exclusive lock on ``<root>/.lock``, polling every 50 ms.

    Raises :class:`BotBusy` if the lock cannot be acquired within ``timeout`` seconds.
    """
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        with contextlib.suppress(OSError):
            os.chmod(root, 0o700)

    lock_path = root / ".lock"
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    if os.name == "posix":
        with contextlib.suppress(OSError):
            os.chmod(lock_path, 0o600)

    deadline = time.monotonic() + max(0.0, timeout)
    acquired = False
    try:
        while True:
            try:
                _try_lock(fd)
                acquired = True
                break
            except OSError:
                now = time.monotonic()
                if now >= deadline:
                    raise BotBusy("another pbt process is changing bots; try again") from None
                time.sleep(min(_POLL_INTERVAL_SECONDS, deadline - now))
        yield
    finally:
        if acquired:
            with contextlib.suppress(OSError):
                _unlock(fd)
        with contextlib.suppress(OSError):
            os.close(fd)


__all__ = ["bots_lock"]
