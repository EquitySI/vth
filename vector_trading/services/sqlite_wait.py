"""Waiting for the lock of a SQLite file that several processes use at once.

A writer keeps the lock while its commit reaches the disk, which takes seconds on a busy one, and
the callers behind it wait for each other. SQLite's own wait (``timeout=5``) fails them with
``database is locked`` for two reasons: a queue of a few such commits is longer than 5 s, and its
looks are up to 100 ms apart, so they keep missing the short moments in which the file is free.
The waits here look in short, even steps and end after :data:`WAIT_SECONDS`.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable
from typing import Final, TypeVar

T = TypeVar("T")

#: As long as a send waits for its account lock (Spec 33 section 5.6): it ends a wait for a
#: writer that hangs. A caller whose turn comes goes on at once.
WAIT_SECONDS: Final = 30.0
PAUSE_SECONDS: Final = 0.005


def once_free(conn: sqlite3.Connection, run: Callable[[], T]) -> T:
    """What ``run()`` returns, called again while it finds the file busy, for up to
    ``WAIT_SECONDS``. ``run`` uses ``conn`` and must be safe to repeat after a busy file."""
    own = int(conn.execute("PRAGMA busy_timeout;").fetchone()[0])
    conn.execute("PRAGMA busy_timeout=0;")
    deadline = time.monotonic() + WAIT_SECONDS
    try:
        while True:
            try:
                return run()
            except sqlite3.OperationalError as exc:
                # The low byte is the primary code of an extended one.
                busy = getattr(exc, "sqlite_errorcode", 0) & 0xFF == sqlite3.SQLITE_BUSY
                if not busy or time.monotonic() >= deadline:
                    raise
            time.sleep(PAUSE_SECONDS)
    finally:
        conn.execute(f"PRAGMA busy_timeout={own};")


def begin_write(conn: sqlite3.Connection) -> None:
    """``BEGIN IMMEDIATE``, once the writers before this one are done. ``conn`` is in autocommit
    mode (``isolation_level=None``)."""
    once_free(conn, lambda: conn.execute("BEGIN IMMEDIATE;"))
