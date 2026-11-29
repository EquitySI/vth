"""The read-only sources of the change feed (Spec 38 section 4.1).

Each source polls one durable store that any process may write: the order audit and execution
journals under ``<home>/connectors``, the account documents and halt files, ``paper.sqlite3`` and
the ``runs`` table of ``vt.sqlite``. A source never writes: files are opened ``rb``, and SQLite
is opened through a percent-encoded ``file:`` URI with ``mode=ro`` and closed after each poll.
No argument a caller passes is used to build a path or SQL text: an account must parse as
``<connector>:<account>`` and SQL values are bound parameters.
"""

from __future__ import annotations

import contextlib
import logging
import os
import sqlite3
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, Final
from urllib.parse import quote

from vector_trading.connectors.service import AccountRef, ConnectorService
from vector_trading.services import paper
from vector_trading.services.export.events import (
    Change,
    account_changes,
    account_snapshot,
    paper_change,
    run_changes,
)
from vector_trading.services.export.feed import Source
from vector_trading.services.export.journals import (
    MAX_READ,
    RECENT_BYTES,
    ExecutionsSource,
    JsonlTail,
    OrdersSource,
    Signature,
    _LogOnce,
    _regular_target,
    _signature,
)
from vector_trading.services.settings import Settings

__all__ = [
    "MAX_READ",
    "RECENT_BYTES",
    "AccountsSource",
    "ExecutionsSource",
    "JsonlTail",
    "OrdersSource",
    "PaperSource",
    "RunsSource",
    "default_sources",
    "read_only_uri",
]

logger = logging.getLogger(__name__)

#: The most rows read from one paper table in one poll.
PAPER_BATCH: Final = 1000
#: How many of the newest runs each poll compares.
RUNS_WINDOW: Final = 200
_TIMEOUT_S: Final = 1.0

_PAPER_COLUMNS: Final[Mapping[str, tuple[str, ...]]] = {
    "sessions": ("id", "started_at", "alpha", "profile", "feed", "interval"),
    "fills": ("fill_id", "client_id", "datetime", "symbol", "side", "qty", "price", "fee", "pnl"),
    "equity": ("datetime", "cash", "positions_value", "equity", "drawdown"),
    "events": ("id", "at", "code"),
}
_CONTROL_COLUMNS: Final = ("state", "flatten_on_stop", "clear_breaker", "updated_at", "updated_by")
#: Fixed SQL only: the table and column names come from the literals above, never from input.
_PAPER_ROWS: Final = {
    table: f"SELECT rowid, {', '.join(columns)} FROM {table} "  # noqa: S608 - fixed names
    "WHERE rowid > ? ORDER BY rowid LIMIT ?"
    for table, columns in _PAPER_COLUMNS.items()
}
_PAPER_LAST: Final = {
    table: f"SELECT {', '.join(columns)} FROM {table} "  # noqa: S608 - fixed names
    "ORDER BY rowid DESC LIMIT ?"
    for table, columns in _PAPER_COLUMNS.items()
}
_CONTROL_ROW: Final = f"SELECT {', '.join(_CONTROL_COLUMNS)} FROM control WHERE id = 1"  # noqa: S608 - fixed names
_PAPER_HEAD: Final = """
SELECT
    (SELECT max(rowid) FROM sessions),
    (SELECT max(rowid) FROM fills),
    (SELECT max(rowid) FROM equity),
    (SELECT max(rowid) FROM events),
    control.state,
    control.flatten_on_stop,
    control.clear_breaker,
    control.updated_at,
    control.updated_by
FROM (SELECT 1) AS one
LEFT JOIN control ON control.id = 1
"""
_RUN_COLUMNS: Final = "id, kind, alpha, dataset, profile, state, created, duration_ms"
_RUNS_WINDOW_SQL: Final = f"""
SELECT {_RUN_COLUMNS}
FROM runs
ORDER BY created DESC, rowid DESC
LIMIT {RUNS_WINDOW}
"""  # noqa: S608 - fixed text
_RUNS_RECENT_SQL: Final = f"""
SELECT {_RUN_COLUMNS}
FROM runs
WHERE ? IS NULL OR alpha = ?
ORDER BY created DESC, rowid DESC
LIMIT ?
"""  # noqa: S608 - fixed text
_RUN_EXISTS: Final = "SELECT 1 FROM runs WHERE id = ?"


# --------------------------------------------------------------------------------- accounts


