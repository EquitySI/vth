//! `SimAccount`: the one account model of version 1 (Spec 08, section 3).
//!
//! Cash plus signed positions at average cost, fees as a share of traded value, optional leverage.
//! No lots, borrow cost, funding or margin calls.

use std::collections::BTreeMap;
use std::sync::Arc;

use crate::account::{Account, Prices};
use crate::error::{VtError, VtResult};
use crate::profile::MarketProfile;
use crate::types::{AccountSnapshot, DateTimeNs, Fill, OrderSide, PositionView, BPS};

/// A position is flat when the remaining size is this small relative to the trade.
const FLAT_REL_TOL: f64 = 1e-9;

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
#[derive(Debug, Clone)]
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
        for (symbol, price) in prices {
            if price.is_finite() && *price > 0.0 {
                set_price(&mut self.last_price, symbol, *price);
            }
        }
    }

    /// Price used to value `symbol`: `prices`, else the last known price, else the average cost.
    fn price_of(&self, symbol: &str, position: &Position, prices: &Prices) -> f64 {
        prices
            .get(symbol)
            .or_else(|| self.last_price.get(symbol))
            .copied()
            .unwrap_or(position.avg_price)
    }

    /// Sum of `|qty * price|`.
    pub fn gross(&self, prices: &Prices) -> f64 {
        self.positions
            .iter()
            .map(|(s, p)| (p.qty * self.price_of(s, p, prices)).abs())
            .sum()
    }

    /// Signed sum of `qty * price`.
    pub fn positions_value(&self, prices: &Prices) -> f64 {
        self.positions
            .iter()
            .map(|(s, p)| p.qty * self.price_of(s, p, prices))
            .sum()
    }

    /// `sum(qty * (price - avg_price))`.
    pub fn unrealized_pnl(&self, prices: &Prices) -> f64 {
        self.positions
            .iter()
            .map(|(s, p)| p.qty * (self.price_of(s, p, prices) - p.avg_price))
            .sum()
    }

    /// Applies a trade of signed quantity `dq` at `price` with `fee` (average-cost method,
    /// Spec 08 section 3.5).
    pub fn apply_trade(&mut self, symbol: &str, dq: f64, price: f64, fee: f64) -> TradeEffect {
        let before = self.positions.get(symbol).copied();
        let (q0, a0) = before.map_or((0.0, 0.0), |p| (p.qty, p.avg_price));
        let opposite = q0 != 0.0 && (q0 > 0.0) != (dq > 0.0);
        let (new_qty, new_avg, realized) = if !opposite {
            let total = q0 + dq;
            let avg = if total == 0.0 {
                0.0
            } else {
                (q0 * a0 + dq * price) / total
            };
            (total, avg, 0.0)
        } else if dq.abs() <= q0.abs() {
            (q0 + dq, a0, -dq * (price - a0))
        } else {
            (q0 + dq, price, q0 * (price - a0))
        };
        let scale = dq.abs().max(q0.abs());
        let flat = new_qty.abs() <= FLAT_REL_TOL * scale;
        if flat {
            self.positions.remove(symbol);
        } else {
            let position = Position {
                qty: new_qty,
                avg_price: new_avg,
            };
            match self.positions.get_mut(symbol) {
                Some(slot) => *slot = position,
                None => {
                    self.positions.insert(symbol.to_owned(), position);
                }
            }
        }
        self.cash -= dq * price + fee;
        self.realized_pnl += realized;
        self.fees_paid += fee;
        if price.is_finite() && price > 0.0 {
            set_price(&mut self.last_price, symbol, price);
        }
        TradeEffect {
            realized,
            fee,
            reduces: opposite,
        }
    }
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

    fn max_open_qty(&self, _symbol: &str, side: OrderSide, price: f64, prices: &Prices) -> f64 {
        if side == OrderSide::Sell && !self.profile.allow_short {
            return 0.0;
        }
        if !(price.is_finite() && price > 0.0) {
            return 0.0;
        }
        let fee_rate = self.profile.taker_fee_bps * BPS;
        let room = self.equity(prices) * self.max_leverage * (1.0 - self.cash_buffer_pct)
            - self.gross(prices);
        room.max(0.0) / (price * (1.0 + fee_rate))
    }

    fn apply_fill(&mut self, fill: &Fill) -> f64 {
        self.apply_trade(&fill.symbol, fill.signed_qty(), fill.price, fill.fee)
            .net()
    }

    fn snapshot(&self, prices: &Prices, at: DateTimeNs) -> AccountSnapshot {
        let mut positions = Vec::with_capacity(self.positions.len());
        for (symbol, p) in &self.positions {
            let market_price = self.price_of(symbol, p, prices);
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
}
