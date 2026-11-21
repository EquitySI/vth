//! Technical Analysis Python bindings (Spec 05, Spec 25).
//!
//! Exposes all TA operators and computation kernels to Python via PyO3.

#![allow(clippy::too_many_arguments)]

use crate::errors::PyVt;
use crate::series::PySeries;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList, PyTuple};
use vt_frame::kernels::{cdl, momentum, stats, tf, trend, util, volatility, volume};

fn to_f64_slice(obj: &Bound<'_, PyAny>) -> PyResult<Vec<f64>> {
    if let Ok(py_s) = obj.cast::<PySeries>() {
        let vals = py_s.get().0.f64_values().map_err(PyVt::from)?;
        return Ok(vals.into_iter().map(|v| v.unwrap_or(f64::NAN)).collect());
    }
    if let Ok(s) = obj.getattr("_s") {
        if let Ok(list) = s.call_method0("to_list") {
            let items: Vec<Option<f64>> = list.extract()?;
            return Ok(items.into_iter().map(|v| v.unwrap_or(f64::NAN)).collect());
        }
    }
    if let Ok(list) = obj.call_method0("to_list") {
        let items: Vec<Option<f64>> = list.extract()?;
        return Ok(items.into_iter().map(|v| v.unwrap_or(f64::NAN)).collect());
    }
    let items: Vec<Option<f64>> = obj.extract()?;
    Ok(items.into_iter().map(|v| v.unwrap_or(f64::NAN)).collect())
}

fn to_bool_slice(obj: &Bound<'_, PyAny>) -> PyResult<Vec<bool>> {
    if let Ok(py_s) = obj.cast::<PySeries>() {
        if let Ok(vals) = py_s.get().0.bool_values() {
            return Ok(vals.into_iter().map(|v| v.unwrap_or(false)).collect());
        }
    }
    if let Ok(s) = obj.getattr("_s") {
        if let Ok(list) = s.call_method0("to_list") {
            let items: Vec<Option<bool>> = list.extract()?;
            return Ok(items.into_iter().map(|v| v.unwrap_or(false)).collect());
        }
    }
    if let Ok(list) = obj.call_method0("to_list") {
        let items: Vec<Option<bool>> = list.extract()?;
        return Ok(items.into_iter().map(|v| v.unwrap_or(false)).collect());
    }
    let items: Vec<Option<bool>> = obj.extract()?;
    Ok(items.into_iter().map(|v| v.unwrap_or(false)).collect())
}

fn to_py_list(py: Python<'_>, vals: Vec<f64>) -> PyResult<Py<PyAny>> {
    let items: Vec<Option<f64>> = vals
        .into_iter()
        .map(|v| if v.is_finite() { Some(v) } else { None })
        .collect();
    let list = PyList::new(py, items)?;
    Ok(list.into_any().unbind())
}

fn to_py_i32_list(py: Python<'_>, vals: Vec<f64>) -> PyResult<Py<PyAny>> {
    let items: Vec<i32> = vals.into_iter().map(|v| v as i32).collect();
    let list = PyList::new(py, items)?;
    Ok(list.into_any().unbind())
}

fn to_py_bool_list(py: Python<'_>, vals: Vec<bool>) -> PyResult<Py<PyAny>> {
    let list = PyList::new(py, vals)?;
    Ok(list.into_any().unbind())
}

fn to_py_tuple_lists(py: Python<'_>, vecs: Vec<Vec<f64>>) -> PyResult<Py<PyAny>> {
    let mut lists = Vec::with_capacity(vecs.len());
    for v in vecs {
        lists.push(to_py_list(py, v)?);
    }
    let tuple = PyTuple::new(py, lists)?;
    Ok(tuple.into_any().unbind())
}

// =============================================================================
// Trend Kernels
// =============================================================================

#[pyfunction]
#[pyo3(signature = (data, window=20))]
fn sma(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, trend::sma(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, window=20))]
fn ema(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, trend::ema(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, window=20))]
fn wma(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, trend::wma(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, window=20))]
fn dema(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, trend::dema(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, window=20))]
fn tema(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, trend::tema(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, window=20))]
fn trima(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, trend::trima(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, window=20))]
fn hma(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, trend::hma(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, window=20))]
fn zlema(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, trend::zlema(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, window=5, vfactor=0.7))]
fn t3(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize, vfactor: f64) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, trend::t3(&slice, window, vfactor))
}

#[pyfunction]
#[pyo3(signature = (data, window=9, offset=0.85, sigma=6.0))]
fn alma(
    py: Python<'_>,
    data: &Bound<'_, PyAny>,
    window: usize,
    offset: f64,
    sigma: f64,
) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, trend::alma(&slice, window, offset, sigma))
}

#[pyfunction]
#[pyo3(signature = (data, window=10, fast=2, slow=30))]
fn kama(
    py: Python<'_>,
    data: &Bound<'_, PyAny>,
    window: usize,
    fast: usize,
    slow: usize,
) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, trend::kama(&slice, window, fast, slow))
}

#[pyfunction]
#[pyo3(signature = (data, window=20, k=2.0, ddof=0))]
fn bollinger(
    py: Python<'_>,
    data: &Bound<'_, PyAny>,
    window: usize,
    k: f64,
    ddof: usize,
) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    let (upper, mid, lower, bw, pct_b) = trend::bollinger(&slice, window, k, ddof);
    to_py_tuple_lists(py, vec![upper, mid, lower, bw, pct_b])
}

#[pyfunction]
#[pyo3(signature = (high, low, window=20))]
fn donchian(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let (u, m, lo) = trend::donchian(&h, &l, window);
    to_py_tuple_lists(py, vec![u, m, lo])
}

#[pyfunction]
#[pyo3(signature = (high, low, close, span=20, atr_period=10, multiplier=2.0))]
fn keltner(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    span: usize,
    atr_period: usize,
    multiplier: f64,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    let (u, m, lo) = trend::keltner(&h, &l, &c, span, atr_period, multiplier);
    to_py_tuple_lists(py, vec![u, m, lo])
}

#[pyfunction]
#[pyo3(signature = (high, low, close, period=10, multiplier=3.0))]
fn supertrend(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    period: usize,
    multiplier: f64,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    let (t, d) = trend::supertrend(&h, &l, &c, period, multiplier);
    to_py_tuple_lists(py, vec![t, d])
}

#[pyfunction]
#[pyo3(signature = (high, low, af_step=0.02, af_max=0.2))]
fn psar(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    af_step: f64,
    af_max: f64,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    to_py_list(py, trend::psar(&h, &l, af_step, af_max))
}

