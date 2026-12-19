"""Reading datasets: the file of an id, its rows, its facts, a cut of it and a preview.

``services.data`` re-exports every name here; the writers stay there.
"""

from __future__ import annotations

import hashlib
import io
import itertools
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from vector_trading import _core
from vector_trading.errors import ConfigError, DataError
from vector_trading.intervals import label as interval_label
from vector_trading.lazy import polars as pl
from vector_trading.services import data_cache, data_errors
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


def _read(path: Path, shown: Path | None = None) -> pl.DataFrame:
    """Read ``path`` as the dataset file ``shown`` (its type and the name in errors)."""
    shown = shown or path
    try:
        if shown.suffix == ".parquet":
            # One read of the whole file: Polars opens a path twice (footer, then data), and a
            # live feed may replace the file in between.
            return pl.read_parquet(io.BytesIO(path.read_bytes()))
        frame = pl.read_csv(path)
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


def fingerprint_file(path: Path) -> str:
    """``"vt1:" + sha256`` of the file, or of its size and its first and last 64 MiB when it
    is over 256 MiB (Spec 14 section 5). The size enters as 8 big-endian bytes."""
    digest = hashlib.sha256()
    size = path.stat().st_size
    with path.open("rb") as handle:
        if size <= WHOLE_FILE_LIMIT:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        else:
            digest.update(size.to_bytes(8, "big"))
            digest.update(handle.read(END_BYTES))
            handle.seek(size - END_BYTES)
            digest.update(handle.read(END_BYTES))
    return "vt1:" + digest.hexdigest()


def _utc_ns(column: pl.Series) -> list[int]:
    return [int(v) for v in _utc_ns_column(column).to_list()]


def to_panel(frame: pl.DataFrame, interval: str | None = None) -> Any:
    """Convert a polars frame to the Rust ``DataFrame`` (validated and sorted there)."""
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
    return _core._panel_from_columns(columns, interval=interval)


def dataset_info(settings: Settings, dataset_id: str) -> dict[str, Any]:
    """Facts about a dataset: rows, symbols, interval, period, size and fingerprint."""
    path = _path(settings, dataset_id)
    return _facts(dataset_id, path, path)


def _footer_agrees(path: Path, meta: dict[str, Any]) -> bool:
    """Whether the footer of a Parquet file has the rows and columns its sidecar records."""
    try:
        scan = pl.scan_parquet(path, glob=False, hive_partitioning=False)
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
    yet written. A Parquet file with a current sidecar has no row read (Spec 27 section 11.6)."""
    from vector_trading.services import dataset_meta

    status = path.stat()
    recorded = dataset_meta.current(path, status) if path == shown else None
    quick = recorded if path.suffix == ".parquet" else None
    if quick and not _footer_agrees(path, quick):
        recorded = quick = None
    frame = None if quick else _read(path, shown)
    missing = [c for c in REQUIRED if frame is not None and c not in frame.columns]
    info: dict[str, Any] = {
        "id": dataset_id,
        "file": shown.name,
        "size_bytes": status.st_size,
        "modified": _iso(status.st_mtime_ns),
        "fingerprint": recorded["fingerprint"] if recorded else fingerprint_file(path),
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
    info["symbols"] = sorted(frame["symbol"].cast(pl.String).unique().to_list())
    info["start"] = _iso(min(ns))
    info["end"] = _iso(max(ns))
    info["interval"] = interval_of(frame)
    return info


def interval_of(frame: pl.DataFrame) -> str | None:
    """The bar size the times of the first symbol show (their smallest step), or ``None``."""
    if not {"datetime", "symbol"} <= set(frame.columns):
        return None
    symbol = frame["symbol"].cast(pl.String)
    one = frame.filter(symbol == symbol.drop_nulls().min())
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
            mask &= key >= int(_at(start).timestamp() * 1e9)
        if end:
            mask &= key <= int(_at(end).timestamp() * 1e9)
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
) -> Any:
    """The dataset as a Rust ``DataFrame``, read through the data cache. Each call gets its own
    copy (columns shared), so what an alpha writes never reaches a later caller."""
    path = _path(settings, dataset_id)
    first, last = (_at(text) if text else None for text in (start, end))
    try:
        panel = data_cache.load(path, symbols or None, first, last)
    except DataError as exc:
        if "python_only" in exc.details:  # a type only Python's Polars holds
            panel = to_panel(read_frame(settings, dataset_id, symbols, start, end))
        elif path.suffix == ".csv" and str(exc).startswith(_MIXED_TIMES):
            panel = _mixed_times(exc, settings, dataset_id, symbols, start, end)
        else:
            raise
    return panel.slice_time()


#: How the Rust read starts its error for text times that are not of one format.
_MIXED_TIMES = "cannot read column 'datetime' as times"


def _mixed_times(
    refused: DataError,
    settings: Settings,
    dataset_id: str,
    symbols: list[str] | None,
    start: str | None,
    end: str | None,
) -> Any:
    """The panel of a CSV whose times the Rust read refused, read here cell by cell; when this
    read fails too, the Rust error stands."""
    try:
        return to_panel(read_frame(settings, dataset_id, symbols, start, end))
    except Exception:
        raise refused from None


def _at(text: str) -> datetime:
    """A ``start`` or ``end`` as written; without an offset it is local time."""
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC)


def preview(settings: Settings, dataset_id: str, symbol: str | None, limit: int) -> dict[str, Any]:
    """The first ``limit`` rows (of one symbol if given) as column lists."""
    frame = read_frame(settings, dataset_id, [symbol] if symbol else None)
    head = frame.head(max(1, min(limit, 1000)))
    return {"columns": head.columns, "rows": head.rows(), "total": frame.height}
