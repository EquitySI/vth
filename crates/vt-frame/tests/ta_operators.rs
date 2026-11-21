//! Spec 05, section 9: the generic test rules every `ta` operator must pass, run over the whole
//! catalog: panel isolation, the prefix property, null handling and the single missing value.
//! Hand-computed cases for the key operators follow at the end of the file.

// reason: this file is test code; panicking on a broken fixture is the intended failure mode.
#![allow(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::indexing_slicing,
    clippy::panic
)]

use std::collections::BTreeMap;

use polars::prelude::{Column, DataFrame as PlFrame, NamedFrom, Series as PlSeries};
use vt_core::error::VtResult;
use vt_core::panel::datetime_series;
use vt_frame::ta::*;
use vt_frame::{DataFrame, Series};

const HOUR: i64 = 3_600_000_000_000;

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

/// OHLCV bars of one symbol: a seeded random walk.
fn bars(seed: u64, n: usize) -> Vec<[f64; 5]> {
    let mut r = Lcg(seed);
    let mut p = 100.0;
    (0..n)
        .map(|_| {
            let o = p;
            p += (r.next() - 0.5) * 2.0;
            let h = o.max(p) + r.next();
            let l = o.min(p) - r.next();
            [o, h, l, p, 1000.0 + r.next() * 500.0]
        })
        .collect()
}

/// A panel of symbols `(name, first_hour, bars)`.
fn panel(symbols: &[(&str, i64, Vec<[f64; 5]>)]) -> DataFrame {
    let mut rows: Vec<(String, i64, [f64; 5])> = Vec::new();
    for (name, first, data) in symbols {
        for (i, b) in data.iter().enumerate() {
            rows.push((name.to_string(), (first + i as i64) * HOUR, *b));
        }
    }
    rows.sort_by(|a, b| a.0.cmp(&b.0).then(a.1.cmp(&b.1)));
    let n = rows.len();
    let col = |k: usize| rows.iter().map(|r| r.2[k]).collect::<Vec<_>>();
    let columns: Vec<Column> = vec![
        datetime_series("datetime", rows.iter().map(|r| r.1).collect())
            .unwrap()
            .into(),
        PlSeries::new(
            "symbol".into(),
            rows.iter().map(|r| r.0.as_str()).collect::<Vec<_>>(),
        )
        .into(),
        PlSeries::new("open".into(), col(0)).into(),
        PlSeries::new("high".into(), col(1)).into(),
        PlSeries::new("low".into(), col(2)).into(),
        PlSeries::new("close".into(), col(3)).into(),
        PlSeries::new("volume".into(), col(4)).into(),
        PlSeries::new(
            "sector".into(),
            rows.iter()
                .map(|r| if r.0 == "A" { "x" } else { "y" })
                .collect::<Vec<_>>(),
        )
        .into(),
    ];
    DataFrame::new(PlFrame::new(n, columns).unwrap(), Some("1h")).unwrap()
}

struct In {
    o: Series,
    h: Series,
    l: Series,
    c: Series,
    v: Series,
    sector: Series,
}

impl In {
    fn of(df: &DataFrame) -> In {
        In {
            o: df.column("open").unwrap(),
            h: df.column("high").unwrap(),
            l: df.column("low").unwrap(),
            c: df.column("close").unwrap(),
            v: df.column("volume").unwrap(),
            sector: df.column("sector").unwrap(),
        }
    }
}