#[pyfunction]
#[pyo3(signature = (high, low, tenkan=9, kijun=26, senkou_b=52))]
fn ichimoku(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    tenkan: usize,
    kijun: usize,
    senkou_b: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let (t, k, sa, sb) = trend::ichimoku(&h, &l, tenkan, kijun, senkou_b);
    to_py_tuple_lists(py, vec![t, k, sa, sb])
}

#[pyfunction]
#[pyo3(signature = (high, low, close, window=20, multiplier=2.0))]
fn atr_bands(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    window: usize,
    multiplier: f64,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    let (u, m, lo) = trend::atr_bands(&h, &l, &c, window, multiplier);
    to_py_tuple_lists(py, vec![u, m, lo])
}

#[pyfunction]
#[pyo3(signature = (high, low, close, p=10, x=1.0, q=9))]
fn chande_kroll_stop(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    p: usize,
    x: f64,
    q: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    let (l_stop, s_stop) = trend::chande_kroll_stop(&h, &l, &c, p, x, q);
    to_py_tuple_lists(py, vec![l_stop, s_stop])
}

// =============================================================================
// Momentum Kernels
// =============================================================================

#[pyfunction]
#[pyo3(signature = (data, window=14))]
fn rsi(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, momentum::rsi(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, fast=12, slow=26, signal=9))]
fn macd(
    py: Python<'_>,
    data: &Bound<'_, PyAny>,
    fast: usize,
    slow: usize,
    signal: usize,
) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    let (m, s, h) = momentum::macd(&slice, fast, slow, signal);
    to_py_tuple_lists(py, vec![m, s, h])
}

#[pyfunction]
#[pyo3(signature = (data, window=10))]
fn roc(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, momentum::roc(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, window=10))]
fn mom(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, momentum::mom(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (high, low, close, fastk_period=5, slowk_period=3, slowd_period=3))]
fn stoch(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    fastk_period: usize,
    slowk_period: usize,
    slowd_period: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    let (k, d) = momentum::stoch(&h, &l, &c, fastk_period, slowk_period, slowd_period);
    to_py_tuple_lists(py, vec![k, d])
}

#[pyfunction]
#[pyo3(signature = (high, low, close, fastk_period=5, fastd_period=3))]
fn stoch_fast(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    fastk_period: usize,
    fastd_period: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    let (k, d) = momentum::stoch_fast(&h, &l, &c, fastk_period, fastd_period);
    to_py_tuple_lists(py, vec![k, d])
}

#[pyfunction]
#[pyo3(signature = (data, window=14, fastk_period=5, fastd_period=3))]
fn stoch_rsi(
    py: Python<'_>,
    data: &Bound<'_, PyAny>,
    window: usize,
    fastk_period: usize,
    fastd_period: usize,
) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    let (k, d) = momentum::stoch_rsi(&slice, window, fastk_period, fastd_period);
    to_py_tuple_lists(py, vec![k, d])
}

#[pyfunction]
#[pyo3(signature = (high, low, close, window=14))]
fn willr(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    to_py_list(py, momentum::willr(&h, &l, &c, window))
}

#[pyfunction]
#[pyo3(signature = (high, low, close, window=14))]
fn cci(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    to_py_list(py, momentum::cci(&h, &l, &c, window))
}

#[pyfunction]
#[pyo3(signature = (high, low, close, window=14))]
fn adx_suite(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    let (p_dm, m_dm, p_di, m_di, dx, adx_v) = momentum::adx_suite(&h, &l, &c, window);
    to_py_tuple_lists(py, vec![p_dm, m_dm, p_di, m_di, dx, adx_v])
}

#[pyfunction]
#[pyo3(signature = (high, low, close, window=14))]
fn adx(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    let (adx_v, _, _, _, _, _) = momentum::adx_suite(&h, &l, &c, window);
    to_py_list(py, adx_v)
}

#[pyfunction]
#[pyo3(signature = (high, low, close, window=14))]
fn adxr(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    to_py_list(py, momentum::adxr(&h, &l, &c, window))
}

#[pyfunction]
#[pyo3(signature = (high, low, window=14))]
fn aroon(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let (dn, up) = momentum::aroon(&h, &l, window);
    to_py_tuple_lists(py, vec![dn, up])
}

#[pyfunction]
#[pyo3(signature = (high, low, window=14))]
fn aroon_osc(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    to_py_list(py, momentum::aroon_osc(&h, &l, window))
}

#[pyfunction]
#[pyo3(signature = (data, fast=12, slow=26))]
fn ppo(py: Python<'_>, data: &Bound<'_, PyAny>, fast: usize, slow: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, momentum::ppo(&slice, fast, slow))
}

#[pyfunction]
#[pyo3(signature = (data, fast=12, slow=26))]
fn apo(py: Python<'_>, data: &Bound<'_, PyAny>, fast: usize, slow: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, momentum::apo(&slice, fast, slow))
}

#[pyfunction]
#[pyo3(signature = (data, window=15))]
fn trix(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, momentum::trix(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, window=14))]
fn cmo(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, momentum::cmo(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, slow=25, fast=13))]
fn tsi(py: Python<'_>, data: &Bound<'_, PyAny>, slow: usize, fast: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, momentum::tsi(&slice, slow, fast))
}

#[pyfunction]
#[pyo3(signature = (high, low, close, p1=7, p2=14, p3=28))]
fn ultimate_osc(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    p1: usize,
    p2: usize,
    p3: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    to_py_list(py, momentum::ultimate_osc(&h, &l, &c, p1, p2, p3))
}

#[pyfunction]
#[pyo3(signature = (high, low, fast=5, slow=34))]
fn awesome_osc(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    fast: usize,
    slow: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    to_py_list(py, momentum::awesome_osc(&h, &l, fast, slow))
}

#[pyfunction]
#[pyo3(signature = (high, low, close, window=14))]
fn vortex(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    let (p, m) = momentum::vortex(&h, &l, &c, window);
    to_py_tuple_lists(py, vec![p, m])
}

#[pyfunction]
#[pyo3(signature = (high, low, close, window=14))]
fn choppiness(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    to_py_list(py, momentum::choppiness(&h, &l, &c, window))
}

#[pyfunction]
#[pyo3(signature = (high, low, close, window=13))]
fn elder_ray(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    let (bull, bear) = momentum::elder_ray(&h, &l, &c, window);
    to_py_tuple_lists(py, vec![bull, bear])
}

#[pyfunction]
fn bop(
    py: Python<'_>,
    open: &Bound<'_, PyAny>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let o = to_f64_slice(open)?;
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    to_py_list(py, momentum::bop(&o, &h, &l, &c))
}

