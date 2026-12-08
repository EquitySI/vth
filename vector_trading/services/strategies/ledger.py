"""The ledgers of a fit (Spec 40 sections 5.2, 5.3 and 6): the blend of the members' targets
with each window's weights, its passes with and without costs, and the contributions."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from vector_trading.services.backtest import iso_table
from vector_trading.services.strategies import members as member_runs
from vector_trading.services.strategies import stats
from vector_trading.services.strategies.members import Member, Setup
from vector_trading.services.strategies.panel import Bars, day_of

BLOCK_KEYS = (
    "total_return",
    "sharpe_ratio",
    "annual_volatility",
    "max_drawdown",
    "fee_rate",
    "turnover",
    "cost_drag",
    "win_rate",
    "round_trips",
)

#: The weights in force on each day.
Schedule = Mapping[date, Mapping[str, float]]


@dataclass(frozen=True)
class Pass:
    """One backtest of a target over a period, with its metrics block."""

    result: Any
    block: dict[str, Any]


def schedule(spans: Sequence[tuple[Sequence[date], Mapping[str, float]]]) -> Schedule:
    """The weights of each test day, from ``(test days, weights)`` of every fold."""
    return {day: weights for days, weights in spans for day in days}


def blended(bars: Bars, members: Mapping[str, Member], weights: Schedule) -> list[float]:
    """The net target of every row: the sum of each member's target times its weight that
    day, added in name order."""
    out = [0.0] * len(bars.ns)
    for i, day in enumerate(bars.row_days):
        held = weights.get(day)
        if held is None:
            continue
        total = 0.0
        for name in sorted(held):
            total += members[name].target[i] * held[name]
        out[i] = total
    return out


def run(setup: Setup, target: list[float], first: date, last: date, cancel: Any = None) -> Pass:
    """The pass with costs, and its ``cost_drag`` from the same pass without them."""
    result = member_runs.simulate(setup, setup.bars, target, first, last, cancel=cancel)
    free = member_runs.simulate(setup, setup.bars, target, first, last, False, cancel)
    block = {key: result.metrics.get(key) for key in BLOCK_KEYS}
    gross, net = free.metrics.get("cagr"), result.metrics.get("cagr")
    block["cost_drag"] = None if gross is None or net is None else gross - net
    return Pass(result, block)


def in_sample(
    setup: Setup,
    returns: Mapping[str, Mapping[date, float]],
    trained: Sequence[tuple[Sequence[date], Mapping[str, float]]],
) -> tuple[dict[str, Any], list[float | None]]:
    """The mean over the folds of each fold's blend of returns on its own training window, and
    each fold's training Sharpe. A blend of returns has no fees or round trips of its own."""
    sharpes: list[float | None] = []
    volatilities: list[float | None] = []
    drawdowns: list[float | None] = []
    for days, weights in trained:
        series = [
            sum(weights[n] * returns[n].get(day, 0.0) for n in sorted(weights)) for day in days
        ]
        sharpes.append(stats.sharpe(series, setup.days_per_year, setup.risk_free))
        volatilities.append(stats.volatility(series, setup.days_per_year))
        drawdowns.append(stats.max_drawdown(series))
    block: dict[str, Any] = dict.fromkeys(BLOCK_KEYS)
    block["sharpe_ratio"] = _average(sharpes)
    block["annual_volatility"] = _average(volatilities)
    block["max_drawdown"] = _average(drawdowns)
    return block, sharpes


def _average(values: Sequence[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return sum(known) / len(known) if known else None


def day_equity(result: Any, first: date) -> dict[date, float]:
    """The last equity of each day of a pass, from ``first``."""
    out: dict[date, float] = {}
    for moment, value in zip(result.equity["datetime"], result.equity["equity"], strict=True):
        day = day_of(member_runs._ns(moment))
        if day >= first:
            out[day] = value
    return out


def period_return(equity: Mapping[date, float], days: Sequence[date], cash: float) -> float | None:
    """The ledger's return over ``days``."""
    before = cash
    for day in sorted(equity):
        if day >= days[0]:
            break
        before = equity[day]
    inside = [equity[d] for d in days if d in equity]
    if not inside or not before:
        return None
    return inside[-1] / before - 1.0


@dataclass(frozen=True)
class Contributions:
    #: Each member's contribution over the period.
    total: dict[str, float]
    residual: float
    #: One row per day: ``datetime``, each member's cumulative contribution, ``residual``.
    series: dict[str, list[Any]]


def contributions(
    setup: Setup,
    members: Mapping[str, Member],
    weights: Schedule,
    result: Any,
    first: date,
    last: date,
) -> Contributions:
    """Each member's weighted target times the close-to-close return to the next bar, times the
    ledger's equity at the decision, over ``initial_cash``. Before costs; what is left of the
    total return is the residual."""
    bars = setup.bars
    close = bars.columns["close"]
    factor = bars.columns.get("adj_factor")
    price = close if factor is None else [c * f for c, f in zip(close, factor, strict=True)]
    held_equity = {
        member_runs._ns(moment): value
        for moment, value in zip(result.equity["datetime"], result.equity["equity"], strict=True)
    }
    names = sorted({name for held in weights.values() for name in held})
    gains: dict[date, dict[str, float]] = {}
    for i in range(len(bars.ns) - 1):
        day = bars.row_days[i]
        after = bars.row_days[i + 1]
        if bars.symbols[i + 1] != bars.symbols[i] or not first <= day or after > last:
            continue
        equity = held_equity.get(bars.ns[i])
        if equity is None or not price[i]:
            continue
        move = price[i + 1] / price[i] - 1.0
        gain = gains.setdefault(after, {})
        held = weights.get(day, {})
        for name in sorted(held):
            part = held[name] * members[name].target[i] * move * equity / setup.cash
            gain[name] = gain.get(name, 0.0) + part

    ledger = day_equity(result, first)
    running = dict.fromkeys(names, 0.0)
    series: dict[str, list[Any]] = {"datetime": [], **{n: [] for n in names}, "residual": []}
    for day in sorted(ledger):
        for name, part in gains.get(day, {}).items():
            running[name] += part
        series["datetime"].append(day.isoformat())
        for name in names:
            series[name].append(running[name])
        series["residual"].append(ledger[day] / setup.cash - 1.0 - sum(running.values()))
    total_return = result.metrics.get("total_return") or 0.0
    return Contributions(dict(running), total_return - sum(running.values()), series)


def equity_table(result: Any) -> dict[str, list[Any]]:
    """``datetime``, ``equity`` and ``drawdown`` of a pass."""
    wanted = {key: result.equity[key] for key in ("datetime", "equity", "drawdown")}
    return iso_table(wanted) or {}
