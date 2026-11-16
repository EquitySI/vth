"""Compare alphas as a pool (Spec 26 section 5.6).

The inputs are the equity curves of each alpha's latest successful backtest (or a run the caller
names). Everything is computed from daily returns with Polars: the correlation of each pair on the
days both have, each alpha's compounded return, the equal-weight pool (the mean return of the
alphas that traded the day) and the alphas outside the pool that move least with it."""

from __future__ import annotations

import math
from typing import Any

import polars as pl

from vector_trading.errors import ConfigError
from vector_trading.services import library
from vector_trading.services.store import Store

YEAR = 252  # trading days a year used for the pool's Sharpe and annual return
MAX_POOL = 40


def _daily(store: Store, run_id: str) -> pl.DataFrame | None:
    """``d`` (UTC date) and ``r`` (daily return) of a run's equity curve."""
    series = store.get_series(run_id, "equity")
    if not series or not series.get("datetime"):
        return None
    frame = (
        pl.DataFrame({"t": series["datetime"], "e": series["equity"]})
        .with_columns(pl.col("t").str.to_datetime(time_zone="UTC").dt.date().alias("d"))
        .group_by("d", maintain_order=True)
        .agg(pl.col("e").last())
        .sort("d")
        .with_columns(pl.col("e").pct_change().alias("r"))
        .drop_nulls("r")
    )
    return frame.select("d", "r") if frame.height else None


def _wide(frames: dict[str, pl.DataFrame]) -> pl.DataFrame:
    long = pl.concat([f.with_columns(pl.lit(name).alias("name")) for name, f in frames.items()])
    wide = long.pivot(on="name", index="d", values="r").sort("d")
    return wide.select("d", *frames)


def _pairs(wide: pl.DataFrame, left: list[str], right: list[str]) -> list[list[Any]]:
    """Pearson correlation and common days of every (left, right) pair, in one pass."""
    exprs: list[pl.Expr] = []
    for i, a in enumerate(left):
        for j, b in enumerate(right):
            both = pl.col(a).is_not_null() & pl.col(b).is_not_null()
            exprs.append(pl.corr(pl.col(a).filter(both), pl.col(b).filter(both)).alias(f"r{i}_{j}"))
            exprs.append(both.sum().alias(f"n{i}_{j}"))
    row = wide.select(exprs).row(0, named=True)
    return [
        [
            {"r": _clean(row[f"r{i}_{j}"]), "n": int(row[f"n{i}_{j}"])}
            for j in range(len(right))
        ]
        for i in range(len(left))
    ]  # fmt: skip


def _clean(value: Any) -> float | None:
    return None if value is None or not math.isfinite(value) else float(value)


def _sharpe(ret: pl.Series) -> float | None:
    mean, std = ret.mean(), ret.std()
    if mean is None or std is None or float(std) == 0.0:  # type: ignore[arg-type]
        return None
    return _clean(float(mean) / float(std) * math.sqrt(YEAR))  # type: ignore[arg-type]


def _stats(ret: pl.Series, curve: pl.Series, dates: pl.Series) -> dict[str, Any]:
    days = ret.len()
    total = float(curve[-1]) if days else 0.0
    annual = (1 + total) ** (YEAR / days) - 1 if days and 1 + total > 0 else None
    worst = float((((1 + curve) / (1 + curve).cum_max()) - 1).min()) if days else 0.0  # type: ignore[arg-type]
    return {
        "days": days,
        "sharpe": _sharpe(ret),
        "annual_return": _clean(annual) if annual is not None else None,
        "total_return": total,
        "mdd": worst,
        "start": str(dates[0]) if days else None,
        "end": str(dates[-1]) if days else None,
    }


