//! `_core.blend_weights`: the weights of a strategy's members (`vt-core::blend`, Spec 40
//! section 4). It converts the arguments and the result; every rule is in `vt-core`.

use std::collections::BTreeMap;

use pyo3::prelude::*;
use pyo3::types::{PyDict, PyMapping};
use vt_core::blend::{self, Blend, Limits, Method};

use crate::errors::VtPyResult;

fn entries<'py, T>(mapping: &Bound<'py, PyMapping>) -> PyResult<BTreeMap<String, T>>
where
    T: for<'a> FromPyObject<'a, 'py, Error = PyErr>,
{
    let mut out = BTreeMap::new();
    for item in mapping.items()?.iter() {
        let (name, value): (String, Bound<'py, PyAny>) = item.extract()?;
        out.insert(name, value.extract::<T>()?);
    }
    Ok(out)
}

fn result<'py>(py: Python<'py>, found: &Blend) -> PyResult<Bound<'py, PyDict>> {
    let out = PyDict::new(py);
    out.set_item("weights", found.weights.clone())?;
    out.set_item("risk_shares", found.risk_shares.clone())?;
    out.set_item("fallback", found.fallback.map(Method::as_str))?;
    out.set_item("problems", &found.problems)?;
    Ok(out)
}

/// The weights of the members whose daily returns are `returns`, after the cap, the floor and the
/// change cap: `{"weights", "risk_shares", "fallback", "problems"}`. A window that cannot be
/// weighted is described in `problems` and has no weights.
#[pyfunction]
#[pyo3(signature = (returns, method, cap, floor, max_change, previous))]
pub fn blend_weights<'py>(
    py: Python<'py>,
    returns: &Bound<'py, PyMapping>,
    method: &str,
    cap: f64,
    floor: f64,
    max_change: f64,
    previous: Option<&Bound<'py, PyMapping>>,
) -> VtPyResult<Bound<'py, PyDict>> {
    let returns: BTreeMap<String, Vec<f64>> = entries(returns)?;
    let previous: Option<BTreeMap<String, f64>> = previous.map(entries).transpose()?;
    let method = Method::parse(method)?;
    let limits = Limits {
        cap,
        floor,
        max_change,
    };
    let found =
        py.detach(move || blend::blend_weights(&returns, method, limits, previous.as_ref()))?;
    Ok(result(py, &found)?)
}
