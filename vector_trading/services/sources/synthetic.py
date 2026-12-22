"""An offline source: reproducible random walks for any symbol (demos, tests, strategy drafts)."""

from __future__ import annotations

import hashlib
import math
import random
from collections.abc import Callable
from copy import copy
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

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
#: The one symbol of ``futures-sim``: a front-month contract that rolls each month.
FUTURES_SYMBOL = "SIMF1M"
_FUTURES_POINTS = 1000.0  # where the simulated index starts, in points
_FUTURES_BASIS = 0.004  # the largest gap between two contracts of one month, as a fraction


@dataclass(frozen=True)
class ContractBar(Bar):
    """A bar of ``futures-sim``: the bar and the contract it belongs to (``SIMF2401``)."""

    contract: str = ""


# ``factor-sim`` (calibrated for daily bars; every number is per bar)
_MARKET_CALM = (0.0005, 0.006)  # drift, volatility of the shared factor in the calm regime
_MARKET_STRESS = (-0.0008, 0.016)  # ... and in the stress regime
_STRESS_ENTER = 0.004  # chance per bar to enter the stress regime
_STRESS_LEAVE = 0.04  # ... and to leave it
_TREND_PERSISTENCE = 0.98  # of the latent daily drift (a half-life of about 34 bars)
_TREND_SHOCK = 0.00035  # volatility of its daily shock, times the strength of the symbol
_GAP_PERSISTENCE = 0.7  # of the mean-reverting gap (a half-life of about two bars)
_GAP_SHOCK = 0.0095  # volatility of its shock, times the strength of the symbol
_MAX_BARS = 200_000  # of one request
_DAY = timedelta(days=1)
#: Where every series starts to walk, forwards and backwards: the first day of the example data.
_ANCHOR = datetime(2021, 1, 1, tzinfo=UTC)


