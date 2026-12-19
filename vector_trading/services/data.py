"""Datasets: Parquet and CSV panels in the data directory (Spec 14, simplified).

A dataset is ``{id}.parquet`` or ``{id}.csv`` with ``datetime``, ``symbol``, ``open``, ``high``,
``low``, ``close`` and ``volume`` (bar end in UTC). Rust reads it; writers take :func:`locked`.
Reading and preview live in ``data_read`` and the chart bars in ``data_bars``; their names are
re-exported here.
"""

from __future__ import annotations

import math
import os
import random
import stat
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

from vector_trading import _core
from vector_trading.errors import ConfigError, DataError
from vector_trading.intervals import INTERVAL_SECONDS
from vector_trading.lazy import polars as pl
from vector_trading.services import data_cache
from vector_trading.services.data_bars import bars as bars
from vector_trading.services.data_read import END_BYTES as END_BYTES
from vector_trading.services.data_read import ID_RE as ID_RE
from vector_trading.services.data_read import REQUIRED as REQUIRED
from vector_trading.services.data_read import WHOLE_FILE_LIMIT as WHOLE_FILE_LIMIT
from vector_trading.services.data_read import _at as _at
from vector_trading.services.data_read import _facts as _facts
from vector_trading.services.data_read import _footer_agrees as _footer_agrees
from vector_trading.services.data_read import _iso as _iso
from vector_trading.services.data_read import _migrate as _migrate
from vector_trading.services.data_read import _path as _path
from vector_trading.services.data_read import _read as _read
from vector_trading.services.data_read import _utc_ns as _utc_ns
from vector_trading.services.data_read import _utc_ns_column as _utc_ns_column
from vector_trading.services.data_read import dataset_info as dataset_info
from vector_trading.services.data_read import fingerprint_file as fingerprint_file
from vector_trading.services.data_read import interval_of as interval_of
from vector_trading.services.data_read import iso_range as iso_range
from vector_trading.services.data_read import list_datasets as list_datasets
from vector_trading.services.data_read import load_panel as load_panel
from vector_trading.services.data_read import preview as preview
from vector_trading.services.data_read import read_frame as read_frame
from vector_trading.services.data_read import to_panel as to_panel
from vector_trading.services.settings import Settings

SAMPLE_GENERATOR = "geometric-random-walk"
INTERVALS = INTERVAL_SECONDS
_SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "ADAUSDT", "DOGEUSDT", "LTCUSDT"]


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


#: The data cache (Spec 27 section 12), by the name callers empty it with: ``_PANELS.clear()``.
_PANELS = data_cache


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
    if not ID_RE.fullmatch(dataset_id):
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
    if not ID_RE.fullmatch(dataset_id):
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
