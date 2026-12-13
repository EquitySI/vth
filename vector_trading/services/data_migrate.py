"""The one-time move of a home to the ``vt.dataset.v2`` format (Spec 27 section 10.7 item 6).

It re-stamps the Vietnamese daily bars from 08:00 to 07:45 UTC (of every market whose close is
14:45; UPCOM closes at 15:00 and keeps 08:00), in the OHLCV store's ``1d`` files and in the
datasets whose sidecar names ``dnse`` or ``vietnam`` at ``1d``, and writes a ``vt.dataset.v2``
sidecar for every dataset that has none. The first use of the datasets runs it;
a marker file in the data directory stops it from running again. A data directory that holds
nothing yet gets the marker at once.

Locks (Spec 27 section 11.5): the migration's own lock comes first. Under it, one at a time, it
takes the store's lock of a daily file or the writer lock of a dataset, around the read and the
rewrite. Nothing that holds one of those two waits for the migration, so no two processes can wait
for each other. A lock another writer keeps too long leaves that file as it was and the migration
unmarked.

Every file is replaced atomically, a dataset's Parquet file before its sidecar, and a sidecar
that is already ``vt.dataset.v2`` is never touched again, so a run that was interrupted can run
again. A file that cannot be read is reported and left as it was; the marker is then not written,
and the next start tries those files again.
"""

from __future__ import annotations

import io
import json
import logging
import os
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl

from vector_trading import _core
from vector_trading.errors import DataError
from vector_trading.services import data as data_service
from vector_trading.services import dataset_meta
from vector_trading.services.settings import Settings

log = logging.getLogger("vector_trading.data_migrate")

MARKER = ".dataset-v2.json"
VIETNAMESE = ("dnse", "vietnam")
#: A daily bar of an earlier version ended at 08:00 UTC, 15 minutes after the close.
OLD_END = pl.duration(hours=8)
SHIFT = pl.duration(minutes=15)
SHIFT_SECONDS = 900.0
LOCK_WAIT_SECONDS = 120.0

_DONE: set[Path] = set()  # data directories this process need not look at again
_MUTEX = threading.Lock()
_RUNNING = threading.local()


def ensure(settings: Settings) -> None:
    """Run the migration of this home if it has not run. Never raises: a caller reads its
    datasets either way, and what could not be migrated is logged."""
    data_dir = settings.data_dir
    if data_dir in _DONE or getattr(_RUNNING, "on", False):
        return
    # A thread that holds a dataset lock never waits for the migration, which may want that lock.
    # It ran, or was tried, before the lock was taken.
    if getattr(data_service._HELD, "paths", None):
        return
    with _MUTEX:
        if data_dir in _DONE:
            return
        try:
            if (data_dir / MARKER).is_file():
                _DONE.add(data_dir)
            elif _holds_data(data_dir):
                _locked_run(settings)
            else:
                if data_dir.is_dir():  # a home that starts on this version needs no move
                    _write_marker(data_dir / MARKER, {"store": [], "restamped": []})
                _DONE.add(data_dir)
        except Exception:
            log.warning("the dataset migration of %s failed", data_dir, exc_info=True)
            _DONE.add(data_dir)


def _holds_data(data_dir: Path) -> bool:
    return data_dir.is_dir() and ((data_dir / "store").is_dir() or bool(_datasets(data_dir)))


def _locked_run(settings: Settings) -> None:
    """:func:`run` while no other process runs it."""
    from vector_trading.services.bots._lock import FileLock

    lock = FileLock(settings.home / "locks" / "datasets.lock")
    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    while not lock.try_acquire():
        if time.monotonic() > deadline:
            log.warning("another process is still migrating the datasets of %s", settings.data_dir)
            return
        time.sleep(0.1)
    _RUNNING.on = True
    try:
        if not (settings.data_dir / MARKER).is_file():
            run(settings)
        _DONE.add(settings.data_dir)
    finally:
        _RUNNING.on = False
        lock.release()


