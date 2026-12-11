//! The leverage bound of the buying-power rule (Spec 08 sections 3.4 and 6, Spec 20 I5).
//!
//! The property, after the fills at the decision price of one `reconcile`:
//!
//! - `gross' <= max(equity' * max_leverage, gross)`: a decision never takes an account further
//!   over its limit than it was.
//! - `gross' <= equity' * max_leverage` when the account was at or under the limit before the
//!   decision, while `max_leverage * fee_rate < 1`.
//!
//! The reconciler does not bring an account back under the limit because a price moved it over
//! (Spec 08 section 4.4); the named tests below hold the three cases of that decision.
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
use vt_core::types::{Fill, OrderIntent, OrderSide, ReasonCode, Rejection};

const SYMBOLS: [&str; 3] = ["A", "B", "C"];
/// Relative slack for the float error of the sums behind `gross` and `equity`.
const REL: f64 = 1e-9;

#[derive(Debug, Clone)]
struct Market {
    allow_short: bool,
    max_leverage: f64,
    lot_size: f64,
    min_notional: f64,
    fee_bps: f64,
    buffer: f64,
}

fn profile(m: &Market) -> Arc<MarketProfile> {
    Arc::new(
        MarketProfile::from_dict(&json!({
            "market_id": "t", "currency": "USDT", "timezone": "UTC",
            "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
            "allow_short": m.allow_short, "max_leverage": m.max_leverage.max(1.0),
            "lot_size": m.lot_size, "min_notional": m.min_notional,
            "taker_fee_bps": m.fee_bps
        }))
        .unwrap(),
    )
}

fn account(m: &Market, cash: f64) -> SimAccount {
    SimAccount::new(profile(m), cash, Some(m.max_leverage), m.buffer).unwrap()
}

