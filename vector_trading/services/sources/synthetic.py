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

# ``factor-sim`` (calibrated for daily bars; every number is per bar)
_MARKET_CALM = (0.0005, 0.006)  # drift, volatility of the shared factor in the calm regime
_MARKET_STRESS = (-0.0008, 0.016)  # ... and in the stress regime
_STRESS_ENTER = 0.004  # chance per bar to enter the stress regime
_STRESS_LEAVE = 0.04  # ... and to leave it
_TREND_PERSISTENCE = 0.98  # of the latent daily drift (a half-life of about 34 bars)
_TREND_SHOCK = 0.00035  # volatility of its daily shock, times the strength of the symbol
_GAP_PERSISTENCE = 0.7  # of the mean-reverting gap (a half-life of about two bars)
_GAP_SHOCK = 0.0095  # volatility of its shock, times the strength of the symbol
_MAX_BARS = 200_000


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
        Market(
            "factor-sim",
            "Simulated market with structure",
            "any",
            "USD",
            "UTC",
            tuple(INTERVAL_SECONDS),
            description=(
                "One shared market factor with a calm and a stress regime. Every symbol has a "
                "slow trend and a fast gap that reverts, with its own beta and strength. "
                "Calibrated for daily bars (1d)."
            ),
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
        if request.market == "factor-sim":
            return self._fetch_factor_sim(chunk, request)
        step = timedelta(seconds=INTERVAL_SECONDS[request.interval])
        seed = int(hashlib.sha256(chunk.symbol.encode()).hexdigest()[:8], 16)
        rng = random.Random(seed)  # noqa: S311 - synthetic data, not security
        price = rng.uniform(20, 400)
        drift = rng.uniform(-0.00002, 0.00008)
        vol = rng.uniform(0.003, 0.012)
        bars: list[Bar] = []
        index = 0
        cursor = chunk.start
        while cursor + step <= chunk.end and index < _MAX_BARS:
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

    def _fetch_factor_sim(self, chunk: Chunk, request: DownloadRequest) -> list[Bar]:
        """Bars of the ``factor-sim`` market: the same request always gives the same bars.

        Each bar's log return is ``beta * market + trend + (gap_now - gap_before) + noise``. The
        trend persists for weeks, so past returns predict the next ones (momentum and trend
        following earn). The gap reverts within a few bars, so the last few days predict the
        opposite (reversal earns). The market factor is the same for every symbol of the request.
        """
        step = timedelta(seconds=INTERVAL_SECONDS[request.interval])
        count = 0
        cursor = chunk.start
        while cursor + step <= chunk.end and count < _MAX_BARS:
            count += 1
            cursor += step
        market = _market_factor(count)
        rng = random.Random(_seed("factor-sim:" + chunk.symbol))  # noqa: S311 - synthetic data
        beta = rng.uniform(0.6, 1.2)
        strength = rng.uniform(0.6, 1.4)
        noise = rng.uniform(0.004, 0.008)
        price = rng.uniform(20, 400)
        trend = 0.0
        gap = 0.0
        bars: list[Bar] = []
        cursor = chunk.start
        for factor in market:
            open_ = price
            trend = _TREND_PERSISTENCE * trend + _TREND_SHOCK * strength * rng.gauss(0, 1)
            new_gap = _GAP_PERSISTENCE * gap + _GAP_SHOCK * strength * rng.gauss(0, 1)
            move = beta * factor + trend + (new_gap - gap) + noise * rng.gauss(0, 1)
            gap = new_gap
            price = open_ * math.exp(move)
            high = max(open_, price) * (1 + abs(rng.gauss(0, noise / 2)))
            low = min(open_, price) * (1 - abs(rng.gauss(0, noise / 2)))
            volume = rng.uniform(500, 5000) * (1 + 30 * abs(move))
            cursor += step
            bars.append(Bar(cursor, open_, high, low, price, volume))
        return bars


def _seed(text: str) -> int:
    return int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)


def _market_factor(count: int) -> list[float]:
    """The shared factor: one return per bar, with a calm and a stress regime."""
    rng = random.Random(_seed("factor-sim:market"))  # noqa: S311 - synthetic data
    stress = False
    returns: list[float] = []
    for _ in range(count):
        if rng.random() < (_STRESS_LEAVE if stress else _STRESS_ENTER):
            stress = not stress
        drift, vol = _MARKET_STRESS if stress else _MARKET_CALM
        returns.append(drift + vol * rng.gauss(0, 1))
    return returns
