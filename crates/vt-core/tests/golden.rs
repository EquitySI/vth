//! Golden backtest scenarios of Spec 10, section 9, through `run_backtest` with a Rust fake alpha.
//!
//! Each scenario lives in `tests/golden/<name>/`: the inputs (`setup.csv`, `panel.csv`), the
//! expected tables and a `README.md` with the hand arithmetic of every expected number.
//! `tests/python/test_golden_parity.py` compares the Python path with the same files, so both
//! suites agreeing with them is the Rust and Python parity check. Money and ratio cells are
//! compared within `1e-6`; text, times, ids and counts exactly.
#![allow(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::panic,
    clippy::indexing_slicing,
    reason = "tests may use them"
)]

use std::collections::BTreeMap;
use std::path::PathBuf;

use polars::prelude::{DataFrame, NamedFrom, Series};
use serde_json::{Map, Value};
use vt_core::book::{run_book, BookConfig, LegInput};
use vt_core::calendar::TradingCalendar;
use vt_core::panel::{datetime_series, datetime_values, f64_values, parse_iso_utc};
use vt_core::profile::MarketProfile;
use vt_core::risk::config::RiskConfig;
use vt_core::rules::Instruments;
use vt_core::sim::config::BacktestConfig;
use vt_core::sim::ledger::{run_backtest, BacktestInput};
use vt_core::sim::result::{BacktestResult, Columns};

const SCENARIOS: [&str; 3] = ["backtest_basic", "backtest_shorts", "backtest_stops"];
const TOLERANCE: f64 = 1e-6;
const PRICE_COLUMNS: [&str; 5] = ["open", "high", "low", "close", "volume"];

type Rows = Vec<BTreeMap<String, String>>;

fn scenario_dir(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../../tests/golden")
        .join(name)
}

/// A comma-separated file with a header row; the golden files have no quoted cells.
fn read_csv(name: &str, file: &str) -> Rows {
    let path = scenario_dir(name).join(file);
    let text = std::fs::read_to_string(&path).unwrap_or_else(|e| panic!("{path:?}: {e}"));
    let mut lines = text.lines().filter(|l| !l.is_empty());
    let header: Vec<&str> = lines.next().unwrap().split(',').collect();
    lines
        .map(|line| {
            let cells: Vec<&str> = line.split(',').collect();
            assert_eq!(cells.len(), header.len(), "{file}: {line}");
            header
                .iter()
                .zip(cells)
                .map(|(k, v)| ((*k).to_owned(), v.to_owned()))
                .collect()
        })
        .collect()
}

/// `setup.csv` value: a bool, an integer, a float or text; `trading_sessions` is a list.
fn setup_value(key: &str, text: &str) -> Value {
    if key == "trading_sessions" {
        return Value::Array(vec![Value::String(text.to_owned())]);
    }
    match text {
        "true" => return Value::Bool(true),
        "false" => return Value::Bool(false),
        _ => {}
    }
    if let Ok(int) = text.parse::<i64>() {
        return Value::from(int);
    }
    if let Ok(float) = text.parse::<f64>() {
        return Value::from(float);
    }
    Value::String(text.to_owned())
}

fn setup_section(name: &str, section: &str) -> Value {
    let mut map = Map::new();
    for row in read_csv(name, "setup.csv") {
        if row["section"] == section {
            map.insert(row["key"].clone(), setup_value(&row["key"], &row["value"]));
        }
    }
    Value::Object(map)
}

/// `panel.csv` as a panel: the bars plus the `weight` column the fake alpha reads.
fn panel(name: &str) -> DataFrame {
    let rows = read_csv(name, "panel.csv");
    let times: Vec<i64> = rows
        .iter()
        .map(|r| parse_iso_utc(&r["datetime"]).unwrap())
        .collect();
    let symbols: Vec<&str> = rows.iter().map(|r| r["symbol"].as_str()).collect();
    let number = |column: &str| -> Vec<f64> {
        rows.iter()
            .map(|r| r[column].parse::<f64>().unwrap())
            .collect()
    };
    let mut columns = vec![
        datetime_series("datetime", times).unwrap().into(),
        Series::new("symbol".into(), symbols).into(),
    ];
    for column in PRICE_COLUMNS.iter().chain(&["weight"]) {
        columns.push(Series::new((*column).into(), number(column)).into());
    }
    DataFrame::new(rows.len(), columns).unwrap()
}

