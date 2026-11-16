"""The OHLCV store: every downloaded bar of every market in ONE Polars frame (Spec 27 section 6).

``data/store/ohlcv.parquet`` holds one row per bar with the columns ``datetime`` (bar end, UTC),
``source``, ``market``, ``symbol`` (the vendor's), ``instrument`` (the panel name: the symbol plus
the market suffix, so Binance spot ``BTCUSDT`` and perpetual ``BTCUSDT.PERP`` are two instruments),
``interval``, ``open``..``volume`` and ``scale`` (the price multiplier applied at download).

A *selection* filters it by symbol, market, source, interval, period and any column. A selection
becomes a *panel* (the frame a backtest reads): the instruments of different markets rarely close
at the same time (Hanoi 08:00 UTC, Bitcoin 00:00 UTC), so ``align_to`` picks one instrument as
the clock and stamps every other instrument on the clock's bar ends with its latest bar that had
ALREADY closed (a backward as-of join, never a later bar), plus ``age_s``, how old that bar is.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import UTC, datetime, timedelta
from typing import Any

import polars as pl

from vector_trading import _core
from vector_trading.errors import ConfigError, DataError
from vector_trading.services import data as data_service
from vector_trading.services.settings import Settings
from vector_trading.services.sources.base import INTERVAL_SECONDS

STORE = "store/ohlcv.parquet"  # a subfolder, so it is never listed as a dataset
KEY = ["source", "market", "symbol", "interval", "datetime"]
SCHEMA: dict[str, Any] = {
    "datetime": pl.Datetime("us", "UTC"),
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
BARS = ["open", "high", "low", "close", "volume"]
_LOCK = threading.RLock()  # live feeds ingest from several threads


def store_path(settings: Settings) -> Any:
    return settings.data_dir / STORE


def _scan(settings: Settings) -> pl.LazyFrame:
    path = store_path(settings)
    if not path.is_file():
        return pl.LazyFrame(schema=SCHEMA)
    return pl.scan_parquet(path)


# ---- writing ---------------------------------------------------------------------------------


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
    """Upsert the bars of a download (``datetime, symbol, open..volume``) into the store.
    Returns the number of rows that are new or changed."""
    new = (
        frame.select("datetime", "symbol", *BARS)
        .with_columns(
            pl.lit(source).alias("source"),
            pl.lit(market).alias("market"),
            pl.lit(interval).alias("interval"),
            (pl.col("symbol") + pl.lit(suffix)).alias("instrument"),
            pl.lit(float(scale or 1.0)).alias("scale"),
        )
        .select(list(SCHEMA))
        .cast(SCHEMA)  # type: ignore[arg-type]
    )
    with _LOCK:
        path = store_path(settings)
        old = pl.read_parquet(path) if path.is_file() else None
        merged = new if old is None else pl.concat([old, new])
        merged = merged.unique(subset=KEY, keep="last", maintain_order=True).sort(KEY)
        if old is not None and merged.equals(old):
            return 0
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        merged.write_parquet(tmp, row_group_size=200_000, statistics=True)
        os.replace(tmp, path)  # a reader sees the old file or the new one, never half of one
        return merged.height - (old.height if old is not None else 0) or 1


def remove(settings: Settings, selection: dict[str, Any]) -> int:
    """Delete the rows a selection matches. An empty selection is refused: it would wipe all."""
    if not any(
        selection.get(k)
        for k in ("symbols", "instruments", "markets", "sources", "interval", "filters")
    ):
        raise ConfigError(
            "refusing to delete everything. Choose symbols, markets, sources or an interval."
        )
    with _LOCK:
        path = store_path(settings)
        if not path.is_file():
            return 0
        frame = pl.read_parquet(path)
        doomed = _select(frame.lazy(), selection, frame.schema).collect()
        if doomed.height == 0:
            return 0
        keep = frame.join(doomed.select(KEY), on=KEY, how="anti")
        tmp = path.with_suffix(".tmp")
        keep.write_parquet(tmp, row_group_size=200_000, statistics=True)
        os.replace(tmp, path)
        return doomed.height


# ---- selecting -------------------------------------------------------------------------------


def _upper(values: Any) -> list[str]:
    items = values if isinstance(values, list) else [str(values)]
    return [str(v).strip().upper() for v in items if str(v).strip()]


def _select(lazy: pl.LazyFrame, selection: dict[str, Any], schema: Any) -> pl.LazyFrame:
    """Apply a selection. Fields narrow it (AND); the values of one field widen it (OR):
    ``symbols`` (a vendor symbol matches every market that lists it), ``instruments`` (exact
    panel names such as ``BTCUSDT`` for spot and ``BTCUSDT.PERP``), ``markets``, ``sources``,
    ``interval``, ``start``, ``end`` and free ``filters`` on any column."""
    from vector_trading.services import dataset_query

    if symbols := selection.get("symbols"):
        names = _upper(symbols)
        lazy = lazy.filter(pl.col("instrument").is_in(names) | pl.col("symbol").is_in(names))
    if instruments := selection.get("instruments"):
        lazy = lazy.filter(pl.col("instrument").is_in(_upper(instruments)))
    if markets := selection.get("markets"):
        lazy = lazy.filter(pl.col("market").is_in([str(m) for m in markets]))
    if sources := selection.get("sources"):
        lazy = lazy.filter(pl.col("source").is_in([str(s) for s in sources]))
    if interval := selection.get("interval"):
        lazy = lazy.filter(pl.col("interval") == str(interval))
    if (a := dataset_query._time(selection.get("start"))) is not None:
        lazy = lazy.filter(pl.col("datetime") >= pl.lit(a, dtype=SCHEMA["datetime"]))
    if (b := dataset_query._time(selection.get("end"))) is not None:
        lazy = lazy.filter(pl.col("datetime") <= pl.lit(b, dtype=SCHEMA["datetime"]))
    for spec in selection.get("filters") or []:
        lazy = lazy.filter(dataset_query.filter_expr(schema, dict(spec)))
    return lazy


def select(settings: Settings, selection: dict[str, Any]) -> pl.LazyFrame:
    lazy = _scan(settings)
    return _select(lazy, selection, lazy.collect_schema())


# ---- describing ------------------------------------------------------------------------------


def _iso(value: Any) -> Any:
    return (
        value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        if isinstance(value, datetime)
        else value
    )


def catalog(settings: Settings) -> dict[str, Any]:
    """What the store holds: one entry per series (instrument and interval), and the distinct
    markets, sources and intervals for filter pickers."""
    lazy = _scan(settings)
    series = (
        lazy.sort("datetime")
        .group_by(["source", "market", "instrument", "symbol", "interval"], maintain_order=True)
        .agg(
            pl.len().alias("rows"),
            pl.col("datetime").first().alias("first"),
            pl.col("datetime").last().alias("last"),
            pl.col("close").last().alias("last_close"),
            pl.col("scale").last().alias("scale"),
        )
        .sort(["market", "instrument", "interval"])
        .collect()
    )

    def counts(column: str) -> list[dict[str, Any]]:
        grouped = series.group_by(column).agg(
            pl.col("rows").sum().alias("rows"), pl.col("instrument").n_unique().alias("instruments")
        )
        return [
            {"value": v, "rows": r, "instruments": n}
            for v, r, n in grouped.sort(column).iter_rows()
        ]

    return {
        "rows": int(series["rows"].sum()) if series.height else 0,
        "series": [
            {**r, "first": _iso(r["first"]), "last": _iso(r["last"])} for r in series.to_dicts()
        ],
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
    """Rows of the store a selection matches, sorted and paged. ``total`` counts before paging."""
    from vector_trading.services import dataset_query

    lazy = select(settings, selection)
    schema = lazy.collect_schema()
    if sort:
        dataset_query._check_column(schema, sort)
        lazy = lazy.sort(sort, descending=descending, maintain_order=True)
    else:
        lazy = lazy.sort(["instrument", "interval", "datetime"], maintain_order=True)
    total = int(lazy.select(pl.len()).collect().item())
    if columns:
        for c in columns:
            dataset_query._check_column(schema, c)
        lazy = lazy.select(columns)
    limit = max(1, min(limit, dataset_query.MAX_LIMIT))
    frame = lazy.slice(max(0, offset), limit).collect()
    return {**dataset_query._table(frame), "total": total, "offset": max(0, offset), "limit": limit}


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
    frame = (
        select(
            settings,
            {"symbols": [instrument], "interval": interval, "start": start, "end": end},
        )
        .filter(pl.col("instrument") == instrument.upper())
        .sort("datetime")
        .collect()
    )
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


def _tolerance(interval: str, hours: float | None) -> timedelta:
    if hours is not None:
        if hours <= 0:
            raise ConfigError("tolerance_hours must be positive.")
        return timedelta(hours=hours)
    return max(timedelta(seconds=4 * INTERVAL_SECONDS.get(interval, 86400)), timedelta(days=5))


def _seconds(interval: str) -> int:
    if interval not in INTERVAL_SECONDS:
        raise ConfigError(
            f"bar size '{interval}' is unknown. Use one of {', '.join(INTERVAL_SECONDS)}."
        )
    return INTERVAL_SECONDS[interval]


def resample(frame: pl.DataFrame, from_interval: str, to_interval: str) -> pl.DataFrame:
    """Bars of ``from_interval`` (``symbol, datetime`` = bar end, ``open..volume``) as bars of the
    coarser ``to_interval``: first open, highest high, lowest low, last close, summed volume.

    A bar's period is ``[end - size, end)`` and the bucket is the UTC period of the new size that
    holds its start. The new bar ends where its last bar ended. The newest bucket of a symbol is
    kept only when its period is over (a bar still forming is not data yet), so the last day of a
    market that closes before midnight UTC appears when the next day's first bar does."""
    src, dst = _seconds(from_interval), _seconds(to_interval)
    if dst < src or dst % src:
        raise ConfigError(
            f"{from_interval} bars cannot make {to_interval} bars: the size must divide."
        )
    bucket = (pl.col("datetime") - pl.duration(seconds=src)).dt.truncate(f"{dst}s")
    grouped = (
        frame.sort("symbol", "datetime")
        .with_columns(bucket.alias("_b"))
        .group_by("symbol", "_b", maintain_order=True)
        .agg(
            pl.col("datetime").max(),
            pl.col("open").first(),
            pl.col("high").max(),
            pl.col("low").min(),
            pl.col("close").last(),
            pl.col("volume").sum(),
        )
    )
    newest = pl.col("_b") == pl.col("_b").max().over("symbol")
    unfinished = pl.col("_b") + pl.duration(seconds=dst) > pl.col("datetime").max().over("symbol")
    kept = grouped.filter(~(newest & unfinished))
    return kept.select("datetime", "symbol", *BARS)


