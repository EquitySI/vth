//! The reconciler: allowed target weights to order quantities (Spec 08, section 4).
//!
//! A pure function of targets, decision prices, the account, the symbol rules and two settings.
//! It keeps no state: every bar it starts from the real account state.

use std::collections::{BTreeMap, BTreeSet};

use crate::account::{Account, Prices};
use crate::rules::{SymbolRules, TradingRules};
use crate::types::{DateTimeNs, Fill, OrderIntent, OrderSide, ReasonCode, RejectCode, Rejection};

/// Relative tolerance of [`round_toward_zero`] (times the step).
const ROUND_EPS: f64 = 1e-9;

/// The two settings the reconciler reads (also fields of `BacktestConfig`).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct ReconcileConfig {
    /// Skip a change smaller than this fraction of equity.
    pub rebalance_tolerance_pct: f64,
    /// Fraction of equity kept unused when sizing.
    pub cash_buffer_pct: f64,
}

impl Default for ReconcileConfig {
    fn default() -> Self {
        ReconcileConfig {
            rebalance_tolerance_pct: 0.0025,
            cash_buffer_pct: 0.002,
        }
    }
}

/// `sign(x) * floor(|x| / step) * step`, with `1e-9 * step` of tolerance so that `0.3000000001`
/// does not become `0.2`. The only quantity-rounding function in the code base.
pub fn round_toward_zero(x: f64, step: f64) -> f64 {
    if !(step.is_finite() && step > 0.0) || !x.is_finite() {
        return x;
    }
    let units = ((x.abs() / step) + ROUND_EPS).floor();
    let rounded = clean(units * step, step);
    if x < 0.0 {
        -rounded
    } else {
        rounded
    }
}

/// Removes the binary noise of `units * step` (`3 * 0.1` is `0.30000000000000004`) by rounding to
/// the decimals of `step`. Steps that are not decimal fractions keep the product as it is.
fn clean(product: f64, step: f64) -> f64 {
    for decimals in 0..=12 {
        let scale = libm::pow(10.0, f64::from(decimals));
        let scaled = step * scale;
        if (scaled - scaled.round()).abs() <= 1e-9 * scaled.max(1.0) {
            return (product * scale).round() / scale;
        }
    }
    product
}

/// A quantity change of one symbol that survived the filters.
struct Trade {
    symbol: String,
    delta: f64,
    price: f64,
    rules: TradingRules,
}

fn rejection(
    at: DateTimeNs,
    symbol: &str,
    wanted: f64,
    allowed: f64,
    code: RejectCode,
) -> Rejection {
    Rejection {
        datetime: at,
        symbol: symbol.to_owned(),
        wanted_qty: wanted,
        allowed_qty: allowed,
        code,
    }
}

fn side_of(qty: f64) -> OrderSide {
    if qty >= 0.0 {
        OrderSide::Buy
    } else {
        OrderSide::Sell
    }
}

/// Applies a trade at the decision price on the working copy of the account.
fn simulate_fill<A: Account>(copy: &mut A, symbol: &str, qty: f64, price: f64, at: DateTimeNs) {
    let abs_qty = qty.abs();
    let fee = copy.profile().taker_fee(abs_qty * price);
    copy.apply_fill(&Fill {
        fill_id: String::new(),
        client_id: String::new(),
        symbol: symbol.to_owned(),
        side: side_of(qty),
        qty: abs_qty,
        price,
        fee,
        timestamp: at,
        reason: ReasonCode::Rebalance,
    });
}

