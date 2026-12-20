//! The run weights frame of a backtest (Spec 03, section 4.1): one row per bar and held symbol
//! after the bar's fills, the last bar included, from the account that makes the equity row.
#![allow(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::panic,
    clippy::indexing_slicing,
    reason = "tests may use them"
)]

use std::collections::BTreeMap;

use polars::prelude::{DataFrame, DataType, NamedFrom, Series, TimeUnit, TimeZone};
use serde_json::json;
use vt_core::panel::datetime_series;
use vt_core::profile::MarketProfile;
use vt_core::risk::config::RiskConfig;
use vt_core::rules::Instruments;
use vt_core::rules::SymbolRules;
use vt_core::sim::config::BacktestConfig;
use vt_core::sim::fills::Bar;
use vt_core::sim::ledger::{run_backtest, BacktestInput};
use vt_core::sim::result::BacktestResult;
use vt_core::sim::step::{PassThrough, Simulator, StepInput};
use vt_core::sim::weights::WeightRow;

const DAY: i64 = 86_400 * 1_000_000_000;
const DAYS: i64 = 6;

/// Close of `symbol` on `day`; the open is the close of the day before.
fn close(symbol: &str, day: i64) -> f64 {
    let d = day as f64;
    match symbol {
        "A" => 100.0 + 2.0 * d,
        "B" => 50.0 - d,
        _ => 20.0 + 0.5 * d,
    }
}

/// The alpha: A long all along; B short on days 1 to 3, then flat; C flat on days 1 to 3, then
/// long. Orders fill at the next open, so day 1 holds nothing, B is short on days 2 to 4 and
/// closed on day 5, and C is held from day 5 to the last bar.
fn weight(symbol: &str, day: i64) -> f64 {
    match (symbol, day) {
        ("A", _) => 0.5,
        ("B", d) if d <= 3 => -0.3,
        ("C", d) if d >= 4 => 0.2,
        _ => 0.0,
    }
}

fn panel() -> (DataFrame, Vec<Option<f64>>) {
    let mut rows = Vec::new();
    for symbol in ["A", "B", "C"] {
        for day in 1..=DAYS {
            let open = if day == 1 {
                close(symbol, day)
            } else {
                close(symbol, day - 1)
            };
            rows.push((symbol, day, open, close(symbol, day)));
        }
    }
    let col = |f: fn(&(&str, i64, f64, f64)) -> f64| -> Vec<f64> { rows.iter().map(f).collect() };
    let frame = DataFrame::new(
        rows.len(),
        vec![
            datetime_series("datetime", rows.iter().map(|r| r.1 * DAY).collect())
                .unwrap()
                .into(),
            Series::new(
                "symbol".into(),
                rows.iter().map(|r| r.0).collect::<Vec<_>>(),
            )
            .into(),
            Series::new("open".into(), col(|r| r.2)).into(),
            Series::new("high".into(), col(|r| r.2.max(r.3))).into(),
            Series::new("low".into(), col(|r| r.2.min(r.3))).into(),
            Series::new("close".into(), col(|r| r.3)).into(),
            Series::new("volume".into(), vec![1e9; rows.len()]).into(),
        ],
    )
    .unwrap();
    let weights = rows.iter().map(|r| Some(weight(r.0, r.1))).collect();
    (frame, weights)
}

fn profile() -> MarketProfile {
    MarketProfile::from_dict(&json!({
        "market_id": "test", "currency": "USDT", "timezone": "UTC",
        "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
        "allow_short": true, "max_leverage": 2.0,
        "lot_size": 0.01, "min_notional": 5.0, "taker_fee_bps": 10.0
    }))
    .unwrap()
}

fn config() -> BacktestConfig {
    BacktestConfig {
        slippage_bps: 5.0,
        check: false,
        ..BacktestConfig::default()
    }
}

fn fixed_run() -> BacktestResult {
    let (frame, weights) = panel();
    run_backtest(
        &BacktestInput {
            panel: &frame,
            weights: &weights,
            profile: &profile(),
            config: &config(),
            risk: &RiskConfig::default(),
            instruments: &Instruments::new(),
            sectors: &BTreeMap::new(),
        },
        None,
    )
    .unwrap()
}

/// The equity table, the trades table and the metrics of a result, as one JSON text. JSON
/// writes each number with the fewest digits that read back to the same `f64`, so two equal
/// texts hold the same bits.
fn ledger_text(result: &BacktestResult) -> String {
    serde_json::to_string(&json!({
        "equity": result.equity_table(),
        "trades": result.trades_table(),
        "metrics": result.metrics.to_dict(),
    }))
    .unwrap()
}

