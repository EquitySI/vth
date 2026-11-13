//! The Python `Series` class (Spec 04). A thin wrapper: every method calls `vt-frame` and runs
//! with the GIL released.

use pyo3::basic::CompareOp;
use pyo3::prelude::*;
use pyo3::types::{PyBool, PyDict, PyFloat, PyInt, PyList, PyString};
use vt_core::error::VtError;
use vt_frame::blocked::blocked_call;
use vt_frame::{BinOp, CastTo, CmpOp, LogicOp, Operand, Scalar, Series};

use crate::convert::{ns_to_datetime, scalar_from_py, values_to_py};
use crate::errors::{PyVt, VtPyResult};
use crate::rolling::{PyEwm, PyRolling};

/// Alpha-facing column of a panel: one value per row of its `DataFrame`.
#[pyclass(frozen, name = "Series", module = "vector_trading")]
pub struct PySeries(pub Series);

/// The right-hand side of an operator, copied out of Python so the GIL can be released.
enum Rhs {
    Series(Series),
    Scalar(Scalar),
}

impl Rhs {
    fn operand(&self) -> Operand<'_> {
        match self {
            Rhs::Series(s) => Operand::Series(s),
            Rhs::Scalar(s) => Operand::Scalar(s.clone()),
        }
    }
}

fn rhs_from(obj: &Bound<'_, PyAny>) -> Option<Rhs> {
    if let Ok(series) = obj.cast::<PySeries>() {
        return Some(Rhs::Series(series.get().0.clone()));
    }
    scalar_from_py(obj).map(Rhs::Scalar)
}

pub(crate) fn wrap(py: Python<'_>, series: Series) -> VtPyResult<Py<PyAny>> {
    Ok(Py::new(py, PySeries(series))?.into_any())
}

pub(crate) fn banned<T>(display: &str, name: &str) -> VtPyResult<T> {
    Err(blocked_call(display, name).into())
}

fn cast_target(obj: &Bound<'_, PyAny>) -> VtPyResult<CastTo> {
    let py = obj.py();
    if obj.is(py.get_type::<PyFloat>()) {
        return Ok(CastTo::Float);
    }
    if obj.is(py.get_type::<PyBool>()) {
        return Ok(CastTo::Bool);
    }
    if obj.is(py.get_type::<PyInt>()) {
        return Ok(CastTo::Int);
    }
    if obj.is(py.get_type::<PyString>()) {
        return Ok(CastTo::Str);
    }
    if let Ok(name) = obj.extract::<String>() {
        match name.to_ascii_lowercase().as_str() {
            "float" | "float64" | "f64" | "double" => return Ok(CastTo::Float),
            "int" | "int64" | "i64" => return Ok(CastTo::Int),
            "bool" | "boolean" => return Ok(CastTo::Bool),
            "str" | "string" | "utf8" => return Ok(CastTo::Str),
            _ => {}
        }
    }
    Err(VtError::type_error(
        "astype needs float, int, bool or str (or the names 'float', 'int', 'bool', 'str'). \
         Pass one of them.",
    )
    .into())
}

#[pymethods]
impl PySeries {
    // ------------------------------------------------------------------ basics

    /// Name of the Series (the column name).
    #[getter]
    fn name(&self) -> String {
        self.0.name().to_owned()
    }

    /// Data type name, for example `Float64`.
    #[getter]
    fn dtype(&self) -> String {
        self.0.dtype().to_string()
    }

    fn __len__(&self) -> usize {
        self.0.len()
    }

    fn __repr__(&self) -> String {
        format!(
            "Series(name='{}', dtype={}, len={})",
            self.0.name(),
            self.0.dtype(),
            self.0.len()
        )
    }

    fn __bool__(&self) -> VtPyResult<bool> {
        Err(PyVt::Vt(VtError::type_error(
            "the truth value of a Series is ambiguous. Combine conditions with & | ~ and use \
             .where(...) instead of `if` / `and` / `or`.",
        )))
    }

    // ------------------------------------------------------------------ operators

