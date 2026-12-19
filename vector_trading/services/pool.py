"""Compare alphas as a pool (Spec 26 section 5.6).

The inputs are the equity curves of each alpha's latest successful backtest (or a run the caller
names). Everything is computed from daily returns with Polars: the correlation of each pair on the
days both have, each alpha's compounded return, the equal-weight pool (the mean return of the
alphas that traded the day) and the alphas outside the pool that move least with it.

With ``weights`` or ``custom`` the result also has a ``portfolio``: the pool weighted equally, by
inverse volatility or by the caller's weights, with its equity, drawdown, Sharpe, diversification
ratio and a table of each alpha on its own days. A call without them returns what it always
did."""

from __future__ import annotations

import math
from typing import Any

import polars as pl

from vector_trading.errors import ConfigError
from vector_trading.services import library
from vector_trading.services.store import Store

YEAR = 252  # trading days a year used for the pool's Sharpe and annual return
MAX_POOL = 40
#: The pool's own column names: the date and the pool's return. An alpha name is lower case
#: (``registry.NAME_RE``), so it is never one of them.
DAY = "#day"
POOL = "#pool"


def _daily(store: Store, run_id: str) -> pl.DataFrame | None:
    """``DAY`` (UTC date) and ``r`` (daily return) of a run's equity curve."""
    series = store.get_series(run_id, "equity")
    if not series or not series.get("datetime"):
        return None
    frame = (
        pl.DataFrame({"t": series["datetime"], "e": series["equity"]})
        .with_columns(pl.col("t").str.to_datetime(time_zone="UTC").dt.date().alias(DAY))
        .group_by(DAY, maintain_order=True)
        .agg(pl.col("e").last())
        .sort(DAY)
        .with_columns(pl.col("e").pct_change().alias("r"))
        .drop_nulls("r")
    )
    return frame.select(DAY, "r") if frame.height else None


def _wide(frames: dict[str, pl.DataFrame]) -> pl.DataFrame:
    long = pl.concat([f.with_columns(pl.lit(name).alias("name")) for name, f in frames.items()])
    wide = long.pivot(on="name", index=DAY, values="r").sort(DAY)
    return wide.select(DAY, *frames)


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
    """The annual Sharpe; None when the std is 0 or float rounding (``_vol``)."""
    mean, std = ret.mean(), _vol(ret)
    if mean is None or not std:
        return None
    return _clean(float(mean) / std * math.sqrt(YEAR))  # type: ignore[arg-type]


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
    weights: str | None = None,
    custom: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Correlation, curves, pool statistics and suggestions for the alphas ``names``."""
    weighted = weights is not None or custom is not None
    method = _check_options(names, weights, custom) if weighted else ""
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
    inner = wide.select(DAY, *members)
    pooled = inner.select(pl.mean_horizontal(*members).alias(POOL), DAY).drop_nulls(POOL)
    ret = pooled[POOL]
    curve = (1 + ret).cum_prod() - 1
    result_curves = inner.with_columns(
        *[((1 + pl.col(m).fill_null(0.0)).cum_prod() - 1).alias(m) for m in members]
    ).join(
        pooled.with_columns(((1 + pl.col(POOL)).cum_prod() - 1).alias(POOL)),
        on=DAY,
        how="left",
    )
    result_curves = result_curves.with_columns(pl.col(POOL).forward_fill().fill_null(0.0))
    matrix = _pairs(inner, members, members)
    own = {m: frames[m] for m in members}
    out: dict[str, Any] = {
        "alphas": members,
        "runs": {m: chosen[m] for m in members},
        "missing": missing,
        "matrix": [[c["r"] for c in row] for row in matrix],
        "counts": [[c["n"] for c in row] for row in matrix],
        "dates": [str(d) for d in result_curves[DAY]],
        "curves": {m: [_clean(v) for v in result_curves[m]] for m in members},
        "pool": {
            "curve": [_clean(v) for v in result_curves[POOL]],
            **_stats(ret, curve, pooled[DAY]),
        },
        "members": [
            {
                "alpha": m,
                "run": chosen[m],
                "days": own[m].height,
                "total_return": _clean((1 + own[m]["r"]).product() - 1),
                "sharpe": _sharpe(own[m]["r"]),
                "mean_abs_corr": _mean_abs(matrix, i),
            }
            for i, m in enumerate(members)
        ],
        "suggestions": [],
    }
    if rival_frames and ret.len() > 1:
        wide_pool = wide.join(pooled.select(DAY, POOL), on=DAY, how="left")
        rv = list(rival_frames)
        against = _pairs(wide_pool, rv, members)
        with_pool = _pairs(wide_pool, rv, [POOL])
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
    if weighted:
        out["portfolio"] = _portfolio(own, method, custom, missing)
    return out


def _mean_abs(matrix: list[list[dict[str, Any]]], i: int) -> float | None:
    rest = [abs(c["r"]) for j, c in enumerate(matrix[i]) if j != i and c["r"] is not None]
    return sum(rest) / len(rest) if rest else None


# -- the weighted pool (PORT-00) ----------------------------------------------------------------

METHODS = ("equal", "inverse_vol", "custom")
#: Spellings an older caller or a stored request may still send, and the method each names.
ALIASES = {"inverse-vol": "inverse_vol"}
MIN_WEIGHTED = 2
#: A standard deviation at most this share of the series' mean absolute daily return is float
#: rounding (``pct_change`` of float64 equity errs by about 1e-16 of a return), not volatility.
NOISE = 1e-9
#: The smallest weight kept, as a share of the largest; below it a weight would round to 0.
MIN_RATIO = 1e-12
RULE = (
    "union: each day is weighted over the alphas that have a return that day, their weights "
    "renormalised to sum to 1"
)
IN_SAMPLE = (
    "Inverse-volatility weights are fitted on the same period that the figures measure: they use "
    "that period's future, so these figures are in-sample, not out of sample."
)
CORRELATION = (
    "Correlations and the diversification ratio are measured on the whole period shown; they "
    "describe that period and are not a forecast."
)
CURVES = (
    "The combined curve mixes the stored equity curves of separate backtests. It ignores netting "
    "of positions between alphas, shared fees and capacity, so it is not a tradable result and "
    "says nothing about whether combining improves returns."
)
TURNOVER = (
    "Not computed: the pool reads only equity curves. Combined turnover needs the alphas' "
    "positions, and netting between alphas cannot be seen in their equity."
)


def canonical(method: str) -> str:
    """The method's name in ``METHODS``: an alias becomes the name it stands for."""
    return ALIASES.get(method, method)


