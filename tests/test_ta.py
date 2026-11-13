"""Unit tests for functional ta module."""

from vector_trading import DataFrame, Series, ta


def test_ts_indicators():
    s = Series([10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0, 19.0, 20.0])

    # ts_sma
    sma = ta.ts_sma(s, window=3)
    assert sma[2] == 11.0

    # ts_ema
    ema = ta.ts_ema(s, span=3)
    assert len(ema) == len(s)

    # ts_rsi
    rsi = ta.ts_rsi(s, period=5)
    assert len(rsi) == len(s)

    # ts_macd
    macd, _sig, _hist = ta.ts_macd(s, fast=3, slow=6, signal=3)
    assert len(macd) == len(s)


def test_ts_atr_and_bollinger():
    high = Series([12.0, 13.0, 14.0, 15.0])
    low = Series([9.0, 10.0, 11.0, 12.0])
    close = Series([11.0, 12.0, 13.0, 14.0])

    atr = ta.ts_atr(high, low, close, period=2)
    assert len(atr) == 4

    upper, _mid, _lower, _pct_b, _bw = ta.ts_bollinger(close, window=3)
    assert len(upper) == 4


def test_cs_rank():
    # Multi-asset cross sectional rank
    df = DataFrame(
        {
            "datetime": [1, 1, 1, 2, 2, 2],
            "symbol": ["A", "B", "C", "A", "B", "C"],
            "close": [10.0, 20.0, 30.0, 15.0, 25.0, 35.0],
        }
    )
    ranks = ta.cs_rank(df["close"])
    assert len(ranks) == 6
    # For A, B, C on datetime 1: (rank - 1) / (count - 1) in [0, 1]
    assert round(ranks[0], 2) == 0.0
    assert round(ranks[1], 2) == 0.5
    assert round(ranks[2], 2) == 1.0


def test_cdl_doji():
    # 12 bars with doji at bar 10
    o = [10.0] * 12
    h = [15.0] * 12
    lo = [5.0] * 12
    c = [10.0] * 12  # perfect dojis
    o_s = Series(o)
    h_s = Series(h)
    l_s = Series(lo)
    c_s = Series(c)

    doji = ta.cdl_doji(o_s, h_s, l_s, c_s)
    assert len(doji) == 12
    # First 10 bars are warmup (0), bar 10 onwards is detected doji (100)
    assert doji[0] == 0
    assert doji[10] == 100
    assert doji[11] == 100