/// The Rust fake alpha: one weight per panel row, read from the `weight` column.
fn weight_alpha(frame: &DataFrame) -> Vec<Option<f64>> {
    f64_values(frame, "weight").unwrap()
}

fn run(name: &str) -> BacktestResult {
    let frame = panel(name);
    let weights = weight_alpha(&frame);
    let profile = MarketProfile::from_dict(&setup_section(name, "profile")).unwrap();
    let config = BacktestConfig::from_dict(&setup_section(name, "config")).unwrap();
    let risk = RiskConfig::from_dict(&setup_section(name, "risk")).unwrap();
    let input = BacktestInput {
        panel: &frame,
        weights: &weights,
        profile: &profile,
        config: &config,
        risk: &risk,
        instruments: &Instruments::new(),
        sectors: &BTreeMap::new(),
    };
    run_backtest(&input, None).unwrap()
}

/// One cell: an empty expected cell is `null`, a number is compared within the tolerance,
/// anything else exactly.
fn cell_matches(expected: &str, got: &Value) -> bool {
    if expected.is_empty() {
        return got.is_null();
    }
    match (expected.parse::<f64>(), got) {
        (Ok(want), Value::Number(n)) => n.as_f64().is_some_and(|g| (g - want).abs() <= TOLERANCE),
        (Ok(_), _) => false,
        (Err(_), Value::String(s)) => s == expected,
        (Err(_), _) => false,
    }
}

/// Every difference between an expected CSV and an engine table, as readable lines.
fn table_diff(file: &str, expected: &Rows, columns: &Columns) -> Vec<String> {
    let mut diffs = Vec::new();
    let lookup: BTreeMap<&str, &Vec<Value>> = columns
        .iter()
        .filter_map(|(k, v)| v.as_array().map(|a| (*k, a)))
        .collect();
    let height = lookup.values().next().map_or(0, |c| c.len());
    if height != expected.len() {
        diffs.push(format!(
            "{file}: {} expected rows, engine has {height}",
            expected.len()
        ));
    }
    for (i, row) in expected.iter().enumerate() {
        for (column, want) in row {
            let Some(values) = lookup.get(column.as_str()) else {
                diffs.push(format!("{file}: the engine table has no column {column}"));
                continue;
            };
            let got = values.get(i).unwrap_or(&Value::Null);
            if !cell_matches(want, got) {
                diffs.push(format!(
                    "{file} row {} {column}: expected {want}, engine {got}",
                    i + 1
                ));
            }
        }
    }
    diffs
}

fn counts_diff(name: &str, result: &BacktestResult) -> Vec<String> {
    let mut got: BTreeMap<(String, String), u64> = BTreeMap::new();
    for (code, n) in &result.diagnostics.rejection_counts {
        got.insert(("rejection".into(), code.clone()), *n);
    }
    for (code, n) in &result.diagnostics.rule_counts {
        got.insert(("rule".into(), code.clone()), *n);
    }
    for event in &result.events {
        let kind = event["type"].as_str().unwrap_or("?").to_owned();
        *got.entry(("event".into(), kind)).or_insert(0) += 1;
    }
    let want: BTreeMap<(String, String), u64> = read_csv(name, "expected_counts.csv")
        .into_iter()
        .map(|r| {
            let key = (r["kind"].clone(), r["code"].clone());
            (key, r["count"].parse().unwrap())
        })
        .collect();
    if got == want {
        Vec::new()
    } else {
        vec![format!(
            "expected_counts.csv: expected {want:?}, engine {got:?}"
        )]
    }
}

fn scenario_diff(name: &str, result: &BacktestResult) -> Vec<String> {
    let mut diffs = Vec::new();
    for (file, columns) in [
        ("expected_equity.csv", result.equity_columns()),
        ("expected_trades.csv", result.trades_columns()),
        ("expected_rejections.csv", result.rejections_columns()),
    ] {
        diffs.extend(table_diff(file, &read_csv(name, file), &columns));
    }
    diffs.extend(counts_diff(name, result));
    for row in &result.equity {
        if (row.equity - (row.cash + row.positions_value)).abs() > TOLERANCE {
            diffs.push(format!(
                "equity != cash + positions_value at {}",
                row.datetime
            ));
        }
    }
    diffs
}

fn assert_golden(name: &str) {
    let diffs = scenario_diff(name, &run(name));
    assert!(diffs.is_empty(), "{name}:\n{}", diffs.join("\n"));
}