class AccountsSource:
    """``accounts``: the account documents and halt files, re-read only when their signature
    changes.

    Only ``service.store.list()``, ``AccountDocument.redacted()`` and ``service.halt_path()`` are
    called: nothing that resolves a connector class, reaches a venue or saves a document. The
    first poll sets the baseline without events.
    """

    topic = "accounts"
    interval_s = 2.0

    def __init__(
        self, service_factory: Callable[[], ConnectorService], connectors_root: Path
    ) -> None:
        self._factory = service_factory
        self._root = Path(connectors_root)
        self._signature: Signature | None = None
        self._views: dict[str, dict[str, Any]] | None = None
        self._lock = threading.Lock()
        self._log = _LogOnce(self.topic)

    def _read_views(self) -> dict[str, dict[str, Any]]:
        service = self._factory()
        views: dict[str, dict[str, Any]] = {}
        for document in service.store.list():
            view = document.redacted()
            view.pop("fields", None)
            ref = AccountRef(document.connector, document.account)
            view["halted"] = service.halt_path(ref).exists()
            views[document.key] = view
        return views

    def poll(self, now: datetime) -> list[Change]:
        signature = _signature(self._root)
        with self._lock:
            if signature == self._signature and self._views is not None:
                return []
            try:
                views = self._read_views()
            except Exception as exc:
                self._log(exc)
                return []
            previous = self._views
            self._signature = signature
            self._views = views
        return [] if previous is None else account_changes(previous, views)

    def recent(self, limit: int, account: str | None) -> list[Change]:
        """The current views as snapshots, of one account when given."""
        changes = self.snapshot()
        if account is not None:
            changes = [change for change in changes if change[2].get("account") == account]
        return changes[: max(limit, 0)]

    def snapshot(self) -> list[Change]:
        """``account.snapshot`` of each current view, read now when never polled."""
        with self._lock:
            views = self._views
        if views is None:
            try:
                views = self._read_views()
            except Exception as exc:
                self._log(exc)
                return []
        return account_snapshot(views)


# ----------------------------------------------------------------------------------- sqlite


def read_only_uri(path: Path) -> str:
    """The ``file:`` URI that opens ``path`` read-only.

    The path is percent-encoded, so a ``?``, ``#`` or ``%`` in it cannot end the path, add a
    query or drop ``mode=ro``.
    """
    return f"file:{quote(Path(path).absolute().as_posix(), safe='/')}?mode=ro"


@contextlib.contextmanager
def _read_only(path: Path) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(read_only_uri(path), uri=True, timeout=_TIMEOUT_S)
    try:
        yield conn
    finally:
        conn.close()


def _busy(exc: sqlite3.Error) -> bool:
    code = getattr(exc, "sqlite_errorcode", None)
    return code is not None and code & 0xFF in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def _no_table(exc: sqlite3.Error) -> bool:
    return isinstance(exc, sqlite3.OperationalError) and "no such table" in str(exc)


def _inode(info: os.stat_result) -> tuple[int, int]:
    return (info.st_dev, info.st_ino)


