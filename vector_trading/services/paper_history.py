"""The stored history of a paper session equals what its replay makes (Spec 15, section 8.1).

A restart steps a fresh simulator through the stored bars and decisions. Fill ids are positional
(``F000001``, ``F000002``, ...), so when the replay sizes orders differently from the build or the
settings that wrote the file, it makes other fills under the same ids. The replay is what the
session now holds, so the stored ``fills`` and ``equity`` rows are made equal to it: a row that
differs is rewritten, a row the replay does not make is removed, a missing row is added. Nothing
is rewritten when the rows already agree, which is every restart under the same build and settings.
"""

from __future__ import annotations

import sqlite3
from typing import Any

FILL_SQL = "INSERT INTO fills VALUES (?,?,?,?,?,?,?,?,?,?)"
EQUITY_SQL = "INSERT INTO equity VALUES (?,?,?,?,?,?)"
_STORED_FILLS = "SELECT * FROM fills ORDER BY rowid"
_STORED_EQUITY = "SELECT * FROM equity ORDER BY rowid"
_CLEAR_FILLS = "DELETE FROM fills"
_CLEAR_EQUITY = "DELETE FROM equity"

Row = tuple[Any, ...]


def fill_row(trade: dict[str, Any]) -> Row:
    """The ``fills`` row of one trade of a simulator step."""
    return (
        trade["fill_id"],
        trade["client_id"],
        trade["datetime"],
        trade["symbol"],
        trade["side"],
        trade["qty"],
        trade["price"],
        trade["fee"],
        trade["pnl"],
        trade["reason"],
    )


def equity_row(stamp: str, equity: dict[str, Any], decided: bool) -> Row:
    """The ``equity`` row of one simulator step."""
    return (
        stamp,
        equity["cash"],
        equity["positions_value"],
        equity["equity"],
        equity["drawdown"],
        int(decided),
    )


def _stored(conn: sqlite3.Connection, select: str) -> list[Row]:
    return [tuple(row) for row in conn.execute(select)]


def _differences(stored: list[Row], made: list[Row]) -> tuple[int, int, int]:
    """How many rows of ``made`` the file lacks, holds differently, and holds beyond ``made``."""
    have = {row[0]: row for row in stored}
    want = {row[0]: row for row in made}
    added = sum(1 for key in want if key not in have)
    rewritten = sum(1 for key, row in want.items() if key in have and have[key] != row)
    removed = sum(1 for key in have if key not in want)
    return added, rewritten, removed


def _rebuild(conn: sqlite3.Connection, clear: str, insert: str, made: list[Row]) -> None:
    """Replace the stored rows by ``made``, in replay order: the order they were first stored."""
    conn.execute(clear)
    conn.executemany(insert, made)


def reconcile(conn: sqlite3.Connection, fills: list[Row], equity: list[Row]) -> dict[str, int]:
    """Make the stored ``fills`` and ``equity`` rows equal to the replay's.

    Returns the number of rows changed per kind: all zero when every stored row already equals the
    replay's. The caller records one event when any is not zero."""
    changed = {"fills_added": 0, "fills_rewritten": 0, "fills_removed": 0, "equity_rows": 0}
    added, rewritten, removed = _differences(_stored(conn, _STORED_FILLS), fills)
    if added or rewritten or removed:
        _rebuild(conn, _CLEAR_FILLS, FILL_SQL, fills)
        changed.update(fills_added=added, fills_rewritten=rewritten, fills_removed=removed)
    added, rewritten, removed = _differences(_stored(conn, _STORED_EQUITY), equity)
    if added or rewritten or removed:
        _rebuild(conn, _CLEAR_EQUITY, EQUITY_SQL, equity)
        changed["equity_rows"] = added + rewritten + removed
    return changed
