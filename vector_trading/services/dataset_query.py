"""Query, describe and merge datasets (Spec 27 section 5). Polars does the work; nothing here
loops over rows."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any

import polars as pl

from vector_trading.errors import ConfigError, DataError
from vector_trading.intervals import label as interval_label
from vector_trading.services import data as data_service
from vector_trading.services import data_errors, data_read, dataset_meta, downloads
from vector_trading.services.settings import Settings

OPS = (
    "eq", "ne", "gt", "ge", "lt", "le", "in", "not_in", "between",
    "contains", "starts_with", "is_null", "not_null",
)  # fmt: skip
MAX_LIMIT = 5000
_TIME = pl.Datetime("ns", "UTC")


# ---- loading ---------------------------------------------------------------------------------


def _scan(settings: Settings, dataset_id: str) -> pl.LazyFrame:
    path = data_service._path(settings, dataset_id)
    with data_errors.reading(path), path.open("rb") as handle:
        parquet = path.suffix == ".parquet"
        lazy = data_read.scanned(path, handle) if parquet else pl.read_csv(handle).lazy()
        schema = lazy.collect_schema()
    if "datetime" in schema:
        dtype = schema["datetime"]
        col = pl.col("datetime")
        if dtype == pl.String:
            col = col.str.to_datetime(time_zone="UTC")
        elif isinstance(dtype, pl.Datetime):
            col = (
                col.dt.replace_time_zone("UTC")
                if dtype.time_zone is None
                else col.dt.convert_time_zone("UTC")
            )
        elif dtype.is_integer():
            col = col.cast(pl.Datetime("ns")).dt.replace_time_zone("UTC")
        lazy = lazy.with_columns(col.cast(_TIME).alias("datetime"))
    return lazy


def _time(value: str | None) -> datetime | None:
    if not value:
        return None
    from vector_trading.services.sources.base import parse_day

    return parse_day(value, datetime.now(UTC))


def _cut(
    lazy: pl.LazyFrame, symbols: list[str] | None, start: str | None, end: str | None
) -> pl.LazyFrame:
    if symbols:
        lazy = lazy.filter(pl.col("symbol").is_in(symbols))
    if (a := _time(start)) is not None:
        lazy = lazy.filter(pl.col("datetime") >= pl.lit(a, dtype=_TIME))
    if (b := _time(end)) is not None:
        lazy = lazy.filter(pl.col("datetime") <= pl.lit(b, dtype=_TIME))
    return lazy


def _json_value(v: Any) -> Any:
    if isinstance(v, float) and not math.isfinite(v):
        return None
    if isinstance(v, datetime):
        return v.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return v


def _table(frame: pl.DataFrame) -> dict[str, Any]:
    """Columns, dtypes and rows as plain JSON values (datetimes as ISO strings, NaN as null)."""
    return {
        "columns": frame.columns,
        "dtypes": [str(t) for t in frame.dtypes],
        "rows": [[_json_value(v) for v in row] for row in frame.iter_rows()],
    }


def _check_column(schema: pl.Schema, name: str) -> None:
    if name not in schema:
        raise ConfigError(f"unknown column '{name}'. The dataset has: {', '.join(schema.names())}.")


# ---- filters ---------------------------------------------------------------------------------


def _coerce(dtype: Any, value: Any) -> Any:
    try:
        if dtype == pl.String:
            return str(value)
        if dtype == pl.Boolean:
            if isinstance(value, bool):
                return value
            return str(value).lower() in ("true", "1", "yes")
        if isinstance(dtype, pl.Datetime):
            parsed = _time(str(value))
            if parsed is None:
                raise ValueError
            return pl.lit(parsed, dtype=_TIME)
        if dtype.is_numeric():
            return float(value) if dtype.is_float() else int(float(value))
    except (TypeError, ValueError):
        raise ConfigError(
            f"value {value!r} does not fit the {dtype} column. Use a value of that type."
        ) from None
    return value


def filter_expr(schema: pl.Schema, spec: dict[str, Any]) -> pl.Expr:
    """One filter as a Polars expression: ``{column, op, value}``."""
    column, op = spec.get("column", ""), spec.get("op", "")
    _check_column(schema, column)
    if op not in OPS:
        raise ConfigError(f"filter operator '{op}' is unknown. Use one of {', '.join(OPS)}.")
    dtype = schema[column]
    col = pl.col(column)
    if op == "is_null":
        return col.is_null()
    if op == "not_null":
        return col.is_not_null()
    value = spec.get("value")
    if value is None or value == "":
        raise ConfigError(f"filter '{column} {op}' needs a value.")
    if op in ("in", "not_in"):
        items = value if isinstance(value, list) else [v.strip() for v in str(value).split(",")]
        values = [_coerce(dtype, v) for v in items]
        expr = col.is_in(values)
        return expr if op == "in" else ~expr
    if op == "between":
        if not isinstance(value, list) or len(value) != 2:
            raise ConfigError("'between' needs two values: [low, high].")
        between: pl.Expr = (col >= _coerce(dtype, value[0])) & (col <= _coerce(dtype, value[1]))
        return between
    if op in ("contains", "starts_with"):
        text = col.cast(pl.String)
        needle = str(value)
        return (
            text.str.contains(needle, literal=True)
            if op == "contains"
            else text.str.starts_with(needle)
        )
    v = _coerce(dtype, value)
    compared: dict[str, pl.Expr] = {
        "eq": col == v,
        "ne": col != v,
        "gt": col > v,
        "ge": col >= v,
        "lt": col < v,
        "le": col <= v,
    }
    return compared[op]


# ---- query -----------------------------------------------------------------------------------


def query(
    settings: Settings,
    dataset_id: str,
    *,
    columns: list[str] | None = None,
    symbols: list[str] | None = None,
    start: str | None = None,
    end: str | None = None,
    filters: list[dict[str, Any]] | None = None,
    sort: str | None = None,
    descending: bool = False,
    offset: int = 0,
    limit: int = 100,
) -> dict[str, Any]:
    """Rows of a dataset with a column selection, symbols, period, filters, sort and paging.
    ``total`` is the number of matching rows before paging."""
    lazy = _scan(settings, dataset_id)
    schema = lazy.collect_schema()
    lazy = _cut(lazy, symbols, start, end)
    for spec in filters or []:
        lazy = lazy.filter(filter_expr(schema, spec))
    if sort:
        _check_column(schema, sort)
        lazy = lazy.sort(sort, descending=descending, maintain_order=True)
    else:
        keys = [k for k in ("symbol", "datetime") if k in schema]
        lazy = lazy.sort(keys, maintain_order=True) if keys else lazy
    total = int(lazy.select(pl.len()).collect().item())
    if columns:
        for c in columns:
            _check_column(schema, c)
        lazy = lazy.select(columns)
    limit = max(1, min(limit, MAX_LIMIT))
    frame = lazy.slice(max(0, offset), limit).collect()
    return {**_table(frame), "total": total, "offset": max(0, offset), "limit": limit}


def values(
    settings: Settings, dataset_id: str, column: str, q: str | None = None, limit: int = 50
) -> list[dict[str, Any]]:
    """Distinct values of a column with their counts (most frequent first), for filter pickers."""
    lazy = _scan(settings, dataset_id)
    _check_column(lazy.collect_schema(), column)
    col = pl.col(column)
    if q:
        lazy = lazy.filter(col.cast(pl.String).str.contains(q, literal=True))
    frame = (
        lazy.group_by(column)
        .agg(pl.len().alias("count"))
        .sort(["count", column], descending=[True, False])
        .head(max(1, min(limit, 500)))
        .collect()
    )
    return [{"value": _json_value(v), "count": c} for v, c in frame.iter_rows()]


# ---- statistics ------------------------------------------------------------------------------


def _interval_name(seconds: int | None) -> str | None:
    if seconds is None:
        return None
    return interval_label(seconds)


def stats(
    settings: Settings,
    dataset_id: str,
    symbols: list[str] | None = None,
    start: str | None = None,
    end: str | None = None,
) -> dict[str, Any]:
    """Overview, per-column description, per-symbol statistics and data-quality counters."""
    lazy = _cut(_scan(settings, dataset_id), symbols, start, end)
    frame = data_errors.collected(lazy, data_service._path(settings, dataset_id))
    if frame.height == 0:
        raise DataError(f"dataset '{dataset_id}' has no rows for that selection.")
    missing = [c for c in downloads._SCHEMA if c not in frame.columns]
    out: dict[str, Any] = {
        "dataset": dataset_id,
        "rows": frame.height,
        "columns": [],
        "per_symbol": [],
        "quality": None,
        "interval": None,
        "start": None,
        "end": None,
        "symbols": 0,
        "meta": downloads.read_meta(settings, dataset_id),
    }
    for name in frame.columns:
        s = frame[name]
        row: dict[str, Any] = {"name": name, "dtype": str(s.dtype), "nulls": s.null_count()}
        if s.dtype.is_numeric():
            d = s.drop_nulls()
            row.update(
                mean=_json_value(d.mean()), std=_json_value(d.std()), min=_json_value(d.min()),
                p25=_json_value(d.quantile(0.25)), median=_json_value(d.median()),
                p75=_json_value(d.quantile(0.75)), max=_json_value(d.max()),
            )  # fmt: skip
        else:
            row.update(unique=s.n_unique())
            if isinstance(s.dtype, pl.Datetime):
                row.update(min=_json_value(s.min()), max=_json_value(s.max()))
        out["columns"].append(row)
    if missing:
        out["quality"] = {"issues": [f"not a full price panel: missing {', '.join(missing)}"]}
        return out

    ordered = frame.sort(["symbol", "datetime"])
    seconds = (
        ordered.with_columns(
            pl.col("datetime").diff().over("symbol").dt.total_seconds().alias("gap")
        )
        .get_column("gap")
        .drop_nulls()
    )
    mode_value: Any = seconds.mode().min() if len(seconds) else None
    expected = int(mode_value) if mode_value is not None else None
    prices = ordered.with_columns(
        (pl.col("close") / pl.col("close").shift(1)).log().over("symbol").alias("lr"),
        (pl.col("close") / pl.col("close").cum_max().over("symbol") - 1).alias("dd"),
        pl.col("datetime").diff().over("symbol").dt.total_seconds().alias("gap"),
        (pl.col("close") * pl.col("volume")).alias("value"),
    )
    gap_limit = (expected or 0) * 1.5
    per = (
        prices.group_by("symbol", maintain_order=True)
        .agg(
            pl.len().alias("rows"),
            pl.col("datetime").min().alias("start"),
            pl.col("datetime").max().alias("end"),
            pl.col("close").first().alias("first_close"),
            pl.col("close").last().alias("last_close"),
            pl.col("close").min().alias("min_close"),
            pl.col("close").max().alias("max_close"),
            pl.col("volume").mean().alias("mean_volume"),
            pl.col("value").mean().alias("avg_value_traded"),
            (pl.col("volume") == 0).sum().alias("zero_volume_bars"),
            pl.col("lr").std().alias("volatility_per_bar"),
            pl.col("dd").min().alias("max_drawdown"),
            (pl.col("gap") > gap_limit).sum().alias("gaps"),
            pl.col("gap").max().alias("largest_gap_seconds"),
        )
        .with_columns((pl.col("last_close") / pl.col("first_close") - 1).alias("total_return"))
    )
    out["per_symbol"] = [
        {k: _json_value(v) for k, v in r.items()} for r in per.iter_rows(named=True)
    ]
    out["symbols"] = per.height
    out["start"] = _json_value(ordered["datetime"].min())
    out["end"] = _json_value(ordered["datetime"].max())
    out["interval"] = _interval_name(expected)

    dup = frame.height - frame.select(["symbol", "datetime"]).n_unique()
    bad_price = int(
        frame.filter(
            (pl.col("open") <= 0)
            | (pl.col("high") <= 0)
            | (pl.col("low") <= 0)
            | (pl.col("close") <= 0)
        ).height
    )
    high_low = int(frame.filter(pl.col("high") < pl.col("low")).height)
    outside = int(
        frame.filter(
            (pl.col("high") < pl.max_horizontal("open", "close"))
            | (pl.col("low") > pl.min_horizontal("open", "close"))
        ).height
    )
    nulls = int(frame.null_count().sum_horizontal().item())
    gaps = int(per["gaps"].sum())
    zero = int(per["zero_volume_bars"].sum())
    issues = []
    if dup:
        issues.append(f"{dup} duplicate (symbol, datetime) rows")
    if bad_price:
        issues.append(f"{bad_price} bars with a non-positive price")
    if high_low:
        issues.append(f"{high_low} bars with high below low")
    if outside:
        issues.append(f"{outside} bars whose open or close is outside high-low")
    if nulls:
        issues.append(f"{nulls} empty cells")
    out["quality"] = {
        "duplicates": dup,
        "non_positive_prices": bad_price,
        "high_below_low": high_low,
        "price_outside_range": outside,
        "null_cells": nulls,
        "irregular_gaps": gaps,
        "zero_volume_bars": zero,
        "issues": issues,
        "note": "Irregular gaps include weekends, lunch breaks and holidays of markets that close.",
    }
    return out


# ---- merge -----------------------------------------------------------------------------------


def _summary(frame: pl.DataFrame) -> dict[str, Any]:
    out: dict[str, Any] = {"rows": frame.height, "columns": frame.columns}
    if {"datetime", "symbol"} <= set(frame.columns) and frame.height:
        out.update(
            symbols=sorted(frame["symbol"].unique().to_list()),
            start=_json_value(frame["datetime"].min()),
            end=_json_value(frame["datetime"].max()),
        )
    return out


def _rename_specs(value: Any, ids: list[str]) -> dict[str, str | dict[str, str]]:
    """``rename_map`` checked: per merged dataset a prefix or a ``{symbol: new name}`` object."""
    if not value:
        return {}
    if not isinstance(value, dict):
        raise ConfigError("rename_map must be an object: dataset id to a prefix or a symbol map.")
    unknown = sorted(set(value) - set(ids))
    if unknown:
        raise ConfigError(
            f"rename_map names {', '.join(unknown)}, which is not being merged. "
            f"The datasets are {', '.join(ids)}."
        )
    for dataset_id, spec in value.items():
        if not isinstance(spec, str | dict) or not spec:
            raise ConfigError(
                f"rename_map['{dataset_id}'] must be a prefix such as 'BYBIT_' or a non-empty "
                "object: symbol to new name."
            )
    return value


def _mapping(lazy: pl.LazyFrame, dataset_id: str, spec: str | dict[str, str]) -> dict[str, str]:
    """The old to new symbol names of one dataset."""
    _check_column(lazy.collect_schema(), "symbol")
    column = pl.col("symbol").cast(pl.String)
    found: list[str] = lazy.select(column).drop_nulls().unique().collect().to_series().to_list()
    if isinstance(spec, str):
        spec = {symbol: f"{spec}{symbol}" for symbol in found}
    missing = sorted(set(spec) - set(found))
    if missing:
        raise ConfigError(
            f"dataset '{dataset_id}' has no symbol {', '.join(missing)}. "
            f"It has: {', '.join(sorted(found)[:20])}."
        )
    return {old: downloads.assigned_name(new, old) for old, new in sorted(spec.items())}


def _check_names(
    ids: list[str], frames: list[pl.DataFrame], mappings: dict[str, dict[str, str]]
) -> None:
    """A name a rename gives must come from one symbol of one dataset. Symbols nobody renames
    still overlap as before (the same instrument in two datasets is deduplicated)."""
    sources: dict[str, list[tuple[str, str, bool]]] = {}
    for dataset_id, frame in zip(ids, frames, strict=True):
        if "symbol" not in frame.columns:
            continue
        mapping = mappings.get(dataset_id, {})
        for symbol in frame["symbol"].cast(pl.String).drop_nulls().unique().sort().to_list():
            sources.setdefault(mapping.get(symbol, symbol), []).append(
                (dataset_id, symbol, symbol in mapping)
            )
    for name, found in sorted(sources.items()):
        if len(found) > 1 and any(renamed for _, _, renamed in found):
            listed = " and ".join(f"'{dataset_id}:{symbol}'" for dataset_id, symbol, _ in found)
            raise ConfigError(
                f"{listed} would all be merged as symbol '{name}'. Give each a distinct name "
                "in rename_map."
            )


def _instruments(
    settings: Settings, dataset_id: str, frame: pl.DataFrame, mapping: dict[str, str]
) -> tuple[str, dict[str, list[dict[str, Any]]]]:
    """The kind of an input and, per name its rows have in the merge, its instrument records.
    ``frame`` holds the input's selected rows, before renaming."""
    found = dataset_meta.identity(data_service._path(settings, dataset_id))
    records: dict[str, list[dict[str, Any]]] = {}
    for record in found["instruments"]:
        records.setdefault(record["name"], []).append(record)
    out: dict[str, list[dict[str, Any]]] = {}
    for symbol in dataset_meta.symbols_of(frame):
        name = mapping.get(symbol, symbol)
        known = records.get(symbol) or [dataset_meta.instrument(symbol)]
        out.setdefault(name, []).extend({**record, "name": name} for record in known)
    return found["kind"], out


