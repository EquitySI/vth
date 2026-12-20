//! The Python `DataFrame` class (Spec 04, section 7).

use polars::prelude::{Column, DataFrame as PlFrame, NamedFrom, Series as PlSeries};
use pyo3::exceptions::PyTypeError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList, PyString, PyTuple};
use vt_core::error::VtError;
use vt_core::panel::{datetime_series, day_offset_ns, format_ns, panel_problems as find_problems};
use vt_core::schema::{COL_DATETIME, COL_SYMBOL};
use vt_frame::blocked::blocked_call;
use vt_frame::causality::require_not_in_alpha;
use vt_frame::{DataFrame, Values};

use crate::backtest::profile_from;
use crate::convert::{datetime_to_ns, ns_to_datetime, values_to_py};
use crate::errors::{PyVt, VtPyResult};
use crate::series::{interop_missing, PySeries};

/// The bar panel as alpha code sees it. Created by the engine or by `load_data`; strategy
/// authors do not construct it.
#[pyclass(name = "DataFrame", module = "vector_trading")]
pub struct PyDataFrame(pub DataFrame);

fn banned<T>(display: &str, name: &str) -> VtPyResult<T> {
    Err(blocked_call(display, name).into())
}

fn optional_time(obj: Option<&Bound<'_, PyAny>>) -> VtPyResult<Option<i64>> {
    match obj {
        None => Ok(None),
        Some(o) if o.is_none() => Ok(None),
        Some(o) => Ok(Some(datetime_to_ns(o)?)),
    }
}

#[pymethods]
impl PyDataFrame {
    fn __getitem__(&self, py: Python<'_>, key: &Bound<'_, PyAny>) -> VtPyResult<Py<PyAny>> {
        if let Ok(name) = key.extract::<String>() {
            let series = self.0.column(&name)?;
            return Ok(Py::new(py, PySeries(series))?.into_any());
        }
        if key.cast::<PySeries>().is_ok() {
            return banned("df[bool_series]", "__getitem__(bool)");
        }
        Err(PyVt::Py(PyTypeError::new_err(
            "df[...] needs a column name such as df['close']. Select one column at a time.",
        )))
    }

    fn __setitem__(&mut self, name: &str, value: &Bound<'_, PyAny>) -> VtPyResult<()> {
        let Ok(series) = value.cast::<PySeries>() else {
            return Err(VtError::type_error(
                "df[name] = value needs a Series built from this DataFrame. Compute the value \
                 with Series operations first.",
            )
            .into());
        };
        let series = series.get().0.clone();
        self.0.set_column(name, &series)?;
        Ok(())
    }

    fn __contains__(&self, name: &str) -> bool {
        self.0.columns().iter().any(|c| c == name)
    }

    fn __len__(&self) -> usize {
        self.0.n_rows()
    }

    fn __repr__(&self) -> String {
        format!(
            "DataFrame(rows={}, symbols={}, interval='{}')",
            self.0.n_rows(),
            self.0.symbols().len(),
            self.0.interval()
        )
    }

    /// Column names.
    #[getter]
    fn columns(&self) -> Vec<String> {
        self.0.columns()
    }

