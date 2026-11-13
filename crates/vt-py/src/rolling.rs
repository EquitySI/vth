//! The Python `Rolling` and `Ewm` classes (Spec 04, section 6.3). Created by `Series.rolling`
//! and `Series.ewm`; not constructed directly.

use pyo3::prelude::*;
use vt_core::error::VtError;
use vt_frame::{Ewm, Rolling, Series};

use crate::errors::VtPyResult;
use crate::series::wrap;

/// A rolling window per symbol.
#[pyclass(frozen, name = "Rolling", module = "vector_trading")]
pub struct PyRolling(pub Rolling);

/// An exponentially weighted window per symbol.
#[pyclass(frozen, name = "Ewm", module = "vector_trading")]
pub struct PyEwm(pub Ewm);

fn run_rolling(
    py: Python<'_>,
    window: &Rolling,
    f: impl FnOnce(&Rolling) -> Result<Series, VtError> + Send,
) -> VtPyResult<Py<PyAny>> {
    let window = window.clone();
    wrap(py, py.detach(move || f(&window))?)
}

#[pymethods]
impl PyRolling {
    fn __repr__(&self) -> String {
        format!(
            "Rolling(window={}, min_periods={})",
            self.0.window(),
            self.0.min_periods()
        )
    }
    /// Mean of the window.
    fn mean(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        run_rolling(py, &self.0, Rolling::mean)
    }
    /// Sum of the window.
    fn sum(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        run_rolling(py, &self.0, Rolling::sum)
    }
    /// Standard deviation with `ddof` degrees of freedom.
    #[pyo3(signature = (ddof=1))]
    fn std(&self, py: Python<'_>, ddof: usize) -> VtPyResult<Py<PyAny>> {
        run_rolling(py, &self.0, move |r| r.std(ddof))
    }
    /// Variance with `ddof` degrees of freedom.
    #[pyo3(signature = (ddof=1))]
    fn var(&self, py: Python<'_>, ddof: usize) -> VtPyResult<Py<PyAny>> {
        run_rolling(py, &self.0, move |r| r.var(ddof))
    }
    /// Smallest value of the window.
    #[pyo3(name = "min")]
    fn min_(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        run_rolling(py, &self.0, Rolling::min)
    }
    /// Largest value of the window.
    #[pyo3(name = "max")]
    fn max_(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        run_rolling(py, &self.0, Rolling::max)
    }
    /// Median of the window.
    fn median(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        run_rolling(py, &self.0, Rolling::median)
    }
    /// Quantile `q` in `[0, 1]` of the window.
    fn quantile(&self, py: Python<'_>, q: f64) -> VtPyResult<Py<PyAny>> {
        run_rolling(py, &self.0, move |r| r.quantile(q))
    }
    /// Sample skewness of the window.
    fn skew(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        run_rolling(py, &self.0, Rolling::skew)
    }
    /// Excess kurtosis of the window.
    fn kurt(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        run_rolling(py, &self.0, Rolling::kurt)
    }
    /// Rank of the newest value inside its window.
    #[pyo3(signature = (pct=true))]
    fn rank(&self, py: Python<'_>, pct: bool) -> VtPyResult<Py<PyAny>> {
        run_rolling(py, &self.0, move |r| r.rank(pct))
    }
    /// `(x - mean) / std` of the newest value against its window.
    #[pyo3(signature = (ddof=1))]
    fn zscore(&self, py: Python<'_>, ddof: usize) -> VtPyResult<Py<PyAny>> {
        run_rolling(py, &self.0, move |r| r.zscore(ddof))
    }
    /// Number of non-null values in the window.
    fn count(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        run_rolling(py, &self.0, Rolling::count)
    }
}

#[pymethods]
impl PyEwm {
    fn __repr__(&self) -> String {
        format!("Ewm(alpha={})", self.0.alpha())
    }
    /// Exponentially weighted mean.
    fn mean(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        let e = self.0.clone();
        wrap(py, py.detach(move || e.mean())?)
    }
    /// Exponentially weighted standard deviation.
    fn std(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        let e = self.0.clone();
        wrap(py, py.detach(move || e.std())?)
    }
    /// Exponentially weighted variance.
    fn var(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        let e = self.0.clone();
        wrap(py, py.detach(move || e.var())?)
    }
}
