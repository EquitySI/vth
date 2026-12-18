//! `_core.daily_returns`: the daily series the return metrics read (`vt-core::metrics`). It
//! converts the arguments and the result; the day bucketing and the returns are in `vt-core`.

use pyo3::prelude::*;
use vt_core::error::VtError;
use vt_core::metrics;

use crate::errors::VtPyResult;

/// `(date, equity, return)` of each trading date of an equity curve, in the profile time zone
/// `timezone` (UTC when unknown): the last equity of the date and its simple return, the first
/// against `initial_cash`. `datetimes` are bar times in UTC nanoseconds, in time order, one per
/// value of `equity`. The date is `YYYY-MM-DD` text.
#[pyfunction]
#[pyo3(signature = (initial_cash, timezone, datetimes, equity))]
pub fn daily_returns(
    py: Python<'_>,
    initial_cash: f64,
    timezone: &str,
    datetimes: Vec<i64>,
    equity: Vec<f64>,
) -> VtPyResult<Vec<(String, f64, f64)>> {
    if datetimes.len() != equity.len() {
        return Err(VtError::config(format!(
            "daily_returns needs one equity per datetime, got {} datetimes and {} values.",
            datetimes.len(),
            equity.len()
        ))
        .into());
    }
    let zone = timezone.to_owned();
    let rows = py.detach(move || {
        let bars: Vec<(i64, f64)> = datetimes.into_iter().zip(equity).collect();
        metrics::daily_returns(initial_cash, &zone, &bars)
    });
    Ok(rows
        .into_iter()
        .map(|row| (row.date.format("%Y-%m-%d").to_string(), row.equity, row.ret))
        .collect())
}