def run(settings: Settings) -> dict[str, list[str]]:
    """Migrate the data directory and say what was done: the store files and datasets
    re-stamped, the datasets given a sidecar, and the files left as they were."""
    report: dict[str, list[str]] = {"store": [], "restamped": [], "described": [], "problems": []}
    series = _store(settings, report)
    for data_file in _datasets(settings.data_dir):
        try:
            with data_service.locked(data_file):  # no other writer between the read and the write
                _dataset(data_file, series, report)
        except Exception as exc:
            _problem(report, data_file.name, exc)
    if not report["problems"]:
        _write_marker(settings.data_dir / MARKER, report)
    return report


def _problem(report: dict[str, list[str]], name: str, exc: Exception) -> None:
    log.warning("could not migrate %s, it is left as it was: %s", name, exc)
    report["problems"].append(f"{name}: {exc}")


def _write_marker(marker: Path, report: dict[str, list[str]]) -> None:
    done = {
        "schema": "vt.dataset.v2",
        "migrated": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "store": report["store"],
        "restamped": report["restamped"],
    }
    data_service.write_text_atomic(marker, json.dumps(done, indent=2))


def _datasets(data_dir: Path) -> list[Path]:
    """The data file of every dataset (a Parquet file shadows a CSV of the same id)."""
    found: dict[str, Path] = {}
    for suffix in (".csv", ".parquet"):
        for path in sorted(data_dir.glob(f"*{suffix}")):
            # a regular file only: reading a pipe left in the folder would never end
            if data_service.ID_RE.match(path.stem) and path.is_file():
                found[path.stem] = path
    return [found[name] for name in sorted(found)]


def _moved_markets() -> set[tuple[str, str]]:
    """``(source, market)`` of the markets whose daily bars an earlier version ended too late."""
    from vector_trading.services.sources import known_closes
    from vector_trading.services.sources.base import VN_CLOSE

    return {
        (source, market)
        for (source, market), (_, close) in known_closes().items()
        if source in VIETNAMESE and close == VN_CLOSE
    }


def _shifted(frame: pl.DataFrame, moving: pl.Expr, keys: list[str]) -> pl.DataFrame | None:
    """``frame`` with the rows ``moving`` names, when they end at 08:00 UTC, moved to 07:45; of
    a moved row and one already at 07:45, the latter stays. ``None`` when no row moves."""
    when = pl.col("datetime")
    old = moving & ((when - when.dt.truncate("1d")) == OLD_END)
    marked = frame.with_columns(old.alias("__moved"))
    if not marked["__moved"].any():
        return None
    return (
        marked.with_columns(
            pl.when(pl.col("__moved")).then(when - SHIFT).otherwise(when).alias("datetime")
        )
        .sort("__moved", maintain_order=True)
        .unique(subset=keys, keep="first", maintain_order=True)
        .drop("__moved")
    )


# ---- the OHLCV store ---------------------------------------------------------------------------


def _store(settings: Settings, report: dict[str, list[str]]) -> dict[Any, Any]:
    """Re-stamp the store's daily files; returns its series for the panels' sidecars."""
    from vector_trading.services import ohlcv

    root = settings.data_dir / ohlcv.STORE
    if not root.is_dir():
        return {}
    try:
        # reading the catalog first moves the single-file store of earlier versions into
        # its daily and yearly files
        ohlcv.open_store(settings).catalog()
    except Exception as exc:
        _problem(report, ohlcv.STORE, exc)
    for path in sorted((root / "1d").glob("*.parquet")):
        try:
            if _store_file(path):
                report["store"].append(path.name)
                log.warning("re-stamped the Vietnamese daily bars of store/1d/%s", path.name)
        except Exception as exc:
            _problem(report, f"store/1d/{path.name}", exc)
    try:
        return dict(ohlcv.series_of(ohlcv.open_store(settings).catalog()))
    except Exception:  # reported above: the panels' sidecars then lack their scales
        return {}


