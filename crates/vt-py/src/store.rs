//! The Python `Store` class: the OHLCV store of `vt-io` (Spec 27, section 6a).
//!
//! Python hands bars in as dict-of-lists columns (the download job's buffer) and gets panels back
//! as the Rust `DataFrame` (whose columns are `Series`). A raw multi-source table, which cannot
//! satisfy the panel contract (the spot and the perpetual of one symbol share a name; 1m and 1d
//! coexist), comes back as a dict of columns, like the columns of a backtest result.

use std::collections::BTreeMap;
use std::sync::Arc;

use polars::prelude::{DataFrame as PlFrame, SortMultipleOptions};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};
use vt_core::error::VtError;
use vt_frame::DataFrame;
use vt_io::{BarMeta, Filter, Op, PanelSelection, Selection, Store, Value};

use crate::convert::{datetime_to_ns, ns_to_datetime};
use crate::dataframe::{frame_from_columns, frame_to_dict, PyDataFrame};
use crate::errors::VtPyResult;

/// The store on disk (one time-major Parquet dataset per bar size, `1m` and `1d`).
#[pyclass(name = "Store", module = "vector_trading")]
pub struct PyStore(Arc<Store>);

fn strings(dict: &Bound<'_, PyDict>, key: &str) -> VtPyResult<Vec<String>> {
    let Some(value) = dict.get_item(key)? else {
        return Ok(Vec::new());
    };
    if value.is_none() {
        return Ok(Vec::new());
    }
    if let Ok(one) = value.extract::<String>() {
        return Ok(vec![one]);
    }
    Ok(value.extract::<Vec<String>>()?)
}

fn optional_text(dict: &Bound<'_, PyDict>, key: &str) -> VtPyResult<Option<String>> {
    match dict.get_item(key)? {
        Some(v) if !v.is_none() => Ok(Some(v.extract::<String>()?).filter(|s| !s.is_empty())),
        _ => Ok(None),
    }
}

fn optional_time(dict: &Bound<'_, PyDict>, key: &str) -> VtPyResult<Option<i64>> {
    match dict.get_item(key)? {
        Some(v) if !v.is_none() => {
            if v.extract::<String>().is_ok_and(|s| s.is_empty()) {
                return Ok(None);
            }
            Ok(Some(datetime_to_ns(&v)?))
        }
        _ => Ok(None),
    }
}

fn value(item: &Bound<'_, PyAny>) -> VtPyResult<Value> {
    if item.is_none() {
        return Ok(Value::Null);
    }
    if let Ok(list) = item.cast::<PyList>() {
        return Ok(Value::List(
            list.iter().map(|i| value(&i)).collect::<VtPyResult<_>>()?,
        ));
    }
    if let Ok(n) = item.extract::<f64>() {
        return Ok(Value::Num(n));
    }
    Ok(Value::Text(item.extract::<String>()?))
}

fn selection(dict: &Bound<'_, PyDict>) -> VtPyResult<Selection> {
    let mut filters = Vec::new();
    if let Some(list) = dict.get_item("filters")? {
        if !list.is_none() {
            for item in list.try_iter()? {
                let item = item?;
                let spec = item.cast::<PyDict>().map_err(|_| {
                    VtError::config("each filter must be a dict {column, op, value}.")
                })?;
                let column: String = spec
                    .get_item("column")?
                    .ok_or_else(|| VtError::config("a filter needs a 'column'."))?
                    .extract()?;
                let op: String = spec
                    .get_item("op")?
                    .ok_or_else(|| VtError::config("a filter needs an 'op'."))?
                    .extract()?;
                let v = match spec.get_item("value")? {
                    Some(v) => value(&v)?,
                    None => Value::Null,
                };
                filters.push(Filter {
                    column,
                    op: Op::parse(&op)?,
                    value: v,
                });
            }
        }
    }
    Ok(Selection {
        symbols: strings(dict, "symbols")?,
        instruments: strings(dict, "instruments")?,
        markets: strings(dict, "markets")?,
        sources: strings(dict, "sources")?,
        interval: optional_text(dict, "interval")?,
        start: optional_time(dict, "start")?,
        end: optional_time(dict, "end")?,
        filters,
    })
}

#[pymethods]
impl PyStore {
    /// A store rooted at `root` (usually `<data dir>/store`).
    #[new]
    fn new(root: &str) -> Self {
        PyStore(Arc::new(Store::open(root)))
    }

    /// The store folder.
    #[getter]
    fn root(&self) -> String {
        self.0.root().display().to_string()
    }

    /// Upserts bars (`datetime`, `symbol`, `open`..`volume` as lists) into the dataset of their
    /// bar size. Returns the number of rows that were new or changed.
    #[pyo3(signature = (columns, source, market, interval, suffix="", scale=None))]
    #[allow(clippy::too_many_arguments)] // the Python signature of the call
    fn ingest(
        &self,
        py: Python<'_>,
        columns: &Bound<'_, PyDict>,
        source: &str,
        market: &str,
        interval: &str,
        suffix: &str,
        scale: Option<f64>,
    ) -> VtPyResult<usize> {
        let frame = frame_from_columns(columns, &[])?;
        let meta = BarMeta {
            source: source.to_owned(),
            market: market.to_owned(),
            interval: interval.to_owned(),
            suffix: suffix.to_owned(),
            scale,
        };
        let store = Arc::clone(&self.0);
        Ok(py.detach(move || store.ingest(&frame, &meta))?)
    }

