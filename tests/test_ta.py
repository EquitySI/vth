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
    macd, sig, hist = ta.ts_macd(s, fast=3, slow=6, signal=3)
    assert len(macd) == len(s)


def test_ts_atr_and_bollinger():
    high = Series([12.0, 13.0, 14.0, 15.0])
    low = Series([9.0, 10.0, 11.0, 12.0])
    close = Series([11.0, 12.0, 13.0, 14.0])

    atr = ta.ts_atr(high, low, close, period=2)
    assert len(atr) == 4

    upper, mid, lower, pct_b, bw = ta.ts_bollinger(close, window=3)
    assert len(upper) == 4


def test_cs_rank():
    # Multi-asset cross sectional rank
    df = DataFrame({
        "datetime": [1, 1, 1, 2, 2, 2],
        "symbol": ["A", "B", "C", "A", "B", "C"],
        "close": [10.0, 20.0, 30.0, 15.0, 25.0, 35.0],
    })
    ranks = ta.cs_rank(df["close"])
    assert len(ranks) == 6
    # For A, B, C on datetime 1: ranks should be 1/3, 2/3, 3/3
    assert round(ranks[0], 2) == 0.33
    assert round(ranks[1], 2) == 0.67
    assert round(ranks[2], 2) == 1.0


def test_cdl_doji():
    o = Series([10.0, 10.0])
    h = Series([15.0, 12.0])
    l = Series([5.0, 9.0])
    c = Series([10.01, 11.8])  # 1st is tiny body, 2nd is large body

    doji = ta.cdl_doji(o, h, l, c, threshold=0.05)
    assert doji[0] == 1.0
    assert doji[1] == 0.0
