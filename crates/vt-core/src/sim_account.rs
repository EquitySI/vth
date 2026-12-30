//! `SimAccount`: the one account model of version 1 (Spec 08, section 3).
//!
//! Cash plus signed positions at average cost, fees as a share of traded value, optional leverage.
//! No lots, borrow cost, funding or margin calls.

use std::collections::btree_map;
use std::collections::BTreeMap;
use std::iter::Peekable;
use std::sync::Arc;

use crate::account::{usable_price, Account, Prices};
use crate::error::{VtError, VtResult};
use crate::profile::MarketProfile;
use crate::types::{AccountSnapshot, DateTimeNs, Fill, OrderSide, PositionView, BPS};

/// A position is flat when the remaining size is this small relative to the trade.
const FLAT_REL_TOL: f64 = 1e-9;

/// Powers of ten for the decimal sum: at most 12 places, as `clean` in `reconciler.rs`.
const POW10: [f64; 13] = [
    1.0, 1e1, 1e2, 1e3, 1e4, 1e5, 1e6, 1e7, 1e8, 1e9, 1e10, 1e11, 1e12,
];

/// Integer units stay exact in f64, the sum of two included (below 2^53).
const MAX_UNITS: f64 = 1e15;

/// The fewest decimal places `p` such that `x` is the nearest f64 to a decimal with `p` places.
fn decimal_places(x: f64) -> Option<usize> {
    POW10.iter().position(|&scale| {
        let units = (x * scale).round();
        units.abs() < MAX_UNITS && units / scale == x
    })
}

/// The nearest f64 to the exact decimal sum of `q0` and `dq`, or the binary sum when either is
/// not a short decimal.
fn decimal_sum(q0: f64, dq: f64) -> f64 {
    let (Some(p0), Some(p1)) = (decimal_places(q0), decimal_places(dq)) else {
        return q0 + dq;
    };
    let Some(&scale) = POW10.get(p0.max(p1)) else {
        return q0 + dq;
    };
    let (a, b) = ((q0 * scale).round(), (dq * scale).round());
    if a.abs().max(b.abs()) >= MAX_UNITS {
        return q0 + dq;
    }
    (a + b) / scale
}

/// One open position.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Position {
    /// Signed quantity (long positive).
    pub qty: f64,
    /// Average entry price.
    pub avg_price: f64,
}

/// What one fill did to the account.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct TradeEffect {
    /// Realized PnL before the fee (zero for an opening or adding fill).
    pub realized: f64,
    /// Fee charged.
    pub fee: f64,
    /// The fill closed, reduced or flipped an existing position.
    pub reduces: bool,
}

impl TradeEffect {
    /// Realized PnL net of the fee: what `Account::apply_fill` returns.
    pub fn net(&self) -> f64 {
        self.realized - self.fee
    }
}

/// The simulated account.
#[derive(Debug)]
pub struct SimAccount {
    profile: Arc<MarketProfile>,
    initial_cash: f64,
    max_leverage: f64,
    cash_buffer_pct: f64,
    cash: f64,
    positions: BTreeMap<String, Position>,
    last_price: BTreeMap<String, f64>,
    realized_pnl: f64,
    fees_paid: f64,
}

impl SimAccount {
    /// Creates an account. `max_leverage` defaults to the profile value. Returns `ConfigError`
    /// for a non-positive cash or leverage or a buffer outside `[0, 1)`.
    pub fn new(
        profile: Arc<MarketProfile>,
        initial_cash: f64,
        max_leverage: Option<f64>,
        cash_buffer_pct: f64,
    ) -> VtResult<SimAccount> {
        let max_leverage = max_leverage.unwrap_or(profile.max_leverage);
        let mut problems = Vec::new();
        if !(initial_cash.is_finite() && initial_cash > 0.0) {
            problems.push(format!("initial_cash must be > 0, got {initial_cash}"));
        }
        if !(max_leverage.is_finite() && max_leverage > 0.0) {
            problems.push(format!("max_leverage must be > 0, got {max_leverage}"));
        }
        if !(cash_buffer_pct.is_finite() && (0.0..1.0).contains(&cash_buffer_pct)) {
            problems.push(format!(
                "cash_buffer_pct must be in [0, 1), got {cash_buffer_pct}"
            ));
        }
        if !problems.is_empty() {
            return Err(VtError::config(format!(
                "invalid account settings: {}. Fix the values and retry.",
                problems.join("; ")
            )));
        }
        Ok(SimAccount {
            profile,
            initial_cash,
            max_leverage,
            cash_buffer_pct,
            cash: initial_cash,
            positions: BTreeMap::new(),
            last_price: BTreeMap::new(),
            realized_pnl: 0.0,
            fees_paid: 0.0,
        })
    }

    /// Starting cash.
    pub fn initial_cash(&self) -> f64 {
        self.initial_cash
    }