class PaperSource:
    """``paper``: ``<data>/paper.sqlite3``, read by ``rowid`` above per-table watermarks.

    The watermarks are taken at the first poll; a database that appears later, or is replaced by
    another file, starts at 0. When a table's largest ``rowid`` falls below its watermark (rows
    deleted), the watermark follows it down. ``control`` is compared on its fields.
    """

    topic = "paper"
    interval_s = 2.0

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._marks: dict[str, int] | None = None
        self._control: tuple[Any, ...] | None = None
        self._inode: tuple[int, int] | None = None
        self._log = _LogOnce(self.topic)
        self.dropped = 0

    def poll(self, now: datetime) -> list[Change]:
        info = _regular_target(self.db_path)
        if info is None:
            if self._marks is None:
                self._marks = dict.fromkeys(_PAPER_COLUMNS, 0)
            self._inode = None
            return []
        if self._marks is not None and _inode(info) != self._inode:
            self._marks = dict.fromkeys(_PAPER_COLUMNS, 0)
            self._control = None
        try:
            with _read_only(self.db_path) as conn:
                return self._poll(conn, _inode(info))
        except sqlite3.Error as exc:
            if self._marks is None and _no_table(exc):
                self._marks = dict.fromkeys(_PAPER_COLUMNS, 0)
                self._inode = _inode(info)
            elif not _busy(exc) and not _no_table(exc):
                self._log(exc)
            return []

    def _poll(self, conn: sqlite3.Connection, inode: tuple[int, int]) -> list[Change]:
        head = conn.execute(_PAPER_HEAD).fetchone()
        highs = dict(zip(_PAPER_COLUMNS, (value or 0 for value in head[:4]), strict=True))
        control = tuple(head[4:]) if head[4] is not None else None
        if self._marks is None:
            self._marks = highs
            self._control = control
            self._inode = inode
            return []
        self._inode = inode
        marks = dict(self._marks)
        changes: list[Change] = []
        for table, high in highs.items():
            if high < marks[table]:
                marks[table] = high
            if high == marks[table]:
                continue
            rows = conn.execute(_PAPER_ROWS[table], (marks[table], PAPER_BATCH)).fetchall()
            for row in rows:
                marks[table] = row[0]
                self._add(changes, table, dict(zip(_PAPER_COLUMNS[table], row[1:], strict=True)))
        if control != self._control and control is not None:
            self._add(changes, "control", dict(zip(_CONTROL_COLUMNS, control, strict=True)))
        self._marks = marks
        self._control = control
        return changes

    def _add(self, changes: list[Change], table: str, row: Mapping[str, Any]) -> None:
        change = paper_change(table, row)
        if change is None:
            self.dropped += 1
        else:
            changes.append(change)

    def recent(self, limit: int, account: str | None) -> list[Change]:
        """The latest session, the last ``limit`` fills, the last equity row and the control
        row; ``account`` is not used, paper has none."""
        if _regular_target(self.db_path) is None:
            return []
        changes: list[Change] = []
        try:
            with _read_only(self.db_path) as conn:
                self._recent(conn, max(limit, 0), changes)
        except sqlite3.Error as exc:
            if not _busy(exc) and not _no_table(exc):
                self._log(exc)
        return changes

    def _recent(self, conn: sqlite3.Connection, limit: int, changes: list[Change]) -> None:
        for table, count in (("sessions", 1), ("fills", limit), ("equity", 1)):
            if count == 0:
                continue
            rows = conn.execute(_PAPER_LAST[table], (count,)).fetchall()
            for row in reversed(rows):
                self._add(changes, table, dict(zip(_PAPER_COLUMNS[table], row, strict=True)))
        row = conn.execute(_CONTROL_ROW).fetchone()
        if row is not None:
            self._add(changes, "control", dict(zip(_CONTROL_COLUMNS, row, strict=True)))

    def snapshot(self) -> list[Change]:
        return []


def _run_rows(rows: Iterable[sqlite3.Row]) -> dict[str, dict[str, Any]]:
    return {str(row["id"]): dict(row) for row in rows}


class RunsSource:
    """``runs``: the newest 200 rows of the ``runs`` table of ``vt.sqlite``, compared per poll.

    The first poll sets the baseline without events. An id that left the window is
    ``run.deleted`` only when the table no longer has it.
    """

    topic = "runs"
    interval_s = 2.0

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._window: dict[str, dict[str, Any]] | None = None
        self._log = _LogOnce(self.topic)

    def poll(self, now: datetime) -> list[Change]:
        if _regular_target(self.db_path) is None:
            if self._window is None:
                self._window = {}
            return []
        try:
            with _read_only(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                return self._poll(conn)
        except sqlite3.Error as exc:
            if self._window is None and _no_table(exc):
                self._window = {}
            elif not _busy(exc) and not _no_table(exc):
                self._log(exc)
            return []

    def _poll(self, conn: sqlite3.Connection) -> list[Change]:
        current = _run_rows(conn.execute(_RUNS_WINDOW_SQL).fetchall())
        previous = self._window
        if previous is None:
            self._window = current
            return []
        compared = dict(previous)
        for run_id in sorted(set(previous) - set(current)):
            if conn.execute(_RUN_EXISTS, (run_id,)).fetchone() is not None:
                del compared[run_id]
        self._window = current
        return run_changes(compared, current)

    def recent(self, limit: int, account: str | None) -> list[Change]:
        """The newest ``limit`` runs as ``run.created``, oldest first; the second argument is
        the alpha to keep, as a bound value."""
        if limit <= 0 or _regular_target(self.db_path) is None:
            return []
        try:
            with _read_only(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute(_RUNS_RECENT_SQL, (account, account, limit)).fetchall()
        except sqlite3.Error as exc:
            if not _busy(exc) and not _no_table(exc):
                self._log(exc)
            return []
        changes: list[Change] = []
        for row in reversed(rows):
            changes.extend(run_changes({}, {str(row["id"]): dict(row)}))
        return changes

    def snapshot(self) -> list[Change]:
        return []


# ---------------------------------------------------------------------------------- wiring


def default_sources(
    settings: Settings, service_factory: Callable[[], ConnectorService]
) -> list[Source]:
    """The five sources of one application home."""
    root = settings.home / "connectors"

    def accounts() -> list[str]:
        return [document.key for document in service_factory().store.list()]

    return [
        OrdersSource(root),
        ExecutionsSource(root, accounts),
        AccountsSource(service_factory, root),
        PaperSource(paper.default_db(settings)),
        RunsSource(settings.db_path),
    ]
