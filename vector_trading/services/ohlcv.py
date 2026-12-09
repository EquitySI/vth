"""The OHLCV store, seen from Python (Spec 27 section 6a).

The store itself is Rust: ``vt-io`` keeps ONE time-major Parquet dataset per bar size, ``1m`` and
``1d``, split into files by day (1m) or year (1d), appends with a tail-only dedupe, and builds
panels (merge of instruments, resample, as-of alignment) on the Polars crate. This module only
carries data across the binding:

* bars go in as column lists (``ingest``, ``ingest_columns``): the buffer of a download or of a
  live feed, no Python table in between;
* a panel comes out as the Rust ``DataFrame`` (its columns are ``Series``) from ``panel``;
* tables for the UI (catalog, query pages, chart bars) come out as columns.

``panel_frame`` and ``select`` return Python Polars frames for the few callers that write a
dataset file or page through rows; they hold no logic of their own.
"""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl

from vector_trading import _core
from vector_trading.errors import ConfigError, DataError
from vector_trading.services import data as data_service
from vector_trading.services import data_migrate, dataset_meta
from vector_trading.services.settings import Settings

STORE = "store"  # a subfolder of the data directory, so it is never listed as a dataset
BARS = ["open", "high", "low", "close", "volume"]
SCHEMA: dict[str, Any] = {
    "datetime": pl.Datetime("ns", "UTC"),
    "source": pl.String,
    "market": pl.String,
    "symbol": pl.String,
    "instrument": pl.String,
    "interval": pl.String,
    "open": pl.Float64,
    "high": pl.Float64,
    "low": pl.Float64,
    "close": pl.Float64,
    "volume": pl.Float64,
    "scale": pl.Float64,
}
_STORES: dict[Path, Any] = {}
_LOCK = threading.Lock()


def store_for(settings: Settings) -> Any:
    """The Rust store of a data directory (one instance per directory: it keeps the newest
    partitions in memory)."""
    data_migrate.ensure(settings)
    return open_store(settings)


def open_store(settings: Settings) -> Any:
    """:func:`store_for` without the migration, for the migration itself."""
    root = settings.data_dir / STORE
    with _LOCK:
        store = _STORES.get(root)
        if store is None:
            store = _STORES[root] = _core.Store(str(root))
        return store


def _prepared(selection: dict[str, Any]) -> dict[str, Any]:
    """A selection with ``start`` and ``end`` as aware datetimes (any ISO form a caller sends)."""
    from vector_trading.services.sources.base import parse_day

    out = dict(selection)
    for key in ("start", "end"):
        value = out.get(key)
        if isinstance(value, str) and value:
            out[key] = parse_day(value, datetime.now(UTC))
    return out


def store_stamp(settings: Settings) -> str:
    """Changes whenever any file of the store changes."""
    return str(store_for(settings).stamp())


# ---- writing ---------------------------------------------------------------------------------


def _columns(frame: pl.DataFrame) -> dict[str, list[Any]]:
    return {
        "datetime": data_service._utc_ns(frame["datetime"]),
        "symbol": frame["symbol"].cast(pl.String).to_list(),
        **{name: frame[name].cast(pl.Float64).to_list() for name in BARS},
    }


def ingest_columns(
    settings: Settings,
    columns: dict[str, list[Any]],
    *,
    source: str,
    market: str,
    interval: str,
    suffix: str = "",
    scale: float | None = None,
) -> int:
    """Upsert bars given as column lists (``datetime`` as UTC nanoseconds or aware datetimes,
    ``symbol``, ``open``..``volume``) into the dataset of their bar size. Returns the number of
    rows that were new or changed; a repeat rewrites nothing. This is the call of the realtime
    buffer: a list of bars goes to Rust without becoming a Python table."""
    return int(
        store_for(settings).ingest(
            columns, source, market, interval, suffix, None if scale is None else float(scale)
        )
    )


def ingest(
    settings: Settings,
    frame: pl.DataFrame,
    *,
    source: str,
    market: str,
    interval: str,
    suffix: str = "",
    scale: float | None = None,
) -> int:
    """Upsert the bars of a download (``datetime, symbol, open..volume``) into the store."""
    return ingest_columns(
        settings,
        _columns(frame),
        source=source,
        market=market,
        interval=interval,
        suffix=suffix,
        scale=scale,
    )


def remove(settings: Settings, selection: dict[str, Any]) -> int:
    """Delete the rows a selection matches. An empty selection is refused: it would wipe all."""
    return int(store_for(settings).remove(_prepared(selection)))


# ---- selecting -------------------------------------------------------------------------------


def _frame(columns: dict[str, list[Any]]) -> pl.DataFrame:
    frame = pl.DataFrame(columns)
    return frame.cast({k: v for k, v in SCHEMA.items() if k in frame.columns})