def _store_file(path: Path) -> bool:
    """Re-stamp one daily file of the store, under the lock the store's own writers take for it."""
    lock = path.parent.parent / ".lock" / f"1d-{path.stem}.lock"
    with _core.FileLock(str(lock), data_service.LOCK_WAIT_S):
        return _restamp_store_file(path)


def _restamp_store_file(path: Path) -> bool:
    frame = pl.read_parquet(io.BytesIO(path.read_bytes()))
    theirs = pl.any_horizontal(
        (pl.col("source") == source) & (pl.col("market") == market)
        for source, market in sorted(_moved_markets())
    )
    moved = _shifted(frame, theirs, ["source", "market", "symbol", "datetime"])
    if moved is None:
        return False
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        # the order and layout of the Rust store
        moved.sort(["datetime", "source", "market", "symbol"]).write_parquet(
            temp, compression="zstd", row_group_size=100_000
        )
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return True


# ---- datasets ----------------------------------------------------------------------------------


def _dataset(data_file: Path, series: dict[Any, Any], report: dict[str, list[str]]) -> None:
    from vector_trading.services import downloads

    raw = dataset_meta.load_raw(dataset_meta.sidecar_path(data_file))
    if raw is not None and "schema" in raw:
        dataset_meta.identity(data_file)  # reports a sidecar that is not whole
        return
    frame = data_service._read(data_file)
    described = dataset_meta.identity(data_file, frame, series=series)
    moved = None
    if raw is not None and data_file.suffix == ".parquet":
        moved = _restamped(downloads._utc(frame), raw)
    modified = dataset_meta.stamp(datetime.fromtimestamp(data_file.stat().st_mtime, UTC))
    created = described.get("created") or described.get("updated") or modified
    if moved is None:
        updated = described.get("updated") or modified
        dataset_meta.write(data_file, frame, described, created=created, updated=updated)
    else:
        data_service.to_panel(moved)  # never store a panel the engine would reject
        dataset_meta.save(data_file, moved, described, created=created)
        report["restamped"].append(data_file.stem)
        log.warning("re-stamped the Vietnamese daily bars of dataset %s", data_file.stem)
    report["described"].append(data_file.stem)
    log.info("wrote the sidecar of dataset %s", data_file.stem)


def _restamped(frame: pl.DataFrame, raw: dict[str, Any]) -> pl.DataFrame | None:
    """The rows of a dataset with an older sidecar, re-stamped, or ``None`` when none moves.
    A merge names no source in its sidecar and is left as it is."""
    if "ohlcv" in raw:
        return _restamped_panel(frame, raw)
    if "merged_from" in raw or raw.get("interval") != "1d":
        return None
    theirs = _moved_markets()
    legs = raw.get("legs")
    if legs:
        names = [
            name
            for leg in legs
            if (leg["source"], leg["market"]) in theirs
            for name in leg["assigned_symbols"]
        ]
    elif (raw.get("source"), raw.get("market")) in theirs:
        renames = raw.get("symbol_map") or {}
        names = [renames.get(s, s) for s in raw["symbols"]]
    else:
        return None
    moved = _shifted(frame, pl.col("symbol").is_in(names), ["symbol", "datetime"])
    return None if moved is None else moved.sort(["symbol", "datetime"])


