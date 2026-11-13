"""Comprehensive technical indicator correctness tests against TA-Lib.

Validates that all TA operators produce mathematically identical results to TA-Lib
and conform to the specifications in specs/05_TA_OPERATOR_CATALOG.md.
"""

import pytest

np = pytest.importorskip("numpy", reason="the TA-Lib reference tests need the reference extra")
talib = pytest.importorskip("talib", reason="install the reference extra (ta-lib)")

from vector_trading import DataFrame, Series, ta  # noqa: E402


@pytest.fixture
def market_data():
    """Generates 500 bars of realistic synthetic market data."""
    np.random.seed(42)
    n = 500
    base = 100.0 + np.cumsum(np.random.normal(0, 1, n))
    o = base + np.random.uniform(-1.0, 1.0, n)
    h = np.maximum(base, o) + np.random.uniform(0.5, 3.0, n)
    lo = np.minimum(base, o) - np.random.uniform(0.5, 3.0, n)
    c = np.random.uniform(lo, h, n)
    v = np.random.uniform(1000.0, 50000.0, n)

    # Insert a few synthetic candlestick patterns
    # Marubozu at index 40
    o[40] = 100.0
    lo[40] = 99.99
    c[40] = 110.0
    h[40] = 110.01

    # Doji at index 60
    c[60] = o[60] + 0.0001

    # Engulfing at index 80
    o[79] = 105.0
    c[79] = 100.0
    h[79] = 105.5
    lo[79] = 99.5
    o[80] = 99.0
    c[80] = 106.0
    h[80] = 106.5
    lo[80] = 98.5

    return {
        "open": o,
        "high": h,
        "low": lo,
        "close": c,
        "volume": v,
        "s_open": Series(o, name="open"),
        "s_high": Series(h, name="high"),
        "s_low": Series(lo, name="low"),
        "s_close": Series(c, name="close"),
        "s_volume": Series(v, name="volume"),
    }


def assert_series_close_to_talib(
    actual: Series, expected_np: np.ndarray, rtol: float = 1e-6, atol: float = 1e-8
):
    """Asserts that a Series matches TA-Lib numpy output where TA-Lib is not NaN."""
    actual_list = actual.to_list()
    assert len(actual_list) == len(expected_np)

    valid_mask = ~np.isnan(expected_np)
    assert np.any(valid_mask), "TA-Lib produced all NaNs"

    actual_arr = np.array([v if v is not None else np.nan for v in actual_list], dtype=float)

    diff = np.abs(actual_arr[valid_mask] - expected_np[valid_mask])
    max_diff = np.nanmax(diff)
    denom = np.abs(expected_np[valid_mask])
    rel_diff = np.nanmax(diff / np.where(denom > 1e-12, denom, 1.0))

    assert max_diff <= atol or rel_diff <= rtol, (
        f"Mismatch with TA-Lib: max absolute diff {max_diff}, max relative diff {rel_diff}"
    )


def test_trend_operators_vs_talib(market_data):
    s_c = market_data["s_close"]
    s_h = market_data["s_high"]
    s_l = market_data["s_low"]
    c = market_data["close"]
    h = market_data["high"]
    lo = market_data["low"]

    # SMA
    assert_series_close_to_talib(ta.ts_sma(s_c, 20), talib.SMA(c, 20))
    # EMA
    assert_series_close_to_talib(ta.ts_ema(s_c, 20), talib.EMA(c, 20))
    # WMA
    assert_series_close_to_talib(ta.ts_wma(s_c, 20), talib.WMA(c, 20))
    # DEMA
    assert_series_close_to_talib(ta.ts_dema(s_c, 20), talib.DEMA(c, 20))
    # TEMA
    assert_series_close_to_talib(ta.ts_tema(s_c, 20), talib.TEMA(c, 20))
    # TRIMA
    assert_series_close_to_talib(ta.ts_trima(s_c, 20), talib.TRIMA(c, 20))
    # KAMA
    assert_series_close_to_talib(ta.ts_kama(s_c, 20), talib.KAMA(c, 20))
    # T3
    assert_series_close_to_talib(ta.ts_t3(s_c, 20), talib.T3(c, 20))

    # Bollinger Bands
    u, m, l_band, _, _ = ta.ts_bollinger(s_c, window=20, k=2.0)
    tu, tm, tlo = talib.BBANDS(c, 20, 2.0, 2.0)
    assert_series_close_to_talib(u, tu)
    assert_series_close_to_talib(m, tm)
    assert_series_close_to_talib(l_band, tlo)

    # Parabolic SAR
    assert_series_close_to_talib(
        ta.ts_psar(s_h, s_l, af_step=0.02, af_max=0.2), talib.SAR(h, lo, 0.02, 0.2)
    )