    fn __add__(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        self.arith(py, other, BinOp::Add, false)
    }
    fn __radd__(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        self.arith(py, other, BinOp::Add, true)
    }
    fn __sub__(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        self.arith(py, other, BinOp::Sub, false)
    }
    fn __rsub__(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        self.arith(py, other, BinOp::Sub, true)
    }
    fn __mul__(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        self.arith(py, other, BinOp::Mul, false)
    }
    fn __rmul__(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        self.arith(py, other, BinOp::Mul, true)
    }
    fn __truediv__(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        self.arith(py, other, BinOp::Div, false)
    }
    fn __rtruediv__(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        self.arith(py, other, BinOp::Div, true)
    }
    fn __floordiv__(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        self.arith(py, other, BinOp::FloorDiv, false)
    }
    fn __rfloordiv__(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        self.arith(py, other, BinOp::FloorDiv, true)
    }
    fn __mod__(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        self.arith(py, other, BinOp::Mod, false)
    }
    fn __rmod__(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        self.arith(py, other, BinOp::Mod, true)
    }
    fn __pow__(
        &self,
        py: Python<'_>,
        other: &Bound<'_, PyAny>,
        modulo: Option<&Bound<'_, PyAny>>,
    ) -> VtPyResult<Py<PyAny>> {
        if modulo.is_some_and(|m| !m.is_none()) {
            return Ok(py.NotImplemented());
        }
        self.arith(py, other, BinOp::Pow, false)
    }
    fn __rpow__(
        &self,
        py: Python<'_>,
        other: &Bound<'_, PyAny>,
        modulo: Option<&Bound<'_, PyAny>>,
    ) -> VtPyResult<Py<PyAny>> {
        if modulo.is_some_and(|m| !m.is_none()) {
            return Ok(py.NotImplemented());
        }
        self.arith(py, other, BinOp::Pow, true)
    }

    fn __neg__(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        self.unary(py, Series::neg)
    }
    fn __abs__(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        self.unary(py, Series::abs)
    }
    fn __invert__(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        self.unary(py, Series::invert)
    }
    #[pyo3(signature = (ndigits=None))]
    fn __round__(&self, py: Python<'_>, ndigits: Option<i32>) -> VtPyResult<Py<PyAny>> {
        self.round(py, ndigits.unwrap_or(0))
    }

    fn __richcmp__(
        &self,
        py: Python<'_>,
        other: &Bound<'_, PyAny>,
        op: CompareOp,
    ) -> VtPyResult<Py<PyAny>> {
        let Some(rhs) = rhs_from(other) else {
            return Ok(py.NotImplemented());
        };
        let op = match op {
            CompareOp::Eq => CmpOp::Eq,
            CompareOp::Ne => CmpOp::Ne,
            CompareOp::Lt => CmpOp::Lt,
            CompareOp::Le => CmpOp::Le,
            CompareOp::Gt => CmpOp::Gt,
            CompareOp::Ge => CmpOp::Ge,
        };
        let lhs = self.0.clone();
        let out = py.detach(move || lhs.compare(op, rhs.operand()))?;
        wrap(py, out)
    }

    fn __and__(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        self.logic(py, other, LogicOp::And)
    }
    fn __rand__(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        self.logic(py, other, LogicOp::And)
    }
    fn __or__(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        self.logic(py, other, LogicOp::Or)
    }
    fn __ror__(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        self.logic(py, other, LogicOp::Or)
    }
    fn __xor__(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        self.logic(py, other, LogicOp::Xor)
    }
    fn __rxor__(&self, py: Python<'_>, other: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        self.logic(py, other, LogicOp::Xor)
    }

    // ------------------------------------------------------------------ element-wise

    fn sign(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        self.unary(py, Series::sign)
    }
    fn sqrt(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        self.unary(py, Series::sqrt)
    }
    fn exp(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        self.unary(py, Series::exp)
    }
    fn log(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        self.unary(py, Series::log)
    }
    fn log1p(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        self.unary(py, Series::log1p)
    }
    fn isna(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        self.unary(py, Series::isna)
    }
    fn isnull(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        self.unary(py, Series::isna)
    }
    fn notna(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        self.unary(py, Series::notna)
    }
    fn notnull(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        self.unary(py, Series::notna)
    }

    #[pyo3(name = "abs")]
    fn abs_method(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        self.unary(py, Series::abs)
    }

    #[pyo3(signature = (decimals=0))]
    fn round(&self, py: Python<'_>, decimals: i32) -> VtPyResult<Py<PyAny>> {
        let s = self.0.clone();
        wrap(py, py.detach(move || s.round(decimals))?)
    }

