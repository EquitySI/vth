//! `vector_trading._core`: the PyO3 module (the only crate with PyO3).
//!
//! It exposes the Rust `Series`, `DataFrame`, `Rolling`, `Ewm`, the configuration objects, the
//! domain types, the error classes and the guard contexts. It contains no business logic: each
//! method converts its arguments, calls `vt-core` or `vt-frame` with the GIL released, and
//! converts the result. Names follow Spec 03, section 8.

use pyo3::prelude::*;

mod backtest;
mod config;
mod convert;
mod dataframe;
mod errors;
mod rolling;
mod runtime;
mod schedule;
mod series;
mod series_blocked;
mod simulator;
mod store;
mod ta;
mod types;

/// The package version, compiled in.
#[pyfunction]
fn version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}

/// Every backtest metric with its one-line description, in output order.
#[pyfunction]
fn metrics_catalog() -> Vec<(&'static str, &'static str)> {
    vt_core::metrics::METRICS
        .iter()
        .map(|m| (m.name, m.description))
        .collect()
}

#[pymodule]
fn _core(py: Python<'_>, m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("__version__", env!("CARGO_PKG_VERSION"))?;
    errors::register(py, m)?;
    types::register(py, m)?;
    ta::register(py, m)?;
    m.add_class::<series::PySeries>()?;
    m.add_class::<rolling::PyRolling>()?;
    m.add_class::<rolling::PyEwm>()?;
    m.add_class::<dataframe::PyDataFrame>()?;
    m.add_class::<store::PyStore>()?;
    m.add_class::<simulator::PySimulator>()?;
    m.add_class::<config::PyMarketProfile>()?;
    m.add_class::<config::PyRiskConfig>()?;
    m.add_class::<config::PyBacktestConfig>()?;
    m.add_class::<backtest::PyBacktestResult>()?;
    m.add_class::<runtime::PyCancelToken>()?;
    m.add_class::<runtime::PyProgressEvent>()?;
    m.add_class::<runtime::PyTargetContext>()?;
    m.add_class::<runtime::PyAlphaEvalContext>()?;
    m.add_function(wrap_pyfunction!(version, m)?)?;
    m.add_function(wrap_pyfunction!(metrics_catalog, m)?)?;
    m.add_function(wrap_pyfunction!(backtest::simulate, m)?)?;
    m.add_function(wrap_pyfunction!(runtime::target_context, m)?)?;
    m.add_function(wrap_pyfunction!(runtime::_alpha_eval, m)?)?;
    m.add_function(wrap_pyfunction!(dataframe::_panel_from_columns, m)?)?;
    m.add_function(wrap_pyfunction!(store::panel_seconds, m)?)?;
    m.add_function(wrap_pyfunction!(schedule::schedule_next, m)?)?;
    m.add_function(wrap_pyfunction!(schedule::schedule_check, m)?)?;
    m.add_function(wrap_pyfunction!(schedule::schedule_local_to_utc, m)?)?;
    m.add_function(wrap_pyfunction!(schedule::schedule_utc_to_local, m)?)?;
    Ok(())
}