def select(settings: Settings, selection: dict[str, Any]) -> pl.LazyFrame:
    """The bars a selection matches (every column, including ``interval``) as a lazy frame."""
    columns, _ = store_for(settings).select(_prepared(selection))
    return _frame(columns).lazy()


def _iso(value: Any) -> Any:
    return (
        value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        if isinstance(value, datetime)
        else value
    )


def catalog(settings: Settings) -> dict[str, Any]:
    """What the store holds: one entry per series (instrument and interval), and the distinct
    markets, sources and intervals for filter pickers."""
    columns = store_for(settings).catalog()
    series = _frame(columns) if columns else pl.DataFrame(schema=SCHEMA)
    if series.height:
        series = series.cast({"rows": pl.Int64})

    def counts(column: str) -> list[dict[str, Any]]:
        if series.height == 0:
            return []
        grouped = series.group_by(column).agg(
            pl.col("rows").sum().alias("rows"), pl.col("instrument").n_unique().alias("instruments")
        )
        return [
            {"value": v, "rows": r, "instruments": n}
            for v, r, n in grouped.sort(column).iter_rows()
        ]

    rows = series.to_dicts() if series.height else []
    return {
        "rows": int(series["rows"].sum()) if series.height else 0,
        "series": [{**r, "first": _iso(r["first"]), "last": _iso(r["last"])} for r in rows],
        "markets": counts("market"),
        "sources": counts("source"),
        "intervals": counts("interval"),
    }


def query(
    settings: Settings,
    selection: dict[str, Any],
    *,
    columns: list[str] | None = None,
    sort: str | None = None,
    descending: bool = False,
    offset: int = 0,
    limit: int = 100,
) -> dict[str, Any]:
    """Rows of the store a selection matches, sorted and paged by Rust. ``total`` counts before
    paging."""
    from vector_trading.services import dataset_query

    limit = max(1, min(limit, dataset_query.MAX_LIMIT))
    page, total = store_for(settings).select(
        _prepared(selection), sort, descending, max(0, offset), limit, columns
    )
    return {
        **dataset_query._table(_frame(page)),
        "total": total,
        "offset": max(0, offset),
        "limit": limit,
    }


