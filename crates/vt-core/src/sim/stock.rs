//! `StockAccount`: a long-only account whose cash and shares settle `settlement_days` trading days
//! after a fill, and whose sells pay a tax (Spec 10, section 13.4; Spec 07, section 2.6).
//!
//! Equity is settled cash plus cash still pending plus the value of the positions. A buy pays from
//! settled cash only; the proceeds of a sell, after the fee and the sell tax, become settled cash
//! on the trading day `settlement_days` after the fill. Bought shares can be sold from that day on;
//! a sell is cut to the settled quantity. Positions, average cost and fees are those of
//! [`SimAccount`]; the cash is kept here because the tax is not a fee.

use std::collections::BTreeMap;
use std::sync::Arc;

use chrono::NaiveDate;

use crate::account::{Account, Prices};
use crate::calendar::TradingCalendar;
use crate::error::{VtError, VtResult};
use crate::profile::{MarketProfile, ProfileKind};
use crate::sim_account::{Position, SimAccount, TradeEffect};
use crate::types::{AccountSnapshot, DateTimeNs, Fill, OrderSide, BPS};

/// Cash of a sell that is not usable yet.
#[derive(Debug, Clone, Copy, PartialEq)]
struct PendingCash {
    /// First trading day on which the cash is settled.
    usable_from: NaiveDate,
    amount: f64,
}

/// Shares bought and not sellable yet.
#[derive(Debug, Clone, Copy, PartialEq)]
struct UnsettledShares {
    /// First trading day on which the shares can be sold.
    sellable_from: NaiveDate,
    qty: f64,
}

/// The account of a `stock` leg.
#[derive(Debug, Clone)]
pub struct StockAccount {
    inner: SimAccount,
    calendar: Arc<TradingCalendar>,
    settlement_days: u32,
    sell_tax_bps: f64,
    cash_buffer_pct: f64,
    /// Settled plus pending cash.
    cash: f64,
    pending: Vec<PendingCash>,
    unsettled: BTreeMap<String, Vec<UnsettledShares>>,
    today: Option<NaiveDate>,
    taxes_paid: f64,
}

impl StockAccount {
    /// Creates the account of a `stock` profile. Returns `ConfigError` for another kind, a
    /// profile without the stock fields, or invalid cash.
    pub fn new(
        profile: Arc<MarketProfile>,
        initial_cash: f64,
        cash_buffer_pct: f64,
    ) -> VtResult<StockAccount> {
        let (Some(settlement_days), Some(sell_tax_bps), ProfileKind::Stock) =
            (profile.settlement_days, profile.sell_tax_bps, profile.kind)
        else {
            return Err(VtError::config(format!(
                "profile {} is not a complete stock profile (kind stock, settlement_days and \
                 sell_tax_bps).",
                profile.market_id
            )));
        };
        let calendar = Arc::new(TradingCalendar::new(&profile)?);
        // The leverage argument is unused: a stock leg never spends more than its settled cash.
        let inner = SimAccount::new(profile, initial_cash, Some(1.0), cash_buffer_pct)?;
        Ok(StockAccount {
            inner,
            calendar,
            settlement_days,
            sell_tax_bps,
            cash_buffer_pct,
            cash: initial_cash,
            pending: Vec::new(),
            unsettled: BTreeMap::new(),
            today: None,
            taxes_paid: 0.0,
        })
    }

    /// Starts the trading day `day`: cash and shares whose settlement day has come are usable.
    pub fn begin_day(&mut self, day: NaiveDate) {
        self.today = Some(day);
        self.pending.retain(|p| p.usable_from > day);
        self.unsettled.retain(|_, lots| {
            lots.retain(|lot| lot.sellable_from > day);
            !lots.is_empty()
        });
    }

    /// The first trading day on which something filled on `day` is settled; a day that cannot be
    /// computed never settles, so the account holds back rather than lends.
    fn settles_on(&self, day: NaiveDate) -> NaiveDate {
        if self.settlement_days == 0 {
            return day;
        }
        self.calendar
            .next_trading_day(day, i64::from(self.settlement_days))
            .unwrap_or(NaiveDate::MAX)
    }

    /// Cash that a buy can pay from.
    pub fn settled_cash(&self) -> f64 {
        let pending: f64 = self.pending.iter().map(|p| p.amount).sum();
        self.cash - pending
    }

    /// Cash of sells that is not usable yet.
    pub fn pending_cash(&self) -> f64 {
        self.pending.iter().map(|p| p.amount).sum()
    }

    /// Quantity of `symbol` that can be sold today: the position less the shares bought and not
    /// settled.
    pub fn settled_qty(&self, symbol: &str) -> f64 {
        let held = self.inner.position_qty(symbol);
        let locked: f64 = self
            .unsettled
            .get(symbol)
            .map_or(0.0, |lots| lots.iter().map(|lot| lot.qty).sum());
        (held - locked).max(0.0)
    }