fn config(m: &Market) -> ReconcileConfig {
    ReconcileConfig {
        cash_buffer_pct: m.buffer,
        ..ReconcileConfig::default()
    }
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

fn targets(raw: &[f64]) -> BTreeMap<String, f64> {
    SYMBOLS
        .iter()
        .zip(raw)
        .map(|(s, w)| ((*s).to_owned(), *w))
        .collect()
}

/// One decision at `quotes`, every intent filled at its decision price with the profile's fee.
fn decide(
    m: &Market,
    acc: &mut SimAccount,
    quotes: &Prices,
    wanted: &BTreeMap<String, f64>,
) -> (Vec<OrderIntent>, Vec<Rejection>) {
    let rules = SymbolRules::from_profile(acc.profile());
    let (intents, rejections) = reconcile(wanted, quotes, acc, &rules, &config(m), 1);
    for intent in &intents {
        let price = quotes[&intent.symbol];
        let fee = acc.profile().taker_fee(intent.delta_qty.abs() * price);
        acc.apply_fill(&fill(&intent.symbol, intent.delta_qty, price, fee));
    }
    (intents, rejections)
}

/// A one-symbol market with the lot and minimum notional of the issue's example.
fn market(max_leverage: f64, fee_bps: f64, buffer: f64, allow_short: bool) -> Market {
    Market {
        allow_short,
        max_leverage,
        lot_size: 0.01,
        min_notional: 5.0,
        fee_bps,
        buffer,
    }
}

fn one(symbol: &str, value: f64) -> BTreeMap<String, f64> {
    BTreeMap::from([(symbol.to_owned(), value)])
}

fn quote(symbol: &str, price: f64) -> Prices {
    Prices::from([(symbol.to_owned(), price)])
}

/// Cash 10_000, leverage 5, 10 bps, buffer 0.002, target 5.0, price 100, lot 0.01.
///
/// Buying power 10_000 * 5 * 0.998 = 49_900 is spent at `100 * (1 + 5 * 0.001)` per unit, so the
/// decision is 496.51 (49_900 / 100.5 = 496.517, on the lot grid). The fee 49.651 lowers equity
/// to 9_950.349 and the limit to 49_751.745; the gross 49_651 is under it by 100.745, more than
/// the buffer share `0.002 * 49_751.745 = 99.50`. The old rule sent 498.50: gross 49_850 against
/// a limit of 49_750.75.
#[test]
fn the_issue_example_stays_within_the_limit() {
    let m = market(5.0, 10.0, 0.002, true);
    let mut acc = account(&m, 10_000.0);
    let quotes = quote("A", 100.0);
    let (intents, rejections) = decide(&m, &mut acc, &quotes, &one("A", 5.0));
    assert_eq!(intents.len(), 1);
    assert!(
        (intents[0].delta_qty - 496.51).abs() < 1e-9,
        "{}",
        intents[0].delta_qty
    );
    assert_eq!(rejections.len(), 1, "{rejections:?}");
    let (gross, equity) = (acc.gross(&quotes), acc.equity(&quotes));
    assert!((gross - 49_651.0).abs() < 1e-6, "{gross}");
    assert!((equity - 9_950.349).abs() < 1e-6, "{equity}");
    assert!(gross <= equity * 5.0, "gross {gross} over {}", equity * 5.0);
    assert!(equity * 5.0 - gross >= 0.002 * equity * 5.0);
}

/// The short side of the same case.
#[test]
fn the_issue_example_stays_within_the_limit_for_a_short() {
    let m = market(5.0, 10.0, 0.002, true);
    let mut acc = account(&m, 10_000.0);
    let quotes = quote("A", 100.0);
    let (intents, _) = decide(&m, &mut acc, &quotes, &one("A", -5.0));
    assert!((intents[0].delta_qty + 496.51).abs() < 1e-9);
    assert!(acc.gross(&quotes) <= acc.equity(&quotes) * 5.0);
}

/// Case 1, a reduction after a price move (leverage 1, 10 bps): short 99.70 at 100, price 110,
/// target -1. Equity 8_993.03, gross 10_967, 1_973.97 over. The buy-back is sized on equity before
/// its own fee, so a little stays over; the decision is not asked to close that gap.
#[test]
fn a_reduction_after_a_price_move_cuts_the_excess_down_to_its_own_fee() {
    let m = market(1.0, 10.0, 0.002, true);
    let mut acc = account(&m, 10_000.0);
    acc.apply_fill(&fill("A", -99.70, 100.0, 9.97));
    let quotes = quote("A", 110.0);
    let before = acc.gross(&quotes) - acc.equity(&quotes);
    assert!((before - 1_973.97).abs() < 1e-6, "{before}");
    let (intents, _) = decide(&m, &mut acc, &quotes, &one("A", -1.0));
    assert_eq!(intents.len(), 1);
    assert!(intents[0].delta_qty > 0.0, "a buy-back");
    let after = acc.gross(&quotes) - acc.equity(&quotes);
    assert!(
        after > 0.0 && after < 2.0,
        "over by {after}, was over by {before}"
    );
}

/// Case 2, no cut when over the bound (leverage 1, fee 0): short 99.80 at 100, price 110, target
/// -2, which is beyond the held size. The bare reconciler records `NO_CASH` and does not trade.
/// The weight pipeline's gross limit caps such a target before it gets here (Spec 09 step 7).
#[test]
fn a_target_beyond_the_held_size_over_the_limit_trades_nothing() {
    let m = market(1.0, 0.0, 0.002, true);
    let mut acc = account(&m, 10_000.0);
    acc.apply_fill(&fill("A", -99.80, 100.0, 0.0));
    let quotes = quote("A", 110.0);
    let gross_before = acc.gross(&quotes);
    assert!(gross_before > acc.equity(&quotes));
    let (intents, rejections) = decide(&m, &mut acc, &quotes, &one("A", -2.0));
    assert!(intents.is_empty(), "{intents:?}");
    assert_eq!(rejections.len(), 1, "{rejections:?}");
    assert_eq!(rejections[0].code.to_string(), "NO_CASH");
    assert_eq!(acc.gross(&quotes), gross_before);
}

/// Equity at or below zero: no position size meets the bound, so every target is zero and the
/// position is closed in full (exits are exempt from the band and the minimums).
#[test]
fn with_equity_at_or_below_zero_the_position_is_closed() {
    let m = market(1.0, 10.0, 0.002, true);
    let mut acc = account(&m, 10_000.0);
    acc.apply_fill(&fill("A", -99.70, 100.0, 9.97));
    let quotes = quote("A", 300.0);
    assert!(acc.equity(&quotes) < 0.0);
    let (intents, _) = decide(&m, &mut acc, &quotes, &one("A", -1.0));
    assert_eq!(intents.len(), 1, "{intents:?}");
    assert!((intents[0].delta_qty - 99.70).abs() < 1e-9);
    assert_eq!(acc.position_qty("A"), 0.0);
    assert_eq!(acc.gross(&quotes), 0.0);
}

/// Replay: the same fills applied twice to two accounts give equal positions and P&L; a decision
/// taken on a replayed account gives the same intents as on the original.
#[test]
fn a_replay_of_the_same_decisions_gives_the_same_account() {
    let m = market(5.0, 10.0, 0.002, true);
    let steps = [
        ([100.0, 50.0, 10.0], [5.0, -2.0, 1.0]),
        ([110.0, 45.0, 12.0], [5.0, -2.0, 1.0]),
        ([90.0, 55.0, 9.0], [-3.0, 4.0, 0.0]),
    ];
    let run = || {
        let mut acc = account(&m, 10_000.0);
        let mut log = Vec::new();
        for (quotes, raw) in steps {
            let (intents, _) = decide(&m, &mut acc, &prices(&quotes), &targets(&raw));
            log.push(intents);
        }
        (acc, log)
    };
    let (first, first_log) = run();
    let (second, second_log) = run();
    assert_eq!(first_log, second_log);
    let last = prices(&steps[2].0);
    for s in SYMBOLS {
        assert_eq!(
            first.position_qty(s).to_bits(),
            second.position_qty(s).to_bits()
        );
    }
    assert_eq!(
        first.equity(&last).to_bits(),
        second.equity(&last).to_bits()
    );
    assert_eq!(
        first.realized_pnl().to_bits(),
        second.realized_pnl().to_bits()
    );
    assert!(first.gross(&last) <= first.equity(&last).max(0.0) * 5.0 * (1.0 + REL));
}

/// Replay with a redelivered decision on one symbol: the same bar and target a second time (a
/// duplicated event) trades nothing and leaves the position and equity as they were. With
/// several symbols a decision is not a fixed point (the room freed by a fee goes to a later
/// symbol); the account keeps no pending orders and recomputes from its state (Spec 08, 4.4).
#[test]
fn a_redelivered_decision_on_one_symbol_changes_nothing() {
    let m = market(5.0, 10.0, 0.002, true);
    let quotes = quote("A", 100.0);
    let wanted = one("A", 5.0);
    let mut acc = account(&m, 10_000.0);
    let (first, _) = decide(&m, &mut acc, &quotes, &wanted);
    assert_eq!(first.len(), 1);
    let (position, equity) = (acc.position_qty("A"), acc.equity(&quotes));
    let (again, rejections) = decide(&m, &mut acc, &quotes, &wanted);
    assert!(again.is_empty(), "{again:?}");
    assert_eq!(rejections.len(), 1, "{rejections:?}");
    assert_eq!(acc.position_qty("A").to_bits(), position.to_bits());
    assert_eq!(acc.equity(&quotes).to_bits(), equity.to_bits());
}

fn market_strategy() -> impl Strategy<Value = Market> {
    (
        prop_oneof![0.5f64..2.0, 2.0f64..10.0, 10.0f64..125.0],
        0.0f64..100.0,
        0.0f64..0.01,
        prop_oneof![Just(0.01f64), Just(0.00001f64)],
        prop_oneof![Just(0.0f64), Just(5.0f64)],
        any::<bool>(),
    )
        .prop_map(
            |(max_leverage, fee_bps, buffer, lot_size, min_notional, allow_short)| {
                // `max_leverage * fee_rate < 1`: the fee of a reduction frees more than it costs.
                let fee_bps = fee_bps.min(0.9e4 / max_leverage);
                Market {
                    allow_short,
                    max_leverage,
                    lot_size,
                    min_notional,
                    fee_bps,
                    buffer,
                }
            },
        )
}

/// Two decisions, one from flat at `quotes` and one after every price moved by `moves`, with raw
/// targets (not scaled); checks the property after each. Returns the first violation.
fn check_two_decisions(
    m: &Market,
    cash: f64,
    quotes: &[f64],
    moves: &[f64],
    first: &[f64],
    second: &[f64],
) -> Result<(), String> {
    let mut acc = account(m, cash);
    let moved: Vec<f64> = quotes.iter().zip(moves).map(|(q, k)| q * k).collect();
    for (at, (raw, level)) in [(first, quotes), (second, &moved[..])]
        .into_iter()
        .enumerate()
    {
        let level = prices(level);
        let gross0 = acc.gross(&level);
        let started_within = gross0 <= acc.equity(&level) * m.max_leverage;
        decide(m, &mut acc, &level, &targets(raw));
        let (gross, equity) = (acc.gross(&level), acc.equity(&level));
        let limit = equity * m.max_leverage;
        if gross > limit.max(gross0) * (1.0 + REL) {
            return Err(format!(
                "decision {at}: gross {gross} above max({limit}, {gross0}) for {m:?}"
            ));
        }
        if started_within && gross > limit * (1.0 + REL) {
            return Err(format!(
                "decision {at}: gross {gross} above the limit {limit} for {m:?}"
            ));
        }
    }
    Ok(())
}

/// `(market, initial cash, price scale)` of the shipped profiles (`vector_trading/profiles/*.yaml`):
/// binance_spot, binance_perp, vn_futures_vn30, vn_stock_hose, vn_stock_hnx, vn_stock_upcom.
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
        buffer: 0.002,
    };
    (market, cash, scale)
}

