"""Cross-venue spread and anomaly view of one stored dataset (CDATA-04).

Compares two symbols of the same dataset (for example ``BTC_BINANCE`` and ``BTC_HL``): the close
spread in basis points on bars with the same UTC timestamp, the bar coverage of each side, the
volume share and per-bar flags. It only reads the dataset. Polars does the work: the scan keeps
only the two symbols (pushed down into a Parquet file), so memory grows with the rows of the two
symbols, not with the dataset; a CSV dataset is read whole first, as every dataset read does.
"""

from __future__ import annotations

import math
from typing import Any

import polars as pl

from vector_trading.errors import ConfigError, DataError
from vector_trading.intervals import label as interval_label
from vector_trading.services.dataset_query import _cut, _json_value, _scan
from vector_trading.services.settings import Settings

PRICES = ("open", "high", "low", "close")
NEEDED = ("datetime", "symbol", *PRICES, "volume")
KINDS = ("spike", "wick", "zero_volume", "flat", "spread_z")
MAX_SYMBOL = 128
POINTS = (10, 5000)
ANOMALIES = (1, 1000)
#: A spread whose standard deviation is below this share of its size is constant: what is left
#: is float rounding noise, and a z-score of noise would be huge and meaningless.
NOISE = 1e-9

METHOD = {
    "spread": (
        "spread_bps = (A - B) / B * 10000 on the close of bars of A and B with exactly the same "
        "UTC timestamp (inner join). Bars where either close is missing, NaN, zero or negative "
        "are left out and counted, as is a spread too large to represent."
    ),
    "coverage": "A full join on the timestamp: bars only in A, only in B and in both.",
    "volume": (
        "Over shared bars with a valid volume (present, finite, not negative) on both sides: "
        "share_a = sum(volume A) / (sum(volume A) + sum(volume B)) and ratio_a_to_b = "
        "sum(volume A) / sum(volume B). Venues count volume in their own units, so compare "
        "volumes only when both use the same unit."
    ),
    "spike": (
        "|close / previous close - 1| * 100 > threshold_pct, per symbol in time order. Uses only "
        "that bar and the one before: known when the bar closed."
    ),
    "wick": (
        "The larger of (high - max(open, close)) / max(open, close) and (min(open, close) - low) "
        "/ min(open, close), in percent, > threshold_pct. Uses only that bar."
    ),
    "zero_volume": "volume == 0 on that bar.",
    "flat": "open == high == low == close on that bar.",
    "spread_z": (
        "z = (spread - mean) / std with the mean and standard deviation of the whole selected "
        "period, flagged when |z| > z_threshold. It uses later bars, so it was not known at that "
        "bar's time; never read it as a signal you could have acted on."
    ),
    "caveat": (
        "A flag marks a bar to look at, not proof of wrong data. A spread is not a tradable "
        "arbitrage: it ignores fees, funding, latency, order book depth and different quote "
        "currencies of the venues."
    ),
}


def _num(value: Any) -> float | None:
    """A finite float, or ``None`` (never NaN or infinity in the output)."""
    if value is None:
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _check(
    a: str, b: str, threshold_pct: float, z_threshold: float, max_points: int, max_anomalies: int
) -> None:
    for name, symbol in (("A", a), ("B", b)):
        if not isinstance(symbol, str) or not symbol.strip() or len(symbol) > MAX_SYMBOL:
            raise ConfigError(
                f"symbol {name} must be a name of 1 to {MAX_SYMBOL} characters, got {symbol!r}."
            )
    if a == b:
        raise ConfigError(f"choose two different symbols to compare; both are '{a}'.")
    for name, value in (("threshold", threshold_pct), ("z threshold", z_threshold)):
        if not isinstance(value, int | float) or not math.isfinite(value) or value <= 0:
            raise ConfigError(f"the {name} must be a positive finite number, got {value!r}.")
    for name, value, (low, high) in (
        ("max-points", max_points, POINTS),
        ("max-anomalies", max_anomalies, ANOMALIES),
    ):
        if not low <= value <= high:
            raise ConfigError(f"{name} must be between {low} and {high}, got {value}.")


