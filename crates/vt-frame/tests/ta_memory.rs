//! Spec 05, section 9, rule 6: the declared `memory` class matches behaviour. An operator
//! declared `finite` with window `N` reads only the last `N` bars, so on the last `2N` bars of
//! each symbol it gives the same last `N` outputs as on the full history.
//!
//! `N` is the number of bars one output reads with the parameters below: the window, plus one
//! for an operator that also reads the previous bar, plus the length of a second smoothing.

// reason: this file is test code; panicking on a broken fixture is the intended failure mode.
#![allow(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::indexing_slicing,
    clippy::panic
)]

use std::collections::BTreeSet;

use polars::prelude::{Column, DataFrame as PlFrame, NamedFrom, Series as PlSeries};
use vt_core::panel::datetime_series;
use vt_frame::ta::dispatch::{self, Value};
use vt_frame::ta::registry::OPERATORS;
use vt_frame::ta::Memory;
use vt_frame::{DataFrame, Series, Values};

const HOUR: i64 = 3_600_000_000_000;
/// The last bar of every symbol, so the tails of all symbols share their datetimes.
const LAST_HOUR: i64 = 1_000;

struct Lcg(u64);
impl Lcg {
    fn next(&mut self) -> f64 {
        self.0 = self
            .0
            .wrapping_mul(6364136223846793005)
            .wrapping_add(1442695040888963407);
        ((self.0 >> 11) as f64) / ((1u64 << 53) as f64)
    }
}

/// OHLCV bars of one symbol plus a benchmark close: a seeded random walk.
fn bars(seed: u64, n: usize) -> Vec<[f64; 6]> {
    let mut r = Lcg(seed);
    let (mut p, mut b) = (100.0, 50.0);
    (0..n)
        .map(|_| {
            let o = p;
            p += (r.next() - 0.5) * 2.0;
            b += (r.next() - 0.5) * 1.0;
            let h = o.max(p) + r.next();
            let l = o.min(p) - r.next();
            [o, h, l, p, 1000.0 + r.next() * 500.0, b]
        })
        .collect()
}

/// Three symbols of different lengths that all end at `LAST_HOUR`.
fn symbols() -> Vec<(&'static str, Vec<[f64; 6]>)> {
    vec![
        ("A", bars(1, 400)),
        ("B", bars(2, 330)),
        ("C", bars(3, 370)),
    ]
}

/// A panel of the last `keep` bars of every symbol (all of them when `keep` is `None`).
fn panel(keep: Option<usize>) -> DataFrame {
    let mut rows: Vec<(&str, i64, [f64; 6])> = Vec::new();
    for (name, data) in symbols() {
        let n = data.len();
        let from = keep.map_or(0, |k| n.saturating_sub(k));
        for (i, b) in data.iter().enumerate().skip(from) {
            rows.push((name, (LAST_HOUR - (n - 1 - i) as i64) * HOUR, *b));
        }
    }
    let n = rows.len();
    let col = |k: usize| rows.iter().map(|r| r.2[k]).collect::<Vec<_>>();
    let columns: Vec<Column> = vec![
        datetime_series("datetime", rows.iter().map(|r| r.1).collect())
            .unwrap()
            .into(),
        PlSeries::new(
            "symbol".into(),
            rows.iter().map(|r| r.0).collect::<Vec<_>>(),
        )
        .into(),
        PlSeries::new("open".into(), col(0)).into(),
        PlSeries::new("high".into(), col(1)).into(),
        PlSeries::new("low".into(), col(2)).into(),
        PlSeries::new("close".into(), col(3)).into(),
        PlSeries::new("volume".into(), col(4)).into(),
        PlSeries::new("bench".into(), col(5)).into(),
        PlSeries::new(
            "sector".into(),
            rows.iter()
                .map(|r| if r.0 == "B" { "y" } else { "x" })
                .collect::<Vec<_>>(),
        )
        .into(),
    ];
    DataFrame::new(PlFrame::new(n, columns).unwrap(), Some("1h")).unwrap()
}

/// The panel Series an operator input name stands for.
fn input(df: &DataFrame, name: &str) -> Series {
    let column = |c: &str| df.column(c).unwrap();
    match name {
        "open" | "high" | "low" | "close" | "volume" => column(name),
        "x" | "s" | "a" | "df_or_dt" => column("close"),
        "y" | "benchmark" => column("bench"),
        "b" => column("open"),
        "group" => column("sector"),
        "cond" => column("close").gt(&column("open")).unwrap(),
        other => panic!("no fixture Series for the input '{other}'"),
    }
}

