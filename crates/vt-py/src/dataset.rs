//! `_core.load_dataset`, `_core.read_panel_file`, `_core.DataCache` and `_core.FileLock`: the
//! dataset readers, the data cache and the cross-process write lock of `vt-io` (Spec 27, sections
//! 11.5, 11.6 and 12; Spec 14, section 3).

use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;

use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};
use vt_core::error::{VtError, VtResult};
use vt_io::{CacheHost, DataCache, DatasetCut, FileLock};

use crate::backtest::profile_from;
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
/// is read. With a `cache` (a `DataCache`) it comes from there when it holds it.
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
    let cache = match &cache {
        Some(object) => {
            let held = object.cast::<PyDataCache>().map_err(|_| {
                PyVt::Vt(VtError::config(
                    "cache must be a DataCache or None. Pass the process's data cache.",
                ))
            })?;
            Some(Arc::clone(&held.get().cache))
        }
        None => None,
    };
    let cut = DatasetCut {
        symbols: symbols.unwrap_or_default(),
        start: start.as_ref().map(bound_ns).transpose()?,
        end: end.as_ref().map(bound_ns).transpose()?,
    };
    let panel = py.detach(move || match cache {
        Some(cache) => cache.load(&path, &cut, interval.as_deref()),
        None => vt_io::load_dataset(&path, &cut, interval.as_deref()),
    })?;
    Ok(PyDataFrame(panel))
}

/// A file or folder a person brings (Spec 14, section 3) as a panel and the notices of the read:
/// names matched without case and their aliases, `adj_close` left out, dates stamped at the
/// session close of `profile`, times without a zone read as UTC.
#[pyfunction]
#[pyo3(signature = (path, symbols, start, end, interval, profile=None))]
pub fn read_panel_file(
    py: Python<'_>,
    path: PathBuf,
    symbols: Option<Vec<String>>,
    start: Option<Bound<'_, PyAny>>,
    end: Option<Bound<'_, PyAny>>,
    interval: Option<String>,
    profile: Option<Bound<'_, PyAny>>,
) -> VtPyResult<(PyDataFrame, Vec<String>)> {
    let profile = profile.as_ref().map(profile_from).transpose()?;
    let cut = DatasetCut {
        symbols: symbols.unwrap_or_default(),
        start: start.as_ref().map(bound_ns).transpose()?,
        end: end.as_ref().map(bound_ns).transpose()?,
    };
    let read = py.detach(move || {
        vt_io::read::read_panel_file(&path, &cut, interval.as_deref(), profile.as_ref())
    })?;
    Ok((PyDataFrame(read.panel), read.notices))
}

/// The three Python calls the cache makes. Each runs on the thread that asked for the data.
struct Host {
    fingerprint: Py<PyAny>,
    clock: Py<PyAny>,
    too_large: Py<PyAny>,
}

impl CacheHost for Host {
    fn fingerprint(&self, file: &Path, trust_sidecar: bool) -> VtResult<String> {
        Python::attach(|py| {
            self.fingerprint
                .call1(py, (file, trust_sidecar))?
                .extract::<String>(py)
        })
        .map_err(|e| VtError::data(format!("cannot take the fingerprint of the file: {e}")))
    }

    fn now_ns(&self) -> i64 {
        Python::attach(|py| self.clock.call0(py).and_then(|v| v.extract::<i64>(py)))
            .unwrap_or_default()
    }

    fn too_large(&self, file: &Path, bytes: u64, budget: u64) {
        Python::attach(|py| {
            // a notice that fails must not fail the run it is about
            if let Err(error) = self.too_large.call1(py, (file, bytes, budget)) {
                error.write_unraisable(py, None);
            }
        });
    }
}

/// The data cache of a process (Spec 27, section 12): up to `budget_bytes` of panels, least
/// recently used first. `fingerprint(path, trust_sidecar)` gives a file's fingerprint, `clock()`
/// the time in UTC nanoseconds, and `too_large(path, bytes, budget_bytes)` is told of a panel
/// that is not kept.
#[pyclass(name = "DataCache", module = "vector_trading", frozen)]
pub struct PyDataCache {
    cache: Arc<DataCache>,
}

#[pymethods]
impl PyDataCache {
    #[new]
    fn new(
        budget_bytes: u64,
        fingerprint: Py<PyAny>,
        clock: Py<PyAny>,
        too_large: Py<PyAny>,
    ) -> Self {
        let host = Arc::new(Host {
            fingerprint,
            clock,
            too_large,
        });
        PyDataCache {
            cache: Arc::new(DataCache::new(budget_bytes, host)),
        }
    }

    /// Changes the budget and evicts at once until the entries fit it.
    fn set_budget(&self, py: Python<'_>, budget_bytes: u64) {
        py.detach(|| self.cache.set_budget(budget_bytes));
    }

    /// Drops every entry of the dataset file `path`.
    fn forget(&self, py: Python<'_>, path: PathBuf) {
        py.detach(|| self.cache.forget(&path));
    }

    /// Empties the cache.
    fn clear(&self, py: Python<'_>) {
        py.detach(|| self.cache.clear());
    }

    /// The budget, the use, the counts and the entries, the most recently used first. Times are
    /// UTC nanoseconds.
    fn status<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let status = py.detach(|| self.cache.status());
        let entries = PyList::empty(py);
        for entry in &status.entries {
            let out = PyDict::new(py);
            out.set_item("file", &entry.file)?;
            out.set_item("fingerprint", &entry.fingerprint)?;
            out.set_item("symbols", entry.symbols)?;
            out.set_item("rows", entry.rows)?;
            out.set_item("bytes", entry.bytes)?;
            out.set_item("first_ns", entry.first_ns)?;
            out.set_item("last_ns", entry.last_ns)?;
            out.set_item("hits", entry.hits)?;
            out.set_item("last_used_ns", entry.last_used_ns)?;
            entries.append(out)?;
        }
        let out = PyDict::new(py);
        out.set_item("budget_bytes", status.budget_bytes)?;
        out.set_item("used_bytes", status.used_bytes)?;
        out.set_item("hits", status.hits)?;
        out.set_item("misses", status.misses)?;
        out.set_item("evictions", status.evictions)?;
        out.set_item("too_large", status.too_large)?;
        out.set_item("load_ms", status.load_ms)?;
        out.set_item("entries", entries)?;
        Ok(out)
    }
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