def _load(
    settings: Settings, dataset_id: str, a: str, b: str, start: str | None, end: str | None
) -> pl.DataFrame:
    """The rows of A and B in the period, with the price and volume columns as floats."""
    lazy = _scan(settings, dataset_id)
    schema = lazy.collect_schema()
    missing = [c for c in NEEDED if c not in schema]
    if missing:
        raise ConfigError(
            f"dataset '{dataset_id}' is not a price panel: it has no {', '.join(missing)}."
        )
    symbol = pl.col("symbol").cast(pl.String)
    found = set(
        lazy.select(symbol).filter(symbol.is_in([a, b])).unique().collect().to_series().to_list()
    )
    for name in (a, b):
        if name not in found:
            names = lazy.select(symbol).drop_nulls().unique().sort(symbol).head(20).collect()
            listed = ", ".join(names.to_series().to_list())
            raise ConfigError(f"dataset '{dataset_id}' has no symbol '{name}'. It has: {listed}.")
    floats = [pl.col(c).cast(pl.Float64) for c in (*PRICES, "volume")]
    frame = (
        _cut(lazy.with_columns(symbol), [a, b], start, end)
        .select(pl.col("datetime"), pl.col("symbol"), *floats)
        .collect()
    )
    for name in (a, b):
        if frame.filter(pl.col("symbol") == name).height == 0:
            raise DataError(
                f"symbol '{name}' has no rows in dataset '{dataset_id}' for that period."
            )
    return frame


def _valid(column: str) -> pl.Expr:
    col = pl.col(column)
    return col.is_not_null() & col.is_finite() & (col > 0)


def _side(frame: pl.DataFrame, name: str) -> tuple[pl.DataFrame, dict[str, Any]]:
    """One symbol's bars (the first row of a repeated timestamp kept, in file order) with its
    per-bar flags, and its health counts."""
    rows = frame.filter(pl.col("symbol") == name)
    bars = rows.unique(subset="datetime", keep="first", maintain_order=True).sort("datetime")
    volume = pl.col("volume")
    prices_ok = pl.all_horizontal(*[_valid(c) for c in PRICES])
    previous = pl.col("close").shift(1)
    body_high = pl.max_horizontal("open", "close")
    body_low = pl.min_horizontal("open", "close")
    wick = pl.max_horizontal(
        (pl.col("high") - body_high) / body_high, (body_low - pl.col("low")) / body_low
    )
    bars = bars.with_columns(
        pl.when(_valid("close") & previous.is_not_null() & previous.is_finite() & (previous > 0))
        .then((pl.col("close") / previous - 1) * 100)
        .alias("move_pct"),
        pl.when(prices_ok).then(wick * 100).alias("wick_pct"),
        (volume == 0).fill_null(False).alias("zero_volume"),
        (prices_ok & (pl.col("open") == pl.col("high")) & (pl.col("high") == pl.col("low")))
        .and_(pl.col("low") == pl.col("close"))
        .alias("flat"),
    )
    gaps = bars["datetime"].diff().dt.total_seconds().drop_nulls()
    gaps = gaps.filter(gaps > 0)
    mode: Any = gaps.mode().min() if len(gaps) else None
    health = {
        "bars": bars.height,
        "duplicate_bars": rows.height - bars.height,
        "invalid_price_bars": int(bars.filter(~_valid("close")).height),
        "zero_volume_bars": int(bars["zero_volume"].sum()),
        "null_volume_bars": int(bars.filter(volume.is_null() | volume.is_nan()).height),
        "negative_volume_bars": int(bars.filter(volume < 0).height),
        "flat_bars": int(bars["flat"].sum()),
    }
    return bars, {**health, "interval": interval_label(int(mode)) if mode else None}


