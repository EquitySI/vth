"""Atomic file writes using dot-prefixed temporary files (Spec 31 section 2.6)."""

from __future__ import annotations

import contextlib
import itertools
import os
import threading
from pathlib import Path

_COUNTER = itertools.count(1)
_COUNTER_LOCK = threading.Lock()


def _next_count() -> int:
    with _COUNTER_LOCK:
        return next(_COUNTER)


def atomic_write(path: Path, data: bytes) -> None:
    """Atomically write ``data`` to ``path`` via a dot-prefixed temporary file.

    Writes ``path.parent / f".{path.name}.tmp.{os.getpid()}.{n}"``, flushes, calls
    ``os.fsync``, sets mode ``0600`` on POSIX, and replaces ``path``. On any failure,
    removes the temporary file and re-raises.
    """
    n = _next_count()
    tmp = path.parent / f".{path.name}.tmp.{os.getpid()}.{n}"
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if os.name == "posix":
            with contextlib.suppress(OSError):
                os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


__all__ = ["atomic_write"]
