"""Unit tests for custom DataFrame and Series Pandas-style operations."""

import pytest
from vector_trading import DataFrame, Series


def test_series_arithmetic():
    s1 = Series([1.0, 2.0, 3.0])
    s2 = Series([10.0, 20.0, 30.0])

    s_add = s1 + s2
    assert s_add[0] == 11.0
    assert s_add[2] == 33.0

    s_mul = s1 * 2.0
    assert s_mul[0] == 2.0
    assert s_mul[2] == 6.0

    s_div = s2 / s1
    assert s_div[0] == 10.0


def test_series_boolean_logic():
    s = Series([10.0, 20.0, 30.0, 40.0])
    mask = (s > 15.0) & (s < 35.0)
    assert mask[0] is False
    assert mask[1] is True
    assert mask[2] is True
    assert mask[3] is False

    # Multiply bool by float
    sig = mask * 1.0
    assert sig[1] == 1.0
    assert sig[0] == 0.0


def test_series_rolling_and_ewm():
    s = Series([10.0, 20.0, 30.0, 40.0, 50.0])
    r_mean = s.rolling(3).mean()
    assert r_mean[0] is None
    assert r_mean[1] is None
    assert r_mean[2] == 20.0
    assert r_mean[4] == 40.0

    ewm_mean = s.ewm(span=3).mean()
    assert len(ewm_mean) == 5
    assert ewm_mean[0] == 10.0


def test_dataframe_indexing_and_filtering():
    df = DataFrame(
        {
            "open": [10.0, 20.0, 30.0],
            "close": [12.0, 18.0, 35.0],
            "symbol": ["A", "B", "C"],
        }
    )

    # Column access
    assert len(df["close"]) == 3
    assert df.close[0] == 12.0

    # Subset
    sub = df[["open", "close"]]
    assert sub.columns == ["open", "close"]

    # Filter
    filtered = df[df["close"] > df["open"]]
    assert len(filtered) == 2
    assert filtered["symbol"].to_list() == ["A", "C"]
