//! `simulate()` and `BacktestResult`: the Python face of the backtest ledger.
//!
//! `simulate(data, weights, profile, ...)` takes the panel and one weight per row (a `Series`
//! made from `data`) and returns a read-only result. It evaluates no alpha and runs no pre-check:
//! the caller that ran the look-ahead pre-check passes `check_bars`, and the result records it.
//! Table attributes are dictionaries of column lists; datetime columns hold timezone-aware UTC
//! `datetime` objects. `to_parquet` hands the files to `vt-io`, the only crate that writes them.

use std::collections::BTreeMap;
use std::path::PathBuf;

use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};
use serde_json::Value;
use vt_core::error::VtError;
use vt_core::panel::parse_iso_utc;
use vt_core::profile::MarketProfile;
use vt_core::risk::config::RiskConfig;
use vt_core::rules::{instruments_from_frame, InstrumentRules, Instruments};
use vt_core::schema::{COL_DATETIME, COL_PRICE_TIME};
use vt_core::sim::config::BacktestConfig;
use vt_core::sim::ledger::{run_backtest, BacktestInput};
use vt_core::sim::result::{BacktestResult, Columns};

use crate::config::{PyBacktestConfig, PyMarketProfile, PyRiskConfig};
use crate::convert::{json_to_py, ns_to_datetime, py_to_json};
use crate::dataframe::PyDataFrame;
use crate::errors::{PyVt, VtPyResult};
use crate::runtime::PyCancelToken;
use crate::series::PySeries;

/// The result of one backtest. Read-only.
#[pyclass(frozen, name = "BacktestResult", module = "vector_trading")]
pub struct PyBacktestResult(pub BacktestResult);

/// Columns as `{column: [values]}` in table order; datetime columns become `datetime` objects.
fn columns_to_py<'py>(py: Python<'py>, columns: Option<Columns>) -> PyResult<Bound<'py, PyAny>> {
    let Some(columns) = columns else {
        return Ok(py.None().into_bound(py));
    };
    let out = PyDict::new(py);
    for (name, values) in columns {
        let is_time = name == COL_DATETIME || name == COL_PRICE_TIME;
        match (is_time, &values) {
            (true, Value::Array(items)) => out.set_item(name, times_to_py(py, items)?)?,
            _ => out.set_item(name, json_to_py(py, &values)?)?,
        }
    }
    Ok(out.into_any())
}

/// A column of ISO texts as `datetime` objects; a value that is not an ISO UTC text is `None`.
/// A text equal to the one before it gets that row's `datetime` again instead of being parsed
/// and built anew: the positions and rejections tables repeat each bar time once per symbol.
fn times_to_py<'py>(py: Python<'py>, items: &[Value]) -> PyResult<Bound<'py, PyList>> {
    let list = PyList::empty(py);
    let mut last: Option<(&str, Bound<'py, PyAny>)> = None;
    for item in items {
        let text = item.as_str();
        if let (Some(text), Some((last_text, last_value))) = (text, &last) {
            if text == *last_text {
                list.append(last_value)?;
                continue;
            }
        }
        match text.and_then(|t| parse_iso_utc(t).map(|ns| (t, ns))) {
            Some((text, ns)) => {
                let value = ns_to_datetime(py, ns)?;
                list.append(&value)?;
                last = Some((text, value));
            }
            None => list.append(py.None())?,
        }
    }
    Ok(list)
}

