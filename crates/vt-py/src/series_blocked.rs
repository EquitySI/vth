//! Blocked members of the Python `Series` class (Spec 04, section 8). Every one raises
//! `BannedMethodError` with the advice from `vt-frame`; they exist so that the error says what to
//! do instead of "no attribute".

use pyo3::prelude::*;
use pyo3::types::PyDict;

use crate::errors::VtPyResult;
use crate::series::{banned, PySeries};

#[pymethods]
impl PySeries {
    fn __iter__(&self) -> VtPyResult<Py<PyAny>> {
        banned("iter(s)", "__iter__")
    }
    #[pyo3(signature = (*_args, **_kwargs))]
    fn __array__(
        &self,
        _args: &Bound<'_, pyo3::types::PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("np.asarray(s)", "__array__")
    }
    fn __getitem__(&self, _key: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        banned("s[...]", "iloc")
    }
    #[pyo3(signature = (*_args, **_kwargs))]
    fn apply(
        &self,
        _args: &Bound<'_, pyo3::types::PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("s.apply", "apply")
    }
    #[pyo3(name = "map", signature = (*_args, **_kwargs))]
    fn map_(
        &self,
        _args: &Bound<'_, pyo3::types::PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("s.map", "map")
    }
    #[pyo3(signature = (*_args, **_kwargs))]
    fn sum(
        &self,
        _args: &Bound<'_, pyo3::types::PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("s.sum()", "sum")
    }
    #[pyo3(signature = (*_args, **_kwargs))]
    fn mean(
        &self,
        _args: &Bound<'_, pyo3::types::PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("s.mean()", "mean")
    }
    #[pyo3(signature = (*_args, **_kwargs))]
    fn std(
        &self,
        _args: &Bound<'_, pyo3::types::PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("s.std()", "std")
    }
    #[pyo3(signature = (*_args, **_kwargs))]
    fn var(
        &self,
        _args: &Bound<'_, pyo3::types::PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("s.var()", "var")
    }
    #[pyo3(name = "min", signature = (*_args, **_kwargs))]
    fn min_(
        &self,
        _args: &Bound<'_, pyo3::types::PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("s.min()", "min")
    }
    #[pyo3(name = "max", signature = (*_args, **_kwargs))]
    fn max_(
        &self,
        _args: &Bound<'_, pyo3::types::PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("s.max()", "max")
    }
    #[pyo3(signature = (*_args, **_kwargs))]
    fn median(
        &self,
        _args: &Bound<'_, pyo3::types::PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("s.median()", "median")
    }
    #[pyo3(signature = (*_args, **_kwargs))]
    fn quantile(
        &self,
        _args: &Bound<'_, pyo3::types::PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("s.quantile()", "quantile")
    }
    #[getter]
    fn iloc(&self) -> VtPyResult<Py<PyAny>> {
        banned("s.iloc", "iloc")
    }
    #[getter]
    fn loc(&self) -> VtPyResult<Py<PyAny>> {
        banned("s.loc", "loc")
    }
}
