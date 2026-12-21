"""The journal sources of the change feed (Spec 38 section 4.1): the order audit and the
execution journals under ``<home>/connectors``, tailed by byte offset.

A file is opened ``O_RDONLY`` and never written; a link or a FIFO is never read. No argument a
caller passes is used to build a path: an account must parse as ``<connector>:<account>``.
``sources`` re-exports the names here, so callers import them from there.
"""

from __future__ import annotations

import json
import logging
import os
import stat
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path
from typing import Any, Final

from vector_trading.connectors.account_files import account_stem
from vector_trading.connectors.errors import ConnectorConfigError
from vector_trading.connectors.service import AccountRef
from vector_trading.connectors.trail import orders_path
from vector_trading.services.export.events import Change, execution_change, order_change

__all__ = [
    "MAX_READ",
    "RECENT_BYTES",
    "ExecutionsSource",
    "JsonlTail",
    "OrdersSource",
]

logger = logging.getLogger(__name__)

#: The most a tail reads in one poll.
MAX_READ: Final = 4 * 1024 * 1024
#: The most ``recent`` reads from the end of each journal.
RECENT_BYTES: Final = 1024 * 1024
_ORDERS: Final = ".orders.jsonl"
_EXEC: Final = ".exec.jsonl"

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


def _regular_target(path: Path) -> os.stat_result | None:
    """The ``stat`` of ``path``, following links, when the target is a regular file.

    For the stores the application itself reaches through a link (a data folder or database
    moved to another disk and linked back); a dangling link, a FIFO or a directory gives
    ``None``.
    """
    try:
        info = path.stat()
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
    starting at the end, appearing later means starting at 0, removed means forgotten.

    A journal that is a link is never read, because its content becomes events: it is left out
    and logged once, without its path.
    """

    def __init__(self, root: Path, suffix: str, topic: str) -> None:
        self.root = Path(root)
        self.suffix = suffix
        self.tails: dict[str, JsonlTail] = {}
        self._started = False
        self._topic = topic
        self._linked_logged = False

    def _linked(self, name: str) -> bool:
        if not (self.root / name).is_symlink():
            return False
        if not self._linked_logged:
            self._linked_logged = True
            logger.warning("export source %s does not read a journal that is a link", self._topic)
        return True

    def refresh(self) -> list[str]:
        names = [name for name in _listing(self.root, self.suffix) if not self._linked(name)]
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
        self._journals = _JournalTails(connectors_root, _ORDERS, self.topic)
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
            paths = [orders_path(root, ref.connector, ref.account)]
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
        if ref is None or path.name != _exec_name(ref):
            return None
        return ref.key
    return None


def _exec_name(ref: AccountRef) -> str:
    """``<stem>.exec.jsonl``: the execution journal's name (``account_files.account_stem``)."""
    return f"{account_stem(ref.connector, ref.account)}{_EXEC}"


class ExecutionsSource:
    """``executions``: every ``<home>/connectors/*.exec.jsonl``.

    The account of a file is the key from ``accounts()`` whose ``<stem>.exec.jsonl`` is its name,
    else the one its first ``plan`` row names when that account's ``<stem>.exec.jsonl`` is its
    name too. A file with neither is held, not read, until one of them appears. ``accounts`` is
    called only while a file is unresolved.
    """

    topic = "executions"
    interval_s = 1.0

    def __init__(self, connectors_root: Path, accounts: Callable[[], Iterable[str]]) -> None:
        self._journals = _JournalTails(connectors_root, _EXEC, self.topic)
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
                by_name.setdefault(_exec_name(ref), ref.key)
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
            own = _exec_name(ref)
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


def _signature(root: Path) -> Signature:
    """The sorted ``(name, mtime_ns, size, inode)`` of every ``*.enc`` and ``*.halt`` under
    ``root``, of the link target where one is a link, as ``store.list()`` and ``halt_path()``
    read them; the inode catches an atomic replace within one timestamp tick."""
    entries: list[tuple[str, int, int, int]] = []
    for name in _listing(root, ".enc") + _listing(root, ".halt"):
        info = _regular_target(root / name)
        if info is not None:
            entries.append((name, info.st_mtime_ns, info.st_size, info.st_ino))
    return tuple(sorted(entries))
