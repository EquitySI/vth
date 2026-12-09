"""The ``factor-sim`` market of the synthetic source: a simulated market with structure (Spec 27)."""

from __future__ import annotations

import itertools
import math
import statistics
from datetime import UTC, datetime

import pytest

from vector_trading.services.sources.base import Bar, DownloadRequest
from vector_trading.services.sources.synthetic import SyntheticSource

NAMES = ["ALPHA", "BRAVO", "CHARLIE", "DELTA", "ECHO", "FOXTROT", "GOLF", "HOTEL"]
START = datetime(2021, 1, 1, tzinfo=UTC)
END = datetime(2024, 12, 31, tzinfo=UTC)
SOURCE = SyntheticSource()


def bars(market: str, symbol: str, interval: str = "1d", end: datetime = END) -> list[Bar]:
    request = DownloadRequest("synthetic", market, [symbol], interval, START, end)
    return SOURCE.fetch(SOURCE.plan(request)[0], request)


def log_returns(items: list[Bar]) -> list[float]:
    closes = [bar.close for bar in items]
    return [math.log(b / a) for a, b in itertools.pairwise(closes)]


def correlation(a: list[float], b: list[float]) -> float:
    mean_a, mean_b = statistics.fmean(a), statistics.fmean(b)
    cov = sum((x - mean_a) * (y - mean_b) for x, y in zip(a, b, strict=True))
    return cov / math.sqrt(sum((x - mean_a) ** 2 for x in a) * sum((y - mean_b) ** 2 for y in b))


@pytest.fixture(scope="module")
def returns() -> dict[str, list[float]]:
    return {name: log_returns(bars("factor-sim", name)) for name in NAMES}


def test_the_source_lists_its_markets() -> None:
    assert [m.id for m in SOURCE.markets] == ["random-walk", "factor-sim", "futures-sim"]
    market = SOURCE.market("factor-sim")
    assert market.name == "Simulated market with structure"
    assert "1d" in market.intervals
    assert [s.symbol for s in SOURCE.symbols("factor-sim")] == NAMES


def test_the_same_request_gives_the_same_bars() -> None:
    assert bars("factor-sim", "ALPHA") == bars("factor-sim", "ALPHA")
    assert bars("factor-sim", "ALPHA") != bars("factor-sim", "BRAVO")


def test_the_bars_are_valid_and_cover_the_period() -> None:
    items = bars("factor-sim", "CHARLIE")
    assert len(items) == 1460
    assert items[0].end == datetime(2021, 1, 2, tzinfo=UTC)
    assert items[-1].end == END
    for bar in items:
        assert bar.low > 0
        assert bar.low <= min(bar.open, bar.close) <= max(bar.open, bar.close) <= bar.high
        assert bar.volume > 0
    for before, after in itertools.pairwise(items):
        assert after.open == before.close


def test_a_longer_request_extends_the_shorter_one() -> None:
    short = bars("factor-sim", "DELTA", end=datetime(2022, 1, 1, tzinfo=UTC))
    long = bars("factor-sim", "DELTA")
    assert long[: len(short)] == short


def test_the_fast_gap_reverts(returns: dict[str, list[float]]) -> None:
    lag_one = [correlation(r[1:], r[:-1]) for r in returns.values()]
    assert statistics.fmean(lag_one) < -0.04


def test_the_slow_trend_persists(returns: dict[str, list[float]]) -> None:
    def blocks(values: list[float], size: int = 40) -> list[float]:
        return [sum(values[i : i + size]) for i in range(0, len(values) - size + 1, size)]

    persistence = [correlation(blocks(r)[1:], blocks(r)[:-1]) for r in returns.values()]
    assert statistics.fmean(persistence) > 0.03


def test_the_symbols_share_one_market_factor(returns: dict[str, list[float]]) -> None:
    pairs = [correlation(returns[a], returns[b]) for a, b in itertools.combinations(NAMES, 2)]
    assert statistics.fmean(pairs) > 0.2
    assert min(pairs) > 0.0


def test_the_random_walk_market_is_unchanged() -> None:
    first = bars("random-walk", "ALPHA")[0]
    assert first.close == pytest.approx(310.7956424252475)
    assert first.volume == pytest.approx(786.1377293698372)
