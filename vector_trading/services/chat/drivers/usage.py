"""Token usage under vth's key names (Spec 29 sections 2.2, 2.8 and 6.2)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

__all__ = ["add_usage", "turn_usage"]


def _counted(value: Any) -> bool:
    """True for a number that can be added up; a harness may print any JSON value."""
    if isinstance(value, float):
        return math.isfinite(value)
    return isinstance(value, int) and not isinstance(value, bool)


def _number(value: Any) -> int | float:
    return value if _counted(value) else 0


_USAGE_FIELDS = (
    ("input", "input_tokens"),
    ("output", "output_tokens"),
    ("cacheRead", "cache_read_tokens"),
    ("cacheWrite", "cache_write_tokens"),
    ("totalTokens", "total_tokens"),
)


def add_usage(total: dict[str, Any] | None, usage: Any) -> dict[str, Any] | None:
    """Add one assistant message's usage (pi and omp) to the turn's total, under vth's key names.

    ``total`` is None until a message has usage; ``reasoning_tokens`` appears when the harness
    gives it.
    """
    if not isinstance(usage, dict):
        return total
    total = total or {"total_cost_usd": 0.0, **{out: 0 for _, out in _USAGE_FIELDS}}
    for source, out in _USAGE_FIELDS:
        total[out] += int(_number(usage.get(source)))
    cost = usage.get("cost")
    if isinstance(cost, dict):
        total["total_cost_usd"] = round(
            total["total_cost_usd"] + float(_number(cost.get("total"))), 12
        )
    if "reasoning" in usage:
        total["reasoning_tokens"] = total.get("reasoning_tokens", 0) + int(
            _number(usage["reasoning"])
        )
    return total


def turn_usage(total: Mapping[str, Any], before: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The tokens of one turn: the thread's total now minus its total ``before`` the turn.

    None without a total before the turn, and when a count went down: the two totals are not of
    the same thread then. A count that only one of the totals has is left out.
    """
    counts = {
        key: value - before[key]
        for key, value in total.items()
        if before is not None and _counted(value) and _counted(before.get(key))
    }
    if not counts or any(value < 0 for value in counts.values()):
        return None
    return counts