#[pyfunction]
#[pyo3(signature = (data, wma_period=10, fast_roc=11, slow_roc=14))]
fn coppock(
    py: Python<'_>,
    data: &Bound<'_, PyAny>,
    wma_period: usize,
    fast_roc: usize,
    slow_roc: usize,
) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(
        py,
        momentum::coppock(&slice, wma_period, fast_roc, slow_roc),
    )
}

#[pyfunction]
#[pyo3(signature = (high, low, close, bb_period=20, bb_mult=2.0, kc_period=20, kc_mult=1.5))]
fn squeeze(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    bb_period: usize,
    bb_mult: f64,
    kc_period: usize,
    kc_mult: f64,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    let (val, on) = momentum::squeeze(&h, &l, &c, bb_period, bb_mult, kc_period, kc_mult);
    to_py_tuple_lists(py, vec![val, on])
}

// =============================================================================
// Volatility Kernels
// =============================================================================

#[pyfunction]
fn trange(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    to_py_list(py, volatility::trange(&h, &l, &c))
}

#[pyfunction]
#[pyo3(signature = (high, low, close, window=14))]
fn atr(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    to_py_list(py, volatility::atr(&h, &l, &c, window))
}

#[pyfunction]
#[pyo3(signature = (high, low, close, window=14))]
fn natr(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    to_py_list(py, volatility::natr(&h, &l, &c, window))
}

#[pyfunction]
#[pyo3(signature = (close, window=20, annualize=true, periods_per_year=252.0))]
fn realized_vol(
    py: Python<'_>,
    close: &Bound<'_, PyAny>,
    window: usize,
    annualize: bool,
    periods_per_year: f64,
) -> PyResult<Py<PyAny>> {
    let c = to_f64_slice(close)?;
    let ppy = if annualize { periods_per_year } else { 1.0 };
    to_py_list(py, volatility::realized_vol(&c, window, ppy))
}

#[pyfunction]
#[pyo3(signature = (high, low, window=20, annualize=true, periods_per_year=252.0))]
fn parkinson(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    window: usize,
    annualize: bool,
    periods_per_year: f64,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let ppy = if annualize { periods_per_year } else { 1.0 };
    to_py_list(py, volatility::parkinson(&h, &l, window, ppy))
}

#[pyfunction]
#[pyo3(signature = (open, high, low, close, window=20, annualize=true, periods_per_year=252.0))]
fn garman_klass(
    py: Python<'_>,
    open: &Bound<'_, PyAny>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    window: usize,
    annualize: bool,
    periods_per_year: f64,
) -> PyResult<Py<PyAny>> {
    let o = to_f64_slice(open)?;
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    let ppy = if annualize { periods_per_year } else { 1.0 };
    to_py_list(py, volatility::garman_klass(&o, &h, &l, &c, window, ppy))
}

#[pyfunction]
#[pyo3(signature = (open, high, low, close, window=20, annualize=true, periods_per_year=252.0))]
fn rogers_satchell(
    py: Python<'_>,
    open: &Bound<'_, PyAny>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    window: usize,
    annualize: bool,
    periods_per_year: f64,
) -> PyResult<Py<PyAny>> {
    let o = to_f64_slice(open)?;
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    let ppy = if annualize { periods_per_year } else { 1.0 };
    to_py_list(py, volatility::rogers_satchell(&o, &h, &l, &c, window, ppy))
}

#[pyfunction]
#[pyo3(signature = (open, high, low, close, window=20, annualize=true, periods_per_year=252.0))]
fn yang_zhang(
    py: Python<'_>,
    open: &Bound<'_, PyAny>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    window: usize,
    annualize: bool,
    periods_per_year: f64,
) -> PyResult<Py<PyAny>> {
    let o = to_f64_slice(open)?;
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    let ppy = if annualize { periods_per_year } else { 1.0 };
    to_py_list(py, volatility::yang_zhang(&o, &h, &l, &c, window, ppy))
}

#[pyfunction]
#[pyo3(signature = (high, low, ema_period=10, change_period=10))]
fn chaikin_vol(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    ema_period: usize,
    change_period: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    to_py_list(
        py,
        volatility::chaikin_vol(&h, &l, ema_period, change_period),
    )
}

#[pyfunction]
#[pyo3(signature = (close, window=14))]
fn ulcer_index(py: Python<'_>, close: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let c = to_f64_slice(close)?;
    to_py_list(py, volatility::ulcer_index(&c, window))
}

#[pyfunction]
#[pyo3(signature = (high, low, fast=9, slow=25))]
fn mass_index(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    fast: usize,
    slow: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    to_py_list(py, volatility::mass_index(&h, &l, fast, slow))
}

// =============================================================================
// Volume Kernels
// =============================================================================

#[pyfunction]
fn obv(
    py: Python<'_>,
    close: &Bound<'_, PyAny>,
    volume_s: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let c = to_f64_slice(close)?;
    let v = to_f64_slice(volume_s)?;
    to_py_list(py, volume::obv(&c, &v))
}

#[pyfunction]
#[pyo3(signature = (close, volume_s, window=20))]
fn vwma(
    py: Python<'_>,
    close: &Bound<'_, PyAny>,
    volume_s: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let c = to_f64_slice(close)?;
    let v = to_f64_slice(volume_s)?;
    to_py_list(py, volume::vwma(&c, &v, window))
}

#[pyfunction]
#[pyo3(signature = (high, low, close, volume_s, window=14))]
fn mfi(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    volume_s: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    let v = to_f64_slice(volume_s)?;
    to_py_list(py, volume::mfi(&h, &l, &c, &v, window))
}

#[pyfunction]
#[pyo3(signature = (high, low, close, volume_s, window=20))]
fn cmf(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    volume_s: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    let v = to_f64_slice(volume_s)?;
    to_py_list(py, volume::cmf(&h, &l, &c, &v, window))
}

#[pyfunction]
#[pyo3(signature = (close, volume_s, window=20))]
fn addv(
    py: Python<'_>,
    close: &Bound<'_, PyAny>,
    volume_s: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let c = to_f64_slice(close)?;
    let v = to_f64_slice(volume_s)?;
    to_py_list(py, volume::addv(&c, &v, window))
}

#[pyfunction]
#[pyo3(signature = (close, volume_s, window=20))]
fn amihud(
    py: Python<'_>,
    close: &Bound<'_, PyAny>,
    volume_s: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let c = to_f64_slice(close)?;
    let v = to_f64_slice(volume_s)?;
    to_py_list(py, volume::amihud(&c, &v, window))
}