def test_momentum_operators_vs_talib(market_data):
    s_o = market_data["s_open"]
    s_h = market_data["s_high"]
    s_l = market_data["s_low"]
    s_c = market_data["s_close"]
    o = market_data["open"]
    h = market_data["high"]
    lo = market_data["low"]
    c = market_data["close"]

    # RSI
    assert_series_close_to_talib(ta.ts_rsi(s_c, 14), talib.RSI(c, 14))

    # MACD
    macd, sig, hist = ta.ts_macd(s_c, 12, 26, 9)
    t_macd, t_sig, t_hist = talib.MACD(c, 12, 26, 9)
    assert_series_close_to_talib(macd, t_macd)
    assert_series_close_to_talib(sig, t_sig)
    assert_series_close_to_talib(hist, t_hist)

    # ROC & MOM
    assert_series_close_to_talib(ta.ts_roc(s_c, 10), talib.ROC(c, 10))
    assert_series_close_to_talib(ta.ts_mom(s_c, 10), talib.MOM(c, 10))

    # Stochastic
    k, d = ta.ts_stoch(s_h, s_l, s_c, 14, 3, 3)
    tk, td = talib.STOCH(h, lo, c, 14, 3, 0, 3, 0)
    assert_series_close_to_talib(k, tk)
    assert_series_close_to_talib(d, td)

    # Williams %R
    assert_series_close_to_talib(ta.ts_willr(s_h, s_l, s_c, 14), talib.WILLR(h, lo, c, 14))

    # CCI
    assert_series_close_to_talib(ta.ts_cci(s_h, s_l, s_c, 20), talib.CCI(h, lo, c, 20))

    # ADX, PLUS_DI, MINUS_DI
    assert_series_close_to_talib(ta.ts_adx(s_h, s_l, s_c, 14), talib.ADX(h, lo, c, 14))
    assert_series_close_to_talib(ta.ts_plus_di(s_h, s_l, s_c, 14), talib.PLUS_DI(h, lo, c, 14))
    assert_series_close_to_talib(ta.ts_minus_di(s_h, s_l, s_c, 14), talib.MINUS_DI(h, lo, c, 14))

    # Aroon
    au, ad = ta.ts_aroon(s_h, s_l, 25)
    tad, tau = talib.AROON(h, lo, 25)
    assert_series_close_to_talib(au, tau)
    assert_series_close_to_talib(ad, tad)

    # Fast Stochastic
    fk, fd = ta.ts_stoch_fast(s_h, s_l, s_c, 14, 3)
    tfk, tfd = talib.STOCHF(h, lo, c, 14, 3, 0)
    assert_series_close_to_talib(fk, tfk)
    assert_series_close_to_talib(fd, tfd)

    # Stochastic RSI
    srsi_k, srsi_d = ta.ts_stoch_rsi(s_c, 14, 5, 3)
    tsrsi_k, tsrsi_d = talib.STOCHRSI(c, 14, 5, 3, 0)
    assert_series_close_to_talib(srsi_k, tsrsi_k)
    assert_series_close_to_talib(srsi_d, tsrsi_d)

    # PPO & APO
    assert_series_close_to_talib(ta.ts_ppo(s_c, 12, 26), talib.PPO(c, 12, 26, 1))
    assert_series_close_to_talib(ta.ts_apo(s_c, 12, 26), talib.APO(c, 12, 26, 1))

    # TRIX
    assert_series_close_to_talib(ta.ts_trix(s_c, 30), talib.TRIX(c, 30))

    # CMO
    assert_series_close_to_talib(ta.ts_cmo(s_c, 14), talib.CMO(c, 14))

    # Ultimate Oscillator
    assert_series_close_to_talib(
        ta.ts_ultimate_osc(s_h, s_l, s_c, 7, 14, 28), talib.ULTOSC(h, lo, c, 7, 14, 28)
    )

    # DX & ADXR
    assert_series_close_to_talib(ta.ts_dx(s_h, s_l, s_c, 14), talib.DX(h, lo, c, 14))
    assert_series_close_to_talib(ta.ts_adxr(s_h, s_l, s_c, 14), talib.ADXR(h, lo, c, 14))

    # PLUS_DM & MINUS_DM
    assert_series_close_to_talib(ta.ts_plus_dm(s_h, s_l, 14), talib.PLUS_DM(h, lo, 14))
    assert_series_close_to_talib(ta.ts_minus_dm(s_h, s_l, 14), talib.MINUS_DM(h, lo, 14))

    # Aroon Oscillator
    assert_series_close_to_talib(ta.ts_aroon_osc(s_h, s_l, 25), talib.AROONOSC(h, lo, 25))

    # Balance of Power (BOP)
    assert_series_close_to_talib(ta.ts_bop(s_o, s_h, s_l, s_c), talib.BOP(o, h, lo, c))