def _spread(both: pl.DataFrame) -> tuple[pl.DataFrame, dict[str, Any]]:
    """The spread of the shared bars whose closes are valid, and its statistics."""
    priced = both.filter(_valid("close_a") & _valid("close_b"))
    raw = (pl.col("close_a") - pl.col("close_b")) / pl.col("close_b") * 10_000
    spread = priced.with_columns(raw.alias("spread_bps")).filter(pl.col("spread_bps").is_finite())
    out: dict[str, Any] = {
        "bars": spread.height,
        "excluded": {
            "invalid_price": both.height - priced.height,
            "non_finite": priced.height - spread.height,
        },
        "mean": None, "std": None, "min": None, "p05": None, "median": None, "p95": None,
        "max": None, "mean_abs": None, "reason": None, "std_reason": None,
    }  # fmt: skip
    if spread.height == 0:
        out["reason"] = (
            "no shared timestamp with a valid close on both sides"
            if both.height == 0 or priced.height == 0
            else "every shared spread is too large to represent"
        )
        out["std_reason"] = out["reason"]
        return spread, out
    s = spread["spread_bps"]
    out.update(
        mean=_num(s.mean()), min=_num(s.min()), p05=_num(s.quantile(0.05, "linear")),
        median=_num(s.median()), p95=_num(s.quantile(0.95, "linear")), max=_num(s.max()),
        mean_abs=_num(s.abs().mean()),
    )  # fmt: skip
    if out["mean"] is None:
        out["reason"] = "the spreads are too large to average"
    if spread.height < 2:
        out["std_reason"] = (
            "only one shared bar: a standard deviation needs two"
            if both.height == 1
            else f"only one of the {both.height} shared bars has a spread: a standard deviation "
            "needs two"
        )
    else:
        out["std"] = _num(s.std())
        if out["std"] is None:
            out["std_reason"] = "the spreads are too large for a standard deviation"
    return spread, out


def _volume(both: pl.DataFrame) -> dict[str, Any]:
    def ok(column: str) -> pl.Expr:
        col = pl.col(column)
        return col.is_not_null() & col.is_finite() & (col >= 0)

    rows = both.filter(ok("volume_a") & ok("volume_b"))
    total_a = _num(rows["volume_a"].sum()) if rows.height else 0.0
    total_b = _num(rows["volume_b"].sum()) if rows.height else 0.0
    out: dict[str, Any] = {
        "bars": rows.height, "a_total": total_a, "b_total": total_b,
        "share_a": None, "ratio_a_to_b": None, "reason": None,
    }  # fmt: skip
    if rows.height == 0:
        out["reason"] = "no shared bar with a valid volume on both sides"
    elif total_a is None or total_b is None:
        out["reason"] = "the volume totals are too large to represent"
    elif total_a == 0 and total_b == 0:
        out["reason"] = "the total volume of both sides is zero"
    else:
        out["share_a"] = _num(_share(total_a, total_b))
        if total_b > 0:
            out["ratio_a_to_b"] = _num(total_a / total_b)
        else:
            out["reason"] = "B's total volume is zero, so there is no ratio"
    return out


def _share(a: float, b: float) -> float:
    """``a / (a + b)`` for totals that are not negative and not both zero, without adding them:
    two finite totals may add up past the largest float."""
    if a >= b:
        return 1.0 / (1.0 + b / a)
    ratio = a / b
    return ratio / (1.0 + ratio)


def _zscores(spread: pl.DataFrame, stats: dict[str, Any], z_threshold: float) -> dict[str, Any]:
    mean, std = stats["mean"], stats["std"]
    out: dict[str, Any] = {
        "available": False,
        "look_ahead": True,
        "note": METHOD["spread_z"],
        "reason": None,
        "items": [],
    }
    if mean is None or std is None:
        out["reason"] = stats["std_reason"] or stats["reason"] or "no standard deviation"
        return out
    if std <= NOISE * max(abs(mean), 1.0):
        out["reason"] = "the spread is constant (any spread left is float rounding noise)"
        return out
    out["available"] = True
    z = spread.select("datetime", ((pl.col("spread_bps") - mean) / std).alias("value")).filter(
        pl.col("value").abs() > z_threshold
    )
    out["items"] = [
        {"datetime": t, "symbol": None, "kind": "spread_z", "value": v, "threshold": z_threshold,
         "known_at_bar": False}
        for t, v in z.iter_rows()
    ]  # fmt: skip
    return out