    /// Total cash, settled and pending.
    pub fn cash(&self) -> f64 {
        self.cash
    }

    /// Tax paid on sells so far.
    pub fn taxes_paid(&self) -> f64 {
        self.taxes_paid
    }

    /// The sell tax of a sale of `qty` at `price`.
    pub fn sell_tax(&self, qty: f64, price: f64) -> f64 {
        qty.abs() * price * self.sell_tax_bps * BPS
    }

    /// The wrapped average-cost account (positions, fees, last prices).
    pub fn inner(&self) -> &SimAccount {
        &self.inner
    }

    /// Open positions by symbol.
    pub fn positions(&self) -> &BTreeMap<String, Position> {
        self.inner.positions()
    }

    /// Records the latest closes.
    pub fn mark(&mut self, prices: &Prices) {
        self.inner.mark(prices);
    }

    /// Applies a trade of signed quantity `dq` at `price` with `fee`, on the day set by
    /// [`StockAccount::begin_day`].
    pub fn apply_trade(&mut self, symbol: &str, dq: f64, price: f64, fee: f64) -> TradeEffect {
        let tax = if dq < 0.0 {
            self.sell_tax(dq, price)
        } else {
            0.0
        };
        let effect = self.inner.apply_trade(symbol, dq, price, fee);
        self.cash -= dq * price + fee + tax;
        self.taxes_paid += tax;
        let waits = self.today.map(|day| (day, self.settles_on(day)));
        if let Some((_, settles)) = waits.filter(|(day, settles)| settles > day) {
            if dq < 0.0 {
                self.pending.push(PendingCash {
                    usable_from: settles,
                    amount: -dq * price - fee - tax,
                });
            } else if dq > 0.0 {
                self.unsettled
                    .entry(symbol.to_owned())
                    .or_default()
                    .push(UnsettledShares {
                        sellable_from: settles,
                        qty: dq,
                    });
            }
        }
        TradeEffect {
            realized: effect.realized,
            fee: effect.fee + tax,
            reduces: effect.reduces,
        }
    }

    /// Largest quantity a buy at `price` can add, from settled cash only.
    fn buy_room(&self, price: f64, prices: &Prices) -> f64 {
        if !(price.is_finite() && price > 0.0) {
            return 0.0;
        }
        let fee_rate = self.inner.profile().taker_fee_bps * BPS;
        let kept = self.cash_buffer_pct * self.equity(prices);
        (self.settled_cash() - kept).max(0.0) / (price * (1.0 + fee_rate))
    }

    /// The most a fill of `side` at `price` may trade now, and whether the cut is for settlement
    /// (`true`) or for cash. `None` when nothing limits it.
    pub fn fill_limit(
        &self,
        symbol: &str,
        side: OrderSide,
        price: f64,
        prices: &Prices,
    ) -> Option<(f64, bool)> {
        match side {
            OrderSide::Sell => Some((self.settled_qty(symbol), true)),
            OrderSide::Buy => Some((self.buy_room(price, prices), false)),
        }
    }
}

impl Account for StockAccount {
    fn profile(&self) -> &MarketProfile {
        self.inner.profile()
    }

    fn equity(&self, prices: &Prices) -> f64 {
        self.cash + self.inner.positions_value(prices)
    }

    fn position_qty(&self, symbol: &str) -> f64 {
        self.inner.position_qty(symbol)
    }

    fn max_open_qty(&self, _symbol: &str, side: OrderSide, price: f64, prices: &Prices) -> f64 {
        match side {
            OrderSide::Sell => 0.0,
            OrderSide::Buy => self.buy_room(price, prices),
        }
    }

    fn apply_fill(&mut self, fill: &Fill) -> f64 {
        let effect = self.apply_trade(&fill.symbol, fill.signed_qty(), fill.price, fill.fee);
        effect.realized - effect.fee
    }

