//! Domain types of Spec 03, section 5: enums, orders, fills, positions and account snapshots.
//!
//! Plain structs and enums with `serde`; no logic beyond validation. Quantities, prices, money
//! and weights are `f64`; times are `i64` UTC nanoseconds ([`DateTimeNs`]). Enum values are the
//! upper-case member names.

use std::fmt;
use std::str::FromStr;

use serde::{Deserialize, Serialize};

use crate::error::{VtError, VtResult};

/// UTC instant as nanoseconds since the Unix epoch.
pub type DateTimeNs = i64;

/// One basis point as a fraction (`10 bps = 10 * BPS`).
pub const BPS: f64 = 1e-4;
/// Nanoseconds in one second.
pub const NANOS_PER_SECOND: i64 = 1_000_000_000;
/// Absolute tolerance of [`approx_equal`].
pub const APPROX_ABS_TOL: f64 = 1e-9;
/// Relative tolerance of [`approx_equal`].
pub const APPROX_REL_TOL: f64 = 1e-9;

/// Tolerant float comparison; use it instead of `==` in logic (Spec 19, section 5).
pub fn approx_equal(a: f64, b: f64) -> bool {
    if a == b {
        return true;
    }
    if !a.is_finite() || !b.is_finite() {
        return false;
    }
    let diff = (a - b).abs();
    diff <= APPROX_ABS_TOL || diff <= APPROX_REL_TOL * a.abs().max(b.abs())
}

/// Defines a unit-only enum whose text form is the upper-case member name.
macro_rules! string_enum {
    ($(#[$meta:meta])* $name:ident { $($(#[$vmeta:meta])* $variant:ident => $text:literal),+ $(,)? }) => {
        $(#[$meta])*
        #[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord, Serialize, Deserialize)]
        pub enum $name {
            $($(#[$vmeta])* #[doc = concat!("`", $text, "`.")] #[serde(rename = $text)] $variant),+
        }

        impl $name {
            /// Every member, in declaration order.
            pub const ALL: &'static [$name] = &[$($name::$variant),+];

            /// The upper-case member name.
            pub fn as_str(self) -> &'static str {
                match self { $($name::$variant => $text),+ }
            }
        }

        impl fmt::Display for $name {
            fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str(self.as_str())
            }
        }

        impl FromStr for $name {
            type Err = VtError;

            /// Parses a member name, ignoring case and surrounding spaces.
            fn from_str(text: &str) -> VtResult<Self> {
                let wanted = text.trim().to_ascii_uppercase();
                for member in $name::ALL {
                    if member.as_str() == wanted {
                        return Ok(*member);
                    }
                }
                let allowed: Vec<&str> = $name::ALL.iter().map(|m| m.as_str()).collect();
                Err(VtError::config(format!(
                    "{} must be one of {}, got '{}'. Use one of the listed names.",
                    stringify!($name),
                    allowed.join(", "),
                    text
                )))
            }
        }
    };
}

string_enum! {
    /// Side of an order.
    OrderSide { Buy => "BUY", Sell => "SELL" }
}

string_enum! {
    /// Type of an order. Version 1 simulates market orders only.
    OrderType { Market => "MARKET", Limit => "LIMIT" }
}

string_enum! {
    /// Lifecycle state of an order.
    OrderStatus {
        New => "NEW",
        Submitted => "SUBMITTED",
        PartiallyFilled => "PARTIALLY_FILLED",
        Filled => "FILLED",
        Cancelled => "CANCELLED",
        Rejected => "REJECTED",
    }
}

string_enum! {
    /// Which signs of weight the portfolio may hold.
    PositionMode {
        LongOnly => "LONG_ONLY",
        ShortOnly => "SHORT_ONLY",
        LongShort => "LONG_SHORT",
        LongShortBalanced => "LONG_SHORT_BALANCED",
    }
}

string_enum! {
    /// Price at which an order decided on bar t fills.
    FillAt { NextOpen => "NEXT_OPEN", NextClose => "NEXT_CLOSE" }
}

string_enum! {
    /// When a triggered stop executes.
    StopExecution { Intrabar => "INTRABAR", NextBar => "NEXT_BAR" }
}

string_enum! {
    /// Why an order exists or was changed.
    ReasonCode {
        Rebalance => "REBALANCE",
        StopLoss => "STOP_LOSS",
        TakeProfit => "TAKE_PROFIT",
        TrailingStop => "TRAILING_STOP",
        TimeStop => "TIME_STOP",
        BreakerFlatten => "BREAKER_FLATTEN",
    }
}

string_enum! {
    /// Why a wanted trade was reduced or dropped. `NoCash` means "not enough buying power".
    RejectCode {
        NoShort => "NO_SHORT",
        NoCash => "NO_CASH",
        VolumeCap => "VOLUME_CAP",
        BelowTolerance => "BELOW_TOLERANCE",
        BelowMinQty => "BELOW_MIN_QTY",
        BelowMinNotional => "BELOW_MIN_NOTIONAL",
        NoPrice => "NO_PRICE",
        Unsettled => "UNSETTLED",
        NoMargin => "NO_MARGIN",
    }
}

string_enum! {
    /// Why the weight pipeline changed a weight.
    RuleCode {
        None => "NONE",
        Stopped => "STOPPED",
        Halted => "HALTED",
        ModeClip => "MODE_CLIP",
        AssetCap => "ASSET_CAP",
        SectorCap => "SECTOR_CAP",
        Balance => "BALANCE",
        GrossScale => "GROSS_SCALE",
        BookScale => "BOOK_SCALE",
    }
}

/// Output of the reconciler: a signed quantity change for one symbol.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct OrderIntent {
    /// Instrument symbol.
    pub symbol: String,
    /// Signed quantity change; positive buys.
    pub delta_qty: f64,
    /// Why the intent exists.
    pub reason: ReasonCode,
}

/// A wanted trade that was reduced or dropped, recorded in diagnostics.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Rejection {
    /// Decision time (UTC ns).
    pub datetime: DateTimeNs,
    /// Instrument symbol.
    pub symbol: String,
    /// Signed quantity that was wanted.
    pub wanted_qty: f64,
    /// Signed quantity that is allowed (may be 0).
    pub allowed_qty: f64,
    /// Why it was reduced or dropped.
    pub code: RejectCode,
}