def _check_options(names: list[str], weights: str | None, custom: dict[str, float] | None) -> str:
    """The weight method, or a ConfigError that names what is wrong with the options."""
    method = canonical(weights or "custom")
    if method not in METHODS:
        raise ConfigError(f"unknown weight method {method!r}: use {', '.join(METHODS)}.")
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        raise ConfigError(f"an alpha is named more than once: {', '.join(twice)}.")
    if len(names) < MIN_WEIGHTED:
        raise ConfigError(f"weights need at least {MIN_WEIGHTED} alphas, got {len(names)}.")
    if len(names) > MAX_POOL:
        raise ConfigError(f"a pool compares at most {MAX_POOL} alphas, got {len(names)}.")
    if method != "custom":
        if custom:
            raise ConfigError("weight values are taken only with the custom method.")
        return method
    if not custom:
        raise ConfigError("the custom method needs a weight for every alpha (alpha=weight).")
    extra = [k for k in custom if k not in names]
    if extra:
        raise ConfigError(f"weights for alphas not in the pool: {', '.join(extra)}.")
    absent = [n for n in names if n not in custom]
    if absent:
        raise ConfigError(f"no weight for: {', '.join(absent)}.")
    for name, value in custom.items():
        if not isinstance(value, int | float) or not math.isfinite(value):
            raise ConfigError(f"the weight of {name} must be a finite number, got {value!r}.")
        if value <= 0:
            raise ConfigError(
                f"the weight of {name} must be positive, got {value!r}; leave the alpha out "
                "instead of giving it 0."
            )
    return method


def _std(values: pl.Series) -> float | None:
    """Sample standard deviation (as ``_sharpe``), or None with fewer than 2 values."""
    if values.len() < 2:
        return None
    return _clean(values.std())


def _vol(values: pl.Series, scale: float | None = None) -> float | None:
    """Sample std, 0.0 when it is rounding noise (at most ``NOISE`` of ``scale``, by default the
    mean absolute value), or None with fewer than 2 values."""
    std = _std(values)
    if std is None:
        return None
    level = float(values.abs().mean()) if scale is None else scale  # type: ignore[arg-type]
    return 0.0 if std <= NOISE * level else std


def _annual(std: float | None) -> float | None:
    return None if std is None else _clean(std * math.sqrt(YEAR))


def _nominal(
    frames: dict[str, pl.DataFrame], method: str, custom: dict[str, float] | None
) -> dict[str, float]:
    if method == "equal":
        raw = {m: 1.0 for m in frames}
    elif method == "custom":
        raw = {m: float((custom or {})[m]) for m in frames}
    else:
        raw = {}
        for m, f in frames.items():
            std = _vol(f["r"])
            if std is None:
                raise ConfigError(
                    f"inverse_vol: the volatility of {m} is undefined (fewer than 2 daily "
                    "returns). Use equal or custom weights."
                )
            if std == 0.0:
                raise ConfigError(
                    f"inverse_vol: the volatility of {m} is zero, 1/volatility is undefined. "
                    "Use equal or custom weights."
                )
            raw[m] = 1.0 / std
    top = max(raw.values())  # divide by the largest first: the plain sum can overflow
    scaled = {m: v / top for m, v in raw.items()}
    for m, v in scaled.items():
        if v < MIN_RATIO:
            raise ConfigError(
                f"the weight of {m} is less than {MIN_RATIO:g} of the largest weight, so it "
                "would round to 0. Leave the alpha out or use closer weights."
            )
    total = sum(scaled.values())
    return {m: v / total for m, v in scaled.items()}


