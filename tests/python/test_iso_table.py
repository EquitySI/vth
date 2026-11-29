"""Stored run tables with datetimes as ISO text (``backtest.iso_table``): every datetime formatted
as on its own, whatever repeats, and every other value left as it is."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from vector_trading.services import backtest

PLUS_7 = timezone(timedelta(hours=7))


def plain(columns: dict[str, list[Any]]) -> dict[str, list[Any]]:
    """The table formatted one value at a time."""
    return {k: [backtest._iso(v) for v in values] for k, values in columns.items()}


def test_no_table_stays_none() -> None:
    assert backtest.iso_table(None) is None


def test_repeated_datetimes_are_formatted_as_each_one_alone() -> None:
    bar = datetime(2024, 1, 1, 1, tzinfo=UTC)
    columns: dict[str, list[Any]] = {
        "datetime": [bar, bar, bar + timedelta(hours=1), bar],
        "price_time": [bar - timedelta(hours=1), bar, bar, None],
        "symbol": ["A", "B", "A", "B"],
        "weight": [0.5, None, 1, float("inf")],
    }
    out = backtest.iso_table(columns)
    assert out == plain(columns)
    assert out is not None
    assert out["datetime"] == [
        "2024-01-01T01:00:00Z",
        "2024-01-01T01:00:00Z",
        "2024-01-01T02:00:00Z",
        "2024-01-01T01:00:00Z",
    ]
    assert out["symbol"] is not columns["symbol"]
    assert out["weight"][3] == float("inf")


def test_one_instant_in_two_zones_keeps_the_text_of_each_zone() -> None:
    utc = datetime(2024, 1, 1, 1, tzinfo=UTC)
    local = utc.astimezone(PLUS_7)
    assert utc == local
    out = backtest.iso_table({"datetime": [utc, local, utc, local]})
    assert out == {"datetime": ["2024-01-01T01:00:00Z", "2024-01-01T08:00:00Z"] * 2}
