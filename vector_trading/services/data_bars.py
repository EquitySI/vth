"""The bars of one symbol for a chart (``data bars``); ``services.data`` re-exports them."""

from __future__ import annotations

import math
from typing import Any

from vector_trading.services.data_read import _iso, _utc_ns, read_frame
from vector_trading.services.settings import Settings


def bars(
    settings: Settings,
    dataset_id: str,
    symbol: str,
    start: str | None = None,
    end: str | None = None,
    max_points: int = 2000,
) -> dict[str, list[Any]]:
    """OHLCV of one symbol for a chart, thinned to at most ``max_points`` by taking, per bucket,
    the first open, the highest high, the lowest low, the last close and the summed volume.

    ``datetime`` is the time of a bucket's last bar; ``first`` and ``last`` are the times of its
    first and last bar and ``count`` the number of its bars, so a chart can say what a candle
    holds (Spec 16 section 17.4)."""
    frame = read_frame(settings, dataset_id, [symbol], start, end).sort("datetime")
    ns = _utc_ns(frame["datetime"])
    n = frame.height
    step = max(1, math.ceil(n / max(10, max_points)))
    out: dict[str, list[Any]] = {
        k: []
        for k in ("datetime", "open", "high", "low", "close", "volume", "first", "last", "count")
    }
    o, h, lo, c, v = (frame[k].to_list() for k in ("open", "high", "low", "close", "volume"))
    for i in range(0, n, step):
        j = min(n, i + step)
        out["datetime"].append(_iso(ns[j - 1]))
        out["open"].append(o[i])
        out["high"].append(max(h[i:j]))
        out["low"].append(min(lo[i:j]))
        out["close"].append(c[j - 1])
        out["volume"].append(sum(v[i:j]))
        out["first"].append(_iso(ns[i]))
        out["last"].append(out["datetime"][-1])
        out["count"].append(j - i)
    return out