    /// Column name to data type name.
    #[getter]
    fn dtypes<'py>(&self, py: Python<'py>) -> VtPyResult<Bound<'py, PyDict>> {
        let dict = PyDict::new(py);
        for (name, dtype) in self.0.dtypes()? {
            dict.set_item(name, dtype.to_string())?;
        }
        Ok(dict)
    }

    /// `(rows, columns)`.
    #[getter]
    fn shape(&self) -> (usize, usize) {
        self.0.shape()
    }

    /// Sorted list of symbols.
    #[getter]
    fn symbols(&self) -> Vec<String> {
        self.0.symbols().to_vec()
    }

    /// Bar interval, for example `"60m"`.
    #[getter]
    fn interval(&self) -> String {
        self.0.interval().to_owned()
    }

    /// First datetime (timezone-aware UTC).
    #[getter]
    fn start<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
        self.0.start().map(|ns| ns_to_datetime(py, ns)).transpose()
    }

    /// Last datetime (timezone-aware UTC).
    #[getter]
    fn end<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
        self.0.end().map(|ns| ns_to_datetime(py, ns)).transpose()
    }

    /// The first rows as a dict of column lists. Not allowed while an alpha is being evaluated.
    #[pyo3(signature = (n=5))]
    fn head<'py>(&self, py: Python<'py>, n: usize) -> VtPyResult<Bound<'py, PyDict>> {
        let frame = self.0.head(n)?;
        Ok(frame_to_dict(py, &frame)?)
    }

    /// The last rows as a dict of column lists. Not allowed while an alpha is being evaluated.
    #[pyo3(signature = (n=5))]
    fn tail<'py>(&self, py: Python<'py>, n: usize) -> VtPyResult<Bound<'py, PyDict>> {
        let frame = self.0.tail(n)?;
        Ok(frame_to_dict(py, &frame)?)
    }

    /// Python Polars interop is an optional build feature that this build does not include.
    fn to_polars(&self) -> VtPyResult<Py<PyAny>> {
        let _ = self.0.to_polars()?;
        Err(interop_missing())
    }

    /// New `DataFrame` with `start <= datetime <= end`. Not allowed while an alpha is being
    /// evaluated.
    #[pyo3(signature = (start=None, end=None))]
    fn slice_time(
        &self,
        py: Python<'_>,
        start: Option<&Bound<'_, PyAny>>,
        end: Option<&Bound<'_, PyAny>>,
    ) -> VtPyResult<PyDataFrame> {
        let (start, end) = (optional_time(start)?, optional_time(end)?);
        let frame = self.0.clone();
        Ok(PyDataFrame(
            py.detach(move || frame.slice_time(start, end))?,
        ))
    }

    /// New `DataFrame` with the last `n` datetimes.
    fn last_n_bars(&self, py: Python<'_>, n: usize) -> VtPyResult<PyDataFrame> {
        let frame = self.0.clone();
        Ok(PyDataFrame(py.detach(move || frame.last_n_bars(n))?))
    }

    /// Nanoseconds from the UTC day to the trading day `ta.session_start` uses (`0`: the UTC
    /// day). Internal.
    #[getter]
    fn _day_offset_ns(&self) -> i64 {
        self.0.day_offset_ns()
    }

    /// The same panel, as a new `DataFrame`, whose trading day starts `day_offset_ns` after the
    /// UTC day (`_profile_day_offset_ns` gives it for a profile); every panel cut from it keeps
    /// it. Internal: the services set it from a run's profile. Not allowed while an alpha is
    /// being evaluated; an offset of a whole day or more is a `ConfigError`.
    fn _with_day_offset(&self, day_offset_ns: i64) -> VtPyResult<PyDataFrame> {
        require_not_in_alpha("df._with_day_offset()")?;
        Ok(PyDataFrame(self.0.clone().with_day_offset(day_offset_ns)?))
    }

    // ------------------------------------------------------------------ blocked

    fn __iter__(&self) -> VtPyResult<Py<PyAny>> {
        banned("iter(df)", "__iter__")
    }
    #[pyo3(signature = (*_args, **_kwargs))]
    fn __array__(
        &self,
        _args: &Bound<'_, PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("np.asarray(df)", "__array__")
    }
    #[pyo3(signature = (*_args, **_kwargs))]
    fn apply(
        &self,
        _args: &Bound<'_, PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("df.apply", "apply")
    }
    #[pyo3(signature = (*_args, **_kwargs))]
    fn iterrows(
        &self,
        _args: &Bound<'_, PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("df.iterrows", "iterrows")
    }
    #[pyo3(signature = (*_args, **_kwargs))]
    fn itertuples(
        &self,
        _args: &Bound<'_, PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("df.itertuples", "itertuples")
    }
    #[pyo3(signature = (*_args, **_kwargs))]
    fn filter(
        &self,
        _args: &Bound<'_, PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("df.filter", "filter")
    }
    #[pyo3(signature = (*_args, **_kwargs))]
    fn query(
        &self,
        _args: &Bound<'_, PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("df.query", "query")
    }
    #[pyo3(signature = (*_args, **_kwargs))]
    fn groupby(
        &self,
        _args: &Bound<'_, PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("df.groupby", "groupby")
    }
    #[pyo3(signature = (*_args, **_kwargs))]
    fn sort_values(
        &self,
        _args: &Bound<'_, PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("df.sort_values", "sort_values")
    }
    #[pyo3(signature = (*_args, **_kwargs))]
    fn sort(
        &self,
        _args: &Bound<'_, PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("df.sort", "sort")
    }
    #[pyo3(signature = (*_args, **_kwargs))]
    fn merge(
        &self,
        _args: &Bound<'_, PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("df.merge", "merge")
    }
    #[pyo3(name = "join", signature = (*_args, **_kwargs))]
    fn join_(
        &self,
        _args: &Bound<'_, PyTuple>,
        _kwargs: Option<&Bound<'_, PyDict>>,
    ) -> VtPyResult<Py<PyAny>> {
        banned("df.join", "join")
    }
    #[getter]
    fn iloc(&self) -> VtPyResult<Py<PyAny>> {
        banned("df.iloc", "iloc")
    }
    #[getter]
    fn loc(&self) -> VtPyResult<Py<PyAny>> {
        banned("df.loc", "loc")
    }
}