def bars(
    settings: Settings,
    instrument: str,
    interval: str,
    max_points: int = 600,
    start: str | None = None,
    end: str | None = None,
) -> dict[str, list[Any]]:
    """OHLCV of one instrument for a chart, thinned to at most ``max_points``: per bucket the
    first open, highest high, lowest low, last close and summed volume."""
    selection = {"instruments": [instrument], "interval": interval, "start": start, "end": end}
    page, _ = store_for(settings).select(_prepared(selection), "datetime", False, 0, None, None)
    frame = _frame(page)
    if frame.height == 0:
        raise DataError(
            f"no bars for {instrument} at {interval} in the store. "
            "Check the catalog for what is stored."
        )
    step = max(1, -(-frame.height // max(10, max_points)))
    thin = (
        frame.with_row_index("i")
        .group_by(pl.col("i") // step, maintain_order=True)
        .agg(
            pl.col("datetime").last(),
            pl.col("open").first(),
            pl.col("high").max(),
            pl.col("low").min(),
            pl.col("close").last(),
            pl.col("volume").sum(),
        )
    )
    return {
        "datetime": [_iso(v) for v in thin["datetime"]],
        **{c: thin[c].to_list() for c in BARS},
    }


# ---- panels ----------------------------------------------------------------------------------


def seconds(interval: str) -> int:
    """The length of a bar size in seconds (the Rust table is the authority)."""
    return int(_core.panel_seconds(interval))


def market_closes() -> dict[tuple[str, str], tuple[str, str]]:
    """``(source, market)`` to ``(time zone, close)`` of every market a source serves: where a
    resampled daily bar ends."""
    from vector_trading.services.sources import SOURCES

    return {
        (cls.id, market.id): (market.timezone, market.close)
        for cls in SOURCES.values()
        for market in cls.markets
    }


def panel(settings: Settings, selection: dict[str, Any]) -> tuple[Any, list[dict[str, Any]]]:
    """A selection as a Rust ``DataFrame`` plus one summary row per instrument.

    Several instruments of one dataset merge into one frame (``1m`` of VN30 and ``1m`` of
    VN30F1M). A panel has one bar size, ``interval``: an instrument stored finer is resampled up,
    one stored coarser is stamped on the clock (``align_to``) with its latest closed bar and
    ``age_s``; ``read_at`` names the stored size to read an instrument at."""
    frame, summary = store_for(settings).panel(_prepared(selection), market_closes())
    return frame, [{**r, "first": _iso(r["first"]), "last": _iso(r["last"])} for r in summary]


def to_polars(frame: Any) -> pl.DataFrame:
    """A Rust ``DataFrame`` as a Python Polars frame (for writing a dataset file)."""
    out = pl.DataFrame(frame.head(len(frame)))
    return out.with_columns(pl.col("datetime").cast(SCHEMA["datetime"]))


def panel_frame(
    settings: Settings, selection: dict[str, Any]
) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    """``panel`` with the frame as a Python Polars frame (``datetime, symbol, open..volume`` and,
    when aligned, ``age_s``)."""
    frame, summary = panel(settings, selection)
    return to_polars(frame), summary


def panel_interval(
    frame: pl.DataFrame, summary: list[dict[str, Any]], selection: dict[str, Any]
) -> str:
    """The bar size of a panel: the one asked for, else the one every instrument is stored at."""
    if selection.get("interval"):
        return str(selection["interval"])
    return str(summary[0]["read_at"]) if summary else ""


def series_of(catalog_columns: dict[str, list[Any]]) -> dataset_meta.Series:
    """The store's catalog as ``(source, market, instrument)`` to ``(vendor symbol, scale)``."""
    if not catalog_columns:
        return {}
    keys = ("source", "market", "instrument", "symbol", "scale")
    rows = zip(*(catalog_columns[k] for k in keys), strict=True)
    return {(source, market, name): (vendor, scale) for source, market, name, vendor, scale in rows}


def materialize(
    settings: Settings,
    selection: dict[str, Any],
    save_as: str,
    limit: int = 50,
    *,
    alpha: str | None = None,
    recipe_key: str | None = None,
) -> dict[str, Any]:
    """Save a selection's panel as a dataset any backtest can read, with a provenance sidecar
    that remembers the selection (so the dataset can be rebuilt after a refresh)."""
    from vector_trading.services import dataset_query

    if not data_service.ID_RE.match(save_as):
        raise ConfigError(
            f"dataset id '{save_as}' is invalid. Use letters, digits, '_', '-' or '.', "
            "starting with a letter or digit."
        )
    core_frame, summary = panel(settings, selection)  # validated by Rust
    frame = to_polars(core_frame)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    target = settings.data_dir / f"{save_as}.parquet"
    try:
        previous = dataset_meta.load_raw(dataset_meta.sidecar_path(target)) or {}
    except DataError:
        previous = {}  # the selection is written anew over a sidecar nobody can read
    described = dataset_meta.selection_panel(
        {k: _plain(v) for k, v in selection.items() if v not in (None, [], "")},
        summary,
        series_of(store_for(settings).catalog()),
        interval=panel_interval(frame, summary, selection),
        alpha=alpha,
        recipe_key=recipe_key,
    )
    dataset_meta.save(target, frame, described, created=previous.get("created"))
    data_service._PANELS.clear()
    head = frame.head(max(1, min(limit, 1000)))
    return {
        **dataset_query._table(head),
        "total": frame.height,
        "interval": panel_interval(frame, summary, selection),
        "instruments": summary,
        "saved": data_service.dataset_info(settings, save_as),
    }


def _plain(value: Any) -> Any:
    """A selection value as the sidecar's JSON keeps it."""
    return dataset_meta.stamp(value) if isinstance(value, datetime) else value


def preview(settings: Settings, selection: dict[str, Any], limit: int = 50) -> dict[str, Any]:
    """The panel a selection would give, without saving it."""
    from vector_trading.services import dataset_query

    frame, summary = panel_frame(settings, selection)
    head = frame.head(max(1, min(limit, 1000)))
    return {
        **dataset_query._table(head),
        "total": frame.height,
        "interval": panel_interval(frame, summary, selection),
        "instruments": summary,
        "saved": None,
    }


def build_for_alpha(settings: Settings, alpha: str, recipe: dict[str, Any]) -> str:
    """Build the panel of an alpha's data recipe into the dataset ``data_{alpha}`` and return its
    id. It is rebuilt when the recipe or the store changed since, so a run always reads current
    bars, and reused otherwise (an optimization runs the alpha many times). A recipe with a
    ``universe`` builds it from the market datasets instead (Spec 27 section 15.7)."""
    from vector_trading.services import downloads, universe

    if "universe" in recipe:  # the market datasets of the universe, cut to its symbols
        return universe.panel(settings, alpha, recipe["universe"])
    dataset_id = f"data_{alpha}"
    key = hashlib.sha256(
        json.dumps([recipe, store_stamp(settings)], sort_keys=True).encode()
    ).hexdigest()[:16]
    meta = downloads.read_meta(settings, dataset_id)
    target = settings.data_dir / f"{dataset_id}.parquet"
    if meta and meta.get("recipe_key") == key and target.is_file():
        return dataset_id
    materialize(settings, recipe, dataset_id, alpha=alpha, recipe_key=key)
    return dataset_id
