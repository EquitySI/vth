"""UTC nanoseconds to Python ``datetime`` (the engine's ``ns_to_datetime``): timezone-aware UTC,
truncated to the microsecond toward the past, the same value on every call."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

NANOSECONDS = [
    -86_400_000_000_001,  # a day and a nanosecond before the epoch
    -1_001,
    -1_000,
    -999,
    -1,
    0,
    1,
    999,
    1_000,
    1_704_070_800_000_000_123,  # 2024-01-01T01:00:00.000000123Z
    9_000_000_000_000_000_999,  # in 2255
]


def expected(ns: int) -> datetime:
    """The datetime of ``ns`` by Python's own arithmetic: floor to the microsecond."""
    return EPOCH + timedelta(microseconds=ns // 1_000)


def panel(times: list[int]) -> _core.DataFrame:
    rows = len(times)
    return _core._panel_from_columns(
        {
            "datetime": times,
            "symbol": ["A"] * rows,
            "open": [1.0] * rows,
            "high": [1.0] * rows,
            "low": [1.0] * rows,
            "close": [1.0] * rows,
            "volume": [1.0] * rows,
        },
        interval="1h",
    )


def test_nanoseconds_become_utc_datetimes_truncated_toward_the_past() -> None:
    got = panel(NANOSECONDS)["datetime"].to_list()
    assert got == [expected(ns) for ns in NANOSECONDS]
    assert all(value.tzinfo is UTC for value in got)
    assert [value.utcoffset() for value in got] == [timedelta(0)] * len(got)


def test_every_call_gives_the_same_values() -> None:
    df = panel(NANOSECONDS)
    first = df["datetime"].to_list()
    assert df["datetime"].to_list() == first
    assert panel(NANOSECONDS)["datetime"].to_list() == first
    assert df.start == expected(NANOSECONDS[0])
    assert df.end == expected(NANOSECONDS[-1])