#[pyfunction]
fn ad(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    volume_s: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    let v = to_f64_slice(volume_s)?;
    to_py_list(py, volume::ad(&h, &l, &c, &v))
}

#[pyfunction]
#[pyo3(signature = (high, low, close, volume_s, fast=3, slow=10))]
fn adosc(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    volume_s: &Bound<'_, PyAny>,
    fast: usize,
    slow: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    let v = to_f64_slice(volume_s)?;
    to_py_list(py, volume::adosc(&h, &l, &c, &v, fast, slow))
}

#[pyfunction]
fn pvt(
    py: Python<'_>,
    close: &Bound<'_, PyAny>,
    volume_s: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let c = to_f64_slice(close)?;
    let v = to_f64_slice(volume_s)?;
    to_py_list(py, volume::pvt(&c, &v))
}

#[pyfunction]
#[pyo3(signature = (close, volume_s, window=13))]
fn force_index(
    py: Python<'_>,
    close: &Bound<'_, PyAny>,
    volume_s: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let c = to_f64_slice(close)?;
    let v = to_f64_slice(volume_s)?;
    to_py_list(py, volume::force_index(&c, &v, window))
}

#[pyfunction]
#[pyo3(signature = (volume_s, fast=5, slow=10))]
fn volume_osc(
    py: Python<'_>,
    volume_s: &Bound<'_, PyAny>,
    fast: usize,
    slow: usize,
) -> PyResult<Py<PyAny>> {
    let v = to_f64_slice(volume_s)?;
    to_py_list(py, volume::volume_osc(&v, fast, slow))
}

#[pyfunction]
#[pyo3(signature = (high, low, volume_s, window=14, divisor=10000.0))]
fn eom(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    volume_s: &Bound<'_, PyAny>,
    window: usize,
    divisor: f64,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let v = to_f64_slice(volume_s)?;
    to_py_list(py, volume::eom(&h, &l, &v, window, divisor))
}

#[pyfunction]
#[pyo3(signature = (high, low, close, volume_s, window=20))]
fn vwap(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    volume_s: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    let v = to_f64_slice(volume_s)?;
    to_py_list(py, volume::vwap(&h, &l, &c, &v, window))
}

#[pyfunction]
fn anchored_vwap(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
    volume_s: &Bound<'_, PyAny>,
    anchor: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    let v = to_f64_slice(volume_s)?;
    let a = to_bool_slice(anchor)?;
    to_py_list(py, volume::anchored_vwap(&h, &l, &c, &v, &a))
}

// =============================================================================
// Stats Kernels
// =============================================================================

#[pyfunction]
#[pyo3(signature = (data, window=20))]
fn sum(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, stats::sum(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, window=20, ddof=1))]
fn var(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize, ddof: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, stats::var(&slice, window, ddof))
}

#[pyfunction(name = "std")]
#[pyo3(signature = (data, window=20, ddof=1))]
fn py_std(
    py: Python<'_>,
    data: &Bound<'_, PyAny>,
    window: usize,
    ddof: usize,
) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, stats::std(&slice, window, ddof))
}

#[pyfunction]
#[pyo3(signature = (data, window=20))]
fn min(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, stats::min(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, window=20))]
fn max(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, stats::max(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, window=20))]
fn median(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, stats::median(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, window=20))]
fn argmax(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, stats::argmax(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, window=20))]
fn argmin(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, stats::argmin(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, window=20, q=0.5))]
fn quantile(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize, q: f64) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, stats::quantile(&slice, window, q))
}

#[pyfunction]
#[pyo3(signature = (data, window=20))]
fn rank(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, stats::rank(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, window=20, ddof=1))]
fn zscore(
    py: Python<'_>,
    data: &Bound<'_, PyAny>,
    window: usize,
    ddof: usize,
) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, stats::zscore(&slice, window, ddof))
}

#[pyfunction]
#[pyo3(signature = (data, window=30))]
fn skew(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, stats::skew(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, window=30))]
fn kurtosis(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, stats::kurtosis(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (x, y, window=20))]
fn corr(
    py: Python<'_>,
    x: &Bound<'_, PyAny>,
    y: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let sx = to_f64_slice(x)?;
    let sy = to_f64_slice(y)?;
    to_py_list(py, stats::corr(&sx, &sy, window))
}

#[pyfunction]
#[pyo3(signature = (x, y, window=20, ddof=1))]
fn cov(
    py: Python<'_>,
    x: &Bound<'_, PyAny>,
    y: &Bound<'_, PyAny>,
    window: usize,
    ddof: usize,
) -> PyResult<Py<PyAny>> {
    let sx = to_f64_slice(x)?;
    let sy = to_f64_slice(y)?;
    to_py_list(py, stats::cov(&sx, &sy, window, ddof))
}

#[pyfunction]
#[pyo3(signature = (x, y, window=60))]
fn beta(
    py: Python<'_>,
    x: &Bound<'_, PyAny>,
    y: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let sx = to_f64_slice(x)?;
    let sy = to_f64_slice(y)?;
    to_py_list(py, stats::beta(&sx, &sy, window))
}

#[pyfunction]
#[pyo3(signature = (data, window=10))]
fn decay_linear(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, stats::decay_linear(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, periods=1))]
fn delay(py: Python<'_>, data: &Bound<'_, PyAny>, periods: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, stats::delay(&slice, periods))
}

#[pyfunction]
#[pyo3(signature = (data, periods=1))]
fn delta(py: Python<'_>, data: &Bound<'_, PyAny>, periods: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, stats::delta(&slice, periods))
}

#[pyfunction]
#[pyo3(signature = (x, y, window=20))]
fn spearman(
    py: Python<'_>,
    x: &Bound<'_, PyAny>,
    y: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let sx = to_f64_slice(x)?;
    let sy = to_f64_slice(y)?;
    to_py_list(py, stats::spearman(&sx, &sy, window))
}

#[pyfunction]
#[pyo3(signature = (data, window=20))]
fn mad(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, stats::mad(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (data, window=20, ddof=1))]
fn sem(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize, ddof: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, stats::sem(&slice, window, ddof))
}

#[pyfunction]
#[pyo3(signature = (data, window=20, lower=0.05, upper=0.95))]
fn winsorize(
    py: Python<'_>,
    data: &Bound<'_, PyAny>,
    window: usize,
    lower: f64,
    upper: f64,
) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, stats::winsorize(&slice, window, lower, upper))
}

#[pyfunction]
#[pyo3(signature = (data, window=14))]
fn linear_regression(
    py: Python<'_>,
    data: &Bound<'_, PyAny>,
    window: usize,
) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    let (s, b, r2) = stats::linear_regression(&slice, window);
    to_py_tuple_lists(py, vec![s, b, r2])
}

