"""The combination of a Returns view (``strategies returns --method``): the candidates' daily
returns mixed with weights that are fitted walk-forward, as a fit does it (Spec 40 section 18).

The folds, the selection and the weights are those of ``windows``; every window reads days up to
its own end, so a weight never uses a day of the period it is judged on. The result is a mix of
daily returns, not a backtest: no order, no netting and no costs of its own beyond those each
candidate's backtest paid. Nothing is stored.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, cast

from vector_trading.services.strategies import ledger, panel, stats, windows
from vector_trading.services.strategies.errors import StrategyInvalid, invalid
from vector_trading.services.strategies.members import Setup
from vector_trading.services.strategies.request import DEFAULTS, normalise

__all__ = ["START", "combine"]

#: What the combined equity starts from.
START = 10_000.0
#: Ranks the candidates of a window when their days per year are unknown or differ: the order of
#: Sharpe ratios is the same for every number of days.
_RANK_DAYS = 365


@dataclass(frozen=True)
class _Rates:
    """What ``ledger.in_sample`` reads of a fit's setup."""

    days_per_year: int
    risk_free: float = 0.0


@dataclass(frozen=True)
class _Window:
    selection: windows.Selection
    weights: windows.Weights


Spans = Sequence[tuple[Sequence[date], Mapping[str, float]]]


def _limits(method: str, given: Mapping[str, float | None]) -> dict[str, Any]:
    """The method with its limits, the defaults filled in, or the refusal ``weights`` by the
    ranges of a fit request."""
    asked = {key: value for key, value in given.items() if value is not None}
    request = {
        "dataset": "returns",
        "profile": "none",
        "candidates": [{"alpha": "any"}],
        "weights": {"method": method, **asked},
    }
    try:
        return dict(normalise(request)["weights"])
    except StrategyInvalid as exc:
        raise _weights(exc) from exc


def _weights(exc: StrategyInvalid) -> StrategyInvalid:
    """A refusal of the request or of a window, with the reason ``weights``."""
    return invalid([(p["field"], p["message"]) for p in exc.problems], reason="weights")


def _window(
    returns: windows.Returns,
    days: Sequence[date],
    train: Sequence[date],
    limits: Mapping[str, Any],
    days_per_year: int,
    previous: Mapping[str, float] | None,
    label: str,
) -> _Window:
    corr = DEFAULTS["correlation"]
    selection = windows.select(returns, days, train, corr, days_per_year, 0.0)
    try:
        weights = windows.blend(
            returns,
            selection.kept,
            train,
            limits,
            corr["min_days"],
            previous,
            len(returns) == 1,
            label,
        )
    except StrategyInvalid as exc:
        raise _weights(exc) from exc
    return _Window(selection, weights)


def _mixed(returns: windows.Returns, spans: Spans) -> list[float]:
    """The return of the mix on each day of ``spans``, with the weights of its span."""
    return [
        math.fsum(weights[name] * returns[name][day] for name in sorted(weights))
        for days, weights in spans
        for day in days
    ]


def _growth(daily: Sequence[float]) -> list[float]:
    level, out = START, []
    for value in daily:
        level *= 1.0 + value
        out.append(level)
    return out


def _drawdown(equity: Sequence[float]) -> list[float]:
    peak, out = START, []
    for value in equity:
        peak = max(peak, value)
        out.append(value / peak - 1.0)
    return out


def _block(daily: Sequence[float], days_per_year: int | None) -> dict[str, Any]:
    """The figures a mix of returns has; it has no fees, turnover or round trips of its own."""
    block: dict[str, Any] = dict.fromkeys(ledger.BLOCK_KEYS)
    block["total_return"] = _growth(daily)[-1] / START - 1.0
    block["max_drawdown"] = stats.max_drawdown(daily)
    if days_per_year is not None:
        block["sharpe_ratio"] = stats.sharpe(daily, days_per_year)
        block["annual_volatility"] = stats.volatility(daily, days_per_year)
    return block