pub(crate) fn frame_to_dict<'py>(py: Python<'py>, frame: &PlFrame) -> PyResult<Bound<'py, PyDict>> {
    let dict = PyDict::new(py);
    for column in frame.columns() {
        let values = Values::from_polars(column.as_materialized_series()).map_err(PyVt::Vt)?;
        dict.set_item(column.name().as_str(), values_to_py(py, &values)?)?;
    }
    Ok(dict)
}

/// A plain table from a dict of column lists (no panel rules): `datetime` holds timezone-aware
/// datetimes, ISO strings or UTC nanoseconds, `symbol` (and any other text column listed in
/// `text`) holds text, every other column holds numbers (None for null).
pub(crate) fn frame_from_columns(
    columns: &Bound<'_, PyDict>,
    text: &[&str],
) -> VtPyResult<PlFrame> {
    let mut built: Vec<Column> = Vec::new();
    let mut height = 0usize;
    for (key, value) in columns.iter() {
        let name: String = key.extract()?;
        let items: Vec<Bound<'_, PyAny>> = value.try_iter()?.collect::<PyResult<_>>()?;
        height = items.len();
        let series: PlSeries = if name == COL_DATETIME {
            let mut ns = Vec::with_capacity(items.len());
            for item in &items {
                ns.push(datetime_to_ns(item)?);
            }
            datetime_series(&name, ns)?
        } else if name == COL_SYMBOL || text.contains(&name.as_str()) {
            let symbols: Vec<String> =
                items.iter().map(|i| i.extract()).collect::<PyResult<_>>()?;
            PlSeries::new(name.as_str().into(), symbols)
        } else {
            let numbers: Vec<Option<f64>> = items
                .iter()
                .map(|i| {
                    if i.is_none() {
                        Ok(None)
                    } else {
                        i.extract::<f64>().map(Some)
                    }
                })
                .collect::<PyResult<_>>()?;
            PlSeries::new(name.as_str().into(), numbers)
        };
        built.push(series.into());
    }
    PlFrame::new(height, built).map_err(|e| {
        VtError::data(format!(
            "cannot build the table: {e}. Pass columns of equal length."
        ))
        .into()
    })
}

/// Builds a validated, sorted panel from a dict of column lists. This is an internal helper for
/// tests and for the data layer until `load_data` exists; it is not part of the public API.
///
/// `datetime` may hold timezone-aware datetimes, ISO strings or UTC nanoseconds; `symbol` holds
/// text; every other column holds numbers (None for null).
#[pyfunction]
#[pyo3(signature = (columns, interval=None))]
pub fn _panel_from_columns(
    py: Python<'_>,
    columns: &Bound<'_, PyDict>,
    interval: Option<&str>,
) -> VtPyResult<PyDataFrame> {
    let frame = frame_from_columns(columns, &[])?;
    let interval = interval.map(str::to_owned);
    let df = py.detach(move || DataFrame::normalize(&frame, interval.as_deref()))?;
    Ok(PyDataFrame(df))
}

