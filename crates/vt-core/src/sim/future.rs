//! `FutureAccount`: a futures account that settles every day and trades on margin (Spec 10,
//! section 13.4; Spec 07, section 2.6).
//!
//! Prices here are the **value of one contract** (price times the contract multiplier): the
//! caller of a `future` leg multiplies every bar price by `contract_multiplier` once, so
//! nothing below counts the multiplier a second time. A position costs no cash to open; only the
//! fees move cash on a fill. At each mark the gain or loss since the previous mark goes straight
//! into cash, so the equity of the leg is its cash and the position adds no value (trap f). An
//! opening order needs `initial_margin_pct` of the contract value free in cash; after a mark,
//! cash below `maintenance_margin_pct` of the position value is a shortfall: the leg opens nothing
//! until the next mark cures it. There is no forced liquidation (Q-21).
//!
//! Average cost, realized PnL and fees come from [`SimAccount`] (so a stop reads the true entry
//! price); the cash and the settlement price of each position are kept here.

use std::collections::BTreeMap;
use std::sync::Arc;

use serde_json::{json, Value};

use crate::account::{Account, Prices};
use crate::error::{VtError, VtResult};
use crate::panel::format_ns;
use crate::profile::{AtExpiry, MarketProfile, ProfileKind};
use crate::schema::COL_DATETIME;
use crate::sim::kinds::FillLimit;
use crate::sim_account::{Position, SimAccount, TradeEffect};
use crate::types::{AccountSnapshot, DateTimeNs, Fill, OrderSide, RejectCode};

/// The account of a `future` leg.
#[derive(Debug, Clone)]
pub struct FutureAccount {
    inner: SimAccount,
    initial_margin_pct: f64,
    maintenance_margin_pct: f64,
    fee_per_contract: f64,
    at_expiry: AtExpiry,
    cash_buffer_pct: f64,
    cash: f64,
    /// The price each position was last settled at (cash already holds the gain up to it).
    settled_at: BTreeMap<String, f64>,
    shortfall: bool,
    events: Vec<Value>,
}

impl FutureAccount {
    /// Creates the account of a `future` profile. Returns `ConfigError` for another kind, a
    /// profile without the future fields, or invalid cash.
    pub fn new(
        profile: Arc<MarketProfile>,
        initial_cash: f64,
        cash_buffer_pct: f64,
    ) -> VtResult<FutureAccount> {
        let fields = (
            profile.initial_margin_pct,
            profile.maintenance_margin_pct,
            profile.at_expiry,
            profile.contract_multiplier,
        );
        let (Some(initial), Some(maintenance), Some(at_expiry), Some(_), ProfileKind::Future) =
            (fields.0, fields.1, fields.2, fields.3, profile.kind)
        else {
            return Err(VtError::config(format!(
                "profile {} is not a complete future profile (kind future, margins, \
                 contract_multiplier and at_expiry).",
                profile.market_id
            )));
        };
        let fee_per_contract = profile.fee_per_contract.unwrap_or(0.0);
        // The leverage argument is unused: margin limits a futures leg.
        let inner = SimAccount::new(profile, initial_cash, Some(1.0), cash_buffer_pct)?;
        Ok(FutureAccount {
            inner,
            initial_margin_pct: initial,
            maintenance_margin_pct: maintenance,
            fee_per_contract,
            at_expiry,
            cash_buffer_pct,
            cash: initial_cash,
            settled_at: BTreeMap::new(),
            shortfall: false,
            events: Vec::new(),
        })
    }

    /// What happens to a position when its contract ends.
    pub fn at_expiry(&self) -> AtExpiry {
        self.at_expiry
    }

    /// Cash: the equity of the leg.
    pub fn cash(&self) -> f64 {
        self.cash
    }

    /// True while the last mark left cash below the maintenance margin.
    pub fn in_shortfall(&self) -> bool {
        self.shortfall
    }

