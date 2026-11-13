"""An offline source: reproducible random walks for any symbol (demos, tests, strategy drafts)."""

from __future__ import annotations

import hashlib
import math
import random
from datetime import timedelta

from vector_trading.services.sources.base import (
    INTERVAL_SECONDS,
    Bar,
    Chunk,
    DownloadRequest,
    Market,
    Source,
    SymbolInfo,
)

_NAMES = ["ALPHA", "BRAVO", "CHARLIE", "DELTA", "ECHO", "FOXTROT", "GOLF", "HOTEL"]


class SyntheticSource(Source):
    id = "synthetic"
    name = "Synthetic (offline)"
    description = (
        "Random-walk bars for any symbol. No network; the same request gives the same data."
    )
    notes = ("Not market data. Use it to try the platform and to write tests.",)
    markets = (
        Market(
            "random-walk",
            "Random walk",
            "any",
            "USD",
            "UTC",
            tuple(INTERVAL_SECONDS),
            description="Geometric random walk with volatility regimes.",
        ),
    )

    def symbols(self, market, group=None, query=None, limit=200):  # type: ignore[no-untyped-def]
        return [
            SymbolInfo(n, f"Synthetic {n.title()}", "SYN", "stock")
            for n in _NAMES
            if not query or query.upper() in n
        ][:limit]

    def plan(self, request: DownloadRequest) -> list[Chunk]:
        self.check(request)
        return [Chunk(s, request.start, request.end) for s in request.symbols]

    def fetch(self, chunk: Chunk, request: DownloadRequest) -> list[Bar]:
        step = timedelta(seconds=INTERVAL_SECONDS[request.interval])
        seed = int(hashlib.sha256(chunk.symbol.encode()).hexdigest()[:8], 16)
        rng = random.Random(seed)  # noqa: S311 - synthetic data, not security
        price = rng.uniform(20, 400)
        drift = rng.uniform(-0.00002, 0.00008)
        vol = rng.uniform(0.003, 0.012)
        bars: list[Bar] = []
        index = 0
        cursor = chunk.start
        while cursor + step <= chunk.end and index < 200_000:
            if index % 200 == 0:
                vol = max(0.002, min(0.03, vol * math.exp(rng.gauss(0, 0.3))))
            open_ = price
            price = open_ * math.exp(drift + vol * rng.gauss(0, 1))
            high = max(open_, price) * (1 + abs(rng.gauss(0, vol / 3)))
            low = min(open_, price) * (1 - abs(rng.gauss(0, vol / 3)))
            bars.append(Bar(cursor + step, open_, high, low, price, rng.uniform(500, 5000)))
            cursor += step
            index += 1
        return bars
