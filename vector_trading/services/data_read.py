"""Reading datasets: the file of an id, its rows, its facts, a cut of it and a preview.

``services.data`` re-exports every name here; the writers stay there.
"""

from __future__ import annotations

import hashlib
import io
import itertools
import os
import re
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, BinaryIO, cast

from vector_trading import _core
from vector_trading.errors import ConfigError, DataError
from vector_trading.intervals import label as interval_label
from vector_trading.lazy import polars as pl
from vector_trading.services import data_cache, data_errors, session_day
from vector_trading.services.settings import Settings

#: A dataset id. ``\Z`` ends it, so ``match`` also refuses a trailing newline; use ``fullmatch``.
ID_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
REQUIRED = ["datetime", "symbol", "open", "high", "low", "close", "volume"]
#: How a text time starts: an ISO 8601 day, ``YYYY-MM-DD``.
_ISO_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?![0-9])")


def _migrate(settings: Settings) -> None:
    """Bring a home of an earlier version up to date before its datasets are used."""
    from vector_trading.services import data_migrate

    data_migrate.ensure(settings)


def _path(settings: Settings, dataset_id: str) -> Path:
    _migrate(settings)
    if not ID_RE.fullmatch(dataset_id):
        raise ConfigError(
            f"dataset id '{dataset_id}' is invalid. Use letters, digits, '_', '-' or '.', "
            "starting with a letter or digit."
        )
    for suffix in (".parquet", ".csv"):
        candidate = settings.data_dir / f"{dataset_id}{suffix}"
        if candidate.is_file():
            return candidate
    raise data_errors.not_found(dataset_id, settings.data_dir)


def scanned(path: Path, handle: BinaryIO) -> pl.LazyFrame:
    """A scan of the Parquet file ``path``, open as ``handle``: of this one file, also when a live
    feed or a download replaces it before the rows are read.

    Polars opens a path twice, for the footer and for the data, and a rename in between mixes two
    files. Of an open file it keeps a descriptor of its own, so the caller may close ``handle``,
    and it reads only what the query needs. On Windows it would read an open file whole into
    memory, so there the scan still gets the path.
    """
    source: Any = path if os.name == "nt" else handle
    return pl.scan_parquet(source, glob=False, hive_partitioning=False)


def _read(path: Path, shown: Path | None = None, handle: BinaryIO | None = None) -> pl.DataFrame:
    """Read ``path`` as the dataset file ``shown`` (its type and the name in errors); ``handle`` is
    the file when it is open already."""
    shown = shown or path
    try:
        # The file is opened once: see ``scanned``.
        with path.open("rb") if handle is None else nullcontext(handle) as source:
            source.seek(0)
            if shown.suffix == ".parquet":
                return pl.read_parquet(io.BytesIO(source.read()))
            frame = pl.read_csv(source)
    except Exception as exc:
        raise data_errors.unreadable(shown, path, exc, "Check that it is a valid file.") from exc
    return with_utc_times(frame)


def with_utc_times(frame: pl.DataFrame) -> pl.DataFrame:
    """``frame`` with a text ``datetime`` column read as UTC times, as the Rust panel reads it.

    A CSV holds its times as text. One format for the whole column is read by Polars; a column
    that mixes formats is read cell by cell (ISO 8601: a date, or a date and a time; without an
    offset a time is UTC). A column with a cell that is not a time stays text, so the rules that
    check a panel still name that cell.
    """
    if "datetime" not in frame.columns or frame["datetime"].dtype != pl.String:
        return frame
    column = frame["datetime"]
    try:
        times = column.str.to_datetime(time_zone="UTC").cast(pl.Datetime("ns", "UTC"))
    except pl.exceptions.PolarsError:
        texts = column.to_list()
        cells = [_cell_time(text) for text in texts]
        if any(cell is None and text for cell, text in zip(cells, texts, strict=True)):
            return frame
        try:
            times = pl.Series("datetime", cells, dtype=pl.Datetime("ns", "UTC"))
        except (OverflowError, pl.exceptions.PolarsError):
            return frame  # past the years nanoseconds hold: the panel rules say so
    if times.null_count() != column.null_count():
        return frame
    return frame.with_columns(times)


