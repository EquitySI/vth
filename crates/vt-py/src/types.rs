//! Python classes for the domain types of Spec 03, section 5: the enums (as `StrEnum`) and the
//! read-only records `OrderIntent`, `Rejection`, `Order`, `Fill`, `PositionView`,
//! `AccountSnapshot`. Enum values are the upper-case member names, built from the Rust lists so
//! that Rust stays the single source of truth.

use std::str::FromStr;

use pyo3::prelude::*;
use pyo3::sync::PyOnceLock;
use pyo3::types::{PyDict, PyModule, PyTuple};
use serde_json::Value;
use vt_core::error::VtError;
use vt_core::panel::format_ns;
use vt_core::types::{
    AccountSnapshot, Fill, FillAt, Order, OrderIntent, OrderSide, OrderStatus, OrderType,
    PositionMode, PositionView, ReasonCode, RejectCode, Rejection, RuleCode, StopExecution,
};

use crate::convert::{datetime_to_ns, json_to_py, ns_to_datetime};
use crate::errors::VtPyResult;

static ENUMS: PyOnceLock<Py<PyDict>> = PyOnceLock::new();

macro_rules! names {
    ($ty:ty) => {
        <$ty>::ALL
            .iter()
            .map(|m| m.as_str())
            .collect::<Vec<&'static str>>()
    };
}

fn enum_table() -> Vec<(&'static str, Vec<&'static str>)> {
    vec![
        ("OrderSide", names!(OrderSide)),
        ("OrderType", names!(OrderType)),
        ("OrderStatus", names!(OrderStatus)),
        ("PositionMode", names!(PositionMode)),
        ("FillAt", names!(FillAt)),
        ("StopExecution", names!(StopExecution)),
        ("ReasonCode", names!(ReasonCode)),
        ("RejectCode", names!(RejectCode)),
        ("RuleCode", names!(RuleCode)),
    ]
}

/// Creates the `StrEnum` classes, adds them to the module and remembers them for conversions.
pub fn register(py: Python<'_>, module: &Bound<'_, PyModule>) -> PyResult<()> {
    let strenum = py.import("enum")?.getattr("StrEnum")?;
    let classes = PyDict::new(py);
    for (name, members) in enum_table() {
        let mapping = PyDict::new(py);
        for member in members {
            mapping.set_item(member, member)?;
        }
        let kwargs = PyDict::new(py);
        kwargs.set_item("module", "vector_trading")?;
        let class = strenum.call((name, mapping), Some(&kwargs))?;
        module.add(name, &class)?;
        classes.set_item(name, class)?;
    }
    // A second initialization (a re-import) keeps the first set of classes.
    let _ = ENUMS.set(py, classes.unbind());
    for class in [
        module.add_class::<PyOrderIntent>(),
        module.add_class::<PyRejection>(),
        module.add_class::<PyOrder>(),
        module.add_class::<PyFill>(),
        module.add_class::<PyPositionView>(),
        module.add_class::<PyAccountSnapshot>(),
    ] {
        class?;
    }
    Ok(())
}

/// The member `value` of the enum class `class_name`.
pub fn enum_member<'py>(
    py: Python<'py>,
    class_name: &str,
    value: &str,
) -> PyResult<Bound<'py, PyAny>> {
    let classes = ENUMS.get(py).ok_or_else(|| {
        pyo3::exceptions::PyRuntimeError::new_err("enum classes are not initialized")
    })?;
    classes
        .bind(py)
        .get_item(class_name)?
        .ok_or_else(|| {
            pyo3::exceptions::PyRuntimeError::new_err(format!("unknown enum class {class_name}"))
        })?
        .call1((value,))
}

/// Parses an enum member name (any case) or raises `ConfigError`.
pub fn parse_enum<T: FromStr<Err = VtError>>(text: &str) -> VtPyResult<T> {
    Ok(text.parse::<T>()?)
}

fn iso_fields(mut value: Value, keys: &[&str], source: &[(&str, i64)]) -> Value {
    if let Some(map) = value.as_object_mut() {
        for (key, ns) in source {
            if keys.contains(key) {
                map.insert((*key).to_owned(), Value::String(format_ns(*ns)));
            }
        }
    }
    value
}

fn dict_of(py: Python<'_>, value: &Value) -> PyResult<Py<PyAny>> {
    Ok(json_to_py(py, value)?.unbind())
}

fn compact(value: &Value) -> String {
    value.to_string()
}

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

/// A signed quantity change for one symbol (reconciler output).
#[pyclass(frozen, eq, name = "OrderIntent", module = "vector_trading")]
#[derive(PartialEq)]
pub struct PyOrderIntent(pub OrderIntent);

#[pymethods]
impl PyOrderIntent {
    #[new]
    #[pyo3(signature = (symbol, delta_qty, reason="REBALANCE"))]
    fn new(symbol: String, delta_qty: f64, reason: &str) -> VtPyResult<Self> {
        Ok(Self(OrderIntent {
            symbol,
            delta_qty,
            reason: parse_enum(reason)?,
        }))
    }

