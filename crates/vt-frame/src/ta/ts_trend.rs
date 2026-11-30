//! Trend and moving average operators (Spec 05, sections 4.1 and 5).

use super::{
    map_panel, map_segments_1, map_segments_2, map_segments_3_out2, map_segments_3_out3, take,
};
use crate::kernels::trend;
use crate::series::Series;
use vt_core::error::VtResult;

/// Simple Moving Average.
pub fn ts_sma(x: &Series, window: usize) -> VtResult<Series> {
    map_segments_1(x, "sma", |s| trend::sma(s, window))
}

/// Exponential Moving Average (matches TA-Lib EMA).
///
/// The same values as `trend::ema` (Polars' `ewm_mean` over each symbol, `alpha = 2 / (span +
/// 1)`, at least `span` values), computed by [`Ewm`] per symbol segment.
pub fn ts_ema(x: &Series, span: usize) -> VtResult<Series> {
    let inputs = finite_inputs(x)?;
    let alpha = 2.0 / (span as f64 + 1.0);
    let mut out: Vec<Option<f64>> = vec![None; inputs.len()];
    if Ewm::valid(alpha) {
        for range in segment_ranges(x, inputs.len()) {
            let mut ewm = Ewm::new(alpha, span);
            for i in range {
                let v = inputs.get(i).copied().flatten();
                if let Some(slot) = out.get_mut(i) {
                    *slot = ewm.update(v).filter(|e| e.is_finite());
                }
            }
        }
    }
    Series::from_f64(x.parent(), "ema", out)
}

/// The values of `x` as the expression kernels read them: `NaN` and infinity are null.
pub(super) fn finite_inputs(x: &Series) -> VtResult<Vec<Option<f64>>> {
    Ok(x.f64_values()?
        .into_iter()
        .map(|v| v.filter(|f| f.is_finite()))
        .collect())
}

/// The row ranges of the symbol segments of `x`'s panel; one range of all `n` rows when the
/// segments do not cover exactly `n` rows (what the expression kernels do).
pub(super) fn segment_ranges(x: &Series, n: usize) -> Vec<std::ops::Range<usize>> {
    let ranges: Vec<std::ops::Range<usize>> = x.parent().index.segments().collect();
    if ranges.iter().map(|r| r.len()).sum::<usize>() == n {
        ranges
    } else {
        std::iter::once(0..n).collect()
    }
}

/// Polars' `ewm_mean` state with `adjust = false` and `ignore_nulls = true`, step for step and
/// in the same floating-point order: the first value seeds the mean; each later value moves it by
/// `(v - mean) * (alpha / (weight * (1 - alpha) + alpha))` with the weight reset to one; a null
/// leaves the state alone and gives null, as does any value before `min_periods` values.
pub(super) struct Ewm {
    mean: f64,
    weight: f64,
    alpha: f64,
    count: usize,
    min_periods: usize,
}

impl Ewm {
    /// Polars refuses an `alpha` outside `[0, 1]`, and the expression kernel then gives null for
    /// every row.
    pub(super) fn valid(alpha: f64) -> bool {
        (0.0..=1.0).contains(&alpha)
    }

    pub(super) fn new(alpha: f64, min_periods: usize) -> Self {
        Self {
            mean: 0.0,
            weight: 0.0,
            alpha,
            count: 0,
            min_periods: min_periods.max(1),
        }
    }

    pub(super) fn update(&mut self, value: Option<f64>) -> Option<f64> {
        let v = value?;
        if self.count == 0 {
            self.count = 1;
            self.mean = v;
            self.weight = 1.0;
        } else {
            self.weight *= 1.0 - self.alpha;
            let new_weight = self.weight + self.alpha;
            self.mean = self.mean + (v - self.mean) * (self.alpha / new_weight);
            self.weight = 1.0;
            self.count += 1;
        }
        (self.count >= self.min_periods).then_some(self.mean)
    }
}

/// Weighted Moving Average.
pub fn ts_wma(x: &Series, window: usize) -> VtResult<Series> {
    map_segments_1(x, "wma", |s| trend::wma(s, window))
}

/// Double Exponential Moving Average (matches TA-Lib DEMA).
pub fn ts_dema(x: &Series, span: usize) -> VtResult<Series> {
    map_segments_1(x, "dema", |s| trend::dema(s, span))
}

/// Triple Exponential Moving Average (matches TA-Lib TEMA).
pub fn ts_tema(x: &Series, span: usize) -> VtResult<Series> {
    map_segments_1(x, "tema", |s| trend::tema(s, span))
}

