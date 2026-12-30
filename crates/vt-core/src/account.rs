//! The `Account` contract (Spec 03, section 6).
//!
//! The backtest engine, the reconciler and the paper trading core only use this trait. Version 1
//! ships one implementation, `SimAccount` (ACC lane); test fakes implement the same trait.

use std::collections::BTreeMap;

use crate::profile::MarketProfile;
use crate::types::{AccountSnapshot, DateTimeNs, Fill, OrderSide};

/// Last known price per symbol, sorted by symbol so iteration is deterministic.
pub type Prices = BTreeMap<String, f64>;

/// Whether `price` can value or trade anything: finite and above zero. Any other one (NaN,
/// infinite, zero, negative) counts as no price, wherever an account is valued or an order sized.
pub(crate) fn usable_price(price: f64) -> bool {
    price.is_finite() && price > 0.0
}

/// An account that holds cash and signed positions and applies fills.
pub trait Account {
    /// The market profile whose rules this account follows.
    fn profile(&self) -> &MarketProfile;

    /// Cash plus signed positions value at `prices` (account currency). A symbol whose price is
    /// missing, NaN, infinite, zero or negative keeps the value of its last good price.
    fn equity(&self, prices: &Prices) -> f64;

    /// Signed position quantity of `symbol` (0 when flat).
    fn position_qty(&self, symbol: &str) -> f64;

    /// Largest increase of `|position|` (quantity) that `side` at `price` can still make,
    /// given cash, the leverage limit and the short rule.
    fn max_open_qty(&self, symbol: &str, side: OrderSide, price: f64, prices: &Prices) -> f64;

    /// Applies a fill; returns the realized PnL of this fill, net of its fee.
    fn apply_fill(&mut self, fill: &Fill) -> f64;

    /// The account at `at` (UTC ns), positions sorted by symbol.
    fn snapshot(&self, prices: &Prices, at: DateTimeNs) -> AccountSnapshot;
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::profile::MarketProfile;
    use crate::types::PositionView;
    use serde_json::json;

    /// A scripted account: proves the trait is implementable and usable as a trait object.
    struct Fake {
        profile: MarketProfile,
        qty: f64,
    }

    impl Account for Fake {
        fn profile(&self) -> &MarketProfile {
            &self.profile
        }
        fn equity(&self, _prices: &Prices) -> f64 {
            1_000.0
        }
        fn position_qty(&self, _symbol: &str) -> f64 {
            self.qty
        }
        fn max_open_qty(&self, _s: &str, _side: OrderSide, price: f64, _p: &Prices) -> f64 {
            1_000.0 / price
        }
        fn apply_fill(&mut self, fill: &Fill) -> f64 {
            self.qty += fill.signed_qty();
            -fill.fee
        }
        fn snapshot(&self, _prices: &Prices, at: DateTimeNs) -> AccountSnapshot {
            AccountSnapshot {
                datetime: at,
                equity: 1_000.0,
                cash: 1_000.0,
                positions_value: 0.0,
                realized_pnl: 0.0,
                fees_paid: 0.0,
                gross_exposure: 0.0,
                net_exposure: 0.0,
                positions: Vec::<PositionView>::new(),
            }
        }
    }

    #[test]
    fn the_trait_is_object_safe_and_applies_fills() {
        let profile = MarketProfile::from_dict(&json!({
            "market_id": "t", "currency": "USDT", "timezone": "UTC",
            "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
            "allow_short": false, "lot_size": 0.01, "taker_fee_bps": 10.0
        }))
        .unwrap();
        let mut account: Box<dyn Account> = Box::new(Fake { profile, qty: 0.0 });
        let fill = Fill {
            fill_id: "f1".into(),
            client_id: "c1".into(),
            symbol: "BTCUSDT".into(),
            side: OrderSide::Buy,
            qty: 2.0,
            price: 100.0,
            fee: 0.2,
            timestamp: 1,
            reason: crate::types::ReasonCode::Rebalance,
        };
        assert_eq!(account.apply_fill(&fill), -0.2);
        assert_eq!(account.position_qty("BTCUSDT"), 2.0);
        assert_eq!(
            account.max_open_qty("BTCUSDT", OrderSide::Buy, 100.0, &Prices::new()),
            10.0
        );
        assert_eq!(account.snapshot(&Prices::new(), 5).datetime, 5);
        assert_eq!(account.profile().market_id, "t");
        assert_eq!(account.equity(&Prices::new()), 1_000.0);
    }
}
