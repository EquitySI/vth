"""DataFrame members (Spec 04, section 7; Spec 03, section 1)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from panels import hours, make_panel, two_symbols, values

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core
from vector_trading._core import errors


def test_properties_of_a_two_symbol_panel() -> None:
    df = two_symbols()
    assert df.shape == (6, 7)
    assert df.symbols == ["A", "B"]
    assert df.interval == "1h"
    assert df.start == hours(1) and df.end == hours(3)  # noqa: PT018
    assert df.columns[:2] == ["datetime", "symbol"]
    assert df.dtypes["close"] == "Float64"
    assert df.dtypes["datetime"] == "Datetime(ns, UTC)"
    assert df.dtypes["symbol"] == "String"
    assert len(df) == 6
    assert "close" in df and "nope" not in df  # noqa: PT018
    assert "DataFrame" in repr(df)


def test_datetime_is_timezone_aware_utc_bar_end() -> None:
    df = two_symbols()
    assert df.start is not None
    assert df.start.tzinfo is not None
    offset = df.start.utcoffset()
    assert offset is not None and offset.total_seconds() == 0  # noqa: PT018
    assert values(df["datetime"])[0] == datetime(2026, 1, 1, 1, tzinfo=UTC)


def test_raw_aliases_return_the_price_columns() -> None:
    df = two_symbols()
    for alias, real in (
        ("raw_close", "close"),
        ("raw_open", "open"),
        ("raw_high", "high"),
        ("raw_low", "low"),
    ):
        assert values(df[alias]) == values(df[real])


def test_missing_column_names_the_available_ones() -> None:
    with pytest.raises(errors.DataError, match="close"):
        two_symbols()["nope"]


def test_assignment_adds_and_replaces_on_this_frame_only() -> None:
    df = two_symbols()
    df["x"] = df["close"] * 2
    assert values(df["x"])[1] == 4.0
    df["x"] = df["close"] * 3
    assert values(df["x"])[1] == 6.0
    assert df.shape[1] == 8


def test_assignment_rules() -> None:
    df, other = two_symbols(), two_symbols()
    with pytest.raises(errors.AlphaError, match="different DataFrames"):
        df["x"] = other["close"]
    with pytest.raises(errors.AlphaError):
        df["symbol"] = df["close"]
    with pytest.raises(TypeError):
        df["x"] = 1.0  # type: ignore[assignment]
    with pytest.raises(TypeError):
        df[0]  # type: ignore[index]


def test_extra_numeric_columns_pass_through() -> None:
    df = make_panel([("A", 1, 1.0), ("A", 2, 2.0)], quote_volume=[5.0, 6.0])
    assert values(df["quote_volume"]) == [5.0, 6.0]


def test_slice_time_is_inclusive_on_both_ends() -> None:
    df = two_symbols()
    assert df.slice_time(hours(2), hours(2)).shape[0] == 2
    assert df.slice_time(start=hours(2)).shape[0] == 4
    assert df.slice_time(end="2026-01-01T02:00:00Z").shape[0] == 4
    assert df.slice_time().shape[0] == 6
    with pytest.raises(errors.DataError):
        df.slice_time(start=hours(10))
    with pytest.raises(errors.ConfigError, match="timezone-aware"):
        df.slice_time(start=datetime(2026, 1, 1, 2))  # naive datetime  # noqa: DTZ001


def test_last_n_bars_keeps_the_last_datetimes_for_every_symbol() -> None:
    df = two_symbols()
    last = df.last_n_bars(2)
    assert last.shape[0] == 4 and last.start == hours(2)  # noqa: PT018
    assert df.last_n_bars(100).shape[0] == 6
    with pytest.raises(errors.ConfigError):
        df.last_n_bars(0)


def test_series_of_a_slice_belong_to_the_slice() -> None:
    df = two_symbols()
    part = df.slice_time(start=hours(2))
    with pytest.raises(errors.AlphaError, match="different DataFrames"):
        df["close"] + part["close"]


def test_head_and_tail_return_columns() -> None:
    head = two_symbols().head(2)
    assert head["symbol"] == ["A", "A"]
    assert head["close"] == [1.0, 2.0]
    assert two_symbols().tail(1)["close"] == [30.0]


def test_construction_rejects_invalid_panels() -> None:
    base: dict[str, list[Any]] = {
        "datetime": [hours(1), hours(2)],
        "symbol": ["A", "A"],
        "open": [1.0, 2.0],
        "high": [2.0, 3.0],
        "low": [1.0, 2.0],
        "close": [1.0, 2.0],
        "volume": [1.0, 2.0],
    }
    with pytest.raises(errors.DataError, match="'volume'"):
        _core._panel_from_columns({k: v for k, v in base.items() if k != "volume"})
    with pytest.raises(errors.DataError, match="non-positive"):
        _core._panel_from_columns({**base, "open": [0.0, 2.0]})
    with pytest.raises(errors.DataError, match="'high'"):
        _core._panel_from_columns({**base, "high": [0.5, 3.0]})
    with pytest.raises(errors.DataError, match="duplicate"):
        _core._panel_from_columns({**base, "datetime": [hours(1), hours(1)]})
    with pytest.raises(errors.DataError, match="adj_factor other than 1.0"):  # noqa: RUF043
        _core._panel_from_columns({**base, "adj_factor": [1.0, 0.5]})
    with pytest.raises(errors.DataError, match="null"):
        _core._panel_from_columns({**base, "close": [1.0, None]})


def test_construction_sorts_the_rows() -> None:
    df = _core._panel_from_columns(
        {
            "datetime": [hours(2), hours(1)],
            "symbol": ["A", "A"],
            "open": [2.0, 1.0],
            "high": [3.0, 2.0],
            "low": [2.0, 1.0],
            "close": [2.0, 1.0],
            "volume": [1.0, 1.0],
        }
    )
    assert values(df["close"]) == [1.0, 2.0]


def test_unbalanced_panel_keeps_cross_section_rows_that_exist() -> None:
    df = make_panel([("A", 1, 1.0), ("A", 2, 2.0), ("B", 2, 20.0)])
    assert df.shape[0] == 3
    assert values(df["close"].shift(1)) == [None, 1.0, None]
