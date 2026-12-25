"""Waiting for the lock of a SQLite file (``vector_trading/services/sqlite_wait.py``)."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from vector_trading.services import sqlite_wait


@pytest.fixture
def pair(tmp_path: Path) -> Iterator[tuple[sqlite3.Connection, sqlite3.Connection]]:
    """Two connections to one file; the second keeps a wait of its own of 5 s."""
    path = tmp_path / "x.sqlite3"
    with (
        closing(sqlite3.connect(path, isolation_level=None)) as holder,
        closing(sqlite3.connect(path, isolation_level=None, timeout=5.0)) as waiter,
    ):
        holder.execute("CREATE TABLE t (n INTEGER)")
        yield holder, waiter


def test_the_write_begins_when_the_holder_is_done(
    pair: tuple[sqlite3.Connection, sqlite3.Connection], monkeypatch: pytest.MonkeyPatch
) -> None:
    holder, waiter = pair
    holder.execute("BEGIN IMMEDIATE")
    pauses: list[float] = []

    def pause(seconds: float) -> None:
        pauses.append(seconds)
        if len(pauses) == 50:
            holder.execute("COMMIT")

    monkeypatch.setattr(sqlite_wait.time, "sleep", pause)
    sqlite_wait.begin_write(waiter)
    assert waiter.in_transaction
    assert pauses == [sqlite_wait.PAUSE_SECONDS] * 50  # even steps, never longer ones
    assert waiter.execute("PRAGMA busy_timeout").fetchone()[0] == 5000


def test_a_holder_that_never_ends_is_reported(
    pair: tuple[sqlite3.Connection, sqlite3.Connection], monkeypatch: pytest.MonkeyPatch
) -> None:
    holder, waiter = pair
    holder.execute("BEGIN IMMEDIATE")
    monkeypatch.setattr(sqlite_wait, "WAIT_SECONDS", 0.05)
    with pytest.raises(sqlite3.OperationalError, match="locked"):
        sqlite_wait.begin_write(waiter)
    assert not waiter.in_transaction
    assert waiter.execute("PRAGMA busy_timeout").fetchone()[0] == 5000


def test_another_error_is_raised_at_once(
    pair: tuple[sqlite3.Connection, sqlite3.Connection],
) -> None:
    _, waiter = pair
    runs: list[int] = []

    def run() -> None:
        runs.append(1)
        waiter.execute("SELECT * FROM absent")

    with pytest.raises(sqlite3.OperationalError, match="no such table"):
        sqlite_wait.once_free(waiter, run)
    assert runs == [1]
