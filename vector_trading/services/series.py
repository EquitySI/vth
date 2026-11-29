"""Stored run series: their compressed form, and their thinning for charts (Spec 26 rule 8)."""

from __future__ import annotations

import json
import zlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any


def compressed(series: dict[str, Any]) -> list[tuple[str, bytes]]:
    """``(name, zlib of the JSON)`` of each series, in the order of ``series``. The texts are
    made one after the other, the one with the most values first; zlib does not hold the GIL,
    so each text is compressed on its own thread while the next one is made. The bytes are
    those of compressing them one by one."""
    if not series:
        return []
    largest_first = sorted(series, key=lambda name: -_values(series[name]))
    with ThreadPoolExecutor(max_workers=len(series), thread_name_prefix="vt-series") as pool:
        blobs = {
            name: _compressing(pool, json.dumps(series[name]).encode("utf-8"))
            for name in largest_first
        }
        return [(name, blobs[name]()) for name in series]


def _compressing(pool: ThreadPoolExecutor, text: bytes) -> Callable[[], bytes]:
    """Starts compressing ``text`` on a thread of ``pool``; the call returned gives the bytes.
    A pool takes no work once the main thread has ended, while the interpreter still waits
    for a job that is storing its run, and when no thread can start: then ``text`` is
    compressed here."""
    try:
        return pool.submit(zlib.compress, text, 6).result
    except RuntimeError:
        blob = zlib.compress(text, 6)
        return lambda: blob


def _values(payload: Any) -> int:
    """The number of values of a table of columns; 0 for any other payload."""
    if not isinstance(payload, dict):
        return 0
    return sum(len(column) for column in payload.values() if isinstance(column, list))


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
        keep.update({start, end - 1})
        keep.update(_extremes(values, start, end))
    rows = sorted(keep)
    return {name: [col[i] for i in rows] for name, col in columns.items()}


def _extremes(values: list[Any], start: int, end: int) -> tuple[int, ...]:
    """The rows of the minimum and the maximum of ``values[start:end]``, ``None`` left out: of
    equal minima the first, of equal maxima the last."""
    bucket = values[start:end]
    if None not in bucket:
        low = min(bucket)
        high = max(bucket)
        # A NaN is not equal to itself, so it cannot be found by value: take the slow path.
        if low == low and high == high:
            last = len(bucket) - 1 - bucket[::-1].index(high)
            return (start + bucket.index(low), start + last)
    window = [(values[i], i) for i in range(start, end) if values[i] is not None]
    if not window:
        return ()
    return (min(window)[1], max(window)[1])
