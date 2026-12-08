"""The versioned migrations of the home's store (Spec 12 sections 5.3 and 5.5).

``store.py`` and ``alerts.py`` open the same SQLite file; both bring it to the newest schema
with :func:`migrate`, which does nothing to a file that is already current.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from vector_trading.errors import StoreError

MIGRATIONS_DIR = Path(__file__).with_name("migrations")

SCHEMA_MIGRATIONS = """
CREATE TABLE schema_migrations (
    version     INTEGER PRIMARY KEY,
    applied_at  TEXT NOT NULL
)
"""


def _migrations() -> list[tuple[int, str]]:
    """``(version, sql)`` of every ``NNNN_<name>.sql`` file, in order; versions run 1, 2, ..."""
    found = sorted(
        (int(p.name[:4]), p.read_text(encoding="utf-8"))
        for p in MIGRATIONS_DIR.glob("[0-9][0-9][0-9][0-9]_*.sql")
    )
    if [v for v, _ in found] != list(range(1, len(found) + 1)):
        raise StoreError(f"the migrations in {MIGRATIONS_DIR} are not numbered 0001, 0002, ...")
    return found


def _statements(sql: str) -> Iterator[str]:
    buffer = ""
    for line in sql.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            if buffer.strip():
                yield buffer
            buffer = ""
    if buffer.strip() and not all(
        part.strip().startswith("--") or not part.strip() for part in buffer.splitlines()
    ):
        raise StoreError(f"a migration ends with an unfinished statement: {buffer.strip()!r}")


Shape = dict[str, frozenset[str]]


def _shape(conn: sqlite3.Connection) -> Shape:
    """Every table, view and trigger with its column names, except indexes and ``sqlite_*``."""
    entries = conn.execute(
        "SELECT name, type FROM sqlite_master WHERE type != 'index' AND name NOT LIKE 'sqlite\\_%' "
        "ESCAPE '\\'"
    ).fetchall()
    shape: Shape = {}
    for name, kind in entries:
        if kind == "table":
            columns = conn.execute("SELECT name FROM pragma_table_info(?)", (name,)).fetchall()
            shape[name] = frozenset(c[0] for c in columns)
        else:
            shape[f"{kind}:{name}"] = frozenset()
    return shape


def _expected_shapes(migrations: list[tuple[int, str]]) -> dict[int, Shape]:
    """The shape of each version, made by applying the migrations to an empty database."""
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute(SCHEMA_MIGRATIONS)
        shapes: dict[int, Shape] = {}
        for version, sql in migrations:
            for statement in _statements(sql):
                conn.execute(statement)
            shapes[version] = _shape(conn)
        return shapes
    finally:
        conn.close()


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _refuse(path: Path, why: str) -> StoreError:
    return StoreError(
        f"the database {path} {why}. It was left unchanged: move it or set VT_DB_PATH to "
        "another file."
    )


def _backup(path: Path, version: int) -> None:
    """Copy the database next to itself as ``<name>.v<version>.bak``; keep an existing copy.

    The caller holds the write lock and has changed nothing yet, so a second connection reads
    exactly the committed file, including pages still in the -wal file.
    """
    target = path.with_name(f"{path.name}.v{version}.bak")
    if target.exists():
        return
    partial = target.with_name(target.name + ".partial")
    partial.unlink(missing_ok=True)
    source = sqlite3.connect(path, timeout=60)
    copy = sqlite3.connect(partial)
    try:
        source.backup(copy)
    finally:
        copy.close()
        source.close()
    partial.replace(target)


def migrate(path: Path) -> None:
    """Bring the file to the newest schema, or raise ``StoreError`` and change nothing.

    The cases follow Spec 12 section 5.5. It all runs in one write transaction, so a second
    opener waits and then finds the file current, and a failure leaves the old version. The copy
    is taken inside that transaction before the first change.
    """
    migrations = _migrations()
    try:
        shapes = _expected_shapes(migrations)
    except sqlite3.Error as exc:
        raise StoreError(f"the migrations in {MIGRATIONS_DIR} do not apply: {exc}") from exc
    conn = sqlite3.connect(path, timeout=60, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            current, adopt = _version(conn, path, shapes, len(migrations))
            if current < len(migrations):
                if current > 0:
                    _backup(path, current)
                if current == 0 or adopt:
                    if adopt or "schema_migrations" not in _shape(conn):
                        conn.execute(SCHEMA_MIGRATIONS)
                    current = 0
                for version, sql in migrations[current:]:
                    for statement in _statements(sql):
                        conn.execute(statement)
                    conn.execute(
                        "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                        (version, _now()),
                    )
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    except sqlite3.Error as exc:
        raise StoreError(f"could not upgrade the database {path}: {exc}") from exc
    finally:
        conn.close()


def _version(
    conn: sqlite3.Connection, path: Path, shapes: dict[int, Shape], latest: int
) -> tuple[int, bool]:
    """``(version, adopt)`` of the file; version 0 is a file with no table.

    ``adopt`` marks a version 1 file from before versioned migrations: it has no
    ``schema_migrations``, and applying ``0001`` to it only adds what it lacks. Any shape the
    store does not know raises ``StoreError``. Nothing here writes.
    """
    shape = _shape(conn)
    log_shape = {"schema_migrations": shapes[1]["schema_migrations"]}
    if not shape:
        return 0, False
    if "schema_migrations" in shape:
        if shape["schema_migrations"] != log_shape["schema_migrations"]:
            raise _refuse(path, "has a schema_migrations table of another shape")
        recorded = [r[0] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY 1")]
        top = max(recorded, default=0)
        if top > latest:
            raise StoreError(
                f"the database {path} has schema version {top}, newer than version {latest} "
                "that this version of the store knows. It was left unchanged: upgrade "
                "vector-trading or set VT_DB_PATH to another file."
            )
        if recorded != list(range(1, top + 1)) or shape != shapes.get(top, log_shape):
            raise _refuse(path, f"does not have the tables of its recorded version {top}")
        return top, False
    v1 = {name: cols for name, cols in shapes[1].items() if name != "schema_migrations"}
    if "runs" not in shape or any(v1.get(name) != cols for name, cols in shape.items()):
        raise _refuse(path, "is not a run store this version knows (no schema_migrations)")
    return 1, True