def test_volatility_operators_vs_talib(market_data):
    s_h = market_data["s_high"]
    s_l = market_data["s_low"]
    s_c = market_data["s_close"]
    h = market_data["high"]
    lo = market_data["low"]
    c = market_data["close"]

    # TRANGE
    assert_series_close_to_talib(ta.ts_trange(s_h, s_l, s_c), talib.TRANGE(h, lo, c))
    # ATR
    assert_series_close_to_talib(ta.ts_atr(s_h, s_l, s_c, 14), talib.ATR(h, lo, c, 14))
    # NATR
    assert_series_close_to_talib(ta.ts_natr(s_h, s_l, s_c, 14), talib.NATR(h, lo, c, 14))


def test_volume_operators_vs_talib(market_data):
    s_h = market_data["s_high"]
    s_l = market_data["s_low"]
    s_c = market_data["s_close"]
    s_v = market_data["s_volume"]
    h = market_data["high"]
    lo = market_data["low"]
    c = market_data["close"]
    v = market_data["volume"]

    # OBV
    assert_series_close_to_talib(ta.ts_obv(s_c, s_v), talib.OBV(c, v))
    # MFI
    assert_series_close_to_talib(ta.ts_mfi(s_h, s_l, s_c, s_v, 14), talib.MFI(h, lo, c, v, 14))
    # A/D
    assert_series_close_to_talib(ta.ts_ad(s_h, s_l, s_c, s_v), talib.AD(h, lo, c, v))
    # ADOSC
    assert_series_close_to_talib(
        ta.ts_adosc(s_h, s_l, s_c, s_v, fast=3, slow=10), talib.ADOSC(h, lo, c, v, 3, 10)
    )