/// One finite operator: its parameters and the bars `N` one output reads.
struct Finite {
    name: &'static str,
    params: Vec<(&'static str, Value)>,
    window: usize,
}

fn finite(name: &'static str, window: usize) -> Finite {
    Finite {
        name,
        params: Vec::new(),
        window,
    }
}

fn with(name: &'static str, params: Vec<(&'static str, Value)>, window: usize) -> Finite {
    Finite {
        name,
        params,
        window,
    }
}

/// Every operator declared `finite`, with its default parameters unless stated.
fn finite_operators() -> Vec<Finite> {
    let year = || ("periods_per_year", Value::Int(8760));
    let mut v = vec![
        // Candles: the lookback of the pattern's shifted body and range averages.
        finite("cdl_3blackcrows", 14),
        finite("cdl_3whitesoldiers", 13),
        finite("cdl_darkcloudcover", 12),
        finite("cdl_doji", 11),
        finite("cdl_engulfing", 2),
        finite("cdl_eveningstar", 13),
        finite("cdl_hammer", 12),
        finite("cdl_hangingman", 12),
        finite("cdl_harami", 12),
        finite("cdl_invertedhammer", 12),
        finite("cdl_marubozu", 11),
        finite("cdl_morningstar", 13),
        finite("cdl_piercing", 12),
        finite("cdl_shootingstar", 12),
        // Cross-sectional and utility operators read one bar.
        with("cs_top_n", vec![("n", Value::Int(1))], 1),
        with("ref", vec![("symbol", Value::Text("A".into()))], 1),
        finite("if_else", 1),
        finite("session_start", 2),
        // Transforms.
        finite("tf_average_price", 1),
        finite("tf_clip", 1),
        finite("tf_diff", 2),
        finite("tf_log", 1),
        finite("tf_log_returns", 2),
        finite("tf_median_price", 1),
        finite("tf_pct_change", 2),
        finite("tf_returns", 2),
        finite("tf_typical_price", 1),
        finite("tf_weighted_close", 1),
        // Time-series operators with their default windows.
        finite("ts_addv", 20),
        finite("ts_alma", 9),
        finite("ts_amihud", 21),
        finite("ts_argmax", 20),
        finite("ts_argmin", 20),
        finite("ts_aroon", 26),
        finite("ts_aroon_osc", 26),
        finite("ts_awesome_osc", 34),
        finite("ts_beta", 60),
        finite("ts_bollinger", 20),
        finite("ts_bop", 1),
        finite("ts_cci", 20),
        finite("ts_choppiness", 15),
        finite("ts_cmf", 20),
        finite("ts_corr", 20),
        finite("ts_cov", 20),
        finite("ts_decay_linear", 10),
        finite("ts_delay", 2),
        finite("ts_delta", 2),
        finite("ts_donchian", 20),
        finite("ts_eom", 15),
        with("ts_garman_klass", vec![year()], 20),
        // wma(2 wma(x, 10) - wma(x, 20), 4): 20 + 4 - 1 bars.
        finite("ts_hma", 23),
        finite("ts_ichimoku", 52),
        finite("ts_kurtosis", 30),
        finite("ts_linear_regression", 14),
        finite("ts_mad", 20),
        finite("ts_max", 20),
        finite("ts_median", 20),
        finite("ts_mfi", 15),
        finite("ts_min", 20),
        finite("ts_mom", 11),
        with("ts_parkinson", vec![year()], 20),
        finite("ts_quantile", 20),
        finite("ts_rank", 20),
        with("ts_realized_vol", vec![year()], 20),
        finite("ts_roc", 11),
        with("ts_rogers_satchell", vec![year()], 20),
        finite("ts_sem", 20),
        with("ts_sharpe", vec![year()], 60),
        finite("ts_skew", 30),
        finite("ts_sma", 20),
        with("ts_sortino", vec![year()], 60),
        finite("ts_spearman", 20),
        finite("ts_std", 20),
        // %K over 14 bars, smoothed over 3, then %D over 3: 14 + 3 + 3 - 2 bars.
        finite("ts_stoch", 18),
        finite("ts_stoch_fast", 16),
        finite("ts_sum", 20),
        finite("ts_trange", 2),
        finite("ts_trima", 20),
        finite("ts_tsf", 14),
        finite("ts_ulcer_index", 14),
        finite("ts_ultimate_osc", 29),
        finite("ts_var", 20),
        finite("ts_volume_osc", 28),
        finite("ts_vortex", 15),
        finite("ts_vwap", 20),
        finite("ts_vwma", 20),
        finite("ts_willr", 14),
        finite("ts_winsorize", 20),
        finite("ts_wma", 20),
        with("ts_yang_zhang", vec![year()], 21),
        finite("ts_zscore", 20),
    ];
    for name in [
        "cs_count",
        "cs_demean",
        "cs_max",
        "cs_mean",
        "cs_min",
        "cs_neutralize",
        "cs_quantile",
        "cs_rank",
        "cs_scale",
        "cs_std",
        "cs_sum",
        "cs_top_bottom",
        "cs_weight_cap",
        "cs_winsorize",
        "cs_zscore",
    ] {
        v.push(finite(name, 1));
    }
    v
}

