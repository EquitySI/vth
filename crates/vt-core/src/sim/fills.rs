//! The fill model: one pending order on one bar (Spec 10, section 4.3).
//!
//! Pure: it reads the order, the bar and the account, and returns what would be filled and why a
//! quantity was reduced. The caller applies the fill to the account.

use crate::account::{Account, Prices};
use crate::reconciler::round_toward_zero;
use crate::rules::TradingRules;
use crate::sim::config::BacktestConfig;
use crate::sim::kinds::KindAccount;
use crate::types::{DateTimeNs, FillAt, OrderSide, ReasonCode, RejectCode, Rejection, BPS};

/// Raw prices and volume of one symbol on one bar.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Bar {
    /// Raw open.
    pub open: f64,
    /// Raw high.
    pub high: f64,
    /// Raw low.
    pub low: f64,
    /// Raw close.
    pub close: f64,
    /// Traded volume in base units.
    pub volume: f64,
}

/// An order decided on an earlier bar and waiting for its fill bar.
#[derive(Debug, Clone, PartialEq)]
pub struct PendingOrder {
    /// Sequential order id, for example `O000001`.
    pub client_id: String,
    /// Instrument symbol.
    pub symbol: String,
    /// Signed quantity: positive buys, negative sells.
    pub delta_qty: f64,
    /// Why the order exists.
    pub reason: ReasonCode,
    /// Raw close of the decision bar: the price the reconciler sized the order with.
    pub decision_price: f64,
}

/// What the fill model decided for one order.
#[derive(Debug, Clone, PartialEq)]
pub struct FillPlan {
    /// Quantity to fill (always positive); `0.0` when nothing fills.
    pub qty: f64,
    /// Fill price after slippage (`0.0` when nothing fills).
    pub price: f64,
    /// Fee for `qty` at `price`.
    pub fee: f64,
    /// Every reduction or drop, in the order of the checks.
    pub rejections: Vec<Rejection>,
}

/// Everything the fill model reads besides the order and the bar.
pub struct FillEnv<'a> {
    /// Fill bar time.
    pub time: DateTimeNs,
    /// Backtest settings (`fill_at`, `slippage_bps`, `max_volume_pct`).
    pub config: &'a BacktestConfig,
    /// Size rules of the symbol.
    pub rules: TradingRules,
    /// The account, for position and buying power.
    pub account: &'a KindAccount,
    /// Prices used for buying power (last known closes).
    pub prices: &'a Prices,
}

fn nothing(rejections: Vec<Rejection>) -> FillPlan {
    FillPlan {
        qty: 0.0,
        price: 0.0,
        fee: 0.0,
        rejections,
    }
}

/// Reference price of a bar for the configured fill moment.
pub fn reference_price(bar: &Bar, fill_at: FillAt) -> f64 {
    match fill_at {
        FillAt::NextOpen => bar.open,
        FillAt::NextClose => bar.close,
    }
}

/// Price after slippage: buys fill above the reference, sells below.
pub fn slipped_price(reference: f64, side: OrderSide, slippage_bps: f64) -> f64 {
    match side {
        OrderSide::Buy => reference * (1.0 + slippage_bps * BPS),
        OrderSide::Sell => reference * (1.0 - slippage_bps * BPS),
    }
}

/// True when the signed order moves the position toward zero without crossing it.
fn reduces_position(position: f64, delta: f64, qty: f64) -> bool {
    position != 0.0 && (position > 0.0) != (delta > 0.0) && qty <= position.abs() * (1.0 + 1e-9)
}