#[pymethods]
impl PyBacktestResult {
    /// Metrics by key; a metric that cannot be computed is `None`.
    #[getter]
    fn metrics<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        let out = PyDict::new(py);
        for (key, value) in self.0.metrics.iter() {
            out.set_item(key, value)?;
        }
        Ok(out.into_any())
    }

    /// Run facts: rule and rejection counts, bars, symbols, interval, fill moment.
    #[getter]
    fn diagnostics<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        json_to_py(py, &self.0.diagnostics_dict())
    }

    /// Stops and breaker triggers (empty until the loop integrates them).
    #[getter]
    fn events<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        json_to_py(py, &Value::Array(self.0.events.clone()))
    }

    /// Equity table: `datetime, cash, positions_value, equity, drawdown, gross_exposure,
    /// net_exposure`, one row per bar time.
    #[getter]
    fn equity<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        columns_to_py(py, Some(self.0.equity_columns()))
    }

    /// Trades table, one row per fill; `pnl` is `None` for opening fills.
    #[getter]
    fn trades<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        columns_to_py(py, Some(self.0.trades_columns()))
    }

    /// Positions frame, or `None` when `record_positions` was off.
    #[getter]
    fn positions<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        columns_to_py(py, self.0.positions_columns())
    }

    /// Run weights frame (Spec 03, section 4.1): `datetime, symbol, quantity, market_value,
    /// weight`, one row per bar and held symbol after the bar's fills; `None` when not recorded.
    #[getter]
    fn weights<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        columns_to_py(py, self.0.weights_columns())
    }

    /// Every reduced or dropped trade.
    #[getter]
    fn rejections<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        columns_to_py(py, Some(self.0.rejections_columns()))
    }

    /// The backtest settings that were used.
    #[getter]
    fn config(&self) -> PyBacktestConfig {
        PyBacktestConfig(self.0.config.clone())
    }

    /// The risk settings that were used.
    #[getter]
    fn risk(&self) -> PyRiskConfig {
        PyRiskConfig(self.0.risk.clone())
    }

    /// The market profile that was used.
    #[getter]
    fn profile(&self) -> PyMarketProfile {
        PyMarketProfile(self.0.profile.clone())
    }

    /// Name of the alpha that produced the weights, or `None` when `simulate` was not told.
    #[getter]
    fn alpha_name(&self) -> Option<String> {
        self.0.alpha_name.clone()
    }

    /// The alpha parameters used (empty when `simulate` was not told).
    #[getter]
    fn params<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        json_to_py(py, &self.0.params)
    }

    /// Fingerprint of the input data, or `None` when `simulate` was not told.
    #[getter]
    fn data_fingerprint(&self) -> Option<String> {
        self.0.data_fingerprint.clone()
    }

    /// Version of the engine that ran the backtest.
    #[getter]
    fn engine_version(&self) -> String {
        self.0.engine_version.clone()
    }

    /// Writes `equity.parquet`, `trades.parquet`, `positions.parquet` (when the positions frame
    /// was recorded) and `result.json` directly in `directory`, creating it when missing. Each
    /// file replaces an older one of the same name atomically; other files are left alone. The
    /// GIL is released while writing.
    fn to_parquet(&self, py: Python<'_>, directory: PathBuf) -> VtPyResult<()> {
        py.detach(|| vt_io::write_backtest_result(&directory, &self.0))?;
        Ok(())
    }

    /// Text report: period, equity, metrics and the assumptions.
    fn summary(&self) -> String {
        self.0.summary()
    }

    /// The assumptions the numbers rest on, one sentence per item.
    fn assumptions(&self) -> Vec<String> {
        self.0.assumptions()
    }

    /// JSON-safe dictionary of the whole result (datetimes as ISO strings).
    fn to_dict<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        json_to_py(py, &self.0.to_dict())
    }

    fn __repr__(&self) -> String {
        format!(
            "BacktestResult(bars={}, trades={}, total_return={:?})",
            self.0.diagnostics.bars,
            self.0.trades.len(),
            self.0.metrics.get("total_return")
        )
    }
}

pub(crate) fn profile_from(obj: &Bound<'_, PyAny>) -> VtPyResult<MarketProfile> {
    if let Ok(p) = obj.cast::<PyMarketProfile>() {
        return Ok(p.get().0.clone());
    }
    if obj.cast::<PyDict>().is_ok() {
        return Ok(MarketProfile::from_dict(&py_to_json(obj)?)?);
    }
    Err(PyVt::Vt(VtError::type_error(
        "profile must be a MarketProfile or a dict of its fields. Build one with \
         MarketProfile(...).",
    )))
}

pub(crate) fn config_from(obj: Option<&Bound<'_, PyAny>>) -> VtPyResult<BacktestConfig> {
    match obj {
        None => Ok(BacktestConfig::default()),
        Some(o) if o.is_none() => Ok(BacktestConfig::default()),
        Some(o) => {
            if let Ok(c) = o.cast::<PyBacktestConfig>() {
                return Ok(c.get().0.clone());
            }
            if o.cast::<PyDict>().is_ok() {
                return Ok(BacktestConfig::from_dict(&py_to_json(o)?)?);
            }
            Err(PyVt::Vt(VtError::type_error(
                "config must be a BacktestConfig or a dict of its fields.",
            )))
        }
    }
}

pub(crate) fn risk_from(obj: Option<&Bound<'_, PyAny>>) -> VtPyResult<RiskConfig> {
    match obj {
        None => Ok(RiskConfig::default()),
        Some(o) if o.is_none() => Ok(RiskConfig::default()),
        Some(o) => {
            if let Ok(r) = o.cast::<PyRiskConfig>() {
                return Ok(r.get().0.clone());
            }
            if o.cast::<PyDict>().is_ok() {
                return Ok(RiskConfig::from_dict(&py_to_json(o)?)?);
            }
            Err(PyVt::Vt(VtError::type_error(
                "risk must be a RiskConfig or a dict of its fields.",
            )))
        }
    }
}