def _cell_time(text: str | None) -> datetime | None:
    """One text time as UTC, or ``None`` when it is empty or not an ISO 8601 date or time."""
    text = (text or "").strip()
    if not _ISO_DAY.match(text):
        return None
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        return None
    return when.replace(tzinfo=UTC) if when.tzinfo is None else when.astimezone(UTC)


#: A file up to this size is hashed whole (Spec 14 section 5).
WHOLE_FILE_LIMIT = 256 << 20
#: A larger file is hashed by its size and this many bytes from each end.
END_BYTES = 64 << 20


def fingerprint_file(path: Path, handle: BinaryIO | None = None) -> str:
    """``"vt1:" + sha256`` of the file, or of its size and its first and last 64 MiB when it
    is over 256 MiB (Spec 14 section 5). The size enters as 8 big-endian bytes.

    A folder is the files ``load_data`` reads in it, its ``.parquet`` files (links and subfolders
    left out): the sha256 of one ``name NUL fingerprint LF`` line per file, in name order.
    ``handle`` is the file when it is open already."""
    digest = hashlib.sha256()
    if path.is_dir():
        files = sorted(
            p.name
            for p in path.iterdir()
            if p.suffix == ".parquet" and not p.is_symlink() and p.is_file()
        )
        for name in files:
            digest.update(f"{name}\0{fingerprint_file(path / name)}\n".encode())
        return "vt1:" + digest.hexdigest()
    with path.open("rb") if handle is None else nullcontext(handle) as source:
        size = os.fstat(source.fileno()).st_size
        source.seek(0)
        if size <= WHOLE_FILE_LIMIT:
            for chunk in iter(lambda: source.read(1 << 20), b""):
                digest.update(chunk)
        else:
            digest.update(size.to_bytes(8, "big"))
            digest.update(source.read(END_BYTES))
            source.seek(size - END_BYTES)
            digest.update(source.read(END_BYTES))
    return "vt1:" + digest.hexdigest()


def _utc_ns(column: pl.Series) -> list[int]:
    return [int(v) for v in _utc_ns_column(column).to_list()]


def to_panel(frame: pl.DataFrame, interval: str | None = None, profile: Any = None) -> Any:
    """Convert a polars frame to the Rust ``DataFrame`` (validated and sorted there), on the
    trading day of ``profile`` (:func:`session_day.on_profile_day`)."""
    missing = [c for c in REQUIRED if c not in frame.columns]
    if missing:
        raise DataError(
            f"missing column(s) {', '.join(missing)}. A panel needs {', '.join(REQUIRED)}."
        )
    columns: dict[str, list[Any]] = {
        "datetime": _utc_ns(frame["datetime"]),
        "symbol": frame["symbol"].cast(pl.String).to_list(),
    }
    for name in frame.columns:
        if name in columns:
            continue
        if frame[name].dtype.is_numeric():
            columns[name] = frame[name].cast(pl.Float64).to_list()
    panel = _core._panel_from_columns(columns, interval=interval)
    return session_day.on_profile_day(panel, profile)


def dataset_info(settings: Settings, dataset_id: str) -> dict[str, Any]:
    """Facts about a dataset: rows, symbols, interval, period, size and fingerprint."""
    path = _path(settings, dataset_id)
    return _facts(dataset_id, path, path)


def _footer_agrees(path: Path, handle: BinaryIO, meta: dict[str, Any]) -> bool:
    """Whether the footer of a Parquet file has the rows and columns its sidecar records."""
    try:
        scan = scanned(path, handle)
        names = scan.collect_schema().names()
        rows = scan.select(pl.len()).collect().item()
    except Exception:
        return False  # the full read says what is wrong with the file
    recorded = [c["name"] for c in meta["columns"]]
    return rows == meta["rows"] and names == recorded and set(REQUIRED) <= set(names)


