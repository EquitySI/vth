//! `simulate_book()`, `check_book()` and `BookResult`: the Python face of books (Spec 10,
//! section 13).
//!
//! A book is a mapping (the book file without its legs) and a list of leg mappings, each with its
//! profile, its panel, its weights (an alpha leg) or its hedge rule (a hedge leg). The binding
//! converts them, runs `vt-core` with the GIL released and wraps the result. Every rule of a book
//! is the core's: a problem of a mapping is returned as `(field, message)` like the core's own.

use std::collections::BTreeMap;

use polars::prelude::DataFrame;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};
use serde_json::{Map, Value};
use vt_core::book::{
    check_book as core_check, run_book, BookConfig, BookResult, HedgeRule, LegInput,
};
use vt_core::error::{Problem, VtError};
use vt_core::panel::parse_iso_utc;
use vt_core::profile::MarketProfile;
use vt_core::risk::config::RiskConfig;
use vt_core::rules::{instruments_from_frame, Instruments};
use vt_core::schema::COL_DATETIME;
use vt_core::sim::result::Columns;

use crate::backtest::{instruments_from_dict, profile_from, risk_from, PyBacktestResult};
use crate::convert::{json_to_py, ns_to_datetime, py_to_json};
use crate::dataframe::PyDataFrame;
use crate::errors::{PyVt, VtPyResult};
use crate::runtime::PyCancelToken;
use crate::series::PySeries;

/// The keys of a leg mapping.
const LEG_KEYS: [&str; 13] = [
    "id",
    "profile",
    "data",
    "weights",
    "hedge",
    "weight",
    "risk",
    "instruments",
    "alpha_name",
    "params",
    "data_fingerprint",
    "dataset",
    "sectors",
];

/// A leg converted from its mapping: everything owned, so the run needs no Python object.
struct LegSpec {
    id: String,
    profile: MarketProfile,
    panel: DataFrame,
    weights: Option<Vec<Option<f64>>>,
    hedge: Option<HedgeRule>,
    weight: f64,
    risk: RiskConfig,
    instruments: Instruments,
    sectors: BTreeMap<String, String>,
    dataset: Option<String>,
    alpha_name: Option<String>,
    params: Option<Value>,
    data_fingerprint: Option<String>,
}

impl LegSpec {
    fn input(&self) -> LegInput<'_> {
        LegInput {
            id: self.id.clone(),
            profile: &self.profile,
            panel: &self.panel,
            weights: self.weights.as_deref(),
            hedge: self.hedge.clone(),
            weight: self.weight,
            risk: &self.risk,
            instruments: &self.instruments,
            sectors: &self.sectors,
            dataset: self.dataset.as_deref(),
            alpha_name: self.alpha_name.as_deref(),
            params: self.params.as_ref(),
            data_fingerprint: self.data_fingerprint.as_deref(),
        }
    }
}

/// The book mapping as JSON. A `datetime.date` (or `datetime`) `start` and `end` become their
/// `YYYY-MM-DD` text, which is what the book file spells.
fn book_json(obj: &Bound<'_, PyAny>) -> VtPyResult<Value> {
    let Ok(dict) = obj.cast::<PyDict>() else {
        return Err(PyVt::Vt(VtError::type_error(
            "book must be a dict of the book's fields (Spec 10, section 13.2).",
        )));
    };
    let mut map = Map::new();
    for (key, value) in dict.iter() {
        let key: String = key.extract()?;
        let json = if (key == "start" || key == "end") && value.hasattr("isoformat")? {
            let day = if value.hasattr("date")? {
                value.call_method0("date")?
            } else {
                value
            };
            Value::String(day.call_method0("isoformat")?.extract()?)
        } else {
            py_to_json(&value)?
        };
        map.insert(key, json);
    }
    Ok(Value::Object(map))
}

fn prefixed(prefix: &str, problems: Vec<Problem>) -> Vec<Problem> {
    problems
        .into_iter()
        .map(|(field, message)| {
            if field.is_empty() {
                (prefix.to_owned(), message)
            } else {
                (format!("{prefix}.{field}"), message)
            }
        })
        .collect()
}

/// A core error of a leg field as problems under `prefix`; a Python error passes through.
fn fold<T>(
    prefix: &str,
    result: VtPyResult<T>,
    problems: &mut Vec<Problem>,
) -> VtPyResult<Option<T>> {
    match result {
        Ok(value) => Ok(Some(value)),
        Err(PyVt::Vt(err)) => {
            if err.problems.is_empty() {
                problems.push((prefix.to_owned(), err.message));
            } else {
                problems.extend(prefixed(prefix, err.problems));
            }
            Ok(None)
        }
        Err(other) => Err(other),
    }
}

fn text(item: Option<Bound<'_, PyAny>>) -> PyResult<Option<String>> {
    item.filter(|v| !v.is_none())
        .map(|v| v.extract())
        .transpose()
}