    /// Deletes the bars a selection matches and returns how many.
    fn remove(&self, py: Python<'_>, selection_: &Bound<'_, PyDict>) -> VtPyResult<usize> {
        let sel = selection(selection_)?;
        let store = Arc::clone(&self.0);
        Ok(py.detach(move || store.remove(&sel))?)
    }

    /// Changes whenever any file of the store changes.
    fn stamp(&self, py: Python<'_>) -> VtPyResult<String> {
        let store = Arc::clone(&self.0);
        Ok(py.detach(move || store.stamp())?)
    }

    /// The bars a selection matches as a dict of columns, sorted and paged, with the total before
    /// paging: `(columns, total)`.
    #[pyo3(signature = (selection_, sort=None, descending=false, offset=0, limit=None, columns=None))]
    #[allow(clippy::too_many_arguments)] // the Python signature of the call
    fn select<'py>(
        &self,
        py: Python<'py>,
        selection_: &Bound<'py, PyDict>,
        sort: Option<String>,
        descending: bool,
        offset: usize,
        limit: Option<usize>,
        columns: Option<Vec<String>>,
    ) -> VtPyResult<(Bound<'py, PyDict>, usize)> {
        let sel = selection(selection_)?;
        let store = Arc::clone(&self.0);
        let (frame, total): (PlFrame, usize) = py.detach(move || -> Result<_, VtError> {
            let all = store.select(&sel)?;
            let total = all.height();
            let by: Vec<String> = match sort {
                Some(c) => vec![c],
                None => ["instrument", "interval", "datetime"]
                    .map(str::to_owned)
                    .to_vec(),
            };
            let sorted = all
                .sort(
                    by,
                    SortMultipleOptions::default()
                        .with_order_descending(descending)
                        .with_maintain_order(true),
                )
                .map_err(|e| VtError::data(format!("cannot sort: {e}. Check the column name.")))?;
            let paged = match limit {
                Some(n) => sorted.slice(offset as i64, n),
                None => sorted.slice(offset as i64, total),
            };
            let paged = match columns {
                Some(names) => paged.select(names).map_err(|e| {
                    VtError::data(format!(
                        "cannot select the columns: {e}. Check their names."
                    ))
                })?,
                None => paged,
            };
            Ok((paged, total))
        })?;
        Ok((frame_to_dict(py, &frame)?, total))
    }

    /// One row per series (source, market, instrument, symbol, bar size) as a dict of columns:
    /// `rows`, `first`, `last`, `last_close` and `scale`.
    fn catalog<'py>(&self, py: Python<'py>) -> VtPyResult<Bound<'py, PyDict>> {
        let store = Arc::clone(&self.0);
        let frame = py.detach(move || store.catalog())?;
        Ok(frame_to_dict(py, &frame)?)
    }

    /// A selection as a panel: `(DataFrame, summary)`. Picking several instruments of one dataset
    /// merges them into one frame; other bar sizes are resampled (finer) or stamped on `align_to`
    /// (coarser). `summary` has one dict per instrument. `closes` maps `(source, market)` to the
    /// `(time zone, "HH:MM")` at which a resampled daily bar of that market ends.
    #[pyo3(signature = (selection_, closes=None))]
    fn panel<'py>(
        &self,
        py: Python<'py>,
        selection_: &Bound<'py, PyDict>,
        closes: Option<BTreeMap<(String, String), (String, String)>>,
    ) -> VtPyResult<(PyDataFrame, Bound<'py, PyList>)> {
        let mut read_at: BTreeMap<String, String> = BTreeMap::new();
        if let Some(map) = selection_.get_item("read_at")? {
            if !map.is_none() {
                read_at = map.extract()?;
            }
        }
        let request = PanelSelection {
            closes: closes.unwrap_or_default(),
            select: selection(selection_)?,
            interval: optional_text(selection_, "interval")?,
            read_at,
            align_to: optional_text(selection_, "align_to")?,
            tolerance_hours: match selection_.get_item("tolerance_hours")? {
                Some(v) if !v.is_none() => Some(v.extract::<f64>()?),
                _ => None,
            },
        };
        let store = Arc::clone(&self.0);
        let panel = py.detach(move || store.panel(&request))?;
        let interval = panel.interval.clone();
        let frame = panel.frame.clone();
        let df = py.detach(move || DataFrame::normalize(&frame, Some(&interval)))?;
        let summary = PyList::empty(py);
        for i in &panel.instruments {
            let row = PyDict::new(py);
            row.set_item("instrument", &i.instrument)?;
            row.set_item("source", &i.source)?;
            row.set_item("market", &i.market)?;
            row.set_item("read_at", &i.read_at)?;
            row.set_item("rows", i.rows)?;
            row.set_item("first", ns_to_datetime(py, i.first)?)?;
            row.set_item("last", ns_to_datetime(py, i.last)?)?;
            row.set_item("panel_rows", i.panel_rows)?;
            row.set_item("clock", i.clock)?;
            row.set_item("resampled", i.resampled)?;
            row.set_item("stamped", i.stamped)?;
            summary.append(row)?;
        }
        Ok((PyDataFrame(df), summary))
    }
}

/// The bar size names of the services layer, for `_core.panel_seconds`.
#[pyfunction]
pub fn panel_seconds(interval: &str) -> VtPyResult<i64> {
    Ok(vt_io::interval_seconds(interval)?)
}
