//! `KindAccount`: the account of one leg, by the kind of its profile (Spec 07, section 2.6).
//!
//! The simulator reads one account type. A `spot` profile runs on [`SimAccount`] exactly as it
//! always did (every call below forwards to it); a `stock` profile on [`StockAccount`] and a
//! `future` profile on [`FutureAccount`] (Spec 10, section 13.4).

use std::collections::BTreeMap;
use std::sync::Arc;

use chrono::NaiveDate;
use serde_json::Value;

use crate::account::{Account, Prices};
use crate::error::VtResult;
use crate::profile::{MarketProfile, ProfileKind};
use crate::sim::future::FutureAccount;
use crate::sim::stock::StockAccount;
use crate::sim_account::{Position, SimAccount, TradeEffect};
use crate::types::{AccountSnapshot, DateTimeNs, Fill, OrderSide, RejectCode};

/// What a kind lets a fill trade: at most `max_qty`, and the code of the cut when it is smaller
/// than the order.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct FillLimit {
    /// Largest quantity the fill may trade.
    pub max_qty: f64,
    /// Why a larger order is cut to `max_qty`.
    pub code: RejectCode,
}

/// The account of one leg.
#[derive(Debug)]
pub enum KindAccount {
    /// Instant settlement, no margin, no multiplier: today's account.
    Spot(SimAccount),
    /// Settlement at T+n and a tax on sells.
    Stock(StockAccount),
    /// Daily settlement on margin.
    Future(FutureAccount),
}

impl KindAccount {
    /// Creates the account of `profile`'s kind. `max_leverage` and `cash_buffer_pct` are those of
    /// [`SimAccount::new`]; a `stock` or `future` account ignores the leverage.
    pub fn new(
        profile: Arc<MarketProfile>,
        initial_cash: f64,
        max_leverage: f64,
        cash_buffer_pct: f64,
    ) -> VtResult<KindAccount> {
        Ok(match profile.kind {
            ProfileKind::Spot => KindAccount::Spot(SimAccount::new(
                profile,
                initial_cash,
                Some(max_leverage),
                cash_buffer_pct,
            )?),
            ProfileKind::Stock => {
                KindAccount::Stock(StockAccount::new(profile, initial_cash, cash_buffer_pct)?)
            }
            ProfileKind::Future => {
                KindAccount::Future(FutureAccount::new(profile, initial_cash, cash_buffer_pct)?)
            }
        })
    }

    /// The kind of the profile.
    pub fn kind(&self) -> ProfileKind {
        match self {
            KindAccount::Spot(_) => ProfileKind::Spot,
            KindAccount::Stock(_) => ProfileKind::Stock,
            KindAccount::Future(_) => ProfileKind::Future,
        }
    }

    /// The average-cost account inside: the positions, fees and realized PnL of every kind.
    pub fn inner(&self) -> &SimAccount {
        match self {
            KindAccount::Spot(a) => a,
            KindAccount::Stock(a) => a.inner(),
            KindAccount::Future(a) => a.inner(),
        }
    }

    /// Starts the trading day `day` (settlement of a `stock` account).
    pub fn begin_day(&mut self, day: NaiveDate) {
        if let KindAccount::Stock(a) = self {
            a.begin_day(day);
        }
    }

    /// Records the closes of one bar: the latest prices, and for a `future` the daily settlement.
    pub fn mark(&mut self, time: DateTimeNs, closes: &Prices) {
        match self {
            KindAccount::Spot(a) => a.mark(closes),
            KindAccount::Stock(a) => a.mark(closes),
            KindAccount::Future(a) => a.mark(time, closes),
        }
    }

    /// The cash that equity counts: the balance (a `stock` account: settled and pending).
    pub fn cash(&self) -> f64 {
        match self {
            KindAccount::Spot(a) => a.cash(),
            KindAccount::Stock(a) => a.cash(),
            KindAccount::Future(a) => a.cash(),
        }
    }

    /// The value of the positions that equity counts. A `future` position adds no value: its
    /// gains are already in cash.
    pub fn positions_value(&self, prices: &Prices) -> f64 {
        match self {
            KindAccount::Spot(a) => a.positions_value(prices),
            KindAccount::Stock(a) => a.inner().positions_value(prices),
            KindAccount::Future(_) => 0.0,
        }
    }

    /// Sum of `|qty * price|` of the positions.
    pub fn gross(&self, prices: &Prices) -> f64 {
        self.inner().gross(prices)
    }

    /// Signed sum of `qty * price` of the positions.
    pub fn net(&self, prices: &Prices) -> f64 {
        self.inner().positions_value(prices)
    }