/// Turns target weights into order intents and rejections.
///
/// `targets` holds the allowed weight per symbol (a missing symbol means `0.0`); `prices` holds
/// the raw decision price of each symbol that has a bar. Returns the intents, reductions first and
/// each group sorted by symbol, and the rejections in processing order.
pub fn reconcile<A: Account + Clone>(
    targets: &BTreeMap<String, f64>,
    prices: &Prices,
    account: &A,
    rules: &SymbolRules,
    config: &ReconcileConfig,
    at: DateTimeNs,
) -> (Vec<OrderIntent>, Vec<Rejection>) {
    let mut intents = Vec::new();
    let mut rejections = Vec::new();
    let equity = account.equity(prices);
    let sizing_equity = equity.max(0.0);

    let mut universe: BTreeSet<&str> = targets.keys().map(String::as_str).collect();
    let held = account.snapshot(prices, at);
    universe.extend(held.positions.iter().map(|p| p.symbol.as_str()));

    let mut trades: Vec<Trade> = Vec::new();
    for symbol in universe {
        let position = account.position_qty(symbol);
        let Some(&price) = prices.get(symbol) else {
            if position != 0.0 {
                rejections.push(rejection(at, symbol, -position, 0.0, RejectCode::NoPrice));
            }
            continue;
        };
        if !(price.is_finite() && price > 0.0) {
            continue;
        }
        let r = rules.get(symbol);
        let weight = targets.get(symbol).copied().filter(|w| w.is_finite());
        let target_qty =
            round_toward_zero(weight.unwrap_or(0.0) * sizing_equity / price, r.lot_size);
        let delta = target_qty - position;
        let exit_all = target_qty == 0.0 && position != 0.0;
        if delta == 0.0 {
            continue;
        }
        if !exit_all {
            if delta.abs() * price < config.rebalance_tolerance_pct * sizing_equity {
                rejections.push(rejection(
                    at,
                    symbol,
                    delta,
                    0.0,
                    RejectCode::BelowTolerance,
                ));
                continue;
            }
            if delta.abs() < r.min_qty {
                rejections.push(rejection(at, symbol, delta, 0.0, RejectCode::BelowMinQty));
                continue;
            }
            if delta.abs() * price < r.min_notional {
                rejections.push(rejection(
                    at,
                    symbol,
                    delta,
                    0.0,
                    RejectCode::BelowMinNotional,
                ));
                continue;
            }
        }
        trades.push(Trade {
            symbol: symbol.to_owned(),
            delta,
            price,
            rules: r,
        });
    }

    // A trade that crosses zero is split into its reduction and its increase.
    let mut reductions: Vec<(&Trade, f64)> = Vec::new();
    let mut increases: Vec<(&Trade, f64)> = Vec::new();
    for trade in &trades {
        let position = account.position_qty(&trade.symbol);
        let reducing = position != 0.0 && (position > 0.0) != (trade.delta > 0.0);
        if reducing {
            let part = trade.delta.signum() * trade.delta.abs().min(position.abs());
            reductions.push((trade, part));
            let rest = trade.delta - part;
            if rest != 0.0 {
                increases.push((trade, rest));
            }
        } else {
            increases.push((trade, trade.delta));
        }
    }

    let mut copy = account.clone();
    for (trade, qty) in reductions {
        intents.push(OrderIntent {
            symbol: trade.symbol.clone(),
            delta_qty: qty,
            reason: ReasonCode::Rebalance,
        });
        simulate_fill(&mut copy, &trade.symbol, qty, trade.price, at);
    }
    for (trade, wanted) in increases {
        let side = side_of(wanted);
        if side == OrderSide::Sell && !copy.profile().allow_short {
            rejections.push(rejection(
                at,
                &trade.symbol,
                wanted,
                0.0,
                RejectCode::NoShort,
            ));
            continue;
        }
        let room = copy.max_open_qty(&trade.symbol, side, trade.price, prices);
        let allowed = round_toward_zero(wanted.abs().min(room), trade.rules.lot_size);
        if allowed < wanted.abs() {
            let signed = allowed.copysign(wanted);
            rejections.push(rejection(
                at,
                &trade.symbol,
                wanted,
                signed,
                RejectCode::NoCash,
            ));
        }
        let ok = allowed > 0.0
            && allowed >= trade.rules.min_qty
            && allowed * trade.price >= trade.rules.min_notional;
        if ok {
            let signed = allowed.copysign(wanted);
            intents.push(OrderIntent {
                symbol: trade.symbol.clone(),
                delta_qty: signed,
                reason: ReasonCode::Rebalance,
            });
            simulate_fill(&mut copy, &trade.symbol, signed, trade.price, at);
        }
    }
    (intents, rejections)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::profile::MarketProfile;
    use crate::sim_account::SimAccount;
    use proptest::prelude::*;
    use serde_json::json;
    use std::sync::Arc;

    fn profile(allow_short: bool, lot: f64, min_notional: f64) -> Arc<MarketProfile> {
        Arc::new(
            MarketProfile::from_dict(&json!({
                "market_id": "t", "currency": "USDT", "timezone": "UTC",
                "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
                "allow_short": allow_short, "max_leverage": 2.0, "lot_size": lot,
                "min_notional": min_notional, "taker_fee_bps": 10.0
            }))
            .unwrap(),
        )
    }

    fn setup(
        allow_short: bool,
        lot: f64,
        min_notional: f64,
        cash: f64,
    ) -> (SimAccount, SymbolRules) {
        let p = profile(allow_short, lot, min_notional);
        let rules = SymbolRules::from_profile(&p);
        (SimAccount::new(p, cash, Some(1.0), 0.002).unwrap(), rules)
    }

    fn map(pairs: &[(&str, f64)]) -> BTreeMap<String, f64> {
        pairs.iter().map(|(s, v)| ((*s).to_owned(), *v)).collect()
    }

    fn run(
        account: &SimAccount,
        rules: &SymbolRules,
        targets: &[(&str, f64)],
        prices: &[(&str, f64)],
    ) -> (Vec<OrderIntent>, Vec<Rejection>) {
        reconcile(
            &map(targets),
            &map(prices),
            account,
            rules,
            &ReconcileConfig::default(),
            1,
        )
    }

    fn close(a: f64, b: f64) -> bool {
        (a - b).abs() < 1e-9
    }

    #[test]
    fn e1_lot_rounding() {
        assert!(close(
            round_toward_zero(5_000.0 / 64_321.5, 0.00001),
            0.07773
        ));
        assert!(close(
            round_toward_zero(-5_000.0 / 64_321.5, 0.00001),
            -0.07773
        ));
        assert_eq!(round_toward_zero(0.3000000001, 0.1), 0.3);
        assert_eq!(round_toward_zero(0.29999999999, 0.1), 0.3);
        assert_eq!(round_toward_zero(0.0999, 0.1), 0.0);
    }

    #[test]
    fn e2_sells_fund_buys() {
        let (mut account, rules) = setup(false, 0.01, 0.0, 10_000.0);
        account.apply_trade("A", 100.0, 100.0, 0.0);
        let (intents, rejections) = run(
            &account,
            &rules,
            &[("A", 0.0), ("B", 1.0)],
            &[("A", 100.0), ("B", 50.0)],
        );
        assert_eq!(intents.len(), 2);
        assert_eq!(
            (intents[0].symbol.as_str(), intents[0].delta_qty),
            ("A", -100.0)
        );
        assert_eq!(intents[1].symbol, "B");
        assert!(close(intents[1].delta_qty, 199.20));
        assert_eq!(rejections.len(), 1);
        assert_eq!(rejections[0].code, RejectCode::NoCash);
        assert!(close(rejections[0].wanted_qty, 200.0));
        assert!(close(rejections[0].allowed_qty, 199.20));
    }

    #[test]
    fn e3_short_refused() {
        let (account, rules) = setup(false, 0.01, 0.0, 10_000.0);
        let (intents, rejections) = run(&account, &rules, &[("A", -0.5)], &[("A", 100.0)]);
        assert!(intents.is_empty());
        assert_eq!(rejections.len(), 1);
        assert_eq!(rejections[0].code, RejectCode::NoShort);
        assert!(close(rejections[0].wanted_qty, -50.0));
        assert_eq!(rejections[0].allowed_qty, 0.0);
    }

    #[test]
    fn e4_short_opened() {
        let (account, rules) = setup(true, 0.01, 0.0, 10_000.0);
        let (intents, rejections) = run(&account, &rules, &[("A", -0.5)], &[("A", 100.0)]);
        assert!(rejections.is_empty());
        assert_eq!(intents.len(), 1);
        assert!(close(intents[0].delta_qty, -50.0));
    }

    #[test]
    fn e5_leverage_cap() {
        let (account, rules) = setup(true, 0.01, 0.0, 10_000.0);
        let (intents, rejections) = run(&account, &rules, &[("A", -1.5)], &[("A", 100.0)]);
        assert_eq!(intents.len(), 1);
        assert!(close(intents[0].delta_qty, -99.70));
        assert_eq!(rejections[0].code, RejectCode::NoCash);
        assert!(close(rejections[0].wanted_qty, -150.0));
        assert!(close(rejections[0].allowed_qty, -99.70));
    }

    #[test]
    fn e6_tolerance() {
        let (mut account, rules) = setup(false, 0.00001, 1.0, 10_000.0);
        account.apply_trade("BTC", 0.07773, 64_321.5, 0.0);
        let equity = account.equity(&map(&[("BTC", 64_321.5)]));
        assert!(close(equity, 10_000.0));
        let weight = |qty: f64| qty * 64_321.5 / equity;
        let (intents, rejections) = run(
            &account,
            &rules,
            &[("BTC", weight(0.07793))],
            &[("BTC", 64_321.5)],
        );
        assert!(intents.is_empty());
        assert_eq!(rejections[0].code, RejectCode::BelowTolerance);
        let (intents, _) = run(
            &account,
            &rules,
            &[("BTC", weight(0.07833))],
            &[("BTC", 64_321.5)],
        );
        assert_eq!(intents.len(), 1);
        assert!(close(intents[0].delta_qty, 0.0006));
    }

    #[test]
    fn e7_minimum_notional() {
        let (account, rules) = setup(false, 0.1, 5.0, 100.0);
        let (intents, rejections) = run(&account, &rules, &[("A", 0.03)], &[("A", 10.0)]);
        assert!(intents.is_empty());
        assert_eq!(rejections[0].code, RejectCode::BelowMinNotional);
    }

    #[test]
    fn e8_a_full_exit_is_never_blocked() {
        let (mut account, rules) = setup(false, 0.1, 5.0, 100_000.0);
        account.apply_trade("A", 0.3, 10.0, 0.0);
        let (intents, rejections) = run(&account, &rules, &[("A", 0.0)], &[("A", 10.0)]);
        assert!(rejections.is_empty());
        assert_eq!(intents.len(), 1);
        assert!(close(intents[0].delta_qty, -0.3));
    }

    #[test]
    fn e9_a_held_symbol_without_a_price_is_reported_not_traded() {
        let (mut account, rules) = setup(false, 0.01, 0.0, 10_000.0);
        account.apply_trade("A", 10.0, 100.0, 0.0);
        let (intents, rejections) = run(&account, &rules, &[("A", 1.0)], &[("B", 5.0)]);
        assert!(intents.is_empty());
        assert_eq!(rejections.len(), 1);
        assert_eq!(rejections[0].code, RejectCode::NoPrice);
        assert_eq!(rejections[0].symbol, "A");
    }

    #[test]
    fn a_held_symbol_missing_from_targets_is_sold() {
        let (mut account, rules) = setup(false, 0.01, 0.0, 10_000.0);
        account.apply_trade("A", 10.0, 100.0, 0.0);
        let (intents, _) = run(&account, &rules, &[], &[("A", 100.0)]);
        assert_eq!(intents.len(), 1);
        assert!(close(intents[0].delta_qty, -10.0));
    }

    #[test]
    fn a_flip_is_split_into_reduction_then_increase() {
        let (mut account, rules) = setup(true, 0.01, 0.0, 10_000.0);
        account.apply_trade("A", 10.0, 100.0, 0.0);
        let (intents, rejections) = run(&account, &rules, &[("A", -0.3)], &[("A", 100.0)]);
        assert!(rejections.is_empty(), "{rejections:?}");
        assert_eq!(intents.len(), 2);
        assert!(close(intents[0].delta_qty, -10.0));
        assert!(close(intents[1].delta_qty, -30.0));
    }

    #[test]
    fn reductions_come_before_increases_and_each_group_is_sorted() {
        let (mut account, rules) = setup(false, 0.01, 0.0, 10_000.0);
        account.apply_trade("Z", 10.0, 100.0, 0.0);
        let (intents, _) = run(
            &account,
            &rules,
            &[("Z", 0.0), ("A", 0.1), ("M", 0.1)],
            &[("A", 10.0), ("M", 10.0), ("Z", 100.0)],
        );
        let order: Vec<&str> = intents.iter().map(|i| i.symbol.as_str()).collect();
        assert_eq!(order, ["Z", "A", "M"]);
    }

    #[test]
    fn the_result_is_deterministic() {
        let (account, rules) = setup(false, 0.01, 0.0, 10_000.0);
        let targets = [("A", 0.2), ("B", 0.3), ("C", 0.1)];
        let prices = [("A", 11.0), ("B", 7.0), ("C", 3.0)];
        let first = run(&account, &rules, &targets, &prices);
        for _ in 0..5 {
            assert_eq!(run(&account, &rules, &targets, &prices), first);
        }
    }

    proptest! {
        /// Long-only, leverage 1: after filling at the decision price cash and positions stay
        /// non-negative (Spec 08 section 6).
        #[test]
        fn long_only_never_goes_negative(
            weights in proptest::collection::vec(-0.5f64..2.0, 3),
            prices in proptest::collection::vec(1.0f64..500.0, 3),
        ) {
            let (mut account, rules) = setup(false, 0.01, 1.0, 10_000.0);
            let names = ["A", "B", "C"];
            let targets: Vec<(&str, f64)> = names.iter().copied().zip(weights).collect();
            let quotes: Vec<(&str, f64)> = names.iter().copied().zip(prices).collect();
            let (intents, _) = run(&account, &rules, &targets, &quotes);
            let quote_map = map(&quotes);
            for intent in &intents {
                let price = quote_map[&intent.symbol];
                let fee = account.profile().taker_fee(intent.delta_qty.abs() * price);
                account.apply_trade(&intent.symbol, intent.delta_qty, price, fee);
            }
            prop_assert!(account.cash() >= -1e-6, "cash {}", account.cash());
            for p in account.positions().values() {
                prop_assert!(p.qty > 0.0);
            }
            let gross = account.gross(&quote_map);
            prop_assert!(gross <= account.equity(&quote_map) * 1.0 + 1e-6);
        }
    }
}