def _flags(bars: pl.DataFrame, name: str, threshold_pct: float) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    checks = (
        ("spike", pl.col("move_pct").abs() > threshold_pct, "move_pct", threshold_pct),
        ("wick", pl.col("wick_pct") > threshold_pct, "wick_pct", threshold_pct),
        ("zero_volume", pl.col("zero_volume"), "volume", None),
        ("flat", pl.col("flat"), "close", None),
    )
    for kind, condition, column, threshold in checks:
        hits = bars.filter(condition.fill_null(False)).select("datetime", column)
        found.extend(
            {"datetime": t, "symbol": name, "kind": kind, "value": v, "threshold": threshold,
             "known_at_bar": True}
            for t, v in hits.iter_rows()
        )  # fmt: skip
    return found


def _order(item: dict[str, Any]) -> tuple[Any, ...]:
    """The order of the flagged bars: by time, a bar without a time last, then symbol and kind."""
    when = item["datetime"]
    return (
        when is None,
        0 if when is None else when,
        item["symbol"] or "",
        KINDS.index(item["kind"]),
    )


def _series(spread: pl.DataFrame, max_points: int) -> dict[str, Any]:
    """The spread thinned to at most ``max_points``: per bucket of ``step`` bars the last
    timestamp and close and the lowest and highest spread, so a spike stays visible."""
    n = spread.height
    step = max(1, math.ceil(n / max_points))
    thin = (
        spread.with_row_index("i")
        .group_by((pl.col("i") // step).alias("bucket"), maintain_order=True)
        .agg(
            pl.col("datetime").last(),
            pl.col("spread_bps").last().alias("close"),
            pl.col("spread_bps").min().alias("low"),
            pl.col("spread_bps").max().alias("high"),
        )
    )
    return {
        "total": n,
        "step": step,
        "datetime": [_json_value(t) for t in thin["datetime"].to_list()],
        "close": [_num(v) for v in thin["close"].to_list()],
        "low": [_num(v) for v in thin["low"].to_list()],
        "high": [_num(v) for v in thin["high"].to_list()],
    }


def compare(
    settings: Settings,
    dataset_id: str,
    a: str,
    b: str,
    *,
    start: str | None = None,
    end: str | None = None,
    threshold_pct: float = 10.0,
    z_threshold: float = 4.0,
    max_points: int = 500,
    max_anomalies: int = 200,
) -> dict[str, Any]:
    """Spread of A against B, bar coverage, volume share and flagged bars of one dataset.

    Read-only research output: the list of flagged bars and the spread series are capped
    (``max_anomalies``, ``max_points``) and the true totals are given beside them."""
    _check(a, b, threshold_pct, z_threshold, max_points, max_anomalies)
    frame = _load(settings, dataset_id, a, b, start, end)
    bars_a, health_a = _side(frame, a)
    bars_b, health_b = _side(frame, b)
    interval_a, interval_b = health_a.pop("interval"), health_b.pop("interval")
    if interval_a and interval_b and interval_a != interval_b:
        raise ConfigError(
            f"'{a}' has {interval_a} bars and '{b}' has {interval_b} bars. Compare two symbols "
            "with the same bar length."
        )
    # Each side has one row per timestamp, so both joins are one to one.
    left = bars_a.select(
        "datetime", pl.col("close").alias("close_a"), pl.col("volume").alias("volume_a"),
        pl.lit(True).alias("in_a"),
    )  # fmt: skip
    right = bars_b.select(
        "datetime", pl.col("close").alias("close_b"), pl.col("volume").alias("volume_b"),
        pl.lit(True).alias("in_b"),
    )  # fmt: skip
    full = left.join(right, on="datetime", how="full", coalesce=True)
    both = left.join(right, on="datetime", how="inner").sort("datetime")
    only_a = full.filter(pl.col("in_b").is_null()).height
    only_b = full.filter(pl.col("in_a").is_null()).height
    first = both["datetime"].min() if both.height else None
    last = both["datetime"].max() if both.height else None
    spread, spread_stats = _spread(both)
    zscore = _zscores(spread, spread_stats, z_threshold)
    items = _flags(bars_a, a, threshold_pct) + _flags(bars_b, b, threshold_pct)
    items += zscore.pop("items")
    items.sort(key=_order)
    by_kind = {k: sum(1 for r in items if r["kind"] == k) for k in KINDS}
    shown = [
        {**r, "datetime": _json_value(r["datetime"]), "value": _num(r["value"])}
        for r in items[:max_anomalies]
    ]
    return {
        "dataset": dataset_id,
        "a": a,
        "b": b,
        "start": start,
        "end": end,
        "interval": {"a": interval_a, "b": interval_b},
        "thresholds": {"pct": threshold_pct, "z": z_threshold},
        "method": METHOD,
        "coverage": {
            "a_bars": bars_a.height,
            "b_bars": bars_b.height,
            "both": both.height,
            "only_a": only_a,
            "only_b": only_b,
            "first_shared": _json_value(first),
            "last_shared": _json_value(last),
        },
        "spread": spread_stats,
        "volume": _volume(both),
        "health": {"a": health_a, "b": health_b},
        "zscore": zscore,
        "anomalies": {
            "total": len(items),
            "by_kind": by_kind,
            "truncated": len(items) > max_anomalies,
            "items": shown,
        },
        "series": _series(spread, max_points),
    }


def _fmt(value: Any, digits: int = 2) -> str:
    return "-" if value is None else f"{value:,.{digits}f}"


def text(out: dict[str, Any]) -> str:
    """The result as Markdown for the terminal (``--json`` gives the whole document)."""
    cov, spread, vol, flags = out["coverage"], out["spread"], out["volume"], out["anomalies"]
    lines = [
        f"## Spread of {out['a']} against {out['b']} ({out['dataset']})",
        "",
        f"- Bars: {cov['both']} shared, {cov['only_a']} only in {out['a']}, "
        f"{cov['only_b']} only in {out['b']}",
        f"- Spread bps: mean {_fmt(spread['mean'])}, std {_fmt(spread['std'])}, "
        f"min {_fmt(spread['min'])}, median {_fmt(spread['median'])}, max {_fmt(spread['max'])} "
        f"over {spread['bars']} bars" + (f" ({spread['reason']})" if spread["reason"] else ""),
        f"- Volume share of {out['a']}: {_fmt(vol['share_a'], 4)}"
        + (f" ({vol['reason']})" if vol["reason"] else ""),
        f"- Flagged bars: {flags['total']} ("
        + ", ".join(f"{k} {n}" for k, n in flags["by_kind"].items())
        + ")",
        "",
        "| Time (UTC) | Symbol | Flag | Value | Known at the bar |",
        "|---|---|---|---:|---|",
    ]
    lines += [
        f"| {r['datetime']} | {r['symbol'] or 'spread'} | {r['kind']} | {_fmt(r['value'], 4)} "
        f"| {'yes' if r['known_at_bar'] else 'no (whole-period z-score)'} |"
        for r in flags["items"]
    ]
    if flags["truncated"]:
        lines.append(f"\nShowing {len(flags['items'])} of {flags['total']} flagged bars.")
    lines += ["", f"Spread z-score: {out['zscore']['note']}", "", METHOD["caveat"]]
    return "\n".join(lines)
