//! Conversions between Python objects and the Rust core: JSON-like values, datetimes, scalars and
//! `Values` lists. Datetimes cross the boundary as timezone-aware UTC `datetime` objects
//! (microsecond precision) or ISO strings.

use pyo3::exceptions::PyTypeError;
use pyo3::prelude::*;
use pyo3::sync::PyOnceLock;
use pyo3::types::{PyBool, PyDict, PyFloat, PyInt, PyList, PyString, PyTuple, PyType};
use serde_json::{Map, Number, Value};
use vt_core::error::VtError;
use vt_core::panel::{ns_from_epoch_parts, parse_iso_utc};
use vt_core::types::DateTimeNs;
use vt_frame::{Scalar, Values};

use crate::errors::{PyVt, VtPyResult};

/// Python value to a JSON value (None, bool, int, float, str, list/tuple, dict with str keys,
/// datetime as an ISO string).
pub fn py_to_json(obj: &Bound<'_, PyAny>) -> VtPyResult<Value> {
    if obj.is_none() {
        return Ok(Value::Null);
    }
    if obj.is_instance_of::<PyBool>() {
        return Ok(Value::Bool(obj.extract::<bool>()?));
    }
    if obj.is_instance_of::<PyInt>() {
        if let Ok(i) = obj.extract::<i64>() {
            return Ok(Value::from(i));
        }
        return Ok(Value::from(obj.extract::<f64>()?));
    }
    if obj.is_instance_of::<PyFloat>() {
        let x = obj.extract::<f64>()?;
        return Ok(Number::from_f64(x).map_or(Value::Null, Value::Number));
    }
    if obj.is_instance_of::<PyString>() {
        return Ok(Value::String(obj.extract::<String>()?));
    }
    if let Ok(items) = obj.cast::<PyList>() {
        return items
            .iter()
            .map(|item| py_to_json(&item))
            .collect::<Result<Vec<_>, _>>()
            .map(Value::Array);
    }
    if let Ok(items) = obj.cast::<PyTuple>() {
        return items
            .iter()
            .map(|item| py_to_json(&item))
            .collect::<Result<Vec<_>, _>>()
            .map(Value::Array);
    }
    if let Ok(dict) = obj.cast::<PyDict>() {
        let mut map = Map::new();
        for (key, value) in dict.iter() {
            let key = key.extract::<String>().map_err(|_| {
                PyVt::Vt(VtError::config(
                    "dictionary keys must be text, got another type. Use field names as keys.",
                ))
            })?;
            map.insert(key, py_to_json(&value)?);
        }
        return Ok(Value::Object(map));
    }
    if obj.hasattr("isoformat")? && obj.hasattr("utcoffset")? {
        let ns = datetime_to_ns(obj)?;
        return Ok(Value::String(vt_core::panel::format_ns(ns)));
    }
    Err(PyVt::Py(PyTypeError::new_err(format!(
        "cannot use a {} here. Pass None, bool, int, float, str, list or dict.",
        obj.get_type().name()?
    ))))
}

/// JSON value to a Python object.
pub fn json_to_py<'py>(py: Python<'py>, value: &Value) -> PyResult<Bound<'py, PyAny>> {
    Ok(match value {
        Value::Null => py.None().into_bound(py),
        Value::Bool(b) => PyBool::new(py, *b).to_owned().into_any(),
        Value::Number(n) => match n.as_i64() {
            Some(i) => i.into_pyobject(py)?.into_any(),
            None => n.as_f64().unwrap_or(f64::NAN).into_pyobject(py)?.into_any(),
        },
        Value::String(s) => s.into_pyobject(py)?.into_any(),
        Value::Array(items) => {
            let list = PyList::empty(py);
            for item in items {
                list.append(json_to_py(py, item)?)?;
            }
            list.into_any()
        }
        Value::Object(map) => {
            let dict = PyDict::new(py);
            for (key, item) in map {
                dict.set_item(key, json_to_py(py, item)?)?;
            }
            dict.into_any()
        }
    })
}

/// `datetime.fromtimestamp(0, timezone.utc)`, made once: a `datetime` never changes.
static EPOCH: PyOnceLock<Py<PyAny>> = PyOnceLock::new();
/// `datetime.datetime`.
static DATETIME: PyOnceLock<Py<PyType>> = PyOnceLock::new();
/// `datetime.timezone.utc`.
static UTC: PyOnceLock<Py<PyAny>> = PyOnceLock::new();

