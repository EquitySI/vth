"""Every alpha source the home has seen, once, by its hash, never deleted (Spec 40 section 8.2).

The rows are in the table ``alpha_sources`` of the home's store. :func:`record` and
:func:`record_file` write through the caller's connection, so a run records its source in its
own transaction. The other functions open the file themselves; they never run the run store's
opening step, which marks ``running`` runs interrupted.

``origin`` says how the date was found: ``save``, ``new`` and ``run`` are the moment the store
first held the text; ``mtime`` is a file read for the first time, dated by the earlier of its
modification time and its first stored run.

``saved_by`` is who saved the text through the app (``user``, ``device:<id>`` or ``bot:<id>``), or
null; :func:`owner` reads an alpha's owner from its oldest row.
"""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading.errors import StoreError
from vector_trading.fence import refuse_alpha_code
from vector_trading.host import registry
from vector_trading.services.store_migrate import migrate

TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
ORIGINS = frozenset({"save", "new", "run", "mtime"})
_FIELDS = ("source_hash", "sha256", "name", "first_saved", "origin")


def record(
    conn: sqlite3.Connection,
    source: str,
    name: str,
    origin: str,
    at: datetime,
    saved_by: str | None = None,
) -> str:
    """Keep ``source`` under the alpha ``name`` unless it is held, and return its 16 hex.

    ``saved_by`` is the actor who saves it, None when nobody does (a run, a file written by hand).
    A held source keeps its first row. Another source with the same 16 hex characters but
    another SHA-256 is refused with ``StoreError``.
    """
    if origin not in ORIGINS:
        raise StoreError(f"an alpha source has no origin '{origin}'.")
    digest = registry.source_hash(source)
    whole = hashlib.sha256(source.encode("utf-8")).hexdigest()
    conn.execute(
        "INSERT OR IGNORE INTO alpha_sources "
        "(source_hash, sha256, name, source, first_saved, origin, saved_by) VALUES (?,?,?,?,?,?,?)",
        (digest, whole, name, source, at.astimezone(UTC).strftime(TIME_FORMAT), origin, saved_by),
    )
    held = conn.execute(
        "SELECT sha256 FROM alpha_sources WHERE source_hash=?", (digest,)
    ).fetchone()
    if held[0] != whole:
        raise StoreError(
            f"the source store holds another alpha source with the hash {digest}. It was not "
            "overwritten: change the source, for example by a comment, and try again."
        )
    return digest


def record_file(conn: sqlite3.Connection, source: str, name: str, path: Path, now: datetime) -> str:
    """:func:`record` a source read from the file ``path``, dated by the earlier of the file's
    modification time and the first stored run of this source (origin ``mtime``)."""
    dates = [now]
    with suppress(OSError):  # the file is gone: its runs and the time of this read remain
        dates.append(datetime.fromtimestamp(path.stat().st_mtime, UTC))
    first_run = conn.execute(
        "SELECT MIN(created) FROM runs WHERE source_hash=?", (registry.source_hash(source),)
    ).fetchone()[0]
    if first_run:
        dates.append(datetime.fromisoformat(first_run))
    return record(conn, source, name, "mtime", min(dates))


def record_run(
    conn: sqlite3.Connection,
    request: Mapping[str, Any],
    alpha: str | None,
    source_hash: str | None,
    now: datetime,
) -> None:
    """Keep the source of a new run, in the transaction that creates it.

    The editor text a request carries is recorded as it ran (origin ``run``). A run of a file
    records that file's source when it is not held, dated like a first read of the file. A
    blend of several alphas has no source of its own and records none.
    """
    carried = request.get("source")
    if alpha and isinstance(carried, str) and carried:
        digest = registry.source_hash(carried)
        if source_hash in (None, digest):
            # the saved file's own name when the editor text is that file, else the run's alpha
            record(conn, carried, (registered(digest) or [alpha])[0], "run", now)
        return
    spec = registry.ALPHAS.get(alpha) if alpha else None
    if spec is None or spec._source is None or not spec.file or not spec.source_hash:
        return
    if source_hash not in (None, spec.source_hash):
        return
    names = registered(spec.source_hash)
    record_file(conn, spec._source, names[0], Path(spec.file), now)


def registered(source_hash: str) -> list[str]:
    """The alphas registered from the source with this hash, in the order it registers them."""
    return [s.name for s in registry.ALPHAS.values() if s.source_hash == source_hash]


@contextmanager
def connect(db_path: Path) -> Iterator[sqlite3.Connection]:
    """A migrated connection to the home's store; it commits on success."""
    refuse_alpha_code("the alpha source store")  # Spec 11 section 4.2: before any file is made
    db_path.parent.mkdir(parents=True, exist_ok=True)
    migrate(db_path)
    try:
        with closing(sqlite3.connect(db_path, timeout=30)) as conn, conn:
            yield conn
    except sqlite3.Error as exc:
        raise StoreError(f"database error: {exc}. Check the database file.") from exc


def holds(conn: sqlite3.Connection, source: str) -> bool:
    """Whether the store already has a row for the 16 hex of ``source``."""
    found = conn.execute(
        "SELECT 1 FROM alpha_sources WHERE source_hash=?", (registry.source_hash(source),)
    ).fetchone()
    return found is not None


def versions(db_path: Path, name: str) -> list[dict[str, str]]:
    """``{source_hash, sha256, name, first_saved, origin}`` of each source of ``name``,
    newest first."""
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT source_hash, sha256, name, first_saved, origin FROM alpha_sources "
            "WHERE name=? ORDER BY first_saved DESC, rowid DESC",
            (name,),
        ).fetchall()
    return [dict(zip(_FIELDS, row, strict=True)) for row in rows]


def get(db_path: Path, name: str, source_hash: str) -> dict[str, str] | None:
    """One source of ``name`` with its text, or ``None``."""
    with connect(db_path) as conn:
        row = conn.execute(
            "SELECT source_hash, sha256, name, first_saved, origin, source FROM alpha_sources "
            "WHERE name=? AND source_hash=?",
            (name, source_hash),
        ).fetchone()
    return None if row is None else dict(zip((*_FIELDS, "source"), row, strict=True))


def owner(db_path: Path, name: str) -> dict[str, str | None] | None:
    """Who first saved a source under the alpha ``name``: ``{kind, id, name}``, or None when that
    is not known. ``kind`` is ``agent`` (``id`` the agent's) or ``person`` (``id`` ``user`` or
    ``device:<id>``). ``name`` is null here: ``library.owner`` adds an agent's, since this module
    is under the store and imports nothing of the agents."""
    with connect(db_path) as conn:
        row = conn.execute(
            "SELECT saved_by FROM alpha_sources WHERE name=? ORDER BY first_saved, rowid LIMIT 1",
            (name,),
        ).fetchone()
    if row is None or row[0] is None:
        return None
    actor = str(row[0])
    agent = actor.startswith("bot:")
    return {
        "kind": "agent" if agent else "person",
        "id": actor.removeprefix("bot:"),
        "name": None,
    }