/// An order sent to the simulated broker.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Order {
    /// Unique idempotency key.
    pub client_id: String,
    /// Instrument symbol.
    pub symbol: String,
    /// Buy or sell.
    pub side: OrderSide,
    /// Quantity, always positive.
    pub qty: f64,
    /// Market or limit.
    pub order_type: OrderType,
    /// Limit price (account currency), required for limit orders.
    pub limit_price: Option<f64>,
    /// Creation time (UTC ns).
    pub created_at: DateTimeNs,
    /// Why the order exists.
    pub reason: ReasonCode,
}

impl Order {
    /// Checks the field rules: non-empty ids, positive finite quantity, limit price rules.
    pub fn validate(&self) -> VtResult<()> {
        if self.client_id.is_empty() || self.symbol.is_empty() {
            return Err(VtError::config(
                "Order client_id and symbol must be non-empty, got an empty value. \
                 Give every order a unique client_id and a symbol.",
            ));
        }
        if !(self.qty.is_finite() && self.qty > 0.0) {
            return Err(VtError::config(format!(
                "Order qty must be a positive number, got {}. Use the side field for direction.",
                self.qty
            )));
        }
        match (self.order_type, self.limit_price) {
            (OrderType::Limit, None) => Err(VtError::config(
                "limit_price is required for a LIMIT order, got None. Set limit_price.",
            )),
            (OrderType::Limit, Some(p)) if !(p.is_finite() && p > 0.0) => Err(VtError::config(
                format!("limit_price must be > 0, got {p}. Set a positive limit_price."),
            )),
            (OrderType::Market, Some(_)) => Err(VtError::config(
                "limit_price is only valid for a LIMIT order, got a value on a MARKET order. \
                 Remove limit_price or use order_type LIMIT.",
            )),
            _ => Ok(()),
        }
    }
}

/// An executed trade.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Fill {
    /// Unique fill id (a counter inside a run).
    pub fill_id: String,
    /// Id of the order that caused the fill.
    pub client_id: String,
    /// Instrument symbol.
    pub symbol: String,
    /// Buy or sell.
    pub side: OrderSide,
    /// Quantity, always positive.
    pub qty: f64,
    /// Raw price after slippage (account currency).
    pub price: f64,
    /// Fee paid (account currency).
    pub fee: f64,
    /// Execution time (UTC ns).
    pub timestamp: DateTimeNs,
    /// Why the underlying order existed.
    pub reason: ReasonCode,
}

impl Fill {
    /// Signed quantity: positive for a buy, negative for a sell.
    pub fn signed_qty(&self) -> f64 {
        match self.side {
            OrderSide::Buy => self.qty,
            OrderSide::Sell => -self.qty,
        }
    }

    /// Traded value `qty * price` (account currency, unsigned).
    pub fn value(&self) -> f64 {
        self.qty * self.price
    }

    /// Checks `qty > 0`, `price > 0`, `fee >= 0` and finiteness.
    pub fn validate(&self) -> VtResult<()> {
        let ok = self.qty.is_finite()
            && self.qty > 0.0
            && self.price.is_finite()
            && self.price > 0.0
            && self.fee.is_finite()
            && self.fee >= 0.0;
        if ok {
            Ok(())
        } else {
            Err(VtError::config(format!(
                "Fill needs qty > 0, price > 0 and fee >= 0, got qty={}, price={}, fee={}. \
                 Check the fill model that produced it.",
                self.qty, self.price, self.fee
            )))
        }
    }
}

/// One open position of an account snapshot.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct PositionView {
    /// Instrument symbol.
    pub symbol: String,
    /// Signed quantity.
    pub qty: f64,
    /// Average entry price.
    pub avg_price: f64,
    /// Last market price.
    pub market_price: f64,
    /// Signed notional in account currency.
    pub market_value: f64,
    /// Unrealized profit and loss (account currency).
    pub unrealized_pnl: f64,
}