    #[pyo3(signature = (lower=None, upper=None))]
    fn clip(
        &self,
        py: Python<'_>,
        lower: Option<f64>,
        upper: Option<f64>,
    ) -> VtPyResult<Py<PyAny>> {
        let s = self.0.clone();
        wrap(py, py.detach(move || s.clip(lower, upper))?)
    }

    fn astype(&self, py: Python<'_>, dtype: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        let to = cast_target(dtype)?;
        let s = self.0.clone();
        wrap(py, py.detach(move || s.astype(to))?)
    }

    fn fillna(&self, py: Python<'_>, value: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        let Some(scalar) = scalar_from_py(value) else {
            return Err(VtError::type_error(
                "fillna needs a constant number, bool or str. Use ffill() to fill forward.",
            )
            .into());
        };
        let s = self.0.clone();
        wrap(py, py.detach(move || s.fillna(&scalar))?)
    }

    #[pyo3(name = "where", signature = (cond, other=None))]
    fn where_(
        &self,
        py: Python<'_>,
        cond: &Bound<'_, PyAny>,
        other: Option<&Bound<'_, PyAny>>,
    ) -> VtPyResult<Py<PyAny>> {
        self.select(py, cond, other, false)
    }

    #[pyo3(signature = (cond, other=None))]
    fn mask(
        &self,
        py: Python<'_>,
        cond: &Bound<'_, PyAny>,
        other: Option<&Bound<'_, PyAny>>,
    ) -> VtPyResult<Py<PyAny>> {
        self.select(py, cond, other, true)
    }

    fn isin(&self, py: Python<'_>, values: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        let mut scalars = Vec::new();
        for item in values.try_iter().map_err(|_| {
            VtError::type_error(
                "isin needs a list of values, for example [\"BTCUSDT\", \"ETHUSDT\"].",
            )
        })? {
            let item = item?;
            scalars.push(scalar_from_py(&item).ok_or_else(|| {
                VtError::type_error("isin values must be numbers, bools or text.")
            })?);
        }
        let s = self.0.clone();
        wrap(py, py.detach(move || s.isin(&scalars))?)
    }

    // ------------------------------------------------------------------ time axis

    #[pyo3(signature = (periods=1))]
    fn shift(&self, py: Python<'_>, periods: i64) -> VtPyResult<Py<PyAny>> {
        let s = self.0.clone();
        wrap(py, py.detach(move || s.shift(periods))?)
    }

    #[pyo3(signature = (periods=1))]
    fn diff(&self, py: Python<'_>, periods: i64) -> VtPyResult<Py<PyAny>> {
        let s = self.0.clone();
        wrap(py, py.detach(move || s.diff(periods))?)
    }

    #[pyo3(signature = (periods=1))]
    fn pct_change(&self, py: Python<'_>, periods: i64) -> VtPyResult<Py<PyAny>> {
        let s = self.0.clone();
        wrap(py, py.detach(move || s.pct_change(periods))?)
    }

    #[pyo3(signature = (limit=None))]
    fn ffill(&self, py: Python<'_>, limit: Option<usize>) -> VtPyResult<Py<PyAny>> {
        let s = self.0.clone();
        wrap(py, py.detach(move || s.ffill(limit))?)
    }

    fn bfill(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        self.unary(py, Series::bfill)
    }
    fn cumsum(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        self.unary(py, Series::cumsum)
    }
    fn cumprod(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        self.unary(py, Series::cumprod)
    }
    fn cummax(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        self.unary(py, Series::cummax)
    }
    fn cummin(&self, py: Python<'_>) -> VtPyResult<Py<PyAny>> {
        self.unary(py, Series::cummin)
    }

    #[pyo3(signature = (window, min_periods=None))]
    fn rolling(&self, window: usize, min_periods: Option<usize>) -> VtPyResult<PyRolling> {
        Ok(PyRolling(self.0.rolling(window, min_periods)?))
    }

    #[pyo3(signature = (span=None, halflife=None, alpha=None, adjust=false, min_periods=None))]
    fn ewm(
        &self,
        span: Option<f64>,
        halflife: Option<f64>,
        alpha: Option<f64>,
        adjust: bool,
        min_periods: Option<usize>,
    ) -> VtPyResult<PyEwm> {
        Ok(PyEwm(self.0.ewm(
            span,
            halflife,
            alpha,
            adjust,
            min_periods,
        )?))
    }

    // ------------------------------------------------------------------ inspection

    /// A small table: `{"datetime": [...], "symbol": [...], "value": [...]}`. Not allowed while
    /// an alpha is being evaluated.
    #[pyo3(signature = (n=5))]
    fn head<'py>(&self, py: Python<'py>, n: usize) -> VtPyResult<Bound<'py, PyDict>> {
        let rows = self.0.head(n)?;
        Ok(rows_to_dict(py, &rows)?)
    }

    /// The last rows; see `head`.
    #[pyo3(signature = (n=5))]
    fn tail<'py>(&self, py: Python<'py>, n: usize) -> VtPyResult<Bound<'py, PyDict>> {
        let rows = self.0.tail(n)?;
        Ok(rows_to_dict(py, &rows)?)
    }

    /// All values as a list. Not allowed while an alpha is being evaluated.
    fn to_list<'py>(&self, py: Python<'py>) -> VtPyResult<Bound<'py, PyList>> {
        let values = self.0.to_list()?;
        Ok(values_to_py(py, &values)?)
    }

    /// Python Polars interop is an optional build feature that this build does not include.
    fn to_polars(&self) -> VtPyResult<Py<PyAny>> {
        let _ = self.0.to_polars()?;
        Err(interop_missing())
    }
}

