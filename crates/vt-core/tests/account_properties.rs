//! Property tests of the simulated account and the reconciler (Spec 08, section 6).
//!
//! - The accounting identity after random fill sequences.
//! - The mirror test: flipped signs and prices mirrored around the entry give the same PnL.
//! - The leverage bound after reconcile and fill at the decision price, with shorts,
//!   `max_leverage` above 1 and raw target weights far above `max_leverage` (not scaled).
//!
//! **Limits of the leverage property.** Spec 08 section 6 (the leverage line) is not met in full;
//! issue #345 holds the open cases.
//!
//! 1. The fee region: the bound is only tested where
//!    `fee_rate * (L * (1 - cash_buffer_pct) - 1) <= cash_buffer_pct`. Outside it the
//!    buying-power rule of Spec 08 section 3.4 does not keep the bound, because the fee paid
//!    lowers equity after the room was used (for example `L = 5`, 10 bps: gross 49,850 against
//!    equity * 5 = 49,750.75).
//! 2. Fixed prices: the prices stay the same across the decisions of a path. When prices move
//!    between decisions the bound can break with equity above zero (the fee of a reduction, the
//!    tolerance band, the size floors, and no forced deleveraging when the target is at or
//!    beyond the held position), and it cannot hold once equity is zero or below.
//!
//! The long-only, `max_leverage` 1 property lives in `crates/vt-core/src/reconciler.rs`.
#![allow(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::panic,
    clippy::indexing_slicing,
    reason = "tests may use them"
)]

use std::collections::BTreeMap;
use std::sync::Arc;

use proptest::prelude::*;
use serde_json::json;
use vt_core::account::{Account, Prices};
use vt_core::profile::MarketProfile;
use vt_core::reconciler::{reconcile, ReconcileConfig};
use vt_core::rules::SymbolRules;
use vt_core::sim_account::SimAccount;
use vt_core::types::{Fill, OrderSide, ReasonCode};

const SYMBOLS: [&str; 3] = ["A", "B", "C"];
const BUFFER: f64 = 0.002;
const IDENTITY_TOLERANCE: f64 = 1e-6;
/// Highest fee the leverage property draws, in basis points (the shipped profiles go to 20).
const MAX_FEE_BPS: f64 = 100.0;

#[derive(Debug)]
struct Market {
    allow_short: bool,
    max_leverage: f64,
    lot_size: f64,
    min_notional: f64,
    fee_bps: f64,
}

fn profile(m: &Market) -> Arc<MarketProfile> {
    Arc::new(
        MarketProfile::from_dict(&json!({
            "market_id": "t", "currency": "USDT", "timezone": "UTC",
            "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
            "allow_short": m.allow_short, "max_leverage": m.max_leverage,
            "lot_size": m.lot_size, "min_notional": m.min_notional,
            "taker_fee_bps": m.fee_bps
        }))
        .unwrap(),
    )
}

fn account(m: &Market, cash: f64) -> SimAccount {
    SimAccount::new(profile(m), cash, Some(m.max_leverage), BUFFER).unwrap()
}

fn fill(symbol: &str, signed_qty: f64, price: f64, fee: f64) -> Fill {
    Fill {
        fill_id: String::new(),
        client_id: String::new(),
        symbol: symbol.to_owned(),
        side: if signed_qty > 0.0 {
            OrderSide::Buy
        } else {
            OrderSide::Sell
        },
        qty: signed_qty.abs(),
        price,
        fee,
        timestamp: 1,
        reason: ReasonCode::Rebalance,
    }
}

fn prices(values: &[f64]) -> Prices {
    SYMBOLS
        .iter()
        .zip(values)
        .map(|(s, p)| ((*s).to_owned(), *p))
        .collect()
}

/// The highest fee rate for which the buying-power rule keeps `gross <= equity * L`.
fn fee_rate_edge(max_leverage: f64) -> f64 {
    let excess = max_leverage * (1.0 - BUFFER) - 1.0;
    if excess <= 0.0 {
        f64::INFINITY
    } else {
        BUFFER / excess
    }
}

/// `true` when `(L, fee)` lies in the tested region.
fn inside_region(max_leverage: f64, fee_bps: f64) -> bool {
    fee_bps * 1e-4 * (max_leverage * (1.0 - BUFFER) - 1.0) <= BUFFER
}

/// The raw weights as targets, not scaled: their gross can be far above `L`, so the buying-power
/// cap of the reconciler alone has to keep the bound.
fn targets(raw: &[f64]) -> BTreeMap<String, f64> {
    SYMBOLS
        .iter()
        .zip(raw)
        .map(|(s, w)| ((*s).to_owned(), *w))
        .collect()
}

