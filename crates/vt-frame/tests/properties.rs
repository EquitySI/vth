//! Property tests of `Series` (Spec 20, sections 3 and 5): the prefix property (removing later
//! bars never changes an earlier value), two-symbol isolation (adding another symbol never changes
//! the result of a symbol), alignment and the single missing value (no NaN or infinity survives).

// reason: this file is test code; panicking on a broken fixture is the intended failure mode.
#![allow(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::indexing_slicing,
    clippy::panic
)]

use std::collections::BTreeMap;

use polars::prelude::{Column, DataFrame as PlFrame, NamedFrom, Series as PlSeries};
use proptest::prelude::*;
use vt_core::error::VtResult;
use vt_core::panel::datetime_series;
use vt_frame::{DataFrame, Series};

const HOUR: i64 = 3_600_000_000_000;

/// One symbol's closes and the hour of its first bar (a late listing starts later).
#[derive(Debug, Clone)]
struct SymbolBars {
    first_hour: i64,
    closes: Vec<f64>,
}

fn build(symbols: &[(String, SymbolBars)]) -> DataFrame {
    let mut rows: Vec<(String, i64, f64)> = Vec::new();
    for (name, bars) in symbols {
        for (i, close) in bars.closes.iter().enumerate() {
            rows.push((name.clone(), (bars.first_hour + i as i64) * HOUR, *close));
        }
    }
    rows.sort_by(|a, b| a.0.cmp(&b.0).then(a.1.cmp(&b.1)));
    let n = rows.len();
    let close: Vec<f64> = rows.iter().map(|r| r.2).collect();
    let columns: Vec<Column> = vec![
        datetime_series("datetime", rows.iter().map(|r| r.1).collect())
            .unwrap()
            .into(),
        PlSeries::new(
            "symbol".into(),
            rows.iter().map(|r| r.0.as_str()).collect::<Vec<_>>(),
        )
        .into(),
        PlSeries::new("open".into(), close.clone()).into(),
        PlSeries::new(
            "high".into(),
            close.iter().map(|c| c + 1.0).collect::<Vec<_>>(),
        )
        .into(),
        PlSeries::new(
            "low".into(),
            close.iter().map(|c| (c - 1.0).max(0.5)).collect::<Vec<_>>(),
        )
        .into(),
        PlSeries::new("close".into(), close).into(),
        PlSeries::new("volume".into(), vec![1.0; n]).into(),
    ];
    DataFrame::new(PlFrame::new(n, columns).unwrap(), Some("1h")).unwrap()
}

/// `(symbol, hour) -> value` for every row.
fn by_key(df: &DataFrame, series: &Series) -> BTreeMap<(String, i64), Option<f64>> {
    let index = df.parent().index.clone();
    let values = series.f64_values().unwrap();
    (0..values.len())
        .map(|row| {
            (
                (index.symbol_at(row).to_owned(), index.times[row]),
                values[row],
            )
        })
        .collect()
}

type Op = fn(&Series) -> VtResult<Series>;

/// Close with some nulls: values below 20 are blanked, so windows see missing data.
fn holey(close: &Series) -> VtResult<Series> {
    let cond = close.gt(20.0)?;
    close.where_(&cond, None)
}

fn ops() -> Vec<(&'static str, Op)> {
    vec![
        ("shift1", |s| s.shift(1)),
        ("shift3", |s| s.shift(3)),
        ("diff1", |s| s.diff(1)),
        ("diff2", |s| s.diff(2)),
        ("pct_change", |s| s.pct_change(1)),
        ("ffill", |s| holey(s)?.ffill(None)),
        ("ffill_limit", |s| holey(s)?.ffill(Some(2))),
        ("cumsum", |s| holey(s)?.cumsum()),
        ("cummax", |s| s.cummax()),
        ("rolling_mean", |s| s.rolling(3, None)?.mean()),
        ("rolling_mean_holey", |s| {
            holey(s)?.rolling(3, Some(2))?.mean()
        }),
        ("rolling_std", |s| s.rolling(4, None)?.std(1)),
        ("rolling_median", |s| s.rolling(5, None)?.median()),
        ("rolling_rank", |s| s.rolling(4, None)?.rank(true)),
        ("rolling_zscore", |s| s.rolling(4, None)?.zscore(1)),
        ("rolling_skew", |s| s.rolling(5, None)?.skew()),
        ("rolling_kurt", |s| s.rolling(6, None)?.kurt()),
        ("rolling_quantile", |s| s.rolling(4, None)?.quantile(0.25)),
        ("rolling_count", |s| holey(s)?.rolling(3, None)?.count()),
        ("ewm_mean", |s| {
            s.ewm(Some(5.0), None, None, false, None)?.mean()
        }),
        ("ewm_mean_adjust", |s| {
            s.ewm(None, Some(3.0), None, true, Some(2))?.mean()
        }),
        ("ewm_std", |s| {
            s.ewm(None, None, Some(0.3), true, None)?.std()
        }),
    ]
}

