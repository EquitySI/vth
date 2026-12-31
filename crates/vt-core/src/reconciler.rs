//! The reconciler: allowed target weights to order quantities (Spec 08, section 4).
//!
//! A pure function of targets, decision prices, the account, the symbol rules and two settings.
//! It keeps no state: every bar it starts from the real account state.

use std::cmp::Ordering;
use std::collections::btree_map;
use std::collections::BTreeMap;
use std::iter::Peekable;

use crate::account::{usable_price, Account, Prices};
use crate::rules::{SymbolRules, TradingRules};
use crate::types::{DateTimeNs, Fill, OrderIntent, OrderSide, ReasonCode, RejectCode, Rejection};

/// Smallest tolerance of [`round_toward_zero_of`], in lots.
const ROUND_EPS: f64 = 1e-9;

/// Float error allowed in a lot count, in `f64::EPSILON` of the largest operand.
const ROUND_ULPS: f64 = 1024.0;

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

/// `sign(x) * floor(|x| / step) * step` of a value whose largest operand was `size`, with a
/// tolerance of `min(0.5, max(1e-9, 1024 * f64::EPSILON * size / step))` lots (Spec 08, 4.3).
///
/// Below 4,398 lots the tolerance is `1e-9` lots, so that `0.3000000001` does not become `0.2`.
/// Above, it grows with the float error of the lot count, so that a grid value keeps every lot,
/// and the cap of half a lot keeps an exact value from rounding up. The only quantity-rounding
/// function in the code base.
pub fn round_toward_zero_of(x: f64, step: f64, size: f64) -> f64 {
    if !(step.is_finite() && step > 0.0) || !x.is_finite() {
        return x;
    }
    let lots = size.abs().max(x.abs()) / step;
    let tolerance = ROUND_EPS.max(ROUND_ULPS * f64::EPSILON * lots).min(0.5);
    let units = ((x.abs() / step) + tolerance).floor();
    let rounded = clean(units * step, step);
    if x < 0.0 {
        -rounded
    } else {
        rounded
    }
}

/// [`round_toward_zero_of`] of a value that is its own largest operand.
pub fn round_toward_zero(x: f64, step: f64) -> f64 {
    round_toward_zero_of(x, step, x)
}

/// Whole lots of `position`, never more than the position.
fn closing_qty(position: f64, lot: f64) -> f64 {
    let whole = round_toward_zero(position.abs(), lot);
    if whole > position.abs() {
        position.abs()
    } else {
        whole
    }
}

/// `10^d` for `d` in `0..=12`. Each is exactly representable, so these are the values
/// `libm::pow(10.0, d)` returns, bit for bit.
const POWERS_OF_TEN: [f64; 13] = [
    1e0, 1e1, 1e2, 1e3, 1e4, 1e5, 1e6, 1e7, 1e8, 1e9, 1e10, 1e11, 1e12,
];

/// Removes the binary noise of `units * step` (`3 * 0.1` is `0.30000000000000004`) by rounding to
/// the decimals of `step`: those of the decimal of at most 12 places that `step` is, else those of
/// the first one within `1e-9` of it, which is never `0`. Without either the product stays.
fn clean(product: f64, step: f64) -> f64 {
    let exact = |scale: &f64| (step * scale).round() / scale == step;
    let near = |scale: &f64| {
        let scaled = step * scale;
        let whole = scaled.round();
        whole != 0.0 && (scaled - whole).abs() <= 1e-9 * scaled.max(1.0)
    };
    let scales = || POWERS_OF_TEN.into_iter();
    match scales().find(exact).or_else(|| scales().find(near)) {
        Some(scale) => (product * scale).round() / scale,
        None => product,
    }
}

/// Reads a map at keys that only increase, by walking it forward once.
pub(crate) struct Cursor<'m, V> {
    entries: Peekable<btree_map::Iter<'m, String, V>>,
}

impl<'m, V> Cursor<'m, V> {
    pub(crate) fn new(map: &'m BTreeMap<String, V>) -> Cursor<'m, V> {
        Cursor {
            entries: map.iter().peekable(),
        }
    }

    /// `map.get(key)`, for a `key` greater than the one of the previous call.
    pub(crate) fn get(&mut self, key: &str) -> Option<&'m V> {
        while let Some((k, value)) = self.entries.peek() {
            match k.as_str().cmp(key) {
                Ordering::Less => {
                    self.entries.next();
                }
                Ordering::Equal => return Some(*value),
                Ordering::Greater => return None,
            }
        }
        None
    }
}

/// A quantity change of one symbol that survived the filters.
struct Trade<'a> {
    symbol: &'a str,
    /// The account's quantity of `symbol`.
    position: f64,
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
/// the raw decision price of each symbol that has a bar. A symbol without one, or whose price is
/// NaN, infinite, zero or negative, is not traded; it is recorded `NO_PRICE` when it is held. The
/// account values it as on a bar without it, so its price changes no order of another symbol.
/// Returns the intents, reductions first and each group sorted by symbol, and the rejections in
/// processing order.
pub fn reconcile<A: Account + Clone>(
    targets: &BTreeMap<String, f64>,
    prices: &Prices,
    account: &A,
    rules: &SymbolRules,
    config: &ReconcileConfig,
    at: DateTimeNs,
) -> (Vec<OrderIntent>, Vec<Rejection>) {
    let mut rejections = Vec::new();
    let intents = reconcile_with(
        targets,
        prices,
        account,
        rules,
        config,
        at,
        &mut None,
        &mut rejections,
    );
    (intents, rejections)
}