    /// Leverage limit used for buying power.
    pub fn max_leverage(&self) -> f64 {
        self.max_leverage
    }

    /// Cash balance.
    pub fn cash(&self) -> f64 {
        self.cash
    }

    /// Realized PnL so far, before fees.
    pub fn realized_pnl(&self) -> f64 {
        self.realized_pnl
    }

    /// Fees paid so far.
    pub fn fees_paid(&self) -> f64 {
        self.fees_paid
    }

    /// Open positions by symbol.
    pub fn positions(&self) -> &BTreeMap<String, Position> {
        &self.positions
    }

    /// Records the latest known price of each symbol in `prices`. Symbols that later have no bar
    /// are valued at this price.
    pub fn mark(&mut self, prices: &Prices) {
        // Both maps are sorted, so the known symbols are found by one forward walk; only new
        // symbols are inserted (and allocated) after it.
        let mut new_symbols = Vec::new();
        let mut slots = self.last_price.iter_mut().peekable();
        for (symbol, price) in prices {
            if !usable_price(*price) {
                continue;
            }
            while slots.next_if(|(known, _)| *known < symbol).is_some() {}
            match slots.peek_mut() {
                Some((known, slot)) if *known == symbol => **slot = *price,
                _ => new_symbols.push((symbol, *price)),
            }
        }
        for (symbol, price) in new_symbols {
            self.last_price.insert(symbol.clone(), price);
        }
    }

    /// Each position with the price that values it, in symbol order: a usable one of `prices`, else
    /// the last known price, else the average cost. The positions and both price maps are sorted, so the
    /// prices are read by forward walks instead of a search per position.
    fn valued<'a>(
        &'a self,
        prices: &'a Prices,
    ) -> impl Iterator<Item = (&'a String, &'a Position, f64)> + 'a {
        let mut given = prices.iter().peekable();
        let mut known = self.last_price.iter().peekable();
        self.positions.iter().map(move |(symbol, position)| {
            let price = seek(&mut given, symbol)
                .filter(|price| usable_price(*price))
                .or_else(|| seek(&mut known, symbol))
                .unwrap_or(position.avg_price);
            (symbol, position, price)
        })
    }

    /// Sum of `|qty * price|`.
    pub fn gross(&self, prices: &Prices) -> f64 {
        self.valued(prices)
            .map(|(_, p, price)| (p.qty * price).abs())
            .sum()
    }

    /// Signed sum of `qty * price`.
    pub fn positions_value(&self, prices: &Prices) -> f64 {
        self.valued(prices).map(|(_, p, price)| p.qty * price).sum()
    }

    /// `sum(qty * (price - avg_price))`.
    pub fn unrealized_pnl(&self, prices: &Prices) -> f64 {
        self.valued(prices)
            .map(|(_, p, price)| p.qty * (price - p.avg_price))
            .sum()
    }

    /// Applies a trade of signed quantity `dq` at `price` with `fee` (average-cost method,
    /// Spec 08 section 3.5).
    ///
    /// Flat is decided on the binary sum `q0 + dq`; otherwise the new quantity is the decimal
    /// sum, so holding 1000 and selling 999.999 leaves `0.001`.
    pub fn apply_trade(&mut self, symbol: &str, dq: f64, price: f64, fee: f64) -> TradeEffect {
        let slot = self.positions.get_mut(symbol);
        let (q0, a0) = slot.as_ref().map_or((0.0, 0.0), |p| (p.qty, p.avg_price));
        let opposite = q0 != 0.0 && (q0 > 0.0) != (dq > 0.0);
        let scale = dq.abs().max(q0.abs());
        let flat = (q0 + dq).abs() <= FLAT_REL_TOL * scale;
        let new_qty = decimal_sum(q0, dq);
        let (new_avg, realized) = if !opposite {
            let avg = if new_qty == 0.0 {
                0.0
            } else {
                (q0 * a0 + dq * price) / new_qty
            };
            (avg, 0.0)
        } else if dq.abs() <= q0.abs() {
            (a0, -dq * (price - a0))
        } else {
            (price, q0 * (price - a0))
        };
        if flat {
            self.positions.remove(symbol);
        } else {
            let position = Position {
                qty: new_qty,
                avg_price: new_avg,
            };
            match slot {
                Some(slot) => *slot = position,
                None => {
                    self.positions.insert(symbol.to_owned(), position);
                }
            }
        }
        self.cash -= dq * price + fee;
        self.realized_pnl += realized;
        self.fees_paid += fee;
        if usable_price(price) {
            set_price(&mut self.last_price, symbol, price);
        }
        TradeEffect {
            realized,
            fee,
            reduces: opposite,
        }
    }
}

impl Clone for SimAccount {
    fn clone(&self) -> Self {
        SimAccount {
            profile: Arc::clone(&self.profile),
            initial_cash: self.initial_cash,
            max_leverage: self.max_leverage,
            cash_buffer_pct: self.cash_buffer_pct,
            cash: self.cash,
            positions: self.positions.clone(),
            last_price: self.last_price.clone(),
            realized_pnl: self.realized_pnl,
            fees_paid: self.fees_paid,
        }
    }