def test_stats_operators_vs_talib(market_data):
    s_c = market_data["s_close"]
    s_o = market_data["s_open"]
    c = market_data["close"]
    o = market_data["open"]

    # SUM
    assert_series_close_to_talib(ta.ts_sum(s_c, 20), talib.SUM(c, 20))
    # STDDEV (ddof=0 matching TA-Lib STDDEV)
    assert_series_close_to_talib(ta.ts_std(s_c, 20, ddof=0), talib.STDDEV(c, 20, 1.0))
    # VAR (ddof=0 matching TA-Lib VAR)
    assert_series_close_to_talib(ta.ts_var(s_c, 20, ddof=0), talib.VAR(c, 20, 1.0))
    # MIN & MAX
    assert_series_close_to_talib(ta.ts_min(s_c, 20), talib.MIN(c, 20))
    assert_series_close_to_talib(ta.ts_max(s_c, 20), talib.MAX(c, 20))

    # BETA: TA-Lib BETA takes (benchmark, asset)
    assert_series_close_to_talib(ta.ts_beta(s_c, s_o, 60), talib.BETA(o, c, 60))

    # CORREL
    assert_series_close_to_talib(ta.ts_corr(s_c, s_o, 20), talib.CORREL(c, o, 20))

    # LINEAR REGRESSION
    slope, intercept, _ = ta.ts_linear_regression(s_c, 14)
    assert_series_close_to_talib(slope, talib.LINEARREG_SLOPE(c, 14))
    assert_series_close_to_talib(intercept, talib.LINEARREG_INTERCEPT(c, 14))

    # Time Series Forecast (TSF)
    assert_series_close_to_talib(ta.ts_tsf(s_c, 14), talib.TSF(c, 14))


def test_price_transforms_vs_talib(market_data):
    s_o = market_data["s_open"]
    s_h = market_data["s_high"]
    s_l = market_data["s_low"]
    s_c = market_data["s_close"]
    o = market_data["open"]
    h = market_data["high"]
    lo = market_data["low"]
    c = market_data["close"]

    assert_series_close_to_talib(ta.tf_typical_price(s_h, s_l, s_c), talib.TYPPRICE(h, lo, c))
    assert_series_close_to_talib(ta.tf_median_price(s_h, s_l), talib.MEDPRICE(h, lo))
    assert_series_close_to_talib(ta.tf_weighted_close(s_h, s_l, s_c), talib.WCLPRICE(h, lo, c))
    assert_series_close_to_talib(
        ta.tf_average_price(s_o, s_h, s_l, s_c), talib.AVGPRICE(o, h, lo, c)
    )


def test_candlestick_patterns_vs_talib(market_data):
    s_o = market_data["s_open"]
    s_h = market_data["s_high"]
    s_l = market_data["s_low"]
    s_c = market_data["s_close"]
    o = market_data["open"]
    h = market_data["high"]
    lo = market_data["low"]
    c = market_data["close"]

    # All 14 patterns must produce bit-exact matches to TA-Lib
    patterns = [
        (ta.cdl_doji(s_o, s_h, s_l, s_c), talib.CDLDOJI(o, h, lo, c), "CDLDOJI"),
        (ta.cdl_hammer(s_o, s_h, s_l, s_c), talib.CDLHAMMER(o, h, lo, c), "CDLHAMMER"),
        (ta.cdl_hangingman(s_o, s_h, s_l, s_c), talib.CDLHANGINGMAN(o, h, lo, c), "CDLHANGINGMAN"),
        (
            ta.cdl_shootingstar(s_o, s_h, s_l, s_c),
            talib.CDLSHOOTINGSTAR(o, h, lo, c),
            "CDLSHOOTINGSTAR",
        ),
        (
            ta.cdl_invertedhammer(s_o, s_h, s_l, s_c),
            talib.CDLINVERTEDHAMMER(o, h, lo, c),
            "CDLINVERTEDHAMMER",
        ),
        (ta.cdl_engulfing(s_o, s_h, s_l, s_c), talib.CDLENGULFING(o, h, lo, c), "CDLENGULFING"),
        (ta.cdl_harami(s_o, s_h, s_l, s_c), talib.CDLHARAMI(o, h, lo, c), "CDLHARAMI"),
        (
            ta.cdl_morningstar(s_o, s_h, s_l, s_c),
            talib.CDLMORNINGSTAR(o, h, lo, c),
            "CDLMORNINGSTAR",
        ),
        (
            ta.cdl_eveningstar(s_o, s_h, s_l, s_c),
            talib.CDLEVENINGSTAR(o, h, lo, c),
            "CDLEVENINGSTAR",
        ),
        (ta.cdl_piercing(s_o, s_h, s_l, s_c), talib.CDLPIERCING(o, h, lo, c), "CDLPIERCING"),
        (
            ta.cdl_darkcloudcover(s_o, s_h, s_l, s_c),
            talib.CDLDARKCLOUDCOVER(o, h, lo, c),
            "CDLDARKCLOUDCOVER",
        ),
        (ta.cdl_marubozu(s_o, s_h, s_l, s_c), talib.CDLMARUBOZU(o, h, lo, c), "CDLMARUBOZU"),
        (
            ta.cdl_3whitesoldiers(s_o, s_h, s_l, s_c),
            talib.CDL3WHITESOLDIERS(o, h, lo, c),
            "CDL3WHITESOLDIERS",
        ),
        (
            ta.cdl_3blackcrows(s_o, s_h, s_l, s_c),
            talib.CDL3BLACKCROWS(o, h, lo, c),
            "CDL3BLACKCROWS",
        ),
    ]

    for actual, expected, name in patterns:
        actual_arr = np.array(actual.to_list(), dtype=int)
        assert np.array_equal(actual_arr, expected), f"Pattern {name} failed exact match"