#[pyfunction]
#[pyo3(signature = (data, window=14))]
fn tsf(py: Python<'_>, data: &Bound<'_, PyAny>, window: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(data)?;
    to_py_list(py, stats::tsf(&slice, window))
}

#[pyfunction]
#[pyo3(signature = (close, window=60, periods_per_year=252.0, rf=0.0))]
fn sharpe(
    py: Python<'_>,
    close: &Bound<'_, PyAny>,
    window: usize,
    periods_per_year: f64,
    rf: f64,
) -> PyResult<Py<PyAny>> {
    let c = to_f64_slice(close)?;
    to_py_list(py, stats::sharpe(&c, window, periods_per_year, rf))
}

#[pyfunction]
#[pyo3(signature = (close, window=60, periods_per_year=252.0, rf=0.0))]
fn sortino(
    py: Python<'_>,
    close: &Bound<'_, PyAny>,
    window: usize,
    periods_per_year: f64,
    rf: f64,
) -> PyResult<Py<PyAny>> {
    let c = to_f64_slice(close)?;
    to_py_list(py, stats::sortino(&c, window, periods_per_year, rf))
}

// =============================================================================
// Candlestick Pattern Kernels
// =============================================================================

#[pyfunction]
fn cdl_doji(
    py: Python<'_>,
    open: &Bound<'_, PyAny>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let (o, h, l, c) = (
        to_f64_slice(open)?,
        to_f64_slice(high)?,
        to_f64_slice(low)?,
        to_f64_slice(close)?,
    );
    to_py_i32_list(py, cdl::cdl_doji(&o, &h, &l, &c))
}

#[pyfunction]
fn cdl_hammer(
    py: Python<'_>,
    open: &Bound<'_, PyAny>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let (o, h, l, c) = (
        to_f64_slice(open)?,
        to_f64_slice(high)?,
        to_f64_slice(low)?,
        to_f64_slice(close)?,
    );
    to_py_i32_list(py, cdl::cdl_hammer(&o, &h, &l, &c))
}

#[pyfunction]
fn cdl_hangingman(
    py: Python<'_>,
    open: &Bound<'_, PyAny>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let (o, h, l, c) = (
        to_f64_slice(open)?,
        to_f64_slice(high)?,
        to_f64_slice(low)?,
        to_f64_slice(close)?,
    );
    to_py_i32_list(py, cdl::cdl_hangingman(&o, &h, &l, &c))
}

#[pyfunction]
fn cdl_shootingstar(
    py: Python<'_>,
    open: &Bound<'_, PyAny>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let (o, h, l, c) = (
        to_f64_slice(open)?,
        to_f64_slice(high)?,
        to_f64_slice(low)?,
        to_f64_slice(close)?,
    );
    to_py_i32_list(py, cdl::cdl_shootingstar(&o, &h, &l, &c))
}

#[pyfunction]
fn cdl_invertedhammer(
    py: Python<'_>,
    open: &Bound<'_, PyAny>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let (o, h, l, c) = (
        to_f64_slice(open)?,
        to_f64_slice(high)?,
        to_f64_slice(low)?,
        to_f64_slice(close)?,
    );
    to_py_i32_list(py, cdl::cdl_invertedhammer(&o, &h, &l, &c))
}

#[pyfunction]
fn cdl_engulfing(
    py: Python<'_>,
    open: &Bound<'_, PyAny>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let (o, h, l, c) = (
        to_f64_slice(open)?,
        to_f64_slice(high)?,
        to_f64_slice(low)?,
        to_f64_slice(close)?,
    );
    to_py_i32_list(py, cdl::cdl_engulfing(&o, &h, &l, &c))
}

#[pyfunction]
fn cdl_harami(
    py: Python<'_>,
    open: &Bound<'_, PyAny>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let (o, h, l, c) = (
        to_f64_slice(open)?,
        to_f64_slice(high)?,
        to_f64_slice(low)?,
        to_f64_slice(close)?,
    );
    to_py_i32_list(py, cdl::cdl_harami(&o, &h, &l, &c))
}

#[pyfunction]
fn cdl_morningstar(
    py: Python<'_>,
    open: &Bound<'_, PyAny>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let (o, h, l, c) = (
        to_f64_slice(open)?,
        to_f64_slice(high)?,
        to_f64_slice(low)?,
        to_f64_slice(close)?,
    );
    to_py_i32_list(py, cdl::cdl_morningstar(&o, &h, &l, &c))
}

#[pyfunction]
fn cdl_eveningstar(
    py: Python<'_>,
    open: &Bound<'_, PyAny>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let (o, h, l, c) = (
        to_f64_slice(open)?,
        to_f64_slice(high)?,
        to_f64_slice(low)?,
        to_f64_slice(close)?,
    );
    to_py_i32_list(py, cdl::cdl_eveningstar(&o, &h, &l, &c))
}

#[pyfunction]
fn cdl_piercing(
    py: Python<'_>,
    open: &Bound<'_, PyAny>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let (o, h, l, c) = (
        to_f64_slice(open)?,
        to_f64_slice(high)?,
        to_f64_slice(low)?,
        to_f64_slice(close)?,
    );
    to_py_i32_list(py, cdl::cdl_piercing(&o, &h, &l, &c))
}

#[pyfunction]
fn cdl_darkcloudcover(
    py: Python<'_>,
    open: &Bound<'_, PyAny>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let (o, h, l, c) = (
        to_f64_slice(open)?,
        to_f64_slice(high)?,
        to_f64_slice(low)?,
        to_f64_slice(close)?,
    );
    to_py_i32_list(py, cdl::cdl_darkcloudcover(&o, &h, &l, &c))
}

#[pyfunction]
fn cdl_marubozu(
    py: Python<'_>,
    open: &Bound<'_, PyAny>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let (o, h, l, c) = (
        to_f64_slice(open)?,
        to_f64_slice(high)?,
        to_f64_slice(low)?,
        to_f64_slice(close)?,
    );
    to_py_i32_list(py, cdl::cdl_marubozu(&o, &h, &l, &c))
}

#[pyfunction]
fn cdl_3whitesoldiers(
    py: Python<'_>,
    open: &Bound<'_, PyAny>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let (o, h, l, c) = (
        to_f64_slice(open)?,
        to_f64_slice(high)?,
        to_f64_slice(low)?,
        to_f64_slice(close)?,
    );
    to_py_i32_list(py, cdl::cdl_3whitesoldiers(&o, &h, &l, &c))
}