def _restamped_panel(frame: pl.DataFrame, raw: dict[str, Any]) -> pl.DataFrame | None:
    """A saved selection of daily bars. With a clock (``align_to``), the rows are on the
    clock's bar ends and ``age_s`` says how old each stamped bar is."""
    instruments = raw.get("instruments") or []
    selection = raw["ohlcv"]
    interval = selection.get("interval") or (instruments[0]["read_at"] if instruments else None)
    theirs = _moved_markets()
    vietnamese = [
        i["instrument"]
        for i in instruments
        if (i["source"], i["market"]) in theirs and i["read_at"] == "1d"
    ]
    if interval != "1d" or not vietnamese:
        return None
    asked = str(selection.get("align_to") or "").strip()
    names = [i["instrument"] for i in instruments]
    clock = next((n for n in (asked, asked.upper()) if n in names), None)
    keys = ["symbol", "datetime"]
    own = pl.col("symbol").is_in(vietnamese)
    if clock is None:
        moved = _shifted(frame, own, keys)
    elif clock not in vietnamese:
        return None  # the rows are another market's bar ends: none of them moves
    else:
        moved = _shifted(frame, pl.lit(True), keys)
        if moved is not None and "age_s" in moved.columns:
            other = ~own
            younger = pl.when(other).then(pl.col("age_s") - SHIFT_SECONDS)
            moved = moved.with_columns(younger.otherwise(pl.col("age_s")).alias("age_s"))
            if moved.filter(pl.col("age_s") < 0).height:
                raise DataError(
                    "a bar stamped on the clock closed after 07:45 UTC; save the selection "
                    "again from the store"
                )
    return None if moved is None else moved.sort(keys)


# ---- the sidecars of earlier versions ---------------------------------------------------------


def _old_download(raw: dict[str, Any]) -> dict[str, Any]:
    legs = raw.get("legs")
    if not legs:
        symbols = list(raw["symbols"])
        names = raw.get("symbol_map") or {}
        legs = [
            {
                "source": raw["source"],
                "market": raw["market"],
                "scale": raw.get("scale"),
                "symbols": symbols,
                "assigned_symbols": [names.get(s, s) for s in symbols],
            }
        ]
    request = raw.get("request") or {}
    return dataset_meta.download(
        legs,
        interval=raw["interval"],
        request={
            "start": dataset_meta.stamp_text(request.get("start")),
            "end": dataset_meta.stamp_text(request.get("end")),
            "symbols": list(request.get("symbols") or []),
        },
        skipped=list(raw.get("skipped") or []),
        live=bool(raw.get("live")),
    )


def older(
    raw: dict[str, Any],
    data_file: Path,
    frame: pl.DataFrame,
    series: dataset_meta.Series,
    seen: frozenset[str],
) -> dict[str, Any]:
    """An older sidecar as the v2 description of the file."""
    if "merged_from" in raw:
        inputs = list(raw["merged_from"])
        renames = raw.get("rename_map") or {}
        known: dict[str, list[dict[str, Any]]] = {}
        for dataset_id in inputs:
            for found in _input_instruments(data_file, dataset_id, series, seen):
                name = renames.get(dataset_id, {}).get(found["name"], found["name"])
                known.setdefault(name, []).append({**found, "name": name})
        instruments = []
        for name in dataset_meta.symbols_of(frame):
            # a name two inputs held on different venues cannot be told apart afterwards
            venues_of = {(i["source"], i["market"]) for i in known.get(name, [])}
            instruments.append(
                known[name][0] if len(venues_of) == 1 else dataset_meta.instrument(name)
            )
        return dataset_meta.merge(
            inputs,
            mode=raw.get("mode", "union"),
            prefer="last",
            rename_map=renames,
            instruments=instruments,
            interval=data_service.interval_of(frame),
        )
    if "ohlcv" in raw:
        selection = raw["ohlcv"]
        summary = list(raw.get("instruments") or [])
        read_at = str(summary[0]["read_at"]) if summary else None
        return dataset_meta.selection_panel(
            selection,
            summary,
            series,
            interval=selection.get("interval") or read_at,
            alpha=raw.get("alpha"),
            recipe_key=raw.get("recipe_key"),
        )
    return _old_download(raw)


def _input_instruments(
    data_file: Path, dataset_id: str, series: dataset_meta.Series, seen: frozenset[str]
) -> list[dict[str, Any]]:
    """The instruments of an input of an old merge, when its files still say them."""
    if dataset_id in seen or not data_service.ID_RE.match(dataset_id):
        return []
    other = data_file.with_name(f"{dataset_id}{data_file.suffix}")
    if not other.is_file():
        return []
    try:
        found = dataset_meta.identity(other, series=series, seen=seen | {dataset_id})
    except DataError:
        return []
    return list(found["instruments"])