def build(
    store: Store,
    names: list[str],
    runs: dict[str, str] | None = None,
    suggest: bool = True,
    candidates: int = 12,
) -> dict[str, Any]:
    """Correlation, curves, pool statistics and suggestions for the alphas ``names``."""
    names = list(dict.fromkeys(names))
    if not names:
        raise ConfigError("the pool is empty. Tick alphas in the library to compare them.")
    if len(names) > MAX_POOL:
        raise ConfigError(f"a pool compares at most {MAX_POOL} alphas, got {len(names)}.")
    latest = library.latest_runs(store)
    chosen = {n: (runs or {}).get(n) or (latest.get(n) or {}).get("id") for n in names}
    frames: dict[str, pl.DataFrame] = {}
    missing: list[str] = []
    for name, run_id in chosen.items():
        frame = _daily(store, run_id) if run_id else None
        if frame is None:
            missing.append(name)
        else:
            frames[name] = frame
    if not frames:
        raise ConfigError(
            f"none of {', '.join(names[:5])} has a successful backtest. Run them first."
        )
    members = list(frames)
    rivals = {n: r for n, r in latest.items() if n not in members} if suggest else {}
    rival_frames = {n: f for n in rivals if (f := _daily(store, rivals[n]["id"])) is not None}
    wide = _wide({**frames, **rival_frames})
    inner = wide.select("d", *members)
    pooled = inner.select(pl.mean_horizontal(*members).alias("pool"), "d").drop_nulls("pool")
    ret = pooled["pool"]
    curve = (1 + ret).cum_prod() - 1
    result_curves = inner.with_columns(
        *[((1 + pl.col(m).fill_null(0.0)).cum_prod() - 1).alias(m) for m in members]
    ).join(
        pooled.with_columns(((1 + pl.col("pool")).cum_prod() - 1).alias("pool")),
        on="d",
        how="left",
    )
    result_curves = result_curves.with_columns(pl.col("pool").forward_fill().fill_null(0.0))
    matrix = _pairs(inner, members, members)
    own = {m: frames[m] for m in members}
    out: dict[str, Any] = {
        "alphas": members,
        "runs": {m: chosen[m] for m in members},
        "missing": missing,
        "matrix": [[c["r"] for c in row] for row in matrix],
        "counts": [[c["n"] for c in row] for row in matrix],
        "dates": [str(d) for d in result_curves["d"]],
        "curves": {m: [_clean(v) for v in result_curves[m]] for m in members},
        "pool": {
            "curve": [_clean(v) for v in result_curves["pool"]],
            **_stats(ret, curve, pooled["d"]),
        },
        "members": [
            {
                "alpha": m,
                "run": chosen[m],
                "days": own[m].height,
                "total_return": float((1 + own[m]["r"]).product() - 1),
                "sharpe": _sharpe(own[m]["r"]),
                "mean_abs_corr": _mean_abs(matrix, i),
            }
            for i, m in enumerate(members)
        ],
        "suggestions": [],
    }
    if rival_frames and ret.len() > 1:
        wide_pool = wide.join(pooled.select("d", "pool"), on="d", how="left")
        rv = list(rival_frames)
        against = _pairs(wide_pool, rv, members)
        with_pool = _pairs(wide_pool, rv, ["pool"])
        rows = []
        for k, name in enumerate(rv):
            rs = [c["r"] for c in against[k] if c["r"] is not None]
            metrics = rivals[name]["metrics"] or {}
            rows.append(
                {
                    "alpha": name,
                    "run": rivals[name]["id"],
                    "sharpe": metrics.get("sharpe_ratio"),
                    "total_return": metrics.get("total_return"),
                    "max_corr": max((abs(r) for r in rs), default=None),
                    "mean_abs_corr": sum(abs(r) for r in rs) / len(rs) if rs else None,
                    "pool_corr": with_pool[k][0]["r"],
                }
            )
        rows = [r for r in rows if r["mean_abs_corr"] is not None]
        rows.sort(key=lambda r: r["mean_abs_corr"])
        out["suggestions"] = rows[:candidates]
        out["candidates"] = len(rows)
    return out


def _mean_abs(matrix: list[list[dict[str, Any]]], i: int) -> float | None:
    rest = [abs(c["r"]) for j, c in enumerate(matrix[i]) if j != i and c["r"] is not None]
    return sum(rest) / len(rest) if rest else None
