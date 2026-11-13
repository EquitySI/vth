//! Runtime helpers exposed to Python: `CancelToken`, `ProgressEvent`, and the two guard contexts
//! (`target_context()` and the internal alpha-evaluation context used by the alpha host).

use pyo3::prelude::*;
use pyo3::types::PyTuple;
use vt_core::progress::{CancelToken, ProgressEvent};
use vt_frame::causality::{AlphaEvalGuard, TargetGuard};

use crate::errors::VtPyResult;

/// Cooperative cancellation flag shared with Rust code; thread-safe.
#[pyclass(name = "CancelToken", module = "vector_trading")]
pub struct PyCancelToken(pub CancelToken);

#[pymethods]
impl PyCancelToken {
    #[new]
    fn new() -> Self {
        PyCancelToken(CancelToken::new())
    }

    /// Requests cancellation.
    fn cancel(&self) {
        self.0.cancel();
    }

    /// True once cancelled.
    #[getter]
    fn cancelled(&self) -> bool {
        self.0.cancelled()
    }

    /// Raises `CancelledError` if cancelled.
    fn check(&self) -> VtPyResult<()> {
        Ok(self.0.check()?)
    }

    /// Sleeps up to `seconds` with the GIL released; returns `True` at once if cancelled.
    fn wait(&self, py: Python<'_>, seconds: f64) -> bool {
        let token = self.0.clone();
        py.detach(move || token.wait(seconds))
    }

    fn __repr__(&self) -> String {
        format!(
            "CancelToken(cancelled={})",
            if self.0.cancelled() { "True" } else { "False" }
        )
    }
}

/// One progress report of a long operation.
#[pyclass(
    frozen,
    skip_from_py_object,
    name = "ProgressEvent",
    module = "vector_trading",
    get_all
)]
#[derive(Clone, PartialEq)]
pub struct PyProgressEvent {
    /// Stage name.
    pub stage: String,
    /// Units completed in this stage.
    pub done: f64,
    /// Units expected in this stage, or `None`.
    pub total: Option<f64>,
    /// Overall completion, 0.0 to 100.0.
    pub percent: f64,
    /// What is being worked on.
    pub label: Option<String>,
    /// Free text.
    pub message: Option<String>,
}

#[pymethods]
impl PyProgressEvent {
    #[new]
    #[pyo3(signature = (stage, done, total=None, percent=0.0, label=None, message=None))]
    fn new(
        stage: String,
        done: f64,
        total: Option<f64>,
        percent: f64,
        label: Option<String>,
        message: Option<String>,
    ) -> Self {
        let event = ProgressEvent::new(stage, done, total, percent);
        PyProgressEvent {
            stage: event.stage,
            done: event.done,
            total: event.total,
            percent: event.percent,
            label,
            message,
        }
    }

    fn __repr__(&self) -> String {
        format!(
            "ProgressEvent(stage='{}', done={}, total={:?}, percent={})",
            self.stage, self.done, self.total, self.percent
        )
    }

    fn __eq__(&self, other: &Self) -> bool {
        self == other
    }
}

/// Context manager returned by `target_context()`: forward-looking operations are allowed inside
/// it. Raises `LookaheadBiasError` when entered during alpha evaluation. Bound to one thread.
#[pyclass(unsendable, name = "TargetContext", module = "vector_trading")]
pub struct PyTargetContext {
    guard: Option<TargetGuard>,
}

#[pymethods]
impl PyTargetContext {
    fn __enter__(mut slf: PyRefMut<'_, Self>) -> VtPyResult<PyRefMut<'_, Self>> {
        slf.guard = Some(TargetGuard::enter()?);
        Ok(slf)
    }

    #[pyo3(signature = (*_args))]
    fn __exit__(&mut self, _args: &Bound<'_, PyTuple>) -> bool {
        self.guard = None;
        false
    }
}

/// Internal context manager the alpha host (and tests) use to mark "an alpha is evaluating".
#[pyclass(unsendable, name = "AlphaEvalContext", module = "vector_trading")]
pub struct PyAlphaEvalContext {
    guard: Option<AlphaEvalGuard>,
}

#[pymethods]
impl PyAlphaEvalContext {
    fn __enter__(mut slf: PyRefMut<'_, Self>) -> PyRefMut<'_, Self> {
        slf.guard = Some(AlphaEvalGuard::enter());
        slf
    }

    #[pyo3(signature = (*_args))]
    fn __exit__(&mut self, _args: &Bound<'_, PyTuple>) -> bool {
        self.guard = None;
        false
    }
}

/// `with target_context():` allows `shift(-k)`, `bfill()` and forward operators.
#[pyfunction]
pub fn target_context() -> PyTargetContext {
    PyTargetContext { guard: None }
}

/// Internal: the context the alpha host sets around each alpha call.
#[pyfunction]
pub fn _alpha_eval() -> PyAlphaEvalContext {
    PyAlphaEvalContext { guard: None }
}