/// [`ledger_text`] of [`fixed_run`] as the engine gave it before it recorded run weights.
const LEDGER_BEFORE: &str = r#"{"equity":{"cash":[10000.0,7988.760800380001,8094.202453180001,8246.703434545001,3118.500094285001,3162.434116285001],"datetime":["1970-01-02T00:00:00Z","1970-01-03T00:00:00Z","1970-01-04T00:00:00Z","1970-01-05T00:00:00Z","1970-01-06T00:00:00Z","1970-01-07T00:00:00Z"],"drawdown":[0.0,0.0,0.0,0.0,0.0,0.0],"equity":[10000.0,10147.240800380001,10308.52245318,10471.323434545,10608.475094285,10752.444116285],"gross_exposure":[-0.0,0.7919000010031375,0.7931107524995405,0.7904731480925423,0.7060369123206973,0.7058869516470799],"net_exposure":[-0.0,0.2127159532785669,0.21480478992572985,0.2124487906333746,0.7060369123206973,0.7058869516470799],"positions_value":[-0.0,2158.48,2214.3199999999993,2224.62,7489.975,7590.009999999999]},"metrics":{"annual_volatility":0.11603812369661565,"avg_gross_exposure":0.6312346275938329,"avg_net_exposure":0.3419822329675748,"avg_win_loss_ratio":null,"cagr":81.79430008538004,"calmar_ratio":null,"fee_rate":0.0013425058715,"fees_paid":13.425058714999999,"max_drawdown":0.0,"max_drawdown_days":0.0,"profit_factor":null,"round_trips":3.0,"sharpe_ratio":null,"sortino_ratio":null,"total_return":0.07524441162850004,"trades":8.0,"turnover":39.361532167447805,"var_95":0.003274458586761231,"win_rate":1.0},"trades":{"client_id":["O000001","O000002","O000003","O000004","O000005","O000006","O000007","O000008"],"datetime":["1970-01-03T00:00:00Z","1970-01-03T00:00:00Z","1970-01-04T00:00:00Z","1970-01-05T00:00:00Z","1970-01-05T00:00:00Z","1970-01-06T00:00:00Z","1970-01-06T00:00:00Z","1970-01-07T00:00:00Z"],"fee":[5.00151951,2.99828011,0.10554720000000001,0.04131933,0.11133430500000002,3.02785317,2.09522709,0.04397800000000001],"fill_id":["F000001","F000002","F000003","F000004","F000005","F000006","F000007","F000008"],"pnl":[null,null,null,1.4781206700000058,null,184.28059182999993,null,3.113622000000008],"price":[102.05099999999999,48.975500000000004,47.976,105.947,46.9765,46.022999999999996,22.011,109.94500000000001],"qty":[49.01,61.22,2.2,0.39,2.37,65.79,95.19,0.4],"reason":["REBALANCE","REBALANCE","REBALANCE","REBALANCE","REBALANCE","REBALANCE","REBALANCE","REBALANCE"],"side":["BUY","SELL","SELL","SELL","SELL","BUY","BUY","SELL"],"symbol":["A","B","B","A","B","B","C","A"],"value":[5001.519509999999,2998.28011,105.5472,41.31933,111.33430500000001,3027.85317,2095.22709,43.97800000000001]}}"#;

fn rows(result: &BacktestResult) -> &[WeightRow] {
    result
        .weights
        .as_deref()
        .expect("a backtest records its run weights")
}

fn near(a: f64, b: f64) -> bool {
    (a - b).abs() <= 1e-9 * a.abs().max(b.abs()).max(1.0)
}

/// Held after each day's fills: A long all along, B short on days 2 to 4 and closed on day 5,
/// C long from day 5 to the last day. Day 1 holds nothing.
const HELD: [(i64, &str, f64); 10] = [
    (2, "A", 49.01),
    (2, "B", -61.22),
    (3, "A", 49.01),
    (3, "B", -63.42),
    (4, "A", 48.62),
    (4, "B", -65.79),
    (5, "A", 48.62),
    (5, "C", 95.19),
    (6, "A", 48.22),
    (6, "C", 95.19),
];