    /// Makes `self` equal to `source`, keeping the allocated symbols of a map whose symbols are
    /// the same.
    fn clone_from(&mut self, source: &Self) {
        let SimAccount {
            profile,
            initial_cash,
            max_leverage,
            cash_buffer_pct,
            cash,
            positions,
            last_price,
            realized_pnl,
            fees_paid,
        } = source;
        self.profile = Arc::clone(profile);
        self.initial_cash = *initial_cash;
        self.max_leverage = *max_leverage;
        self.cash_buffer_pct = *cash_buffer_pct;
        self.cash = *cash;
        copy_map(&mut self.positions, positions);
        copy_map(&mut self.last_price, last_price);
        self.realized_pnl = *realized_pnl;
        self.fees_paid = *fees_paid;
    }
}

/// Makes `target` equal to `source`; when both hold the same symbols, only the values are copied.
fn copy_map<V: Copy>(target: &mut BTreeMap<String, V>, source: &BTreeMap<String, V>) {
    if target.keys().eq(source.keys()) {
        for (slot, value) in target.values_mut().zip(source.values()) {
            *slot = *value;
        }
    } else {
        *target = source.clone();
    }
}

/// The value of `key` in the walk `entries`, whose keys of earlier calls were smaller.
fn seek(entries: &mut Peekable<btree_map::Iter<'_, String, f64>>, key: &str) -> Option<f64> {
    while entries.next_if(|(k, _)| k.as_str() < key).is_some() {}
    entries
        .peek()
        .filter(|(k, _)| k.as_str() == key)
        .map(|(_, price)| **price)
}

/// Sets `prices[symbol] = price`, allocating the key only when the symbol is new.
fn set_price(prices: &mut BTreeMap<String, f64>, symbol: &str, price: f64) {
    match prices.get_mut(symbol) {
        Some(slot) => *slot = price,
        None => {
            prices.insert(symbol.to_owned(), price);
        }
    }
}

impl Account for SimAccount {
    fn profile(&self) -> &MarketProfile {
        &self.profile
    }

    fn equity(&self, prices: &Prices) -> f64 {
        self.cash + self.positions_value(prices)
    }

    fn position_qty(&self, symbol: &str) -> f64 {
        self.positions.get(symbol).map_or(0.0, |p| p.qty)
    }

    /// Spec 08 section 3.4: `max(0, room) / (price * (1 + max(1, L) * fee_rate))`, with
    /// `room = equity * L * (1 - buffer) - gross`.
    ///
    /// After a fill of that size at `price`, `L * equity - gross >= buffer * L * equity` (before
    /// rounding to the lot), so the bound `gross <= equity * L` holds with the whole buffer left as
    /// slack for a fill above the decision price. The fee counts `L` times because every unit of
    /// it lowers equity, and so the limit, by `L` units. At `L <= 1` the factor is `1`, the rule
    /// the buffer was sized for.
    fn max_open_qty(&self, _symbol: &str, side: OrderSide, price: f64, prices: &Prices) -> f64 {
        if side == OrderSide::Sell && !self.profile.allow_short {
            return 0.0;
        }
        if !usable_price(price) {
            return 0.0;
        }
        let fee_rate = self.profile.taker_fee_bps * BPS;
        let room = self.equity(prices) * self.max_leverage * (1.0 - self.cash_buffer_pct)
            - self.gross(prices);
        // The fee of the fill lowers equity, so the limit, by `max_leverage` units per unit of
        // fee: the whole fee counts at the leverage it uses up, never less than 1.
        room.max(0.0) / (price * (1.0 + self.max_leverage.max(1.0) * fee_rate))
    }

    fn apply_fill(&mut self, fill: &Fill) -> f64 {
        self.apply_trade(&fill.symbol, fill.signed_qty(), fill.price, fill.fee)
            .net()
    }

