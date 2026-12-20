//! `vector_trading._core`: the PyO3 module (the only crate with PyO3).
//!
//! It exposes the Rust `Series`, `DataFrame`, `Rolling`, `Ewm`, the configuration objects, the
//! domain types, the error classes and the guard contexts. It contains no business logic: each
//! method converts its arguments, calls `vt-core` or `vt-frame` with the GIL released, and
//! converts the result. Names follow Spec 03, section 8.

use pyo3::prelude::*;

mod backtest;
mod blend;
mod book;
mod calendar;
mod config;
mod convert;
mod dataframe;
mod dataset;
mod errors;
mod metrics;
mod panel_bytes;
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

/// The metrics an objective ranks smallest first, in output order (Spec 12 section 4).
#[pyfunction]
fn metrics_lower_is_better() -> Vec<&'static str> {
    vt_core::metrics::METRICS
        .iter()
        .filter(|m| m.lower_is_better)
        .map(|m| m.name)
        .collect()
}

/// Test hook: panics on purpose, so the tests prove that a Rust panic ends a command as
/// `INTERNAL` with exit code 2 (Spec 25 section 9). Hidden: not in `__all__` or the stubs, and no
/// code of the package calls it.
#[pyfunction]
#[expect(clippy::panic, reason = "the hook exists to inject a panic")]
fn _test_panic() {
    panic!("a panic injected by the test hook");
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
    m.add_class::<dataset::PyFileLock>()?;
    m.add_class::<dataset::PyDataCache>()?;
    m.add_function(wrap_pyfunction!(dataset::load_dataset, m)?)?;
    m.add_function(wrap_pyfunction!(dataset::read_panel_file, m)?)?;
    m.add_class::<simulator::PySimulator>()?;
    m.add_class::<config::PyMarketProfile>()?;
    m.add_class::<calendar::PyTradingCalendar>()?;
    m.add_class::<config::PyRiskConfig>()?;
    m.add_class::<config::PyBacktestConfig>()?;
    m.add_class::<backtest::PyBacktestResult>()?;
    m.add_class::<book::PyBookResult>()?;
    m.add_class::<runtime::PyCancelToken>()?;
    m.add_class::<runtime::PyProgressEvent>()?;
    m.add_class::<runtime::PyTargetContext>()?;
    m.add_class::<runtime::PyAlphaEvalContext>()?;
    m.add_function(wrap_pyfunction!(version, m)?)?;
    m.add_function(wrap_pyfunction!(metrics_catalog, m)?)?;
    m.add_function(wrap_pyfunction!(metrics_lower_is_better, m)?)?;
    m.add_function(wrap_pyfunction!(metrics::daily_returns, m)?)?;
    m.add_function(wrap_pyfunction!(backtest::simulate, m)?)?;
    m.add_function(wrap_pyfunction!(book::simulate_book, m)?)?;
    m.add_function(wrap_pyfunction!(book::check_book, m)?)?;
    m.add_function(wrap_pyfunction!(blend::blend_weights, m)?)?;
    m.add_function(wrap_pyfunction!(runtime::target_context, m)?)?;
    m.add_function(wrap_pyfunction!(runtime::_alpha_eval, m)?)?;
    m.add_function(wrap_pyfunction!(dataframe::_panel_from_columns, m)?)?;
    m.add_function(wrap_pyfunction!(dataframe::_datetime_ns, m)?)?;
    m.add_function(wrap_pyfunction!(dataframe::_profile_day_offset_ns, m)?)?;
    m.add_function(wrap_pyfunction!(panel_bytes::_panel_to_bytes, m)?)?;
    m.add_function(wrap_pyfunction!(panel_bytes::_panel_from_bytes, m)?)?;
    m.add_function(wrap_pyfunction!(dataframe::panel_problems, m)?)?;
    m.add_function(wrap_pyfunction!(store::panel_seconds, m)?)?;
    m.add_function(wrap_pyfunction!(schedule::schedule_next, m)?)?;
    m.add_function(wrap_pyfunction!(schedule::schedule_check, m)?)?;
    m.add_function(wrap_pyfunction!(schedule::schedule_local_to_utc, m)?)?;
    m.add_function(wrap_pyfunction!(schedule::schedule_utc_to_local, m)?)?;
    // `setattr`, not `add`: the hook and the class PyO3 raises a panic as (which the CLI runner
    // catches by its exact type) stay out of `__all__`.
    m.setattr("_test_panic", wrap_pyfunction!(_test_panic, m)?)?;
    m.setattr(
        "_PanicException",
        py.get_type::<pyo3::panic::PanicException>(),
    )?;
    Ok(())
}