    /// Why the intent exists (a `ReasonCode`).
    #[getter]
    fn reason<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        enum_member(py, "ReasonCode", self.0.reason.as_str())
    }

    fn to_dict(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        dict_of(py, &serde_json::to_value(&self.0).unwrap_or(Value::Null))
    }

    fn __repr__(&self) -> String {
        format!(
            "OrderIntent({})",
            compact(&serde_json::to_value(&self.0).unwrap_or(Value::Null))
        )
    }
}
plain_getters!(PyOrderIntent; symbol: String, delta_qty: f64);

/// A wanted trade that was reduced or dropped.
#[pyclass(frozen, eq, name = "Rejection", module = "vector_trading")]
#[derive(PartialEq)]
pub struct PyRejection(pub Rejection);

#[pymethods]
impl PyRejection {
    #[new]
    fn new(
        datetime: &Bound<'_, PyAny>,
        symbol: String,
        wanted_qty: f64,
        allowed_qty: f64,
        code: &str,
    ) -> VtPyResult<Self> {
        Ok(Self(Rejection {
            datetime: datetime_to_ns(datetime)?,
            symbol,
            wanted_qty,
            allowed_qty,
            code: parse_enum(code)?,
        }))
    }

    /// Decision time (timezone-aware UTC).
    #[getter]
    fn datetime<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        ns_to_datetime(py, self.0.datetime)
    }

    /// Why it was reduced (a `RejectCode`).
    #[getter]
    fn code<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        enum_member(py, "RejectCode", self.0.code.as_str())
    }

    fn to_dict(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let value = iso_fields(
            serde_json::to_value(&self.0).unwrap_or(Value::Null),
            &["datetime"],
            &[("datetime", self.0.datetime)],
        );
        dict_of(py, &value)
    }

    fn __repr__(&self) -> String {
        format!("Rejection({})", self.0.symbol)
    }
}
plain_getters!(PyRejection; symbol: String, wanted_qty: f64, allowed_qty: f64);

/// An order sent to the simulated broker.
#[pyclass(frozen, eq, name = "Order", module = "vector_trading")]
#[derive(PartialEq)]
pub struct PyOrder(pub Order);

#[pymethods]
impl PyOrder {
    #[new]
    #[pyo3(signature = (client_id, symbol, side, qty, created_at, order_type="MARKET", limit_price=None, reason="REBALANCE"))]
    #[allow(clippy::too_many_arguments)] // reason: mirrors the Order record of Spec 03
    fn new(
        client_id: String,
        symbol: String,
        side: &str,
        qty: f64,
        created_at: &Bound<'_, PyAny>,
        order_type: &str,
        limit_price: Option<f64>,
        reason: &str,
    ) -> VtPyResult<Self> {
        let order = Order {
            client_id,
            symbol,
            side: parse_enum(side)?,
            qty,
            order_type: parse_enum(order_type)?,
            limit_price,
            created_at: datetime_to_ns(created_at)?,
            reason: parse_enum(reason)?,
        };
        order.validate()?;
        Ok(Self(order))
    }

    /// Buy or sell (an `OrderSide`).
    #[getter]
    fn side<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        enum_member(py, "OrderSide", self.0.side.as_str())
    }

    /// Market or limit (an `OrderType`).
    #[getter]
    fn order_type<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        enum_member(py, "OrderType", self.0.order_type.as_str())
    }

    /// Why the order exists (a `ReasonCode`).
    #[getter]
    fn reason<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        enum_member(py, "ReasonCode", self.0.reason.as_str())
    }

    /// Creation time (timezone-aware UTC).
    #[getter]
    fn created_at<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        ns_to_datetime(py, self.0.created_at)
    }

    fn to_dict(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let value = iso_fields(
            serde_json::to_value(&self.0).unwrap_or(Value::Null),
            &["created_at"],
            &[("created_at", self.0.created_at)],
        );
        dict_of(py, &value)
    }

    fn __repr__(&self) -> String {
        format!(
            "Order({} {} {} x {})",
            self.0.client_id, self.0.side, self.0.symbol, self.0.qty
        )
    }
}
plain_getters!(PyOrder; client_id: String, symbol: String, qty: f64, limit_price: Option<f64>);

/// An executed trade.
#[pyclass(frozen, eq, name = "Fill", module = "vector_trading")]
#[derive(PartialEq)]
pub struct PyFill(pub Fill);

