"""Datasets: Parquet and CSV panels in the data directory (Spec 14, simplified).

A dataset is ``{id}.parquet`` or ``{id}.csv`` with ``datetime``, ``symbol``, ``open``, ``high``,
``low``, ``close`` and ``volume`` (bar end in UTC). Rust reads it; writers take :func:`locked`.
"""

from __future__ import annotations

import hashlib
import io
import itertools
import logging
import math
import os
import random
import re
import stat
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any, cast

import polars as pl

from vector_trading import _core
from vector_trading.errors import ConfigError, DataError
from vector_trading.intervals import INTERVAL_SECONDS
from vector_trading.intervals import label as interval_label
from vector_trading.services import data_cache
from vector_trading.services.settings import Settings

log = logging.getLogger(__name__)

# A path starts at a word boundary and is read in one pass (no backtracking), so a long run of
# slashes in an error text cannot make the scrub slow.
_PATH_RE = re.compile(r"(?<![^\s'\"(:=\[])(?:\.\.\.|/)(?:[^\s'\"/]*+/)++(?P<name>[^\s/'\")]+)")


def plain(reason: object) -> str:
    """The text of an error as a page may show it: a path of this machine shrinks to the file
    name, so no folder of the server's home leaves in a message (the log has the whole error)."""
    text = str(reason).replace(" (set POLARS_VERBOSE=1 to see full path)", "")
    return _PATH_RE.sub(lambda found: found["name"], text)


ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
SAMPLE_GENERATOR = "geometric-random-walk"
REQUIRED = ["datetime", "symbol", "open", "high", "low", "close", "volume"]
INTERVALS = INTERVAL_SECONDS
_SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "ADAUSDT", "DOGEUSDT", "LTCUSDT"]


def _migrate(settings: Settings) -> None:
    """Bring a home of an earlier version up to date before its datasets are used."""
    from vector_trading.services import data_migrate

    data_migrate.ensure(settings)


def _path(settings: Settings, dataset_id: str) -> Path:
    _migrate(settings)
    if not ID_RE.match(dataset_id):
        raise ConfigError(
            f"dataset id '{dataset_id}' is invalid. Use letters, digits, '_', '-' or '.', "
            "starting with a letter or digit."
        )
    for suffix in (".parquet", ".csv"):
        candidate = settings.data_dir / f"{dataset_id}{suffix}"
        if candidate.is_file():
            return candidate
    # The folder is the server's own: the log has it, the message a page shows does not.
    log.info("dataset %r was not found in %s", dataset_id, settings.data_dir)
    raise DataError(f"dataset '{dataset_id}' was not found.")