def _diversification(wide: pl.DataFrame, w: dict[str, float]) -> dict[str, Any]:
    """Weighted average volatility / portfolio volatility on the days every alpha has."""
    members = list(w)
    both = wide.drop_nulls(members)
    days = both.height
    out: dict[str, Any] = {
        "ratio": None,
        "weighted_vol": None,
        "portfolio_vol": None,
        "days": days,
        "alphas": len(members),
        "reason": None,
    }
    if days < 2:
        out["reason"] = f"fewer than 2 days where all {len(members)} alphas have a return ({days})"
        return out
    port = both.select(pl.sum_horizontal(*[pl.col(m) * w[m] for m in members]))[:, 0]
    size = both.select(pl.sum_horizontal(*[pl.col(m).abs() * w[m] for m in members]))[:, 0]
    stds = [_vol(both[m]) for m in members]
    pstd = _vol(port, float(size.mean()))  # type: ignore[arg-type]
    if any(s is None for s in stds) or pstd is None:
        out["reason"] = "a volatility is not defined on the shared days"
        return out
    if not any(stds):
        out["reason"] = (
            "no alpha's return varies on the shared days (volatility 0), as when none of them "
            "trades there"
        )
        return out
    if pstd == 0.0:
        out["reason"] = (
            "the combined return does not move beyond float rounding on the shared days "
            "(volatility 0): the alphas offset each other"
        )
        return out
    avg = sum(w[m] * s for m, s in zip(members, stds, strict=True) if s is not None)
    out.update(ratio=_clean(avg / pstd), weighted_vol=_annual(avg), portfolio_vol=_annual(pstd))
    return out


def _row(ret: pl.Series, dates: pl.Series, scale: float | None = None) -> dict[str, Any]:
    """``_stats`` plus the annual volatility; no Sharpe when the volatility is 0 or noise."""
    curve = (1 + ret).cum_prod() - 1
    stats = _stats(ret, curve, dates)
    vol = _vol(ret, scale)
    if not vol:
        stats["sharpe"] = None
    return {**stats, "vol": _annual(vol)}


def _check_equity(frames: dict[str, pl.DataFrame]) -> None:
    """A return of -100% or worse, or a non-finite one, means the equity reached 0 or below."""
    for m, f in frames.items():
        bad = f.filter(~pl.col("r").is_finite() | (pl.col("r") <= -1))
        if bad.height:
            raise ConfigError(
                f"the equity of {m} falls to 0 or below on {bad[DAY][0]}: its daily returns "
                "after that day are not defined. Leave it out of the weighted pool."
            )


def _portfolio(
    frames: dict[str, pl.DataFrame],
    method: str,
    custom: dict[str, float] | None,
    missing: list[str],
) -> dict[str, Any]:
    if method == "custom" and missing:
        raise ConfigError(f"no successful backtest: {', '.join(missing)}. Run them first.")
    if len(frames) < MIN_WEIGHTED:
        raise ConfigError(
            f"weights need at least {MIN_WEIGHTED} alphas with a backtest, got {len(frames)}."
        )
    _check_equity(frames)
    w = _nominal(frames, method, custom)
    members = list(w)
    wide = _wide(frames)
    active = [pl.col(m).is_not_null() for m in members]
    weight = pl.sum_horizontal(
        *[a.cast(pl.Float64) * w[m] for a, m in zip(active, members, strict=True)]
    )
    daily = wide.select(
        DAY,
        (pl.sum_horizontal(*[pl.col(m) * w[m] for m in members]) / weight).alias("r"),
        (pl.sum_horizontal(*[pl.col(m).abs() * w[m] for m in members]) / weight).alias("a"),
        pl.sum_horizontal(*[a.cast(pl.Int32) for a in active]).alias("n"),
    )
    ret = daily["r"]
    curve = (1 + ret).cum_prod() - 1
    level = 1 + curve
    drawdown = level / level.cum_max() - 1
    notes = [CORRELATION, CURVES]
    if method == "inverse_vol":
        notes.insert(0, IN_SAMPLE)
    return {
        "method": method,
        "weights": w,
        "rule": RULE,
        "in_sample": method == "inverse_vol",
        "dates": [str(d) for d in daily[DAY]],
        "equity": [_clean(v) for v in curve],
        "drawdown": [_clean(v) for v in drawdown],
        "alphas_per_day": [int(n) for n in daily["n"]],
        "stats": {
            **_row(ret, daily[DAY], float(daily["a"].mean())),  # type: ignore[arg-type]
            "alphas": len(members),
            "overlap_days": int((daily["n"] == len(members)).sum()),
        },
        "diversification": _diversification(wide, w),
        "table": [
            {"alpha": m, "weight": w[m], **_row(frames[m]["r"], frames[m][DAY])} for m in members
        ],
        "turnover": {"value": None, "reason": TURNOVER},
        "notes": notes,
    }
