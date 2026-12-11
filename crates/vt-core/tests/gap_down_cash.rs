//! A rotation whose sale fills below the decision price never leaves a spot long-only account
//! with negative cash (Spec 08 section 3.4, Spec 10 section 4.3, invariant I5).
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
use vt_core::panel::datetime_series;
use vt_core::profile::MarketProfile;
use vt_core::risk::config::RiskConfig;
use vt_core::rules::Instruments;
use vt_core::sim::config::BacktestConfig;
use vt_core::sim::ledger::{run_backtest, BacktestInput};
use vt_core::sim::result::BacktestResult;
use vt_core::types::{FillAt, OrderSide, RejectCode};

const DAY: i64 = 86_400 * 1_000_000_000;
const DAYS: i64 = 8;

/// A and B are flat at 100 until day 5. A opens day 6 at `a_gap` and stays there; B stays at 100.
/// The weights hold A through day 4 and rotate into B on day 5's close, so the sale of A fills
/// on day 6 at the gap price, not at the price the reconciler sized the purchase of B with.
fn rotation(a_gap: f64) -> (DataFrame, Vec<Option<f64>>) {
    let mut rows = Vec::new();
    for symbol in ["A", "B"] {
        for day in 1..=DAYS {
            let price = if symbol == "A" && day >= 6 {
                a_gap
            } else {
                100.0
            };
            let weight = match (symbol, day) {
                ("A", d) if d < 5 => 1.0,
                ("B", d) if d >= 5 => 1.0,
                _ => 0.0,
            };
            rows.push((symbol, day, price, weight));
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
            Series::new("high".into(), col(|r| r.2)).into(),
            Series::new("low".into(), col(|r| r.2)).into(),
            Series::new("close".into(), col(|r| r.2)).into(),
            Series::new("volume".into(), vec![1e9; rows.len()]).into(),
        ],
    )
    .unwrap();
    (frame, rows.iter().map(|r| Some(r.3)).collect())
}

fn run(a_gap: f64, fill_at: FillAt) -> BacktestResult {
    let (frame, weights) = rotation(a_gap);
    let profile = MarketProfile::from_dict(&json!({
        "market_id": "test", "currency": "USDT", "timezone": "UTC",
        "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
        "allow_short": false, "max_leverage": 1.0,
        "lot_size": 0.01, "min_notional": 5.0, "taker_fee_bps": 10.0
    }))
    .unwrap();
    let config = BacktestConfig {
        slippage_bps: 0.0,
        check: false,
        fill_at,
        ..BacktestConfig::default()
    };
    run_backtest(
        &BacktestInput {
            panel: &frame,
            weights: &weights,
            profile: &profile,
            config: &config,
            risk: &RiskConfig::default(),
            instruments: &Instruments::new(),
            sectors: &BTreeMap::new(),
        },
        None,
    )
    .unwrap()
}

fn close(a: f64, b: f64) -> bool {
    (a - b).abs() < 1e-6
}

/// Day 1: decide BUY A 99.70 (10_000 * 0.998 / (100 * 1.001) = 99.7003, lot 0.01).
/// Day 2: fill at 100, fee 9.97, cash 10_000 - 9_970 - 9.97 = 20.03, equity 9_990.03.
/// Day 5: decide SELL A 99.70 and BUY B. In the reconciler's copy the sale fills at 100:
///        cash 20.03 + 9_970 - 9.97 = 9_980.06, room 9_980.06 * 0.998 = 9_960.0988, B
///        9_960.0988 / (100 * 1.001) = 99.5004 -> 99.50, `NO_CASH` for the wanted 99.90.
/// Day 6: A opens at 90, the sale brings 99.70 * 90 = 8_973, fee 8.973, cash 8_984.057. The
///        purchase of B was sized with 9_980.06 of cash. The account now affords
///        8_984.057 * 0.998 / (100 * 1.001) = 89.5712 -> 89.57: cash 8_984.057 - 8_957 - 8.957
///        = 18.10. Without the check B is bought in full: 8_984.057 - 9_950 - 9.95 = -975.893.
#[test]
fn a_purchase_funded_by_a_sale_that_gapped_down_is_cut_to_the_cash_left() {
    let result = run(90.0, FillAt::NextOpen);

    let cash: Vec<f64> = result.equity.iter().map(|r| r.cash).collect();
    assert!(
        cash.iter().all(|c| *c >= 0.0),
        "cash must never be negative, got {cash:?}"
    );
    let day6: Vec<_> = result
        .trades
        .iter()
        .filter(|t| t.fill.timestamp == 6 * DAY)
        .collect();
    let sold = &day6[0].fill;
    assert_eq!(
        (sold.symbol.as_str(), sold.side, sold.qty),
        ("A", OrderSide::Sell, 99.7)
    );
    assert!(close(sold.price, 90.0));
    let bought = &day6[1].fill;
    assert_eq!((bought.symbol.as_str(), bought.side), ("B", OrderSide::Buy));
    assert!(close(bought.qty, 89.57), "bought {}", bought.qty);
    assert!(close(cash[5], 18.1), "cash after day 6 is {}", cash[5]);
    let cut: Vec<_> = result
        .rejections
        .iter()
        .filter(|r| r.datetime == 6 * DAY && r.code == RejectCode::NoCash)
        .collect();
    assert_eq!(cut.len(), 1);
    assert!(close(cut[0].wanted_qty, 99.5) && close(cut[0].allowed_qty, 89.57));
}

/// With no gap the sale fills where the reconciler assumed, and the purchase is not cut again:
/// day 6 buys the 99.50 of day 5's decision at day 6's open of 100.
#[test]
fn without_a_gap_the_purchase_is_the_one_that_was_sized() {
    let result = run(100.0, FillAt::NextOpen);

    let bought = result
        .trades
        .iter()
        .find(|t| t.fill.timestamp == 6 * DAY && t.fill.symbol == "B")
        .unwrap();
    assert!(close(bought.fill.qty, 99.5), "bought {}", bought.fill.qty);
    assert!(result.equity.iter().all(|r| r.cash >= 0.0));
}

/// Filling at the next close is the same rule.
#[test]
fn a_gap_down_sale_at_the_next_close_is_cut_the_same_way() {
    let result = run(90.0, FillAt::NextClose);

    assert!(result.equity.iter().all(|r| r.cash >= 0.0));
    let bought = result.trades.iter().find(|t| t.fill.symbol == "B").unwrap();
    assert!(close(bought.fill.qty, 89.57), "bought {}", bought.fill.qty);
}
