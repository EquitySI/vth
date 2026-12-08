//! Python classes for the configuration objects (Spec 03, section 7): `MarketProfile`,
//! `RiskConfig`, `BacktestConfig`.
//!
//! They are built from keyword arguments or `from_dict`; both go through the one validation in
//! Rust (`from_dict` of the core type), so unknown keys get a "did you mean" hint and every
//! problem is reported at once. Instances are frozen; `to_dict()` is JSON-safe with a stable key
//! order, and `from_dict(x.to_dict()) == x`.

use pyo3::prelude::*;
use pyo3::types::PyDict;
use serde_json::{Map, Value};
use vt_core::profile::MarketProfile;
use vt_core::risk::config::RiskConfig;
use vt_core::sim::config::BacktestConfig;

use crate::convert::{json_to_py, ns_to_datetime, py_to_json};
use crate::errors::VtPyResult;
use crate::types::enum_member;

fn kwargs_to_value(kwargs: Option<&Bound<'_, PyDict>>) -> VtPyResult<Value> {
    match kwargs {
        Some(d) => py_to_json(d.as_any()),
        None => Ok(Value::Object(Map::new())),
    }
}

/// Merges keyword overrides into a dictionary (for `replace`).
fn merged(base: Value, kwargs: Option<&Bound<'_, PyDict>>) -> VtPyResult<Value> {
    let mut base = base;
    if let (Some(map), Value::Object(extra)) = (base.as_object_mut(), kwargs_to_value(kwargs)?) {
        for (key, value) in extra {
            map.insert(key, value);
        }
    }
    Ok(base)
}

macro_rules! config_class {
    (
        $cls:ident, $name:literal, $inner:ty
    ) => {
        #[pyclass(frozen, eq, name = $name, module = "vector_trading")]
        #[derive(PartialEq)]
        pub struct $cls(pub $inner);

        #[pymethods]
        impl $cls {
            #[new]
            #[pyo3(signature = (**kwargs))]
            fn new(kwargs: Option<&Bound<'_, PyDict>>) -> VtPyResult<Self> {
                Ok(Self(<$inner>::from_dict(&kwargs_to_value(kwargs)?)?))
            }

            /// Builds the config from a dictionary, with the same validation as the constructor.
            #[staticmethod]
            fn from_dict(values: &Bound<'_, PyDict>) -> VtPyResult<Self> {
                Ok(Self(<$inner>::from_dict(&py_to_json(values.as_any())?)?))
            }

            /// JSON-safe dictionary with a stable key order.
            fn to_dict<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
                json_to_py(py, &self.0.to_dict())
            }

            /// A new config with some fields changed (the instance itself is frozen).
            #[pyo3(signature = (**kwargs))]
            fn replace(&self, kwargs: Option<&Bound<'_, PyDict>>) -> VtPyResult<Self> {
                Ok(Self(<$inner>::from_dict(&merged(
                    self.0.to_dict(),
                    kwargs,
                )?)?))
            }

            fn __repr__(&self) -> String {
                format!("{}({})", $name, self.0.to_dict())
            }

            fn __hash__(&self) -> u64 {
                use std::hash::{Hash, Hasher};
                let mut hasher = std::collections::hash_map::DefaultHasher::new();
                self.0.to_dict().to_string().hash(&mut hasher);
                hasher.finish()
            }
        }
    };
}

config_class!(PyMarketProfile, "MarketProfile", MarketProfile);
config_class!(PyRiskConfig, "RiskConfig", RiskConfig);
config_class!(PyBacktestConfig, "BacktestConfig", BacktestConfig);

macro_rules! plain_getters {
    ($cls:ident; $($field:ident : $ty:ty),* $(,)?) => {
        #[pymethods]
        impl $cls {
            $(
                #[getter]
                fn $field(&self) -> $ty {
                    self.0.$field.clone()
                }
            )*
        }
    };
}

plain_getters!(
    PyMarketProfile;
    market_id: String, description: String, currency: String, timezone: String,
    trading_sessions: Vec<String>, weekmask: String, holidays: Vec<String>,
    trading_days_per_year: u32, allow_short: bool, max_leverage: f64, lot_size: f64,
    min_qty: f64, min_notional: f64, tick_size: Option<f64>, taker_fee_bps: f64,
    maker_fee_bps: f64,
);
plain_getters!(
    PyRiskConfig;
    max_gross_leverage: f64, max_asset_weight: Option<f64>, max_sector_weight: Option<f64>,
    stop_loss_pct: Option<f64>, take_profit_pct: Option<f64>, trailing_stop_pct: Option<f64>,
    atr_stop_mult: Option<f64>, atr_stop_period: u32, max_holding_bars: Option<u32>,
    stop_cooldown_bars: u32, max_portfolio_dd_pct: Option<f64>, daily_loss_limit_pct: Option<f64>,
);
plain_getters!(
    PyBacktestConfig;
    initial_cash: f64, slippage_bps: f64, max_volume_pct: Option<f64>,
    rebalance_tolerance_pct: f64, cash_buffer_pct: f64, risk_free_rate: f64, check: bool,
    check_samples: u32, record_positions: bool,
);

#[pymethods]
impl PyRiskConfig {
    /// Allowed signs of weight, or `None` for "follow the profile".
    #[getter]
    fn position_mode<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
        self.0
            .position_mode
            .map(|m| enum_member(py, "PositionMode", m.as_str()))
            .transpose()
    }

    /// Whether a triggered stop executes inside the bar or on the next bar.
    #[getter]
    fn stop_execution<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        enum_member(py, "StopExecution", self.0.stop_execution.as_str())
    }
}

#[pymethods]
impl PyBacktestConfig {
    /// Fill price rule (a `FillAt`).
    #[getter]
    fn fill_at<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        enum_member(py, "FillAt", self.0.fill_at.as_str())
    }

    /// First bar on which the account may trade (timezone-aware UTC) or `None`.
    #[getter]
    fn start<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
        self.0.start.map(|ns| ns_to_datetime(py, ns)).transpose()
    }

    /// Last bar (timezone-aware UTC) or `None`.
    #[getter]
    fn end<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
        self.0.end.map(|ns| ns_to_datetime(py, ns)).transpose()
    }
}

#[pymethods]
impl PyMarketProfile {
    /// What is traded: `"spot"`, `"stock"` or `"future"`.
    #[getter]
    fn kind(&self) -> &'static str {
        self.0.kind.as_str()
    }

    /// The first 16 hex characters of the SHA-256 of the canonical JSON of `to_dict()`.
    #[getter]
    fn profile_hash(&self) -> String {
        self.0.profile_hash()
    }

    /// Fee of one fill of traded value `value`: `value * taker_fee_bps / 10000`.
    fn taker_fee(&self, value: f64) -> f64 {
        self.0.taker_fee(value)
    }
}

#[pymethods]
impl PyRiskConfig {
    /// Checks this config against a profile and the instruments table (Spec 09, section 2.1);
    /// raises `ConfigError` listing every problem.
    #[pyo3(signature = (profile, has_sector_column=false))]
    fn validate(&self, profile: &PyMarketProfile, has_sector_column: bool) -> VtPyResult<()> {
        Ok(self.0.validate(&profile.0, has_sector_column)?)
    }
}