/// Converts the mapping of the leg at `index`; what is wrong with it goes to `problems`.
fn parse_leg(
    index: usize,
    obj: &Bound<'_, PyAny>,
    problems: &mut Vec<Problem>,
) -> VtPyResult<Option<LegSpec>> {
    let at = |key: &str| format!("legs[{index}].{key}");
    let Ok(dict) = obj.cast::<PyDict>() else {
        problems.push((
            format!("legs[{index}]"),
            "must be a dict of the leg's fields.".to_owned(),
        ));
        return Ok(None);
    };
    let before = problems.len();
    for key in dict.keys() {
        let name: String = key.extract()?;
        if !LEG_KEYS.contains(&name.as_str()) {
            problems.push((
                at(&name),
                format!(
                    "is not a leg field. The fields are {}.",
                    LEG_KEYS.join(", ")
                ),
            ));
        }
    }
    let get = |key: &str| -> PyResult<Option<Bound<'_, PyAny>>> {
        Ok(dict.get_item(key)?.filter(|v| !v.is_none()))
    };
    let mut missing = |key: &str| problems.push((at(key), "is required.".to_owned()));
    let id =
        text(get("id")?).map_err(|_| PyVt::Vt(VtError::type_error("a leg id must be text.")))?;
    let weight: Option<f64> = get("weight")?.map(|v| v.extract()).transpose()?;
    if id.is_none() {
        missing("id");
    }
    if weight.is_none() {
        missing("weight");
    }
    let profile = match get("profile")? {
        Some(obj) => fold(&at("profile"), profile_from(&obj), problems)?,
        None => {
            problems.push((at("profile"), "is required.".to_owned()));
            None
        }
    };
    let data = get("data")?;
    let frame_obj = data.as_ref().and_then(|d| d.cast::<PyDataFrame>().ok());
    if frame_obj.is_none() {
        problems.push((at("data"), "must be a DataFrame.".to_owned()));
    }
    let hedge = match get("hedge")? {
        Some(obj) => {
            let value = py_to_json(&obj)?;
            match HedgeRule::from_dict(&value) {
                Ok(rule) => Some(rule),
                Err(found) => {
                    problems.extend(prefixed(&at("hedge"), found));
                    None
                }
            }
        }
        None => None,
    };
    let weights_obj = get("weights")?;
    let mut weights = None;
    if let (Some(series), Some(frame)) = (&weights_obj, &frame_obj) {
        match series.cast::<PySeries>() {
            Ok(series) => {
                if frame.borrow().0.parent().same_as(series.get().0.parent()) {
                    weights = Some(series.get().0.f64_values().map_err(PyVt::Vt)?);
                } else {
                    problems.push((
                        at("weights"),
                        "must be a Series created from the leg's data (same rows, same order)."
                            .to_owned(),
                    ));
                }
            }
            Err(_) => problems.push((at("weights"), "must be a Series.".to_owned())),
        }
    }
    let risk = fold(&at("risk"), risk_from(get("risk")?.as_ref()), problems)?;
    let instruments = match (get("instruments")?, &frame_obj) {
        (Some(obj), _) => fold(&at("instruments"), instruments_from_dict(&obj), problems)?,
        (None, Some(frame)) => match frame.borrow().0.instruments() {
            Some(table) => fold(
                &at("instruments"),
                instruments_from_frame(table).map_err(PyVt::Vt),
                problems,
            )?,
            None => Some(Instruments::new()),
        },
        (None, None) => Some(Instruments::new()),
    };
    let sectors: BTreeMap<String, String> = get("sectors")?
        .map(|v| v.extract())
        .transpose()?
        .unwrap_or_default();
    let params = get("params")?.map(|v| py_to_json(&v)).transpose()?;
    let parsed = (
        id,
        weight,
        profile,
        frame_obj.map(|f| f.borrow().0.polars().clone()),
        risk,
        instruments,
    );
    let (Some(id), Some(weight), Some(profile), Some(panel), Some(risk), Some(instruments)) =
        parsed
    else {
        return Ok(None);
    };
    if problems.len() > before {
        return Ok(None);
    }
    Ok(Some(LegSpec {
        id,
        profile,
        panel,
        weights,
        hedge,
        weight,
        risk,
        instruments,
        sectors,
        dataset: text(get("dataset")?)?,
        alpha_name: text(get("alpha_name")?)?,
        params,
        data_fingerprint: text(get("data_fingerprint")?)?,
    }))
}

/// The book and its legs, converted; or every problem the conversion found.
type Parsed = Result<(BookConfig, Vec<LegSpec>), Vec<Problem>>;

fn parse(book: &Bound<'_, PyAny>, legs: &Bound<'_, PyAny>) -> VtPyResult<Parsed> {
    let mut problems = Vec::new();
    let config = match BookConfig::from_dict(&book_json(book)?) {
        Ok(config) => Some(config),
        Err(found) => {
            problems.extend(found);
            None
        }
    };
    let Ok(items) = legs.try_iter() else {
        return Err(PyVt::Vt(VtError::type_error(
            "legs must be a list of leg dicts (Spec 10, section 13.2).",
        )));
    };
    let mut specs = Vec::new();
    for (index, item) in items.enumerate() {
        if let Some(spec) = parse_leg(index, &item?, &mut problems)? {
            specs.push(spec);
        }
    }
    match (config, problems.is_empty()) {
        (Some(config), true) => Ok(Ok((config, specs))),
        _ => Ok(Err(problems)),
    }
}

