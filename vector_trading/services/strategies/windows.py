"""One training window: the walk-forward's windows (Spec 40 section 5.1), the selection and
correlation of section 3 and the weights of section 4. Every function here reads days at or
before its window's end only."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from vector_trading import _core
from vector_trading.services.strategies import stats
from vector_trading.services.strategies.errors import invalid
from vector_trading.services.strategies.panel import days_up_to

#: A candidate's daily net returns by day, from its first day after warm-up.
Returns = Mapping[str, Mapping[date, float]]

#: A change cap this small leaves the previous weights as they are, so the Rust blend gives
#: their risk shares.
_HOLD = 1e-300
_SAME = 1e-9


@dataclass(frozen=True)
class Fold:
    train: list[date]
    test: list[date]


def folds(days: Sequence[date], walk: Mapping[str, Any], dataset: str) -> list[Fold]:
    """The folds over the days before the holdout. The last one ends on the last such day, and
    the days left over are at the start."""
    window, step = walk["window_days"], walk["step_days"]
    embargo = walk["embargo_days"]
    needed = window + embargo + step
    count = len(days)
    if count < needed:
        raise invalid(
            [
                (
                    "walk_forward",
                    f"{dataset} has {count} days before the holdout; the walk-forward needs "
                    f"{needed} ({window} + {embargo} + {step}).",
                )
            ]
        )
    total = (count - window - embargo) // step
    out = []
    for k in range(total):
        first = count - (total - k) * step
        end = first - embargo
        begin = 0 if walk["mode"] == "expanding" else end - window
        out.append(Fold(list(days[begin:end]), list(days[first : first + step])))
    return out


def shared(returns: Returns, a: str, b: str, days: Sequence[date]) -> list[date]:
    return [d for d in days if d in returns[a] and d in returns[b]]


@dataclass(frozen=True)
class Pair:
    recent: float | None
    full: float | None
    rank: float | None


def pair(returns: Returns, a: str, b: str, upto: Sequence[date], corr: Mapping[str, Any]) -> Pair:
    """The correlations of two candidates on their shared days of ``upto``. With fewer than
    ``min_days`` shared days in the recent window there is none."""
    days = shared(returns, a, b, upto)
    recent = days[-corr["window_days"] :]
    if len(recent) < corr["min_days"]:
        return Pair(None, None, None)
    x = [returns[a][d] for d in recent]
    y = [returns[b][d] for d in recent]
    full = stats.pearson([returns[a][d] for d in days], [returns[b][d] for d in days])
    return Pair(stats.pearson(x, y), full, stats.spearman(x, y))


@dataclass(frozen=True)
class Selection:
    kept: list[str]
    #: ``name -> (reason, duplicate of)`` of every candidate that is not kept.
    dropped: dict[str, tuple[str, str | None]]
    #: Known candidates by training Sharpe, then the unknown ones by name.
    order: list[str]
    sharpes: dict[str, float | None]


def select(
    returns: Returns,
    days: Sequence[date],
    train: Sequence[date],
    corr: Mapping[str, Any],
    days_per_year: int,
    risk_free: float,
) -> Selection:
    """The members of the window that ends at ``train[-1]`` (section 3.3)."""
    upto = days_up_to(days, train[-1])
    recent = upto[-corr["window_days"] :]
    known = []
    unknown = []
    sharpes: dict[str, float | None] = {}
    for name in sorted(returns):
        if sum(d in returns[name] for d in recent) < corr["min_days"]:
            unknown.append(name)
            sharpes[name] = None
            continue
        known.append(name)
        own = [returns[name][d] for d in train if d in returns[name]]
        sharpes[name] = stats.sharpe(own, days_per_year, risk_free)

    def rank(name: str) -> tuple[bool, float, str]:
        value = sharpes[name]
        return (value is None, -(value or 0.0), name)

    ranked = sorted(known, key=rank)
    dropped: dict[str, tuple[str, str | None]] = {n: ("unknown", None) for n in unknown}
    kept: list[str] = []
    for name in ranked:
        for held in kept:
            value = pair(returns, name, held, upto, corr).recent
            if value is not None and value >= corr["threshold"]:
                dropped[name] = ("duplicate", held)
                break
        else:
            kept.append(name)
    for name in list(kept):
        own = [returns[name][d] for d in train if d in returns[name]]
        if not stats.moves(own):
            kept.remove(name)
            dropped[name] = ("zero_volatility", None)
    return Selection(kept, dropped, [*ranked, *unknown], sharpes)


def matrices(
    returns: Returns,
    order: Sequence[str],
    upto: Sequence[date],
    corr: Mapping[str, Any],
) -> dict[str, Any]:
    """The ``FitCorrelation`` of a window, in the order of ``order``."""
    size = len(order)
    recent: list[list[float | None]] = [[None] * size for _ in range(size)]
    full: list[list[float | None]] = [[None] * size for _ in range(size)]
    unstable: list[list[str]] = []
    rank_gap: list[list[str]] = []
    gap = corr["unstable_gap"]
    for i, a in enumerate(order):
        for j in range(i, size):
            b = order[j]
            found = pair(returns, a, b, upto, corr)
            recent[i][j] = recent[j][i] = found.recent
            full[i][j] = full[j][i] = found.full
            if i == j or found.recent is None:
                continue
            if found.full is not None and abs(found.recent - found.full) > gap:
                unstable.append([a, b])
            if found.rank is not None and abs(found.recent - found.rank) > gap:
                rank_gap.append([a, b])
    return {
        "alphas": list(order),
        "recent": recent,
        "full": full,
        "unstable": unstable,
        "rank_gap": rank_gap,
    }


@dataclass(frozen=True)
class Weights:
    #: The members after the cap and the floor, before the change cap.
    target: dict[str, float]
    traded: dict[str, float]
    method_used: str
    step: float
    below_floor: list[str]


def blend(
    returns: Returns,
    kept: Sequence[str],
    train: Sequence[date],
    limits: Mapping[str, Any],
    min_days: int,
    previous: Mapping[str, float] | None,
    one_member: bool,
    label: str,
) -> Weights:
    """The weights of the window ``label`` for the members ``kept`` (section 4)."""
    if not kept:
        raise invalid(
            [("candidates", f"{label} keeps no member: every candidate is unknown or flat there.")]
        )
    # A one-member strategy has no cap (section 4.2).
    cap = 1.0 if one_member else limits["cap"]
    if len(kept) * cap < 1.0 - _SAME:
        needed = -int(-(1.0 / cap - _SAME) // 1)
        raise invalid(
            [
                (
                    "weights.cap",
                    f"{label} keeps {len(kept)} members ({', '.join(sorted(kept))}); a cap of "
                    f"{cap:g} needs at least {needed}. Add candidates or raise the cap to "
                    f"{1.0 / len(kept):.4g} or more.",
                )
            ]
        )
    common = [d for d in train if all(d in returns[name] for name in kept)]
    series = {name: [returns[name][d] for d in common] for name in kept}
    method = limits["method"]
    if method == "risk_parity" and len(common) < min_days:
        method = "inverse_vol"

    def call(held: Mapping[str, float] | None) -> dict[str, Any]:
        found = _core.blend_weights(
            series, method, cap, limits["floor"], limits["max_change"], held
        )
        if found["problems"]:
            raise invalid([("weights", f"{label}: {' '.join(found['problems'])}")])
        return found

    first = call(None)
    method_used = "inverse_vol" if first["fallback"] else method
    target = {n: w for n, w in first["weights"].items() if w > 0}
    below = sorted(set(kept) - set(target))
    if previous is None:
        return Weights(target, dict(target), method_used, 1.0, below)
    traded = {n: w for n, w in call(previous)["weights"].items() if w > 0}
    return Weights(target, traded, method_used, _step(previous, target, traded), below)


def _step(
    previous: Mapping[str, float], target: Mapping[str, float], traded: Mapping[str, float]
) -> float:
    """The ``k`` of ``traded = previous + k * (target - previous)``."""
    names = sorted({*previous, *target})
    moves = {n: target.get(n, 0.0) - previous.get(n, 0.0) for n in names}
    widest = max(names, key=lambda n: abs(moves[n]))
    if abs(moves[widest]) <= _SAME:
        return 1.0
    k = (traded.get(widest, 0.0) - previous.get(widest, 0.0)) / moves[widest]
    if k >= 1.0 - _SAME:
        return 1.0
    return max(0.0, k)


def risk_shares(
    returns: Returns, weights: Mapping[str, float], train: Sequence[date]
) -> dict[str, float]:
    """Each member's share of the blend's variance on the window (section 6), computed by the
    Rust blend for weights held as they are. Empty when it cannot be computed."""
    names = sorted(weights)
    common = [d for d in train if all(d in returns[n] for n in names)]
    if len(common) < 2:
        return {}
    series = {name: [returns[name][d] for d in common] for name in names}
    total = sum(weights.values())
    held = {name: weights[name] / total for name in names}
    found = _core.blend_weights(series, "equal", 1.0, 0.0, _HOLD, held)
    return dict(found["risk_shares"])