def _in_sample(returns: windows.Returns, trained: Spans, days_per_year: int | None) -> Any:
    """The block of a fit (``ledger.in_sample``): the mean over the folds of each fold's mix on
    its own training window. Its total return is that mean too."""
    # `in_sample` reads the two rates of a setup and nothing else of it.
    rates = cast(Setup, _Rates(days_per_year or _RANK_DAYS))
    block, _ = ledger.in_sample(rates, returns, trained)
    totals = [_growth(_mixed(returns, [span]))[-1] / START - 1.0 for span in trained]
    block["total_return"] = math.fsum(totals) / len(totals)
    if days_per_year is None:
        block["sharpe_ratio"] = block["annual_volatility"] = None
    return block


def _dropped(found: _Window) -> list[dict[str, Any]]:
    out = [
        {"candidate": name, "reason": reason, "of": of}
        for name, (reason, of) in found.selection.dropped.items()
    ]
    out += [
        {"candidate": name, "reason": "below_floor", "of": None}
        for name in found.weights.below_floor
    ]
    return sorted(out, key=lambda item: str(item["candidate"]))


def _members(found: _Window) -> list[dict[str, Any]]:
    """The members of a window and the ones the change cap still holds from the one before."""
    target, traded = found.weights.target, found.weights.traded
    return [
        {"candidate": name, "target": target.get(name, 0.0), "weight": traded.get(name, 0.0)}
        for name in sorted({*target, *traded})
    ]


def combine(
    returns: windows.Returns,
    method: str,
    given: Mapping[str, float | None],
    days_per_year: int | None,
) -> dict[str, Any]:
    """``combined`` of ``vt.strategies.returns.v1`` for the daily ``returns`` of the candidates,
    each on the same days. ``given`` holds ``cap``, ``floor`` and ``max_change``, ``None`` for
    the default; ``days_per_year`` is ``None`` when the candidates have no common one.

    ``StrategyInvalid`` with the reason ``walk_forward`` for too few days and ``weights`` for
    limits that are out of range or that a window cannot hold.
    """
    walk = DEFAULTS["walk_forward"]
    days = sorted(next(iter(returns.values())))
    needed = walk["window_days"] + walk["embargo_days"] + walk["step_days"]
    if len(days) < needed:
        raise invalid(
            [
                (
                    "candidates",
                    f"the candidates share {len(days)} days; combining them needs {needed}: "
                    f"{walk['window_days']} to fit the weights and {walk['step_days']} to test "
                    "them. Backtest the candidates over a longer common period.",
                )
            ],
            reason="walk_forward",
        )
    limits = _limits(method, given)
    rank_days = days_per_year or _RANK_DAYS

    folds = windows.folds(days, walk, "the view")
    trained: list[_Window] = []
    previous: Mapping[str, float] | None = None
    for number, fold in enumerate(folds):
        found = _window(returns, days, fold.train, limits, rank_days, previous, f"Fold {number}")
        previous = found.weights.traded
        trained.append(found)
    last = days[-walk["window_days"] :]
    upcoming = _window(returns, days, last, limits, rank_days, previous, "The next window")

    both = list(zip(folds, trained, strict=True))
    traded = [(f.test, w.weights.traded) for f, w in both]
    equal = [
        (f.test, dict.fromkeys(w.weights.target, 1.0 / len(w.weights.target))) for f, w in both
    ]
    daily, flat = _mixed(returns, traded), _mixed(returns, equal)
    equity = _growth(daily)
    return {
        "method": method,
        "weights": {key: limits[key] for key in ("cap", "floor", "max_change")},
        "walk_forward": dict(walk),
        "folds": [
            {
                "fold": number,
                "train": panel.period(fold.train),
                "test": panel.period(fold.test),
                "method_used": found.weights.method_used,
                "members": _members(found),
                "dropped": _dropped(found),
            }
            for number, (fold, found) in enumerate(both)
        ],
        "next": {
            "method_used": upcoming.weights.method_used,
            "members": [
                {"candidate": name, "weight": weight}
                for name, weight in sorted(upcoming.weights.traded.items())
            ],
        },
        "metrics": {
            "out_of_sample": _block(daily, days_per_year),
            "in_sample": _in_sample(
                returns, [(f.train, w.weights.traded) for f, w in both], days_per_year
            ),
            "equal_weight": _block(flat, days_per_year),
        },
        "series": {
            "dates": [day.isoformat() for fold in folds for day in fold.test],
            "equity": equity,
            "equal_weight": _growth(flat),
            "drawdown": _drawdown(equity),
        },
    }