#[test]
fn a_backtest_records_long_short_and_the_last_bar_and_skips_flat() {
    let result = fixed_run();
    let rows = rows(&result);
    assert_eq!(rows.len(), HELD.len());
    for (row, (day, symbol, quantity)) in rows.iter().zip(HELD) {
        let equity = &result.equity[usize::try_from(day - 1).unwrap()];
        assert_eq!((row.datetime, row.symbol.as_str()), (day * DAY, symbol));
        assert_eq!(row.datetime, equity.datetime);
        assert!(near(row.quantity, quantity), "{row:?}");
        let value = quantity * close(symbol, day);
        assert!(near(row.market_value, value), "{row:?} value {value}");
        assert_eq!(row.weight, row.market_value / equity.equity);
    }
    let b_short = rows.iter().find(|r| r.symbol == "B").unwrap();
    assert!(b_short.market_value < 0.0 && b_short.weight < 0.0);
    assert!(
        rows.iter().all(|r| r.datetime != DAY),
        "day 1 holds nothing"
    );
    assert!(
        rows.iter()
            .all(|r| !(r.symbol == "B" && r.datetime >= 5 * DAY)),
        "B is flat from day 5"
    );
    let last = result.equity.last().unwrap().datetime;
    let on_last: Vec<&str> = rows
        .iter()
        .filter(|r| r.datetime == last)
        .map(|r| r.symbol.as_str())
        .collect();
    assert_eq!(on_last, ["A", "C"]);
}

#[test]
fn the_weights_of_each_bar_sum_to_its_net_and_gross_exposure() {
    let result = fixed_run();
    let rows = rows(&result);
    for equity in &result.equity {
        let bar = rows.iter().filter(|r| r.datetime == equity.datetime);
        let (net, gross) = bar.fold((0.0, 0.0), |(n, g), r| (n + r.weight, g + r.weight.abs()));
        assert!((net - equity.net_exposure).abs() < 1e-12, "{equity:?}");
        assert!((gross - equity.gross_exposure).abs() < 1e-12, "{equity:?}");
    }
}

#[test]
fn the_equity_trades_and_metrics_are_those_of_the_engine_before_run_weights() {
    assert_eq!(ledger_text(&fixed_run()), LEDGER_BEFORE);
}

#[test]
fn recording_run_weights_changes_no_step_of_the_simulator() {
    let new = || {
        let profile = std::sync::Arc::new(profile());
        let rules = SymbolRules::from_profile(&profile);
        Simulator::new(profile, &config(), 2.0, rules, Box::new(PassThrough)).unwrap()
    };
    let mut off = new();
    let mut on = new().record_weights();
    for day in 1..=DAYS {
        let mut bars = BTreeMap::new();
        let mut raw = BTreeMap::new();
        for symbol in ["A", "B", "C"] {
            let open = close(symbol, (day - 1).max(1));
            let shut = close(symbol, day);
            let bar = Bar {
                open,
                high: open.max(shut),
                low: open.min(shut),
                close: shut,
                volume: 1e9,
            };
            bars.insert(symbol.to_owned(), bar);
            raw.insert(symbol.to_owned(), weight(symbol, day));
        }
        let input = StepInput {
            time: day * DAY,
            bars: &bars,
            raw_weights: &raw,
            last: day == DAYS,
        };
        assert_eq!(off.step(&input), on.step(&input));
    }
    assert_eq!(off.metrics(), on.metrics());
    assert_eq!(off.take_weights(), None, "recording is off by default");
    assert_eq!(on.take_weights().unwrap().len(), HELD.len());
}

#[test]
fn the_frame_has_the_positions_frame_types_for_time_and_symbol_and_float64_for_the_rest() {
    let result = fixed_run();
    let frame = result.weights_frame().unwrap().unwrap();
    let types: Vec<(String, DataType)> = frame
        .columns()
        .iter()
        .map(|c| (c.name().to_string(), c.dtype().clone()))
        .collect();
    let positions = result.positions_frame().unwrap().unwrap();
    let utc = DataType::Datetime(TimeUnit::Nanoseconds, Some(TimeZone::UTC));
    assert_eq!(positions.column("datetime").unwrap().dtype(), &utc);
    assert_eq!(
        types,
        [
            ("datetime", utc),
            (
                "symbol",
                positions.column("symbol").unwrap().dtype().clone()
            ),
            ("quantity", DataType::Float64),
            ("market_value", DataType::Float64),
            ("weight", DataType::Float64),
        ]
        .map(|(n, t)| (n.to_owned(), t))
    );
    assert_eq!(frame.height(), HELD.len());
    let names: Vec<&str> = result
        .weights_columns()
        .unwrap()
        .iter()
        .map(|(n, _)| *n)
        .collect();
    assert_eq!(
        names,
        ["datetime", "symbol", "quantity", "market_value", "weight"]
    );
}

#[test]
fn the_export_and_the_result_dictionary_stay_without_run_weights() {
    let dict = fixed_run().to_dict();
    assert!(dict.get("weights").is_none());
    let text = fixed_run().result_json().unwrap();
    let parsed: serde_json::Value = serde_json::from_str(&text).unwrap();
    assert!(parsed.get("weights").is_none());
    assert!(parsed["files"].get("weights").is_none());
}