proptest! {
    /// Two decisions: one from flat at `quotes`, one after every price moved by a random factor
    /// (which can put the account over its limit, or its equity below zero). After each:
    /// `gross' <= max(equity' * L, gross)`, and `gross' <= equity' * L` from an account that was
    /// at or under the limit. Targets are raw, up to 20 per symbol, far above `L`.
    #[test]
    fn a_decision_never_ends_further_over_the_limit_than_it_began(
        m in market_strategy(),
        quotes in proptest::collection::vec(1.0f64..500.0, SYMBOLS.len()),
        moves in proptest::collection::vec(0.2f64..3.0, SYMBOLS.len()),
        first in proptest::collection::vec(-20.0f64..20.0, SYMBOLS.len()),
        second in proptest::collection::vec(-20.0f64..20.0, SYMBOLS.len()),
    ) {
        check_two_decisions(&m, 10_000.0, &quotes, &moves, &first, &second)
            .map_err(TestCaseError::fail)?;
    }

    /// The same property for the size rules, fee and leverage of every shipped profile, each
    /// with cash and prices of its market's scale.
    #[test]
    fn the_shipped_profiles_hold_the_same_bound(
        which in 0usize..6,
        quotes in proptest::collection::vec(1.0f64..5.0, SYMBOLS.len()),
        moves in proptest::collection::vec(0.2f64..3.0, SYMBOLS.len()),
        first in proptest::collection::vec(-20.0f64..20.0, SYMBOLS.len()),
        second in proptest::collection::vec(-20.0f64..20.0, SYMBOLS.len()),
    ) {
        let (m, cash, scale) = shipped(which);
        let quotes: Vec<f64> = quotes.iter().map(|q| q * scale).collect();
        check_two_decisions(&m, cash, &quotes, &moves, &first, &second)
            .map_err(TestCaseError::fail)?;
    }
}