    /// The wrapped average-cost account (positions, fees, last prices).
    pub fn inner(&self) -> &SimAccount {
        &self.inner
    }

    /// Open positions by symbol.
    pub fn positions(&self) -> &BTreeMap<String, Position> {
        self.inner.positions()
    }

    /// Takes the shortfall events recorded since the last call.
    pub fn take_events(&mut self) -> Vec<Value> {
        std::mem::take(&mut self.events)
    }

    /// Fee of trading `qty` contracts at the contract value `price`: the `taker_fee_bps` fee on
    /// the value plus `fee_per_contract` for each contract.
    pub fn fee(&self, qty: f64, price: f64) -> f64 {
        self.inner.profile().taker_fee(qty.abs() * price) + self.fee_per_contract * qty.abs()
    }

    /// Settles every position at its close of this bar (the gain or loss since the previous
    /// settlement goes into cash), then checks the maintenance margin. `closes` holds the
    /// contract value of each symbol that has a bar; a position without a bar waits.
    pub fn mark(&mut self, time: DateTimeNs, closes: &Prices) {
        self.inner.mark(closes);
        for (symbol, position) in self.inner.positions() {
            let Some(&close) = closes.get(symbol) else {
                continue;
            };
            if !(close.is_finite() && close > 0.0) {
                continue;
            }
            let settled = self
                .settled_at
                .get(symbol)
                .copied()
                .unwrap_or(position.avg_price);
            self.cash += position.qty * (close - settled);
            self.settled_at.insert(symbol.clone(), close);
        }
        self.check_maintenance(time);
    }

    /// Sum of `|qty|` times the price each position was last settled at.
    fn gross_notional(&self) -> f64 {
        self.inner
            .positions()
            .iter()
            .map(|(symbol, position)| {
                let price = self
                    .settled_at
                    .get(symbol)
                    .copied()
                    .unwrap_or(position.avg_price);
                position.qty.abs() * price
            })
            .sum()
    }

    fn check_maintenance(&mut self, time: DateTimeNs) {
        let gross = self.gross_notional();
        let required = self.maintenance_margin_pct * gross;
        let short = gross > 0.0 && self.cash < required;
        if short != self.shortfall {
            let kind = if short {
                "SHORTFALL"
            } else {
                "SHORTFALL_CURED"
            };
            self.events.push(json!({
                "type": kind,
                (COL_DATETIME): format_ns(time),
                "equity": self.cash,
                "required_margin": required,
                "gross_exposure": gross,
            }));
        }
        self.shortfall = short;
    }

    /// Applies a trade of signed quantity `dq` at the contract value `price` with `fee`. Only the
    /// fee and the gain or loss of the part that closes move cash.
    pub fn apply_trade(&mut self, symbol: &str, dq: f64, price: f64, fee: f64) -> TradeEffect {
        let q0 = self.inner.position_qty(symbol);
        let settled = self.settled_at.get(symbol).copied().unwrap_or(price);
        let opposite = q0 != 0.0 && (q0 > 0.0) != (dq > 0.0);
        let effect = self.inner.apply_trade(symbol, dq, price, fee);
        if opposite {
            let closed = dq.abs().min(q0.abs());
            self.cash += closed * q0.signum() * (price - settled);
        }
        self.cash -= fee;
        let q1 = self.inner.position_qty(symbol);
        if q1 == 0.0 {
            self.settled_at.remove(symbol);
        } else if !opposite {
            let reference = if q0 == 0.0 {
                price
            } else {
                (q0 * settled + dq * price) / (q0 + dq)
            };
            self.settled_at.insert(symbol.to_owned(), reference);
        } else if dq.abs() > q0.abs() {
            self.settled_at.insert(symbol.to_owned(), price);
        }
        effect
    }