def test_non_talib_tier1_and_tier2_operators(market_data):
    s_o = market_data["s_open"]
    s_h = market_data["s_high"]
    s_l = market_data["s_low"]
    s_c = market_data["s_close"]
    s_v = market_data["s_volume"]

    # Trend
    don_u, _don_m, _don_l = ta.ts_donchian(s_h, s_l, 20)
    assert len(don_u) == 500
    kel_u, _kel_m, _kel_l = ta.ts_keltner(s_h, s_l, s_c, span=20, mult=2.0)
    assert len(kel_u) == 500
    assert len(ta.ts_hma(s_c, 20)) == 500
    assert len(ta.ts_zlema(s_c, 20)) == 500
    assert len(ta.ts_alma(s_c, 20)) == 500
    st_line, _st_dir = ta.ts_supertrend(s_h, s_l, s_c, period=10, multiplier=3.0)
    assert len(st_line) == 500
    tenkan, _kijun, _sa, _sb = ta.ts_ichimoku(s_h, s_l, 9, 26, 52)
    assert len(tenkan) == 500
    atr_u, _atr_m, _atr_l = ta.ts_atr_bands(s_h, s_l, s_c, 20, 2.0)
    assert len(atr_u) == 500
    ck_l, _ck_s = ta.ts_chande_kroll_stop(s_h, s_l, s_c, 10, 1.0, 9)
    assert len(ck_l) == 500

    # Momentum
    assert len(ta.ts_tsi(s_c, 25, 13)) == 500
    assert len(ta.ts_awesome_osc(s_h, s_l, 5, 34)) == 500
    vp, _vm = ta.ts_vortex(s_h, s_l, s_c, 14)
    assert len(vp) == 500
    assert len(ta.ts_choppiness(s_h, s_l, s_c, 14)) == 500
    bull_p, _bear_p = ta.ts_elder_ray(s_h, s_l, s_c, 13)
    assert len(bull_p) == 500
    assert len(ta.ts_coppock(s_c, 10, 11, 14)) == 500
    sqz_on, _sqz_mom = ta.ts_squeeze(s_h, s_l, s_c)
    assert len(sqz_on) == 500

    # Volatility
    assert len(ta.ts_realized_vol(s_c, 20, 252)) == 500
    assert len(ta.ts_parkinson(s_h, s_l, 20, 252)) == 500
    assert len(ta.ts_garman_klass(s_o, s_h, s_l, s_c, 20, 252)) == 500
    assert len(ta.ts_rogers_satchell(s_o, s_h, s_l, s_c, 20, 252)) == 500
    assert len(ta.ts_yang_zhang(s_o, s_h, s_l, s_c, 20, 252)) == 500
    assert len(ta.ts_chaikin_vol(s_h, s_l, 10, 10)) == 500
    assert len(ta.ts_ulcer_index(s_c, 14)) == 500
    assert len(ta.ts_mass_index(s_h, s_l, 9, 25)) == 500

    # Volume
    assert len(ta.ts_vwma(s_c, s_v, 20)) == 500
    assert len(ta.ts_cmf(s_h, s_l, s_c, s_v, 20)) == 500
    assert len(ta.ts_addv(s_c, s_v, 20)) == 500
    assert len(ta.ts_amihud(s_c, s_v, 20)) == 500
    assert len(ta.ts_pvt(s_c, s_v)) == 500
    assert len(ta.ts_force_index(s_c, s_v, 13)) == 500
    assert len(ta.ts_volume_osc(s_v, 5, 10)) == 500
    assert len(ta.ts_eom(s_h, s_l, s_v, 14)) == 500
    assert len(ta.ts_vwap(s_h, s_l, s_c, s_v, 20)) == 500

    # Stats
    assert len(ta.ts_median(s_c, 20)) == 500
    assert len(ta.ts_argmax(s_c, 20)) == 500
    assert len(ta.ts_argmin(s_c, 20)) == 500
    assert len(ta.ts_quantile(s_c, 20, 0.5)) == 500
    assert len(ta.ts_rank(s_c, 20)) == 500
    assert len(ta.ts_zscore(s_c, 20)) == 500
    assert len(ta.ts_skew(s_c, 30)) == 500
    assert len(ta.ts_kurtosis(s_c, 30)) == 500
    assert len(ta.ts_cov(s_c, s_o, 20)) == 500
    assert len(ta.ts_decay_linear(s_c, 10)) == 500
    assert len(ta.ts_delay(s_c, 1)) == 500
    assert len(ta.ts_delta(s_c, 1)) == 500
    assert len(ta.ts_spearman(s_c, s_o, 20)) == 500
    assert len(ta.ts_mad(s_c, 20)) == 500
    assert len(ta.ts_sem(s_c, 20)) == 500
    assert len(ta.ts_winsorize(s_c, 20)) == 500
    assert len(ta.ts_sharpe(s_c, 60, 252)) == 500
    assert len(ta.ts_sortino(s_c, 60, 252)) == 500

    # Transforms
    assert len(ta.tf_returns(s_c, 1)) == 500
    assert len(ta.tf_log_returns(s_c, 1)) == 500
    assert len(ta.tf_log(s_c)) == 500
    assert len(ta.tf_pct_change(s_c, 1)) == 500
    assert len(ta.tf_diff(s_c, 1)) == 500
    assert len(ta.tf_clip(s_c, 90.0, 110.0)) == 500
    assert len(ta.tf_scale(s_c, 0.0, 1.0)) == 500
    ha_o, _ha_h, _ha_l, _ha_c = ta.tf_heikin_ashi(s_o, s_h, s_l, s_c)
    assert len(ha_o) == 500

    # Utilities
    latch = ta.ts_latch(s_c > 100.0, s_c < 95.0)
    assert len(latch) == 500
    cond_res = ta.if_else(s_c > 100.0, 1.0, -1.0)
    assert len(cond_res) == 500