def write_parquet_atomic(frame: pl.DataFrame, target: Path) -> None:
    """Write ``frame`` to ``target`` so that a reader sees the old file or the new one, never a
    half-written one (a live feed rewrites a dataset while the list and the UI read it)."""
    temp = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        frame.write_parquet(temp)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def write_text_atomic(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` so that a reader sees the old text or the new one, never an
    empty or half-written file (a live feed rewrites a dataset's sidecar while the list reads
    it, and a sidecar that does not parse reads as "not live")."""
    temp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        temp.write_text(text)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


LOCK_WAIT_S = 30.0
_HELD = threading.local()


@contextmanager
def locked(target: Path) -> Iterator[None]:
    """The dataset's writer lock across processes, ``.lock/<id>.lock``; reentrant per thread."""
    path = target.parent / ".lock" / f"{target.stem}.lock"
    held: set[Path] = _HELD.__dict__.setdefault("paths", set())
    if path in held:
        yield
        return
    with _core.FileLock(str(path), LOCK_WAIT_S):
        held.add(path)
        try:
            yield
        finally:
            held.discard(path)
            data_cache.forget(target)  # what this writer wrote is read again


def _read(path: Path, shown: Path | None = None) -> pl.DataFrame:
    """Read ``path`` as the dataset file ``shown`` (its type and the name in errors)."""
    shown = shown or path
    try:
        if shown.suffix == ".parquet":
            # One read of the whole file: Polars opens a path twice (footer, then data), and a
            # live feed may replace the file in between.
            return pl.read_parquet(io.BytesIO(path.read_bytes()))
        return pl.read_csv(path)
    except Exception as exc:
        log.info("cannot read %s: %s", path, exc)
        raise DataError(
            f"cannot read {shown.name}: {plain(exc)}. Check that it is a valid file."
        ) from exc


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


def panel_problems(frame: pl.DataFrame, profile: Any = None) -> list[dict[str, Any]]:
    """Every error and warning of a raw panel by the Rust rules (Spec 14, section 4).

    Each problem is ``{rule, severity, symbol, datetime, message}``, errors first. The calendar
    warnings run only with a ``profile``. The columns are only converted here: a datetime column
    becomes UTC nanoseconds (naive means UTC, as in ``to_panel``), the symbol and any column that
    is neither numeric nor text become text, so that the Rust rules see every cell.
    """
    columns: dict[str, list[Any]] = {}
    for name in [*REQUIRED, "adj_factor"]:
        if name not in frame.columns:
            continue
        column = frame[name]
        if isinstance(column.dtype, pl.Datetime):
            if column.dtype.time_zone is None:
                column = column.dt.replace_time_zone("UTC")
            columns[name] = column.dt.epoch("ns").to_list()
        elif name == "symbol" or not (column.dtype.is_numeric() or column.dtype == pl.String):
            columns[name] = column.cast(pl.String, strict=False).to_list()
        else:
            columns[name] = column.to_list()
    return list(_core.panel_problems(columns, profile))


def warning_lines(problems: list[dict[str, Any]]) -> list[str]:
    """One line per warning rule: the rule, how many bars it flags and the first message."""
    by_rule: dict[str, list[dict[str, Any]]] = {}
    for problem in problems:
        if problem["severity"] == "warning":
            by_rule.setdefault(problem["rule"], []).append(problem)
    return [
        f"Warning: {rule}: {len(found)} found; first: {found[0]['message']}"
        for rule, found in by_rule.items()
    ]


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
        if path.suffix not in (".parquet", ".csv") or not ID_RE.match(path.stem):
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


#: The data cache (Spec 27 section 12), by the name callers empty it with: ``_PANELS.clear()``.
_PANELS = data_cache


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
        if "python_only" not in exc.details:  # else a type only Python's Polars holds
            raise
        panel = to_panel(read_frame(settings, dataset_id, symbols, start, end))
    return panel.slice_time()


def _at(text: str) -> datetime:
    """A ``start`` or ``end`` as written; without an offset it is local time."""
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC)


def preview(settings: Settings, dataset_id: str, symbol: str | None, limit: int) -> dict[str, Any]:
    """The first ``limit`` rows (of one symbol if given) as column lists."""
    frame = read_frame(settings, dataset_id, [symbol] if symbol else None)
    head = frame.head(max(1, min(limit, 1000)))
    return {"columns": head.columns, "rows": head.rows(), "total": frame.height}


def bars(
    settings: Settings,
    dataset_id: str,
    symbol: str,
    start: str | None = None,
    end: str | None = None,
    max_points: int = 2000,
) -> dict[str, list[Any]]:
    """OHLCV of one symbol for a chart, thinned to at most ``max_points`` by taking, per bucket,
    the first open, the highest high, the lowest low, the last close and the summed volume."""
    frame = read_frame(settings, dataset_id, [symbol], start, end).sort("datetime")
    ns = _utc_ns(frame["datetime"])
    n = frame.height
    step = max(1, math.ceil(n / max(10, max_points)))
    out: dict[str, list[Any]] = {
        k: [] for k in ("datetime", "open", "high", "low", "close", "volume")
    }
    o, h, lo, c, v = (frame[k].to_list() for k in ("open", "high", "low", "close", "volume"))
    for i in range(0, n, step):
        j = min(n, i + step)
        out["datetime"].append(_iso(ns[j - 1]))
        out["open"].append(o[i])
        out["high"].append(max(h[i:j]))
        out["low"].append(min(lo[i:j]))
        out["close"].append(c[j - 1])
        out["volume"].append(sum(v[i:j]))
    return out


def generate_sample(
    settings: Settings,
    dataset_id: str = "sample_panel",
    symbols: int = 5,
    bars_per_symbol: int = 1500,
    interval: str = "60m",
    seed: int = 7,
) -> dict[str, Any]:
    """Write a reproducible synthetic panel (geometric random walks with volatility regimes)."""
    if interval not in INTERVALS:
        raise ConfigError(
            f"interval '{interval}' is not supported. Use one of {', '.join(INTERVALS)}."
        )
    if not ID_RE.match(dataset_id):
        raise ConfigError(f"dataset id '{dataset_id}' is invalid.")
    if not 1 <= symbols <= len(_SYMBOLS) or not 20 <= bars_per_symbol <= 200_000:
        raise ConfigError(f"symbols must be 1 to {len(_SYMBOLS)} and bars 20 to 200000.")
    from vector_trading.services import dataset_meta

    _migrate(settings)
    rng = random.Random(seed)  # noqa: S311 - synthetic sample data, not security
    step = timedelta(seconds=INTERVALS[interval])
    first = datetime(2024, 1, 1, tzinfo=UTC) + step
    rows: dict[str, list[Any]] = {k: [] for k in REQUIRED}
    for name in _SYMBOLS[:symbols]:
        price = rng.uniform(20, 400)
        drift = rng.uniform(-0.00002, 0.00008)
        vol = rng.uniform(0.003, 0.012)
        for i in range(bars_per_symbol):
            if i % 200 == 0:
                vol = max(0.002, min(0.03, vol * math.exp(rng.gauss(0, 0.3))))
            open_ = price
            price = open_ * math.exp(drift + vol * rng.gauss(0, 1))
            high = max(open_, price) * (1 + abs(rng.gauss(0, vol / 3)))
            low = min(open_, price) * (1 - abs(rng.gauss(0, vol / 3)))
            rows["datetime"].append(first + step * i)
            rows["symbol"].append(name)
            rows["open"].append(open_)
            rows["high"].append(high)
            rows["low"].append(low)
            rows["close"].append(price)
            rows["volume"].append(rng.uniform(500, 5000) * (1 + 10 * abs(price / open_ - 1)))
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    frame = pl.DataFrame(rows).with_columns(pl.col("datetime").cast(pl.Datetime("ns", "UTC")))
    dataset_meta.save(
        settings.data_dir / f"{dataset_id}.parquet",
        frame,
        dataset_meta.sample(SAMPLE_GENERATOR, seed, _SYMBOLS[:symbols], interval=interval),
    )
    return dataset_info(settings, dataset_id)


def save_upload(
    settings: Settings,
    dataset_id: str,
    filename: str,
    content: bytes,
    source: str | None = None,
    market: str | None = None,
    carried: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Store an uploaded Parquet or CSV file after checking that the loader accepts it.

    The file is written and checked as a temporary next to the dataset and then renamed over it,
    so a failing import leaves a dataset of the same id as it was. A symlinked dataset stays a
    link: the file it points to is replaced. The file keeps an existing file's mode; a new one
    gets the umask's. A dataset file that a direct write could not open is refused first.

    ``source`` and ``market`` state the venue of the bars (Spec 27 section 10.4); the sidecar
    is written after the file; ``carried`` is read from a sidecar beside it (section 11.7)."""
    from vector_trading.services import data_export, dataset_meta

    dataset_meta.check_venue(source, market)
    suffix = Path(filename).suffix.lower()
    if suffix not in (".parquet", ".csv"):
        raise DataError(
            f"'{filename}' is not a Parquet or CSV file. Upload a .parquet or .csv file."
        )
    if not ID_RE.match(dataset_id):
        raise ConfigError(f"dataset id '{dataset_id}' is invalid.")
    if len(content) > settings.max_upload_mb * 1_000_000:
        raise DataError(f"the file is larger than {settings.max_upload_mb} MB.")
    _migrate(settings)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    target = settings.data_dir / f"{dataset_id}{suffix}"
    final = Path(os.path.realpath(target)) if target.is_symlink() else target
    temp = final.with_name(f".{final.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    shadowed = suffix == ".csv" and (settings.data_dir / f"{dataset_id}.parquet").is_file()
    sidecar = dataset_meta.sidecar_path(target)
    meta_temp = dataset_meta.temporary(sidecar)
    _writable(target)
    if not shadowed and sidecar.exists() and not sidecar.is_file():
        raise DataError(f"'{sidecar.name}' is not a regular file. Remove it or use another id.")
    try:
        _write_new(temp, content, final)
        frame = _read(temp, target)
        to_panel(frame)
        # The facts and the sidecar are made before the rename, so nothing that can fail runs
        # after the old file is gone. A CSV beside a Parquet of the same id is shadowed by it:
        # the facts and the sidecar are then the Parquet's.
        if shadowed:
            info = dataset_info(settings, dataset_id)
        else:
            describe = partial(data_export.kept, carried) if carried else dataset_meta.imported
            described = describe(
                Path(filename.replace("\\", "/")).name,
                dataset_meta.symbols_of(frame),
                interval=interval_of(frame),
                source=source,
                market=market,
            )
            meta = dataset_meta.build(dataset_id, temp, frame, described)
            meta_temp.write_text(dataset_meta.encode(meta), encoding="utf-8")
            info = _facts(dataset_id, temp, target, described)
        with locked(target):  # the file and its sidecar change together, one writer at a time
            os.replace(temp, final)
            if not shadowed:
                os.replace(meta_temp, sidecar)
    except OSError as exc:
        if exc.filename != str(temp):
            raise
        # Name the dataset file, as a direct write of it would, not the temporary.
        raise type(exc)(exc.errno, exc.strerror, str(target)) from exc
    finally:
        temp.unlink(missing_ok=True)
        meta_temp.unlink(missing_ok=True)
    return info


def _writable(target: Path) -> None:
    """Refuse, before anything is written, what a direct write of ``target`` refused: a
    read-only, immutable or append-only file, a symlink loop, a directory. The file is opened
    for writing but not truncated; a dangling link is allowed (the write created its file)."""
    if not os.path.lexists(target):
        return
    try:
        handle = os.open(target, os.O_WRONLY | os.O_NONBLOCK)
    except FileNotFoundError:
        return
    try:
        regular = stat.S_ISREG(os.fstat(handle).st_mode)
    finally:
        os.close(handle)
    if not regular:
        raise DataError(f"'{target.name}' is not a regular file. Remove it or use another id.")


def _write_new(temp: Path, content: bytes, final: Path) -> None:
    """Write ``content`` to the new file ``temp`` with the mode of ``final`` if it exists, else
    the umask's (as a direct write of ``final`` would give)."""
    temp.unlink(missing_ok=True)  # a leftover of a killed import with this process id
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    with os.fdopen(os.open(temp, flags, 0o666), "wb") as handle:
        if final.exists():
            os.fchmod(handle.fileno(), stat.S_IMODE(final.stat().st_mode))
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())


def delete_dataset(settings: Settings, dataset_id: str) -> None:
    """Remove a dataset file and its sidecar."""
    from vector_trading.services import dataset_meta

    with locked(_path(settings, dataset_id)):
        path = _path(settings, dataset_id)  # as it is now that no writer is at it
        path.unlink()
        sidecar = dataset_meta.sidecar_path(path)
        if sidecar.is_file():
            sidecar.unlink()