#[test]
fn backtest_basic_matches_the_hand_arithmetic() {
    assert_golden("backtest_basic");
}

#[test]
fn backtest_shorts_matches_the_hand_arithmetic() {
    assert_golden("backtest_shorts");
}

#[test]
fn backtest_stops_matches_the_hand_arithmetic() {
    assert_golden("backtest_stops");
}

/// The comparison notices a wrong number, a wrong text cell, a missing `null` and a missing row.
#[test]
fn the_comparison_notices_a_wrong_cell_or_a_missing_row() {
    let result = run("backtest_basic");
    let expected = read_csv("backtest_basic", "expected_trades.csv");
    let columns = result.trades_columns();
    assert!(table_diff("t", &expected, &columns).is_empty());
    let edits: [(&str, &str); 3] = [("fee", "3.000998"), ("side", "SELL"), ("pnl", "0")];
    for (column, wrong) in edits {
        let mut changed = expected.clone();
        changed[0].insert(column.to_owned(), wrong.to_owned());
        assert_eq!(table_diff("t", &changed, &columns).len(), 1, "{column}");
    }
    let mut shorter = expected.clone();
    shorter.pop();
    assert!(!table_diff("t", &shorter, &columns).is_empty());
}

/// Spec 10, section 8: the result does not depend on the number of caller threads.
#[test]
fn the_output_is_the_same_from_one_and_four_caller_threads() {
    for name in SCENARIOS {
        let alone = serde_json::to_string(&run(name).to_dict()).unwrap();
        let together: Vec<String> = std::thread::scope(|scope| {
            let handles: Vec<_> = (0..4)
                .map(|_| scope.spawn(|| serde_json::to_string(&run(name).to_dict()).unwrap()))
                .collect();
            handles.into_iter().map(|h| h.join().unwrap()).collect()
        });
        for (i, text) in together.iter().enumerate() {
            assert!(
                *text == alone,
                "{name}: thread {i} differs from the single run"
            );
        }
    }
}

/// A book of one `spot` leg over the whole panel of a scenario (Spec 10, section 13.1).
fn one_leg_book(name: &str) -> (BacktestResult, BacktestResult) {
    let frame = panel(name);
    let weights = weight_alpha(&frame);
    let profile = MarketProfile::from_dict(&setup_section(name, "profile")).unwrap();
    let config_section = setup_section(name, "config");
    let risk = RiskConfig::from_dict(&setup_section(name, "risk")).unwrap();
    let calendar = TradingCalendar::new(&profile).unwrap();
    let times = datetime_values(&frame).unwrap();
    let date = |ns: i64| {
        let before = chrono::DateTime::from_timestamp_nanos(ns - 1);
        calendar.trading_date(before).to_string()
    };
    let (first, last) = (
        times.iter().flatten().min().unwrap(),
        times.iter().flatten().max().unwrap(),
    );
    let mut book = config_section.clone();
    let map = book.as_object_mut().unwrap();
    map.insert("currency".into(), Value::from(profile.currency.clone()));
    map.insert("interval".into(), Value::from("1d"));
    map.insert("start".into(), Value::from(date(*first)));
    map.insert("end".into(), Value::from(date(*last)));
    let book = BookConfig::from_dict(&book).unwrap();
    let instruments = Instruments::new();
    let sectors = BTreeMap::new();
    let leg = LegInput {
        id: "only".into(),
        profile: &profile,
        panel: &frame,
        weights: Some(&weights),
        hedge: None,
        weight: 1.0,
        risk: &risk,
        instruments: &instruments,
        sectors: &sectors,
        dataset: None,
        alpha_name: None,
        params: None,
        data_fingerprint: None,
    };
    let booked = run_book(&book, &[leg], None).unwrap();
    let alone = run(name);
    (booked.leg("only").unwrap().result.clone(), alone)
}

/// Spec 10, section 13.1: a run with one profile is a book with one `spot` leg, file for file.
#[test]
fn a_book_of_one_spot_leg_equals_the_backtest_of_every_scenario() {
    for name in SCENARIOS {
        let (booked, alone) = one_leg_book(name);
        assert_eq!(
            serde_json::to_string(&booked.to_dict()).unwrap(),
            serde_json::to_string(&alone.to_dict()).unwrap(),
            "{name}"
        );
        let diffs = scenario_diff(name, &booked);
        assert!(diffs.is_empty(), "{name}:\n{}", diffs.join("\n"));
    }
}
