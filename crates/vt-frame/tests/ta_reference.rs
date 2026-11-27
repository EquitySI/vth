//! Spec 05, section 9, rule 5: every operator with a TA-Lib counterpart matches TA-Lib on a
//! 3,000-bar fixture after `10 x longest span` bars, with relative tolerance `1e-6`. A TA-Lib
//! value at zero (within `1e-12` times the largest absolute value of its output) is matched
//! within that same absolute bound instead, since no relative tolerance holds at zero.
//!
//! The bars and the TA-Lib values live in `tests/golden/ta/`, written by
//! `scripts/make_ta_reference.py`, so this test needs no TA-Lib.

// reason: this file is test code; panicking on a broken fixture is the intended failure mode.
#![allow(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::indexing_slicing,
    clippy::panic
)]

use std::collections::BTreeMap;
use std::fs;
use std::path::PathBuf;

use polars::prelude::{Column, DataFrame as PlFrame, NamedFrom, Series as PlSeries};
use vt_core::panel::datetime_series;
use vt_frame::ta::dispatch::{self, Value};
use vt_frame::{DataFrame, Series};

const RTOL: f64 = 1e-6;
/// A value at zero, relative to the largest absolute value of the output (Spec 05, section 9).
const ZERO: f64 = 1e-12;
const BARS: usize = 3000;
const SKIP_FACTOR: usize = 10;
const HOUR: i64 = 3_600_000_000_000;

/// A CSV file of the golden directory: the header and the rows, split on commas.
struct Csv {
    header: Vec<String>,
    rows: Vec<Vec<String>>,
}

impl Csv {
    fn read(name: &str) -> Csv {
        let path = golden_dir().join(name);
        let text = fs::read_to_string(&path)
            .unwrap_or_else(|e| panic!("cannot read {}: {e}", path.display()));
        let mut lines = text
            .lines()
            .map(|l| l.split(',').map(str::to_owned).collect());
        let header: Vec<String> = lines.next().unwrap_or_default();
        let rows: Vec<Vec<String>> = lines.collect();
        for (i, row) in rows.iter().enumerate() {
            assert_eq!(
                row.len(),
                header.len(),
                "{name}: row {i} has the wrong width"
            );
        }
        Csv { header, rows }
    }

    fn index(&self, name: &str) -> usize {
        self.header
            .iter()
            .position(|h| h == name)
            .unwrap_or_else(|| panic!("no column '{name}' in {:?}", self.header))
    }

    /// A numeric column; an empty cell is `None`.
    fn floats(&self, name: &str) -> Vec<Option<f64>> {
        let k = self.index(name);
        self.rows
            .iter()
            .map(|row| {
                let cell = &row[k];
                (!cell.is_empty()).then(|| {
                    cell.parse::<f64>()
                        .unwrap_or_else(|e| panic!("{name}: bad number '{cell}': {e}"))
                })
            })
            .collect()
    }
}

fn golden_dir() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../tests/golden/ta")
}

/// One row of `cases.csv`.
struct Case {
    column: String,
    operator: String,
    inputs: Vec<String>,
    params: Vec<(String, Value)>,
    output: usize,
    talib: String,
    span: usize,
    skip: usize,
}

fn cases() -> Vec<Case> {
    let csv = Csv::read("cases.csv");
    let get = |row: &Vec<String>, name: &str| row[csv.index(name)].clone();
    let number = |row: &Vec<String>, name: &str| -> usize {
        get(row, name)
            .parse()
            .unwrap_or_else(|e| panic!("cases.csv '{name}': {e}"))
    };
    csv.rows
        .iter()
        .map(|row| Case {
            column: get(row, "column"),
            operator: get(row, "operator"),
            inputs: get(row, "inputs").split(';').map(str::to_owned).collect(),
            params: parse_params(&get(row, "params")),
            output: number(row, "output"),
            talib: get(row, "talib"),
            span: number(row, "span"),
            skip: number(row, "skip"),
        })
        .collect()
}

/// `window=20;k=2.0` as typed values: a number with a point or an exponent is a float.
fn parse_params(text: &str) -> Vec<(String, Value)> {
    text.split(';')
        .filter(|p| !p.is_empty())
        .map(|p| {
            let (name, raw) = p
                .split_once('=')
                .unwrap_or_else(|| panic!("bad parameter '{p}'"));
            let value = if raw.contains(['.', 'e', 'E']) {
                Value::Float(raw.parse().unwrap())
            } else {
                Value::Int(raw.parse().unwrap())
            };
            (name.to_owned(), value)
        })
        .collect()
}

