//! `RiskState`: the only mutable risk data (Spec 09, section 6).
//!
//! It is owned by the engine and handed to the risk functions. It converts to and from JSON so
//! the paper trading engine can persist it across restarts.

use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::error::{VtError, VtResult};

/// What the risk module remembers about one open position.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct PositionRiskState {
    /// `+1` long, `-1` short.
    pub sign: i8,
    /// Average entry price of the current position.
    pub entry_price: f64,
    /// Highest raw high (long) or lowest raw low (short) since entry.
    pub best_price: f64,
    /// Bars since the position was opened, the opening bar included.
    pub bars_held: u32,
}

/// A symbol that stays out until the alpha lets go (Spec 09, section 4.5).
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct BlockState {
    /// Sign of the position that was stopped.
    pub sign: i8,
    /// Decision bars that have passed since the stop (the stop bar itself is 0).
    pub bars_since_stop: u32,
    /// The alpha asked for zero or the opposite sign on some bar after the stop.
    pub released_seen: bool,
}

/// The mutable risk state of one run or one paper session.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct RiskState {
    /// Highest equity seen.
    pub peak_equity: f64,
    /// Equity at the previous trading day's close (the base of the daily loss limit).
    pub day_open_equity: f64,
    /// Trading day of the last bar, as days since 0001-01-01; `None` before the first bar.
    pub day: Option<i64>,
    /// Equity at the last bar close.
    pub last_equity: f64,
    /// The drawdown breaker fired: everything is flat and stays flat.
    pub halted: bool,
    /// The daily loss breaker fired: everything is flat until the next trading day.
    pub paused: bool,
    /// Open positions by symbol.
    pub positions: BTreeMap<String, PositionRiskState>,
    /// Symbols blocked after a stop.
    pub blocked: BTreeMap<String, BlockState>,
}

impl RiskState {
    /// A fresh state for an account that starts with `initial_cash`.
    pub fn new(initial_cash: f64) -> RiskState {
        RiskState {
            peak_equity: initial_cash,
            day_open_equity: initial_cash,
            day: None,
            last_equity: initial_cash,
            halted: false,
            paused: false,
            positions: BTreeMap::new(),
            blocked: BTreeMap::new(),
        }
    }

    /// JSON form, with a stable key order.
    pub fn to_dict(&self) -> Value {
        serde_json::to_value(self).unwrap_or(Value::Null)
    }

    /// Restores a state written by [`RiskState::to_dict`]. Returns `ConfigError` for anything
    /// else.
    pub fn from_dict(value: &Value) -> VtResult<RiskState> {
        serde_json::from_value(value.clone()).map_err(|err| {
            VtError::config(format!(
                "the risk state is not valid: {err}. Pass the dict that RiskState.to_dict returned."
            ))
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_state_round_trips_through_a_dict() {
        let mut state = RiskState::new(1000.0);
        state.halted = true;
        state.positions.insert(
            "A".into(),
            PositionRiskState {
                sign: -1,
                entry_price: 10.0,
                best_price: 9.0,
                bars_held: 3,
            },
        );
        state.blocked.insert(
            "B".into(),
            BlockState {
                sign: 1,
                bars_since_stop: 2,
                released_seen: true,
            },
        );
        let back = RiskState::from_dict(&state.to_dict()).unwrap();
        assert_eq!(back, state);
    }

    #[test]
    fn a_wrong_dict_is_a_config_error() {
        let err = RiskState::from_dict(&serde_json::json!({"halted": 3})).unwrap_err();
        assert!(err.message.contains("risk state"), "{}", err.message);
    }
}
