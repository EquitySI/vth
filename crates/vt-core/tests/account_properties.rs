//! Property tests of the simulated account and the reconciler (Spec 08, section 6).
//!
//! - The accounting identity after random fill sequences.
//! - The mirror test: flipped signs and prices mirrored around the entry give the same PnL.
//!
//! The leverage bound (Spec 08 sections 3.4 and 6) lives in `leverage_bound.rs`; the long-only,
//! `max_leverage` 1 property lives in `crates/vt-core/src/reconciler.rs`.
#![allow(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::panic,
    clippy::indexing_slicing,
    reason = "tests may use them"
)]

use std::sync::Arc;

use proptest::prelude::*;
use serde_json::json;
use vt_core::account::{Account, Prices};
use vt_core::profile::MarketProfile;
use vt_core::sim_account::SimAccount;
use vt_core::types::{Fill, OrderSide, ReasonCode};

const SYMBOLS: [&str; 3] = ["A", "B", "C"];
const BUFFER: f64 = 0.002;
const IDENTITY_TOLERANCE: f64 = 1e-6;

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
}
