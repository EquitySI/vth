//! Backtest ledger: hand-computed scenarios and the acceptance items of Spec 10, section 10.
#![allow(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::panic,
    clippy::indexing_slicing,
    reason = "tests may use them"
)]

use std::collections::BTreeMap;

use polars::prelude::{DataFrame, NamedFrom, Series};
use serde_json::json;
use vt_core::error::{ErrorKind, VtResult};
use vt_core::panel::datetime_series;
use vt_core::profile::MarketProfile;
use vt_core::progress::CancelToken;
use vt_core::risk::config::RiskConfig;
use vt_core::rules::Instruments;
use vt_core::sim::config::BacktestConfig;
use vt_core::sim::ledger::{run_backtest, BacktestInput};
use vt_core::sim::result::BacktestResult;
use vt_core::types::{FillAt, OrderSide, ReasonCode, RejectCode, RuleCode, StopExecution};

const DAY: i64 = 86_400 * 1_000_000_000;

/// `(symbol, day, open, close, volume)`: high and low are derived.
type Quote = (&'static str, i64, f64, f64, f64);

fn panel(quotes: &[Quote]) -> DataFrame {
    let mut sorted = quotes.to_vec();
    sorted.sort_by(|a, b| a.0.cmp(b.0).then(a.1.cmp(&b.1)));
    let col = |f: fn(&Quote) -> f64| -> Vec<f64> { sorted.iter().map(f).collect() };
    DataFrame::new(
        sorted.len(),
        vec![
            datetime_series("datetime", sorted.iter().map(|q| q.1 * DAY).collect())
                .unwrap()
                .into(),
            Series::new(
                "symbol".into(),
                sorted.iter().map(|q| q.0).collect::<Vec<_>>(),
            )
            .into(),
            Series::new("open".into(), col(|q| q.2)).into(),
            Series::new("high".into(), col(|q| q.2.max(q.3))).into(),
            Series::new("low".into(), col(|q| q.2.min(q.3))).into(),
            Series::new("close".into(), col(|q| q.3)).into(),
            Series::new("volume".into(), col(|q| q.4)).into(),
        ],
    )
    .unwrap()
}

fn profile(allow_short: bool) -> MarketProfile {
    MarketProfile::from_dict(&json!({
        "market_id": "test", "currency": "USDT", "timezone": "UTC",
        "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
        "allow_short": allow_short, "max_leverage": if allow_short { 2.0 } else { 1.0 },
        "lot_size": 0.01, "min_notional": 5.0, "taker_fee_bps": 10.0
    }))
    .unwrap()
}

fn config() -> BacktestConfig {
    BacktestConfig {
        slippage_bps: 0.0,
        check: false,
        ..BacktestConfig::default()
    }
}

fn run(
    quotes: &[Quote],
    weights: &[Option<f64>],
    config: &BacktestConfig,
) -> VtResult<BacktestResult> {
    let frame = panel(quotes);
    run_backtest(
        &BacktestInput {
            panel: &frame,
            weights,
            profile: &profile(false),
            config,
            risk: &RiskConfig::default(),
            instruments: &Instruments::new(),
            sectors: &BTreeMap::new(),
        },
        None,
    )
}

fn one_symbol() -> Vec<Quote> {
    vec![
        ("A", 1, 100.0, 100.0, 1e9),
        ("A", 2, 100.0, 110.0, 1e9),
        ("A", 3, 110.0, 120.0, 1e9),
        ("A", 4, 120.0, 130.0, 1e9),
    ]
}

fn all(weight: f64, n: usize) -> Vec<Option<f64>> {
    vec![Some(weight); n]
}

fn close(a: f64, b: f64) -> bool {
    (a - b).abs() < 1e-9
}

/// Arithmetic written out in the comments:
/// day 1: decide BUY 99.70 (10_000 * 0.998 / (100 * 1.001) = 99.7003, lot 0.01).
/// day 2: fill at open 100, fee 99.70 * 100 * 0.001 = 9.97, cash 10_000 - 9_970 - 9.97 = 20.03;
///        close 110: equity 20.03 + 10_967 = 10_987.03. Target 99.88: change 0.18 * 110 = 19.8,
///        below the tolerance 0.0025 * 10_987.03 = 27.47.
/// day 3: close 120: equity 20.03 + 11_964 = 11_984.03. Change 0.16 * 120 = 19.2 < 29.96.
/// day 4: close 130: equity 20.03 + 12_961 = 12_981.03. Last bar: no decision.
#[test]
fn buy_and_hold_matches_the_hand_arithmetic() {
    let result = run(&one_symbol(), &all(1.0, 4), &config()).unwrap();
    let equity: Vec<f64> = result.equity.iter().map(|r| r.equity).collect();
    let expected = [10_000.0, 10_987.03, 11_984.03, 12_981.03];
    for (got, want) in equity.iter().zip(expected) {
        assert!(close(*got, want), "{got} vs {want}");
    }
    assert_eq!(result.trades.len(), 1);
    let fill = &result.trades[0].fill;
    assert_eq!((fill.timestamp, fill.price), (2 * DAY, 100.0));
    assert!(close(fill.qty, 99.70));
    assert!(close(fill.fee, 9.97));
    assert!(result.trades[0].pnl.is_none());
    assert!(close(result.metrics.get("fees_paid").unwrap(), 9.97));
    assert!(close(
        result.metrics.get("total_return").unwrap(),
        12_981.03 / 10_000.0 - 1.0
    ));
    let counts = &result.diagnostics.rejection_counts;
    assert_eq!(counts.get("NO_CASH"), Some(&1));
    assert_eq!(counts.get("BELOW_TOLERANCE"), Some(&2));
    assert_eq!(result.diagnostics.bars, 4);
    assert_eq!(result.diagnostics.symbols, 1);
    assert_eq!(result.diagnostics.interval, "1d");
}

/// day 1: decide BUY 40.00 (10_000 * 0.4 / 100).
/// day 2: fill 40.00 at 100, fee 4, cash 5_996, equity 9_996. Target 9_996 * 5_995 / 9_996 / 100
///        = 59.95; the change 59.95 - 40.00 is 19.950000000000003 in binary; room is
///        (9_996 * 0.998 - 4_000) / 100.1 = 59.70.
/// day 3: fill 19.95. Last bar: no decision.
#[test]
fn an_increase_off_by_binary_noise_is_filled_without_a_rejection() {
    let quotes = [
        ("A", 1, 100.0, 100.0, 1e9),
        ("A", 2, 100.0, 100.0, 1e9),
        ("A", 3, 100.0, 100.0, 1e9),
    ];
    let weight = 5_995.0 / 9_996.0;
    let weights = [Some(0.4), Some(weight), Some(weight)];
    let result = run(&quotes, &weights, &config()).unwrap();
    let fills: Vec<(i64, f64)> = result
        .trades
        .iter()
        .map(|t| (t.fill.timestamp, t.fill.qty))
        .collect();
    assert_eq!(fills, [(2 * DAY, 40.0), (3 * DAY, 19.95)]);
    assert!(result.rejections.is_empty(), "{:?}", result.rejections);
    assert!(result.diagnostics.rejection_counts.is_empty());
}

/// day 1: decide BUY 59.95 (10_000 * 0.5995 / 100).
/// day 2: fill 59.95 at 100, fee 5.995, cash 3_999.005, equity 9_994.005. Target
///        9_994.005 * 0.4 / 100 = 39.976 -> 39.97; the change 39.97 - 59.95 is
///        -19.980000000000004 in binary.
/// day 3: fill -19.98 on the lot grid, leaving 39.97. Last bar: no decision.
#[test]
fn a_partial_reduction_is_filled_on_the_lot_grid() {
    let quotes = [
        ("A", 1, 100.0, 100.0, 1e9),
        ("A", 2, 100.0, 100.0, 1e9),
        ("A", 3, 100.0, 100.0, 1e9),
    ];
    let weights = [Some(0.5995), Some(0.4), Some(0.4)];
    let result = run(&quotes, &weights, &config()).unwrap();
    let fills: Vec<(i64, f64)> = result
        .trades
        .iter()
        .map(|t| {
            let sign = if t.fill.side == OrderSide::Sell {
                -1.0
            } else {
                1.0
            };
            (t.fill.timestamp, sign * t.fill.qty)
        })
        .collect();
    assert_eq!(fills, [(2 * DAY, 59.95), (3 * DAY, -19.98)]);
    let held: f64 = fills.iter().map(|f| f.1).sum();
    assert!(close(held, 39.97), "{held}");
}

/// Lot 0.00001, `min_notional` 5, fee 10 bps, price 1 throughout.
/// day 1: decide BUY 1000 (10_000 * 0.1). day 2: fill 1000, fee 1, cash 8_999, equity 9_999;
///        target 9_999 * 0.001 / 9_999 = 0.001, so sell 999.999.
/// day 3: fill -999.999, fee 0.999999, held 0.001 (not `0.0009999999999763531`); target 0.
/// day 4: fill -0.001, fee 0.000001: flat, cash 9_998. Days 4 and 5 hold nothing to order.
#[test]
fn an_exit_after_a_large_reduction_ends_flat() {
    let quotes: Vec<Quote> = (1..=6).map(|day| ("A", day, 1.0, 1.0, 1e9)).collect();
    let weights = [
        Some(0.1),
        Some(0.001 / 9_999.0),
        Some(0.0),
        Some(0.0),
        Some(0.0),
        Some(0.0),
    ];
    let frame = panel(&quotes);
    let profile = MarketProfile::from_dict(&json!({
        "market_id": "test", "currency": "USDT", "timezone": "UTC",
        "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
        "allow_short": false, "max_leverage": 1.0,
        "lot_size": 0.00001, "min_notional": 5.0, "taker_fee_bps": 10.0
    }))
    .unwrap();
    let result = run_backtest(
        &BacktestInput {
            panel: &frame,
            weights: &weights,
            profile: &profile,
            config: &config(),
            risk: &RiskConfig::default(),
            instruments: &Instruments::new(),
            sectors: &BTreeMap::new(),
        },
        None,
    )
    .unwrap();
    let fills: Vec<(i64, u64)> = result
        .trades
        .iter()
        .map(|t| {
            let sign = if t.fill.side == OrderSide::Sell {
                -1.0
            } else {
                1.0
            };
            (t.fill.timestamp, (sign * t.fill.qty).to_bits())
        })
        .collect();
    let expected = [
        (2 * DAY, 1_000.0f64.to_bits()),
        (3 * DAY, (-999.999f64).to_bits()),
        (4 * DAY, (-0.001f64).to_bits()),
    ];
    assert_eq!(fills, expected);
    assert!(result.rejections.is_empty(), "{:?}", result.rejections);
    let last = result.equity.last().unwrap();
    assert_eq!(last.positions_value, 0.0);
    assert!(close(last.cash, 9_998.0), "{}", last.cash);
}

#[test]
fn no_fill_happens_on_its_decision_bar() {
    let result = run(&one_symbol(), &all(1.0, 4), &config()).unwrap();
    let decided = result.positions.as_ref().unwrap();
    assert!(!result.trades.is_empty());
    for trade in &result.trades {
        // every fill follows an earlier decision for the same symbol
        assert!(decided
            .iter()
            .any(|p| p.symbol == trade.fill.symbol && p.datetime < trade.fill.timestamp));
        assert!(
            trade.fill.timestamp > DAY,
            "a fill cannot precede the second bar"
        );
    }
}

#[test]
fn the_accounting_identity_holds_on_every_bar() {
    let quotes = [
        one_symbol(),
        vec![
            ("B", 1, 50.0, 50.0, 1e9),
            ("B", 2, 50.0, 45.0, 1e9),
            ("B", 3, 44.0, 52.0, 1e9),
            ("B", 4, 52.0, 51.0, 1e9),
        ],
    ]
    .concat();
    let weights: Vec<Option<f64>> = vec![
        Some(0.5),
        Some(0.0),
        Some(0.7),
        Some(0.7),
        Some(0.4),
        Some(0.9),
        Some(0.0),
        Some(0.0),
    ];
    let result = run(&quotes, &weights, &config()).unwrap();
    let initial = config().initial_cash;
    let mut fees = 0.0;
    let mut realized = 0.0;
    let mut seen = 0;
    for row in &result.equity {
        assert!(close(row.equity, row.cash + row.positions_value));
        assert!(row.drawdown <= 0.0);
        for trade in result
            .trades
            .iter()
            .filter(|t| t.fill.timestamp == row.datetime)
        {
            fees += trade.fill.fee;
            realized += trade.pnl.map_or(0.0, |p| p + trade.fill.fee);
            seen += 1;
        }
    }
    assert_eq!(seen, result.trades.len());
    let last = result.equity.last().unwrap();
    let closed_out = result.trades.last().is_some() && close(last.positions_value, 0.0);
    if closed_out {
        assert!(close(last.equity - initial, realized - fees));
    }
}

#[test]
fn a_sale_funds_a_purchase_on_the_same_bar() {
    let quotes = [
        ("A", 1, 100.0, 100.0, 1e9),
        ("A", 2, 100.0, 100.0, 1e9),
        ("A", 3, 100.0, 100.0, 1e9),
        ("B", 1, 50.0, 50.0, 1e9),
        ("B", 2, 50.0, 50.0, 1e9),
        ("B", 3, 50.0, 50.0, 1e9),
    ];
    // day 1: all in A. day 2: switch to B. Orders decided on day 2 fill on day 3.
    let weights = [
        Some(1.0),
        Some(0.0),
        Some(0.0),
        Some(0.0),
        Some(1.0),
        Some(1.0),
    ];
    let result = run(&quotes, &weights, &config()).unwrap();
    let day3: Vec<_> = result
        .trades
        .iter()
        .filter(|t| t.fill.timestamp == 3 * DAY)
        .collect();
    assert_eq!(day3.len(), 2);
    assert_eq!(day3[0].fill.symbol, "A");
    assert_eq!(day3[0].fill.side, OrderSide::Sell);
    assert!(day3[0].pnl.is_some());
    assert_eq!(day3[1].fill.symbol, "B");
    assert!(day3[1].pnl.is_none());
    assert!(result.equity.iter().all(|r| r.cash >= -1e-9));
}

#[test]
fn data_after_end_does_not_change_the_result() {
    let mut cfg = config();
    cfg.end = Some(3 * DAY);
    let clean = run(&one_symbol()[..3], &all(1.0, 3), &config()).unwrap();
    let mut long = one_symbol();
    long.push(("A", 5, 1.0, 1.0, 1.0));
    let capped = run(&long, &all(1.0, 5), &cfg).unwrap();
    // the last kept bar decides nothing in both runs
    assert_eq!(clean.equity, capped.equity);
    assert_eq!(clean.trades, capped.trades);
}

#[test]
fn nothing_trades_before_start() {
    let mut cfg = config();
    cfg.start = Some(3 * DAY);
    let result = run(&one_symbol(), &all(1.0, 4), &cfg).unwrap();
    assert_eq!(result.equity.len(), 2);
    assert_eq!(result.equity[0].datetime, 3 * DAY);
    // the decision on day 3 fills on day 4
    assert_eq!(result.trades.len(), 1);
    assert_eq!(result.trades[0].fill.timestamp, 4 * DAY);
    assert_eq!(result.equity[0].equity, cfg.initial_cash);
}

#[test]
fn running_twice_gives_identical_results() {
    let a = run(&one_symbol(), &all(0.8, 4), &config()).unwrap();
    let b = run(&one_symbol(), &all(0.8, 4), &config()).unwrap();
    assert_eq!(a, b);
}

#[test]
fn null_and_nan_weights_are_zero_and_infinite_ones_are_refused() {
    let weights = vec![None, Some(f64::NAN), Some(1.0), Some(1.0)];
    let result = run(&one_symbol(), &weights, &config()).unwrap();
    let rows = result.positions.unwrap();
    assert_eq!((rows[0].raw_weight, rows[1].raw_weight), (0.0, 0.0));
    let bad = vec![Some(1.0), Some(f64::INFINITY), Some(1.0), Some(1.0)];
    let err = run(&one_symbol(), &bad, &config()).unwrap_err();
    assert_eq!(err.kind, ErrorKind::AlphaOutput);
    assert!(err.message.contains("row 1"));
}

#[test]
fn a_weight_count_that_does_not_match_the_panel_is_a_data_error() {
    let err = run(&one_symbol(), &all(1.0, 3), &config()).unwrap_err();
    assert_eq!(err.kind, ErrorKind::Data);
    assert!(err.message.contains("3 weights"));
}

fn run_with_risk(
    quotes: &[Quote],
    weights: &[Option<f64>],
    risk: &RiskConfig,
    short: bool,
) -> VtResult<BacktestResult> {
    let frame = panel(quotes);
    run_backtest(
        &BacktestInput {
            panel: &frame,
            weights,
            profile: &profile(short),
            config: &config(),
            risk,
            instruments: &Instruments::new(),
            sectors: &BTreeMap::new(),
        },
        None,
    )
}

#[test]
fn a_stop_loss_exits_inside_the_bar_at_the_stop_level() {
    // Long from bar 2's open at 100. Bar 3 trades down to 90: the 5% stop sits at 95.
    let quotes: Vec<Quote> = vec![
        ("A", 1, 100.0, 100.0, 1e9),
        ("A", 2, 100.0, 100.0, 1e9),
        ("A", 3, 100.0, 92.0, 1e9),
        ("A", 4, 92.0, 92.0, 1e9),
        ("A", 5, 92.0, 92.0, 1e9),
    ];
    let risk = RiskConfig {
        stop_loss_pct: Some(0.05),
        ..RiskConfig::default()
    };
    let result = run_with_risk(&quotes, &all(1.0, 5), &risk, false).unwrap();
    let exit = result
        .trades
        .iter()
        .find(|t| t.fill.reason == ReasonCode::StopLoss)
        .expect("a stop-loss fill");
    assert_eq!(exit.fill.side, OrderSide::Sell);
    assert!(close(exit.fill.price, 95.0), "{}", exit.fill.price);
    assert_eq!(exit.fill.timestamp, 3 * DAY);
    assert!(exit.pnl.unwrap() < 0.0);
    // The alpha still asks for the same side, so the symbol is not bought again.
    let buys = result
        .trades
        .iter()
        .filter(|t| t.fill.side == OrderSide::Buy)
        .count();
    assert_eq!(buys, 1);
    assert_eq!(result.events[0]["type"], "STOP");
    assert_eq!(result.events[0]["reason"], "STOP_LOSS");
}

#[test]
fn the_alpha_letting_go_allows_a_new_entry_after_a_stop() {
    let quotes: Vec<Quote> = vec![
        ("A", 1, 100.0, 100.0, 1e9),
        ("A", 2, 100.0, 100.0, 1e9),
        ("A", 3, 100.0, 92.0, 1e9),
        ("A", 4, 92.0, 92.0, 1e9),
        ("A", 5, 92.0, 92.0, 1e9),
        ("A", 6, 92.0, 92.0, 1e9),
        ("A", 7, 92.0, 92.0, 1e9),
    ];
    let risk = RiskConfig {
        stop_loss_pct: Some(0.05),
        ..RiskConfig::default()
    };
    // The alpha lets go on bar 4 and asks again from bar 5.
    let weights = [
        Some(1.0),
        Some(1.0),
        Some(1.0),
        Some(0.0),
        Some(1.0),
        Some(1.0),
        Some(1.0),
    ];
    let result = run_with_risk(&quotes, &weights, &risk, false).unwrap();
    let buys: Vec<_> = result
        .trades
        .iter()
        .filter(|t| t.fill.side == OrderSide::Buy)
        .collect();
    assert_eq!(buys.len(), 2, "{:?}", result.trades);
    assert_eq!(
        buys[1].fill.timestamp,
        6 * DAY,
        "decided on bar 5, filled on bar 6"
    );
}

#[test]
fn next_bar_stops_exit_at_the_following_open() {
    let quotes: Vec<Quote> = vec![
        ("A", 1, 100.0, 100.0, 1e9),
        ("A", 2, 100.0, 100.0, 1e9),
        ("A", 3, 100.0, 92.0, 1e9),
        ("A", 4, 91.0, 91.0, 1e9),
        ("A", 5, 91.0, 91.0, 1e9),
    ];
    let risk = RiskConfig {
        stop_loss_pct: Some(0.05),
        stop_execution: StopExecution::NextBar,
        ..RiskConfig::default()
    };
    let result = run_with_risk(&quotes, &all(1.0, 5), &risk, false).unwrap();
    let exit = result
        .trades
        .iter()
        .find(|t| t.fill.reason == ReasonCode::StopLoss)
        .expect("a stop-loss fill");
    assert_eq!(exit.fill.timestamp, 4 * DAY);
    assert!(close(exit.fill.price, 91.0), "{}", exit.fill.price);
}

#[test]
fn the_drawdown_breaker_flattens_and_keeps_the_account_flat() {
    let quotes: Vec<Quote> = vec![
        ("A", 1, 100.0, 100.0, 1e9),
        ("A", 2, 100.0, 100.0, 1e9),
        ("A", 3, 100.0, 80.0, 1e9),
        ("A", 4, 80.0, 80.0, 1e9),
        ("A", 5, 80.0, 120.0, 1e9),
        ("A", 6, 120.0, 120.0, 1e9),
    ];
    let risk = RiskConfig {
        max_portfolio_dd_pct: Some(0.15),
        ..RiskConfig::default()
    };
    let result = run_with_risk(&quotes, &all(1.0, 6), &risk, false).unwrap();
    let flatten = result
        .trades
        .iter()
        .find(|t| t.fill.reason == ReasonCode::BreakerFlatten)
        .expect("a flattening fill");
    assert_eq!(flatten.fill.timestamp, 4 * DAY);
    let last = result.equity.last().unwrap();
    assert!(close(last.positions_value, 0.0));
    assert_eq!(last.equity, result.equity[3].equity, "flat after the halt");
    assert!(result
        .events
        .iter()
        .any(|e| e["type"] == "BREAKER" && e["breaker"] == "max_portfolio_dd_pct"));
}

#[test]
fn the_asset_cap_limits_the_position() {
    let quotes: Vec<Quote> = vec![("A", 1, 100.0, 100.0, 1e9), ("A", 2, 100.0, 100.0, 1e9)];
    let risk = RiskConfig {
        max_asset_weight: Some(0.2),
        ..RiskConfig::default()
    };
    let result = run_with_risk(&quotes, &all(1.0, 2), &risk, false).unwrap();
    // 20% of 10_000 at a price of 100 is 20 units; the cap, not the cash, limits the size.
    let qty = result.trades[0].fill.qty;
    assert!(close(qty, 20.0), "qty {qty}");
    let rules = &result.diagnostics.rule_counts;
    assert_eq!(rules.get("ASSET_CAP"), Some(&1));
}

#[test]
fn a_sector_cap_without_sectors_is_a_config_error() {
    let quotes: Vec<Quote> = vec![("A", 1, 100.0, 100.0, 1e9), ("A", 2, 100.0, 100.0, 1e9)];
    let risk = RiskConfig {
        max_sector_weight: Some(0.2),
        ..RiskConfig::default()
    };
    let err = run_with_risk(&quotes, &all(1.0, 2), &risk, false).unwrap_err();
    assert_eq!(err.kind, ErrorKind::Config);
    assert!(err.message.contains("max_sector_weight"));
}

#[test]
fn the_leverage_limit_is_the_smaller_of_profile_and_risk() {
    let frame = panel(&[("A", 1, 100.0, 100.0, 1e9), ("A", 2, 100.0, 100.0, 1e9)]);
    let risk = RiskConfig {
        max_gross_leverage: 0.5,
        ..RiskConfig::default()
    };
    let result = run_backtest(
        &BacktestInput {
            panel: &frame,
            weights: &all(1.0, 2),
            profile: &profile(false),
            config: &config(),
            risk: &risk,
            instruments: &Instruments::new(),
            sectors: &BTreeMap::new(),
        },
        None,
    )
    .unwrap();
    // 10_000 * 0.5 * 0.998 / (100 * 1.001) = 49.85 -> 49.85
    assert!(close(result.trades[0].fill.qty, 49.85));
}

#[test]
fn an_empty_window_is_a_data_error() {
    let mut cfg = config();
    cfg.start = Some(100 * DAY);
    let err = run(&one_symbol(), &all(1.0, 4), &cfg).unwrap_err();
    assert_eq!(err.kind, ErrorKind::Data);
}

#[test]
fn cancellation_stops_the_run() {
    let frame = panel(&one_symbol());
    let token = CancelToken::new();
    token.cancel();
    let err = run_backtest(
        &BacktestInput {
            panel: &frame,
            weights: &all(1.0, 4),
            profile: &profile(false),
            config: &config(),
            risk: &RiskConfig::default(),
            instruments: &Instruments::new(),
            sectors: &BTreeMap::new(),
        },
        Some(&token),
    )
    .unwrap_err();
    assert_eq!(err.kind, ErrorKind::Cancelled);
}

#[test]
fn a_missing_bar_skips_the_symbol_and_records_no_price() {
    // B has no bar on day 2; the order decided on day 1 for B cannot fill on day 2
    let quotes = [
        ("A", 1, 100.0, 100.0, 1e9),
        ("A", 2, 100.0, 100.0, 1e9),
        ("A", 3, 100.0, 100.0, 1e9),
        ("B", 1, 50.0, 50.0, 1e9),
        ("B", 3, 50.0, 50.0, 1e9),
    ];
    let weights = [Some(0.0), Some(0.0), Some(0.0), Some(0.5), Some(0.5)];
    let result = run(&quotes, &weights, &config()).unwrap();
    assert!(result
        .rejections
        .iter()
        .any(|r| r.code == RejectCode::NoPrice && r.datetime == 2 * DAY));
    assert!(result.trades.iter().all(|t| t.fill.timestamp != 2 * DAY));
}

#[test]
fn the_fill_moment_next_close_is_honoured() {
    let mut cfg = config();
    cfg.fill_at = FillAt::NextClose;
    let result = run(&one_symbol(), &all(1.0, 4), &cfg).unwrap();
    assert_eq!(result.trades[0].fill.price, 110.0);
}

#[test]
fn a_short_flip_realizes_average_cost_pnl() {
    let frame = panel(&[
        ("A", 1, 100.0, 100.0, 1e9),
        ("A", 2, 100.0, 100.0, 1e9),
        ("A", 3, 100.0, 100.0, 1e9),
        ("A", 4, 90.0, 90.0, 1e9),
    ]);
    let weights = [Some(0.5), Some(-0.5), Some(-0.5), Some(-0.5)];
    let result = run_backtest(
        &BacktestInput {
            panel: &frame,
            weights: &weights,
            profile: &profile(true),
            config: &config(),
            risk: &RiskConfig::default(),
            instruments: &Instruments::new(),
            sectors: &BTreeMap::new(),
        },
        None,
    )
    .unwrap();
    let sells: Vec<_> = result
        .trades
        .iter()
        .filter(|t| t.fill.side == OrderSide::Sell)
        .collect();
    assert!(
        sells.len() >= 2,
        "a close and a new short: {:?}",
        result.trades
    );
    assert!(sells[0].pnl.is_some());
    assert!(result.equity.last().unwrap().net_exposure < 0.0);
}

#[test]
fn the_summary_states_its_assumptions_and_the_dict_is_json_safe() {
    let result = run(&one_symbol(), &all(1.0, 4), &config()).unwrap();
    let text = result.summary();
    assert!(text.contains("Assumptions: profile test, fills at next open"));
    assert!(text.contains("Look-ahead pre-check: not run."));
    assert!(text.contains("n/a"));
    assert!(text.contains("Too short"));
    let dict = result.to_dict();
    assert!(dict["metrics"]["sharpe_ratio"].is_null());
    assert_eq!(dict["equity"]["equity"].as_array().unwrap().len(), 4);
    assert_eq!(dict["trades"]["symbol"][0], "A");
    assert!(serde_json::to_string(&dict).is_ok());
}

#[test]
fn positions_are_not_recorded_when_switched_off() {
    let mut cfg = config();
    cfg.record_positions = false;
    let result = run(&one_symbol(), &all(1.0, 4), &cfg).unwrap();
    assert!(result.positions.is_none());
    assert!(result.to_dict()["positions"].is_null());
    assert!(!result.diagnostics.rule_counts.is_empty());
}

/// A shorts-allowed profile with the leverage and fee of the leverage bound scenarios.
fn leveraged(max_leverage: f64, fee_bps: f64) -> MarketProfile {
    MarketProfile::from_dict(&json!({
        "market_id": "test", "currency": "USDT", "timezone": "UTC",
        "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
        "allow_short": true, "max_leverage": max_leverage,
        "lot_size": 0.01, "min_notional": 5.0, "taker_fee_bps": fee_bps
    }))
    .unwrap()
}

/// `(leverage, fee in bps)` runs with a risk limit as high as the profile's.
fn run_leveraged(
    quotes: &[Quote],
    weights: &[Option<f64>],
    max_leverage: f64,
    fee_bps: f64,
) -> BacktestResult {
    let frame = panel(quotes);
    let risk = RiskConfig {
        max_gross_leverage: max_leverage,
        ..RiskConfig::default()
    };
    run_backtest(
        &BacktestInput {
            panel: &frame,
            weights,
            profile: &leveraged(max_leverage, fee_bps),
            config: &config(),
            risk: &risk,
            instruments: &Instruments::new(),
            sectors: &BTreeMap::new(),
        },
        None,
    )
    .unwrap()
}

/// Leverage 5, 10 bps, target 5.0, price 100 (Spec 08 section 3.4): the fee of the fill lowers
/// equity, and with it the limit, by 5 units per unit of fee, so the fill is
/// 10_000 * 5 * 0.998 / (100 * (1 + 5 * 0.001)) = 496.517, on the lot grid 496.51 (the rule
/// before this one sent 498.50, gross 49_850 against a limit of 49_750.75).
/// Fee 496.51 * 100 * 0.001 = 49.651; equity 9_950.349; gross 49_651; exposure 4.98993.
#[test]
fn leverage_above_one_keeps_gross_exposure_within_the_limit_on_the_fill_bar() {
    let quotes = [("A", 1, 100.0, 100.0, 1e9), ("A", 2, 100.0, 100.0, 1e9)];
    let result = run_leveraged(&quotes, &all(5.0, 2), 5.0, 10.0);
    assert_eq!(result.trades.len(), 1);
    let fill = &result.trades[0].fill;
    assert!(close(fill.qty, 496.51), "{}", fill.qty);
    assert!(close(fill.fee, 49.651), "{}", fill.fee);
    let row = result.equity.last().unwrap();
    assert!(close(row.equity, 9_950.349), "{}", row.equity);
    assert!(row.gross_exposure <= 5.0, "{}", row.gross_exposure);
    assert!(close(row.gross_exposure, 49_651.0 / 9_950.349));
}

/// Case 2 (fee 0, leverage 1): short 99.80 at 100, then the price goes to 110 and the alpha asks
/// for -2. Day 2 close 110: equity 10_000 - 99.80 * 10 = 9_002, gross 10_978, over the limit. The
/// weight pipeline's gross limit scales -2 to -1 (`GROSS_SCALE`), the target is 9_002 / 110 =
/// 81.8363 short, and the day 3 fill buys back 99.80 - 81.83 = 17.97 at 110 (lot grid). Gross
/// 81.83 * 110 = 9_001.30 against equity 9_002: exposure 0.99992.
#[test]
fn a_target_beyond_the_limit_after_a_price_move_is_scaled_and_reduced() {
    let quotes = [
        ("A", 1, 100.0, 100.0, 1e9),
        ("A", 2, 100.0, 110.0, 1e9),
        ("A", 3, 110.0, 110.0, 1e9),
    ];
    let weights = [Some(-1.0), Some(-2.0), Some(-2.0)];
    let result = run_leveraged(&quotes, &weights, 1.0, 0.0);
    let positions = result.positions.as_ref().unwrap();
    let day2 = positions.iter().find(|p| p.datetime == 2 * DAY).unwrap();
    assert_eq!((day2.raw_weight, day2.target_weight), (-2.0, -1.0));
    assert_eq!(day2.rule, RuleCode::GrossScale);
    let buys: Vec<_> = result
        .trades
        .iter()
        .filter(|t| t.fill.side == OrderSide::Buy)
        .collect();
    assert_eq!(buys.len(), 1, "{:?}", result.trades);
    assert_eq!(buys[0].fill.timestamp, 3 * DAY);
    assert!(close(buys[0].fill.qty, 17.97), "{}", buys[0].fill.qty);
    let row = result.equity.last().unwrap();
    assert!(
        (row.gross_exposure - 0.99992).abs() < 1e-5,
        "{}",
        row.gross_exposure
    );
    assert!(row.gross_exposure <= 1.0);
}

/// Case 1 (10 bps, leverage 1): short 99.70 at 100 (fee 9.97), price 110, weight -1. Day 2 close
/// 110: equity 8_993.03, gross 10_967, so 1_973.97 over. The target 8_993.03 / 110 = 81.75 is sized
/// on equity before the fee of the buy-back, so the day 3 fill buys back 17.95 and a little stays
/// over: gross 81.75 * 110 = 8_992.50 against equity 8_991.0555, exposure 1.00016. Not forced
/// further under the limit (Spec 08 section 4.4).
#[test]
fn a_reduction_after_a_price_move_leaves_only_its_own_fee_over_the_limit() {
    let quotes = [
        ("A", 1, 100.0, 100.0, 1e9),
        ("A", 2, 100.0, 110.0, 1e9),
        ("A", 3, 110.0, 110.0, 1e9),
    ];
    let result = run_leveraged(&quotes, &all(-1.0, 3), 1.0, 10.0);
    let buy = result
        .trades
        .iter()
        .find(|t| t.fill.side == OrderSide::Buy)
        .unwrap();
    assert_eq!(buy.fill.timestamp, 3 * DAY);
    assert!(close(buy.fill.qty, 17.95), "{}", buy.fill.qty);
    let row = result.equity.last().unwrap();
    assert!(
        (row.gross_exposure - 1.00016).abs() < 1e-5,
        "{}",
        row.gross_exposure
    );
}

/// Equity below zero (leverage 1, 10 bps): short 99.70 at 100, the price goes to 300 and equity
/// to -9_949.97. No size meets the bound, every target is zero, and day 3 closes the position
/// in full at 300 (a buy of 99.70); nothing trades after.
#[test]
fn negative_equity_closes_the_position_and_nothing_trades_after() {
    let quotes = [
        ("A", 1, 100.0, 100.0, 1e9),
        ("A", 2, 100.0, 300.0, 1e9),
        ("A", 3, 300.0, 300.0, 1e9),
        ("A", 4, 300.0, 300.0, 1e9),
    ];
    let result = run_leveraged(&quotes, &all(-1.0, 4), 1.0, 10.0);
    assert_eq!(result.trades.len(), 2, "{:?}", result.trades);
    let exit = &result.trades[1].fill;
    assert_eq!(
        (exit.side, exit.timestamp, exit.price),
        (OrderSide::Buy, 3 * DAY, 300.0)
    );
    assert!(close(exit.qty, 99.70), "{}", exit.qty);
    assert_eq!(result.equity.last().unwrap().gross_exposure, 0.0);
}

/// Replay with a duplicated event: a bar delivered twice is refused as a data error, so no run
/// starts on it and no order is sized from a doubled bar.
#[test]
fn a_duplicated_bar_is_refused_not_traded_twice() {
    let mut quotes = one_symbol();
    quotes.push(("A", 2, 100.0, 110.0, 1e9));
    let err = run(&quotes, &all(1.0, 5), &config()).unwrap_err();
    assert_eq!(err.kind, ErrorKind::Data, "{}", err.message);
}

/// Bars after `end` change nothing, diagnostics included: a symbol that exists only after `end`
/// is not counted, and later bars at another spacing do not change the interval (invariant I3).
#[test]
fn bars_after_the_end_change_no_output_not_even_the_diagnostics() {
    let end_config = BacktestConfig {
        end: Some(4 * DAY),
        ..config()
    };
    let before = one_symbol();
    let mut after = one_symbol();
    // B exists only after the end; A gets weekly bars after the end, and there are more of them
    // than the daily gaps before it, so the most common gap of the whole panel is a week.
    after.extend((5..=12).map(|d| ("A", d * 7, 130.0 + d as f64, 130.0 + d as f64, 1e9)));
    after.extend((10..=13).map(|d| ("B", d * 7, 50.0, 50.0, 1e9)));
    let weights = |quotes: &[Quote]| vec![Some(1.0); quotes.len()];

    let clean = run(&before, &weights(&before), &end_config).unwrap();
    let noisy = run(&after, &weights(&after), &end_config).unwrap();

    assert_eq!(clean.diagnostics.symbols, 1);
    assert_eq!(
        noisy.diagnostics.symbols, 1,
        "a symbol after the end is counted"
    );
    assert_eq!(clean.diagnostics.interval, "1d");
    assert_eq!(
        noisy.diagnostics.interval, "1d",
        "bars after the end set the interval"
    );
    assert_eq!(noisy.diagnostics.bars, clean.diagnostics.bars);
    let equity = |r: &BacktestResult| r.equity.iter().map(|e| e.equity).collect::<Vec<_>>();
    assert_eq!(equity(&noisy), equity(&clean));
    assert_eq!(noisy.trades.len(), clean.trades.len());
}
