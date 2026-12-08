//! `_core.load_dataset` and `_core.FileLock`: the dataset reader and the cross-process write lock
//! of `vt-io` (Spec 27, sections 11.5 and 11.6).

use std::path::PathBuf;
use std::time::Duration;

use pyo3::prelude::*;
use vt_core::error::VtError;
use vt_io::{DatasetCut, FileLock};

use crate::dataframe::PyDataFrame;
use crate::errors::{PyVt, VtPyResult};

/// A bound of the period as UTC nanoseconds. A time outside what nanoseconds hold is the nearest
/// one that fits, so that "until the year 3000" keeps every bar.
fn bound_ns(obj: &Bound<'_, PyAny>) -> VtPyResult<i64> {
    if !obj.hasattr("utcoffset")? || obj.call_method0("utcoffset")?.is_none() {
        return Err(PyVt::Vt(VtError::config(
            "start and end must be timezone-aware datetimes. Use datetime(..., tzinfo=timezone.utc).",
        )));
    }
    let module = obj.py().import("datetime")?;
    let utc = module.getattr("timezone")?.getattr("utc")?;
    let epoch = module
        .getattr("datetime")?
        .call1((1970, 1, 1, 0, 0, 0, 0, utc))?;
    let microsecond = module.getattr("timedelta")?.call1((0, 0, 1))?;
    let micros: i64 = obj
        .call_method1("__sub__", (epoch,))?
        .call_method1("__floordiv__", (microsecond,))?
        .extract()?;
    Ok(micros.saturating_mul(1_000))
}

/// A dataset file (`.parquet` or `.csv`) as a panel, with the symbols and the period cut while it
/// is read. `cache` is reserved and must be None.
#[pyfunction]
#[pyo3(signature = (path, symbols, start, end, interval, cache=None))]
pub fn load_dataset(
    py: Python<'_>,
    path: PathBuf,
    symbols: Option<Vec<String>>,
    start: Option<Bound<'_, PyAny>>,
    end: Option<Bound<'_, PyAny>>,
    interval: Option<String>,
    cache: Option<Bound<'_, PyAny>>,
) -> VtPyResult<PyDataFrame> {
    if cache.is_some() {
        return Err(PyVt::Vt(VtError::config(
            "load_dataset has no data cache yet. Pass cache=None.",
        )));
    }
    let cut = DatasetCut {
        symbols: symbols.unwrap_or_default(),
        start: start.as_ref().map(bound_ns).transpose()?,
        end: end.as_ref().map(bound_ns).transpose()?,
    };
    let panel = py.detach(move || vt_io::load_dataset(&path, &cut, interval.as_deref()))?;
    Ok(PyDataFrame(panel))
}

/// The write lock of one file, held across processes inside a `with` block. A process that dies
/// frees it.
#[pyclass(name = "FileLock", module = "vector_trading")]
pub struct PyFileLock {
    path: PathBuf,
    wait: Duration,
    held: Option<FileLock>,
}

#[pymethods]
impl PyFileLock {
    #[new]
    // the default is `vt_io::LOCK_WAIT`, written out so that Python shows the number
    #[pyo3(signature = (path, timeout_s=30.0))]
    fn new(path: PathBuf, timeout_s: f64) -> VtPyResult<Self> {
        let wait = Duration::try_from_secs_f64(timeout_s).map_err(|_| {
            PyVt::Vt(VtError::config(format!(
                "timeout_s is {timeout_s}. Pass a number of seconds, 0 or more."
            )))
        })?;
        Ok(PyFileLock {
            path,
            wait,
            held: None,
        })
    }

    /// Takes the lock, waiting up to `timeout_s`. Ctrl+C stops the wait.
    fn __enter__<'py>(slf: &Bound<'py, Self>) -> VtPyResult<Bound<'py, Self>> {
        let (path, wait) = {
            let this = slf.try_borrow().map_err(PyErr::from)?;
            if this.held.is_some() {
                return Err(PyVt::Vt(VtError::config(
                    "this FileLock is already held. Use a new FileLock for another block.",
                )));
            }
            (this.path.clone(), this.wait)
        };
        let mut interrupted: Option<PyErr> = None;
        let taken = slf.py().detach(|| {
            FileLock::acquire_while(path, wait, || {
                Python::attach(|py| py.check_signals()).map_err(|e| {
                    interrupted = Some(e);
                    VtError::internal("the wait for a file lock was interrupted")
                })
            })
        });
        if let Some(error) = interrupted {
            return Err(error.into());
        }
        let taken = taken?;
        slf.try_borrow_mut().map_err(PyErr::from)?.held = Some(taken);
        Ok(slf.clone())
    }

    /// Frees the lock.
    #[pyo3(signature = (*_exc))]
    fn __exit__(&mut self, _exc: &Bound<'_, pyo3::types::PyTuple>) {
        self.held = None;
    }
}
