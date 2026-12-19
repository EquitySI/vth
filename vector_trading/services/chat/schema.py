"""The columns a chat database of an earlier version gets (``sessions`` and ``messages``)."""

from __future__ import annotations

import sqlite3

__all__ = ["add_missing_columns", "upgrade"]

#: The columns added to a table after it was first made, as ``(name, definition)``.
_COLUMNS: dict[str, tuple[tuple[str, str], ...]] = {
    "sessions": (
        ("reasoning", "TEXT"),
        ("bot_id", "TEXT"),
        ("schedule_id", "TEXT"),
        ("home", "INTEGER NOT NULL DEFAULT 0"),
        ("home_until", "TEXT"),
    ),
    "messages": (
        ("harness", "TEXT"),
        ("model", "TEXT"),
        ("context_json", "TEXT"),
        ("items_json", "TEXT"),
    ),
}


def _columns_of(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table});").fetchall()}


def _missing(conn: sqlite3.Connection) -> bool:
    """Whether a table lacks one of its later columns."""
    return any(
        name not in _columns_of(conn, table)
        for table, columns in _COLUMNS.items()
        for name, _ in columns
    )


def add_missing_columns(
    conn: sqlite3.Connection,
    table: str,
    present: set[str],
    columns: tuple[tuple[str, str], ...],
) -> None:
    """``ALTER TABLE ... ADD COLUMN`` for each of ``columns`` not in ``present``.

    A column another process added after ``present`` was read counts as added.
    """
    for name, definition in columns:
        if name in present:
            continue
        try:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition};")
        except sqlite3.OperationalError as exc:
            if "duplicate column name" not in str(exc):
                raise


def upgrade(conn: sqlite3.Connection) -> None:
    """Add the columns an older database lacks, once, even when several processes try at once.

    The check is read first, so an up-to-date database takes no write lock. A missing column is
    added in one write transaction (``BEGIN IMMEDIATE``) that reads the columns again, so the
    process that waited for the lock finds the work done; "duplicate column name" is treated as
    done as well.
    """
    if not _missing(conn):
        return
    conn.commit()
    previous = conn.isolation_level
    conn.isolation_level = None
    try:
        conn.execute("BEGIN IMMEDIATE;")
        try:
            for table, columns in _COLUMNS.items():
                add_missing_columns(conn, table, _columns_of(conn, table), columns)
        except BaseException:
            conn.execute("ROLLBACK;")
            raise
        conn.execute("COMMIT;")
    finally:
        conn.isolation_level = previous