/// Triangular Moving Average (matches TA-Lib TRIMA).
pub fn ts_trima(x: &Series, window: usize) -> VtResult<Series> {
    map_segments_1(x, "trima", |s| trend::trima(s, window))
}

/// Hull Moving Average.
pub fn ts_hma(x: &Series, window: usize) -> VtResult<Series> {
    map_segments_1(x, "hma", |s| trend::hma(s, window))
}

/// Zero-Lag Exponential Moving Average.
pub fn ts_zlema(x: &Series, span: usize) -> VtResult<Series> {
    map_segments_1(x, "zlema", |s| trend::zlema(s, span))
}

/// Tillson T3 Moving Average (matches TA-Lib T3).
pub fn ts_t3(x: &Series, span: usize, vfactor: f64) -> VtResult<Series> {
    map_segments_1(x, "t3", |s| trend::t3(s, span, vfactor))
}

/// Arnaud Legoux Moving Average (ALMA).
pub fn ts_alma(x: &Series, window: usize, offset: f64, sigma: f64) -> VtResult<Series> {
    map_segments_1(x, "alma", |s| trend::alma(s, window, offset, sigma))
}

/// Kaufman Adaptive Moving Average (matches TA-Lib KAMA).
pub fn ts_kama(x: &Series, period: usize, fast_span: usize, slow_span: usize) -> VtResult<Series> {
    map_segments_1(x, "kama", |s| trend::kama(s, period, fast_span, slow_span))
}

/// Bollinger Bands: (upper, mid, lower, pct_b, bandwidth).
pub fn ts_bollinger(
    x: &Series,
    window: usize,
    k: f64,
    ddof: usize,
) -> VtResult<(Series, Series, Series, Series, Series)> {
    let mut out = map_panel(
        &[x],
        &["upper", "mid", "lower", "pct_b", "bandwidth"],
        |r| {
            let (u, m, l, pb, bw) = trend::bollinger(&r[0], window, k, ddof);
            vec![u, m, l, pb, bw]
        },
    )?
    .into_iter();
    Ok((
        take(&mut out)?,
        take(&mut out)?,
        take(&mut out)?,
        take(&mut out)?,
        take(&mut out)?,
    ))
}

/// Donchian Channels: (upper, mid, lower).
pub fn ts_donchian(
    high: &Series,
    low: &Series,
    window: usize,
) -> VtResult<(Series, Series, Series)> {
    let mut out = map_panel(&[high, low], &["upper", "mid", "lower"], |r| {
        let (u, m, l) = trend::donchian(&r[0], &r[1], window);
        vec![u, m, l]
    })?
    .into_iter();
    Ok((take(&mut out)?, take(&mut out)?, take(&mut out)?))
}

/// Keltner Channels: (upper, mid, lower). An EMA of the close over `span` bars plus or minus
/// `mult` times the Wilder ATR over `atr_period` bars.
pub fn ts_keltner(
    high: &Series,
    low: &Series,
    close: &Series,
    span: usize,
    atr_period: usize,
    mult: f64,
) -> VtResult<(Series, Series, Series)> {
    map_segments_3_out3(high, low, close, "upper", "mid", "lower", |h, l, c| {
        trend::keltner(h, l, c, span, atr_period, mult)
    })
}

/// Supertrend: (supertrend, direction).
pub fn ts_supertrend(
    high: &Series,
    low: &Series,
    close: &Series,
    period: usize,
    multiplier: f64,
) -> VtResult<(Series, Series)> {
    map_segments_3_out2(high, low, close, "supertrend", "direction", |h, l, c| {
        trend::supertrend(h, l, c, period, multiplier)
    })
}

/// Parabolic SAR (matches TA-Lib SAR).
pub fn ts_psar(high: &Series, low: &Series, af_step: f64, af_max: f64) -> VtResult<Series> {
    map_segments_2(high, low, "psar", |h, l| trend::psar(h, l, af_step, af_max))
}

/// Ichimoku Kinko Hyo: (tenkan, kijun, senkou_span_a, senkou_span_b).
pub fn ts_ichimoku(
    high: &Series,
    low: &Series,
    tenkan: usize,
    kijun: usize,
    senkou_b: usize,
) -> VtResult<(Series, Series, Series, Series)> {
    let mut out = map_panel(
        &[high, low],
        &["tenkan", "kijun", "senkou_span_a", "senkou_span_b"],
        |r| {
            let (t, k, a, b) = trend::ichimoku(&r[0], &r[1], tenkan, kijun, senkou_b);
            vec![t, k, a, b]
        },
    )?
    .into_iter();
    Ok((
        take(&mut out)?,
        take(&mut out)?,
        take(&mut out)?,
        take(&mut out)?,
    ))
}