fn symbol_strategy() -> impl Strategy<Value = SymbolBars> {
    (0i64..4, prop::collection::vec(1.0f64..100.0, 8..24)).prop_map(|(first_hour, closes)| {
        SymbolBars {
            first_hour: first_hour + 1,
            closes,
        }
    })
}

fn panel_strategy() -> impl Strategy<Value = Vec<(String, SymbolBars)>> {
    prop::collection::vec(symbol_strategy(), 1..4).prop_map(|bars| {
        bars.into_iter()
            .enumerate()
            .map(|(i, b)| (format!("S{i}"), b))
            .collect()
    })
}

proptest! {
    #[test]
    fn prefix_property_removing_later_bars_never_changes_earlier_values(
        symbols in panel_strategy(),
        cut in 4i64..20,
    ) {
        let full = build(&symbols);
        let Ok(prefix) = full.restrict_time(None, Some(cut * HOUR)) else { return Ok(()) };
        for (name, op) in ops() {
            let on_full = by_key(&full, &op(&full.column("close").unwrap()).unwrap());
            let on_prefix = by_key(&prefix, &op(&prefix.column("close").unwrap()).unwrap());
            for (key, value) in &on_prefix {
                prop_assert_eq!(value, &on_full[key], "{} at {:?}", name, key);
            }
        }
    }

    #[test]
    fn two_symbol_isolation_adding_a_symbol_never_changes_another(
        symbols in panel_strategy(),
        extra in symbol_strategy(),
    ) {
        let mut with_extra = symbols.clone();
        with_extra.push(("Z".to_owned(), extra));
        let alone = build(&symbols);
        let together = build(&with_extra);
        for (name, op) in ops() {
            let a = by_key(&alone, &op(&alone.column("close").unwrap()).unwrap());
            let t = by_key(&together, &op(&together.column("close").unwrap()).unwrap());
            for (key, value) in &a {
                prop_assert_eq!(value, &t[key], "{} at {:?}", name, key);
            }
        }
    }

    #[test]
    fn every_operation_keeps_alignment_and_never_leaves_nan_or_infinity(
        symbols in panel_strategy(),
    ) {
        let df = build(&symbols);
        let close = df.column("close").unwrap();
        let zero = close.sub(&close).unwrap();
        let mut results: Vec<Series> = ops().iter().map(|(_, op)| op(&close).unwrap()).collect();
        results.push(close.div(&zero).unwrap());
        results.push(zero.div(&zero).unwrap());
        results.push(close.pow(400.0).unwrap());
        results.push(close.sub(50.0).unwrap().log().unwrap());
        results.push(close.sub(50.0).unwrap().sqrt().unwrap());
        results.push(close.exp().unwrap().exp().unwrap());
        for series in results {
            prop_assert_eq!(series.len(), df.n_rows());
            prop_assert!(series.same_parent(&close));
            for value in series.f64_values().unwrap().into_iter().flatten() {
                prop_assert!(value.is_finite());
            }
        }
    }

    #[test]
    fn rolling_values_depend_only_on_their_window(
        closes in prop::collection::vec(1.0f64..100.0, 10..30),
        window in 2usize..6,
    ) {
        // the rolling mean at bar t equals the mean of the last `window` closes, whatever came before
        let df = build(&[("S0".to_owned(), SymbolBars { first_hour: 1, closes: closes.clone() })]);
        let mean = df.column("close").unwrap().rolling(window, None).unwrap().mean().unwrap();
        let values = mean.f64_values().unwrap();
        for t in 0..closes.len() {
            if t + 1 < window {
                prop_assert_eq!(values[t], None);
            } else {
                let slice = &closes[t + 1 - window..=t];
                let expected = slice.iter().fold(0.0, |a, x| a + x) / window as f64;
                // Polars' rolling mean slides (adds the new bar, subtracts the old one), so it
                // may differ from a fresh sum by floating-point rounding; it is still
                // deterministic run to run.
                let got = values[t].unwrap();
                prop_assert!((got - expected).abs() <= 1e-12 * expected.abs().max(1.0));
            }
        }
    }

    #[test]
    fn shift_then_forward_shift_restores_interior_values(
        closes in prop::collection::vec(1.0f64..100.0, 6..20),
        k in 1i64..4,
    ) {
        let df = build(&[("S0".to_owned(), SymbolBars { first_hour: 1, closes: closes.clone() })]);
        let close = df.column("close").unwrap();
        let _guard = vt_frame::causality::TargetGuard::enter().unwrap();
        let round_trip = close.shift(k).unwrap().shift(-k).unwrap().f64_values().unwrap();
        for (t, value) in round_trip.iter().enumerate() {
            if t + (k as usize) < closes.len() {
                prop_assert_eq!(*value, Some(closes[t]));
            } else {
                prop_assert_eq!(*value, None);
            }
        }
    }
}
