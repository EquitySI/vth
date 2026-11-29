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
import json
import logging
import os
import sqlite3
import stat
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, Final
from urllib.parse import quote

from vector_trading.connectors.errors import ConnectorConfigError
from vector_trading.connectors.service import AccountRef, ConnectorService
from vector_trading.services import paper
from vector_trading.services.export.events import (
    Change,
    account_changes,
    account_snapshot,
    execution_change,
    order_change,
    paper_change,
    run_changes,
)
from vector_trading.services.export.feed import Source
from vector_trading.services.settings import Settings

__all__ = [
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

#: The most a tail reads in one poll.
MAX_READ: Final = 4 * 1024 * 1024
#: The most ``recent`` reads from the end of each journal.
RECENT_BYTES: Final = 1024 * 1024
#: The most rows read from one paper table in one poll.
PAPER_BATCH: Final = 1000
#: How many of the newest runs each poll compares.
RUNS_WINDOW: Final = 200
_TIMEOUT_S: Final = 1.0
_ORDERS: Final = ".orders.jsonl"
_EXEC: Final = ".exec.jsonl"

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

#: The sorted ``(name, mtime_ns, size, inode)`` of a set of files.
Signature = tuple[tuple[str, int, int, int], ...]


# ------------------------------------------------------------------------------------ files


def _regular(path: Path) -> os.stat_result | None:
    """The ``lstat`` of ``path`` when it is a regular file; a link or a FIFO is never read."""
    try:
        info = path.lstat()
    except OSError:
        return None
    return info if stat.S_ISREG(info.st_mode) else None


def _open_rb(path: Path) -> int:
    flags = os.O_RDONLY
    for name in ("O_BINARY", "O_NOFOLLOW", "O_NONBLOCK"):
        flags |= getattr(os, name, 0)
    return os.open(path, flags)


def _read_at(descriptor: int, size: int, offset: int) -> bytes:
    """Up to ``size`` bytes at ``offset``; fewer only at the end of the file."""
    os.lseek(descriptor, offset, os.SEEK_SET)
    chunks: list[bytes] = []
    while size > 0:
        chunk = os.read(descriptor, size)
        if not chunk:
            break
        chunks.append(chunk)
        size -= len(chunk)
    return b"".join(chunks)


def _parse_lines(data: bytes) -> tuple[list[dict[str, Any]], int]:
    """The JSON objects of complete ``\\n``-ended lines, and how many lines were not one."""
    rows: list[dict[str, Any]] = []
    bad = 0
    for line in data.split(b"\n")[:-1]:
        if not line.strip():
            continue
        try:
            row = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            bad += 1
            continue
        if isinstance(row, dict):
            rows.append(row)
        else:
            bad += 1
    return rows, bad


class JsonlTail:
    """Follows one append-only JSONL file by byte offset; only complete lines are returned.

    A changed inode or a size below the offset restarts at 0. A line that is not a JSON object,
    or not UTF-8, is skipped and counted in ``skipped``. A line longer than ``MAX_READ`` is
    skipped and counted too, so it cannot stall the tail. A file present when the tail is made
    with ``start_at_end`` starts at its end, past any line still being written.
    """

    def __init__(self, path: Path, start_at_end: bool) -> None:
        self.path = Path(path)
        self.skipped = 0
        self._inode: tuple[int, int] | None = None
        self._offset = 0
        self._discard = False
        info = _regular(self.path)
        if start_at_end and info is not None:
            self._inode = (info.st_dev, info.st_ino)
            self._offset = info.st_size
            self._discard = info.st_size > 0 and not self._ends_with_newline(info.st_size)

    def _ends_with_newline(self, size: int) -> bool:
        try:
            descriptor = _open_rb(self.path)
        except OSError:
            return True
        try:
            return _read_at(descriptor, 1, size - 1) == b"\n"
        finally:
            os.close(descriptor)

    def read_new(self) -> list[dict[str, Any]]:
        """The rows of the complete lines written since the last call, at most ``MAX_READ``
        bytes of them."""
        info = _regular(self.path)
        if info is None:
            return []
        if (info.st_dev, info.st_ino) == self._inode and info.st_size == self._offset:
            return []
        try:
            descriptor = _open_rb(self.path)
        except OSError:
            return []
        try:
            return self._read(descriptor)
        finally:
            os.close(descriptor)

    def _read(self, descriptor: int) -> list[dict[str, Any]]:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            return []
        inode = (info.st_dev, info.st_ino)
        if inode != self._inode or info.st_size < self._offset:
            self._inode = inode
            self._offset = 0
            self._discard = False
        data = _read_at(descriptor, min(MAX_READ, info.st_size - self._offset), self._offset)
        if self._discard:
            end = data.find(b"\n")
            if end < 0:
                self._offset += len(data)
                return []
            self._offset += end + 1
            data = data[end + 1 :]
            self._discard = False
        end = data.rfind(b"\n")
        if end < 0:
            if len(data) >= MAX_READ:
                self.skipped += 1
                self._offset += len(data)
                self._discard = True
            return []
        complete = data[: end + 1]
        self._offset += len(complete)
        rows, bad = _parse_lines(complete)
        self.skipped += bad
        return rows


def _tail_rows(path: Path, limit_bytes: int = RECENT_BYTES) -> list[dict[str, Any]]:
    """The rows of the complete lines in the last ``limit_bytes`` of ``path``."""
    if _regular(path) is None:
        return []
    try:
        descriptor = _open_rb(path)
    except OSError:
        return []
    try:
        size = os.fstat(descriptor).st_size
        start = max(0, size - limit_bytes)
        data = _read_at(descriptor, size - start, start)
    finally:
        os.close(descriptor)
    if start > 0:
        data = data[data.find(b"\n") + 1 :] if b"\n" in data else b""
    rows, _ = _parse_lines(data)
    return rows


def _listing(root: Path, suffix: str) -> list[str]:
    """The sorted names under ``root`` ending in ``suffix``; nothing when ``root`` is missing."""
    try:
        names = os.listdir(root)
    except OSError:
        return []
    return sorted(name for name in names if name.endswith(suffix) and len(name) > len(suffix))


def _parse_account(account: str | None) -> AccountRef | None:
    """``account`` as a checked ``<connector>:<account>``; ``None`` when it does not parse."""
    if account is None:
        return None
    try:
        return AccountRef.parse(account)
    except ConnectorConfigError:
        return None


def _newest(changes: list[Change], limit: int) -> list[Change]:
    """The newest ``limit`` changes by ``at``, oldest first; the sort is stable."""
    if limit <= 0:
        return []
    return sorted(changes, key=lambda change: change[1])[-limit:]


class _LogOnce:
    """Logs the first error of a source by its class name only; the text may hold a path."""

    def __init__(self, name: str) -> None:
        self._name = name
        self._logged = False

    def __call__(self, exc: BaseException) -> None:
        if not self._logged:
            self._logged = True
            logger.warning("export source %s failed: %s", self._name, type(exc).__name__)


class _JournalTails:
    """The tails of every ``*<suffix>`` file under ``root``: present at the first poll means
    starting at the end, appearing later means starting at 0, removed means forgotten."""

    def __init__(self, root: Path, suffix: str) -> None:
        self.root = Path(root)
        self.suffix = suffix
        self.tails: dict[str, JsonlTail] = {}
        self._started = False

    def refresh(self) -> list[str]:
        names = _listing(self.root, self.suffix)
        for name in names:
            if name not in self.tails:
                self.tails[name] = JsonlTail(self.root / name, start_at_end=not self._started)
        for name in set(self.tails) - set(names):
            del self.tails[name]
        self._started = True
        return names

    @property
    def skipped(self) -> int:
        return sum(tail.skipped for tail in self.tails.values())


# ----------------------------------------------------------------------------------- orders


class OrdersSource:
    """``orders``: every ``<home>/connectors/*.orders.jsonl``, in sorted file order."""

    topic = "orders"
    interval_s = 1.0

    def __init__(self, connectors_root: Path) -> None:
        self._journals = _JournalTails(connectors_root, _ORDERS)
        self.dropped = 0

    @property
    def skipped(self) -> int:
        """Lines that were not a JSON object."""
        return self._journals.skipped

    def poll(self, now: datetime) -> list[Change]:
        changes: list[Change] = []
        for name in self._journals.refresh():
            for row in self._journals.tails[name].read_new():
                change = order_change(row)
                if change is None:
                    self.dropped += 1
                else:
                    changes.append(change)
        return changes

    def recent(self, limit: int, account: str | None) -> list[Change]:
        """The newest ``limit`` rows of the last 1 MiB of each file, or of one account's."""
        root = self._journals.root
        ref = _parse_account(account)
        if account is None:
            paths = [root / name for name in _listing(root, _ORDERS)]
        elif ref is None:
            return []
        else:
            paths = [root / f"{ref.connector}-{ref.account}{_ORDERS}"]
        changes: list[Change] = []
        for path in paths:
            for row in _tail_rows(path):
                change = order_change(row)
                if change is None:
                    continue
                if ref is not None and change[2].get("account") != ref.key:
                    continue
                changes.append(change)
        return _newest(changes, limit)

    def snapshot(self) -> list[Change]:
        return []


# ------------------------------------------------------------------------------- executions


def _plan_account(path: Path) -> str | None:
    """The ``<connector>:<account>`` of the first ``plan`` row in the first 4 MiB of ``path``."""
    if _regular(path) is None:
        return None
    try:
        descriptor = _open_rb(path)
    except OSError:
        return None
    try:
        data = _read_at(descriptor, MAX_READ, 0)
    finally:
        os.close(descriptor)
    rows, _ = _parse_lines(data)
    for row in rows:
        if row.get("row") != "plan":
            continue
        connector = row.get("connector")
        account = row.get("account")
        if not isinstance(connector, str) or not isinstance(account, str):
            return None
        ref = _parse_account(f"{connector}:{account}")
        if ref is None or path.name != f"{ref.connector}-{ref.account}{_EXEC}":
            return None
        return ref.key
    return None


class ExecutionsSource:
    """``executions``: every ``<home>/connectors/*.exec.jsonl``.

    The account of a file is the key from ``accounts()`` whose ``<connector>-<account>.exec.jsonl``
    is its name (names may contain ``-``), else the one its first ``plan`` row names. A file with
    neither is held, not read, until one of them appears. ``accounts`` is called only while a
    file is unresolved.
    """

    topic = "executions"
    interval_s = 1.0

    def __init__(self, connectors_root: Path, accounts: Callable[[], Iterable[str]]) -> None:
        self._journals = _JournalTails(connectors_root, _EXEC)
        self._accounts = accounts
        self._resolved: dict[str, str] = {}
        self._tried: dict[str, tuple[int, Signature]] = {}
        self._log = _LogOnce(self.topic)
        self.dropped = 0

    @property
    def skipped(self) -> int:
        """Lines that were not a JSON object."""
        return self._journals.skipped

    def _keys_by_name(self) -> dict[str, str]:
        try:
            keys = list(self._accounts())
        except Exception as exc:
            self._log(exc)
            return {}
        by_name: dict[str, str] = {}
        for key in sorted(keys):
            ref = _parse_account(key)
            if ref is not None:
                by_name.setdefault(f"{ref.connector}-{ref.account}{_EXEC}", ref.key)
        return by_name

    def _resolve(self, names: Iterable[str]) -> dict[str, str]:
        """The account of each name, resolving the new ones; the cache keeps only ``names``."""
        wanted = list(names)
        root = self._journals.root
        resolved = {name: self._resolved[name] for name in wanted if name in self._resolved}
        missing = [name for name in wanted if name not in resolved]
        accounts = _signature(root) if missing else ()
        tried: dict[str, tuple[int, Signature]] = {}
        retry: list[str] = []
        for name in missing:
            info = _regular(root / name)
            mark = (-1 if info is None else info.st_size, accounts)
            tried[name] = mark
            if self._tried.get(name) != mark:
                retry.append(name)
        by_name = self._keys_by_name() if retry else {}
        for name in retry:
            account = by_name.get(name) or _plan_account(root / name)
            if account is not None:
                resolved[name] = account
                del tried[name]
        self._resolved = resolved
        self._tried = tried
        return resolved

    def poll(self, now: datetime) -> list[Change]:
        names = self._journals.refresh()
        accounts = self._resolve(names)
        changes: list[Change] = []
        for name in names:
            account = accounts.get(name)
            if account is None:
                continue
            for row in self._journals.tails[name].read_new():
                change = execution_change(row, account)
                if change is None:
                    self.dropped += 1
                else:
                    changes.append(change)
        return changes

    def recent(self, limit: int, account: str | None) -> list[Change]:
        """The newest ``limit`` rows of the last 1 MiB of each file, or of one account's."""
        root = self._journals.root
        names = _listing(root, _EXEC)
        if account is not None:
            ref = _parse_account(account)
            if ref is None:
                return []
            own = f"{ref.connector}-{ref.account}{_EXEC}"
            names = [name for name in names if name == own]
        by_name = self._keys_by_name() if names else {}
        changes: list[Change] = []
        for name in names:
            owner = by_name.get(name) or _plan_account(root / name)
            if owner is None or (account is not None and owner != account):
                continue
            for row in _tail_rows(root / name):
                change = execution_change(row, owner)
                if change is not None:
                    changes.append(change)
        return _newest(changes, limit)

    def snapshot(self) -> list[Change]:
        return []


# --------------------------------------------------------------------------------- accounts


def _signature(root: Path) -> Signature:
    """The sorted ``(name, mtime_ns, size, inode)`` of every ``*.enc`` and ``*.halt`` under
    ``root``; the inode catches an atomic replace within one timestamp tick."""
    entries: list[tuple[str, int, int, int]] = []
    for name in _listing(root, ".enc") + _listing(root, ".halt"):
        info = _regular(root / name)
        if info is not None:
            entries.append((name, info.st_mtime_ns, info.st_size, info.st_ino))
    return tuple(sorted(entries))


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
        info = _regular(self.db_path)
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
        if _regular(self.db_path) is None:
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
        if _regular(self.db_path) is None:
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
        if limit <= 0 or _regular(self.db_path) is None:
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
