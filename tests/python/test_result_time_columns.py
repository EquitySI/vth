"""The time columns of the ``BacktestResult`` tables: each value is the UTC ``datetime`` of the
engine's ISO text for that row, and a row whose text equals the one before it shares that row's
``datetime`` object (the positions and rejections tables repeat each bar time per symbol)."""

from __future__ import annotations

from datetime import UTC, datetime
from itertools import pairwise
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core

HOUR_NS = 3_600 * 1_000_000_000
TABLES = ("equity", "trades", "positions", "rejections")
TIME_COLUMNS = ("datetime", "price_time")

PROFILE: dict[str, Any] = {
    "market_id": "t",
    "currency": "USDT",
    "timezone": "UTC",
    "trading_sessions": ["00:00-24:00"],
    "trading_days_per_year": 365,
    "allow_short": False,
    "max_leverage": 1.0,
    "lot_size": 0.0001,
    "min_notional": 5.0,
    "taker_fee_bps": 10.0,
}


def result(first_ns: int, bars: int, min_notional: float = 5.0) -> Any:
    """A backtest of three symbols over ``bars`` hourly bars from ``first_ns``; the weights
    change every bar so that there are trades and positions."""
    symbols = ["AAA", "BBB", "CCC"]
    rows = [(s, b) for s in symbols for b in range(bars)]
    close = [100.0 + (b % 5) + i for i, s in enumerate(symbols) for b in range(bars)]
    columns: dict[str, list[Any]] = {
        "datetime": [first_ns + b * HOUR_NS for _, b in rows],
        "symbol": [s for s, _ in rows],
        "open": close,
        "high": [c + 1.0 for c in close],
        "low": [c - 1.0 for c in close],
        "close": close,
        "volume": [1.0e6] * len(rows),
    }
    df = _core._panel_from_columns(columns)
    weights = (df["close"] - 100.0) / 20.0
    profile = _core.MarketProfile.from_dict({**PROFILE, "min_notional": min_notional})
    config = _core.BacktestConfig.from_dict({"check": False})
    return _core.simulate(df, weights, profile, config=config)


def from_iso(text: str | None) -> datetime | None:
    return None if text is None else datetime.fromisoformat(text.replace("Z", "+00:00"))


CASES = {
    "2024": (1_704_070_800 * 1_000_000_000, 40, 5.0),
    "before 1970": (-30 * HOUR_NS - 1_234_000_000_000, 40, 5.0),
    "across the epoch": (-5 * HOUR_NS, 12, 5.0),
    "sub-second": (1_704_070_800 * 1_000_000_000 + 123_456_789, 20, 5.0),
    "year 2200": (7_258_118_400 * 1_000_000_000, 20, 5.0),
    "every order rejected": (1_704_070_800 * 1_000_000_000, 20, 1.0e12),
    "one bar": (1_704_070_800 * 1_000_000_000, 1, 5.0),
}


@pytest.mark.parametrize("case", CASES)
def test_each_time_is_the_utc_datetime_of_the_engine_text(case: str) -> None:
    run = result(*CASES[case])
    texts = run.to_dict()
    checked = 0
    for table in TABLES:
        columns = getattr(run, table)
        assert sorted(columns) == sorted(texts[table])
        for name in TIME_COLUMNS:
            if name not in columns:
                continue
            values = columns[name]
            assert values == [from_iso(text) for text in texts[table][name]]
            for value in values:
                assert value is None or (type(value) is datetime and value.tzinfo is UTC)
            checked += len(values)
    assert checked > 0


def test_a_repeated_time_shares_the_object_of_the_row_before() -> None:
    run = result(1_704_070_800 * 1_000_000_000, 30)
    times = run.positions["datetime"]
    assert len(times) > len(set(times))
    for before, after in pairwise(times):
        if before == after:
            assert after is before
        else:
            assert after is not before


def test_every_read_builds_new_lists() -> None:
    run = result(1_704_070_800 * 1_000_000_000, 10)
    first = run.positions
    second = run.positions
    assert first == second
    assert first["datetime"] is not second["datetime"]