    /// Largest quantity an order of `side` can add to `|position|` at the contract value
    /// `price`, with `reducible` contracts of the same order closing first. Zero in shortfall.
    fn open_room(&self, symbol: &str, price: f64, reducible: f64) -> f64 {
        if self.shortfall || !(price.is_finite() && price > 0.0) {
            return 0.0;
        }
        let position = self.inner.position_qty(symbol);
        let settled = self.settled_at.get(symbol).copied().unwrap_or(price);
        let mut gross = self.gross_notional();
        let mut cash = self.cash;
        if reducible > 0.0 {
            let closed = reducible.min(position.abs());
            gross -= closed * settled;
            cash += closed * position.signum() * (price - settled);
            cash -= self.fee(reducible, price);
        }
        let free = cash * (1.0 - self.cash_buffer_pct) - self.initial_margin_pct * gross;
        let per_contract = self.initial_margin_pct * price + self.fee(1.0, price);
        free.max(0.0) / per_contract
    }

    /// The most a fill of `qty` contracts of `side` at `price` may trade: the part that closes
    /// is free, the part that opens needs margin.
    pub fn fill_limit(
        &self,
        symbol: &str,
        side: OrderSide,
        qty: f64,
        price: f64,
    ) -> Option<FillLimit> {
        let position = self.inner.position_qty(symbol);
        let closes = (position > 0.0 && side == OrderSide::Sell)
            || (position < 0.0 && side == OrderSide::Buy);
        let reducible = if closes { position.abs() } else { 0.0 };
        if qty <= reducible {
            return None;
        }
        let room = self.open_room(symbol, price, reducible);
        Some(FillLimit {
            max_qty: reducible + room,
            code: RejectCode::NoMargin,
        })
    }
}

impl Account for FutureAccount {
    fn profile(&self) -> &MarketProfile {
        self.inner.profile()
    }

    fn equity(&self, _prices: &Prices) -> f64 {
        self.cash
    }

    fn position_qty(&self, symbol: &str) -> f64 {
        self.inner.position_qty(symbol)
    }

    fn max_open_qty(&self, symbol: &str, side: OrderSide, price: f64, _prices: &Prices) -> f64 {
        if side == OrderSide::Sell && !self.inner.profile().allow_short {
            return 0.0;
        }
        self.open_room(symbol, price, 0.0)
    }

    fn apply_fill(&mut self, fill: &Fill) -> f64 {
        let effect = self.apply_trade(&fill.symbol, fill.signed_qty(), fill.price, fill.fee);
        effect.net()
    }