/// Runs several decisions at one set of prices, filling every intent at its decision price;
/// returns the worst `gross - equity * L` seen after a decision. The prices stay fixed across the
/// decisions (limit 2 of the module docs; the moving-price cases are in #345).
fn leverage_excess(m: &Market, cash: f64, quotes: &[f64], decisions: &[Vec<f64>]) -> f64 {
    let mut acc = account(m, cash);
    let rules = SymbolRules::from_profile(acc.profile());
    let quotes = prices(quotes);
    let mut worst = f64::NEG_INFINITY;
    for (at, raw) in decisions.iter().enumerate() {
        let (intents, _) = reconcile(
            &targets(raw),
            &quotes,
            &acc,
            &rules,
            &ReconcileConfig::default(),
            i64::try_from(at).unwrap(),
        );
        for intent in &intents {
            let price = quotes[&intent.symbol];
            let fee = acc.profile().taker_fee(intent.delta_qty.abs() * price);
            acc.apply_fill(&fill(&intent.symbol, intent.delta_qty, price, fee));
        }
        let excess = acc.gross(&quotes) - acc.equity(&quotes) * m.max_leverage;
        worst = worst.max(excess);
    }
    worst
}

/// Decision prices of the three symbols and 1 to 4 sets of raw weights in `[-20, 20]`, up to a
/// gross of 60.
fn decisions_strategy(low: f64, high: f64) -> impl Strategy<Value = (Vec<f64>, Vec<Vec<f64>>)> {
    (
        proptest::collection::vec(low..high, SYMBOLS.len()),
        proptest::collection::vec(
            proptest::collection::vec(-20.0f64..20.0, SYMBOLS.len()),
            1..5,
        ),
    )
}

/// `L` in `[1, 10]` and a fee from 0 up to the region's edge (at most `MAX_FEE_BPS`).
fn market_strategy() -> impl Strategy<Value = Market> {
    (1.0f64..10.0, 0.0f64..=1.0, any::<bool>()).prop_map(|(max_leverage, share, allow_short)| {
        let edge_bps = (fee_rate_edge(max_leverage) * 1e4).min(MAX_FEE_BPS);
        Market {
            allow_short,
            max_leverage,
            lot_size: 0.01,
            min_notional: 5.0,
            fee_bps: share * edge_bps,
        }
    })
}

