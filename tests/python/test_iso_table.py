"""Stored run tables with datetimes as ISO text (``backtest.iso_table``): every datetime formatted
as on its own, whatever repeats, and every other value left as it is."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from vector_trading.services import backtest

PLUS_7 = timezone(timedelta(hours=7))
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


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


class Moment(datetime):
    """A datetime subclass: formatted value by value."""


def test_a_column_of_one_zone_and_none_formats_each_datetime_as_alone() -> None:
    bar = datetime(2024, 1, 1, 1, tzinfo=UTC)
    columns: dict[str, list[Any]] = {
        "datetime": [bar, None, bar + timedelta(hours=1), bar, None],
        "price_time": [None, None, None, None, None],
    }
    out = backtest.iso_table(columns)
    assert out == plain(columns)


def test_other_columns_with_a_datetime_are_formatted_value_by_value() -> None:
    bar = datetime(2024, 1, 1, 1, tzinfo=UTC)
    columns: dict[str, list[Any]] = {
        "mixed": [bar, "2024-01-01", 1.5, bar],
        "subclass": [Moment(2024, 1, 1, 1, tzinfo=UTC), bar],
        "naive_and_aware": [bar.replace(tzinfo=None), bar],
    }
    out = backtest.iso_table(columns)
    assert out == plain(columns)
    assert out is not None
    assert out["subclass"] == ["2024-01-01T01:00:00Z"] * 2


def test_texts_shared_by_tables_keep_each_zone_apart() -> None:
    utc = datetime(2024, 1, 1, 1, tzinfo=UTC)
    local = utc.astimezone(PLUS_7)
    texts: dict[int, Any] = {}
    first = backtest.iso_table({"datetime": [utc, utc]}, texts)
    second = backtest.iso_table({"datetime": [local, local], "at": [utc, None]}, texts)
    assert first == {"datetime": ["2024-01-01T01:00:00Z"] * 2}
    assert second == {
        "datetime": ["2024-01-01T08:00:00Z"] * 2,
        "at": ["2024-01-01T01:00:00Z", None],
    }


ZONES = st.sampled_from([UTC, PLUS_7, timezone(timedelta(hours=7)), None])
moments = st.builds(
    lambda seconds, zone: (
        (EPOCH + timedelta(seconds=seconds)).astimezone(zone)
        if zone is not None
        else (EPOCH + timedelta(seconds=seconds)).replace(tzinfo=None)
    ),
    st.integers(min_value=0, max_value=4 * 3600),
    ZONES,
)
cells = st.one_of(moments, st.none(), st.floats(allow_nan=False), st.text(max_size=3))


@settings(max_examples=300, deadline=None)
@given(
    tables=st.lists(
        st.dictionaries(st.sampled_from(["a", "b", "c"]), st.lists(cells, max_size=12)),
        max_size=3,
    )
)
def test_every_table_is_the_value_by_value_text(tables: list[dict[str, list[Any]]]) -> None:
    texts: dict[int, Any] = {}
    for columns in tables:
        assert backtest.iso_table(columns, texts) == plain(columns)
