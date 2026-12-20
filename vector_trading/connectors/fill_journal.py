"""The fill journal: each fill the connector service reads from a venue (Spec 33 section 5.7).

``<home>/connectors/<stem>.fills.jsonl`` (``account_files.account_stem``; 0600, folders 0700)
holds one line per ``fill_id``, built from named fields: ``{"v": 1, "fill_id",
"client_order_id", "symbol", "side", "qty", "price", "fee", "fee_currency", "at", "read_at"}``,
money as the page's decimal strings and ``read_at`` the service clock. It is append-only, one
write and one ``fsync`` per page. A line that is not complete JSON of this shape is skipped and
counted, and its fill is stored again.

``<stem>.fills.state.json`` (0600, replaced atomically) is ``{"v": 1, "cursor",
"anchor", "since", "read_through", "bytes", "sha256", "excused"}``, written only after the lines
are on disk. A read is a chain link when its input cursor equals ``cursor`` (no file counts as
``null``) or, for the connectors in ``_ANCHORED``, when its page holds the ``anchor`` fill. A link
with fills moves ``cursor`` to the page's cursor and ``anchor`` to its last fill. An empty page at
``cursor`` is a claim: every fill with ``at`` in [``since``, ``read_through``] is stored (``since``
``null``: from the oldest). ``since`` is each venue's reach (``_claim``); a connector without one
claims nothing. A core sandbox connector follows its venue's rules (``registry.fill_venue``).
``bytes`` and ``sha256`` cover the journal's first bytes when the state was
written, and ``excused`` lists the offsets of cut lines this code ended with a newline. The state is
judged against the journal before any append: when the covered bytes are shorter, changed or
hold an unreadable line that is not excused, ``state()`` is empty and no later read writes a
state over it (a missing journal starts over from empty). A new cover is only ever built by
extending a cover that verified, from the bytes on disk. An unreadable state reads as empty; a
state of another version is left alone. Files are read with ``lseek`` and ``read``, which POSIX
and Windows both have.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import stat
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Final

from vector_trading.connectors import registry
from vector_trading.connectors.account_files import account_stem
from vector_trading.connectors.credentials import check_names
from vector_trading.connectors.models import FillsPage
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.audit import format_audit_timestamp

__all__ = ["JOURNAL_VERSION", "FillJournal", "FillState"]

JOURNAL_VERSION: Final = 1
_KEYS: Final = frozenset(
    {"v", "fill_id", "client_order_id", "symbol", "side", "qty", "price", "fee"}
    | {"fee_currency", "at", "read_at"}
)
_TEXT: Final = ("fill_id", "client_order_id", "symbol", "fee_currency")
_MONEY: Final = ("qty", "price", "fee")
_STATE_KEYS: Final = frozenset(
    {"v", "cursor", "anchor", "since", "read_through", "bytes", "sha256", "excused"}
)
_SHA256: Final = re.compile(r"[0-9a-f]{64}")
#: Connectors whose pages run in one total order, so a page holding the anchor covers the rest.
_ANCHORED: Final = frozenset({"fake", "okx", "bybit", "dnse"})
#: How far back a read from ``None`` reaches: venue assumptions, not checked on a real venue.
_REACH: Final = {"okx": timedelta(days=80), "bybit": timedelta(days=7)}
_VENUE_DAY_OFFSET: Final = timedelta(hours=7)
_CHUNK: Final = 1 << 20
_LAST: Final = 64
_OPEN: Final = getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)


@dataclass(frozen=True)
class FillState:
    """The read position, and the claim: every fill in [``since``, ``read_through``] is stored."""

    cursor: str | None
    read_through: datetime | None
    since: datetime | None = None
    anchor: str | None = None


_EMPTY: Final = FillState(None, None)


@dataclass(frozen=True)
class _Cover:
    """The journal bytes a state covers: their length, digest and excused cut lines."""

    size: int = 0
    sha256: str = hashlib.sha256().hexdigest()
    excused: tuple[int, ...] = ()


@dataclass
class _Tail:
    """What this process has read of one journal: up to ``offset``, ending in ``last``."""

    device: int
    inode: int
    offset: int = 0
    last: bytes = b""
    ids: set[str] = field(default_factory=set)


_TAILS: dict[Path, _Tail] = {}


def _time(raw: Any) -> datetime:
    if not isinstance(raw, str):
        raise ValueError("not a time")
    moment = datetime.fromisoformat(raw)
    if moment.utcoffset() is None:
        raise ValueError("not an aware time")
    return moment


def _parse(raw: bytes) -> dict[str, Any] | None:
    """The line as a fill document, or ``None`` when it is not one."""
    try:
        row = json.loads(raw.decode("utf-8"))
        if not isinstance(row, dict) or set(row) != _KEYS:
            return None
        if type(row["v"]) is not int or row["v"] != JOURNAL_VERSION:
            return None
        if any(not isinstance(row[key], str) or not row[key] for key in _TEXT):
            return None
        if row["side"] not in ("BUY", "SELL"):
            return None
        for key in _MONEY:
            if not isinstance(row[key], str) or not Decimal(row[key]).is_finite():
                return None
        _time(row["at"])
        _time(row["read_at"])
    except (ValueError, InvalidOperation, UnicodeDecodeError, RecursionError):
        return None
    return row


def _read_at(descriptor: int, offset: int, size: int) -> bytes:
    """Up to ``size`` bytes at ``offset``, with ``lseek`` and ``read`` (Windows has no pread)."""
    os.lseek(descriptor, offset, os.SEEK_SET)
    parts: list[bytes] = []
    while size > 0:
        chunk = os.read(descriptor, size)
        if not chunk:
            break
        parts.append(chunk)
        size -= len(chunk)
    return b"".join(parts)


def _lines(descriptor: int, start: int, end: int) -> Iterator[tuple[int, bytes, bool]]:
    """Each line of ``[start, end)``: its offset, its bytes without the newline, and whether it
    had one."""
    rest = b""
    offset = position = start
    while position < end:
        chunk = _read_at(descriptor, position, min(_CHUNK, end - position))
        if not chunk:
            break
        position += len(chunk)
        parts = (rest + chunk).split(b"\n")
        rest = parts.pop()
        for part in parts:
            yield offset, part, True
            offset += len(part) + 1
    if rest:
        yield offset, rest, False


def _line(document: dict[str, Any], read_at: datetime) -> bytes:
    """One journal line from the named fields of ``Fill.to_dict()``."""
    entry = {
        "v": JOURNAL_VERSION,
        "fill_id": document["fill_id"],
        "client_order_id": document["client_order_id"],
        "symbol": document["symbol"],
        "side": document["side"],
        "qty": document["qty"],
        "price": document["price"],
        "fee": document["fee"],
        "fee_currency": document["fee_currency"],
        "at": document["at"],
        "read_at": format_audit_timestamp(read_at),
    }
    return (json.dumps(entry, separators=(",", ":"), ensure_ascii=False) + "\n").encode()


def _write_all(descriptor: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        written = os.write(descriptor, view)
        view = view[written:]


class FillJournal:
    """The fill journal of one ``<connector>:<account>`` under ``<home>/connectors``."""

    def __init__(self, root: Path, connector: str, name: str) -> None:
        self.connector = connector
        self.path = root / f"{name}.fills.jsonl"
        self.state_path = root / f"{name}.fills.state.json"
        self.lock = FileLock(root / "locks" / f"{name}.fills-lock")

    @classmethod
    def for_account(cls, root: Path, connector: str, account: str) -> FillJournal:
        """The journal of ``connector:account``; names that are not account ids are refused."""
        check_names(connector, account)
        return cls(root, connector, account_stem(connector, account))

    def read(self) -> tuple[list[dict[str, Any]], int]:
        """The fills, oldest first, one per ``fill_id`` (the first line), and the unreadable
        line count. A missing journal is no fill."""
        try:
            descriptor = os.open(self.path, os.O_RDONLY | _OPEN)
        except FileNotFoundError:
            return [], 0
        fills: dict[str, dict[str, Any]] = {}
        unreadable = 0
        try:
            end = os.fstat(descriptor).st_size
            for _, raw, whole in _lines(descriptor, 0, end):
                row = _parse(raw) if whole else None
                if row is None:
                    unreadable += 1
                else:
                    fills.setdefault(row["fill_id"], row)
        finally:
            os.close(descriptor)
        return sorted(fills.values(), key=lambda row: _time(row["at"])), unreadable

    def state(self) -> FillState:
        """The stored read position; empty when the journal bytes it covers are shorter,
        changed, or hold an unreadable line it does not excuse."""
        state, cover, _ = self._load()
        if state == _EMPTY:
            return state
        try:
            descriptor = os.open(self.path, os.O_RDONLY | _OPEN)
        except OSError:
            return _EMPTY
        try:
            intact = _verified(descriptor, cover, os.fstat(descriptor).st_size) is not None
        except OSError:
            intact = False
        finally:
            os.close(descriptor)
        return state if intact else _EMPTY

    def record_locked(self, cursor: str | None, page: FillsPage, read_at: datetime) -> int:
        """Append the page's new fills, then apply the chain rule; the caller holds ``lock``.

        Returns the lines appended. A disk failure raises ``OSError``; the state is then
        unchanged, and lines already on disk count as stored at the next read.
        """
        root = self.path.parent
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name == "posix":
            with contextlib.suppress(OSError):
                root.chmod(0o700)
        old, cover, writable = self._load()
        created = not os.path.lexists(self.path)
        flags = os.O_RDWR | os.O_CREAT | os.O_APPEND | _OPEN
        descriptor = os.open(self.path, flags, 0o600)
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode):
                raise OSError(f"{self.path.name} is not a regular file")
            fchmod = getattr(os, "fchmod", None)
            if os.name == "posix" and fchmod is not None:
                fchmod(descriptor, 0o600)
            tail, torn = self._scan(descriptor, info)
            fresh: dict[str, bytes] = {}
            for fill in page.fills:
                if fill.fill_id not in tail.ids and fill.fill_id not in fresh:
                    fresh[fill.fill_id] = _line(fill.to_dict(), read_at)
            rules = registry.fill_venue(self.connector)
            new = _next(rules, old, cursor, page, read_at)
            repaired = torn if fresh else None
            digest = None
            if writable and ((new is not None and new != old) or repaired is not None):
                digest = _verified(descriptor, cover, info.st_size)
            if fresh:
                _write_all(
                    descriptor, (b"\n" if torn is not None else b"") + b"".join(fresh.values())
                )
                os.fsync(descriptor)
                if created and os.name == "posix":
                    _sync_folder(root)
                self._scan(descriptor, os.fstat(descriptor))
            if digest is not None:
                excused = set(cover.excused)
                if repaired is not None and repaired >= cover.size:
                    excused.add(repaired)
                end = os.fstat(descriptor).st_size
                cover = _extend(descriptor, digest, cover.size, end, excused)
        finally:
            os.close(descriptor)
        if digest is not None:
            self._write_state(old if new is None else new, cover)
        return len(fresh)

    def _scan(self, descriptor: int, info: os.stat_result) -> tuple[_Tail, int | None]:
        """The ids on disk (cached past the last offset) and the offset of a cut last line."""
        tail = _TAILS.get(self.path)
        if tail is None or not self._still(descriptor, info, tail):
            tail = _Tail(info.st_dev, info.st_ino)
        torn = None
        for offset, raw, whole in _lines(descriptor, tail.offset, info.st_size):
            if not whole:
                torn = offset
                break
            tail.offset = offset + len(raw) + 1
            row = _parse(raw)
            if row is not None:
                tail.ids.add(row["fill_id"])
        size = min(_LAST, tail.offset)
        tail.last = _read_at(descriptor, tail.offset - size, size)
        _TAILS[self.path] = tail
        return tail, torn

    @staticmethod
    def _still(descriptor: int, info: os.stat_result, tail: _Tail) -> bool:
        if (info.st_dev, info.st_ino) != (tail.device, tail.inode) or info.st_size < tail.offset:
            return False
        start = tail.offset - len(tail.last)
        return _read_at(descriptor, start, len(tail.last)) == tail.last

    def _write_state(self, state: FillState, cover: _Cover) -> None:
        body = {
            "v": JOURNAL_VERSION,
            "cursor": state.cursor,
            "anchor": state.anchor,
            "since": _stamp(state.since),
            "read_through": _stamp(state.read_through),
            "bytes": cover.size,
            "sha256": cover.sha256,
            "excused": list(cover.excused),
        }
        atomic_write(self.state_path, (json.dumps(body, separators=(",", ":")) + "\n").encode())

    def _load(self) -> tuple[FillState, _Cover, bool]:
        """The stored state, what it covers, and whether it may be replaced (not when of
        another version). With no journal it is empty: a deleted journal starts over."""
        try:
            descriptor = os.open(self.state_path, os.O_RDONLY | _OPEN)
        except OSError:
            return _EMPTY, _Cover(), True
        try:
            raw = _read_at(descriptor, 0, 1 << 16)
            present = os.path.lexists(self.path)
            row = json.loads(raw.decode("utf-8"))
        except (OSError, ValueError, UnicodeDecodeError, RecursionError):
            return _EMPTY, _Cover(), True
        finally:
            os.close(descriptor)
        if not isinstance(row, dict):
            return _EMPTY, _Cover(), True
        if type(row.get("v")) is int and row["v"] != JOURNAL_VERSION:
            return _EMPTY, _Cover(), False
        try:
            if set(row) != _STATE_KEYS or type(row["v"]) is not int:
                raise ValueError("not a state")
            for key in ("cursor", "anchor"):
                if row[key] is not None and (not isinstance(row[key], str) or not row[key]):
                    raise ValueError(key)
            if type(row["bytes"]) is not int or row["bytes"] < 0:
                raise ValueError("bytes")
            if not isinstance(row["sha256"], str) or not _SHA256.fullmatch(row["sha256"]):
                raise ValueError("sha256")
            excused = row["excused"]
            if not isinstance(excused, list) or any(
                type(item) is not int or not 0 <= item < row["bytes"] for item in excused
            ):
                raise ValueError("excused")
            since, through = (_maybe_time(row[key]) for key in ("since", "read_through"))
        except ValueError:
            return _EMPTY, _Cover(), True
        if not present:
            return _EMPTY, _Cover(), True
        cover = _Cover(row["bytes"], row["sha256"], tuple(excused))
        return FillState(row["cursor"], through, since, row["anchor"]), cover, True


def _verified(descriptor: int, cover: _Cover, size: int) -> Any:
    """The digest of the first ``cover.size`` bytes when they are on disk, are whole lines,
    hold no unreadable line but the excused ones and match ``cover.sha256``; else ``None``."""
    if size < cover.size:
        return None
    digest = hashlib.sha256()
    for offset, raw, whole in _lines(descriptor, 0, cover.size):
        if not whole or (offset not in cover.excused and _parse(raw) is None):
            return None
        digest.update(raw + b"\n")
    return digest if digest.hexdigest() == cover.sha256 else None


def _extend(descriptor: int, digest: Any, start: int, end: int, excused: set[int]) -> _Cover:
    """A verified cover ending at ``start`` extended over the whole lines before ``end``."""
    size = start
    for _, raw, whole in _lines(descriptor, start, end):
        if not whole:
            break
        digest.update(raw + b"\n")
        size += len(raw) + 1
    kept = tuple(sorted(item for item in excused if item < size))
    return _Cover(size, digest.hexdigest(), kept)


def _stamp(moment: datetime | None) -> str | None:
    return None if moment is None else format_audit_timestamp(moment)


def _maybe_time(raw: Any) -> datetime | None:
    return None if raw is None else _time(raw)


def _venue_day(moment: datetime) -> datetime:
    """The start of the dnse venue day (UTC+7) that holds ``moment``, in UTC."""
    local = moment.astimezone(UTC) + _VENUE_DAY_OFFSET
    return local.replace(hour=0, minute=0, second=0, microsecond=0) - _VENUE_DAY_OFFSET


def _reach(connector: str, read_at: datetime) -> datetime | None:
    """The oldest fill time a read from ``None`` at ``read_at`` reaches (fake: all of them)."""
    if connector == "dnse":
        return _venue_day(read_at)
    window = _REACH.get(connector)
    return None if window is None else read_at - window


def _claim(
    connector: str, old: FillState, cursor: str | None, read_at: datetime
) -> FillState | None:
    """The claim of an empty page at the stored cursor; ``None`` where no claim can be made.

    The old ``since`` is kept only while nothing can have fallen out of reach since the old
    ``read_through``; otherwise the claim restarts at this read's reach.
    """
    through = old.read_through
    if connector == "fake":
        keep = True
    elif connector == "okx":
        keep = through is not None and through >= read_at - _REACH["okx"]
    elif connector == "bybit":
        recent = through is not None and through >= read_at - _REACH["bybit"]
        forward = cursor is not None or recent
        keep = through is not None and forward
    elif connector == "dnse":
        keep = through is not None and _venue_day(through) == _venue_day(read_at)
    else:
        return None
    if keep and through is not None:
        return replace(old, read_through=max(through, read_at))
    return replace(old, since=_reach(connector, read_at), read_through=read_at)


def _next(
    connector: str, old: FillState, cursor: str | None, page: FillsPage, read_at: datetime
) -> FillState | None:
    """The state after one read, or ``None`` when the read is not a chain link."""
    fills = page.fills
    if connector == "dnse" and cursor is None and old != _EMPTY:
        day = _venue_day(read_at)
        if old.since is None or old.since < day:
            if not fills:
                return FillState(None, read_at, day, None)
            return FillState(page.cursor, None, day, fills[-1].fill_id)
    anchored = (
        connector in _ANCHORED
        and old.anchor is not None
        and page.cursor is not None
        and any(fill.fill_id == old.anchor for fill in fills)
    )
    if cursor != old.cursor and not anchored:
        return None
    if fills:
        since = _reach(connector, read_at) if old == _EMPTY else old.since
        return replace(old, cursor=page.cursor, anchor=fills[-1].fill_id, since=since)
    return _claim(connector, old, cursor, read_at)


def _sync_folder(folder: Path) -> None:
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
