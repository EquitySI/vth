//! Python exception classes created in Rust (Spec 03, section 9; Spec 25, section 9).
//!
//! The classes are importable as `vector_trading.errors`. Every Rust [`VtError`] becomes the class
//! of its [`ErrorKind`], with `.details` (a dict) and, for profile errors, `.problems`. A `Type`
//! error becomes Python's builtin `TypeError`. An `Internal` error is `InternalError`, which sits
//! **outside** the `VectorTradingError` tree.

use pyo3::create_exception;
use pyo3::exceptions::{PyException, PyTypeError};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList, PyModule, PyTuple};
use vt_core::error::{ErrorKind, VtError};

create_exception!(vector_trading.errors, VectorTradingError, PyException);
create_exception!(vector_trading.errors, ConfigError, VectorTradingError);
create_exception!(vector_trading.errors, ProfileValidationError, ConfigError);
create_exception!(vector_trading.errors, DataError, VectorTradingError);
create_exception!(vector_trading.errors, AlphaError, VectorTradingError);
create_exception!(vector_trading.errors, AlphaNotFoundError, AlphaError);
create_exception!(vector_trading.errors, DuplicateAlphaError, AlphaError);
create_exception!(vector_trading.errors, AlphaImportError, AlphaError);
create_exception!(vector_trading.errors, AlphaOutputError, AlphaError);
create_exception!(vector_trading.errors, BannedMethodError, AlphaError);
create_exception!(
    vector_trading.errors,
    LookaheadBiasError,
    VectorTradingError
);
create_exception!(vector_trading.errors, StoreError, VectorTradingError);
create_exception!(vector_trading.errors, CancelledError, VectorTradingError);
create_exception!(vector_trading.errors, PaperError, VectorTradingError);
create_exception!(vector_trading.errors, InternalError, PyException);

/// Error type of the binding: a library error, or a Python error that passes through.
pub enum PyVt {
    /// An error of the Rust core.
    Vt(VtError),
    /// An error already raised on the Python side.
    Py(PyErr),
}

impl From<VtError> for PyVt {
    fn from(err: VtError) -> Self {
        PyVt::Vt(err)
    }
}

impl From<PyErr> for PyVt {
    fn from(err: PyErr) -> Self {
        PyVt::Py(err)
    }
}

impl From<PyVt> for PyErr {
    fn from(err: PyVt) -> PyErr {
        match err {
            PyVt::Py(e) => e,
            PyVt::Vt(e) => Python::attach(|py| to_py_err(py, &e)),
        }
    }
}

/// Result type of binding functions.
pub type VtPyResult<T> = Result<T, PyVt>;

/// Converts a library error into its Python exception, with `.details` and `.problems`.
pub fn to_py_err(py: Python<'_>, err: &VtError) -> PyErr {
    let message = err.message.clone();
    let py_err = match err.kind {
        ErrorKind::Config => ConfigError::new_err(message),
        ErrorKind::ProfileValidation => ProfileValidationError::new_err(message),
        ErrorKind::Data => DataError::new_err(message),
        ErrorKind::Alpha => AlphaError::new_err(message),
        ErrorKind::AlphaNotFound => AlphaNotFoundError::new_err(message),
        ErrorKind::AlphaDuplicate => DuplicateAlphaError::new_err(message),
        ErrorKind::AlphaImport => AlphaImportError::new_err(message),
        ErrorKind::AlphaOutput => AlphaOutputError::new_err(message),
        ErrorKind::BannedMethod => BannedMethodError::new_err(message),
        ErrorKind::Lookahead => LookaheadBiasError::new_err(message),
        ErrorKind::Store => StoreError::new_err(message),
        ErrorKind::Cancelled => CancelledError::new_err(message),
        ErrorKind::Paper => PaperError::new_err(message),
        ErrorKind::Internal => InternalError::new_err(message),
        ErrorKind::Type => return PyTypeError::new_err(message),
    };
    // Attributes are best effort: the exception is already the right class.
    let _ = attach_attributes(py, &py_err, err);
    py_err
}

fn attach_attributes(py: Python<'_>, py_err: &PyErr, err: &VtError) -> PyResult<()> {
    let value = py_err.value(py);
    let details = PyDict::new(py);
    for (key, text) in &err.details {
        details.set_item(key, text)?;
    }
    value.setattr("details", details)?;
    let problems = PyList::empty(py);
    for (field, text) in &err.problems {
        problems.append(PyTuple::new(py, [field, text])?)?;
    }
    value.setattr("problems", problems)?;
    value.setattr("code", err.kind.code())?;
    Ok(())
}

/// Builds the `errors` module and registers it so that `vector_trading.errors` imports. The
/// classes are also set on `_core` itself, which the type stubs describe.
pub fn register(py: Python<'_>, parent: &Bound<'_, PyModule>) -> PyResult<()> {
    let module = PyModule::new(py, "errors")?;
    module.add("VectorTradingError", py.get_type::<VectorTradingError>())?;
    module.add("ConfigError", py.get_type::<ConfigError>())?;
    module.add(
        "ProfileValidationError",
        py.get_type::<ProfileValidationError>(),
    )?;
    module.add("DataError", py.get_type::<DataError>())?;
    module.add("AlphaError", py.get_type::<AlphaError>())?;
    module.add("AlphaNotFoundError", py.get_type::<AlphaNotFoundError>())?;
    module.add("DuplicateAlphaError", py.get_type::<DuplicateAlphaError>())?;
    module.add("AlphaImportError", py.get_type::<AlphaImportError>())?;
    module.add("AlphaOutputError", py.get_type::<AlphaOutputError>())?;
    module.add("BannedMethodError", py.get_type::<BannedMethodError>())?;
    module.add("LookaheadBiasError", py.get_type::<LookaheadBiasError>())?;
    module.add("StoreError", py.get_type::<StoreError>())?;
    module.add("CancelledError", py.get_type::<CancelledError>())?;
    module.add("PaperError", py.get_type::<PaperError>())?;
    module.add("InternalError", py.get_type::<InternalError>())?;
    for (name, class) in module.dict().iter() {
        if name.extract::<String>().is_ok_and(|n| n.ends_with("Error")) {
            parent.add(name.extract::<String>()?, class)?;
        }
    }
    parent.add_submodule(&module)?;
    let modules = py.import("sys")?.getattr("modules")?;
    modules.set_item("vector_trading._core.errors", &module)?;
    Ok(())
}
