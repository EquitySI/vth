"""Statistics of daily returns: Pearson and Spearman, and the Sharpe ratio, volatility and
maximum drawdown as the engine defines them (Spec 10 section 5)."""

from __future__ import annotations

import math
from collections.abc import Sequence

#: The fewest returns with a Sharpe ratio, as the engine's.
MIN_RETURNS = 20
_FLAT = 1e-12


def _mean(values: Sequence[float]) -> float:
    return math.fsum(values) / len(values)


def _deviation(values: Sequence[float]) -> float:
    """The sample standard deviation (``ddof=1``)."""
    if len(values) < 2:
        return 0.0
    mean = _mean(values)
    return math.sqrt(math.fsum((v - mean) ** 2 for v in values) / (len(values) - 1))


def moves(values: Sequence[float]) -> bool:
    return _deviation(values) > _FLAT


def pearson(x: Sequence[float], y: Sequence[float]) -> float | None:
    """The correlation of two equally long series, ``None`` when one does not move."""
    if len(x) < 2 or not moves(x) or not moves(y):
        return None
    mean_x, mean_y = _mean(x), _mean(y)
    dx = [v - mean_x for v in x]
    dy = [v - mean_y for v in y]
    top = math.fsum(a * b for a, b in zip(dx, dy, strict=True))
    bottom = math.sqrt(math.fsum(a * a for a in dx) * math.fsum(b * b for b in dy))
    return max(-1.0, min(1.0, top / bottom))


def _ranks(values: Sequence[float]) -> list[float]:
    """The rank of every value; equal values share the mean of their ranks."""
    order = sorted(range(len(values)), key=values.__getitem__)
    ranks = [0.0] * len(values)
    start = 0
    while start < len(order):
        end = start
        while end + 1 < len(order) and values[order[end + 1]] == values[order[start]]:
            end += 1
        for position in range(start, end + 1):
            ranks[order[position]] = (start + end) / 2.0
        start = end + 1
    return ranks


def spearman(x: Sequence[float], y: Sequence[float]) -> float | None:
    return pearson(_ranks(x), _ranks(y))


def sharpe(returns: Sequence[float], days_per_year: int, risk_free: float = 0.0) -> float | None:
    if len(returns) < MIN_RETURNS:
        return None
    daily = risk_free / days_per_year
    excess = [r - daily for r in returns]
    deviation = _deviation(excess)
    if deviation <= _FLAT:
        return None
    return _mean(excess) / deviation * math.sqrt(days_per_year)


def volatility(returns: Sequence[float], days_per_year: int) -> float | None:
    if len(returns) < MIN_RETURNS:
        return None
    return _deviation(returns) * math.sqrt(days_per_year)


def max_drawdown(returns: Sequence[float]) -> float | None:
    if not returns:
        return None
    value = peak = 1.0
    worst = 0.0
    for r in returns:
        value *= 1.0 + r
        peak = max(peak, value)
        worst = min(worst, value / peak - 1.0)
    return worst