type Op = Box<dyn Fn(&In) -> VtResult<Vec<Series>>>;
type Case = (&'static str, Op);

fn one(f: impl Fn(&In) -> VtResult<Series> + 'static) -> Op {
    Box::new(move |i| Ok(vec![f(i)?]))
}

/// Every per-symbol (`ts_`, `tf_`, `cdl_`) operator of the catalog with typical parameters.
fn ts_catalog() -> Vec<Case> {
    let mut v: Vec<Case> = Vec::new();
    macro_rules! add1 {
        ($name:literal, |$i:ident| $e:expr) => {
            v.push(($name, one(move |$i| $e)));
        };
    }
    macro_rules! addn {
        ($name:literal, |$i:ident| $e:expr) => {
            v.push(($name, Box::new(move |$i: &In| Ok($e))));
        };
    }
    add1!("ts_sma", |i| ts_sma(&i.c, 5));
    add1!("ts_ema", |i| ts_ema(&i.c, 5));
    add1!("ts_wma", |i| ts_wma(&i.c, 5));
    add1!("ts_dema", |i| ts_dema(&i.c, 4));
    add1!("ts_tema", |i| ts_tema(&i.c, 4));
    add1!("ts_trima", |i| ts_trima(&i.c, 6));
    add1!("ts_hma", |i| ts_hma(&i.c, 9));
    add1!("ts_zlema", |i| ts_zlema(&i.c, 6));
    add1!("ts_t3", |i| ts_t3(&i.c, 3, 0.7));
    add1!("ts_alma", |i| ts_alma(&i.c, 9, 0.85, 6.0));
    add1!("ts_kama", |i| ts_kama(&i.c, 10, 2, 30));
    addn!("ts_bollinger", |i| {
        let (a, b, c, d, e) = ts_bollinger(&i.c, 5, 2.0, 0)?;
        vec![a, b, c, d, e]
    });
    addn!("ts_donchian", |i| {
        let (a, b, c) = ts_donchian(&i.h, &i.l, 5)?;
        vec![a, b, c]
    });
    addn!("ts_keltner", |i| {
        let (a, b, c) = ts_keltner(&i.h, &i.l, &i.c, 5, 4, 2.0)?;
        vec![a, b, c]
    });
    addn!("ts_supertrend", |i| {
        let (a, b) = ts_supertrend(&i.h, &i.l, &i.c, 7, 3.0)?;
        vec![a, b]
    });
    add1!("ts_psar", |i| ts_psar(&i.h, &i.l, 0.02, 0.2));
    addn!("ts_ichimoku", |i| {
        let (a, b, c, d) = ts_ichimoku(&i.h, &i.l, 3, 5, 8)?;
        vec![a, b, c, d]
    });
    addn!("ts_atr_bands", |i| {
        let (a, b, c) = ts_atr_bands(&i.h, &i.l, &i.c, 5, 2.0)?;
        vec![a, b, c]
    });
    addn!("ts_chande_kroll_stop", |i| {
        let (a, b) = ts_chande_kroll_stop(&i.h, &i.l, &i.c, 5, 1.0, 3)?;
        vec![a, b]
    });
    add1!("ts_rsi", |i| ts_rsi(&i.c, 5));
    addn!("ts_macd", |i| {
        let (a, b, c) = ts_macd(&i.c, 3, 6, 3)?;
        vec![a, b, c]
    });
    add1!("ts_roc", |i| ts_roc(&i.c, 3));
    add1!("ts_mom", |i| ts_mom(&i.c, 3));
    addn!("ts_stoch", |i| {
        let (a, b) = ts_stoch(&i.h, &i.l, &i.c, 5, 3, 3)?;
        vec![a, b]
    });
    add1!("ts_willr", |i| ts_willr(&i.h, &i.l, &i.c, 5));
    add1!("ts_cci", |i| ts_cci(&i.h, &i.l, &i.c, 5));
    add1!("ts_adx", |i| ts_adx(&i.h, &i.l, &i.c, 5));
    add1!("ts_plus_di", |i| ts_plus_di(&i.h, &i.l, &i.c, 5));
    add1!("ts_minus_di", |i| ts_minus_di(&i.h, &i.l, &i.c, 5));
    add1!("ts_dx", |i| ts_dx(&i.h, &i.l, &i.c, 5));
    add1!("ts_adxr", |i| ts_adxr(&i.h, &i.l, &i.c, 5));
    add1!("ts_plus_dm", |i| ts_plus_dm(&i.h, &i.l, 5));
    add1!("ts_minus_dm", |i| ts_minus_dm(&i.h, &i.l, 5));
    addn!("ts_aroon", |i| {
        let (a, b) = ts_aroon(&i.h, &i.l, 5)?;
        vec![a, b]
    });
    add1!("ts_aroon_osc", |i| ts_aroon_osc(&i.h, &i.l, 5));
    addn!("ts_stoch_fast", |i| {
        let (a, b) = ts_stoch_fast(&i.h, &i.l, &i.c, 5, 3)?;
        vec![a, b]
    });
    addn!("ts_stoch_rsi", |i| {
        let (a, b) = ts_stoch_rsi(&i.c, 5, 5, 3)?;
        vec![a, b]
    });
    add1!("ts_ppo", |i| ts_ppo(&i.c, 3, 6));
    add1!("ts_apo", |i| ts_apo(&i.c, 3, 6));
    add1!("ts_trix", |i| ts_trix(&i.c, 3));
    add1!("ts_cmo", |i| ts_cmo(&i.c, 5));
    add1!("ts_tsi", |i| ts_tsi(&i.c, 6, 3));
    add1!("ts_ultimate_osc", |i| ts_ultimate_osc(
        &i.h, &i.l, &i.c, 3, 5, 8
    ));
    add1!("ts_awesome_osc", |i| ts_awesome_osc(&i.h, &i.l, 3, 6));
    addn!("ts_vortex", |i| {
        let (a, b) = ts_vortex(&i.h, &i.l, &i.c, 5)?;
        vec![a, b]
    });
    add1!("ts_choppiness", |i| ts_choppiness(&i.h, &i.l, &i.c, 5));
    addn!("ts_elder_ray", |i| {
        let (a, b) = ts_elder_ray(&i.h, &i.l, &i.c, 5)?;
        vec![a, b]
    });
    add1!("ts_bop", |i| ts_bop(&i.o, &i.h, &i.l, &i.c));
    add1!("ts_coppock", |i| ts_coppock(&i.c, 4, 5, 3));
    addn!("ts_squeeze", |i| {
        let (a, b) = ts_squeeze(&i.h, &i.l, &i.c, 5, 2.0, 5, 1.5)?;
        vec![a, b]
    });
    add1!("ts_trange", |i| ts_trange(&i.h, &i.l, &i.c));
    add1!("ts_atr", |i| ts_atr(&i.h, &i.l, &i.c, 5));
    add1!("ts_natr", |i| ts_natr(&i.h, &i.l, &i.c, 5));
    add1!("ts_realized_vol", |i| ts_realized_vol(&i.c, 5, 365.0));
    add1!("ts_parkinson", |i| ts_parkinson(&i.h, &i.l, 5, 365.0));
    add1!("ts_garman_klass", |i| ts_garman_klass(
        &i.o, &i.h, &i.l, &i.c, 5, 365.0
    ));
    add1!("ts_rogers_satchell", |i| ts_rogers_satchell(
        &i.o, &i.h, &i.l, &i.c, 5, 365.0
    ));
    add1!("ts_yang_zhang", |i| ts_yang_zhang(
        &i.o, &i.h, &i.l, &i.c, 5, 365.0
    ));
    add1!("ts_chaikin_vol", |i| ts_chaikin_vol(&i.h, &i.l, 4, 3));
    add1!("ts_ulcer_index", |i| ts_ulcer_index(&i.c, 5));
    add1!("ts_mass_index", |i| ts_mass_index(&i.h, &i.l, 3, 5));
    add1!("ts_obv", |i| ts_obv(&i.c, &i.v));
    add1!("ts_vwma", |i| ts_vwma(&i.c, &i.v, 5));
    add1!("ts_mfi", |i| ts_mfi(&i.h, &i.l, &i.c, &i.v, 5));
    add1!("ts_cmf", |i| ts_cmf(&i.h, &i.l, &i.c, &i.v, 5));
    add1!("ts_addv", |i| ts_addv(&i.c, &i.v, 5));
    add1!("ts_amihud", |i| ts_amihud(&i.c, &i.v, 5));
    add1!("ts_ad", |i| ts_ad(&i.h, &i.l, &i.c, &i.v));
    add1!("ts_adosc", |i| ts_adosc(&i.h, &i.l, &i.c, &i.v, 3, 6));
    add1!("ts_pvt", |i| ts_pvt(&i.c, &i.v));
    add1!("ts_force_index", |i| ts_force_index(&i.c, &i.v, 4));
    add1!("ts_volume_osc", |i| ts_volume_osc(&i.v, 3, 6));
    add1!("ts_eom", |i| ts_eom(&i.h, &i.l, &i.v, 5, 10_000.0));
    add1!("ts_vwap", |i| ts_vwap(&i.h, &i.l, &i.c, &i.v, 5));
    add1!("ts_sum", |i| ts_sum(&i.c, 5));
    add1!("ts_std", |i| ts_std(&i.c, 5, 1));
    add1!("ts_var", |i| ts_var(&i.c, 5, 1));
    add1!("ts_min", |i| ts_min(&i.c, 5));
    add1!("ts_max", |i| ts_max(&i.c, 5));
    add1!("ts_median", |i| ts_median(&i.c, 5));
    add1!("ts_argmax", |i| ts_argmax(&i.c, 5));
    add1!("ts_argmin", |i| ts_argmin(&i.c, 5));
    add1!("ts_quantile", |i| ts_quantile(&i.c, 5, 0.3));
    add1!("ts_rank", |i| ts_rank(&i.c, 5));
    add1!("ts_zscore", |i| ts_zscore(&i.c, 5, 1));
    add1!("ts_skew", |i| ts_skew(&i.c, 6));
    add1!("ts_kurtosis", |i| ts_kurtosis(&i.c, 6));
    add1!("ts_corr", |i| ts_corr(&i.c, &i.v, 5));
    add1!("ts_cov", |i| ts_cov(&i.c, &i.v, 5, 1));
    add1!("ts_beta", |i| ts_beta(&i.c, &i.v, 5));
    add1!("ts_decay_linear", |i| ts_decay_linear(&i.c, 5));
    add1!("ts_delay", |i| ts_delay(&i.c, 2));
    add1!("ts_delta", |i| ts_delta(&i.c, 2));
    add1!("ts_spearman", |i| ts_spearman(&i.c, &i.v, 5));
    add1!("ts_mad", |i| ts_mad(&i.c, 5));
    add1!("ts_sem", |i| ts_sem(&i.c, 5, 1));
    add1!("ts_winsorize", |i| ts_winsorize(&i.c, 5, 0.1, 0.9));
    addn!("ts_linear_regression", |i| {
        let (a, b, c) = ts_linear_regression(&i.c, 5)?;
        vec![a, b, c]
    });
    add1!("ts_tsf", |i| ts_tsf(&i.c, 5));
    add1!("ts_sharpe", |i| ts_sharpe(&i.c, 5, 365.0, 0.0));
    add1!("ts_sortino", |i| ts_sortino(&i.c, 5, 365.0, 0.0));
    add1!("tf_returns", |i| tf_returns(&i.c, 2));
    add1!("tf_log_returns", |i| tf_log_returns(&i.c, 2));
    add1!("tf_typical_price", |i| tf_typical_price(&i.h, &i.l, &i.c));
    add1!("tf_median_price", |i| tf_median_price(&i.h, &i.l));
    add1!("tf_weighted_close", |i| tf_weighted_close(&i.h, &i.l, &i.c));
    add1!("tf_average_price", |i| tf_average_price(
        &i.o, &i.h, &i.l, &i.c
    ));
    addn!("tf_heikin_ashi", |i| {
        let (a, b, c, d) = tf_heikin_ashi(&i.o, &i.h, &i.l, &i.c)?;
        vec![a, b, c, d]
    });
    add1!("cdl_doji", |i| cdl_doji(&i.o, &i.h, &i.l, &i.c));
    add1!("cdl_hammer", |i| cdl_hammer(&i.o, &i.h, &i.l, &i.c));
    add1!("cdl_hangingman", |i| cdl_hangingman(&i.o, &i.h, &i.l, &i.c));
    add1!("cdl_shootingstar", |i| cdl_shootingstar(
        &i.o, &i.h, &i.l, &i.c
    ));
    add1!("cdl_invertedhammer", |i| cdl_invertedhammer(
        &i.o, &i.h, &i.l, &i.c
    ));
    add1!("cdl_engulfing", |i| cdl_engulfing(&i.o, &i.h, &i.l, &i.c));
    add1!("cdl_harami", |i| cdl_harami(&i.o, &i.h, &i.l, &i.c));
    add1!("cdl_morningstar", |i| cdl_morningstar(
        &i.o, &i.h, &i.l, &i.c
    ));
    add1!("cdl_eveningstar", |i| cdl_eveningstar(
        &i.o, &i.h, &i.l, &i.c
    ));
    add1!("cdl_piercing", |i| cdl_piercing(&i.o, &i.h, &i.l, &i.c));
    add1!("cdl_darkcloudcover", |i| cdl_darkcloudcover(
        &i.o, &i.h, &i.l, &i.c
    ));
    add1!("cdl_marubozu", |i| cdl_marubozu(&i.o, &i.h, &i.l, &i.c));
    add1!("cdl_3whitesoldiers", |i| cdl_3whitesoldiers(
        &i.o, &i.h, &i.l, &i.c
    ));
    add1!("cdl_3blackcrows", |i| cdl_3blackcrows(
        &i.o, &i.h, &i.l, &i.c
    ));
    v
}

type Rows = BTreeMap<(String, i64), Vec<Option<f64>>>;

/// `(symbol, hour) -> one value per output` for every row.
fn rows_of(df: &DataFrame, outputs: &[Series]) -> Rows {
    let index = df.parent().index.clone();
    let columns: Vec<Vec<Option<f64>>> = outputs.iter().map(|s| s.f64_values().unwrap()).collect();
    let mut out: Rows = BTreeMap::new();
    for row in 0..df.n_rows() {
        out.insert(
            (index.symbol_at(row).to_owned(), index.times[row]),
            columns.iter().map(|c| c[row]).collect(),
        );
    }
    out
}

fn same(a: &[Option<f64>], b: &[Option<f64>]) -> bool {
    a.iter().zip(b).all(|(x, y)| match (x, y) {
        (None, None) => true,
        (Some(x), Some(y)) => (x - y).abs() <= 1e-9 * x.abs().max(1.0),
        _ => false,
    })
}

fn three() -> Vec<(&'static str, i64, Vec<[f64; 5]>)> {
    vec![
        ("A", 1, bars(1, 90)),
        ("B", 1, bars(2, 70)),
        ("C", 10, bars(3, 80)),
    ]
}

#[test]
fn every_operator_keeps_alignment_and_the_single_missing_value() {
    let df = panel(&three());
    let input = In::of(&df);
    for (name, op) in ts_catalog() {
        let outputs = op(&input).unwrap_or_else(|e| panic!("{name} failed: {e}"));
        assert!(!outputs.is_empty(), "{name}: no outputs");
        for s in &outputs {
            assert_eq!(s.len(), df.n_rows(), "{name}: not aligned");
            assert!(s.same_parent(&input.c), "{name}: wrong parent");
            if let Ok(values) = s.f64_values() {
                assert!(
                    values.iter().flatten().all(|x| x.is_finite()),
                    "{name}: NaN or infinity survived"
                );
            }
        }
    }
}

#[test]
fn panel_isolation_the_result_of_a_symbol_ignores_the_other_symbols() {
    let all = panel(&three());
    let all_in = In::of(&all);
    for (sym, first, data) in three() {
        let alone = panel(&[(sym, first, data)]);
        let alone_in = In::of(&alone);
        for (name, op) in ts_catalog() {
            let a = rows_of(&all, &op(&all_in).unwrap());
            let b = rows_of(&alone, &op(&alone_in).unwrap());
            for (key, expected) in &b {
                assert!(
                    same(expected, &a[key]),
                    "{name}: symbol {sym} differs in a panel at {key:?}: {expected:?} vs {:?}",
                    a[key]
                );
            }
        }
    }
}

#[test]
fn prefix_property_removing_later_bars_never_changes_earlier_values() {
    let full = panel(&three());
    let full_in = In::of(&full);
    let cut: Vec<_> = three()
        .into_iter()
        .map(|(s, f, d)| (s, f, d.into_iter().take(45).collect::<Vec<_>>()))
        .collect();
    let short = panel(&cut);
    let short_in = In::of(&short);
    for (name, op) in ts_catalog() {
        let a = rows_of(&full, &op(&full_in).unwrap());
        let b = rows_of(&short, &op(&short_in).unwrap());
        for (key, expected) in &b {
            assert!(
                same(expected, &a[key]),
                "{name}: value at {key:?} changed when later bars were removed: {expected:?} vs {:?}",
                a[key]
            );
        }
    }
}

#[test]
fn nulls_in_the_input_never_raise() {
    // Series that already hold nulls: shifted ones (leading nulls) and masked ones (holes).
    let df = panel(&three());
    let base = In::of(&df);
    let holes = base.c.gt(&base.c.shift(2).unwrap()).unwrap();
    let holey = |s: &Series| s.shift(1).unwrap().where_(&holes, None).unwrap();
    let input = In {
        o: holey(&base.o),
        h: holey(&base.h),
        l: holey(&base.l),
        c: holey(&base.c),
        v: holey(&base.v),
        sector: base.sector.clone(),
    };
    assert!(input.c.f64_values().unwrap().iter().any(Option::is_none));
    for (name, op) in ts_catalog() {
        let outputs = op(&input).unwrap_or_else(|e| panic!("{name} failed on nulls: {e}"));
        for s in &outputs {
            assert_eq!(s.len(), df.n_rows(), "{name}");
            if let Ok(values) = s.f64_values() {
                assert!(values.iter().flatten().all(|x| x.is_finite()), "{name}");
            }
        }
    }
}

// ---- hand-computed cases ------------------------------------------------------------------

fn one_symbol(close: &[f64]) -> DataFrame {
    let data: Vec<[f64; 5]> = close
        .iter()
        .map(|c| [*c, *c + 0.5, *c - 0.5, *c, 10.0])
        .collect();
    panel(&[("A", 1, data)])
}

fn vals(s: &Series) -> Vec<Option<f64>> {
    s.f64_values().unwrap()
}

fn approx(a: Option<f64>, b: f64) -> bool {
    a.is_some_and(|x| (x - b).abs() < 1e-9)
}

#[test]
fn sma_and_wma_by_hand() {
    let df = one_symbol(&[1.0, 2.0, 3.0, 4.0, 5.0]);
    let c = df.column("close").unwrap();
    let sma = vals(&ts_sma(&c, 3).unwrap());
    assert_eq!(sma[0], None);
    assert_eq!(sma[1], None);
    assert!(approx(sma[2], 2.0) && approx(sma[3], 3.0) && approx(sma[4], 4.0));
    // (1*1 + 2*2 + 3*3) / 6
    let wma = vals(&ts_wma(&c, 3).unwrap());
    assert!(approx(wma[2], 14.0 / 6.0) && approx(wma[4], (3.0 + 8.0 + 15.0) / 6.0));
}

#[test]
fn ema_is_seeded_with_the_first_value_and_null_for_span_minus_one_bars() {
    // Spec 05, section 3.2: alpha = 2 / (span + 1), adjust = false.
    let df = one_symbol(&[10.0, 12.0, 14.0, 13.0]);
    let ema = vals(&ts_ema(&df.column("close").unwrap(), 3).unwrap());
    assert_eq!(ema[0], None);
    assert_eq!(ema[1], None);
    let e1 = 10.0 + 0.5 * (12.0 - 10.0);
    let e2 = e1 + 0.5 * (14.0 - e1);
    let e3 = e2 + 0.5 * (13.0 - e2);
    assert!(approx(ema[2], e2) && approx(ema[3], e3));
}

#[test]
fn rsi_is_100_when_the_price_only_rises_and_0_when_it_only_falls() {
    let up = one_symbol(&[1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0]);
    let down = one_symbol(&[7.0, 6.0, 5.0, 4.0, 3.0, 2.0, 1.0]);
    let r_up = vals(&ts_rsi(&up.column("close").unwrap(), 3).unwrap());
    let r_down = vals(&ts_rsi(&down.column("close").unwrap(), 3).unwrap());
    assert_eq!(r_up[2], None);
    assert!(approx(r_up[3], 100.0) && approx(r_up[6], 100.0));
    assert!(approx(r_down[3], 0.0) && approx(r_down[6], 0.0));
}

#[test]
fn true_range_uses_high_low_on_the_first_bar_and_the_gap_afterwards() {
    let data = vec![[10.0, 12.0, 9.0, 11.0, 1.0], [15.0, 16.0, 14.0, 15.0, 1.0]];
    let df = panel(&[("A", 1, data)]);
    let tr = vals(
        &ts_trange(
            &df.column("high").unwrap(),
            &df.column("low").unwrap(),
            &df.column("close").unwrap(),
        )
        .unwrap(),
    );
    assert!(approx(tr[0], 3.0));
    // max(16-14, |16-11|, |14-11|) = 5
    assert!(approx(tr[1], 5.0));
}

#[test]
fn rolling_extremes_and_argmax_by_hand() {
    let df = one_symbol(&[1.0, 5.0, 3.0, 2.0, 4.0]);
    let c = df.column("close").unwrap();
    assert!(approx(vals(&ts_max(&c, 3).unwrap())[3], 5.0));
    assert!(approx(vals(&ts_min(&c, 3).unwrap())[3], 2.0));
    // window [5, 3, 2]: the maximum is 2 bars ago
    assert!(approx(vals(&ts_argmax(&c, 3).unwrap())[3], 2.0));
    assert!(approx(vals(&ts_argmin(&c, 3).unwrap())[3], 0.0));
}

#[test]
fn obv_adds_volume_on_up_bars_and_subtracts_it_on_down_bars() {
    let data = vec![
        [10.0, 10.0, 10.0, 10.0, 100.0],
        [11.0, 11.0, 11.0, 11.0, 200.0],
        [10.5, 10.5, 10.5, 10.5, 50.0],
        [10.5, 10.5, 10.5, 10.5, 70.0],
    ];
    let df = panel(&[("A", 1, data)]);
    let obv = vals(&ts_obv(&df.column("close").unwrap(), &df.column("volume").unwrap()).unwrap());
    assert!(
        approx(obv[0], 100.0)
            && approx(obv[1], 300.0)
            && approx(obv[2], 250.0)
            && approx(obv[3], 250.0)
    );
}

#[test]
fn realized_vol_needs_the_annualization_factor_and_scales_with_its_root() {
    let df = one_symbol(&[100.0, 101.0, 99.0, 102.0, 100.0, 103.0]);
    let c = df.column("close").unwrap();
    let a = vals(&ts_realized_vol(&c, 4, 1.0).unwrap());
    let b = vals(&ts_realized_vol(&c, 4, 4.0).unwrap());
    assert!(approx(b[5], a[5].unwrap() * 2.0));
}

#[test]
fn engulfing_by_hand() {
    // bearish candle then a bullish candle that engulfs it, after a long enough history
    let mut data: Vec<[f64; 5]> = (0..12)
        .map(|i| {
            [
                10.0 + i as f64,
                12.0 + i as f64,
                9.0 + i as f64,
                10.5 + i as f64,
                1.0,
            ]
        })
        .collect();
    data.push([20.0, 20.5, 17.5, 18.0, 1.0]);
    data.push([17.5, 21.5, 17.0, 21.0, 1.0]);
    let df = panel(&[("A", 1, data)]);
    let i = In::of(&df);
    let out = vals(&cdl_engulfing(&i.o, &i.h, &i.l, &i.c).unwrap());
    assert_eq!(out[13], Some(100.0));
    assert_eq!(out[12], Some(0.0));
}

#[test]
fn cross_sectional_operators_by_hand() {
    // three symbols, one datetime, values 1, 2, 3 (symbols A, B, C)
    let data = |c: f64| vec![[c, c + 0.5, c - 0.5, c, 1.0]];
    let df = panel(&[
        ("A", 1, data(1.0)),
        ("B", 1, data(2.0)),
        ("C", 1, data(3.0)),
    ]);
    let c = df.column("close").unwrap();
    assert_eq!(
        vals(&cs_rank(&c, true).unwrap()),
        vec![Some(0.0), Some(0.5), Some(1.0)]
    );
    assert_eq!(
        vals(&cs_rank(&c, false).unwrap()),
        vec![Some(1.0), Some(2.0), Some(3.0)]
    );
    assert_eq!(
        vals(&cs_demean(&c).unwrap()),
        vec![Some(-1.0), Some(0.0), Some(1.0)]
    );
    let z = vals(&cs_zscore(&c).unwrap());
    assert!(approx(z[0], -1.0) && approx(z[2], 1.0));
    assert_eq!(vals(&cs_sum(&c).unwrap()), vec![Some(6.0); 3]);
    assert_eq!(vals(&cs_mean(&c).unwrap()), vec![Some(2.0); 3]);
    assert_eq!(vals(&cs_count(&c).unwrap()), vec![Some(3.0); 3]);
    assert_eq!(vals(&cs_min(&c).unwrap()), vec![Some(1.0); 3]);
    assert_eq!(vals(&cs_max(&c).unwrap()), vec![Some(3.0); 3]);
    let s = vals(&cs_scale(&c, 1.0).unwrap());
    assert!(approx(s[0], 1.0 / 6.0) && approx(s[2], 0.5));
    assert_eq!(
        vals(&cs_top_bottom(&c, 0.34, 0.34).unwrap()),
        vec![Some(-1.0), Some(0.0), Some(1.0)]
    );
    let top = cs_top_n(&c, 2).unwrap().bool_values().unwrap();
    assert_eq!(top, vec![Some(false), Some(true), Some(true)]);
    assert_eq!(
        vals(&cs_weight_cap(&c, 2.0).unwrap()),
        vec![Some(1.0), Some(2.0), Some(2.0)]
    );
    assert_eq!(
        vals(&cs_quantile(&c, 3).unwrap()),
        vec![Some(1.0), Some(2.0), Some(3.0)]
    );
    // neutralize inside sectors: A is alone in "x"; B and C share "y"
    let n = vals(&cs_neutralize(&c, &df.column("sector").unwrap()).unwrap());
    assert_eq!(n, vec![Some(0.0), Some(-0.5), Some(0.5)]);
}

#[test]
fn cross_sectional_operators_ignore_nulls_and_keep_them_null() {
    // three symbols at one datetime; the middle one is masked to null
    let data = |c: f64| vec![[c, c + 0.5, c - 0.5, c, 1.0]];
    let df = panel(&[
        ("A", 1, data(1.0)),
        ("B", 1, data(2.0)),
        ("C", 1, data(3.0)),
    ]);
    let c = df.column("close").unwrap();
    let keep = c.ne(2.0).unwrap();
    let x = c.where_(&keep, None).unwrap();
    assert_eq!(vals(&x), vec![Some(1.0), None, Some(3.0)]);
    // the statistic ignores the null; the null row stays null
    assert_eq!(
        vals(&cs_demean(&x).unwrap()),
        vec![Some(-1.0), None, Some(1.0)]
    );
    assert_eq!(
        vals(&cs_mean(&x).unwrap()),
        vec![Some(2.0), None, Some(2.0)]
    );
    assert_eq!(
        vals(&cs_count(&x).unwrap()),
        vec![Some(2.0), None, Some(2.0)]
    );
    assert_eq!(
        vals(&cs_rank(&x, true).unwrap()),
        vec![Some(0.0), None, Some(1.0)]
    );
    // a null is never selected
    assert_eq!(
        cs_top_n(&x, 3).unwrap().bool_values().unwrap(),
        vec![Some(true), Some(false), Some(true)]
    );
}

// ---- recursive (loop) kernels: hand-computed cases ----------------------------------------

#[test]
fn heikin_ashi_is_recursive_and_starts_each_symbol_over() {
    let a = vec![[10.0, 12.0, 9.0, 11.0, 1.0], [11.0, 13.0, 10.0, 12.0, 1.0]];
    let b = vec![[50.0, 52.0, 49.0, 51.0, 1.0], [51.0, 53.0, 50.0, 52.0, 1.0]];
    let df = panel(&[("A", 1, a), ("B", 1, b)]);
    let i = In::of(&df);
    let (ho, hh, hl, hc) = tf_heikin_ashi(&i.o, &i.h, &i.l, &i.c).unwrap();
    let (ho, hh, hl, hc) = (vals(&ho), vals(&hh), vals(&hl), vals(&hc));
    // symbol A, first bar: close = (o+h+l+c)/4, open = (o+c)/2
    let c0 = (10.0 + 12.0 + 9.0 + 11.0) / 4.0;
    let o0 = (10.0 + 11.0) / 2.0;
    assert!(approx(hc[0], c0) && approx(ho[0], o0));
    assert!(approx(hh[0], 12.0f64.max(o0).max(c0)) && approx(hl[0], 9.0f64.min(o0).min(c0)));
    // second bar: open = (previous ha_open + previous ha_close) / 2
    assert!(approx(ho[1], (o0 + c0) / 2.0));
    // symbol B starts over from its own first bar
    assert!(approx(ho[2], (50.0 + 51.0) / 2.0));
    assert!(approx(hc[2], (50.0 + 52.0 + 49.0 + 51.0) / 4.0));
}

#[test]
fn kama_of_a_constant_series_is_that_constant() {
    let df = one_symbol(&[10.0; 30]);
    let k = vals(&ts_kama(&df.column("close").unwrap(), 10, 2, 30).unwrap());
    assert!(k.iter().flatten().all(|v| (v - 10.0).abs() < 1e-9));
    assert!(k.iter().flatten().count() > 10);
}

#[test]
fn psar_stays_on_the_correct_side_of_the_price() {
    let rising: Vec<f64> = (0..30).map(|i| 100.0 + i as f64).collect();
    let df = one_symbol(&rising);
    let sar = vals(
        &ts_psar(
            &df.column("high").unwrap(),
            &df.column("low").unwrap(),
            0.02,
            0.2,
        )
        .unwrap(),
    );
    let low = vals(&df.column("low").unwrap());
    for (s, l) in sar.iter().zip(&low).skip(2) {
        assert!(
            s.unwrap() <= l.unwrap(),
            "in an up-trend the SAR sits below the lows"
        );
    }
}

#[test]
fn supertrend_direction_is_plus_or_minus_one() {
    let df = one_symbol(
        &(0..40)
            .map(|i| 100.0 + (i as f64 * 0.7).sin() * 5.0 + i as f64 * 0.3)
            .collect::<Vec<_>>(),
    );
    let (line, dir) = ts_supertrend(
        &df.column("high").unwrap(),
        &df.column("low").unwrap(),
        &df.column("close").unwrap(),
        7,
        3.0,
    )
    .unwrap();
    assert!(vals(&line).iter().flatten().count() > 20);
    assert!(vals(&dir).iter().flatten().all(|d| *d == 1.0 || *d == -1.0));
}

#[test]
fn latch_holds_until_exit_and_exit_wins() {
    let df = one_symbol(&[1.0, 6.0, 7.0, 3.0, 8.0]);
    let c = df.column("close").unwrap();
    let entry = c.gt(5.0).unwrap();
    let exit = c.lt(4.0).unwrap();
    let state = ts_latch(&entry, &exit, false)
        .unwrap()
        .bool_values()
        .unwrap();
    assert_eq!(
        state,
        vec![Some(false), Some(true), Some(true), Some(false), Some(true)]
    );
}

/// `cargo test --release -p vt-frame --test ta_operators bench -- --ignored --nocapture`
#[test]
#[ignore = "timing report, run with --release"]
fn bench_catalog_one_panel_of_100_symbols() {
    let symbols: Vec<(String, Vec<[f64; 5]>)> = (0..100)
        .map(|k| (format!("S{k:03}"), bars(k as u64 + 1, 1000)))
        .collect();
    let refs: Vec<(&str, i64, Vec<[f64; 5]>)> = symbols
        .iter()
        .map(|(n, b)| (n.as_str(), 1, b.clone()))
        .collect();
    let df = panel(&refs);
    let input = In::of(&df);
    let mut times: Vec<(String, f64)> = Vec::new();
    for (name, op) in ts_catalog() {
        let start = std::time::Instant::now();
        let _ = op(&input).unwrap();
        times.push((name.to_owned(), start.elapsed().as_secs_f64() * 1e3));
    }
    times.sort_by(|a, b| b.1.total_cmp(&a.1));
    for (name, ms) in times.iter().take(25) {
        println!("{name:24} {ms:9.1} ms  (100 symbols x 1000 bars)");
    }
    let total: f64 = times.iter().map(|t| t.1).sum();
    println!("TOTAL {total:.0} ms for {} operators", times.len());
}

// ---- the table-driven calling convention ---------------------------------------------------

#[test]
fn every_operator_runs_through_the_dispatch_table_with_the_registered_outputs() {
    use vt_frame::ta::dispatch::{call, Value, SPECS};
    let df = panel(&three());
    let i = In::of(&df);
    let up = i.c.gt(&i.c.shift(1).unwrap()).unwrap();
    for spec in SPECS {
        let inputs: Vec<&Series> = spec
            .inputs
            .iter()
            .map(|name| match *name {
                "open" => &i.o,
                "high" => &i.h,
                "low" => &i.l,
                "volume" => &i.v,
                "entry" | "exit" | "cond" | "anchor" | "reset" => &up,
                _ => &i.c,
            })
            .collect();
        let mut given: Vec<(String, Value)> = Vec::new();
        for p in spec.params {
            if matches!(p.default, vt_frame::ta::dispatch::Default::Required) {
                let value = if p.name == "symbol" {
                    Value::Text("A".into())
                } else {
                    Value::Float(365.0)
                };
                given.push((p.name.to_owned(), value));
            }
        }
        let out = call(spec.name, &inputs, given).unwrap_or_else(|e| panic!("{}: {e}", spec.name));
        let registered = vt_frame::ta::operator(spec.name)
            .unwrap_or_else(|| panic!("{} not registered", spec.name));
        assert_eq!(
            out.len(),
            registered.outputs.len(),
            "{}: output count",
            spec.name
        );
        assert!(out.iter().all(|s| s.len() == df.n_rows()), "{}", spec.name);
    }
}

#[test]
fn the_dispatch_table_rejects_unknown_names_missing_keywords_and_bad_values() {
    use vt_frame::ta::dispatch::{call, Value};
    let df = panel(&three());
    let i = In::of(&df);
    let unknown = call("ts_nope", &[&i.c], vec![]).unwrap_err();
    assert!(unknown.message.contains("unknown operator"));
    let missing = call("ts_realized_vol", &[&i.c], vec![]).unwrap_err();
    assert!(missing.message.contains("periods_per_year"));
    let typo = call("ts_ema", &[&i.c], vec![("spn".into(), Value::Int(5))]).unwrap_err();
    assert!(typo.message.contains("unknown parameter 'spn'") && typo.message.contains("span"));
    let wrong = call(
        "ts_ema",
        &[&i.c],
        vec![("span".into(), Value::Text("x".into()))],
    )
    .unwrap_err();
    assert!(wrong.message.contains("whole number"));
    let arity = call("ts_ema", &[&i.c, &i.c], vec![]).unwrap_err();
    assert!(arity.message.contains("takes 1 input"));
    // defaults apply
    let ok = call("ts_ema", &[&i.c], vec![]).unwrap();
    assert_eq!(ok.len(), 1);
}