#[pymethods]
impl PyFill {
    #[new]
    #[pyo3(signature = (fill_id, client_id, symbol, side, qty, price, fee, timestamp, reason="REBALANCE"))]
    #[allow(clippy::too_many_arguments)] // reason: mirrors the Fill record of Spec 03
    fn new(
        fill_id: String,
        client_id: String,
        symbol: String,
        side: &str,
        qty: f64,
        price: f64,
        fee: f64,
        timestamp: &Bound<'_, PyAny>,
        reason: &str,
    ) -> VtPyResult<Self> {
        let fill = Fill {
            fill_id,
            client_id,
            symbol,
            side: parse_enum(side)?,
            qty,
            price,
            fee,
            timestamp: datetime_to_ns(timestamp)?,
            reason: parse_enum(reason)?,
        };
        fill.validate()?;
        Ok(Self(fill))
    }

    /// Buy or sell (an `OrderSide`).
    #[getter]
    fn side<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        enum_member(py, "OrderSide", self.0.side.as_str())
    }

    /// Why the underlying order existed (a `ReasonCode`).
    #[getter]
    fn reason<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        enum_member(py, "ReasonCode", self.0.reason.as_str())
    }

    /// Execution time (timezone-aware UTC).
    #[getter]
    fn timestamp<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        ns_to_datetime(py, self.0.timestamp)
    }

    fn to_dict(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let value = iso_fields(
            serde_json::to_value(&self.0).unwrap_or(Value::Null),
            &["timestamp"],
            &[("timestamp", self.0.timestamp)],
        );
        dict_of(py, &value)
    }

    fn __repr__(&self) -> String {
        format!(
            "Fill({} {} {} x {} @ {})",
            self.0.fill_id, self.0.side, self.0.symbol, self.0.qty, self.0.price
        )
    }
}
plain_getters!(PyFill; fill_id: String, client_id: String, symbol: String, qty: f64, price: f64, fee: f64);

/// One open position of an account snapshot.
#[pyclass(
    frozen,
    eq,
    skip_from_py_object,
    name = "PositionView",
    module = "vector_trading"
)]
#[derive(PartialEq, Clone)]
pub struct PyPositionView(pub PositionView);

#[pymethods]
impl PyPositionView {
    #[new]
    fn new(
        symbol: String,
        qty: f64,
        avg_price: f64,
        market_price: f64,
        market_value: f64,
        unrealized_pnl: f64,
    ) -> Self {
        Self(PositionView {
            symbol,
            qty,
            avg_price,
            market_price,
            market_value,
            unrealized_pnl,
        })
    }

    fn to_dict(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        dict_of(py, &serde_json::to_value(&self.0).unwrap_or(Value::Null))
    }

    fn __repr__(&self) -> String {
        format!("PositionView({} qty={})", self.0.symbol, self.0.qty)
    }
}
plain_getters!(PyPositionView; symbol: String, qty: f64, avg_price: f64, market_price: f64, market_value: f64, unrealized_pnl: f64);

/// The account at one bar.
#[pyclass(frozen, eq, name = "AccountSnapshot", module = "vector_trading")]
#[derive(PartialEq)]
pub struct PyAccountSnapshot(pub AccountSnapshot);

#[pymethods]
impl PyAccountSnapshot {
    #[new]
    #[pyo3(signature = (datetime, equity, cash, positions_value, realized_pnl, fees_paid, gross_exposure, net_exposure, positions=None))]
    #[allow(clippy::too_many_arguments)] // reason: mirrors the AccountSnapshot record of Spec 03
    fn new(
        datetime: &Bound<'_, PyAny>,
        equity: f64,
        cash: f64,
        positions_value: f64,
        realized_pnl: f64,
        fees_paid: f64,
        gross_exposure: f64,
        net_exposure: f64,
        positions: Option<Vec<PyRef<'_, PyPositionView>>>,
    ) -> VtPyResult<Self> {
        let positions = positions
            .unwrap_or_default()
            .iter()
            .map(|p| p.0.clone())
            .collect();
        Ok(Self(AccountSnapshot {
            datetime: datetime_to_ns(datetime)?,
            equity,
            cash,
            positions_value,
            realized_pnl,
            fees_paid,
            gross_exposure,
            net_exposure,
            positions,
        }))
    }

    /// Snapshot time (timezone-aware UTC).
    #[getter]
    fn datetime<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        ns_to_datetime(py, self.0.datetime)
    }

    /// Open positions, sorted by symbol.
    #[getter]
    fn positions<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyTuple>> {
        let items = self
            .0
            .positions
            .iter()
            .map(|p| Py::new(py, PyPositionView(p.clone())))
            .collect::<PyResult<Vec<_>>>()?;
        PyTuple::new(py, items)
    }

    fn to_dict(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let value = iso_fields(
            serde_json::to_value(&self.0).unwrap_or(Value::Null),
            &["datetime"],
            &[("datetime", self.0.datetime)],
        );
        dict_of(py, &value)
    }

    fn __repr__(&self) -> String {
        format!(
            "AccountSnapshot(equity={}, cash={})",
            self.0.equity, self.0.cash
        )
    }
}
plain_getters!(PyAccountSnapshot; equity: f64, cash: f64, positions_value: f64, realized_pnl: f64, fees_paid: f64, gross_exposure: f64, net_exposure: f64);
