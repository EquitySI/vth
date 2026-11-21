"""Thinning of long series for charts (Spec 26 rule 8)."""

from __future__ import annotations

from typing import Any


def downsample(columns: dict[str, list[Any]], key: str, max_points: int) -> dict[str, list[Any]]:
    """At most about ``max_points`` rows: per bucket the first and last row and the rows holding
    the minimum and maximum of ``key``, in time order. The first and last rows are always kept."""
    n = len(next(iter(columns.values()), []))
    if n <= max_points or max_points < 4:
        return columns
    size = max(1, -(-n * 4 // max_points))
    values = columns[key]
    keep: set[int] = {0, n - 1}
    for start in range(0, n, size):
        end = min(n, start + size)
        window = [(values[i], i) for i in range(start, end) if values[i] is not None]
        keep.update({start, end - 1})
        if window:
            keep.add(min(window)[1])
            keep.add(max(window)[1])
    rows = sorted(keep)
    return {name: [col[i] for i in rows] for name, col in columns.items()}