def _venue(kind: str, record: dict[str, Any]) -> tuple[str, str]:
    """The venue of an instrument. A generated sample and an unknown venue are venues too."""
    if record.get("source"):
        return record["source"], record.get("market") or ""
    return "", "sample" if kind == "sample" else "unknown"


def _venue_text(venues: set[tuple[str, str]]) -> str:
    words = {("", "sample"): "a generated sample", ("", "unknown"): "an unknown venue"}
    return " and ".join(words.get(v, " ".join(v).strip()) for v in sorted(venues))


def _check_venues(
    ids: list[str], inputs: list[tuple[str, dict[str, list[dict[str, Any]]]]]
) -> None:
    """A union must never make one series out of two venues (Spec 27 section 10.4)."""
    held: dict[str, tuple[set[tuple[str, str]], str]] = {}
    for dataset_id, (kind, names) in zip(ids, inputs, strict=True):
        for name, records in sorted(names.items()):
            venues = {_venue(kind, record) for record in records}
            first, owner = held.setdefault(name, (venues, dataset_id))
            if venues != first:
                raise ConfigError(
                    f"{name} is in {_venue_text(first)} ({owner}) and in "
                    f"{_venue_text(venues)} ({dataset_id}). Give each a name with rename_map."
                )


def _merged_instruments(
    inputs: list[tuple[str, dict[str, list[dict[str, Any]]]]],
    names: list[str],
    prefer: str,
) -> list[dict[str, Any]]:
    """One record per name and venue of the result; of two records of one venue, the one of
    the preferred input."""
    chosen: dict[tuple[str, str, str], dict[str, Any]] = {}
    for kind, records in inputs if prefer == "last" else inputs[::-1]:
        for name in names:
            for record in records.get(name, []):
                chosen[name, *_venue(kind, record)] = record
    return list(chosen.values())