    fn snapshot(&self, prices: &Prices, at: DateTimeNs) -> AccountSnapshot {
        let mut positions = Vec::with_capacity(self.positions.len());
        for (symbol, p, market_price) in self.valued(prices) {
            positions.push(PositionView {
                symbol: symbol.clone(),
                qty: p.qty,
                avg_price: p.avg_price,
                market_price,
                market_value: p.qty * market_price,
                unrealized_pnl: p.qty * (market_price - p.avg_price),
            });
        }
        let positions_value: f64 = positions.iter().map(|p| p.market_value).sum();
        let gross: f64 = positions.iter().map(|p| p.market_value.abs()).sum();
        let equity = self.cash + positions_value;
        let share = |x: f64| if equity > 0.0 { x / equity } else { 0.0 };
        AccountSnapshot {
            datetime: at,
            equity,
            cash: self.cash,
            positions_value,
            realized_pnl: self.realized_pnl,
            fees_paid: self.fees_paid,
            gross_exposure: share(gross),
            net_exposure: share(positions_value),
            positions,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn profile(allow_short: bool) -> Arc<MarketProfile> {
        Arc::new(
            MarketProfile::from_dict(&json!({
                "market_id": "t", "currency": "USDT", "timezone": "UTC",
                "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
                "allow_short": allow_short, "max_leverage": if allow_short { 2.0 } else { 1.0 },
                "lot_size": 0.01, "taker_fee_bps": 10.0
            }))
            .unwrap(),
        )
    }

    fn account(allow_short: bool, cash: f64) -> SimAccount {
        SimAccount::new(profile(allow_short), cash, Some(1.0), 0.002).unwrap()
    }

    fn prices(pairs: &[(&str, f64)]) -> Prices {
        pairs.iter().map(|(s, p)| ((*s).to_owned(), *p)).collect()
    }

    /// Spec 08 example E10: average cost, reduction, flip.
    #[test]
    fn e10_average_cost_and_flip() {
        let mut a = account(true, 10_000.0);
        a.apply_trade("A", 2.0, 100.0, 0.0);
        a.apply_trade("A", 2.0, 110.0, 0.0);
        assert_eq!(a.positions()["A"].qty, 4.0);
        assert_eq!(a.positions()["A"].avg_price, 105.0);
        let sell = a.apply_trade("A", -3.0, 120.0, 0.0);
        assert_eq!(sell.realized, 45.0);
        assert!(sell.reduces);
        assert_eq!(a.positions()["A"].qty, 1.0);
        assert_eq!(a.positions()["A"].avg_price, 105.0);
        let flip = a.apply_trade("A", -3.0, 100.0, 0.0);
        assert_eq!(flip.realized, -5.0);
        assert_eq!(a.positions()["A"].qty, -2.0);
        assert_eq!(a.positions()["A"].avg_price, 100.0);
    }

    #[test]
    fn closing_exactly_removes_the_position() {
        let mut a = account(false, 1_000.0);
        a.apply_trade("A", 3.0, 10.0, 0.0);
        a.apply_trade("A", -3.0, 12.0, 0.0);
        assert!(a.positions().is_empty());
        assert_eq!(a.realized_pnl(), 6.0);
    }

    fn qty_bits(a: &SimAccount, symbol: &str) -> Option<u64> {
        a.positions().get(symbol).map(|p| p.qty.to_bits())
    }

    /// Holding 1000 and selling 999.999 leaves `0.001`, not `0.0009999999999763531`.
    #[test]
    fn a_large_reduction_leaves_the_decimal_rest() {
        let mut a = account(false, 1e9);
        a.apply_trade("A", 1_000.0, 1.0, 0.0);
        let sell = a.apply_trade("A", -999.999, 1.25, 0.5);
        assert_eq!(qty_bits(&a, "A"), Some(0.001f64.to_bits()));
        assert_eq!(a.positions()["A"].avg_price, 1.0);
        assert_eq!(sell.realized, 999.999 * 0.25);
        assert!((sell.realized - 249.99975).abs() < 1e-9);
        assert_eq!(a.cash(), 1e9 - 1_000.0 - (-999.999 * 1.25 + 0.5));
        assert!((a.cash() - 1_000_000_249.498_75).abs() < 1e-6);
    }

    /// Venue dust is stored as given and keeps its decimals.
    #[test]
    fn venue_dust_keeps_its_decimals() {
        let mut a = account(false, 1e9);
        a.apply_trade("A", 0.07765227, 64_321.5, 0.0);
        assert_eq!(qty_bits(&a, "A"), Some(0.07765227f64.to_bits()));
        a.apply_trade("A", -0.07765, 64_321.5, 0.0);
        assert_eq!(qty_bits(&a, "A"), Some(0.00000227f64.to_bits()));
        a.apply_trade("A", 0.05, 64_321.5, 0.0);
        assert_eq!(qty_bits(&a, "A"), Some(0.05000227f64.to_bits()));
        a.apply_trade("B", 2.00000003, 1.0, 0.0);
        a.apply_trade("B", -2.0, 1.0, 0.0);
        assert_eq!(qty_bits(&a, "B"), Some(0.00000003f64.to_bits()));
        a.apply_trade("C", 0.07765999999999501, 1.0, 0.0);
        assert_eq!(qty_bits(&a, "C"), Some(0.07765999999999501f64.to_bits()));
    }

    /// The flat rule and the binary sum outside short decimals are as before.
    #[test]
    fn the_flat_rule_and_long_values_are_unchanged() {
        let mut a = account(false, 1e9);
        a.apply_trade("A", 1e6, 1.0, 0.0);
        a.apply_trade("A", -999_999.999_999_99, 1.0, 0.0);
        assert_eq!(qty_bits(&a, "A"), None);
        let third = 1.0 / 3.0;
        a.apply_trade("B", third, 1.0, 0.0);
        a.apply_trade("B", third, 1.0, 0.0);
        assert_eq!(qty_bits(&a, "B"), Some((third + third).to_bits()));
        a.apply_trade("C", 1e7, 1.0, 0.0);
        a.apply_trade("C", 0.00000001, 1.0, 0.0);
        assert_eq!(qty_bits(&a, "C"), Some((1e7 + 0.00000001f64).to_bits()));
    }

    /// The decimal sum takes at most 12 places, each side under 1e15 units of the common place;
    /// any other pair keeps the binary sum.
    #[test]
    fn the_decimal_sum_stops_at_its_domain() {
        let mut a = account(false, 1e9);
        a.apply_trade("A", 0.000_100_000_005, 1.0, 0.0);
        a.apply_trade("A", -0.0001, 1.0, 0.0);
        assert_eq!(qty_bits(&a, "A"), Some(0.000_000_000_005f64.to_bits()));
        // 18470054.4 is short on its own, but 1.8e15 units at the 8 places of the other side.
        let (held, bought) = (18_470_054.4, 0.001_236_47);
        a.apply_trade("B", held, 1.0, 0.0);
        a.apply_trade("B", bought, 1.0, 0.0);
        assert_eq!(qty_bits(&a, "B"), Some((held + bought).to_bits()));
    }

    /// Flat is decided on the binary sum; an added position's average divides by the stored
    /// decimal sum.
    #[test]
    fn flat_comes_first_and_the_average_uses_the_stored_quantity() {
        let mut a = account(false, 1e9);
        // The binary rest 0.0010000000474974513 is over 1e-9 of 1e6; the decimal rest is not.
        a.apply_trade("A", 1e6, 1.0, 0.0);
        a.apply_trade("A", -999_999.999, 1.0, 0.0);
        assert_eq!(qty_bits(&a, "A"), Some(0.001f64.to_bits()));
        a.apply_trade("B", 0.1, 10.0, 0.0);
        a.apply_trade("B", 0.2, 20.0, 0.0);
        assert_eq!(qty_bits(&a, "B"), Some(0.3f64.to_bits()));
        assert_eq!(
            a.positions()["B"].avg_price,
            (0.1 * 10.0 + 0.2 * 20.0) / 0.3
        );
    }

    /// Lots 100 to 1e-8, in units of 1e-8.
    const LOT_UNITS: [i128; 6] = [10_000_000_000, 100_000_000, 1_000_000, 100_000, 1_000, 1];

    /// Positions and trades stay under 1e7, 1e15 units of 1e-8.
    const CAP: i128 = 1_000_000_000_000_000;

    /// The nearest `f64` to `units * 1e-8`.
    fn at_8(units: i128) -> f64 {
        format!("{units}e-8").parse().unwrap_or(f64::NAN)
    }

    /// The next trade of a chain in units of 1e-8, or 0 for none.
    fn next_trade(position: i128, lot: i128, kind: u8, draw: u64) -> i128 {
        let sign = if position < 0 { -1 } else { 1 };
        let draw = i128::from(draw);
        let trade = match kind {
            0 => -position,
            1 => -position - sign * lot * (1 + draw % 1_000),
            2 => sign * lot * (1 + draw % 5) - position,
            3 => sign * lot * (1 + draw % 1_000),
            4 => sign * lot * (1 + draw % (10_000_000_000i128).min(CAP / (2 * lot))),
            _ => (1 - 2 * (draw % 2)) * lot * (1 + draw % 100),
        };
        let inside = trade.abs() < CAP && (position + trade).abs() < CAP;
        if inside {
            trade
        } else {
            0
        }
    }

    proptest::proptest! {
        /// After every fill the position is the nearest f64 to the exact decimal position, or
        /// flat by the 1e-9 rule; the mirrored chain is its exact negative.
        #[test]
        fn chains_of_decimal_fills_hold_the_exact_position(
            lot_index in 0usize..LOT_UNITS.len(),
            seed in proptest::option::of(-100_000_000_000_000i64..100_000_000_000_000),
            steps in proptest::collection::vec((0u8..6, proptest::prelude::any::<u64>()), 50),
        ) {
            let lot = LOT_UNITS[lot_index];
            let mut long = account(true, 1e9);
            let mut short = account(true, 1e9);
            let mut position: i128 = 0;
            for step in 0..=steps.len() {
                let trade = match step.checked_sub(1).and_then(|i| steps.get(i)) {
                    None => seed.map_or(0, i128::from),
                    Some(&(kind, draw)) => next_trade(position, lot, kind, draw),
                };
                if trade == 0 {
                    continue;
                }
                let (q0, dq) = (at_8(position), at_8(trade));
                long.apply_trade("A", dq, 1.0, 0.0);
                short.apply_trade("A", -dq, 1.0, 0.0);
                let flat = (q0 + dq).abs() <= FLAT_REL_TOL * q0.abs().max(dq.abs());
                position = if flat { 0 } else { position + trade };
                let expected = (position != 0).then(|| at_8(position).to_bits());
                proptest::prop_assert_eq!(qty_bits(&long, "A"), expected, "{} {}", q0, dq);
                let mirrored = qty_bits(&short, "A").map(|b| (-f64::from_bits(b)).to_bits());
                proptest::prop_assert_eq!(mirrored, expected);
            }
        }
    }

    #[test]
    fn a_short_buyback_realizes_the_gain() {
        let mut a = account(true, 1_000.0);
        a.apply_trade("A", -2.0, 50.0, 0.0);
        let back = a.apply_trade("A", 2.0, 40.0, 0.0);
        assert_eq!(back.realized, 20.0);
        assert!(a.positions().is_empty());
    }

    #[test]
    fn fee_lowers_cash_and_the_net_realized() {
        let mut a = account(false, 1_000.0);
        let open = a.apply_trade("A", 1.0, 100.0, 0.1);
        assert_eq!(open.net(), -0.1);
        assert_eq!(a.cash(), 1_000.0 - 100.0 - 0.1);
        let close = a.apply_trade("A", -1.0, 110.0, 0.11);
        assert!((close.net() - (10.0 - 0.11)).abs() < 1e-12);
        assert!((a.fees_paid() - 0.21).abs() < 1e-12);
    }

    #[test]
    fn accounting_identity_holds() {
        let mut a = account(true, 5_000.0);
        a.apply_trade("A", 10.0, 100.0, 1.0);
        a.apply_trade("B", -5.0, 40.0, 0.2);
        a.apply_trade("A", -4.0, 105.0, 0.42);
        let p = prices(&[("A", 98.0), ("B", 42.0)]);
        let lhs = a.equity(&p) - a.initial_cash();
        let rhs = a.realized_pnl() + a.unrealized_pnl(&p) - a.fees_paid();
        assert!((lhs - rhs).abs() < 1e-9, "{lhs} vs {rhs}");
    }

    #[test]
    fn missing_price_uses_last_known_then_average_cost() {
        let mut a = account(false, 1_000.0);
        a.apply_trade("A", 2.0, 100.0, 0.0);
        assert_eq!(a.equity(&Prices::new()), 800.0 + 200.0);
        a.mark(&prices(&[("A", 110.0)]));
        assert_eq!(a.equity(&Prices::new()), 800.0 + 220.0);
        assert_eq!(a.equity(&prices(&[("A", 90.0)])), 800.0 + 180.0);
    }

    #[test]
    fn buying_power_follows_the_formula() {
        let a = account(false, 10_000.0);
        let q = a.max_open_qty("A", OrderSide::Buy, 50.0, &Prices::new());
        // 10_000 * 0.998 / (50 * 1.001)
        assert!((q - 9_980.0 / 50.05).abs() < 1e-9);
        assert_eq!(
            a.max_open_qty("A", OrderSide::Sell, 50.0, &Prices::new()),
            0.0
        );
    }

    /// The formula of Spec 08 section 3.4 before the fee of a fill counted against the limit.
    fn old_max_open_qty(a: &SimAccount, price: f64) -> f64 {
        let room =
            a.equity(&Prices::new()) * a.max_leverage() * (1.0 - 0.002) - a.gross(&Prices::new());
        room.max(0.0) / (price * (1.0 + 10.0 * BPS))
    }

    /// Cash 10_000, leverage 5, 10 bps, buffer 0.002, price 100: the fee of the fill lowers
    /// equity, and so the limit, by 5 units per unit of fee. The size is cut for that.
    #[test]
    fn leverage_above_one_charges_the_fee_at_the_leverage_it_uses_up() {
        let mut a = SimAccount::new(profile(true), 10_000.0, Some(5.0), 0.002).unwrap();
        let q = a.max_open_qty("A", OrderSide::Buy, 100.0, &Prices::new());
        // 10_000 * 5 * 0.998 / (100 * (1 + 5 * 0.001)) = 49_900 / 100.5
        assert!((q - 49_900.0 / 100.5).abs() < 1e-9, "{q}");
        let lots = (q / 0.01).floor() * 0.01;
        assert!((lots - 496.51).abs() < 1e-9, "{lots}");
        let fee = lots * 100.0 * 10.0 * BPS;
        a.apply_trade("A", lots, 100.0, fee);
        let equity = a.equity(&Prices::new());
        let gross = a.gross(&Prices::new());
        assert!(gross <= equity * 5.0, "gross {gross} over {}", equity * 5.0);
        // At least the whole buffer stays as slack for a fill above the decision price.
        assert!(equity * 5.0 - gross >= 0.002 * 5.0 * equity - 1e-9);
    }

    /// The same for a short: the rule does not depend on the side.
    #[test]
    fn a_short_at_leverage_above_one_mirrors_the_long() {
        let mut a = SimAccount::new(profile(true), 10_000.0, Some(5.0), 0.002).unwrap();
        let q = a.max_open_qty("A", OrderSide::Sell, 100.0, &Prices::new());
        assert!((q - 49_900.0 / 100.5).abs() < 1e-9, "{q}");
        let lots = (q / 0.01).floor() * 0.01;
        a.apply_trade("A", -lots, 100.0, lots * 100.0 * 10.0 * BPS);
        let equity = a.equity(&Prices::new());
        assert!(a.gross(&Prices::new()) <= equity * 5.0);
    }

    /// At leverage 1 or below the result is bit for bit the old formula.
    #[test]
    fn leverage_one_or_below_is_bit_identical_to_the_old_formula() {
        for leverage in [0.25, 0.5, 0.999, 1.0] {
            let mut a = SimAccount::new(profile(true), 10_000.0, Some(leverage), 0.002).unwrap();
            for held in [0.0, 12.5, 40.0] {
                if held > 0.0 {
                    a.apply_trade("B", held, 20.0, 0.0);
                }
                for price in [50.0, 7.3, 100.0] {
                    let new = a.max_open_qty("A", OrderSide::Buy, price, &Prices::new());
                    assert_eq!(new.to_bits(), old_max_open_qty(&a, price).to_bits());
                }
            }
        }
    }

    #[test]
    fn buying_power_shrinks_with_gross() {
        let mut a = account(false, 10_000.0);
        a.apply_trade("A", 50.0, 100.0, 0.0);
        let q = a.max_open_qty("B", OrderSide::Buy, 10.0, &Prices::new());
        assert!((q - (9_980.0 - 5_000.0) / 10.01).abs() < 1e-9);
    }

    #[test]
    fn snapshot_reports_exposure_as_a_share_of_equity() {
        let mut a = account(true, 1_000.0);
        a.apply_trade("A", 5.0, 100.0, 0.0);
        a.apply_trade("B", -2.0, 50.0, 0.0);
        let s = a.snapshot(&prices(&[("A", 100.0), ("B", 50.0)]), 7);
        assert_eq!(s.datetime, 7);
        assert_eq!(s.positions.len(), 2);
        assert_eq!(s.positions_value, 400.0);
        assert!((s.equity - 1_000.0).abs() < 1e-12);
        assert!((s.gross_exposure - 0.6).abs() < 1e-12);
        assert!((s.net_exposure - 0.4).abs() < 1e-12);
    }

    #[test]
    fn invalid_settings_are_reported_together() {
        let err = SimAccount::new(profile(false), -1.0, Some(0.0), 1.5).unwrap_err();
        assert!(err.message.contains("initial_cash"));
        assert!(err.message.contains("max_leverage"));
        assert!(err.message.contains("cash_buffer_pct"));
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

    /// An account that holds `symbols`, long and short in turn.
    fn holding(symbols: &[&str], base: f64) -> SimAccount {
        let mut a = account(true, 100_000.0);
        for (i, symbol) in symbols.iter().enumerate() {
            let qty = if i % 2 == 0 {
                1.0 + i as f64
            } else {
                -2.0 - i as f64
            };
            a.apply_trade(symbol, qty, base + i as f64, 0.1);
        }
        a
    }

    #[test]
    fn clone_from_gives_what_clone_gives() {
        for kept in symbol_sets() {
            for copied in symbol_sets() {
                let source = holding(&copied, 50.0);
                let mut target = holding(&kept, 10.0);
                target.mark(&numbered(&["D"], 3.0));
                target.clone_from(&source);
                assert_eq!(format!("{target:?}"), format!("{:?}", source.clone()));
            }
        }
    }

    #[test]
    fn mark_is_a_loop_of_set_price() {
        for known in symbol_sets() {
            for marked in symbol_sets() {
                let mut a = account(true, 1_000.0);
                a.mark(&numbered(&known, 10.0));
                let mut new = numbered(&marked, 20.0);
                for (i, price) in new.values_mut().enumerate() {
                    match i % 4 {
                        1 => *price = f64::NAN,
                        3 => *price = 0.0,
                        _ => {}
                    }
                }
                let mut want = a.last_price.clone();
                for (symbol, price) in &new {
                    if price.is_finite() && *price > 0.0 {
                        set_price(&mut want, symbol, *price);
                    }
                }
                a.mark(&new);
                assert_eq!(a.last_price, want, "{known:?} then {marked:?}");
            }
        }
    }

    #[test]
    fn valuation_reads_the_prices_a_search_reads() {
        for held in symbol_sets() {
            for known in symbol_sets() {
                for given in symbol_sets() {
                    let mut a = holding(&held, 20.0);
                    a.last_price = numbered(&known, 30.0);
                    let prices = numbered(&given, 40.0);
                    let price_of = |symbol: &str, p: &Position| {
                        prices
                            .get(symbol)
                            .or_else(|| a.last_price.get(symbol))
                            .copied()
                            .unwrap_or(p.avg_price)
                    };
                    let gross: f64 = a
                        .positions
                        .iter()
                        .map(|(s, p)| (p.qty * price_of(s, p)).abs())
                        .sum();
                    let value: f64 = a
                        .positions
                        .iter()
                        .map(|(s, p)| p.qty * price_of(s, p))
                        .sum();
                    let unrealized: f64 = a
                        .positions
                        .iter()
                        .map(|(s, p)| p.qty * (price_of(s, p) - p.avg_price))
                        .sum();
                    let case = format!("{held:?} {known:?} {given:?}");
                    assert_eq!(a.gross(&prices).to_bits(), gross.to_bits(), "{case}");
                    assert_eq!(
                        a.positions_value(&prices).to_bits(),
                        value.to_bits(),
                        "{case}"
                    );
                    let got = a.unrealized_pnl(&prices);
                    assert_eq!(got.to_bits(), unrealized.to_bits(), "{case}");
                    let snapshot = a.snapshot(&prices, 1);
                    for (view, (s, p)) in snapshot.positions.iter().zip(&a.positions) {
                        assert_eq!(view.market_price.to_bits(), price_of(s, p).to_bits());
                    }
                }
            }
        }
    }

    /// REC-R4: every kind of account, long and short, answers a bad price as it answers none.
    /// Before a mark that is the average cost, after one the last good price.
    #[test]
    fn a_bad_price_is_answered_as_no_price_by_every_kind_of_account() {
        use crate::sim::kinds::KindAccount;

        let kinds = [
            ("spot", json!({"allow_short": true}), [1.0, -1.0].as_slice()),
            (
                "stock",
                json!({"allow_short": false, "settlement_days": 2, "sell_tax_bps": 10.0}),
                &[1.0],
            ),
            (
                "future",
                json!({
                    "allow_short": true, "contract_multiplier": 10.0, "initial_margin_pct": 0.2,
                    "maintenance_margin_pct": 0.15, "at_expiry": "roll"
                }),
                &[1.0, -1.0],
            ),
        ];
        let bad = [
            f64::NAN,
            f64::INFINITY,
            f64::NEG_INFINITY,
            0.0,
            -0.0,
            -f64::MIN_POSITIVE,
            -100.0,
        ];
        // `Debug` writes the shortest text of each f64, so equal texts are equal bits.
        let answers = |a: &KindAccount, prices: &Prices| {
            let sides = [OrderSide::Buy, OrderSide::Sell];
            format!(
                "{:?} {:?} {:?} {:?} {:?} {:?} {:?} {:?}",
                a.equity(prices),
                a.positions_value(prices),
                a.gross(prices),
                a.net(prices),
                a.inner().unrealized_pnl(prices),
                sides.map(|side| a.max_open_qty("B", side, 50.0, prices)),
                sides.map(|side| a.fill_limit("B", side, 1.0, 50.0, prices)),
                a.snapshot(prices, 1),
            )
        };
        for (kind, fields, signs) in kinds {
            let mut raw = json!({
                "market_id": "t", "currency": "USDT", "timezone": "UTC",
                "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
                "kind": kind, "lot_size": 1.0, "taker_fee_bps": 10.0
            });
            for (name, value) in fields.as_object().unwrap() {
                raw[name] = value.clone();
            }
            let profile = Arc::new(MarketProfile::from_dict(&raw).unwrap());
            for sign in signs {
                let mut a = KindAccount::new(Arc::clone(&profile), 10_000.0, 1.0, 0.002).unwrap();
                a.apply_trade("A", 40.0 * sign, 100.0, 4.0);
                a.apply_trade("B", 20.0 * sign, 50.0, 1.0);
                for marked in [false, true] {
                    if marked {
                        a.mark(2, &prices(&[("A", 104.0), ("B", 51.0)]));
                    }
                    let without = prices(&[("B", 52.0)]);
                    let expected = answers(&a, &without);
                    for price in bad {
                        let case = format!("{kind} {sign} marked {marked}, A at {price}");
                        let with = prices(&[("A", price), ("B", 52.0)]);
                        assert_eq!(answers(&a, &with), expected, "{case}");
                        // A mark at the bad price is a mark without it, too.
                        let (mut one, mut other) = (a.clone(), a.clone());
                        one.mark(3, &with);
                        other.mark(3, &without);
                        assert_eq!(format!("{one:?}"), format!("{other:?}"), "{case}");
                    }
                }
            }
        }
        // The value itself: 40 at the last good price of 104, not at the average cost of 100.
        let mut a = account(false, 10_000.0);
        a.apply_trade("A", 40.0, 100.0, 0.0);
        a.mark(&prices(&[("A", 104.0)]));
        assert_eq!(a.positions_value(&prices(&[("A", f64::NAN)])), 4_160.0);
    }
}