    fn snapshot(&self, prices: &Prices, at: DateTimeNs) -> AccountSnapshot {
        let mut snapshot = self.inner.snapshot(prices, at);
        snapshot.cash = self.cash;
        snapshot.equity = self.cash + snapshot.positions_value;
        let share = |x: f64| {
            if snapshot.equity > 0.0 {
                x / snapshot.equity
            } else {
                0.0
            }
        };
        snapshot.gross_exposure = share(
            snapshot
                .positions
                .iter()
                .map(|p| p.market_value.abs())
                .sum(),
        );
        snapshot.net_exposure = share(snapshot.positions_value);
        snapshot
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn profile(settlement_days: u32, tax_bps: f64) -> Arc<MarketProfile> {
        Arc::new(
            MarketProfile::from_dict(&json!({
                "market_id": "vn_stock_test", "currency": "VND", "timezone": "UTC",
                "trading_sessions": ["00:00-24:00"], "weekmask": "1111100",
                "trading_days_per_year": 250, "kind": "stock", "allow_short": false,
                "lot_size": 100.0, "taker_fee_bps": 15.0,
                "settlement_days": settlement_days, "sell_tax_bps": tax_bps
            }))
            .unwrap(),
        )
    }

    fn day(text: &str) -> NaiveDate {
        NaiveDate::parse_from_str(text, "%Y-%m-%d").unwrap()
    }

    fn account(settlement_days: u32, tax_bps: f64) -> StockAccount {
        StockAccount::new(profile(settlement_days, tax_bps), 1_000_000.0, 0.0).unwrap()
    }

    #[test]
    fn a_sell_pays_the_tax_and_its_cash_waits_for_settlement() {
        let mut a = account(2, 10.0);
        // Monday 2024-01-01 is a weekday in the weekmask.
        a.begin_day(day("2024-01-01"));
        a.apply_trade("A", 1_000.0, 100.0, 150.0);
        assert!((a.cash() - (1_000_000.0 - 100_000.0 - 150.0)).abs() < 1e-9);
        a.begin_day(day("2024-01-03"));
        let effect = a.apply_trade("A", -1_000.0, 110.0, 165.0);
        // value 110_000, fee 165, tax 10 bps of 110_000 = 110
        assert!((effect.fee - (165.0 + 110.0)).abs() < 1e-9);
        assert!((effect.realized - 10_000.0).abs() < 1e-9);
        assert!((a.taxes_paid() - 110.0).abs() < 1e-9);
        let proceeds = 110_000.0 - 165.0 - 110.0;
        assert!((a.pending_cash() - proceeds).abs() < 1e-9);
        // Equity counts the pending cash.
        let equity = a.equity(&Prices::new());
        assert!((equity - (1_000_000.0 - 150.0 + 10_000.0 - 165.0 - 110.0)).abs() < 1e-9);
    }

    #[test]
    fn pending_cash_is_usable_two_trading_days_after_the_fill() {
        let mut a = account(2, 0.0);
        a.begin_day(day("2024-01-04")); // Thursday
        a.apply_trade("A", 1_000.0, 100.0, 0.0);
        a.begin_day(day("2024-01-05")); // Friday
        a.apply_trade("A", -1_000.0, 100.0, 0.0);
        let before = a.settled_cash();
        assert!((before - 900_000.0).abs() < 1e-9);
        a.begin_day(day("2024-01-08")); // Monday: one trading day after Friday
        assert!((a.settled_cash() - 900_000.0).abs() < 1e-9);
        a.begin_day(day("2024-01-09")); // Tuesday: two trading days after Friday
        assert!((a.settled_cash() - 1_000_000.0).abs() < 1e-9);
        assert_eq!(a.pending_cash(), 0.0);
    }

    #[test]
    fn bought_shares_cannot_be_sold_before_their_settlement_day() {
        let mut a = account(2, 0.0);
        a.begin_day(day("2024-01-01")); // Monday
        a.apply_trade("A", 1_000.0, 100.0, 0.0);
        assert_eq!(a.settled_qty("A"), 0.0);
        a.begin_day(day("2024-01-02"));
        assert_eq!(a.settled_qty("A"), 0.0);
        a.begin_day(day("2024-01-03"));
        assert_eq!(a.settled_qty("A"), 1_000.0);
    }

    #[test]
    fn a_buy_pays_from_settled_cash_only() {
        let mut a = account(2, 0.0);
        a.begin_day(day("2024-01-01"));
        a.apply_trade("A", 5_000.0, 100.0, 0.0);
        a.begin_day(day("2024-01-03"));
        a.apply_trade("A", -5_000.0, 100.0, 0.0);
        // 500_000 cash settled, 500_000 pending.
        let prices: Prices = [("B".to_owned(), 100.0)].into_iter().collect();
        let room = a.max_open_qty("B", OrderSide::Buy, 100.0, &prices);
        let fee_rate = 15.0 * BPS;
        assert!((room - 500_000.0 / (100.0 * (1.0 + fee_rate))).abs() < 1e-6);
    }

    #[test]
    fn zero_settlement_days_settles_at_once() {
        let mut a = account(0, 0.0);
        a.begin_day(day("2024-01-01"));
        a.apply_trade("A", 1_000.0, 100.0, 0.0);
        assert_eq!(a.settled_qty("A"), 1_000.0);
        a.apply_trade("A", -1_000.0, 100.0, 0.0);
        assert_eq!(a.pending_cash(), 0.0);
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
        assert!(StockAccount::new(spot, 1_000.0, 0.0).is_err());
    }
}