def _facts(
    dataset_id: str, path: Path, shown: Path, described: dict[str, Any] | None = None
) -> dict[str, Any]:
    """``dataset_info`` of ``path`` as the dataset file ``shown``; ``described`` is a sidecar not
    yet written. A Parquet file with a current sidecar has no row read (Spec 27 section 11.6).
    The file is opened once, so every fact is of the same file."""
    from vector_trading.services import dataset_meta

    try:
        opened = path.open("rb")
    except OSError as exc:
        raise data_errors.unreadable(shown, path, exc, "Check that it is a valid file.") from exc
    with opened as handle:
        status = os.fstat(handle.fileno())
        recorded = dataset_meta.current(path, status) if path == shown else None
        quick = recorded if path.suffix == ".parquet" else None
        if quick and not _footer_agrees(path, handle, quick):
            recorded = quick = None
        frame = None if quick else _read(path, shown, handle)
        fingerprint = recorded["fingerprint"] if recorded else fingerprint_file(path, handle)
    missing = [c for c in REQUIRED if frame is not None and c not in frame.columns]
    info: dict[str, Any] = {
        "id": dataset_id,
        "file": shown.name,
        "size_bytes": status.st_size,
        "modified": _iso(status.st_mtime_ns),
        "fingerprint": fingerprint,
        "rows": quick["rows"] if quick else cast(pl.DataFrame, frame).height,
        "valid": not missing,
        "problems": [f"missing column '{c}'" for c in missing],
        "symbols": [],
        "interval": None,
        "start": None,
        "end": None,
        **dataset_meta.provenance(shown, frame, quick or described),
    }
    if "problem" in info:
        info["problems"].append(info.pop("problem"))
    if quick:
        info["symbols"] = sorted({i["name"] for i in quick["instruments"]})
        info.update(interval=quick["interval"], start=quick["first"], end=quick["last"])
    if frame is None or missing:
        return info
    ns = _utc_ns(frame["datetime"])
    info["interval"] = interval_of(frame)  # refuses a file with no rows
    info["symbols"] = sorted(frame["symbol"].cast(pl.String).unique().to_list())
    info["start"] = _iso(min(ns))
    info["end"] = _iso(max(ns))
    return info