/// `{symbol: {"lot_size": .., "min_qty": .., "min_notional": ..}}` to the instruments table.
pub(crate) fn instruments_from_dict(obj: &Bound<'_, PyAny>) -> VtPyResult<Instruments> {
    let Value::Object(rows) = py_to_json(obj)? else {
        return Err(PyVt::Vt(VtError::type_error(
            "instruments must be a dict of {symbol: {lot_size, min_qty, min_notional}}.",
        )));
    };
    let mut table = Instruments::new();
    for (symbol, row) in rows {
        let field = |name: &str| row.get(name).and_then(Value::as_f64);
        table.insert(
            symbol,
            InstrumentRules {
                lot_size: field("lot_size"),
                min_qty: field("min_qty"),
                min_notional: field("min_notional"),
            },
        );
    }
    Ok(table)
}

/// Runs the backtest ledger on a panel and one weight per row.
///
/// `weights` must be a `Series` created from `data` (null and NaN count as 0, an infinite value
/// raises `AlphaOutputError`). `profile` is a `MarketProfile` or a dict; `config` and `risk`
/// default to their defaults; `instruments` is a dict of per-symbol size overrides and defaults
/// to the instruments table attached to `data`; `sectors` maps symbols to sectors for
/// `max_sector_weight`. `check_bars` is the number of bars of a look-ahead pre-check the caller
/// ran and passed; the result then reports `checked` and says so in its assumptions.
/// `alpha_name`, `params` and `data_fingerprint` are recorded on the result as given, for
/// reproducibility. The GIL is released while the ledger runs.
#[pyfunction]
#[allow(
    clippy::too_many_arguments,
    reason = "the Python signature of simulate lists every optional input"
)]
#[pyo3(signature = (data, weights, profile, config=None, risk=None, instruments=None, cancel=None, sectors=None, check_bars=None, alpha_name=None, params=None, data_fingerprint=None))]
pub fn simulate(
    data: &Bound<'_, PyDataFrame>,
    weights: &PySeries,
    profile: &Bound<'_, PyAny>,
    config: Option<&Bound<'_, PyAny>>,
    risk: Option<&Bound<'_, PyAny>>,
    instruments: Option<&Bound<'_, PyAny>>,
    cancel: Option<&PyCancelToken>,
    sectors: Option<BTreeMap<String, String>>,
    check_bars: Option<u32>,
    alpha_name: Option<String>,
    params: Option<&Bound<'_, PyDict>>,
    data_fingerprint: Option<String>,
) -> VtPyResult<PyBacktestResult> {
    if check_bars == Some(0) {
        return Err(PyVt::Vt(VtError::config(
            "check_bars must be at least 1: the number of bars the pre-check tested.",
        )));
    }
    let py = data.py();
    let data_ref = data.borrow();
    let data = &data_ref.0;
    if !data.parent().same_as(weights.0.parent()) {
        return Err(PyVt::Vt(VtError::alpha_output(
            "weights must be a Series created from data (same rows, same order). Build it with \
             operations on data's columns.",
        )));
    }
    let params = match params {
        Some(dict) => py_to_json(dict.as_any())?,
        None => Value::Object(serde_json::Map::new()),
    };
    let weight_values = weights.0.f64_values()?;
    let profile = profile_from(profile)?;
    let config = config_from(config)?;
    let risk = risk_from(risk)?;
    let table = match instruments {
        Some(obj) if !obj.is_none() => instruments_from_dict(obj)?,
        _ => match data.instruments() {
            Some(frame) => instruments_from_frame(frame)?,
            None => Instruments::new(),
        },
    };
    let frame = data.polars().clone();
    let sectors = sectors.unwrap_or_default();
    let token = cancel.map(|c| c.0.clone());
    let mut result = py.detach(move || {
        run_backtest(
            &BacktestInput {
                panel: &frame,
                weights: &weight_values,
                profile: &profile,
                config: &config,
                risk: &risk,
                instruments: &table,
                sectors: &sectors,
            },
            token.as_ref(),
        )
    })?;
    if let Some(bars) = check_bars {
        result.diagnostics.checked = true;
        result.diagnostics.check_bars = bars;
    }
    result.alpha_name = alpha_name;
    result.params = params;
    result.data_fingerprint = data_fingerprint;
    Ok(PyBacktestResult(result))
}