/// [`reconcile`] with the buffer of the working copy of the account, appending the rejections to
/// `rejections`. A copy left in `scratch` by an earlier call is overwritten with
/// `Clone::clone_from` instead of being allocated again.
#[allow(
    clippy::too_many_arguments,
    reason = "the arguments of reconcile plus its two buffers"
)]
pub(crate) fn reconcile_with<A: Account + Clone>(
    targets: &BTreeMap<String, f64>,
    prices: &Prices,
    account: &A,
    rules: &SymbolRules,
    config: &ReconcileConfig,
    at: DateTimeNs,
    scratch: &mut Option<A>,
    rejections: &mut Vec<Rejection>,
) -> Vec<OrderIntent> {
    let mut intents = Vec::new();
    let equity = account.equity(prices);
    let sizing_equity = equity.max(0.0);

    let held = account.snapshot(prices, at);
    // The targets and the held symbols, sorted and without repeats: what a `BTreeSet` of both
    // iterates. The stable sort merges the two sorted runs in one pass.
    let mut universe: Vec<&str> = targets
        .keys()
        .map(String::as_str)
        .chain(held.positions.iter().map(|p| p.symbol.as_str()))
        .collect();
    universe.sort();
    universe.dedup();

    // `universe` is sorted, so the prices and targets are read by forward walks.
    let mut price_of = Cursor::new(prices);
    let mut target_of = Cursor::new(targets);
    let mut trades: Vec<Trade> = Vec::new();
    for symbol in universe {
        let position = account.position_qty(symbol);
        let given = price_of.get(symbol).copied();
        let Some(price) = given.filter(|p| usable_price(*p)) else {
            if position != 0.0 {
                rejections.push(rejection(at, symbol, -position, 0.0, RejectCode::NoPrice));
            }
            continue;
        };
        let r = rules.get(symbol);
        let weight = target_of.get(symbol).copied().filter(|w| w.is_finite());
        let target_qty =
            round_toward_zero(weight.unwrap_or(0.0) * sizing_equity / price, r.lot_size);
        let exit_all = target_qty == 0.0 && position != 0.0;
        let delta = if exit_all {
            -closing_qty(position, r.lot_size).copysign(position)
        } else {
            let size = target_qty.abs().max(position.abs());
            round_toward_zero_of(target_qty - position, r.lot_size, size)
        };
        if delta == 0.0 {
            // A position under one lot cannot be ordered; it stays held.
            if exit_all {
                rejections.push(rejection(
                    at,
                    symbol,
                    -position,
                    0.0,
                    RejectCode::BelowMinQty,
                ));
            }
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
            symbol,
            position,
            delta,
            price,
            rules: r,
        });
    }

    // A trade that crosses zero is split into its reduction and its increase.
    let mut reductions: Vec<(&Trade, f64)> = Vec::new();
    let mut increases: Vec<(&Trade, f64)> = Vec::new();
    for trade in &trades {
        let position = trade.position;
        let reducing = position != 0.0 && (position > 0.0) != (trade.delta > 0.0);
        if reducing {
            let lot = trade.rules.lot_size;
            let closing = closing_qty(position, lot);
            let part = if trade.delta.abs() < closing {
                trade.delta
            } else {
                closing.copysign(trade.delta)
            };
            // Under one lot held, a reversal has no reduction order, only its rest.
            if part != 0.0 {
                reductions.push((trade, part));
            }
            let size = trade.delta.abs().max(position.abs());
            let rest = round_toward_zero_of(trade.delta - part, lot, size);
            if rest != 0.0 {
                increases.push((trade, rest));
            }
        } else {
            increases.push((trade, trade.delta));
        }
    }

    if trades.is_empty() {
        return intents;
    }
    let copy = match scratch {
        Some(copy) => {
            copy.clone_from(account);
            copy
        }
        None => scratch.insert(account.clone()),
    };
    for (trade, qty) in reductions {
        intents.push(OrderIntent {
            symbol: trade.symbol.to_owned(),
            delta_qty: qty,
            reason: ReasonCode::Rebalance,
        });
        simulate_fill(copy, trade.symbol, qty, trade.price, at);
    }
    for (trade, wanted) in increases {
        let side = side_of(wanted);
        if side == OrderSide::Sell && !copy.profile().allow_short {
            rejections.push(rejection(
                at,
                trade.symbol,
                wanted,
                0.0,
                RejectCode::NoShort,
            ));
            continue;
        }
        let room = copy.max_open_qty(trade.symbol, side, trade.price, prices);
        let allowed = round_toward_zero(wanted.abs().min(room), trade.rules.lot_size);
        if allowed < round_toward_zero(wanted.abs(), trade.rules.lot_size) {
            let signed = allowed.copysign(wanted);
            rejections.push(rejection(
                at,
                trade.symbol,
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
                symbol: trade.symbol.to_owned(),
                delta_qty: signed,
                reason: ReasonCode::Rebalance,
            });
            simulate_fill(copy, trade.symbol, signed, trade.price, at);
        }
    }
    intents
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

    fn run_with(
        account: &SimAccount,
        rules: &SymbolRules,
        targets: &[(&str, f64)],
        prices: &[(&str, f64)],
        config: &ReconcileConfig,
    ) -> (Vec<OrderIntent>, Vec<Rejection>) {
        reconcile(&map(targets), &map(prices), account, rules, config, 1)
    }

    fn no_tolerance() -> ReconcileConfig {
        ReconcileConfig {
            rebalance_tolerance_pct: 0.0,
            ..ReconcileConfig::default()
        }
    }

    /// `59.95 - 40.0` is `19.950000000000003`: the noise above the grid is no shortfall.
    #[test]
    fn an_increase_off_the_grid_by_noise_records_no_no_cash() {
        let (mut account, rules) = setup(false, 0.01, 0.0, 20_000.0);
        account.apply_trade("A", 40.0, 100.0, 0.0);
        let (intents, rejections) = run(&account, &rules, &[("A", 0.29975)], &[("A", 100.0)]);
        assert!(rejections.is_empty(), "{rejections:?}");
        assert_eq!(intents.len(), 1);
        assert_eq!(intents[0].delta_qty, 19.95);
    }

    #[test]
    fn a_short_increase_off_the_grid_by_noise_records_no_no_cash() {
        let (mut account, rules) = setup(true, 0.01, 0.0, 20_000.0);
        account.apply_trade("A", -40.0, 100.0, 0.0);
        let (intents, rejections) = run(&account, &rules, &[("A", -0.29975)], &[("A", 100.0)]);
        assert!(rejections.is_empty(), "{rejections:?}");
        assert_eq!(intents.len(), 1);
        assert_eq!(intents[0].delta_qty, -19.95);
    }

    /// The increase part of a flip is `-0.4 - -0.3`, which is `-0.10000000000000003`.
    #[test]
    fn the_increase_part_of_a_flip_records_no_no_cash_for_noise() {
        let (mut account, rules) = setup(true, 0.01, 0.0, 10_030.0);
        account.apply_trade("A", 0.3, 100.0, 0.0);
        let equity = account.equity(&map(&[("A", 100.0)]));
        let (intents, rejections) = run_with(
            &account,
            &rules,
            &[("A", -0.1 * 100.0 / equity)],
            &[("A", 100.0)],
            &no_tolerance(),
        );
        assert!(rejections.is_empty(), "{rejections:?}");
        let quantities: Vec<f64> = intents.iter().map(|i| i.delta_qty).collect();
        assert_eq!(quantities, [-0.3, -0.1]);
    }

    /// A venue position off the grid leaves a remainder below one lot that no order can buy.
    #[test]
    fn a_held_position_off_the_grid_records_no_no_cash_for_its_remainder() {
        let held = 0.07765227;
        let price = 64_321.5;
        let (mut account, rules) = setup(false, 0.00001, 5.0, 5_000.0 + held * price);
        account.apply_trade("BTC", held, price, 0.0);
        let (intents, rejections) = run(&account, &rules, &[("BTC", 0.9)], &[("BTC", price)]);
        assert!(rejections.is_empty(), "{rejections:?}");
        assert_eq!(intents.len(), 1);
        assert_eq!(intents[0].delta_qty, 0.06218);
    }

    /// Room is 19.945 for a noisy 19.95: one lot is cut, and that is still `NO_CASH`.
    #[test]
    fn a_real_one_lot_shortfall_on_a_noisy_delta_is_still_no_cash() {
        let (mut account, rules) = setup(false, 0.01, 0.0, 6_008.52);
        account.apply_trade("A", 40.0, 100.0, 0.0);
        let (intents, rejections) = run(
            &account,
            &rules,
            &[("A", 5_995.0 / 6_008.52)],
            &[("A", 100.0)],
        );
        assert_eq!(intents.len(), 1);
        assert_eq!(intents[0].delta_qty, 19.94);
        assert_eq!(rejections.len(), 1);
        assert_eq!(rejections[0].code, RejectCode::NoCash);
        assert_eq!(rejections[0].wanted_qty, 19.95);
        assert_eq!(rejections[0].allowed_qty, 19.94);
    }

    /// One symbol `A` with `held` at `price`, reconciled to the weight of `target` units.
    fn one(
        account_of: (SimAccount, SymbolRules),
        held: f64,
        target: f64,
        price: f64,
        config: &ReconcileConfig,
    ) -> (Vec<f64>, Vec<Rejection>) {
        let (mut account, rules) = account_of;
        if held != 0.0 {
            account.apply_trade("A", held, price, 0.0);
        }
        let equity = account.equity(&map(&[("A", price)]));
        let (intents, rejections) = run_with(
            &account,
            &rules,
            &[("A", target * price / equity)],
            &[("A", price)],
            config,
        );
        (intents.iter().map(|i| i.delta_qty).collect(), rejections)
    }

    fn row(rejection: &Rejection) -> (RejectCode, f64, f64) {
        (rejection.code, rejection.wanted_qty, rejection.allowed_qty)
    }

    /// E11: `40.00 - 59.95` is `-19.950000000000003`; the order is `-19.95`.
    #[test]
    fn e11_a_partial_reduction_is_on_the_grid() {
        let config = ReconcileConfig::default();
        let (long, rows) = one(
            setup(false, 0.01, 0.0, 10_000.0),
            59.95,
            40.0,
            100.0,
            &config,
        );
        assert_eq!((long, rows), (vec![-19.95], Vec::new()));
        let (short, rows) = one(
            setup(true, 0.01, 0.0, 10_000.0),
            -59.95,
            -40.0,
            100.0,
            &config,
        );
        assert_eq!((short, rows), (vec![19.95], Vec::new()));
    }

    /// E12: a venue position off the grid sells its whole lots; under one lot it stays held.
    #[test]
    fn e12_a_venue_position_off_the_grid_sells_whole_lots() {
        let config = ReconcileConfig::default();
        let btc = || setup(false, 0.00001, 5.0, 10_000.0);
        let price = 64_321.5;
        assert_eq!(
            one(btc(), 0.07765227, 0.0, price, &config),
            (vec![-0.07765], Vec::new())
        );
        let (intents, rows) = one(btc(), 0.00000227, 0.0, price, &config);
        assert!(intents.is_empty(), "{intents:?}");
        let rows: Vec<_> = rows.iter().map(row).collect();
        assert_eq!(rows, [(RejectCode::BelowMinQty, -0.00000227, 0.0)]);

        let vn = || setup(false, 100.0, 0.0, 100_000_000.0);
        assert_eq!(
            one(vn(), 150.0, 0.0, 1_000.0, &config),
            (vec![-100.0], Vec::new())
        );
        let (intents, rows) = one(vn(), 50.0, 0.0, 1_000.0, &config);
        assert!(intents.is_empty(), "{intents:?}");
        let rows: Vec<_> = rows.iter().map(row).collect();
        assert_eq!(rows, [(RejectCode::BelowMinQty, -50.0, 0.0)]);
        assert_eq!(
            one(vn(), 150.0, 100.0, 1_000.0, &config),
            (Vec::new(), Vec::new())
        );
        assert_eq!(
            one(vn(), 1_050.0, 500.0, 1_000.0, &config),
            (vec![-500.0], Vec::new())
        );
    }

    /// E13: a reversal of a position off the grid sells its whole lots, then opens on the grid.
    #[test]
    fn e13_a_reversal_off_the_grid_is_two_orders_on_the_grid() {
        let account = setup(true, 0.00001, 5.0, 10_000.0);
        let config = ReconcileConfig::default();
        assert_eq!(
            one(account, 0.07765227, -0.05, 64_321.5, &config),
            (vec![-0.07765, -0.05], Vec::new())
        );
    }

    /// R3: a position just under a whole lot is closed with exactly the position, never more.
    #[test]
    fn r3_a_closing_reduction_never_exceeds_the_position() {
        let held = 0.07766 - 5e-15;
        assert_eq!(held, 0.07765999999999501);
        let account = setup(false, 0.00001, 5.0, 10_000.0);
        let config = ReconcileConfig::default();
        assert_eq!(
            one(account, held, 0.0, 64_321.5, &config),
            (vec![-held], Vec::new())
        );
    }

    /// E14: one-lot changes and noise at tolerance 0.
    #[test]
    fn e14_a_one_lot_change_is_sent_and_noise_is_no_change() {
        let config = no_tolerance();
        let account = || setup(false, 0.01, 0.0, 10_000.0);
        assert_eq!(
            one(account(), 40.0, 40.01, 100.0, &config),
            (vec![0.01], Vec::new())
        );
        assert_eq!(
            one(account(), 40.01, 40.0, 100.0, &config),
            (vec![-0.01], Vec::new())
        );
        assert_eq!(
            one(account(), 0.1 + 0.2, 0.3, 100.0, &config),
            (Vec::new(), Vec::new())
        );
    }

    /// E15: from 1e7 lots an exact grid value keeps every lot.
    #[test]
    fn e15_a_large_order_keeps_every_lot() {
        let config = no_tolerance();
        let account = || setup(false, 0.00001, 0.0, 10_000.0);
        assert_eq!(
            one(account(), 0.0, 776.79936, 1.0, &config),
            (vec![776.79936], Vec::new())
        );
        assert_eq!(
            one(account(), 776.79936, 0.0, 1.0, &config),
            (vec![-776.79936], Vec::new())
        );
        assert_eq!(
            one(account(), 776.79936, 500.0, 1.0, &config),
            (vec![-276.79936], Vec::new())
        );
    }

    /// The review's reproduction of the residue after a large reduction (E16).
    mod reviewer_reproduction {
        use crate::{account::Account, profile::MarketProfile, reconciler::*};
        use crate::{rules::SymbolRules, sim_account::SimAccount};
        use std::{collections::BTreeMap, sync::Arc};

        #[test]
        fn an_exit_after_a_large_reduction_ends_flat() {
            let p = Arc::new(
                MarketProfile::from_dict(&serde_json::json!({
                    "market_id": "t", "currency": "USDT", "timezone": "UTC",
                    "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
                    "allow_short": false, "max_leverage": 1.0, "lot_size": 0.00001,
                    "min_notional": 5.0, "taker_fee_bps": 10.0
                }))
                .unwrap(),
            );
            let mut account = SimAccount::new(p.clone(), 10_000.0, None, 0.002).unwrap();
            account.apply_trade("A", 1000.0, 1.0, 0.0);
            account.apply_trade("A", -999.999, 1.0, 0.0);
            let prices = BTreeMap::from([("A".to_owned(), 1.0)]);
            let (intents, _) = reconcile(
                &BTreeMap::new(),
                &prices,
                &account,
                &SymbolRules::from_profile(&p),
                &ReconcileConfig::default(),
                0,
            );
            for i in &intents {
                account.apply_trade("A", i.delta_qty, 1.0, 0.0);
            }
            assert_eq!(account.position_qty("A"), 0.0, "{intents:?}");
        }
    }

    /// E16, R2: after a large reduction the change to a new target is on the grid.
    #[test]
    fn e16_a_change_after_a_large_reduction_is_on_the_grid() {
        let (mut account, rules) = setup(false, 0.00001, 0.0, 10_000.0);
        account.apply_trade("A", 1_000.0, 1.0, 0.0);
        account.apply_trade("A", -999.999, 1.0, 0.0);
        let prices = [("A", 1.0)];
        let equity = account.equity(&map(&prices));
        let weight = 0.0005 / equity;
        let (intents, rejections) =
            run_with(&account, &rules, &[("A", weight)], &prices, &no_tolerance());
        let deltas: Vec<f64> = intents.iter().map(|i| i.delta_qty).collect();
        assert_eq!(deltas.len(), 1, "{intents:?} {rejections:?}");
        assert_eq!(deltas[0].to_bits(), (-0.0005f64).to_bits());
        account.apply_trade("A", deltas[0], 1.0, 0.0);
        assert_eq!(account.position_qty("A").to_bits(), 0.0005f64.to_bits());
    }

    /// Reconciles `A` at price 1 and tolerance 0 to `target` units and fills every intent at
    /// the profile fee.
    fn rebalance_to(account: &mut SimAccount, rules: &SymbolRules, target: f64) {
        let prices = [("A", 1.0)];
        let equity = account.equity(&map(&prices));
        let targets: Vec<(&str, f64)> = if target == 0.0 {
            Vec::new()
        } else {
            vec![("A", target / equity)]
        };
        let (intents, _) = run_with(account, rules, &targets, &prices, &no_tolerance());
        for intent in &intents {
            let fee = account.profile().taker_fee(intent.delta_qty.abs());
            account.apply_trade(&intent.symbol, intent.delta_qty, 1.0, fee);
        }
    }

    /// A large position reduced to a few lots exits flat in three tries, at every lot.
    #[test]
    fn exits_after_large_reductions_end_flat() {
        let mut held = Vec::new();
        for lot in [0.001, 0.00001, 1e-8] {
            for d in 5..=9u32 {
                for i in 0..1_000i64 {
                    let first_lots = (10i64.pow(d) + 9 * i * 10i64.pow(d - 3)) as f64;
                    let rest_lots = 1 + (7_919 * i) % 3_981;
                    let first = first_lots * lot;
                    let (mut account, rules) = setup(false, lot, 0.0, 3.0 * first + 1_000.0);
                    rebalance_to(&mut account, &rules, first);
                    rebalance_to(&mut account, &rules, rest_lots as f64 * lot);
                    for _ in 0..3 {
                        rebalance_to(&mut account, &rules, 0.0);
                    }
                    let left = account.position_qty("A");
                    if left != 0.0 {
                        held.push((lot, d, i, left));
                    }
                }
            }
        }
        assert!(
            held.is_empty(),
            "{} of 15000 held: {:?}",
            held.len(),
            &held[..held.len().min(5)]
        );
    }

    /// The rounding before this change: `ROUND_EPS` lots of tolerance at every size.
    fn old_round_toward_zero(x: f64, step: f64) -> f64 {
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

    /// `10^exponent` lots: 100 to 1e-8.
    const LOT_EXPONENTS: [i32; 6] = [2, 0, -2, -3, -5, -8];

    fn lot_of(exponent: i32) -> f64 {
        format!("1e{exponent}").parse().unwrap_or(f64::NAN)
    }

    /// The nearest `f64` to `units * 10^exponent`.
    fn decimal(units: i128, exponent: i32) -> f64 {
        format!("{units}e{exponent}").parse().unwrap_or(f64::NAN)
    }

    proptest! {
        /// Below 4,398 lots (`1e-9 / (1024 * f64::EPSILON)`) the rounding is the old formula
        /// bit for bit.
        #[test]
        fn small_values_round_as_before(
            lot_index in 0usize..LOT_EXPONENTS.len(),
            lots in -4_398.0f64..4_398.0,
        ) {
            let lot = lot_of(LOT_EXPONENTS[lot_index]);
            let x = lots * lot;
            prop_assert_eq!(
                round_toward_zero(x, lot).to_bits(),
                old_round_toward_zero(x, lot).to_bits()
            );
        }

        /// An exact grid value from 1e6 to 1e12 lots keeps every lot.
        #[test]
        fn large_grid_values_keep_every_lot(
            lot_index in 0usize..4,
            units in 1_000_000i128..=1_000_000_000_000,
        ) {
            let exponent = [-2, -3, -5, -8][lot_index];
            let lot = lot_of(exponent);
            let x = decimal(units, exponent);
            let kept = libm::round(round_toward_zero(x, lot) / lot);
            prop_assert_eq!(kept, units as f64, "{} at lot {}", x, lot);
        }

        /// Every intent is whole lots or exactly the position it closes, and no reduction is
        /// larger than the position.
        #[test]
        fn every_intent_is_on_the_grid(
            lot_index in 0usize..LOT_EXPONENTS.len(),
            held_log in 0.0f64..9.0,
            target_log in 0.0f64..9.0,
            held_sign in -1i128..=1,
            target_sign in -1i128..=1,
            off_grid in any::<bool>(),
            off in 1i128..100_000_000,
            price in 0.5f64..1_000.0,
            tolerance in any::<bool>(),
        ) {
            let exponent = LOT_EXPONENTS[lot_index];
            let lot = lot_of(exponent);
            let lot_in_1e8 = 10i128.pow(u32::try_from(exponent + 8).unwrap_or(0));
            let held_lots = held_sign * libm::pow(10.0, held_log) as i128;
            let mut held_1e8 = held_lots * lot_in_1e8;
            let on_grid = !(off_grid && lot_in_1e8 > 1 && held_sign != 0);
            if !on_grid {
                held_1e8 += held_sign * (off % lot_in_1e8).max(1);
            }
            let held = decimal(held_1e8, -8);
            let target_lots = target_sign * libm::pow(10.0, target_log) as i128;
            let target = decimal(target_lots, exponent);
            let config = ReconcileConfig {
                rebalance_tolerance_pct: if tolerance { 0.0025 } else { 0.0 },
                ..ReconcileConfig::default()
            };
            let cash = 2.0 * held.abs().max(target.abs()) * price + 1_000.0;
            let (orders, _) = one(setup(true, lot, 0.0, cash), held, target, price, &config);
            for (i, &q) in orders.iter().enumerate() {
                let whole = round_toward_zero(q.abs(), lot).to_bits() == q.abs().to_bits();
                prop_assert!(whole || q == -held, "{q} of {held} at lot {lot}");
                // Under one lot held, a reversal has no reduction: its first order opens.
                let opposite = held != 0.0 && (held > 0.0) != (q > 0.0);
                let reduces = i == 0 && opposite && round_toward_zero(held.abs(), lot) != 0.0;
                if reduces {
                    prop_assert!(q.abs() <= held.abs(), "{q} of {held} at lot {lot}");
                }
            }
            let flat = target_sign == 0 || target_lots == 0;
            if flat && held != 0.0 && on_grid {
                prop_assert_eq!(orders, vec![-held]);
            }
        }
    }

    const LOTS: [f64; 3] = [0.01, 0.001, 0.00001];

    /// Symbol `A` at `price`, `held` lots held, starting `cash`, and the weight of `target` lots.
    fn lot_case(lot: f64, held: i32, target: i32, price: f64, cash: f64) -> LotCase {
        let (mut account, rules) = setup(true, lot, 0.0, cash);
        let position = round_toward_zero(f64::from(held) * lot, lot);
        if position != 0.0 {
            account.apply_trade("A", position, price, 0.0);
        }
        let equity = account.equity(&map(&[("A", price)]));
        let target_qty = round_toward_zero(f64::from(target) * lot, lot);
        let weight = target_qty * price / equity;
        let (intents, rejections) = run_with(
            &account,
            &rules,
            &[("A", weight)],
            &[("A", price)],
            &no_tolerance(),
        );
        LotCase {
            position,
            delta: round_toward_zero(weight * equity / price, lot) - position,
            intents,
            rejections,
        }
    }

    struct LotCase {
        position: f64,
        delta: f64,
        intents: Vec<OrderIntent>,
        rejections: Vec<Rejection>,
    }

    fn notional(lot: f64, held: i32, target: i32, price: f64) -> f64 {
        f64::from(held.abs().max(target.abs())) * lot * price
    }

    proptest! {
        /// Room above every change: no `NO_CASH`, and every increase is the change on the grid.
        #[test]
        fn ample_room_never_records_no_cash(
            lot_index in 0usize..LOTS.len(),
            held in -4_120i32..=4_120,
            target in -4_120i32..=4_120,
            price in 1.0f64..1_000.0,
        ) {
            let lot = LOTS[lot_index];
            let cash = 2.0 * notional(lot, held, target, price) + 1_000.0;
            let case = lot_case(lot, held, target, price, cash);
            let no_cash: Vec<&Rejection> = case
                .rejections
                .iter()
                .filter(|r| r.code == RejectCode::NoCash)
                .collect();
            prop_assert!(no_cash.is_empty(), "{no_cash:?}");
            let opposite = (case.position > 0.0) != (case.delta > 0.0);
            let reducing = case.position != 0.0 && opposite;
            let part = if reducing {
                case.delta.signum() * case.delta.abs().min(case.position.abs())
            } else {
                0.0
            };
            let increase = round_toward_zero((case.delta - part).abs(), lot);
            // A size filter (`BELOW_*`) drops the whole symbol, so it has no order at all.
            let dropped = case.rejections.iter().any(|r| {
                matches!(
                    r.code,
                    RejectCode::BelowTolerance
                        | RejectCode::BelowMinQty
                        | RejectCode::BelowMinNotional
                )
            });
            let skip = usize::from(reducing && !dropped);
            let ordered: Vec<f64> = case
                .intents
                .iter()
                .skip(skip)
                .map(|i| i.delta_qty.abs())
                .collect();
            // The whole list, so that a missing increase order fails too.
            let expected = if increase > 0.0 && !dropped {
                vec![increase]
            } else {
                Vec::new()
            };
            prop_assert_eq!(ordered, expected);
        }

        /// With any room, a `NO_CASH` row cuts at least one whole lot from the rounded change.
        #[test]
        fn every_no_cash_cuts_at_least_one_lot(
            lot_index in 0usize..LOTS.len(),
            held in -4_120i32..=4_120,
            target in -4_120i32..=4_120,
            price in 1.0f64..1_000.0,
            room in 0.05f64..3.0,
        ) {
            let lot = LOTS[lot_index];
            let cash = room * notional(lot, held, target, price) + 1.0;
            let case = lot_case(lot, held, target, price, cash);
            for row in case.rejections.iter().filter(|r| r.code == RejectCode::NoCash) {
                let cut = round_toward_zero(row.wanted_qty.abs(), lot) - row.allowed_qty.abs();
                prop_assert!(cut >= lot * (1.0 - 1e-9), "{row:?}");
            }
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

    /// Every subset of five symbols, as sorted lists without repeats.
    fn symbol_sets() -> Vec<Vec<&'static str>> {
        let symbols = ["A", "AB", "B", "C", "D"];
        (0..32u32)
            .map(|mask| {
                symbols
                    .iter()
                    .enumerate()
                    .filter(|(i, _)| mask & (1 << i) != 0)
                    .map(|(_, s)| *s)
                    .collect()
            })
            .collect()
    }

    fn numbered(symbols: &[&str], base: f64) -> BTreeMap<String, f64> {
        symbols
            .iter()
            .enumerate()
            .map(|(i, s)| ((*s).to_owned(), base + i as f64))
            .collect()
    }

    /// `clean` as it was written with `libm::pow`, the reference for the table.
    fn clean_with_pow(product: f64, step: f64) -> f64 {
        for decimals in 0..=12 {
            let scale = libm::pow(10.0, f64::from(decimals));
            let scaled = step * scale;
            if (scaled - scaled.round()).abs() <= 1e-9 * scaled.max(1.0) {
                return (product * scale).round() / scale;
            }
        }
        product
    }

    #[test]
    fn the_power_table_is_what_libm_pow_returns() {
        for (decimals, power) in POWERS_OF_TEN.iter().enumerate() {
            let want = libm::pow(10.0, decimals as f64);
            assert_eq!(power.to_bits(), want.to_bits(), "10^{decimals}");
        }
    }

    #[test]
    fn clean_gives_the_bits_of_the_pow_loop() {
        let steps = [
            1.0,
            0.5,
            0.25,
            0.3,
            3.0,
            0.1,
            0.01,
            0.007,
            0.0001,
            0.00001,
            1e-8,
            0.000_123,
            25.0,
            1.0 / 3.0,
        ];
        let mut x = 0.123_456_789_f64;
        for step in steps {
            for i in 0..2_000 {
                x = (x * 7.389_056_098 + 0.577_215_664).fract() * 1e4 / f64::from(i % 97 + 1);
                let units = (x / step).floor();
                let product = units * step;
                let got = clean(product, step);
                let want = clean_with_pow(product, step);
                assert_eq!(
                    got.to_bits(),
                    want.to_bits(),
                    "units {units} of step {step}"
                );
            }
        }
    }

    /// What [`clean_with_pow`], the code before the exact reading, took `step` for.
    fn old_reading(step: f64) -> Option<f64> {
        (0..=12)
            .map(|d| libm::pow(10.0, f64::from(d)))
            .find_map(|scale| {
                let scaled = step * scale;
                let near = (scaled - scaled.round()).abs() <= 1e-9 * scaled.max(1.0);
                near.then(|| scaled.round() / scale)
            })
    }

    /// The lots of the built-in profile and of the five that left the core for their official
    /// plugins.
    fn built_in_lots() -> Vec<f64> {
        let root = concat!(env!("CARGO_MANIFEST_DIR"), "/../..");
        let mut lots = Vec::new();
        let folders = ["vector_trading/profiles", "tests/fixtures/profiles"];
        for entry in folders
            .iter()
            .flat_map(|folder| std::fs::read_dir(format!("{root}/{folder}")).unwrap())
        {
            let path = entry.unwrap().path();
            if path.extension().is_some_and(|e| e == "yaml") {
                let text = std::fs::read_to_string(&path).unwrap();
                let lot = text.lines().find_map(|line| line.strip_prefix("lot_size:"));
                lots.push(lot.unwrap().trim().parse().unwrap());
            }
        }
        lots
    }

    #[test]
    fn clean_keeps_its_bits_on_the_lots_of_the_built_in_profiles() {
        let lots = built_in_lots();
        assert!(lots.len() >= 6, "{lots:?}");
        for lot in lots {
            assert_eq!(old_reading(lot), Some(lot));
            for i in 0..200_000u32 {
                // Every count up to 100,000, then ones up to 1e12.
                let units = if i < 100_000 {
                    f64::from(i)
                } else {
                    libm::pow(10.0, 5.0 + 7.0 * f64::from(i - 100_000) / 1e5).floor()
                };
                let product = units * lot;
                let (got, want) = (clean(product, lot), clean_with_pow(product, lot));
                assert_eq!(got.to_bits(), want.to_bits(), "{units} lots of {lot}");
            }
        }
    }

    proptest! {
        #![proptest_config(ProptestConfig::with_cases(20_000))]

        /// A decimal lot that was read as itself keeps the bits of every product. One that was read
        /// as another number now gives the nearest f64 to its own whole lots.
        #[test]
        fn clean_keeps_its_bits_on_decimal_lots_that_were_read_correctly(
            digits in 1u32..=14,
            part in 0.0f64..1.0,
            places in 0i32..=12,
            log_units in 0.0f64..9.0,
        ) {
            let most = 10i128.pow(digits);
            let mantissa = ((part * most as f64) as i128).clamp(1, most - 1);
            let lot = decimal(mantissa, -places);
            let units = libm::pow(10.0, log_units).floor();
            let product = units * lot;
            let (got, old) = (clean(product, lot), clean_with_pow(product, lot));
            if old_reading(lot) == Some(lot) {
                prop_assert_eq!(got.to_bits(), old.to_bits(), "{} lots of {}", units, lot);
            }
            let exact = units as i128 * mantissa;
            if exact < 1_000_000_000_000_000 {
                prop_assert_eq!(got, decimal(exact, -places), "{} lots of {}", units, lot);
            }
        }

        /// Up to 8 places and 8 digits the old code read every decimal lot, so the test above
        /// compares bits there and is not empty.
        #[test]
        fn short_decimal_lots_were_read_correctly(
            mantissa in 1i128..100_000_000,
            places in 0i32..=8,
        ) {
            let lot = decimal(mantissa, -places);
            prop_assert_eq!(old_reading(lot), Some(lot));
        }

        /// A lot that is no decimal of 12 places keeps the bits too: thirds and sevenths, binary
        /// noise beside a decimal, and any other f64. Only one that was read as 0 differs.
        #[test]
        fn clean_keeps_its_bits_on_lots_that_are_no_decimal_fraction(
            kind in 0u32..3,
            numerator in 1u32..1_000,
            denominator in 3u32..1_000,
            any in -10.0f64..3.0,
            log_units in 0.0f64..12.0,
        ) {
            let lot = match kind {
                0 => f64::from(numerator) / f64::from(denominator),
                1 => (f64::from(numerator) * 0.1).next_up(),
                _ => libm::pow(10.0, any),
            };
            let units = libm::pow(10.0, log_units).floor();
            let product = units * lot;
            let got = clean(product, lot);
            // Some of the drawn f64s are decimals of 12 places; the test above is about those.
            let places = format!("{lot}").split_once('.').map_or(0, |(_, part)| part.len());
            if places <= 12 {
                return Ok(());
            }
            if old_reading(lot) == Some(0.0) {
                prop_assert!((got - product).abs() <= 1e-9 * product, "{units} lots of {lot}");
            } else {
                let old = clean_with_pow(product, lot);
                prop_assert_eq!(got.to_bits(), old.to_bits(), "{} lots of {}", units, lot);
            }
        }
    }

    /// Holding 0.4 with target 0 gave no order, and cash 60 at price 100 bought 1.0.
    #[test]
    fn a_lot_of_9_or_12_places_is_not_a_whole_unit() {
        for (lot, bought) in [(1e-9, 0.598_201_798), (1e-12, 0.598_201_798_201)] {
            let (mut account, rules) = setup(false, lot, 0.0, 1_000.0);
            account.apply_trade("A", 0.4, 100.0, 0.0);
            let (intents, rejections) = run(&account, &rules, &[("A", 0.0)], &[("A", 100.0)]);
            assert_eq!(intents.len(), 1, "lot {lot}: {rejections:?}");
            assert_eq!(intents[0].delta_qty, -0.4, "lot {lot}");

            let (account, rules) = setup(false, lot, 0.0, 60.0);
            let (intents, rejections) = run(&account, &rules, &[("A", 1.0)], &[("A", 100.0)]);
            assert_eq!(intents.len(), 1, "lot {lot}: {rejections:?}");
            assert_eq!(intents[0].delta_qty, bought, "lot {lot}");
            assert_eq!(rejections[0].code, RejectCode::NoCash);
        }
    }

    /// The same two cases for a lot of 17.00000001, which counted as 17.
    #[test]
    fn a_lot_with_a_small_last_place_is_not_a_whole_number() {
        let lot = 17.000_000_01;
        let (mut account, rules) = setup(false, lot, 0.0, 10_000.0);
        account.apply_trade("A", 34.000_000_02, 100.0, 0.0);
        let (intents, _) = run(&account, &rules, &[("A", 0.0)], &[("A", 100.0)]);
        assert_eq!(intents.len(), 1);
        assert_eq!(intents[0].delta_qty, -34.000_000_02);

        let (account, rules) = setup(false, lot, 0.0, 6_000.0);
        let (intents, _) = run(&account, &rules, &[("A", 1.0)], &[("A", 100.0)]);
        assert_eq!(intents.len(), 1);
        assert_eq!(intents[0].delta_qty, 51.000_000_03);
    }

    #[test]
    fn a_kept_working_copy_gives_what_reconcile_gives() {
        let (base, rules) = setup(true, 0.01, 5.0, 100_000.0);
        let mut scratch = None;
        for held in symbol_sets() {
            for wanted in symbol_sets() {
                let mut account = base.clone();
                for (i, symbol) in held.iter().enumerate() {
                    let qty = if i % 2 == 0 { 40.0 } else { -25.0 };
                    account.apply_trade(symbol, qty, 50.0 + i as f64, 0.5);
                }
                // Targets without a price ("D"), held symbols without a target or a price.
                let mut targets = numbered(&wanted, 0.05);
                targets.insert("Z".to_owned(), 0.1);
                let mut prices = numbered(&["A", "AB", "B", "C"], 60.0);
                prices.remove(wanted.first().copied().unwrap_or("C"));
                let config = ReconcileConfig::default();
                let want = reconcile(&targets, &prices, &account, &rules, &config, 7);
                let mut rejections = vec![rejection(1, "kept", 1.0, 0.0, RejectCode::NoCash)];
                let intents = reconcile_with(
                    &targets,
                    &prices,
                    &account,
                    &rules,
                    &config,
                    7,
                    &mut scratch,
                    &mut rejections,
                );
                assert_eq!(intents, want.0, "{held:?} {wanted:?}");
                assert_eq!(rejections.remove(0).symbol, "kept");
                assert_eq!(rejections, want.1, "{held:?} {wanted:?}");
            }
        }
    }
}