def _read_sizes(
    available: dict[str, list[str]], target: str, read_at: dict[str, str], clock: str | None
) -> tuple[dict[str, str], set[str]]:
    """The stored bar size to read each instrument at, for a panel of ``target`` bars, and the
    instruments that are *stamped* (read at a size coarser than the panel's).

    The caller's ``read_at`` wins; else ``target`` itself; else the coarsest finer size that divides
    it (resampled up); else, when the panel has a clock, the finest coarser size, which is stamped
    onto the clock's bars with its latest closed bar (a daily index beside minute futures)."""
    want = _seconds(target)
    chosen: dict[str, str] = {}
    stamped: set[str] = set()
    for name, sizes in available.items():
        named = read_at.get(name)
        if named:
            if named not in sizes:
                raise ConfigError(
                    f"{name} is not stored at {named} (it has {', '.join(sizes)}). "
                    "Download it or read it at one of those."
                )
            if _seconds(named) <= want and want % _seconds(named):
                raise ConfigError(
                    f"{name}: {named} bars cannot make a {target} panel. Read it at {target}, "
                    "a size that divides it, or a coarser size to stamp on the clock."
                )
            pick = named
        elif target in sizes:
            pick = target
        else:
            finer = sorted(
                (i for i in sizes if _seconds(i) < want and want % _seconds(i) == 0), key=_seconds
            )
            coarser = sorted((i for i in sizes if _seconds(i) > want), key=_seconds)
            if finer:
                pick = finer[-1]  # the coarsest: the fewest bars for the same result
            elif coarser and clock:
                pick = coarser[0]
            elif coarser:
                raise ConfigError(
                    f"{name} is stored at {', '.join(sizes)} only, coarser than the "
                    f"{target} panel. "
                    "Choose a clock (align_to) so it can be stamped on the clock's bars, or "
                    "a coarser panel."
                )
            else:
                raise ConfigError(
                    f"{name} is stored at {', '.join(sizes)} only; a {target} panel needs {target} "
                    "or a finer size that divides it, or a clock to stamp a coarser size on."
                )
        if _seconds(pick) > want:
            if not clock:
                raise ConfigError(
                    f"{name} read at {pick} is coarser than the {target} panel: choose a clock "
                    "(align_to) to stamp it on."
                )
            if name == clock:
                raise ConfigError(
                    f"the clock {name} must be at the panel's size or finer, not {pick}."
                )
            stamped.add(name)
        chosen[name] = pick
    return chosen, stamped