fn run(op: &Finite, df: &DataFrame) -> Vec<Values> {
    let spec = dispatch::spec(op.name).unwrap_or_else(|| panic!("{}: no spec", op.name));
    let inputs: Vec<Series> = spec.inputs.iter().map(|name| input(df, name)).collect();
    let refs: Vec<&Series> = inputs.iter().collect();
    let params = op
        .params
        .iter()
        .map(|(k, v)| ((*k).to_owned(), v.clone()))
        .collect();
    dispatch::call(op.name, &refs, params)
        .unwrap_or_else(|e| panic!("{} failed: {e}", op.name))
        .iter()
        .map(|s| s.values().unwrap())
        .collect()
}

/// Whether row `i` of `a` equals row `j` of `b`; numbers within `1e-9` relative, because a
/// sliding sum differs from a fresh sum by rounding (Spec 05, section 7.1).
fn same(a: &Values, i: usize, b: &Values, j: usize) -> bool {
    match (a, b) {
        (Values::F64(x), Values::F64(y)) => match (x[i], y[j]) {
            (None, None) => true,
            (Some(x), Some(y)) => (x - y).abs() <= 1e-9 * x.abs().max(1.0),
            _ => false,
        },
        (Values::I64(x), Values::I64(y)) => x[i] == y[j],
        (Values::Bool(x), Values::Bool(y)) => x[i] == y[j],
        (Values::Str(x), Values::Str(y)) => x[i] == y[j],
        (Values::Datetime(x), Values::Datetime(y)) => x[i] == y[j],
        _ => false,
    }
}

fn show(v: &Values, i: usize) -> String {
    match v {
        Values::F64(x) => format!("{:?}", x[i]),
        Values::I64(x) => format!("{:?}", x[i]),
        Values::Bool(x) => format!("{:?}", x[i]),
        Values::Str(x) => format!("{:?}", x[i]),
        Values::Datetime(x) => format!("{:?}", x[i]),
    }
}

/// The first of the last `window` bars of a symbol where the tail differs from the full run.
fn first_difference(op: &Finite, full: &[Values], tail: &[Values]) -> Option<String> {
    let keep = 2 * op.window;
    let (mut full_start, mut tail_start) = (0, 0);
    for (symbol, data) in symbols() {
        let n = data.len();
        let kept = keep.min(n);
        for k in kept - op.window..kept {
            let (i, j) = (full_start + n - kept + k, tail_start + k);
            for (o, (a, b)) in full.iter().zip(tail).enumerate() {
                if !same(a, i, b, j) {
                    return Some(format!(
                        "{} (window {}): output {o} of {symbol} at bar {} from the end is {} on \
                         the full history but {} on the last {keep} bars",
                        op.name,
                        op.window,
                        kept - k,
                        show(a, i),
                        show(b, j)
                    ));
                }
            }
        }
        full_start += n;
        tail_start += kept;
    }
    None
}

#[test]
fn the_table_lists_exactly_the_operators_declared_finite() {
    let declared: BTreeSet<&str> = OPERATORS
        .iter()
        .filter(|o| o.memory == Memory::Finite)
        .map(|o| o.name)
        .collect();
    let listed: BTreeSet<&str> = finite_operators().iter().map(|o| o.name).collect();
    assert_eq!(declared, listed);
}

#[test]
fn a_finite_operator_gives_the_same_last_window_on_a_short_history() {
    let full = panel(None);
    let mut failures = Vec::new();
    for op in finite_operators() {
        let tail = panel(Some(2 * op.window));
        if let Some(failure) = first_difference(&op, &run(&op, &full), &run(&op, &tail)) {
            failures.push(failure);
        }
    }
    assert!(failures.is_empty(), "\n{}", failures.join("\n"));
}

#[test]
fn a_decaying_operator_reads_more_than_its_window() {
    // The check is not vacuous: an EMA over 20 bars differs on the last 20 of 40 bars.
    let op = finite("ts_ema", 20);
    let full = run(&op, &panel(None));
    let tail = run(&op, &panel(Some(2 * op.window)));
    assert!(first_difference(&op, &full, &tail).is_some());
}