proptest! {
    /// `equity - initial_cash = realized_pnl + unrealized_pnl - fees_paid` within `1e-6` of
    /// equity after every fill of a random sequence (Spec 08, sections 3.5 and 6). The sum of
    /// `apply_fill` returns (realized net of fee) agrees too.
    #[test]
    fn the_accounting_identity_holds_after_random_fills(
        cash in 1_000.0f64..1_000_000.0,
        fee_bps in 0.0f64..20.0,
        fills in proptest::collection::vec(
            (0usize..3, -100.0f64..100.0, 1.0f64..1_000.0, proptest::collection::vec(1.0f64..1_000.0, 3)),
            1..40,
        ),
    ) {
        let m = Market { allow_short: true, max_leverage: 1.0, lot_size: 0.01, min_notional: 0.0, fee_bps };
        let mut acc = account(&m, cash);
        let mut returned = 0.0;
        for (symbol, qty, price, marks) in fills {
            let qty = (qty * 100.0).round() / 100.0;
            if qty == 0.0 {
                continue;
            }
            let fee = acc.profile().taker_fee(qty.abs() * price);
            returned += acc.apply_fill(&fill(SYMBOLS[symbol], qty, price, fee));
            let marks = prices(&marks);
            let equity = acc.equity(&marks);
            let identity = acc.realized_pnl() + acc.unrealized_pnl(&marks) - acc.fees_paid();
            let tolerance = IDENTITY_TOLERANCE * equity.abs().max(1.0);
            prop_assert!(
                (equity - cash - identity).abs() <= tolerance,
                "equity {equity} - cash {cash} != {identity}"
            );
            prop_assert!(
                (returned - (acc.realized_pnl() - acc.fees_paid())).abs() <= tolerance,
                "apply_fill returns {returned}"
            );
            prop_assert!((equity - (acc.cash() + acc.positions_value(&marks))).abs() <= tolerance);
        }
    }

    /// Flipping the sign of every trade and mirroring every price around the entry price
    /// (`p' = 2 * entry - p`) gives the same realized and unrealized PnL, at every step,
    /// including flips through zero (Spec 08, section 6). Fees are zero, because a fee is a
    /// share of the traded value and the mirrored values differ.
    #[test]
    fn mirrored_trades_and_prices_give_the_same_pnl(
        entry in 10.0f64..1_000.0,
        first in 0.01f64..100.0,
        trades in proptest::collection::vec((-100.0f64..100.0, 0.2f64..1.8, 0.2f64..1.8), 0..30),
    ) {
        let m = Market { allow_short: true, max_leverage: 1.0, lot_size: 0.01, min_notional: 0.0, fee_bps: 0.0 };
        let mut long = account(&m, 100_000.0);
        let mut short = account(&m, 100_000.0);
        long.apply_fill(&fill("A", first, entry, 0.0));
        short.apply_fill(&fill("A", -first, entry, 0.0));
        for (qty, at, mark) in trades {
            let qty = (qty * 100.0).round() / 100.0;
            if qty != 0.0 {
                long.apply_fill(&fill("A", qty, entry * at, 0.0));
                short.apply_fill(&fill("A", -qty, 2.0 * entry - entry * at, 0.0));
            }
            let price = entry * mark;
            let up: Prices = [("A".to_owned(), price)].into();
            let down: Prices = [("A".to_owned(), 2.0 * entry - price)].into();
            let scale = 1e-9 * (1.0 + entry * 100.0 * 30.0);
            prop_assert!((long.realized_pnl() - short.realized_pnl()).abs() <= scale,
                "realized {} vs {}", long.realized_pnl(), short.realized_pnl());
            prop_assert!((long.unrealized_pnl(&up) - short.unrealized_pnl(&down)).abs() <= scale,
                "unrealized {} vs {}", long.unrealized_pnl(&up), short.unrealized_pnl(&down));
            prop_assert!((long.position_qty("A") + short.position_qty("A")).abs() <= 1e-9);
        }
    }

    /// Gross exposure never exceeds `equity * max_leverage` after reconcile and fill at the
    /// decision price, over several decisions (opening, adding, reducing and flipping), with
    /// shorts on or off and target weights up to 20 per symbol, far above `L`. Only inside the
    /// fee region and at fixed prices (the two limits of the module docs, and #345).
    #[test]
    fn gross_stays_within_equity_times_leverage(
        m in market_strategy(),
        (quotes, decisions) in decisions_strategy(1.0, 500.0),
    ) {
        prop_assert!(inside_region(m.max_leverage, m.fee_bps));
        let excess = leverage_excess(&m, 10_000.0, &quotes, &decisions);
        prop_assert!(excess <= 1e-6, "gross above equity * {} by {excess}", m.max_leverage);
    }

    /// The same bound for the size rules, fee and leverage of every shipped profile
    /// (`vector_trading/profiles/*.yaml`), each with cash and prices of its market's scale.
    #[test]
    fn gross_stays_within_equity_times_leverage_on_the_shipped_profiles(
        which in 0usize..6,
        (quotes, decisions) in decisions_strategy(1.0, 5.0),
    ) {
        let (m, cash, price_scale) = shipped(which);
        prop_assert!(inside_region(m.max_leverage, m.fee_bps));
        let quotes: Vec<f64> = quotes.iter().map(|q| q * price_scale).collect();
        let excess = leverage_excess(&m, cash, &quotes, &decisions);
        prop_assert!(excess <= 1e-6 * cash, "profile {which}: excess {excess}");
    }
}

/// `(market, initial cash, price scale)` of the shipped profiles: binance_spot, binance_perp,
/// vn_futures_vn30, vn_stock_hose, vn_stock_hnx, vn_stock_upcom.
fn shipped(which: usize) -> (Market, f64, f64) {
    let rows = [
        (false, 1.0, 0.00001, 5.0, 10.0, 10_000.0, 100.0),
        (true, 3.0, 0.001, 5.0, 5.0, 10_000.0, 100.0),
        (true, 5.0, 1.0, 0.0, 0.5, 10_000_000_000.0, 100_000_000.0),
        (false, 1.0, 100.0, 0.0, 15.0, 1_000_000_000.0, 20_000.0),
        (false, 1.0, 100.0, 0.0, 15.0, 1_000_000_000.0, 20_000.0),
        (false, 1.0, 100.0, 0.0, 20.0, 1_000_000_000.0, 20_000.0),
    ];
    let (allow_short, max_leverage, lot_size, min_notional, fee_bps, cash, scale) = rows[which];
    let market = Market {
        allow_short,
        max_leverage,
        lot_size,
        min_notional,
        fee_bps,
    };
    (market, cash, scale)
}

/// The edge itself: `L = 5`, the fee exactly at `b / (L * (1 - b) - 1)`, one symbol asked for
/// the full leverage from flat (the case that stresses the buying power most).
#[test]
fn gross_stays_within_the_bound_on_the_edge_of_the_region() {
    let fee_bps = fee_rate_edge(5.0) * 1e4;
    let m = Market {
        allow_short: true,
        max_leverage: 5.0,
        lot_size: 0.01,
        min_notional: 5.0,
        fee_bps,
    };
    assert!(inside_region(m.max_leverage, m.fee_bps));
    for raw in [[5.0, 0.0, 0.0], [-5.0, 0.0, 0.0], [2.5, -2.5, 0.0]] {
        let excess = leverage_excess(&m, 10_000.0, &[100.0, 50.0, 10.0], &[raw.to_vec()]);
        assert!(excess <= 1e-6, "{raw:?}: excess {excess}");
    }
}
