"""The metrics line of a result: seven keys, one order, one text form (Spec 16 section 17.5).

The definitions are the engine's (Spec 10 section 5). This module picks the keys and writes them:
it computes no metric, and a value the engine did not give is ``-``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

#: The keys of ``metrics`` behind the five items of the line, in the order of the line.
KEYS = (
    "total_return",
    "sharpe_ratio",
    "max_drawdown",
    "fee_rate",
    "turnover",
    "win_rate",
    "round_trips",
)


def fill(metrics: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """``metrics`` with every key of the line, null for one it lacks.

    None stays None: a row with no result (running, failed) has no metrics at all.
    """
    if metrics is None:
        return None
    filled = dict(metrics)
    for key in KEYS:
        filled.setdefault(key, None)
    return filled


def _figure(value: float | None, digits: int, unit: str = "", scale: float = 1.0) -> str:
    if value is None or not math.isfinite(value):
        return "-"
    return f"{value * scale:,.{digits}f}{unit}"


def _percent(value: float | None, digits: int) -> str:
    return _figure(value, digits, " %", 100.0)


def text(metrics: Mapping[str, float | None]) -> str:
    """The line, for example ``Return +18.3 %  Sharpe 1.42  MDD -9.1 %  ...``."""
    total, sharpe, drawdown, fee, turnover, win, trips = (metrics.get(key) for key in KEYS)
    gain = _percent(total, 1)
    if total is not None and total > 0 and gain != "-":
        gain = f"+{gain}"
    # A turnover of a hundred times a year and more needs no decimals.
    traded = _figure(turnover, 0 if turnover is not None and turnover >= 100 else 1, "x")
    share = _percent(win, 0)
    if share != "-" and trips is not None and math.isfinite(trips):
        share = f"{share} of {_figure(trips, 0)}"
    return "  ".join(
        (
            f"Return {gain}",
            f"Sharpe {_figure(sharpe, 2)}",
            f"MDD {_percent(drawdown, 1)}",
            f"Fee {_percent(fee, 2)} / Turnover {traded}",
            f"Win {share}",
        )
    )