#[pyfunction]
fn cdl_3blackcrows(
    py: Python<'_>,
    open: &Bound<'_, PyAny>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let (o, h, l, c) = (
        to_f64_slice(open)?,
        to_f64_slice(high)?,
        to_f64_slice(low)?,
        to_f64_slice(close)?,
    );
    to_py_i32_list(py, cdl::cdl_3blackcrows(&o, &h, &l, &c))
}

// =============================================================================
// Transforms Kernels
// =============================================================================

#[pyfunction]
#[pyo3(signature = (x, period=1))]
fn returns(py: Python<'_>, x: &Bound<'_, PyAny>, period: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(x)?;
    to_py_list(py, tf::returns(&slice, period))
}

#[pyfunction]
#[pyo3(signature = (x, period=1))]
fn log_returns(py: Python<'_>, x: &Bound<'_, PyAny>, period: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(x)?;
    to_py_list(py, tf::log_returns(&slice, period))
}

#[pyfunction]
fn typical_price(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    to_py_list(py, tf::typical_price(&h, &l, &c))
}

#[pyfunction]
fn median_price(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    to_py_list(py, tf::median_price(&h, &l))
}

#[pyfunction]
fn weighted_close(
    py: Python<'_>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    to_py_list(py, tf::weighted_close(&h, &l, &c))
}

#[pyfunction]
fn average_price(
    py: Python<'_>,
    open: &Bound<'_, PyAny>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let o = to_f64_slice(open)?;
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    to_py_list(py, tf::average_price(&o, &h, &l, &c))
}

#[pyfunction]
fn log(py: Python<'_>, x: &Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(x)?;
    to_py_list(py, tf::log(&slice))
}

#[pyfunction]
#[pyo3(signature = (x, period=1))]
fn pct_change(py: Python<'_>, x: &Bound<'_, PyAny>, period: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(x)?;
    to_py_list(py, tf::pct_change(&slice, period))
}

#[pyfunction]
#[pyo3(signature = (x, period=1))]
fn diff(py: Python<'_>, x: &Bound<'_, PyAny>, period: usize) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(x)?;
    to_py_list(py, tf::diff(&slice, period))
}

#[pyfunction]
#[pyo3(signature = (x, lower=f64::NEG_INFINITY, upper=f64::INFINITY))]
fn clip(py: Python<'_>, x: &Bound<'_, PyAny>, lower: f64, upper: f64) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(x)?;
    to_py_list(py, tf::clip(&slice, lower, upper))
}

#[pyfunction]
#[pyo3(signature = (x, min_val=0.0, max_val=1.0))]
fn scale(py: Python<'_>, x: &Bound<'_, PyAny>, min_val: f64, max_val: f64) -> PyResult<Py<PyAny>> {
    let slice = to_f64_slice(x)?;
    to_py_list(py, tf::scale(&slice, min_val, max_val))
}

#[pyfunction]
fn heikin_ashi(
    py: Python<'_>,
    open: &Bound<'_, PyAny>,
    high: &Bound<'_, PyAny>,
    low: &Bound<'_, PyAny>,
    close: &Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    let o = to_f64_slice(open)?;
    let h = to_f64_slice(high)?;
    let l = to_f64_slice(low)?;
    let c = to_f64_slice(close)?;
    let (ho, hh, hl, hc) = tf::heikin_ashi(&o, &h, &l, &c);
    to_py_tuple_lists(py, vec![ho, hh, hl, hc])
}

// =============================================================================
// Utility Kernels
// =============================================================================

#[pyfunction]
#[pyo3(signature = (entry, exit, initial=false))]
fn ts_latch(
    py: Python<'_>,
    entry: &Bound<'_, PyAny>,
    exit: &Bound<'_, PyAny>,
    initial: bool,
) -> PyResult<Py<PyAny>> {
    let en = to_bool_slice(entry)?;
    let ex = to_bool_slice(exit)?;
    to_py_bool_list(py, util::ts_latch(&en, &ex, initial))
}

// =============================================================================
// Submodule Registration
// =============================================================================

/// Calls `func(*args, **kwargs)` in **panel mode**: the whole panel goes to Polars in one call
/// per kernel, and window functions run `.over(symbol)` with the symbol segments of the given
/// `lengths` (rows of one symbol are consecutive). Kernels called by `func` on this thread see
/// the segmentation; it is restored when `func` returns.
#[pyfunction]
#[pyo3(signature = (lengths, func, *args, **kwargs))]
fn with_segments(
    lengths: Vec<usize>,
    func: &Bound<'_, PyAny>,
    args: &Bound<'_, PyTuple>,
    kwargs: Option<&Bound<'_, PyDict>>,
) -> PyResult<Py<PyAny>> {
    let mut result: Option<PyResult<Bound<'_, PyAny>>> = None;
    vt_frame::indicators::with_segments(lengths, || {
        result = Some(func.call(args, kwargs));
    });
    match result {
        Some(r) => r.map(Bound::unbind),
        None => Err(pyo3::exceptions::PyRuntimeError::new_err(
            "with_segments did not run the function",
        )),
    }
}

/// A Python value as an operator parameter.
fn to_value(obj: &Bound<'_, PyAny>) -> PyResult<vt_frame::ta::dispatch::Value> {
    use vt_frame::ta::dispatch::Value;
    if obj.is_none() {
        return Ok(Value::Null);
    }
    if let Ok(b) = obj.cast::<pyo3::types::PyBool>() {
        return Ok(Value::Bool(b.is_true()));
    }
    if let Ok(i) = obj.extract::<i64>() {
        return Ok(Value::Int(i));
    }
    if let Ok(f) = obj.extract::<f64>() {
        return Ok(Value::Float(f));
    }
    if let Ok(t) = obj.extract::<String>() {
        return Ok(Value::Text(t));
    }
    Err(pyo3::exceptions::PyTypeError::new_err(format!(
        "an operator parameter must be a number, bool, str or None, got {}. Pass plain values.",
        obj.get_type().name()?
    )))
}

/// Runs the operator `name` on Series `inputs` with keyword parameters `params` (defaults
/// applied) and returns one Series per output. The GIL is released while Polars runs.
#[pyfunction]
#[pyo3(signature = (name, inputs, params=None))]
fn call(
    py: Python<'_>,
    name: &str,
    inputs: Vec<PyRef<'_, PySeries>>,
    params: Option<&Bound<'_, PyDict>>,
) -> PyResult<Vec<PySeries>> {
    let series: Vec<vt_frame::Series> = inputs.iter().map(|s| s.0.clone()).collect();
    let mut given = Vec::new();
    if let Some(dict) = params {
        for (key, value) in dict.iter() {
            given.push((key.extract::<String>()?, to_value(&value)?));
        }
    }
    let name = name.to_owned();
    let out = py
        .detach(move || {
            let refs: Vec<&vt_frame::Series> = series.iter().collect();
            vt_frame::ta::dispatch::call(&name, &refs, given)
        })
        .map_err(PyVt::from)?;
    Ok(out.into_iter().map(PySeries).collect())
}

