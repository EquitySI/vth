"""The tables of the chat database, and the columns a database of an earlier version gets."""

from __future__ import annotations

import sqlite3

from vector_trading.services.sqlite_wait import begin_write, once_free

__all__ = ["add_missing_columns", "prepare"]

_TABLES = (
    """
    CREATE TABLE IF NOT EXISTS sessions (
        id TEXT PRIMARY KEY,
        harness TEXT NOT NULL,
        model TEXT NOT NULL,
        conversation_id TEXT,
        title TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        reasoning TEXT,
        bot_id TEXT,
        schedule_id TEXT
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS messages (
        id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
        role TEXT NOT NULL,
        content TEXT NOT NULL,
        created_at TEXT NOT NULL,
        usage TEXT
    );
    """,
)
#: Made after the later columns, which they name.
_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_sessions_bot ON sessions(bot_id, updated_at);",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_sessions_home ON sessions(bot_id) WHERE home = 1;",
    "CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, created_at);",
    "CREATE INDEX IF NOT EXISTS idx_messages_from ON messages(from_session) "
    "WHERE from_session IS NOT NULL;",
)
_SEARCH = """
    CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
        message_id UNINDEXED,
        session_id UNINDEXED,
        content
    );
"""
_NAMES = frozenset(
    {
        "sessions",
        "messages",
        "idx_sessions_bot",
        "idx_sessions_home",
        "idx_messages_session",
        "idx_messages_from",
        "messages_fts",
    }
)

#: The columns added to a table after it was first made, as ``(name, definition)``.
_COLUMNS: dict[str, tuple[tuple[str, str], ...]] = {
    "sessions": (
        ("reasoning", "TEXT"),
        ("bot_id", "TEXT"),
        ("schedule_id", "TEXT"),
        ("home", "INTEGER NOT NULL DEFAULT 0"),
        ("home_until", "TEXT"),
        ("conversation_cut", "INTEGER NOT NULL DEFAULT 0"),
        ("work_json", "TEXT"),
    ),
    "messages": (
        ("harness", "TEXT"),
        ("model", "TEXT"),
        ("context_json", "TEXT"),
        ("items_json", "TEXT"),
        ("thread_usage", "TEXT"),
        ("files_json", "TEXT"),
        ("by_agent", "INTEGER"),
        # Who sent a question an agent sent: the agent, its chat and the turn there.
        ("from_bot", "TEXT"),
        ("from_session", "TEXT"),
        ("from_turn", "TEXT"),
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


def _up_to_date(conn: sqlite3.Connection) -> bool:
    names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master;").fetchall()}
    return names >= _NAMES and not _missing(conn)


def prepare(conn: sqlite3.Connection) -> bool:
    """Make the tables, or add what an older database lacks; ``True`` when it has the full-text
    table. ``conn`` is in autocommit mode.

    The check is read first, so an up-to-date database takes no write lock. All the work is one
    write transaction, one wait for the disk instead of one for each statement; a process that
    waited for the lock finds it done.
    """
    if once_free(conn, lambda: _up_to_date(conn)):
        return True
    begin_write(conn)
    try:
        for statement in _TABLES:
            conn.execute(statement)
        for table, columns in _COLUMNS.items():
            add_missing_columns(conn, table, _columns_of(conn, table), columns)
        for statement in _INDEXES:
            conn.execute(statement)
        try:
            conn.execute(_SEARCH)
            search = True
        except sqlite3.OperationalError:  # this SQLite has no FTS5
            search = False
    except BaseException:
        conn.execute("ROLLBACK;")
        raise
    conn.execute("COMMIT;")
    return search