/// The account at one bar.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct AccountSnapshot {
    /// Snapshot time (UTC ns).
    pub datetime: DateTimeNs,
    /// Cash plus signed positions value.
    pub equity: f64,
    /// Cash balance.
    pub cash: f64,
    /// Signed sum of market values.
    pub positions_value: f64,
    /// Running realized PnL since the start.
    pub realized_pnl: f64,
    /// Running fees since the start.
    pub fees_paid: f64,
    /// Gross exposure as a fraction of equity.
    pub gross_exposure: f64,
    /// Net exposure as a fraction of equity.
    pub net_exposure: f64,
    /// Open positions, sorted by symbol.
    pub positions: Vec<PositionView>,
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn enums_round_trip_through_text_and_serde() {
        for member in PositionMode::ALL {
            assert_eq!(member.as_str().parse::<PositionMode>().unwrap(), *member);
            let json = serde_json::to_string(member).unwrap();
            assert_eq!(json, format!("\"{}\"", member.as_str()));
            assert_eq!(
                serde_json::from_str::<PositionMode>(&json).unwrap(),
                *member
            );
        }
        assert_eq!(
            "long_short".parse::<PositionMode>().unwrap(),
            PositionMode::LongShort
        );
        assert_eq!(" next_open ".parse::<FillAt>().unwrap(), FillAt::NextOpen);
    }

    #[test]
    fn enum_values_match_spec_03() {
        let names = |all: &[RejectCode]| all.iter().map(|c| c.as_str()).collect::<Vec<_>>();
        assert_eq!(
            names(RejectCode::ALL),
            [
                "NO_SHORT",
                "NO_CASH",
                "VOLUME_CAP",
                "BELOW_TOLERANCE",
                "BELOW_MIN_QTY",
                "BELOW_MIN_NOTIONAL",
                "NO_PRICE",
                "UNSETTLED",
                "NO_MARGIN"
            ]
        );
        assert_eq!(RuleCode::ALL.len(), 9);
        assert_eq!(ReasonCode::ALL.len(), 6);
        assert_eq!(OrderStatus::ALL.len(), 6);
        assert_eq!(StopExecution::ALL.len(), 2);
        assert_eq!(OrderType::ALL.len(), 2);
        assert_eq!(OrderSide::ALL.len(), 2);
    }

    #[test]
    fn unknown_enum_text_is_a_config_error_with_advice() {
        let err = "SIDEWAYS".parse::<OrderSide>().unwrap_err();
        assert_eq!(err.kind, crate::error::ErrorKind::Config);
        assert!(err.message.contains("BUY, SELL"));
        assert!(err.message.contains("SIDEWAYS"));
    }

    #[test]
    fn approx_equal_handles_zero_scale_and_non_finite() {
        assert!(approx_equal(0.0, 1e-12));
        assert!(approx_equal(1e9, 1e9 + 0.5));
        assert!(!approx_equal(1.0, 1.001));
        assert!(!approx_equal(f64::NAN, f64::NAN));
        assert!(!approx_equal(f64::INFINITY, 1.0));
        assert!(approx_equal(f64::INFINITY, f64::INFINITY));
    }

    fn order() -> Order {
        Order {
            client_id: "c1".into(),
            symbol: "BTCUSDT".into(),
            side: OrderSide::Buy,
            qty: 0.5,
            order_type: OrderType::Market,
            limit_price: None,
            created_at: 0,
            reason: ReasonCode::Rebalance,
        }
    }

    #[test]
    fn order_validation_rules() {
        assert!(order().validate().is_ok());
        assert!(Order {
            qty: 0.0,
            ..order()
        }
        .validate()
        .is_err());
        assert!(Order {
            qty: -1.0,
            ..order()
        }
        .validate()
        .is_err());
        assert!(Order {
            client_id: String::new(),
            ..order()
        }
        .validate()
        .is_err());
        assert!(Order {
            order_type: OrderType::Limit,
            ..order()
        }
        .validate()
        .is_err());
        assert!(Order {
            order_type: OrderType::Limit,
            limit_price: Some(10.0),
            ..order()
        }
        .validate()
        .is_ok());
        assert!(Order {
            limit_price: Some(10.0),
            ..order()
        }
        .validate()
        .is_err());
    }

    #[test]
    fn fill_helpers() {
        let fill = Fill {
            fill_id: "f1".into(),
            client_id: "c1".into(),
            symbol: "BTCUSDT".into(),
            side: OrderSide::Sell,
            qty: 2.0,
            price: 100.0,
            fee: 0.2,
            timestamp: 5,
            reason: ReasonCode::StopLoss,
        };
        assert_eq!(fill.signed_qty(), -2.0);
        assert_eq!(fill.value(), 200.0);
        assert!(fill.validate().is_ok());
        assert!(Fill { fee: -1.0, ..fill }.validate().is_err());
    }
}