    /// Fees paid so far.
    pub fn fees_paid(&self) -> f64 {
        self.inner().fees_paid()
    }

    /// Open positions by symbol.
    pub fn positions(&self) -> &BTreeMap<String, Position> {
        self.inner().positions()
    }

    /// Applies a trade of signed quantity `dq` at `price` with `fee`.
    pub fn apply_trade(&mut self, symbol: &str, dq: f64, price: f64, fee: f64) -> TradeEffect {
        match self {
            KindAccount::Spot(a) => a.apply_trade(symbol, dq, price, fee),
            KindAccount::Stock(a) => a.apply_trade(symbol, dq, price, fee),
            KindAccount::Future(a) => a.apply_trade(symbol, dq, price, fee),
        }
    }

    /// Fee of trading `qty` at `price`.
    pub fn fee(&self, qty: f64, price: f64) -> f64 {
        match self {
            KindAccount::Future(a) => a.fee(qty, price),
            _ => self.inner().profile().taker_fee(qty * price),
        }
    }

    /// What the kind lets a fill of `qty` of `side` at `price` trade, or `None` when the kind
    /// does not limit it (a `spot` fill, a closing `future` fill).
    pub fn fill_limit(
        &self,
        symbol: &str,
        side: OrderSide,
        qty: f64,
        price: f64,
        prices: &Prices,
    ) -> Option<FillLimit> {
        match self {
            KindAccount::Spot(_) => None,
            KindAccount::Stock(a) => {
                let (max_qty, settlement) = a.fill_limit(symbol, side, price, prices)?;
                let code = if settlement {
                    RejectCode::Unsettled
                } else {
                    RejectCode::NoCash
                };
                Some(FillLimit { max_qty, code })
            }
            KindAccount::Future(a) => a.fill_limit(symbol, side, qty, price),
        }
    }

    /// The quantity of `symbol` a stop may sell now: the settled shares of a `stock` account,
    /// `None` for the kinds without a settlement lock.
    pub fn sellable_qty(&self, symbol: &str) -> Option<f64> {
        match self {
            KindAccount::Stock(a) => Some(a.settled_qty(symbol)),
            _ => None,
        }
    }

    /// The events the account recorded since the last call (a `future` shortfall).
    pub fn take_events(&mut self) -> Vec<Value> {
        match self {
            KindAccount::Future(a) => a.take_events(),
            _ => Vec::new(),
        }
    }
}

impl Clone for KindAccount {
    fn clone(&self) -> Self {
        match self {
            KindAccount::Spot(a) => KindAccount::Spot(a.clone()),
            KindAccount::Stock(a) => KindAccount::Stock(a.clone()),
            KindAccount::Future(a) => KindAccount::Future(a.clone()),
        }
    }

    /// A `spot` account keeps its allocated maps, as [`SimAccount::clone_from`] does.
    fn clone_from(&mut self, source: &Self) {
        match (&mut *self, source) {
            (KindAccount::Spot(target), KindAccount::Spot(from)) => target.clone_from(from),
            _ => *self = source.clone(),
        }
    }
}

impl Account for KindAccount {
    fn profile(&self) -> &MarketProfile {
        self.inner().profile()
    }

    fn equity(&self, prices: &Prices) -> f64 {
        match self {
            KindAccount::Spot(a) => a.equity(prices),
            KindAccount::Stock(a) => a.equity(prices),
            KindAccount::Future(a) => a.equity(prices),
        }
    }

    fn position_qty(&self, symbol: &str) -> f64 {
        self.inner().position_qty(symbol)
    }

    fn max_open_qty(&self, symbol: &str, side: OrderSide, price: f64, prices: &Prices) -> f64 {
        match self {
            KindAccount::Spot(a) => a.max_open_qty(symbol, side, price, prices),
            KindAccount::Stock(a) => a.max_open_qty(symbol, side, price, prices),
            KindAccount::Future(a) => a.max_open_qty(symbol, side, price, prices),
        }
    }

    fn apply_fill(&mut self, fill: &Fill) -> f64 {
        match self {
            KindAccount::Spot(a) => a.apply_fill(fill),
            KindAccount::Stock(a) => a.apply_fill(fill),
            KindAccount::Future(a) => a.apply_fill(fill),
        }
    }

    fn snapshot(&self, prices: &Prices, at: DateTimeNs) -> AccountSnapshot {
        match self {
            KindAccount::Spot(a) => a.snapshot(prices, at),
            KindAccount::Stock(a) => a.snapshot(prices, at),
            KindAccount::Future(a) => a.snapshot(prices, at),
        }
    }
}