def panel_frame(
    settings: Settings, selection: dict[str, Any]
) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    """The selection as a panel frame (``datetime, symbol, open..volume`` and, when aligned,
    ``age_s``) plus one summary row per instrument.

    The panel has one bar size, ``interval``. An instrument stored at that size is read as it is;
    one stored only finer is **resampled** up to it, and one stored only coarser is **stamped** on
    the clock (``read_at`` can name the stored size to use).
    """
    wanted = _upper(selection.get("instruments") or [])
    everything = select(settings, {k: v for k, v in selection.items() if k != "interval"})
    sizes = everything.group_by("instrument", "interval").agg(pl.len().alias("n")).collect()
    if sizes.height == 0:
        raise DataError(
            "the selection matches no bars. Open the catalog to see what is stored, or download "
            "the data first."
        )
    missing = [n for n in wanted if n not in set(sizes["instrument"])]
    if missing:
        raise DataError(
            f"{', '.join(missing)} {'is' if len(missing) == 1 else 'are'} not in the store for "
            "this selection. Download the data or check the period."
        )
    available: dict[str, list[str]] = {}
    for name, size in sizes.select("instrument", "interval").iter_rows():
        available.setdefault(name, []).append(size)
    interval = selection.get("interval")
    if not interval:
        every = sorted({i for sizes_ in available.values() for i in sizes_}, key=_seconds)
        if len(every) > 1:
            raise ConfigError(
                f"the selection is stored at several bar sizes ({', '.join(every)}). "
                "Choose the panel's bar size with 'interval'; finer data is resampled up to it."
            )
        interval = every[0]
    read_at = {str(k).upper(): v for k, v in (selection.get("read_at") or {}).items()}
    clock_name = str(selection.get("align_to") or "").strip().upper() or None
    chosen, held = _read_sizes(available, interval, read_at, clock_name)
    keep = [(pl.col("instrument") == n) & (pl.col("interval") == i) for n, i in chosen.items()]
    mask = keep[0]
    for extra in keep[1:]:
        mask = mask | extra
    found = everything.filter(mask).collect()
    owners = (
        found.group_by("instrument")
        .agg(
            pl.struct("source", "market").n_unique().alias("n"),
            pl.col("market").unique().alias("markets"),
        )
        .filter(pl.col("n") > 1)
    )
    if owners.height:
        row = owners.row(0, named=True)
        raise ConfigError(
            f"{row['instrument']} exists in several markets ({', '.join(sorted(row['markets']))}). "
            "Narrow the selection with 'markets' or 'sources'."
        )
    parts_by_size = []
    for size in sorted(set(chosen.values()), key=_seconds):
        part = found.filter(pl.col("interval") == size).select(
            "datetime", pl.col("instrument").alias("symbol"), *BARS
        )
        finer_than_panel = _seconds(size) < _seconds(interval)
        parts_by_size.append(resample(part, size, interval) if finer_than_panel else part)
    base = pl.concat(parts_by_size)
    if base.height == 0:
        raise DataError(
            f"resampling to {interval} left no complete bar. "
            "Widen the period or pick a finer panel."
        )
    clock = selection.get("align_to")
    if clock:
        clock = str(clock).strip().upper()
        names = base["symbol"].unique().to_list()
        if clock not in names:
            raise ConfigError(
                f"align_to '{clock}' is not in the selection. "
                f"Choose one of: {', '.join(sorted(names))}."
            )
        times = base.filter(pl.col("symbol") == clock).select("datetime").sort("datetime")
        others = base.filter(pl.col("symbol") != clock)
        parts = [
            times.join(base.filter(pl.col("symbol") == clock), on="datetime").with_columns(
                pl.lit(0.0).alias("age_s")
            )
        ]
        if others.height:
            grid = times.join(others.select("symbol").unique(), how="cross").sort("datetime")
            stamped = grid.join_asof(
                others.with_columns(pl.col("datetime").alias("bar_end")).sort("datetime"),
                on="datetime",
                by="symbol",
                strategy="backward",  # the latest bar that had closed at the clock's bar end
                tolerance=_tolerance(interval, selection.get("tolerance_hours")),
                check_sortedness=False,
            ).filter(pl.col("bar_end").is_not_null())
            parts.append(
                stamped.with_columns(
                    ((pl.col("datetime") - pl.col("bar_end")).dt.total_seconds())
                    .cast(pl.Float64)
                    .alias("age_s")
                ).drop("bar_end")
            )
        base = pl.concat(parts, how="diagonal_relaxed").select("datetime", "symbol", *BARS, "age_s")
    base = base.sort(["symbol", "datetime"])
    info = (
        found.group_by("instrument", "source", "market", "interval")
        .agg(
            pl.len().alias("rows"),
            pl.col("datetime").min().alias("first"),
            pl.col("datetime").max().alias("last"),
        )
        .join(
            base.group_by("symbol").agg(pl.len().alias("panel_rows")),
            left_on="instrument",
            right_on="symbol",
            how="left",
        )
        .sort("instrument")
    )
    summary = [
        {
            **{k: v for k, v in r.items() if k != "interval"},
            "first": _iso(r["first"]),
            "last": _iso(r["last"]),
            "clock": r["instrument"] == clock,
            "read_at": r["interval"],
            "resampled": _seconds(r["interval"]) < _seconds(interval),
            "stamped": r["instrument"] in held,
        }
        for r in info.to_dicts()
    ]
    return base, summary