/// ATR Bands: (upper, mid, lower).
pub fn ts_atr_bands(
    high: &Series,
    low: &Series,
    close: &Series,
    period: usize,
    mult: f64,
) -> VtResult<(Series, Series, Series)> {
    map_segments_3_out3(high, low, close, "upper", "mid", "lower", |h, l, c| {
        trend::atr_bands(h, l, c, period, mult)
    })
}

/// Chande Kroll Stop: (long_stop, short_stop).
pub fn ts_chande_kroll_stop(
    high: &Series,
    low: &Series,
    close: &Series,
    period: usize,
    mult: f64,
    stop_period: usize,
) -> VtResult<(Series, Series)> {
    map_segments_3_out2(high, low, close, "long_stop", "short_stop", |h, l, c| {
        trend::chande_kroll_stop(h, l, c, period, mult, stop_period)
    })
}

#[cfg(test)]
pub(crate) mod tests {
    // reason: test code; a panic on a broken fixture is the intended failure.
    #![allow(
        clippy::unwrap_used,
        clippy::expect_used,
        clippy::indexing_slicing,
        clippy::panic
    )]

    use polars::prelude::{Column, DataFrame as PlFrame, NamedFrom, Series as PlSeries};
    use vt_core::panel::datetime_series;

    use super::*;
    use crate::DataFrame;

    const HOUR: i64 = 3_600_000_000_000;
    /// 2026-01-01T00:00:00Z.
    const START: i64 = 1_767_225_600_000_000_000;

    /// One input of an identity case and the outputs main's build gave for it, written as
    /// 64-bit patterns (`-` is null). The expected strings were dumped from main's release
    /// extension (31dce66) through `ta.*` in Python, not computed by this code.
    pub(crate) struct Case {
        pub(crate) name: &'static str,
        pub(crate) rows: &'static [(&'static str, i64)],
        pub(crate) x: &'static str,
        pub(crate) expected: &'static [(&'static str, &'static str)],
    }

    pub(crate) fn decode(text: &str) -> Vec<Option<u64>> {
        text.split(',')
            .map(|t| (t != "-").then(|| u64::from_str_radix(t, 16).unwrap()))
            .collect()
    }

    pub(crate) fn bits(s: &Series) -> Vec<Option<u64>> {
        s.f64_values()
            .unwrap()
            .into_iter()
            .map(|v| v.map(f64::to_bits))
            .collect()
    }

    /// The `x` column of a 1h panel with `rows` (sorted by symbol, then hour) and `x` as bits.
    pub(crate) fn panel_x(rows: &[(&str, i64)], x: &[Option<u64>]) -> Series {
        panel(rows, x).column("x").unwrap()
    }

    /// A 1h panel with `rows` (sorted by symbol, then hour) and a column `x` given as bits.
    pub(crate) fn panel(rows: &[(&str, i64)], x: &[Option<u64>]) -> DataFrame {
        let n = rows.len();
        let close: Vec<f64> = (0..n).map(|i| 100.0 + i as f64).collect();
        let shifted = |d: f64| close.iter().map(|c| c + d).collect::<Vec<f64>>();
        let x: Vec<Option<f64>> = x.iter().map(|b| b.map(f64::from_bits)).collect();
        let columns: Vec<Column> = vec![
            datetime_series(
                "datetime",
                rows.iter().map(|r| START + r.1 * HOUR).collect(),
            )
            .unwrap()
            .into(),
            PlSeries::new(
                "symbol".into(),
                rows.iter().map(|r| r.0).collect::<Vec<_>>(),
            )
            .into(),
            PlSeries::new("open".into(), close.clone()).into(),
            PlSeries::new("high".into(), shifted(1.0)).into(),
            PlSeries::new("low".into(), shifted(-1.0)).into(),
            PlSeries::new("close".into(), close.clone()).into(),
            PlSeries::new("volume".into(), vec![100.0; n]).into(),
            PlSeries::new("x".into(), x).into(),
        ];
        DataFrame::new(PlFrame::new(n, columns).unwrap(), Some("1h")).unwrap()
    }

    /// Seeded random panels: uneven symbols, missing rows, and values drawn from ties, signed
    /// zeros, `NaN` payloads, infinities, nulls, huge and tiny magnitudes and random walks.
    pub(crate) fn fuzz_panels(count: usize, seed: u64) -> Vec<Series> {
        const POOL: [u64; 14] = [
            0x0000_0000_0000_0000,
            0x8000_0000_0000_0000,
            0x3ff0_0000_0000_0000,
            0xbff0_0000_0000_0000,
            0x4000_0000_0000_0000,
            0x7ff0_0000_0000_0000,
            0xfff0_0000_0000_0000,
            0x7ff8_0000_0000_0000,
            0xfff8_0000_0000_0000,
            0x7ff8_dead_beef_0001,
            0x7ff0_0000_0000_0001,
            0x7fe1_ccf3_85eb_c8a0,
            0xffe1_ccf3_85eb_c8a0,
            0x0000_0000_0000_0001,
        ];
        let mut state = seed;
        let mut next = move || {
            state = state
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            (state >> 11) as f64 / (1u64 << 53) as f64
        };
        let names = ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L"];
        (0..count)
            .map(|_| {
                let symbols = 1 + (next() * names.len() as f64) as usize;
                let hours = 1 + (next() * 40.0) as i64;
                let keep = [1.0, 0.9, 0.6][(next() * 3.0) as usize];
                let mode = (next() * 4.0) as usize;
                let mut rows: Vec<(&str, i64)> = Vec::new();
                for name in names.iter().take(symbols) {
                    for h in 1..=hours {
                        if next() < keep {
                            rows.push((name, h));
                        }
                    }
                }
                if rows.is_empty() {
                    rows.push(("A", 1));
                }
                let mut walk: f64 = 100.0;
                let x: Vec<Option<u64>> = rows
                    .iter()
                    .map(|_| match mode {
                        0 => (next() > 0.15).then(|| POOL[(next() * POOL.len() as f64) as usize]),
                        1 => (next() > 0.1)
                            .then(|| ((next() * 7.0) as i64 - 3) as f64)
                            .map(f64::to_bits),
                        2 => {
                            walk += [-1.0, 0.0, 1.0, 0.5][(next() * 4.0) as usize];
                            (next() > 0.05).then_some(walk.to_bits())
                        }
                        _ => Some(((next() - 0.5) * 1e6).to_bits()),
                    })
                    .collect();
                panel_x(&rows, &x)
            })
            .collect()
    }

    /// Checks every call of `cases` whose name starts with `prefix`; returns how many ran.
    pub(crate) fn check_cases(
        cases: &[Case],
        prefix: &str,
        run: impl Fn(&Series, &str) -> Series,
    ) -> usize {
        let mut checked = 0;
        for case in cases {
            let x = panel_x(case.rows, &decode(case.x));
            assert_eq!(bits(&x), decode(case.x), "{}: input", case.name);
            for (call, expected) in case.expected.iter().filter(|c| c.0.starts_with(prefix)) {
                checked += 1;
                let out = run(&x, call);
                assert_eq!(
                    out.dtype(),
                    crate::series::DType::Float64,
                    "{}: {call}",
                    case.name
                );
                assert_eq!(bits(&out), decode(expected), "{}: {call}", case.name);
            }
        }
        checked
    }

    /// Runs `ema span=<n>` or `rsi period=<n>` through the public operators.
    pub(crate) fn run_ts(x: &Series, call: &str) -> Series {
        let (op, n) = call.split_once('=').unwrap();
        let n: usize = n.parse().unwrap();
        match op {
            "ema span" => ts_ema(x, n).unwrap(),
            "rsi period" => crate::ta::ts_momentum::ts_rsi(x, n).unwrap(),
            other => panic!("unknown call {other}"),
        }
    }

    pub(crate) const CASES: &[Case] = &[
        Case {
            name: "nan gain, zero loss",
            rows: AB8,
            x: "ffe1ccf385ebc8a0,7fe1ccf385ebc8a0,7fe1ccf385ebc8a0,7fe1c\
                cf385ebc8a0,7fe1ccf385ebc8a0,7fe1ccf385ebc8a0,7fe1ccf385\
                ebc8a0,7fe1ccf385ebc8a0,0000000000000000,7fe1ccf385ebc8a\
                0,7fe1ccf385ebc8a0,7fbc7b1f3cac7433,7fbc7b1f3cac7433,7fb\
                c7b1f3cac7433,7fbc7b1f3cac7433,7fbc7b1f3cac7433",
            expected: &[
                (
                    "rsi period=1",
                    "-,4059000000000000,4059000000000000,4059000000000000,405\
                    9000000000000,4059000000000000,4059000000000000,40590000\
                    00000000,-,4059000000000000,0000000000000000,00000000000\
                    00000,0000000000000000,0000000000000000,0000000000000000\
                    ,0000000000000000",
                ),
                (
                    "rsi period=2",
                    "-,-,4059000000000000,4059000000000000,4059000000000000,4\
                    059000000000000,4059000000000000,4059000000000000,-,-,40\
                    59000000000000,40433b13b13b13b1,40433b13b13b13b1,40433b1\
                    3b13b13b1,40433b13b13b13b1,40433b13b13b13b1",
                ),
                (
                    "ema span=2",
                    "-,-,-,-,-,-,-,-,-,7fd7bbef5d3a60d5,7fdfa53f26f8811c,7fce\
                    97348389d224,7fc3b0c695676cc8,7fc00ea1f0b14afe,7fbdb12b7\
                    393d4cb,7fbce278a44ee9bb",
                ),
            ],
        },
        Case {
            name: "leading and interior gaps",
            rows: AB12,
            x: "-,-,3ff0000000000000,4000000000000000,-,4008000000000000\
                ,4000000000000000,-,-,4010000000000000,4010000000000000,\
                3ff0000000000000,-,-,3ff0000000000000,4000000000000000,-\
                ,4008000000000000,4000000000000000,-,-,4010000000000000,\
                4010000000000000,3ff0000000000000",
            expected: &[
                (
                    "ema span=3",
                    "-,-,-,-,-,4002000000000000,4001000000000000,-,-,40088000\
                    00000000,400c400000000000,4002200000000000,-,-,-,-,-,400\
                    2000000000000,4001000000000000,-,-,4008800000000000,400c\
                    400000000000,4002200000000000",
                ),
                (
                    "rsi period=3",
                    "-,-,-,-,-,-,-,-,-,-,4050aaaaaaaaaaab,4034834834834838,-,\
                    -,-,-,-,-,-,-,-,-,4050aaaaaaaaaaab,4034834834834838",
                ),
            ],
        },
        Case {
            name: "overflow",
            rows: AB20,
            x: "7fe1ccf385ebc8a0,ffe1ccf385ebc8a0,7fe1ccf385ebc8a0,00000\
                00000000000,ffe1ccf385ebc8a0,7fe1ccf385ebc8a0,ffe1ccf385\
                ebc8a0,7fe1ccf385ebc8a0,0000000000000000,ffe1ccf385ebc8a\
                0,7fe1ccf385ebc8a0,ffe1ccf385ebc8a0,7fe1ccf385ebc8a0,000\
                0000000000000,ffe1ccf385ebc8a0,7fe1ccf385ebc8a0,ffe1ccf3\
                85ebc8a0,7fe1ccf385ebc8a0,0000000000000000,ffe1ccf385ebc\
                8a0,7fe1ccf385ebc8a0,ffe1ccf385ebc8a0,7fe1ccf385ebc8a0,0\
                000000000000000,ffe1ccf385ebc8a0,7fe1ccf385ebc8a0,ffe1cc\
                f385ebc8a0,7fe1ccf385ebc8a0,0000000000000000,ffe1ccf385e\
                bc8a0,7fe1ccf385ebc8a0,ffe1ccf385ebc8a0,7fe1ccf385ebc8a0\
                ,0000000000000000,ffe1ccf385ebc8a0,7fe1ccf385ebc8a0,ffe1\
                ccf385ebc8a0,7fe1ccf385ebc8a0,0000000000000000,ffe1ccf38\
                5ebc8a0",
            expected: &[
                (
                    "ema span=2",
                    "-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,\
                    -,-,-,-,-,-,-,-,-,-,-,-",
                ),
                (
                    "rsi period=2",
                    "-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,\
                    -,-,-,-,-,-,-,-,-,-,-,-",
                ),
            ],
        },
        Case {
            name: "constant",
            rows: AB30,
            x: "4014000000000000,4014000000000000,4014000000000000,40140\
                00000000000,4014000000000000,4014000000000000,4014000000\
                000000,4014000000000000,4014000000000000,401400000000000\
                0,4014000000000000,4014000000000000,4014000000000000,401\
                4000000000000,4014000000000000,4014000000000000,40140000\
                00000000,4014000000000000,4014000000000000,4014000000000\
                000,4014000000000000,4014000000000000,4014000000000000,4\
                014000000000000,4014000000000000,4014000000000000,401400\
                0000000000,4014000000000000,4014000000000000,40140000000\
                00000,4014000000000000,4014000000000000,4014000000000000\
                ,4014000000000000,4014000000000000,4014000000000000,4014\
                000000000000,4014000000000000,4014000000000000,401400000\
                0000000,4014000000000000,4014000000000000,40140000000000\
                00,4014000000000000,4014000000000000,4014000000000000,40\
                14000000000000,4014000000000000,4014000000000000,4014000\
                000000000,4014000000000000,4014000000000000,401400000000\
                0000,4014000000000000,4014000000000000,4014000000000000,\
                4014000000000000,4014000000000000,4014000000000000,40140\
                00000000000",
            expected: &[
                (
                    "ema span=0",
                    "-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,\
                    -,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,\
                    -,-,-,-",
                ),
                (
                    "rsi period=0",
                    "-,0000000000000000,0000000000000000,0000000000000000,000\
                    0000000000000,0000000000000000,0000000000000000,00000000\
                    00000000,0000000000000000,0000000000000000,0000000000000\
                    000,0000000000000000,0000000000000000,0000000000000000,0\
                    000000000000000,0000000000000000,0000000000000000,000000\
                    0000000000,0000000000000000,0000000000000000,00000000000\
                    00000,0000000000000000,0000000000000000,0000000000000000\
                    ,0000000000000000,0000000000000000,0000000000000000,0000\
                    000000000000,0000000000000000,0000000000000000,-,0000000\
                    000000000,0000000000000000,0000000000000000,000000000000\
                    0000,0000000000000000,0000000000000000,0000000000000000,\
                    0000000000000000,0000000000000000,0000000000000000,00000\
                    00000000000,0000000000000000,0000000000000000,0000000000\
                    000000,0000000000000000,0000000000000000,000000000000000\
                    0,0000000000000000,0000000000000000,0000000000000000,000\
                    0000000000000,0000000000000000,0000000000000000,00000000\
                    00000000,0000000000000000,0000000000000000,0000000000000\
                    000,0000000000000000,0000000000000000",
                ),
                (
                    "rsi period=3",
                    "-,-,-,0000000000000000,0000000000000000,0000000000000000\
                    ,0000000000000000,0000000000000000,0000000000000000,0000\
                    000000000000,0000000000000000,0000000000000000,000000000\
                    0000000,0000000000000000,0000000000000000,00000000000000\
                    00,0000000000000000,0000000000000000,0000000000000000,00\
                    00000000000000,0000000000000000,0000000000000000,0000000\
                    000000000,0000000000000000,0000000000000000,000000000000\
                    0000,0000000000000000,0000000000000000,0000000000000000,\
                    0000000000000000,-,-,-,0000000000000000,0000000000000000\
                    ,0000000000000000,0000000000000000,0000000000000000,0000\
                    000000000000,0000000000000000,0000000000000000,000000000\
                    0000000,0000000000000000,0000000000000000,00000000000000\
                    00,0000000000000000,0000000000000000,0000000000000000,00\
                    00000000000000,0000000000000000,0000000000000000,0000000\
                    000000000,0000000000000000,0000000000000000,000000000000\
                    0000,0000000000000000,0000000000000000,0000000000000000,\
                    0000000000000000,0000000000000000",
                ),
                (
                    "ema span=50",
                    "-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,\
                    -,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,\
                    -,-,-,-",
                ),
            ],
        },
        Case {
            name: "nan kinds",
            rows: GRID5,
            x: "0000000000000000,fff8000000000000,4000000000000000,7ff00\
                00000000001,4010000000000000,7ff8000000000000,4018000000\
                000000,7ff8deadbeef0001,4020000000000000,fff400000000012\
                3,4024000000000000,fff8000000000000,4028000000000000,7ff\
                0000000000001,402c000000000000,7ff8000000000000,40300000\
                00000000,7ff8deadbeef0001,4032000000000000,fff4000000000\
                123",
            expected: &[
                (
                    "ema span=2",
                    "-,-,3ff5555555555555,-,-,-,4015555555555555,-,-,-,4022aa\
                    aaaaaaaaab,-,-,-,402aaaaaaaaaaaab,-,-,-,4031555555555555\
                    ,-",
                ),
                ("rsi period=2", "-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-"),
            ],
        },
        Case {
            name: "specials",
            rows: GRID5,
            x: "0000000000000000,8000000000000000,3ff0000000000000,bff00\
                00000000000,7ff0000000000000,fff0000000000000,-,7fe1ccf3\
                85ebc8a0,ffe1ccf385ebc8a0,0000000000000001,8000000000000\
                001,0000000000000000,8000000000000000,3ff0000000000000,b\
                ff0000000000000,7ff0000000000000,fff0000000000000,-,7fe1\
                ccf385ebc8a0,ffe1ccf385ebc8a0",
            expected: &[
                (
                    "ema span=1",
                    "0000000000000000,0000000000000000,3ff0000000000000,bff00\
                    00000000000,-,-,-,7fe1ccf385ebc8a0,ffe1ccf385ebc8a0,0000\
                    000000000000,8000000000000001,0000000000000000,800000000\
                    0000000,3ff0000000000000,bff0000000000000,-,-,-,7fe1ccf3\
                    85ebc8a0,-",
                ),
                (
                    "rsi period=1",
                    "-,0000000000000000,4059000000000000,0000000000000000,-,-\
                    ,-,-,-,4059000000000000,0000000000000000,405900000000000\
                    0,-,4059000000000000,0000000000000000,-,-,-,-,0000000000\
                    000000",
                ),
            ],
        },
        Case {
            name: "single symbol",
            rows: A6,
            x: "3ff0000000000000,-,8000000000000000,7ff8000000000000,7ff\
                0000000000000,4000000000000000",
            expected: &[
                (
                    "ema span=1",
                    "3ff0000000000000,-,0000000000000000,-,-,4000000000000000",
                ),
                ("rsi period=1", "-,-,-,-,-,-"),
                ("ema span=1000", "-,-,-,-,-,-"),
            ],
        },
        Case {
            name: "uneven panel",
            rows: UNEVEN,
            x: "4008000000000000,3ff0000000000000,4000000000000000,3ff00\
                00000000000,4008000000000000,4000000000000000,4000000000\
                000000",
            expected: &[
                (
                    "ema span=2",
                    "-,3ffaaaaaaaaaaaab,3ffe38e38e38e38e,-,-,4002aaaaaaaaaaab\
                    ,-",
                ),
                (
                    "rsi period=1",
                    "-,0000000000000000,4059000000000000,-,-,0000000000000000\
                    ,-",
                ),
            ],
        },
        Case {
            name: "huge and tiny",
            rows: GRID5,
            x: "7e37e43c8800759c,fe37e43c8800759c,01a56e1fc2f8f359,81a56\
                e1fc2f8f359,3ff0000000000000,7e37e43c8800759c,fe37e43c88\
                00759c,01a56e1fc2f8f359,81a56e1fc2f8f359,3ff000000000000\
                0,7e37e43c8800759c,fe37e43c8800759c,01a56e1fc2f8f359,81a\
                56e1fc2f8f359,3ff0000000000000,7e37e43c8800759c,fe37e43c\
                8800759c,01a56e1fc2f8f359,81a56e1fc2f8f359,3ff0000000000\
                000",
            expected: &[
                (
                    "ema span=3",
                    "-,-,01956e1fc2f8f359,81856e1fc2f8f35a,-,-,fe17e43c880075\
                    9c,fe07e43c8800759c,-,-,7e27e43c8800759c,fe17e43c8800759\
                    c,-,-,3fe0000000000000,7e27e43c8800759c,-,-,fe17e43c8800\
                    759c,fe07e43c8800759c",
                ),
                (
                    "rsi period=2",
                    "-,-,4040aaaaaaaaaaaa,4040aaaaaaaaaaaa,-,-,4040aaaaaaaaaa\
                    aa,404e000000000000,-,-,4059000000000000,403400000000000\
                    0,-,-,4059000000000000,4059000000000000,-,-,405900000000\
                    0000,4059000000000000",
                ),
            ],
        },
    ];
    const GRID5: &[(&str, i64)] = &[
        ("A", 1),
        ("A", 2),
        ("A", 3),
        ("A", 4),
        ("B", 1),
        ("B", 2),
        ("B", 3),
        ("B", 4),
        ("C", 1),
        ("C", 2),
        ("C", 3),
        ("C", 4),
        ("D", 1),
        ("D", 2),
        ("D", 3),
        ("D", 4),
        ("E", 1),
        ("E", 2),
        ("E", 3),
        ("E", 4),
    ];
    const UNEVEN: &[(&str, i64)] = &[
        ("A", 1),
        ("A", 2),
        ("A", 3),
        ("B", 2),
        ("C", 1),
        ("C", 3),
        ("D", 3),
    ];
    const AB8: &[(&str, i64)] = &[
        ("A", 1),
        ("A", 2),
        ("A", 3),
        ("A", 4),
        ("A", 5),
        ("A", 6),
        ("A", 7),
        ("A", 8),
        ("B", 1),
        ("B", 2),
        ("B", 3),
        ("B", 4),
        ("B", 5),
        ("B", 6),
        ("B", 7),
        ("B", 8),
    ];
    const AB12: &[(&str, i64)] = &[
        ("A", 1),
        ("A", 2),
        ("A", 3),
        ("A", 4),
        ("A", 5),
        ("A", 6),
        ("A", 7),
        ("A", 8),
        ("A", 9),
        ("A", 10),
        ("A", 11),
        ("A", 12),
        ("B", 1),
        ("B", 2),
        ("B", 3),
        ("B", 4),
        ("B", 5),
        ("B", 6),
        ("B", 7),
        ("B", 8),
        ("B", 9),
        ("B", 10),
        ("B", 11),
        ("B", 12),
    ];
    const AB20: &[(&str, i64)] = &[
        ("A", 1),
        ("A", 2),
        ("A", 3),
        ("A", 4),
        ("A", 5),
        ("A", 6),
        ("A", 7),
        ("A", 8),
        ("A", 9),
        ("A", 10),
        ("A", 11),
        ("A", 12),
        ("A", 13),
        ("A", 14),
        ("A", 15),
        ("A", 16),
        ("A", 17),
        ("A", 18),
        ("A", 19),
        ("A", 20),
        ("B", 1),
        ("B", 2),
        ("B", 3),
        ("B", 4),
        ("B", 5),
        ("B", 6),
        ("B", 7),
        ("B", 8),
        ("B", 9),
        ("B", 10),
        ("B", 11),
        ("B", 12),
        ("B", 13),
        ("B", 14),
        ("B", 15),
        ("B", 16),
        ("B", 17),
        ("B", 18),
        ("B", 19),
        ("B", 20),
    ];
    const AB30: &[(&str, i64)] = &[
        ("A", 1),
        ("A", 2),
        ("A", 3),
        ("A", 4),
        ("A", 5),
        ("A", 6),
        ("A", 7),
        ("A", 8),
        ("A", 9),
        ("A", 10),
        ("A", 11),
        ("A", 12),
        ("A", 13),
        ("A", 14),
        ("A", 15),
        ("A", 16),
        ("A", 17),
        ("A", 18),
        ("A", 19),
        ("A", 20),
        ("A", 21),
        ("A", 22),
        ("A", 23),
        ("A", 24),
        ("A", 25),
        ("A", 26),
        ("A", 27),
        ("A", 28),
        ("A", 29),
        ("A", 30),
        ("B", 1),
        ("B", 2),
        ("B", 3),
        ("B", 4),
        ("B", 5),
        ("B", 6),
        ("B", 7),
        ("B", 8),
        ("B", 9),
        ("B", 10),
        ("B", 11),
        ("B", 12),
        ("B", 13),
        ("B", 14),
        ("B", 15),
        ("B", 16),
        ("B", 17),
        ("B", 18),
        ("B", 19),
        ("B", 20),
        ("B", 21),
        ("B", 22),
        ("B", 23),
        ("B", 24),
        ("B", 25),
        ("B", 26),
        ("B", 27),
        ("B", 28),
        ("B", 29),
        ("B", 30),
    ];
    const A6: &[(&str, i64)] = &[("A", 1), ("A", 2), ("A", 3), ("A", 4), ("A", 5), ("A", 6)];

    #[test]
    fn ema_gives_main_s_bits() {
        assert_eq!(check_cases(CASES, "ema", run_ts), 11);
    }

    #[test]
    fn ema_matches_main_s_expression_kernel_on_random_panels() {
        for (k, x) in fuzz_panels(150, 474).iter().enumerate() {
            for n in [1usize, 2, 3, 14, 50] {
                let main = map_segments_1(x, "ema", |s| trend::ema(s, n)).unwrap();
                let head = ts_ema(x, n).unwrap();
                assert_eq!(bits(&head), bits(&main), "panel {k} span {n}");
                assert_eq!((head.name(), main.name()), ("ema", "ema"));
            }
        }
    }

    #[test]
    fn ema_refuses_text_as_main_does() {
        let symbol = panel(&[("A", 1), ("A", 2)], &[Some(0), Some(0)])
            .column("symbol")
            .unwrap();
        let main = map_segments_1(&symbol, "ema", |s| trend::ema(s, 2)).unwrap_err();
        assert_eq!(
            ts_ema(&symbol, 2).unwrap_err().to_string(),
            main.to_string()
        );
    }
}