class SyntheticSource(Source):
    id = "synthetic"
    name = "Synthetic (offline)"
    description = (
        "Random-walk bars for any symbol. No network; the same symbol and time give the same bar."
    )
    notes = ("Not market data. Use it to try the platform and to write tests.",)
    hosts = ()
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
        Market(
            "futures-sim",
            "Simulated futures with a monthly roll",
            "future",
            "USD",
            "UTC",
            ("1d",),
            description=(
                "One index future (SIMF1M) that follows the market factor of factor-sim. Each "
                "bar carries the contract it belongs to, SIMF followed by the month (SIMF2401); "
                "the contract changes each month and its price jumps by a small basis. Daily "
                "bars (1d). A download keeps no contract column yet: a book reads the dataset "
                "that `vth examples generate` writes (example_fut)."
            ),
        ),
    )

    def symbols(self, market, group=None, query=None, limit=200):  # type: ignore[no-untyped-def]
        if getattr(market, "id", market) == "futures-sim":
            found = [SymbolInfo(FUTURES_SYMBOL, "Simulated front-month future", "SYN", "future")]
            return [s for s in found if not query or query.upper() in s.symbol][:limit]
        return [
            SymbolInfo(n, f"Synthetic {n.title()}", "SYN", "stock")
            for n in _NAMES
            if not query or query.upper() in n
        ][:limit]

    def plan(self, request: DownloadRequest) -> list[Chunk]:
        self.check(request)
        return [Chunk(s, request.start, request.end) for s in request.symbols]

    def fetch(self, chunk: Chunk, request: DownloadRequest) -> list[Bar]:
        """The bars of ``chunk``, cut out of the one endless series of its symbol."""
        step = timedelta(seconds=INTERVAL_SECONDS[request.interval])
        first = -((_ANCHOR - chunk.start) // step)  # the first whole bar at or after the start
        last = min((chunk.end - _ANCHOR) // step, first + _MAX_BARS)
        if last <= first:
            return []
        walk = _WALKS[request.market](chunk.symbol)
        if step == _DAY:
            return walk.days(first, last)
        per_day = _DAY // step
        day = first // per_day
        bars: list[Bar] = []
        for shape in walk.days(day, -(-last // per_day)):
            bars += walk.inside(shape, step, f"{request.interval}:{day}")
            day += 1
        skip = first % per_day
        return bars[skip : skip + last - first]


@dataclass(frozen=True)
class _Step:
    """One bar relative to its open: the log return, the wicks as factors, and the volume."""

    change: float
    above: float
    below: float
    volume: float


class _Walk:
    """The one series of a symbol: the same bar at the same time for any window.

    Daily bars walk from ``_ANCHOR`` to both sides. The bars of a shorter size are drawn day by
    day and bent to the open and the close of their daily bar, so that a window needs only its
    own days. A subclass sets the first price and draws the steps."""

    key: str
    price: float
    rng: random.Random  # after the draws of the constructor; the days from the anchor go on

    def steps(self, rng: random.Random, count: int, part: str) -> list[_Step]:
        """``count`` steps drawn from ``rng``. Symbols share the market factor of a ``part``."""
        raise NotImplementedError

    def bar(self, end: datetime, open_: float, close: float, step: _Step) -> Bar:
        high = max(open_, close) * step.above
        return Bar(end, open_, high, min(open_, close) * step.below, close, step.volume)

    def days(self, first: int, last: int) -> list[Bar]:
        """The daily bars ``first`` to ``last - 1``, counted from the anchor."""
        bars: list[Bar] = []
        price = self.price
        before = self.steps(_rng(f"{self.key}:before"), max(0, -first), "before")
        for index, step in enumerate(before):
            close, price = price, price / math.exp(step.change)
            bars.append(self.bar(_ANCHOR - index * _DAY, price, close, step))
        bars = bars[max(0, -last) :][::-1]
        price = self.price
        for index, step in enumerate(self.steps(copy(self.rng), max(0, last), "")):
            open_, price = price, price * math.exp(step.change)
            if index >= first:
                bars.append(self.bar(_ANCHOR + (index + 1) * _DAY, open_, price, step))
        return bars

    def inside(self, day: Bar, step: timedelta, part: str) -> list[Bar]:
        """The bars of ``step`` inside the daily bar ``day``."""
        count = _DAY // step
        steps = self.steps(_rng(f"{self.key}:{part}"), count, part)
        bend = (math.log(day.close / day.open) - sum(s.change for s in steps)) / count
        bars: list[Bar] = []
        price = day.open
        for left, item in zip(range(count - 1, -1, -1), steps, strict=True):
            open_ = price
            price = open_ * math.exp(item.change + bend) if left else day.close
            bars.append(self.bar(day.end - left * step, open_, price, item))
        return bars


class _RandomWalk(_Walk):
    """``random-walk``: a geometric random walk with volatility regimes."""

    def __init__(self, symbol: str) -> None:
        self.key = symbol
        self.rng = _rng(symbol)
        self.price = self.rng.uniform(20, 400)
        self.drift = self.rng.uniform(-0.00002, 0.00008)
        self.vol = self.rng.uniform(0.003, 0.012)

    def steps(self, rng: random.Random, count: int, part: str) -> list[_Step]:
        vol = self.vol
        out: list[_Step] = []
        for index in range(count):
            if index % 200 == 0:
                vol = max(0.002, min(0.03, vol * math.exp(rng.gauss(0, 0.3))))
            change = self.drift + vol * rng.gauss(0, 1)
            above = 1 + abs(rng.gauss(0, vol / 3))
            below = 1 - abs(rng.gauss(0, vol / 3))
            out.append(_Step(change, above, below, rng.uniform(500, 5000)))
        return out


class _FactorSim(_Walk):
    """``factor-sim``: a stock of a simulated market.

    Each bar's log return is ``beta * market + trend + (gap_now - gap_before) + noise``. The
    trend persists for weeks, so past returns predict the next ones (momentum and trend
    following earn). The gap reverts within a few bars, so the last few days predict the
    opposite (reversal earns). The market factor is the same for every symbol.
    """

    def __init__(self, symbol: str) -> None:
        self.key = "factor-sim:" + symbol
        self.rng = _rng(self.key)
        self.beta = self.rng.uniform(0.6, 1.2)
        self.strength = self.rng.uniform(0.6, 1.4)
        self.noise = self.rng.uniform(0.004, 0.008)
        self.price = self.rng.uniform(20, 400)

    def steps(self, rng: random.Random, count: int, part: str) -> list[_Step]:
        trend = 0.0
        gap = 0.0
        out: list[_Step] = []
        for factor in _market_factor(count, part):
            trend = _TREND_PERSISTENCE * trend + _TREND_SHOCK * self.strength * rng.gauss(0, 1)
            new_gap = _GAP_PERSISTENCE * gap + _GAP_SHOCK * self.strength * rng.gauss(0, 1)
            change = self.beta * factor + trend + (new_gap - gap) + self.noise * rng.gauss(0, 1)
            gap = new_gap
            above = 1 + abs(rng.gauss(0, self.noise / 2))
            below = 1 - abs(rng.gauss(0, self.noise / 2))
            volume = rng.uniform(500, 5000) * (1 + 30 * abs(change))
            out.append(_Step(change, above, below, volume))
        return out


class _FuturesSim(_Walk):
    """``futures-sim``: an index future.

    The index follows the shared market factor of ``factor-sim``, so a short position in it
    hedges a long book of ``factor-sim`` stocks. Each bar is quoted on its month's contract,
    which sits ``_basis`` away from the index, so the quoted price jumps on the first bar of a
    month and the jump is no gain.
    """

    def __init__(self, symbol: str) -> None:
        self.symbol = symbol
        self.key = "futures-sim:" + symbol
        self.rng = _rng(self.key)
        self.noise = self.rng.uniform(0.001, 0.003)
        self.price = _FUTURES_POINTS

    def steps(self, rng: random.Random, count: int, part: str) -> list[_Step]:
        out: list[_Step] = []
        for factor in _market_factor(count, part):
            change = factor + self.noise * rng.gauss(0, 1)
            above = 1 + abs(rng.gauss(0, self.noise / 2))
            below = 1 - abs(rng.gauss(0, self.noise / 2))
            out.append(_Step(change, above, below, rng.uniform(5000, 50000)))
        return out

    def bar(self, end: datetime, open_: float, close: float, step: _Step) -> Bar:
        index = super().bar(end, open_, close, step)
        contract = _contract_name(self.symbol, end - _DAY)
        quote = 1 + _basis(contract)
        return ContractBar(
            end,
            open_ * quote,
            index.high * quote,
            index.low * quote,
            close * quote,
            step.volume,
            contract,
        )


_WALKS: dict[str, Callable[[str], _Walk]] = {
    "random-walk": _RandomWalk,
    "factor-sim": _FactorSim,
    "futures-sim": _FuturesSim,
}


def _contract_name(symbol: str, when: datetime) -> str:
    """The contract a bar ending at ``when`` belongs to: the symbol and the month, ``SIMF2401``."""
    return f"{symbol.removesuffix('1M')}{when:%y%m}"


def _basis(contract: str) -> float:
    """How far a contract's price sits from the index: the same for every bar of the contract,
    different between contracts, so a roll moves the quoted price without any gain."""
    return _FUTURES_BASIS * (2.0 * (_seed("basis:" + contract) % 10_001) / 10_000 - 1.0)


def _seed(text: str) -> int:
    return int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)


def _rng(text: str) -> random.Random:
    return random.Random(_seed(text))  # noqa: S311 - synthetic data, not security


def _market_factor(count: int, part: str) -> list[float]:
    """The shared factor: one return per bar, with a calm and a stress regime. ``part`` names
    the stretch of time; the days from the anchor on are the empty one."""
    rng = _rng("factor-sim:market" + part)
    stress = False
    returns: list[float] = []
    for _ in range(count):
        if rng.random() < (_STRESS_LEAVE if stress else _STRESS_ENTER):
            stress = not stress
        drift, vol = _MARKET_STRESS if stress else _MARKET_CALM
        returns.append(drift + vol * rng.gauss(0, 1))
    return returns