def panel_interval(
    frame: pl.DataFrame, summary: list[dict[str, Any]], selection: dict[str, Any]
) -> str:
    """The bar size of a panel: the one asked for, else the one every instrument is stored at."""
    if selection.get("interval"):
        return str(selection["interval"])
    return str(summary[0]["read_at"]) if summary else ""


def materialize(
    settings: Settings, selection: dict[str, Any], save_as: str, limit: int = 50
) -> dict[str, Any]:
    """Save a selection's panel as a dataset any backtest can read, with a provenance sidecar
    that remembers the selection (so the dataset can be rebuilt after a refresh)."""
    from vector_trading.services import dataset_query, downloads

    if not data_service.ID_RE.match(save_as):
        raise ConfigError(
            f"dataset id '{save_as}' is invalid. Use letters, digits, '_', '-' or '.', "
            "starting with a letter or digit."
        )
    frame, summary = panel_frame(settings, selection)
    data_service.to_panel(frame)  # the Rust validator is the authority
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    frame.write_parquet(settings.data_dir / f"{save_as}.parquet")
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    previous = downloads.read_meta(settings, save_as) or {}
    downloads.meta_path(settings, save_as).write_text(
        json.dumps(
            {
                "id": save_as,
                "ohlcv": {k: v for k, v in selection.items() if v not in (None, [], "")},
                "instruments": summary,
                "created": previous.get("created", now),
                "updated": now,
                "engine": _core.version(),
            },
            indent=2,
        )
    )
    data_service._PANELS.clear()
    head = frame.head(max(1, min(limit, 1000)))
    return {
        **dataset_query._table(head),
        "total": frame.height,
        "interval": panel_interval(frame, summary, selection),
        "instruments": summary,
        "saved": data_service.dataset_info(settings, save_as),
    }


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
    bars, and reused otherwise (an optimization runs the alpha many times)."""
    from vector_trading.services import downloads

    dataset_id = f"data_{alpha}"
    path = store_path(settings)
    stamp = f"{path.stat().st_mtime_ns}:{path.stat().st_size}" if path.is_file() else "empty"
    key = hashlib.sha256(json.dumps([recipe, stamp], sort_keys=True).encode()).hexdigest()[:16]
    meta = downloads.read_meta(settings, dataset_id)
    target = settings.data_dir / f"{dataset_id}.parquet"
    if meta and meta.get("recipe_key") == key and target.is_file():
        return dataset_id
    materialize(settings, recipe, dataset_id)
    sidecar = downloads.meta_path(settings, dataset_id)
    saved = json.loads(sidecar.read_text())
    saved.update(recipe_key=key, alpha=alpha)
    sidecar.write_text(json.dumps(saved, indent=2))
    return dataset_id