impl PySeries {
    fn arith(
        &self,
        py: Python<'_>,
        other: &Bound<'_, PyAny>,
        op: BinOp,
        reflected: bool,
    ) -> VtPyResult<Py<PyAny>> {
        let Some(rhs) = rhs_from(other) else {
            return Ok(py.NotImplemented());
        };
        let lhs = self.0.clone();
        let out = py.detach(move || lhs.arith(op, rhs.operand(), reflected))?;
        wrap(py, out)
    }

    fn logic(
        &self,
        py: Python<'_>,
        other: &Bound<'_, PyAny>,
        op: LogicOp,
    ) -> VtPyResult<Py<PyAny>> {
        let Some(rhs) = rhs_from(other) else {
            return Ok(py.NotImplemented());
        };
        let lhs = self.0.clone();
        let out = py.detach(move || lhs.logic(op, rhs.operand()))?;
        wrap(py, out)
    }

    fn unary(
        &self,
        py: Python<'_>,
        f: fn(&Series) -> Result<Series, VtError>,
    ) -> VtPyResult<Py<PyAny>> {
        let s = self.0.clone();
        wrap(py, py.detach(move || f(&s))?)
    }

    fn select(
        &self,
        py: Python<'_>,
        cond: &Bound<'_, PyAny>,
        other: Option<&Bound<'_, PyAny>>,
        mask: bool,
    ) -> VtPyResult<Py<PyAny>> {
        let Ok(cond) = cond.cast::<PySeries>() else {
            return Err(VtError::type_error(
                "where/mask need a boolean Series as the condition, for example s.where(s > 0).",
            )
            .into());
        };
        let cond = cond.get().0.clone();
        let other = match other {
            None => None,
            Some(o) if o.is_none() => None,
            Some(o) => Some(rhs_from(o).ok_or_else(|| {
                VtError::type_error(
                    "`other` must be a number, bool, text or a Series of the same DataFrame.",
                )
            })?),
        };
        let this = self.0.clone();
        let out = py.detach(move || {
            let operand = other.as_ref().map(Rhs::operand);
            if mask {
                this.mask(&cond, operand)
            } else {
                this.where_(&cond, operand)
            }
        })?;
        wrap(py, out)
    }
}

fn rows_to_dict<'py>(py: Python<'py>, rows: &vt_frame::SeriesRows) -> PyResult<Bound<'py, PyDict>> {
    let dict = PyDict::new(py);
    let times = PyList::empty(py);
    for ns in &rows.datetimes {
        times.append(ns_to_datetime(py, *ns)?)?;
    }
    dict.set_item("datetime", times)?;
    dict.set_item("symbol", &rows.symbols)?;
    dict.set_item("value", values_to_py(py, &rows.values)?)?;
    Ok(dict)
}

pub(crate) fn interop_missing() -> PyVt {
    PyVt::Vt(VtError::config(
        "to_polars() needs the optional `interop` build feature, which this build does not \
         include. Rebuild with the cargo feature `interop` and install the `polars` extra.",
    ))
}