/// A finished book. Read-only.
#[pyclass(frozen, name = "BookResult", module = "vector_trading")]
pub struct PyBookResult(pub BookResult);

#[pymethods]
impl PyBookResult {
    /// The book as the `BookResult` of Spec 10, section 13.6: currency, common days, metrics,
    /// events, one entry per leg and the assumptions.
    #[getter]
    fn summary<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        json_to_py(py, &self.0.summary_dict())
    }

    /// The book rows: `datetime, cash, positions_value, equity, drawdown, gross_exposure,
    /// net_exposure`, one per common open day.
    #[getter]
    fn equity<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        equity_to_py(py, self.0.equity_columns())
    }

    /// The ids of the legs, in the order of the book.
    #[getter]
    fn legs(&self) -> Vec<String> {
        self.0.legs.iter().map(|leg| leg.id.clone()).collect()
    }

    /// The leg `leg_id` as a backtest of its own (tables, metrics, events, `to_parquet`).
    fn leg(&self, leg_id: &str) -> VtPyResult<PyBacktestResult> {
        match self.0.leg(leg_id) {
            Some(leg) => Ok(PyBacktestResult(leg.result.clone())),
            None => Err(PyVt::Vt(VtError::config(format!(
                "the book has no leg '{leg_id}'. Its legs are: {}.",
                self.0
                    .legs
                    .iter()
                    .map(|leg| leg.id.as_str())
                    .collect::<Vec<_>>()
                    .join(", ")
            )))),
        }
    }

    /// Text report: the book line, one line per leg, then the assumptions.
    fn summary_text(&self) -> String {
        self.0.summary()
    }

    fn __repr__(&self) -> String {
        format!(
            "BookResult(legs={}, common_days={}, total_return={:?})",
            self.0.legs.len(),
            self.0.common_days,
            self.0.metrics.get("total_return")
        )
    }
}

/// Runs a book (Spec 10, section 13): `book` is the book mapping, `legs` the leg mappings.
///
/// Every problem of a book is a `ConfigError` raised before any computation, with each problem in
/// its `.problems` as `(field, message)`. The GIL is released while the legs run.
#[pyfunction]
#[pyo3(signature = (book, legs, cancel=None))]
pub fn simulate_book(
    book: &Bound<'_, PyAny>,
    legs: &Bound<'_, PyAny>,
    cancel: Option<&PyCancelToken>,
) -> VtPyResult<PyBookResult> {
    let py = book.py();
    let (config, specs) = match parse(book, legs)? {
        Ok(parsed) => parsed,
        Err(problems) => return Err(PyVt::Vt(VtError::config_problems("book", problems))),
    };
    let token = cancel.map(|c| c.0.clone());
    let result = py.detach(move || {
        let inputs: Vec<LegInput<'_>> = specs.iter().map(LegSpec::input).collect();
        run_book(&config, &inputs, token.as_ref())
    })?;
    Ok(PyBookResult(result))
}

/// Lists every problem of a book that the core can see, as `{"field", "message"}` items; the list
/// is empty when the book can run. Nothing is computed.
#[pyfunction]
pub fn check_book<'py>(
    book: &Bound<'py, PyAny>,
    legs: &Bound<'py, PyAny>,
) -> VtPyResult<Bound<'py, PyList>> {
    let py = book.py();
    let problems = match parse(book, legs)? {
        Ok((config, specs)) => py.detach(move || {
            let inputs: Vec<LegInput<'_>> = specs.iter().map(LegSpec::input).collect();
            core_check(&config, &inputs)
        }),
        Err(problems) => problems,
    };
    let out = PyList::empty(py);
    for (field, message) in problems {
        let item = PyDict::new(py);
        item.set_item("field", field)?;
        item.set_item("message", message)?;
        out.append(item)?;
    }
    Ok(out)
}

/// The book rows as `{column: [values]}` in table order; the `datetime` column holds `datetime`
/// objects.
fn equity_to_py<'py>(py: Python<'py>, columns: Columns) -> PyResult<Bound<'py, PyAny>> {
    let out = PyDict::new(py);
    for (name, values) in columns {
        match (name == COL_DATETIME, &values) {
            (true, Value::Array(items)) => {
                let list = PyList::empty(py);
                for item in items {
                    match item.as_str().and_then(parse_iso_utc) {
                        Some(ns) => list.append(ns_to_datetime(py, ns)?)?,
                        None => list.append(py.None())?,
                    }
                }
                out.set_item(name, list)?;
            }
            _ => out.set_item(name, json_to_py(py, &values)?)?,
        }
    }
    Ok(out.into_any())
}