/// Plans the fill of `order` on `bar`. `bar` is `None` when the symbol has no bar;
/// `filled_this_bar` is the quantity already filled for the symbol on this bar (volume cap).
pub fn plan_fill(
    env: &FillEnv<'_>,
    order: &PendingOrder,
    bar: Option<&Bar>,
    filled_this_bar: f64,
) -> FillPlan {
    let wanted = order.delta_qty;
    let reject = |allowed: f64, code: RejectCode| Rejection {
        datetime: env.time,
        symbol: order.symbol.clone(),
        wanted_qty: wanted,
        allowed_qty: allowed.copysign(wanted),
        code,
    };
    let mut rejections = Vec::new();

    let usable = bar.filter(|b| b.volume > 0.0 && b.volume.is_finite());
    let Some(bar) = usable else {
        return nothing(vec![reject(0.0, RejectCode::NoPrice)]);
    };
    let reference = reference_price(bar, env.config.fill_at);
    if !(reference.is_finite() && reference > 0.0) {
        return nothing(vec![reject(0.0, RejectCode::NoPrice)]);
    }
    let side = if wanted > 0.0 {
        OrderSide::Buy
    } else {
        OrderSide::Sell
    };
    let price = slipped_price(reference, side, env.config.slippage_bps);
    let mut qty = wanted.abs();

    // 1. Volume cap, rounded down to the lot size.
    if let Some(pct) = env.config.max_volume_pct {
        let room = (pct * bar.volume - filled_this_bar).max(0.0);
        let capped = round_toward_zero(room, env.rules.lot_size);
        if qty > capped {
            rejections.push(reject(capped, RejectCode::VolumeCap));
            qty = capped;
        }
    }

    let position = env.account.position_qty(&order.symbol);
    let reducing = reduces_position(position, wanted, qty);

    // 1b. What the kind of the profile lets the fill trade: the settled shares and cash of a
    // stock, the margin of a future. A spot account has no such limit.
    if qty > 0.0 {
        let limit = env
            .account
            .fill_limit(&order.symbol, side, qty, price, env.prices);
        if let Some(limit) = limit {
            let allowed = round_toward_zero(limit.max_qty, env.rules.lot_size);
            if qty > allowed {
                rejections.push(reject(allowed, limit.code));
                qty = allowed;
            }
        }
    }

    // 2. Affordability: an increase must fit the buying power the account has now. The reconciler
    // sized it at the decision price, with the sales before it filled at that price too; a sale
    // that fills lower (a gap, slippage) leaves less cash, and a purchase or short sale at the
    // decision price or below needs the same check as a dearer one.
    if qty > 0.0 && !reducing {
        let room = env
            .account
            .max_open_qty(&order.symbol, side, price, env.prices);
        let affordable = round_toward_zero(room, env.rules.lot_size);
        if qty > affordable {
            rejections.push(reject(affordable, RejectCode::NoCash));
            qty = affordable;
        }
    }

    // 3. Size floors after any reduction. Reductions are exempt: they only lower exposure.
    if qty > 0.0 && !reducing {
        if qty < env.rules.min_qty {
            rejections.push(reject(0.0, RejectCode::BelowMinQty));
            qty = 0.0;
        } else if qty * price < env.rules.min_notional {
            rejections.push(reject(0.0, RejectCode::BelowMinNotional));
            qty = 0.0;
        }
    }
    if qty <= 0.0 {
        return nothing(rejections);
    }
    let fee = env.account.fee(qty, price);
    FillPlan {
        qty,
        price,
        fee,
        rejections,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::account::Account;
    use crate::profile::MarketProfile;
    use crate::sim_account::SimAccount;
    use serde_json::json;
    use std::sync::Arc;

    fn bar(open: f64, close: f64, volume: f64) -> Bar {
        Bar {
            open,
            high: open.max(close),
            low: open.min(close),
            close,
            volume,
        }
    }

    fn account(cash: f64) -> SimAccount {
        let p = Arc::new(
            MarketProfile::from_dict(&json!({
                "market_id": "t", "currency": "USDT", "timezone": "UTC",
                "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
                "allow_short": true, "max_leverage": 2.0, "lot_size": 0.01,
                "min_notional": 5.0, "taker_fee_bps": 10.0
            }))
            .unwrap(),
        );
        SimAccount::new(p, cash, Some(1.0), 0.002).unwrap()
    }

    fn rules() -> TradingRules {
        TradingRules {
            lot_size: 0.01,
            min_qty: 0.01,
            min_notional: 5.0,
        }
    }

    fn order(delta: f64, decision: f64) -> PendingOrder {
        PendingOrder {
            client_id: "O000001".into(),
            symbol: "A".into(),
            delta_qty: delta,
            reason: ReasonCode::Rebalance,
            decision_price: decision,
        }
    }

    fn plan(
        config: &BacktestConfig,
        account: &SimAccount,
        order: &PendingOrder,
        bar: Option<&Bar>,
    ) -> FillPlan {
        let prices = Prices::new();
        let ledger = KindAccount::Spot(account.clone());
        let env = FillEnv {
            time: 9,
            config,
            rules: rules(),
            account: &ledger,
            prices: &prices,
        };
        plan_fill(&env, order, bar, 0.0)
    }

    #[test]
    fn a_buy_fills_above_and_a_sell_below_the_open() {
        let config = BacktestConfig::default();
        let acc = account(10_000.0);
        let b = bar(100.0, 101.0, 1_000.0);
        let buy = plan(&config, &acc, &order(2.0, 100.0), Some(&b));
        assert!((buy.price - 100.05).abs() < 1e-9);
        assert_eq!(buy.qty, 2.0);
        assert!((buy.fee - 2.0 * 100.05 * 0.001).abs() < 1e-9);
        let sell = plan(&config, &acc, &order(-2.0, 100.0), Some(&b));
        assert!((sell.price - 99.95).abs() < 1e-9);
    }

    #[test]
    fn next_close_uses_the_close() {
        let config = BacktestConfig {
            fill_at: FillAt::NextClose,
            slippage_bps: 0.0,
            ..BacktestConfig::default()
        };
        let p = plan(
            &config,
            &account(1_000.0),
            &order(1.0, 101.0),
            Some(&bar(100.0, 101.0, 9.0)),
        );
        assert_eq!(p.price, 101.0);
    }

    #[test]
    fn no_bar_or_no_volume_means_no_price() {
        let config = BacktestConfig::default();
        let acc = account(1_000.0);
        let none = plan(&config, &acc, &order(1.0, 100.0), None);
        assert_eq!(none.qty, 0.0);
        assert_eq!(none.rejections[0].code, RejectCode::NoPrice);
        let flat = plan(
            &config,
            &acc,
            &order(1.0, 100.0),
            Some(&bar(100.0, 100.0, 0.0)),
        );
        assert_eq!(flat.rejections[0].code, RejectCode::NoPrice);
    }

    #[test]
    fn the_volume_cap_rounds_down_to_the_lot() {
        let config = BacktestConfig {
            max_volume_pct: Some(0.1),
            slippage_bps: 0.0,
            ..BacktestConfig::default()
        };
        // cap = 0.1 * 33.33 = 3.333 -> 3.33
        let p = plan(
            &config,
            &account(10_000.0),
            &order(5.0, 100.0),
            Some(&bar(100.0, 100.0, 33.33)),
        );
        assert!((p.qty - 3.33).abs() < 1e-9);
        assert_eq!(p.rejections.len(), 1);
        assert_eq!(p.rejections[0].code, RejectCode::VolumeCap);
        assert!((p.rejections[0].allowed_qty - 3.33).abs() < 1e-9);
    }

    #[test]
    fn a_zero_volume_cap_drops_the_order() {
        let config = BacktestConfig {
            max_volume_pct: Some(0.001),
            ..BacktestConfig::default()
        };
        let p = plan(
            &config,
            &account(10_000.0),
            &order(5.0, 100.0),
            Some(&bar(100.0, 100.0, 1.0)),
        );
        assert_eq!(p.qty, 0.0);
        assert_eq!(p.rejections[0].code, RejectCode::VolumeCap);
    }

    #[test]
    fn size_floors_apply_after_the_reduction() {
        let config = BacktestConfig {
            max_volume_pct: Some(1.0),
            slippage_bps: 0.0,
            ..BacktestConfig::default()
        };
        // volume 0.04 -> qty 0.04 * 100 = 4.0 < min_notional 5
        let p = plan(
            &config,
            &account(10_000.0),
            &order(1.0, 100.0),
            Some(&bar(100.0, 100.0, 0.04)),
        );
        assert_eq!(p.qty, 0.0);
        let codes: Vec<_> = p.rejections.iter().map(|r| r.code).collect();
        assert_eq!(codes, [RejectCode::VolumeCap, RejectCode::BelowMinNotional]);
    }

    #[test]
    fn a_dearer_fill_is_cut_to_the_buying_power() {
        let config = BacktestConfig {
            slippage_bps: 0.0,
            ..BacktestConfig::default()
        };
        let acc = account(1_000.0);
        // decision at 90, bar opens at 100: all-in sizing at 90 no longer fits.
        let p = plan(
            &config,
            &acc,
            &order(11.0, 90.0),
            Some(&bar(100.0, 100.0, 1e6)),
        );
        let room = acc.max_open_qty("A", OrderSide::Buy, 100.0, &Prices::new());
        assert!((p.qty - round_toward_zero(room, 0.01)).abs() < 1e-9);
        assert!(p.qty < 11.0);
        assert_eq!(p.rejections[0].code, RejectCode::NoCash);
    }

    #[test]
    fn a_purchase_at_the_decision_price_is_cut_when_the_cash_is_short() {
        let config = BacktestConfig {
            slippage_bps: 0.0,
            ..BacktestConfig::default()
        };
        // The reconciler sized 11 units at 90 against 1,000 of cash; a sale before it filled low and the
        // account holds 500. The fill is at the decision price, not above it.
        let acc = account(500.0);
        let p = plan(
            &config,
            &acc,
            &order(11.0, 90.0),
            Some(&bar(90.0, 90.0, 1e6)),
        );
        let room = acc.max_open_qty("A", OrderSide::Buy, 90.0, &Prices::new());
        assert!((p.qty - round_toward_zero(room, 0.01)).abs() < 1e-9);
        assert!(p.qty < 6.0);
        assert_eq!(p.rejections[0].code, RejectCode::NoCash);
        assert!(500.0 - p.qty * p.price - p.fee >= 0.0);
    }

    #[test]
    fn a_short_sale_below_the_decision_price_is_cut_to_the_buying_power() {
        let config = BacktestConfig::default(); // 5 bps slippage: a sale fills below the decision
        let acc = account(1_000.0); // allow_short, leverage 1: about 9.9 units at 100
        let p = plan(
            &config,
            &acc,
            &order(-20.0, 100.0),
            Some(&bar(100.0, 100.0, 1e6)),
        );
        let room = acc.max_open_qty("A", OrderSide::Sell, p.price, &Prices::new());
        assert!((p.qty - round_toward_zero(room, 0.01)).abs() < 1e-9);
        assert!(p.qty < 10.0);
        assert_eq!(p.rejections[0].code, RejectCode::NoCash);
    }

    #[test]
    fn an_increase_that_fits_is_not_cut() {
        let config = BacktestConfig {
            slippage_bps: 0.0,
            ..BacktestConfig::default()
        };
        let acc = account(10_000.0);
        let want = round_toward_zero(
            acc.max_open_qty("A", OrderSide::Buy, 100.0, &Prices::new()),
            0.01,
        );
        let p = plan(
            &config,
            &acc,
            &order(want, 100.0),
            Some(&bar(100.0, 100.0, 1e6)),
        );
        assert_eq!(p.qty, want);
        assert!(p.rejections.is_empty());
    }

    #[test]
    fn exits_are_exempt_from_the_floors() {
        let config = BacktestConfig {
            slippage_bps: 0.0,
            ..BacktestConfig::default()
        };
        let mut acc = account(1_000.0);
        acc.apply_trade("A", 0.3, 10.0, 0.0);
        let p = plan(
            &config,
            &acc,
            &order(-0.3, 10.0),
            Some(&bar(10.0, 10.0, 100.0)),
        );
        assert_eq!(p.qty, 0.3);
        assert!(p.rejections.is_empty());
    }
}