fn epoch(py: Python<'_>) -> PyResult<&Bound<'_, PyAny>> {
    let epoch = EPOCH.get_or_try_init(py, || -> PyResult<Py<PyAny>> {
        let datetime = py.import("datetime")?;
        let utc = datetime.getattr("timezone")?.getattr("utc")?;
        let epoch = datetime
            .getattr("datetime")?
            .call_method1("fromtimestamp", (0, utc))?;
        Ok(epoch.unbind())
    })?;
    Ok(epoch.bind(py))
}

/// UTC nanoseconds to a timezone-aware `datetime` (microsecond precision, truncated).
///
/// `datetime(year, month, day, hour, minute, second, microsecond, timezone.utc)` with the fields
/// of the microsecond `ns` is in, the value of `epoch + timedelta(microseconds=ns // 1000)`.
pub fn ns_to_datetime<'py>(py: Python<'py>, ns: DateTimeNs) -> PyResult<Bound<'py, PyAny>> {
    let micros = ns.div_euclid(1_000);
    let (year, month, day) = civil_from_days(micros.div_euclid(MICROS_PER_DAY));
    let of_day = micros.rem_euclid(MICROS_PER_DAY);
    let seconds = of_day / 1_000_000;
    let utc = UTC.get_or_try_init(py, || -> PyResult<Py<PyAny>> {
        Ok(py
            .import("datetime")?
            .getattr("timezone")?
            .getattr("utc")?
            .unbind())
    })?;
    DATETIME.import(py, "datetime", "datetime")?.call1((
        year,
        month,
        day,
        seconds / 3_600,
        seconds / 60 % 60,
        seconds % 60,
        of_day % 1_000_000,
        utc.bind(py),
    ))
}

const MICROS_PER_DAY: i64 = 86_400_000_000;

/// `(year, month, day)` of the proleptic Gregorian date `days` after 1970-01-01 (Howard
/// Hinnant's `civil_from_days`).
fn civil_from_days(days: i64) -> (i64, i64, i64) {
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1_460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = doy - (153 * mp + 2) / 5 + 1;
    let month = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = yoe + era * 400 + i64::from(month <= 2);
    (year, month, day)
}

/// A timezone-aware `datetime`, an ISO string (`2026-03-02T07:45:00Z`) or an integer of UTC
/// nanoseconds to UTC nanoseconds. Naive datetimes are rejected.
pub fn datetime_to_ns(obj: &Bound<'_, PyAny>) -> VtPyResult<DateTimeNs> {
    if obj.is_instance_of::<PyString>() {
        let text = obj.extract::<String>()?;
        return parse_iso_utc(&text).ok_or_else(|| {
            PyVt::Vt(VtError::config(format!(
                "'{text}' is not an ISO UTC datetime such as 2026-03-02T07:45:00Z. Pass a \
                 timezone-aware datetime or an ISO string."
            )))
        });
    }
    if obj.is_instance_of::<PyInt>() && !obj.is_instance_of::<PyBool>() {
        return Ok(obj.extract::<i64>()?);
    }
    let py = obj.py();
    if !obj.hasattr("utcoffset")? || obj.call_method0("utcoffset")?.is_none() {
        return Err(PyVt::Vt(VtError::config(
            "datetime must be timezone-aware UTC, got a naive datetime. Use \
             datetime(..., tzinfo=timezone.utc) or an ISO string ending in Z.",
        )));
    }
    let epoch = epoch(py)?;
    let delta = obj.call_method1("__sub__", (epoch,))?;
    let days: i64 = delta.getattr("days")?.extract()?;
    let seconds: i64 = delta.getattr("seconds")?.extract()?;
    let micros: i64 = delta.getattr("microseconds")?.extract()?;
    ns_from_epoch_parts(days, seconds, micros).ok_or_else(|| {
        let text = obj.str().map(|s| s.to_string()).unwrap_or_default();
        PyVt::Vt(VtError::config(format!(
            "datetime {text} is outside the range of UTC nanoseconds, \
             1677-09-21T00:12:43.145224192Z to 2262-04-11T23:47:16.854775807Z. Pass a datetime \
             inside it."
        )))
    })
}

/// A Python bool, int, float or str as a [`Scalar`]; `None` for any other type.
pub fn scalar_from_py(obj: &Bound<'_, PyAny>) -> Option<Scalar> {
    if obj.is_instance_of::<PyBool>() {
        return obj.extract::<bool>().ok().map(Scalar::Bool);
    }
    if obj.is_instance_of::<PyInt>() {
        return match obj.extract::<i64>() {
            Ok(i) => Some(Scalar::I64(i)),
            Err(_) => obj.extract::<f64>().ok().map(Scalar::F64),
        };
    }
    if obj.is_instance_of::<PyFloat>() {
        return obj.extract::<f64>().ok().map(Scalar::F64);
    }
    if obj.is_instance_of::<PyString>() {
        return obj.extract::<String>().ok().map(Scalar::Str);
    }
    None
}

/// `Values` as a Python list (`None` for null, `datetime` objects for datetimes).
pub fn values_to_py<'py>(py: Python<'py>, values: &Values) -> PyResult<Bound<'py, PyList>> {
    let list = PyList::empty(py);
    match values {
        Values::F64(v) => v.iter().try_for_each(|x| list.append(*x))?,
        Values::I64(v) => v.iter().try_for_each(|x| list.append(*x))?,
        Values::Bool(v) => v.iter().try_for_each(|x| list.append(*x))?,
        Values::Str(v) => v.iter().try_for_each(|x| list.append(x.clone()))?,
        Values::Datetime(v) => {
            for x in v {
                match x {
                    Some(ns) => list.append(ns_to_datetime(py, *ns)?)?,
                    None => list.append(py.None())?,
                }
            }
        }
    }
    Ok(list)
}