def interval_of(frame: pl.DataFrame) -> str | None:
    """The bar size the times of the first symbol show (their smallest step), or ``None``. A panel
    without a row that names a symbol is a ``DataError``."""
    if not {"datetime", "symbol"} <= set(frame.columns):
        return None
    symbol = frame["symbol"].cast(pl.String)
    first = symbol.drop_nulls().min()
    if first is None:
        raise DataError(
            "the dataset has no rows with a symbol. Load a file that contains at least one bar."
        )
    one = frame.filter(symbol == first)
    try:
        times = sorted(set(_utc_ns(one["datetime"])))
    except (DataError, pl.exceptions.PolarsError):
        return None
    if len(times) < 2:
        return None
    step = min(b - a for a, b in itertools.pairwise(times))
    return interval_label(step // 1_000_000_000)


def _iso(ns: int) -> str:
    """UTC nanoseconds as ISO 8601 with ``Z``, to the second (Spec 13 section 5)."""
    return datetime.fromtimestamp(ns // 1_000_000_000, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso_range(column: pl.Series) -> tuple[str | None, str | None]:
    """First and last time of a ``datetime`` column as ISO 8601 with ``Z``, nulls skipped; a
    column without times that read as UTC gives ``(None, None)``."""
    try:
        ns = _utc_ns_column(column.drop_nulls())
    except (DataError, pl.exceptions.PolarsError):
        return None, None
    if ns.is_empty():
        return None, None
    return _iso(int(cast(int, ns.min()))), _iso(int(cast(int, ns.max())))


def _utc_ns_column(column: pl.Series) -> pl.Series:
    """A ``datetime`` column as UTC nanoseconds (a time without a zone is UTC)."""
    if column.dtype == pl.String:
        column = column.str.to_datetime(time_zone="UTC")
    if isinstance(column.dtype, pl.Datetime):
        if column.dtype.time_zone is None:
            column = column.dt.replace_time_zone("UTC")
        column = column.dt.epoch("ns")
    if not column.dtype.is_integer():
        raise DataError(
            f"column 'datetime' has type {column.dtype}. Use a UTC datetime, an ISO string or "
            "UTC nanoseconds."
        )
    if column.null_count():
        raise DataError(
            "column 'datetime' has missing values. Drop or fix those rows; every bar needs a time."
        )
    return column


def list_datasets(settings: Settings) -> list[dict[str, Any]]:
    """Every dataset file, with its facts (a file that cannot be read is listed as invalid)."""
    _migrate(settings)
    out: list[dict[str, Any]] = []
    for path in sorted(settings.data_dir.glob("*")):
        if path.suffix not in (".parquet", ".csv") or not ID_RE.fullmatch(path.stem):
            continue
        try:
            out.append(dataset_info(settings, path.stem))
        except Exception as exc:
            out.append(
                {
                    "id": path.stem,
                    "file": path.name,
                    "valid": False,
                    "problems": [str(exc)],
                    "kind": None,
                    "venues": [],
                }
            )
    return out


def read_frame(
    settings: Settings,
    dataset_id: str,
    symbols: list[str] | None = None,
    start: str | None = None,
    end: str | None = None,
) -> pl.DataFrame:
    """The raw rows of a dataset, optionally cut by symbols and time (polars, no Rust)."""
    frame = _read(_path(settings, dataset_id))
    if symbols:
        frame = frame.filter(pl.col("symbol").is_in(symbols))
    if start or end:
        key = _utc_ns_column(frame["datetime"])
        mask = pl.Series([True] * frame.height, dtype=pl.Boolean)  # Boolean with no rows too
        if start:
            mask &= key >= _at_ns(start)
        if end:
            mask &= key <= _at_ns(end)
        frame = frame.filter(mask)
    if frame.height == 0:
        raise DataError(
            f"dataset '{dataset_id}' has no rows for the chosen symbols and period. "
            "Widen the range or pick other symbols."
        )
    return frame


def load_panel(
    settings: Settings,
    dataset_id: str,
    symbols: list[str] | None = None,
    start: str | None = None,
    end: str | None = None,
    interval: str | None = None,
    profile: Any = None,
) -> Any:
    """The dataset as a Rust ``DataFrame``, read through the data cache. Each call gets its own
    copy (columns shared), so what an alpha writes never reaches a later caller. ``interval`` is
    its bar interval instead of the inferred one; ``profile``, the run's profile, gives the
    trading day ``ta.session_start`` follows (:func:`session_day.on_profile_day`)."""
    path = _path(settings, dataset_id)
    first, last = (_at(text) if text else None for text in (start, end))
    try:
        panel = data_cache.load(path, symbols or None, first, last, interval)
    except DataError as exc:
        if "python_only" in exc.details:  # a type only Python's Polars holds
            panel = to_panel(read_frame(settings, dataset_id, symbols, start, end), interval)
        elif path.suffix == ".csv" and str(exc).startswith(_MIXED_TIMES):
            panel = _mixed_times(exc, settings, dataset_id, symbols, start, end, interval)
        else:
            raise
    return session_day.on_profile_day(panel.slice_time(), profile)


#: How the Rust read starts its error for text times that are not of one format.
_MIXED_TIMES = "cannot read column 'datetime' as times"


def _mixed_times(
    refused: DataError,
    settings: Settings,
    dataset_id: str,
    symbols: list[str] | None,
    start: str | None,
    end: str | None,
    interval: str | None = None,
) -> Any:
    """The panel of a CSV whose times the Rust read refused, read here cell by cell; when this
    read fails too, the Rust error stands."""
    try:
        return to_panel(read_frame(settings, dataset_id, symbols, start, end), interval)
    except Exception:
        raise refused from None


def _at(text: str) -> datetime:
    """A ``start`` or ``end`` as written; without an offset it is local time."""
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC)
    except (ValueError, OverflowError):
        raise ConfigError(
            f"'{text}' is not a date or time vth can read. Write YYYY-MM-DD or an ISO 8601 time."
        ) from None


def _at_ns(text: str) -> int:
    """:func:`_at` as UTC nanoseconds, cut to what 64 bits hold (the years 1677 to 2262): no bar
    is outside them."""
    return max(-(2**63), min(2**63 - 1, int(_at(text).timestamp() * 1e9)))


def preview(
    settings: Settings, dataset_id: str, symbol: str | None, limit: int, offset: int = 0
) -> dict[str, Any]:
    """``limit`` rows (of one symbol if given) from row ``offset`` on, as column lists; an offset
    past the last row gives no rows."""
    if offset < 0:
        raise ConfigError(f"offset must be 0 or more, not {offset}.")
    frame = read_frame(settings, dataset_id, [symbol] if symbol else None)
    page = frame.slice(offset, max(1, min(limit, 1000)))
    return {"columns": page.columns, "rows": page.rows(), "total": frame.height, "offset": offset}


def inspect_file(file: Path) -> dict[str, Any]:
    """Schema, rows, symbols and period of a Parquet or CSV file (``data inspect``).

    A Parquet file is read from its footer (Spec 14 section 6): the rows, the types, the null
    counts and the first and last time come from its metadata and statistics. Only the symbol
    count reads a column, ``symbol``, as a footer keeps no count of distinct values; a column
    whose statistics are missing is read alone. Any other file is read whole as CSV. The file is
    opened once, so the footer and the columns are of the same file.
    """
    if file.suffix != ".parquet":
        with file.open("rb") as handle:
            frame = pl.read_csv(handle)
        out = _inspected(file, frame.height, frame.schema, frame.null_count().row(0, named=True))
        if "symbol" in frame.columns:
            out["symbols"] = frame["symbol"].n_unique()
        if "datetime" in frame.columns:
            out["start"], out["end"] = iso_range(with_utc_times(frame)["datetime"])
        return out
    with file.open("rb") as handle:
        scan = scanned(file, handle)
        schema = scan.collect_schema()
        footer = _footer(handle)
    nulls = {n: sum(g[0] for g in footer[n]) for n in schema.names() if _stated(footer, n, 0)}
    unstated = [n for n in schema.names() if n not in nulls]
    if unstated:
        nulls |= scan.select(pl.col(unstated).null_count()).collect().row(0, named=True)
    out = _inspected(file, scan.select(pl.len()).collect().item(), schema, nulls)
    if "symbol" in schema:
        out["symbols"] = scan.select(pl.col("symbol").n_unique()).collect().item()
    if "datetime" in schema:
        stated = (
            _footer_range(schema["datetime"], footer) if _stated(footer, "datetime", 1, 2) else None
        )
        out["start"], out["end"] = stated or iso_range(
            scan.select("datetime").collect()["datetime"]
        )
    return out


def _inspected(file: Path, rows: int, schema: Any, nulls: dict[str, int]) -> dict[str, Any]:
    columns = [{"name": n, "dtype": str(t), "nulls": nulls[n]} for n, t in schema.items()]
    return {"path": str(file), "rows": rows, "columns": columns}


def _stated(footer: dict[str, list[tuple[Any, ...]]], name: str, *at: int) -> bool:
    """Whether every row group of column ``name`` states the statistics at ``at`` (0 the null
    count, 1 the least value, 2 the greatest)."""
    groups = footer.get(name) or []
    return bool(groups) and all(g[i] is not None for g in groups for i in at)


def _footer_range(dtype: Any, footer: dict[str, list[tuple[Any, ...]]]) -> tuple[str, str] | None:
    """The first and last time of a ``datetime`` column from its statistics, for a datetime or
    signed-integer nanoseconds column (a time without a zone is UTC); ``None`` for any other
    type or a value this does not read (the caller then reads the column)."""
    if isinstance(dtype, pl.Datetime):
        scale = {"ns": 1, "us": 1_000, "ms": 1_000_000}[dtype.time_unit or "us"]
    elif dtype.is_signed_integer():
        scale = 1
    else:
        return None
    groups = footer["datetime"]
    if any(g[3] not in _INTEGERS for g in groups):
        return None  # an INT96 time, or a type the statistics do not order as numbers
    try:
        first = min(int.from_bytes(g[1], "little", signed=True) for g in groups) * scale
        last = max(int.from_bytes(g[2], "little", signed=True) for g in groups) * scale
        return _iso(first), _iso(last)
    except (ValueError, OverflowError, OSError):
        return None


#: The Parquet physical types INT32 and INT64.
_INTEGERS = (1, 2)
#: A footer larger than this is not read here.
_FOOTER_LIMIT = 64 << 20


def _footer(file: Path | BinaryIO) -> dict[str, list[tuple[Any, ...]]]:
    """Per top-level column, ``(null count, least, greatest, physical type)`` of each row group
    as the footer of ``file`` states them (the least and greatest as stored bytes); empty when
    the footer cannot be read here, and the caller then reads the columns."""
    try:
        with file.open("rb") if isinstance(file, Path) else nullcontext(file) as handle:
            handle.seek(-8, 2)
            tail = handle.read(8)
            size = int.from_bytes(tail[:4], "little")
            if tail[4:] != b"PAR1" or not 0 < size <= _FOOTER_LIMIT:
                return {}  # not Parquet, an encrypted footer, or too large
            handle.seek(-8 - size, 2)
            meta = _Compact(handle.read(size)).struct(0)
        found: dict[str, list[tuple[Any, ...]]] = {}
        for group in meta.get(4, []):
            for chunk in group.get(1, []):
                column = chunk.get(3, {})
                path = column.get(3, [])
                if len(path) != 1:
                    continue  # a leaf of a nested column: that column is read
                stats = column.get(12, {})
                least, greatest = stats.get(6, stats.get(2)), stats.get(5, stats.get(1))
                row = (stats.get(3), least, greatest, column.get(1))
                found.setdefault(path[0].decode(), []).append(row)
        return found
    except (OSError, ValueError, IndexError, AttributeError, TypeError, RecursionError):
        return {}


class _Compact:
    """The Thrift compact protocol, as much as a Parquet footer needs: a struct reads as a dict
    of field id to value, a list as a list, a map as a list of pairs. Every size is checked
    against the bytes left, and nesting is bounded."""

    def __init__(self, raw: bytes) -> None:
        self.raw = raw
        self.at = 0

    def byte(self) -> int:
        value = self.raw[self.at]
        self.at += 1
        return value

    def varint(self) -> int:
        value = shift = 0
        while True:
            part = self.byte()
            value |= (part & 0x7F) << shift
            if part < 0x80:
                return value
            shift += 7
            if shift > 63:
                raise ValueError("a varint longer than 64 bits")

    def zigzag(self) -> int:
        value = self.varint()
        return (value >> 1) ^ -(value & 1)

    def take(self, size: int) -> bytes:
        if self.at + size > len(self.raw):
            raise ValueError("a field runs past the footer")
        self.at += size
        return self.raw[self.at - size : self.at]

    def count(self, size: int) -> int:
        if size > len(self.raw) - self.at:  # each element takes a byte at least
            raise ValueError("more elements than bytes")
        return size

    def struct(self, depth: int) -> dict[int, Any]:
        fields: dict[int, Any] = {}
        field = 0
        while (head := self.byte()) != 0:
            field = field + (head >> 4) if head >> 4 else self.zigzag()
            fields[field] = self.value(head & 0x0F, depth, in_struct=True)
        return fields

    def value(self, kind: int, depth: int, in_struct: bool = False) -> Any:
        if depth > 16:
            raise ValueError("nested too deep")
        if kind in (1, 2):  # a boolean: the type itself in a struct, a byte in a list
            return kind == 1 if in_struct else self.byte() == 1
        if kind == 3:
            return self.byte()
        if kind in (4, 5, 6):
            return self.zigzag()
        if kind == 7:
            return self.take(8)
        if kind == 8:
            return self.take(self.varint())
        if kind in (9, 10):
            head = self.byte()
            size = self.count(self.varint() if head >> 4 == 15 else head >> 4)
            return [self.value(head & 0x0F, depth + 1) for _ in range(size)]
        if kind == 11:
            size = self.count(self.varint())
            kinds = self.byte() if size else 0
            return [
                (self.value(kinds >> 4, depth + 1), self.value(kinds & 0x0F, depth + 1))
                for _ in range(size)
            ]
        if kind == 12:
            return self.struct(depth + 1)
        raise ValueError(f"unknown compact type {kind}")