/// Nanoseconds from the UTC day to the trading day of `profile` (a `MarketProfile` or a dict of
/// its fields), for `DataFrame._with_day_offset`: the rule is `vt_core::panel::day_offset_ns`.
/// Internal.
#[pyfunction]
pub fn _profile_day_offset_ns(profile: &Bound<'_, PyAny>) -> VtPyResult<i64> {
    Ok(day_offset_ns(&profile_from(profile)?)?)
}

/// The `datetime` column of a panel as UTC nanoseconds, row by row. Internal: the look-ahead
/// check copies a panel to its evaluation process with it, to the nanosecond (`to_list` gives
/// microseconds).
#[pyfunction]
pub fn _datetime_ns(df: PyRef<'_, PyDataFrame>) -> VtPyResult<Vec<Option<i64>>> {
    match df.0.column(COL_DATETIME)?.values()? {
        Values::Datetime(ns) => Ok(ns),
        other => Err(VtError::data(format!(
            "column 'datetime' has type {}, not a datetime.",
            other.dtype()
        ))
        .into()),
    }
}

/// A table for [`panel_problems`] that keeps cells of the wrong type: a column whose non-null
/// cells are all text stays text (the Rust rules decide which cells parse); otherwise
/// `datetime` holds UTC nanoseconds or datetimes and every other column holds numbers.
fn lenient_frame(columns: &Bound<'_, PyDict>) -> VtPyResult<PlFrame> {
    let mut built: Vec<Column> = Vec::new();
    let mut height = 0usize;
    for (key, value) in columns.iter() {
        let name: String = key.extract()?;
        let items: Vec<Bound<'_, PyAny>> = value.try_iter()?.collect::<PyResult<_>>()?;
        height = items.len();
        let text = items
            .iter()
            .all(|i| i.is_none() || i.is_instance_of::<PyString>());
        let series: PlSeries = if text {
            let values: Vec<Option<String>> = items
                .iter()
                .map(|i| {
                    if i.is_none() {
                        Ok(None)
                    } else {
                        i.extract().map(Some)
                    }
                })
                .collect::<PyResult<_>>()?;
            PlSeries::new(name.as_str().into(), values)
        } else if name == COL_DATETIME {
            let mut ns: Vec<Option<i64>> = Vec::with_capacity(items.len());
            for item in &items {
                ns.push(if item.is_none() {
                    None
                } else {
                    Some(datetime_to_ns(item)?)
                });
            }
            PlSeries::new(name.as_str().into(), ns)
        } else {
            let numbers: Vec<Option<f64>> = items
                .iter()
                .map(|i| {
                    if i.is_none() {
                        Ok(None)
                    } else {
                        i.extract::<f64>().map(Some)
                    }
                })
                .collect::<PyResult<_>>()?;
            PlSeries::new(name.as_str().into(), numbers)
        };
        built.push(series.into());
    }
    PlFrame::new(height, built).map_err(|e| {
        VtError::data(format!(
            "cannot build the table: {e}. Pass columns of equal length."
        ))
        .into()
    })
}

/// Every problem of a raw panel by the rules of Spec 14, section 4, errors and warnings, as
/// dicts `{rule, severity, symbol, datetime, message}` (`datetime` is ISO UTC text or None).
///
/// `columns` holds column lists as `_panel_from_columns` takes them, except that a column of
/// text is kept as text so that a cell of the wrong type is reported, not raised. The calendar
/// rules run only with a `profile` (a `MarketProfile` or a dict of its fields).
#[pyfunction]
#[pyo3(signature = (columns, profile=None))]
pub fn panel_problems<'py>(
    py: Python<'py>,
    columns: &Bound<'py, PyDict>,
    profile: Option<&Bound<'py, PyAny>>,
) -> VtPyResult<Bound<'py, PyList>> {
    let frame = lenient_frame(columns)?;
    let profile = profile.map(profile_from).transpose()?;
    let problems = py.detach(move || find_problems(&frame, profile.as_ref()))?;
    let out = PyList::empty(py);
    for problem in problems {
        let item = PyDict::new(py);
        item.set_item("rule", problem.rule)?;
        item.set_item("severity", problem.severity.as_str())?;
        item.set_item("symbol", problem.symbol)?;
        item.set_item("datetime", problem.datetime.map(format_ns))?;
        item.set_item("message", problem.message)?;
        out.append(item)?;
    }
    Ok(out)
}