def merge(settings: Settings, body: dict[str, Any]) -> dict[str, Any]:
    """Merge datasets into one result: preview, summary and (with ``save_as``) a new dataset.
    ``rename_map`` renames symbols per dataset before the merge; ``symbols`` selects by the
    names the datasets have."""
    ids: list[str] = list(dict.fromkeys(body.get("datasets") or []))
    if len(ids) < 2:
        raise ConfigError("choose at least two different datasets to merge.")
    mode = body.get("mode", "union")
    if mode not in ("union", "join"):
        raise ConfigError("mode must be 'union' or 'join'.")
    keys = body.get("keys") or ["datetime", "symbol"]
    how = body.get("how", "outer")
    if how not in ("outer", "inner", "left"):
        raise ConfigError("how must be 'outer', 'inner' or 'left'.")
    prefer = body.get("prefer", "last")
    if prefer not in ("first", "last"):
        raise ConfigError("prefer must be 'first' or 'last'.")
    renames = _rename_specs(body.get("rename_map"), ids)
    mappings: dict[str, dict[str, str]] = {}
    frames = []
    for dataset_id in ids:
        scanned = _scan(settings, dataset_id)
        if dataset_id in renames:
            mappings[dataset_id] = _mapping(scanned, dataset_id, renames[dataset_id])
        lazy = _cut(scanned, body.get("symbols"), body.get("start"), body.get("end"))
        for k in keys:
            _check_column(lazy.collect_schema(), k)
        frames.append(lazy.collect())
    inputs = [
        _instruments(settings, dataset_id, frame, mappings.get(dataset_id, {}))
        for dataset_id, frame in zip(ids, frames, strict=True)
    ]
    if mappings:
        _check_names(ids, frames, mappings)
        frames = [
            frame.with_columns(pl.col("symbol").cast(pl.String).replace(mappings[dataset_id]))
            if dataset_id in mappings
            else frame
            for dataset_id, frame in zip(ids, frames, strict=True)
        ]
    conflicts = 0
    column_from: dict[str, str] = {}
    if mode == "union":
        _check_venues(ids, inputs)
        stacked = pl.concat(frames, how="diagonal_relaxed")
        merged = stacked.unique(subset=keys, keep=prefer, maintain_order=True)
        conflicts = stacked.height - merged.height
    else:
        merged = frames[0]
        column_from = {c: ids[0] for c in merged.columns if c not in keys}
        for dataset_id, other in zip(ids[1:], frames[1:], strict=True):
            clash = {
                c: f"{c}_{dataset_id}"
                for c in other.columns
                if c not in keys and c in merged.columns
            }
            other = other.rename(clash)
            column_from.update({c: dataset_id for c in other.columns if c not in keys})
            merged = merged.join(
                other, on=keys, how="full" if how == "outer" else how, coalesce=True
            )
    order = [k for k in ("symbol", "datetime") if k in merged.columns]
    merged = merged.sort(order) if order else merged
    if body.get("columns"):
        for c in body["columns"]:
            if c not in merged.columns:
                raise ConfigError(
                    f"column '{c}' is not in the merged result: {', '.join(merged.columns)}."
                )
        merged = merged.select(body["columns"])
    limit = max(1, min(int(body.get("limit", 50)), 1000))
    result: dict[str, Any] = {
        **_table(merged.head(limit)),
        "total": merged.height,
        "summary": _summary(merged),
        "conflicts": conflicts,
        "saved": None,
    }
    if body.get("save_as"):
        target = body["save_as"]
        if not data_service.ID_RE.match(target):
            raise ConfigError(f"dataset id '{target}' is invalid.")
        if set(downloads._SCHEMA) <= set(merged.columns):
            data_service.to_panel(merged)  # refuse to save a panel the engine would reject
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        described = dataset_meta.merge(
            ids,
            mode=mode,
            prefer=prefer,
            rename_map=mappings,
            instruments=_merged_instruments(inputs, dataset_meta.symbols_of(merged), prefer),
            interval=data_service.interval_of(merged),
        )
        dataset_meta.save(
            settings.data_dir / f"{target}.parquet",
            merged,
            described,
            column_from=column_from,
        )
        data_service._PANELS.clear()
        result["saved"] = data_service.dataset_info(settings, target)
    return result