def test_cross_sectional_operators():
    df = DataFrame(
        {
            "datetime": [1, 1, 1, 1, 2, 2, 2, 2],
            "symbol": ["A", "B", "C", "D", "A", "B", "C", "D"],
            "score": [10.0, 20.0, 30.0, 40.0, 1.0, 2.0, 3.0, 4.0],
            "sector": ["tech", "tech", "fin", "fin", "tech", "tech", "fin", "fin"],
        }
    )

    # cs_rank
    r = ta.cs_rank(df["score"], pct=True)
    assert len(r) == 8
    # With 4 symbols, ranks are (1-1)/3=0.0, (2-1)/3=0.333, (3-1)/3=0.667, (4-1)/3=1.0
    assert abs(r[0] - 0.0) < 1e-6
    assert abs(r[1] - 1.0 / 3.0) < 1e-6
    assert abs(r[2] - 2.0 / 3.0) < 1e-6
    assert abs(r[3] - 1.0) < 1e-6

    # cs_zscore
    z = ta.cs_zscore(df["score"])
    assert len(z) == 8
    # Mean of 10, 20, 30, 40 is 25.0
    assert z[0] < 0.0
    assert z[3] > 0.0

    # cs_demean
    dm = ta.cs_demean(df["score"])
    assert dm[0] == -15.0
    assert dm[1] == -5.0
    assert dm[2] == 5.0
    assert dm[3] == 15.0

    # cs_scale
    sc = ta.cs_scale(df["score"], target_gross=1.0)
    # Sum of abs weights should equal 1.0 at each datetime
    assert abs(sc[0] + sc[1] + sc[2] + sc[3] - 1.0) < 1e-6

    # cs_sum, mean, min, max, count
    assert ta.cs_sum(df["score"])[0] == 100.0
    assert ta.cs_mean(df["score"])[0] == 25.0
    assert ta.cs_min(df["score"])[0] == 10.0
    assert ta.cs_max(df["score"])[0] == 40.0
    assert ta.cs_count(df["score"])[0] == 4.0

    # cs_quantile
    q = ta.cs_quantile(df["score"], buckets=4)
    assert q[0] == 1.0
    assert q[3] == 4.0

    # cs_top_bottom
    tb = ta.cs_top_bottom(df["score"], top_pct=0.25, bottom_pct=0.25)
    assert tb[0] == -1.0
    assert tb[3] == 1.0

    # cs_top_n
    tn = ta.cs_top_n(df["score"], n=2)
    assert tn[0] is False
    assert tn[1] is False
    assert tn[2] is True
    assert tn[3] is True

    # cs_weight_cap
    wc = ta.cs_weight_cap(df["score"], max_weight=25.0)
    assert wc[3] == 25.0

    # cs_neutralize by sector
    neut = ta.cs_neutralize(df["score"], df["sector"])
    # tech values are 10, 20 (mean 15) -> -5, 5
    # fin values are 30, 40 (mean 35) -> -5, 5
    assert neut[0] == -5.0
    assert neut[1] == 5.0
    assert neut[2] == -5.0
    assert neut[3] == 5.0


def test_multi_symbol_panel_per_symbol_execution():
    """Verify time-series indicators execute strictly per-symbol on panel DataFrames."""
    df = DataFrame(
        {
            "datetime": [1, 2, 3, 4, 1, 2, 3, 4],
            "symbol": ["A", "A", "A", "A", "B", "B", "B", "B"],
            "close": [10.0, 11.0, 12.0, 13.0, 100.0, 110.0, 120.0, 130.0],
        }
    )

    sma = ta.ts_sma(df["close"], window=2)
    assert len(sma) == 8

    # Symbol A:
    # bar 0: None, bar 1: 10.5, bar 2: 11.5, bar 3: 12.5
    assert sma[0] is None
    assert sma[1] == 10.5
    assert sma[2] == 11.5
    assert sma[3] == 12.5

    # Symbol B:
    # bar 4: None, bar 5: 105.0, bar 6: 115.0, bar 7: 125.0
    assert sma[4] is None
    assert sma[5] == 105.0
    assert sma[6] == 115.0
    assert sma[7] == 125.0