/// The fixture bars as a one-symbol hourly panel; every column of `bars.csv` becomes a column.
fn panel(bars: &Csv) -> DataFrame {
    let n = bars.rows.len();
    let mut columns: Vec<Column> = vec![
        datetime_series("datetime", (0..n as i64).map(|i| (i + 1) * HOUR).collect())
            .unwrap()
            .into(),
        PlSeries::new("symbol".into(), vec!["A"; n]).into(),
    ];
    for name in bars.header.iter().filter(|h| *h != "bar") {
        columns.push(PlSeries::new(name.as_str().into(), bars.floats(name)).into());
    }
    DataFrame::new(PlFrame::new(n, columns).unwrap(), Some("1h")).unwrap()
}

/// Whether `actual` matches the TA-Lib value `expected` of an output whose largest absolute
/// value is `scale`: within `RTOL` relative, or within `ZERO x scale` where `expected` is at zero.
fn matches(actual: f64, expected: f64, scale: f64) -> bool {
    let floor = ZERO * scale;
    if expected.abs() <= floor {
        (actual - expected).abs() <= floor
    } else {
        (actual - expected).abs() <= RTOL * expected.abs()
    }
}

/// What went wrong with one case, if anything.
fn compare(case: &Case, actual: &[Option<f64>], expected: &[Option<f64>]) -> Option<String> {
    let mut bad = 0usize;
    let mut first: Option<String> = None;
    let mut worst = 0.0f64;
    let compared: Vec<f64> = (case.skip..BARS)
        .map(|i| expected[i].unwrap_or_else(|| panic!("{}: no reference at bar {i}", case.column)))
        .collect();
    let scale = compared.iter().fold(0.0f64, |m, e| m.max(e.abs()));
    for (i, e) in (case.skip..BARS).zip(compared) {
        let ok = match actual[i] {
            Some(a) => {
                if e.abs() > ZERO * scale {
                    worst = worst.max((a - e).abs() / e.abs());
                }
                matches(a, e, scale)
            }
            None => false,
        };
        if !ok {
            bad += 1;
            first.get_or_insert_with(|| format!("bar {i}: {:?} vs TA-Lib {e}", actual[i]));
        }
    }
    first.map(|f| {
        format!(
            "{} ({} vs {}): {bad} of {} bars differ, worst relative error {worst:e}, first at {f}",
            case.column,
            case.operator,
            case.talib,
            BARS - case.skip
        )
    })
}

#[test]
fn the_absolute_floor_applies_only_to_values_at_zero() {
    assert!(matches(1.000_000_9, 1.0, 100.0));
    assert!(!matches(1.000_002, 1.0, 100.0));
    assert!(matches(4.7e-15, -2.4e-15, 100.0));
    assert!(!matches(3e-10, 0.0, 100.0));
    // A small value that is not at zero keeps the relative tolerance.
    assert!(!matches(1.1e-6, 1e-6, 100.0));
}

#[test]
fn the_fixture_has_3000_bars_and_skips_ten_times_the_longest_span() {
    let bars = Csv::read("bars.csv");
    let reference = Csv::read("reference.csv");
    assert_eq!(bars.rows.len(), BARS);
    assert_eq!(reference.rows.len(), BARS);
    let cases = cases();
    let columns: Vec<&str> = cases.iter().map(|c| c.column.as_str()).collect();
    assert_eq!(&reference.header[1..], columns.as_slice());
    for case in &cases {
        assert_eq!(case.skip, SKIP_FACTOR * case.span, "{}", case.column);
        assert!(case.skip < BARS, "{}: nothing left to compare", case.column);
    }
}

#[test]
fn every_operator_matches_ta_lib_after_the_warm_up() {
    let bars = Csv::read("bars.csv");
    let reference = Csv::read("reference.csv");
    let df = panel(&bars);
    let mut failures = Vec::new();
    for case in cases() {
        let inputs: Vec<Series> = case
            .inputs
            .iter()
            .map(|name| df.column(name).unwrap())
            .collect();
        let refs: Vec<&Series> = inputs.iter().collect();
        let outputs = dispatch::call(&case.operator, &refs, case.params.clone())
            .unwrap_or_else(|e| panic!("{}: {e}", case.column));
        let actual = outputs[case.output].f64_values().unwrap();
        if let Some(failure) = compare(&case, &actual, &reference.floats(&case.column)) {
            failures.push(failure);
        }
    }
    assert!(failures.is_empty(), "\n{}", failures.join("\n"));
}

#[test]
fn every_operator_documented_as_matching_ta_lib_has_a_reference() {
    let covered: BTreeMap<String, String> =
        cases().into_iter().map(|c| (c.operator, c.talib)).collect();
    let missing: Vec<&str> = dispatch::SPECS
        .iter()
        .filter(|s| s.doc.contains("TA-Lib") && !covered.contains_key(s.name))
        .map(|s| s.name)
        .collect();
    assert!(missing.is_empty(), "no TA-Lib reference for {missing:?}");
}