    fn snapshot(&self, prices: &Prices, at: DateTimeNs) -> AccountSnapshot {
        let mut snapshot = self.inner.snapshot(prices, at);
        let gross: f64 = snapshot
            .positions
            .iter()
            .map(|p| p.market_value.abs())
            .sum();
        let net = snapshot.positions_value;
        snapshot.cash = self.cash;
        snapshot.equity = self.cash;
        snapshot.positions_value = 0.0;
        let share = |x: f64| if self.cash > 0.0 { x / self.cash } else { 0.0 };
        snapshot.gross_exposure = share(gross);
        snapshot.net_exposure = share(net);
        snapshot
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn profile(maintenance: f64, fee_per_contract: f64, taker_bps: f64) -> Arc<MarketProfile> {
        Arc::new(
            MarketProfile::from_dict(&json!({
                "market_id": "vn30f_test", "currency": "VND", "timezone": "UTC",
                "trading_sessions": ["00:00-24:00"], "weekmask": "1111100",
                "trading_days_per_year": 250, "kind": "future", "allow_short": true,
                "lot_size": 1.0, "taker_fee_bps": taker_bps, "fee_per_contract": fee_per_contract,
                "contract_multiplier": 100_000.0, "initial_margin_pct": 0.2,
                "maintenance_margin_pct": maintenance, "at_expiry": "roll"
            }))
            .unwrap(),
        )
    }

    /// Contract value of one VN30F point: 1_000 points times the multiplier.
    const POINT: f64 = 100_000.0;

    fn account() -> FutureAccount {
        FutureAccount::new(profile(0.15, 0.0, 0.0), 1_000_000_000.0, 0.0).unwrap()
    }

    fn closes(symbol: &str, value: f64) -> Prices {
        [(symbol.to_owned(), value)].into_iter().collect()
    }

    #[test]
    fn opening_costs_only_the_fee_and_equity_is_cash() {
        let mut a = FutureAccount::new(profile(0.15, 20_000.0, 0.0), 1_000_000_000.0, 0.0).unwrap();
        let fee = a.fee(2.0, 1_000.0 * POINT);
        assert!((fee - 40_000.0).abs() < 1e-9);
        a.apply_trade("F", -2.0, 1_000.0 * POINT, fee);
        assert!((a.cash() - (1_000_000_000.0 - 40_000.0)).abs() < 1e-9);
        assert!((a.equity(&Prices::new()) - a.cash()).abs() < 1e-12);
    }

    #[test]
    fn the_daily_settlement_puts_the_gain_into_cash_once() {
        let mut a = account();
        a.apply_trade("F", -2.0, 1_000.0 * POINT, 0.0);
        // The price rises 10 points: a short of 2 loses 2 * 10 * POINT.
        a.mark(1, &closes("F", 1_010.0 * POINT));
        assert!((a.cash() - (1_000_000_000.0 - 2.0 * 10.0 * POINT)).abs() < 1e-6);
        // The same close again settles nothing more.
        a.mark(2, &closes("F", 1_010.0 * POINT));
        assert!((a.cash() - (1_000_000_000.0 - 2.0 * 10.0 * POINT)).abs() < 1e-6);
        // The position adds no value to equity.
        assert!((a.equity(&closes("F", 1_010.0 * POINT)) - a.cash()).abs() < 1e-12);
    }

    #[test]
    fn closing_books_the_move_since_the_last_settlement() {
        let mut a = account();
        a.apply_trade("F", 3.0, 1_000.0 * POINT, 0.0);
        a.mark(1, &closes("F", 1_004.0 * POINT));
        let after_mark = a.cash();
        assert!((after_mark - (1_000_000_000.0 + 3.0 * 4.0 * POINT)).abs() < 1e-6);
        // Sell all at 1_006: the 2 points since the last settlement are booked, not the 6.
        let effect = a.apply_trade("F", -3.0, 1_006.0 * POINT, 0.0);
        assert!((a.cash() - (after_mark + 3.0 * 2.0 * POINT)).abs() < 1e-6);
        // The trade's own PnL is against the entry price.
        assert!((effect.realized - 3.0 * 6.0 * POINT).abs() < 1e-6);
        assert!(a.positions().is_empty());
    }

    #[test]
    fn adding_blends_the_settlement_price_and_a_flip_resets_it() {
        let mut a = account();
        a.apply_trade("F", 1.0, 1_000.0 * POINT, 0.0);
        a.mark(1, &closes("F", 1_010.0 * POINT));
        a.apply_trade("F", 1.0, 1_020.0 * POINT, 0.0);
        // Settle at 1_030: the first contract gains 20 since its settlement, the second 10.
        let before = a.cash();
        a.mark(2, &closes("F", 1_030.0 * POINT));
        assert!((a.cash() - (before + 30.0 * POINT)).abs() < 1e-6);
        // Flip: sell 3 at 1_040 closes 2 (gain 10 each since 1_030) and opens short 1.
        let before = a.cash();
        a.apply_trade("F", -3.0, 1_040.0 * POINT, 0.0);
        assert!((a.cash() - (before + 2.0 * 10.0 * POINT)).abs() < 1e-6);
        let before = a.cash();
        a.mark(3, &closes("F", 1_050.0 * POINT));
        assert!((a.cash() - (before - 10.0 * POINT)).abs() < 1e-6);
    }

    #[test]
    fn an_opening_order_needs_initial_margin_in_cash() {
        let a = FutureAccount::new(profile(0.15, 0.0, 0.0), 100_000_000.0, 0.0).unwrap();
        let price = 1_000.0 * POINT; // 100_000_000 per contract, margin 20_000_000
        let limit = a.fill_limit("F", OrderSide::Sell, 10.0, price).unwrap();
        assert_eq!(limit.code, RejectCode::NoMargin);
        assert!((limit.max_qty - 5.0).abs() < 1e-9);
        assert!((a.max_open_qty("F", OrderSide::Sell, price, &Prices::new()) - 5.0).abs() < 1e-9);
    }

    #[test]
    fn margin_already_held_by_a_position_is_not_free() {
        let mut a = FutureAccount::new(profile(0.15, 0.0, 0.0), 100_000_000.0, 0.0).unwrap();
        let price = 1_000.0 * POINT;
        a.apply_trade("F", -3.0, price, 0.0);
        a.mark(1, &closes("F", price));
        // 3 contracts hold 60_000_000 of margin; 40_000_000 is free: 2 more contracts.
        let limit = a.fill_limit("F", OrderSide::Sell, 10.0, price).unwrap();
        assert!((limit.max_qty - 2.0).abs() < 1e-9);
    }

    #[test]
    fn a_closing_order_needs_no_margin() {
        let mut a = FutureAccount::new(profile(0.15, 0.0, 0.0), 100_000_000.0, 0.0).unwrap();
        let price = 1_000.0 * POINT;
        a.apply_trade("F", -5.0, price, 0.0);
        assert_eq!(a.fill_limit("F", OrderSide::Buy, 5.0, price), None);
        // A flip may close all 5 and open as many as the margin allows after the close.
        let limit = a.fill_limit("F", OrderSide::Buy, 20.0, price).unwrap();
        assert!((limit.max_qty - (5.0 + 5.0)).abs() < 1e-9);
    }

    #[test]
    fn a_shortfall_blocks_opening_until_the_next_mark_cures_it() {
        let mut a = FutureAccount::new(profile(0.15, 0.0, 0.0), 40_000_000.0, 0.0).unwrap();
        let price = 1_000.0 * POINT;
        a.apply_trade("F", -2.0, price, 0.0);
        a.mark(1, &closes("F", price));
        assert!(!a.in_shortfall());
        // The price rises 100 points: the short loses 2 * 100 * POINT = 20_000_000, so cash falls
        // to 20_000_000 against 15 percent of 2 * 110_000_000 = 33_000_000.
        a.mark(2, &closes("F", 1_100.0 * POINT));
        assert!(a.in_shortfall());
        assert_eq!(
            a.max_open_qty("F", OrderSide::Sell, price, &Prices::new()),
            0.0
        );
        let limit = a.fill_limit("F", OrderSide::Sell, 1.0, price).unwrap();
        assert_eq!(limit.max_qty, 0.0);
        // The price falls back: cash recovers over the maintenance margin.
        a.mark(3, &closes("F", 1_000.0 * POINT));
        assert!(!a.in_shortfall());
        let kinds: Vec<String> = a
            .take_events()
            .iter()
            .map(|e| e["type"].as_str().unwrap().to_owned())
            .collect();
        assert_eq!(kinds, ["SHORTFALL", "SHORTFALL_CURED"]);
    }

    #[test]
    fn a_profile_of_another_kind_is_refused() {
        let spot = Arc::new(
            MarketProfile::from_dict(&json!({
                "market_id": "t", "currency": "USDT", "timezone": "UTC",
                "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
                "allow_short": false, "lot_size": 0.01, "taker_fee_bps": 10.0
            }))
            .unwrap(),
        );
        assert!(FutureAccount::new(spot, 1_000.0, 0.0).is_err());
    }
}