/// Metadata of every built-in operator (`name`, `kind`, `memory`, `tier`, `outputs`, `forward`),
/// from the Rust registry (Spec 05, section 3).
#[pyfunction]
fn list_operators(py: Python<'_>) -> PyResult<Py<PyAny>> {
    let rows = PyList::empty(py);
    for info in vt_frame::ta::list_operators() {
        let row = PyDict::new(py);
        row.set_item("name", info.name)?;
        row.set_item("kind", info.kind.as_str())?;
        row.set_item("memory", info.memory.as_str())?;
        row.set_item("tier", info.tier as u8)?;
        row.set_item("outputs", info.outputs.to_vec())?;
        row.set_item("forward", info.forward)?;
        if let Some(spec) = vt_frame::ta::dispatch::spec(info.name) {
            use vt_frame::ta::dispatch::{Default, Kind};
            row.set_item("inputs", spec.inputs.to_vec())?;
            row.set_item("summary", spec.summary)?;
            row.set_item("doc", spec.doc)?;
            let params = PyList::empty(py);
            for p in spec.params {
                let item = PyDict::new(py);
                item.set_item("name", p.name)?;
                let kind = match p.kind {
                    Kind::Usize => "int",
                    Kind::F64 => "float",
                    Kind::Bool => "bool",
                    Kind::Text => "str",
                    Kind::OptF64 => "float | None",
                };
                item.set_item("type", kind)?;
                item.set_item("required", matches!(p.default, Default::Required))?;
                match p.default {
                    Default::Required | Default::Null => item.set_item("default", py.None())?,
                    Default::Bool(b) => item.set_item("default", b)?,
                    Default::Int(i) => item.set_item("default", i)?,
                    Default::Float(f) => item.set_item("default", f)?,
                    Default::Text(t) => item.set_item("default", t)?,
                }
                params.append(item)?;
            }
            row.set_item("params", params)?;
        }
        rows.append(row)?;
    }
    Ok(rows.into_any().unbind())
}

/// The blocked method names and their advice (Spec 04, section 8).
#[pyfunction]
pub fn blocked_methods(py: Python<'_>) -> PyResult<Py<PyAny>> {
    let out = PyDict::new(py);
    for name in vt_frame::blocked::NAMES {
        if let Some(advice) = vt_frame::blocked::advice(name) {
            out.set_item(*name, advice)?;
        }
    }
    Ok(out.into_any().unbind())
}

