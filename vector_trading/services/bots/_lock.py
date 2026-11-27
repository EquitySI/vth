"""Cross-process write lock for the bots directory (Spec 31 section 2.6) and the non-blocking
single-instance file locks of schedules (Spec 32 section 8.2)."""

from __future__ import annotations

import contextlib
import os
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path

from vector_trading.services.bots.errors import BotBusy

_POLL_INTERVAL_SECONDS = 0.05


class _ThreadDepths(threading.local):
    """Per-thread lock depths, keyed by the resolved bots root."""

    def __init__(self) -> None:
        self.depths: dict[str, int] = {}


_thread_depths = _ThreadDepths()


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

    The lock is re-entrant per thread and per resolved root: a nested ``with bots_lock(root)``
    in the same thread only raises a depth counter, and the outermost call takes the file lock
    and releases it when the depth returns to zero. Another thread or process still waits for
    the lock and raises :class:`BotBusy` after ``timeout`` seconds.
    """
    key = str(root.resolve())
    depth = _thread_depths.depths.get(key, 0)
    if depth:
        _thread_depths.depths[key] = depth + 1
        try:
            yield
        finally:
            _thread_depths.depths[key] = depth
        return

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
    _thread_depths.depths[key] = 1
    try:
        while True:
            try:
                _try_lock(fd)
                acquired = True
                break
            except OSError:
                now = time.monotonic()
                if now >= deadline:
                    raise BotBusy("another vth process is changing bots; try again") from None
                time.sleep(min(_POLL_INTERVAL_SECONDS, deadline - now))
        yield
    finally:
        _thread_depths.depths.pop(key, None)
        if acquired:
            with contextlib.suppress(OSError):
                _unlock(fd)
        with contextlib.suppress(OSError):
            os.close(fd)


class FileLock:
    """A non-blocking, non-re-entrant exclusive lock on one file (Spec 32 section 8.2).

    Each instance keeps its own open file descriptor, so two instances on the same path
    conflict inside one process exactly as they do across processes. Acquiring creates the
    parent directories (``0700``) and the file (``0600``); release is idempotent.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self._fd: int | None = None

    @property
    def held(self) -> bool:
        """Whether this instance currently holds the lock."""
        return self._fd is not None

    def try_acquire(self) -> bool:
        """Try to take the lock without waiting; return whether this instance holds it."""
        if self._fd is not None:
            return True
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name == "posix":
            with contextlib.suppress(OSError):
                self.path.parent.chmod(0o700)
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        if os.name == "posix":
            with contextlib.suppress(OSError):
                os.chmod(self.path, 0o600)
        try:
            _try_lock(fd)
        except OSError:
            with contextlib.suppress(OSError):
                os.close(fd)
            return False
        self._fd = fd
        return True

    def release(self) -> None:
        """Release the lock; doing nothing when this instance does not hold it."""
        fd = self._fd
        if fd is None:
            return
        self._fd = None
        with contextlib.suppress(OSError):
            _unlock(fd)
        with contextlib.suppress(OSError):
            os.close(fd)


def is_locked(path: Path) -> bool:
    """Whether another holder has the file lock; ``False`` when the file does not exist."""
    if not path.exists():
        return False
    lock = FileLock(path)
    if lock.try_acquire():
        lock.release()
        return False
    return True


__all__ = ["FileLock", "bots_lock", "is_locked"]