pub fn register(py: Python<'_>, parent: &Bound<'_, PyModule>) -> PyResult<()> {
    let m = PyModule::new(py, "ta")?;
    m.add_function(wrap_pyfunction!(with_segments, &m)?)?;
    m.add_function(wrap_pyfunction!(list_operators, &m)?)?;
    m.add_function(wrap_pyfunction!(call, &m)?)?;
    m.add_function(wrap_pyfunction!(blocked_methods, &m)?)?;

    // Trend
    m.add_function(wrap_pyfunction!(sma, &m)?)?;
    m.add_function(wrap_pyfunction!(ema, &m)?)?;
    m.add_function(wrap_pyfunction!(wma, &m)?)?;
    m.add_function(wrap_pyfunction!(dema, &m)?)?;
    m.add_function(wrap_pyfunction!(tema, &m)?)?;
    m.add_function(wrap_pyfunction!(trima, &m)?)?;
    m.add_function(wrap_pyfunction!(hma, &m)?)?;
    m.add_function(wrap_pyfunction!(zlema, &m)?)?;
    m.add_function(wrap_pyfunction!(t3, &m)?)?;
    m.add_function(wrap_pyfunction!(alma, &m)?)?;
    m.add_function(wrap_pyfunction!(kama, &m)?)?;
    m.add_function(wrap_pyfunction!(bollinger, &m)?)?;
    m.add_function(wrap_pyfunction!(donchian, &m)?)?;
    m.add_function(wrap_pyfunction!(keltner, &m)?)?;
    m.add_function(wrap_pyfunction!(supertrend, &m)?)?;
    m.add_function(wrap_pyfunction!(psar, &m)?)?;
    m.add_function(wrap_pyfunction!(ichimoku, &m)?)?;
    m.add_function(wrap_pyfunction!(atr_bands, &m)?)?;
    m.add_function(wrap_pyfunction!(chande_kroll_stop, &m)?)?;

    // Momentum
    m.add_function(wrap_pyfunction!(rsi, &m)?)?;
    m.add_function(wrap_pyfunction!(macd, &m)?)?;
    m.add_function(wrap_pyfunction!(roc, &m)?)?;
    m.add_function(wrap_pyfunction!(mom, &m)?)?;
    m.add_function(wrap_pyfunction!(stoch, &m)?)?;
    m.add_function(wrap_pyfunction!(stoch_fast, &m)?)?;
    m.add_function(wrap_pyfunction!(stoch_rsi, &m)?)?;
    m.add_function(wrap_pyfunction!(willr, &m)?)?;
    m.add_function(wrap_pyfunction!(cci, &m)?)?;
    m.add_function(wrap_pyfunction!(adx_suite, &m)?)?;
    m.add_function(wrap_pyfunction!(adx, &m)?)?;
    m.add_function(wrap_pyfunction!(adxr, &m)?)?;
    m.add_function(wrap_pyfunction!(aroon, &m)?)?;
    m.add_function(wrap_pyfunction!(aroon_osc, &m)?)?;
    m.add_function(wrap_pyfunction!(ppo, &m)?)?;
    m.add_function(wrap_pyfunction!(apo, &m)?)?;
    m.add_function(wrap_pyfunction!(trix, &m)?)?;
    m.add_function(wrap_pyfunction!(cmo, &m)?)?;
    m.add_function(wrap_pyfunction!(tsi, &m)?)?;
    m.add_function(wrap_pyfunction!(ultimate_osc, &m)?)?;
    m.add_function(wrap_pyfunction!(awesome_osc, &m)?)?;
    m.add_function(wrap_pyfunction!(vortex, &m)?)?;
    m.add_function(wrap_pyfunction!(choppiness, &m)?)?;
    m.add_function(wrap_pyfunction!(elder_ray, &m)?)?;
    m.add_function(wrap_pyfunction!(bop, &m)?)?;
    m.add_function(wrap_pyfunction!(coppock, &m)?)?;
    m.add_function(wrap_pyfunction!(squeeze, &m)?)?;

    // Volatility
    m.add_function(wrap_pyfunction!(trange, &m)?)?;
    m.add_function(wrap_pyfunction!(atr, &m)?)?;
    m.add_function(wrap_pyfunction!(natr, &m)?)?;
    m.add_function(wrap_pyfunction!(realized_vol, &m)?)?;
    m.add_function(wrap_pyfunction!(parkinson, &m)?)?;
    m.add_function(wrap_pyfunction!(garman_klass, &m)?)?;
    m.add_function(wrap_pyfunction!(rogers_satchell, &m)?)?;
    m.add_function(wrap_pyfunction!(yang_zhang, &m)?)?;
    m.add_function(wrap_pyfunction!(chaikin_vol, &m)?)?;
    m.add_function(wrap_pyfunction!(ulcer_index, &m)?)?;
    m.add_function(wrap_pyfunction!(mass_index, &m)?)?;

    // Volume
    m.add_function(wrap_pyfunction!(obv, &m)?)?;
    m.add_function(wrap_pyfunction!(vwma, &m)?)?;
    m.add_function(wrap_pyfunction!(mfi, &m)?)?;
    m.add_function(wrap_pyfunction!(cmf, &m)?)?;
    m.add_function(wrap_pyfunction!(addv, &m)?)?;
    m.add_function(wrap_pyfunction!(amihud, &m)?)?;
    m.add_function(wrap_pyfunction!(ad, &m)?)?;
    m.add_function(wrap_pyfunction!(adosc, &m)?)?;
    m.add_function(wrap_pyfunction!(pvt, &m)?)?;
    m.add_function(wrap_pyfunction!(force_index, &m)?)?;
    m.add_function(wrap_pyfunction!(volume_osc, &m)?)?;
    m.add_function(wrap_pyfunction!(eom, &m)?)?;
    m.add_function(wrap_pyfunction!(vwap, &m)?)?;
    m.add_function(wrap_pyfunction!(anchored_vwap, &m)?)?;

    // Stats
    m.add_function(wrap_pyfunction!(sum, &m)?)?;
    m.add_function(wrap_pyfunction!(var, &m)?)?;
    m.add_function(wrap_pyfunction!(py_std, &m)?)?;
    m.add_function(wrap_pyfunction!(min, &m)?)?;
    m.add_function(wrap_pyfunction!(max, &m)?)?;
    m.add_function(wrap_pyfunction!(median, &m)?)?;
    m.add_function(wrap_pyfunction!(argmax, &m)?)?;
    m.add_function(wrap_pyfunction!(argmin, &m)?)?;
    m.add_function(wrap_pyfunction!(quantile, &m)?)?;
    m.add_function(wrap_pyfunction!(rank, &m)?)?;
    m.add_function(wrap_pyfunction!(zscore, &m)?)?;
    m.add_function(wrap_pyfunction!(skew, &m)?)?;
    m.add_function(wrap_pyfunction!(kurtosis, &m)?)?;
    m.add_function(wrap_pyfunction!(corr, &m)?)?;
    m.add_function(wrap_pyfunction!(cov, &m)?)?;
    m.add_function(wrap_pyfunction!(beta, &m)?)?;
    m.add_function(wrap_pyfunction!(decay_linear, &m)?)?;
    m.add_function(wrap_pyfunction!(delay, &m)?)?;
    m.add_function(wrap_pyfunction!(delta, &m)?)?;
    m.add_function(wrap_pyfunction!(spearman, &m)?)?;
    m.add_function(wrap_pyfunction!(mad, &m)?)?;
    m.add_function(wrap_pyfunction!(sem, &m)?)?;
    m.add_function(wrap_pyfunction!(winsorize, &m)?)?;
    m.add_function(wrap_pyfunction!(linear_regression, &m)?)?;
    m.add_function(wrap_pyfunction!(tsf, &m)?)?;
    m.add_function(wrap_pyfunction!(sharpe, &m)?)?;
    m.add_function(wrap_pyfunction!(sortino, &m)?)?;

    // Candlestick
    m.add_function(wrap_pyfunction!(cdl_doji, &m)?)?;
    m.add_function(wrap_pyfunction!(cdl_hammer, &m)?)?;
    m.add_function(wrap_pyfunction!(cdl_hangingman, &m)?)?;
    m.add_function(wrap_pyfunction!(cdl_shootingstar, &m)?)?;
    m.add_function(wrap_pyfunction!(cdl_invertedhammer, &m)?)?;
    m.add_function(wrap_pyfunction!(cdl_engulfing, &m)?)?;
    m.add_function(wrap_pyfunction!(cdl_harami, &m)?)?;
    m.add_function(wrap_pyfunction!(cdl_morningstar, &m)?)?;
    m.add_function(wrap_pyfunction!(cdl_eveningstar, &m)?)?;
    m.add_function(wrap_pyfunction!(cdl_piercing, &m)?)?;
    m.add_function(wrap_pyfunction!(cdl_darkcloudcover, &m)?)?;
    m.add_function(wrap_pyfunction!(cdl_marubozu, &m)?)?;
    m.add_function(wrap_pyfunction!(cdl_3whitesoldiers, &m)?)?;
    m.add_function(wrap_pyfunction!(cdl_3blackcrows, &m)?)?;

    // Transforms
    m.add_function(wrap_pyfunction!(returns, &m)?)?;
    m.add_function(wrap_pyfunction!(log_returns, &m)?)?;
    m.add_function(wrap_pyfunction!(typical_price, &m)?)?;
    m.add_function(wrap_pyfunction!(median_price, &m)?)?;
    m.add_function(wrap_pyfunction!(weighted_close, &m)?)?;
    m.add_function(wrap_pyfunction!(average_price, &m)?)?;
    m.add_function(wrap_pyfunction!(log, &m)?)?;
    m.add_function(wrap_pyfunction!(pct_change, &m)?)?;
    m.add_function(wrap_pyfunction!(diff, &m)?)?;
    m.add_function(wrap_pyfunction!(clip, &m)?)?;
    m.add_function(wrap_pyfunction!(scale, &m)?)?;
    m.add_function(wrap_pyfunction!(heikin_ashi, &m)?)?;

    // Utility
    m.add_function(wrap_pyfunction!(ts_latch, &m)?)?;

    parent.add_submodule(&m)?;
    let modules = py.import("sys")?.getattr("modules")?;
    modules.set_item("vector_trading._core.ta", &m)?;
    Ok(())
}
