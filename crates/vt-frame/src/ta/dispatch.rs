//! Table-driven calling convention of the operators: every built-in `ta` operator by name, with
//! its input Series, its parameters (name, type, default) and a function that runs it.
//!
//! The Python binding builds `ta.ts_ema(x, span=20)` and friends from this table, so the
//! signatures, defaults and documentation are declared once, here. `tests` below call every
//! operator through the table.

#![allow(missing_docs, unused_variables)]

use std::collections::BTreeMap;

use vt_core::error::{VtError, VtResult};

use super::*;
use crate::series::Series;

/// The default of a parameter.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Default {
    /// No default: the caller must pass it (for example `periods_per_year`).
    Required,
    /// `None`.
    Null,
    /// A boolean.
    Bool(bool),
    /// An integer.
    Int(i64),
    /// A float.
    Float(f64),
    /// Text.
    Text(&'static str),
}

/// The type of a parameter.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    /// A non-negative whole number (a window or a period).
    Usize,
    /// A float.
    F64,
    /// A boolean.
    Bool,
    /// Text.
    Text,
    /// A float or `None`.
    OptF64,
}

/// One parameter of an operator.
#[derive(Debug, Clone, Copy)]
pub struct ParamSpec {
    pub name: &'static str,
    pub kind: Kind,
    pub default: Default,
}

/// A parameter value passed by the caller.
#[derive(Debug, Clone, PartialEq)]
pub enum Value {
    Int(i64),
    Float(f64),
    Bool(bool),
    Text(String),
    Null,
}

/// One operator: how to call it.
pub struct OperatorSpec {
    pub name: &'static str,
    /// Names of the input Series, in call order.
    pub inputs: &'static [&'static str],
    pub params: &'static [ParamSpec],
    /// The first line of the documentation.
    pub summary: &'static str,
    /// The full documentation.
    pub doc: &'static str,
    /// Runs the operator on `inputs` with resolved parameters; one Series per output.
    pub run: fn(&[&Series], &Params) -> VtResult<Vec<Series>>,
}

/// Parameters with every default applied.
#[derive(Debug, Clone)]
pub struct Params {
    operator: &'static str,
    values: BTreeMap<&'static str, Value>,
}

fn bad(operator: &str, name: &str, wanted: &str, got: &Value) -> VtError {
    VtError::config(format!(
        "{operator}() parameter '{name}' must be {wanted}, got {got:?}. Pass {wanted} for '{name}'."
    ))
}

impl Params {
    /// Applies the defaults of `spec` to `given`; rejects unknown names and missing required ones.
    pub fn resolve(spec: &OperatorSpec, given: Vec<(String, Value)>) -> VtResult<Params> {
        let mut given: BTreeMap<String, Value> = given.into_iter().collect();
        let mut values = BTreeMap::new();
        for p in spec.params {
            let value = match (given.remove(p.name), p.default) {
                (Some(v), _) => v,
                (None, Default::Required) => {
                    return Err(VtError::config(format!(
                        "{}() needs the keyword '{}'. Pass {}=... explicitly; the library never \
                         guesses it.",
                        spec.name, p.name, p.name
                    )))
                }
                (None, Default::Null) => Value::Null,
                (None, Default::Bool(b)) => Value::Bool(b),
                (None, Default::Int(i)) => Value::Int(i),
                (None, Default::Float(f)) => Value::Float(f),
                (None, Default::Text(t)) => Value::Text(t.to_owned()),
            };
            values.insert(p.name, value);
        }
        if let Some(unknown) = given.keys().next() {
            let known: Vec<&str> = spec.params.iter().map(|p| p.name).collect();
            return Err(VtError::config(format!(
                "{}() got an unknown parameter '{unknown}'. Its parameters are: {}.",
                spec.name,
                if known.is_empty() {
                    "none".to_owned()
                } else {
                    known.join(", ")
                }
            )));
        }
        Ok(Params {
            operator: spec.name,
            values,
        })
    }

    fn get(&self, name: &str) -> VtResult<&Value> {
        self.values.get(name).ok_or_else(|| {
            VtError::internal(format!("{}() has no parameter '{name}'.", self.operator))
        })
    }

    pub fn usize(&self, name: &str) -> VtResult<usize> {
        match self.get(name)? {
            Value::Int(i) if *i >= 0 => Ok(*i as usize),
            Value::Float(f) if *f >= 0.0 && f.fract() == 0.0 => Ok(*f as usize),
            other => Err(bad(self.operator, name, "a whole number >= 0", other)),
        }
    }

    pub fn f64(&self, name: &str) -> VtResult<f64> {
        match self.get(name)? {
            Value::Int(i) => Ok(*i as f64),
            Value::Float(f) if f.is_finite() => Ok(*f),
            other => Err(bad(self.operator, name, "a finite number", other)),
        }
    }

    pub fn opt_f64(&self, name: &str) -> VtResult<Option<f64>> {
        match self.get(name)? {
            Value::Null => Ok(None),
            _ => self.f64(name).map(Some),
        }
    }

    pub fn bool(&self, name: &str) -> VtResult<bool> {
        match self.get(name)? {
            Value::Bool(b) => Ok(*b),
            other => Err(bad(self.operator, name, "true or false", other)),
        }
    }

    pub fn text(&self, name: &str) -> VtResult<&str> {
        match self.get(name)? {
            Value::Text(t) => Ok(t),
            other => Err(bad(self.operator, name, "text", other)),
        }
    }
}

/// The `index`-th input Series, or a three-part error.
fn inp<'a>(s: &[&'a Series], index: usize) -> VtResult<&'a Series> {
    s.get(index).copied().ok_or_else(|| {
        VtError::config(format!(
            "an operator needs {} input Series, got {}. Pass every input Series positionally.",
            index + 1,
            s.len()
        ))
    })
}

/// Anything an operator returns, as a list of Series.
pub trait Outputs {
    fn into_series(self) -> Vec<Series>;
}
impl Outputs for Series {
    fn into_series(self) -> Vec<Series> {
        vec![self]
    }
}
impl Outputs for (Series, Series) {
    fn into_series(self) -> Vec<Series> {
        vec![self.0, self.1]
    }
}
impl Outputs for (Series, Series, Series) {
    fn into_series(self) -> Vec<Series> {
        vec![self.0, self.1, self.2]
    }
}
impl Outputs for (Series, Series, Series, Series) {
    fn into_series(self) -> Vec<Series> {
        vec![self.0, self.1, self.2, self.3]
    }
}
impl Outputs for (Series, Series, Series, Series, Series) {
    fn into_series(self) -> Vec<Series> {
        vec![self.0, self.1, self.2, self.3, self.4]
    }
}

fn run_cdl_3blackcrows(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cdl_3blackcrows(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, inp(s, 3)?).map(Outputs::into_series)
}

fn run_cdl_3whitesoldiers(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cdl_3whitesoldiers(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, inp(s, 3)?).map(Outputs::into_series)
}

fn run_cdl_darkcloudcover(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cdl_darkcloudcover(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, inp(s, 3)?).map(Outputs::into_series)
}

fn run_cdl_doji(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cdl_doji(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, inp(s, 3)?).map(Outputs::into_series)
}

fn run_cdl_engulfing(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cdl_engulfing(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, inp(s, 3)?).map(Outputs::into_series)
}

fn run_cdl_eveningstar(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cdl_eveningstar(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, inp(s, 3)?).map(Outputs::into_series)
}

fn run_cdl_hammer(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cdl_hammer(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, inp(s, 3)?).map(Outputs::into_series)
}

fn run_cdl_hangingman(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cdl_hangingman(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, inp(s, 3)?).map(Outputs::into_series)
}

fn run_cdl_harami(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cdl_harami(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, inp(s, 3)?).map(Outputs::into_series)
}

fn run_cdl_invertedhammer(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cdl_invertedhammer(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, inp(s, 3)?).map(Outputs::into_series)
}

fn run_cdl_marubozu(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cdl_marubozu(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, inp(s, 3)?).map(Outputs::into_series)
}

fn run_cdl_morningstar(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cdl_morningstar(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, inp(s, 3)?).map(Outputs::into_series)
}

fn run_cdl_piercing(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cdl_piercing(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, inp(s, 3)?).map(Outputs::into_series)
}

fn run_cdl_shootingstar(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cdl_shootingstar(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, inp(s, 3)?).map(Outputs::into_series)
}

fn run_cs_count(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cs_count(inp(s, 0)?).map(Outputs::into_series)
}

fn run_cs_demean(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cs_demean(inp(s, 0)?).map(Outputs::into_series)
}

fn run_cs_max(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cs_max(inp(s, 0)?).map(Outputs::into_series)
}

fn run_cs_mean(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cs_mean(inp(s, 0)?).map(Outputs::into_series)
}

fn run_cs_min(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cs_min(inp(s, 0)?).map(Outputs::into_series)
}

fn run_cs_neutralize(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cs_neutralize(inp(s, 0)?, inp(s, 1)?).map(Outputs::into_series)
}

fn run_cs_quantile(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cs_quantile(inp(s, 0)?, p.usize("buckets")?).map(Outputs::into_series)
}

fn run_cs_rank(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cs_rank(inp(s, 0)?, p.bool("pct")?).map(Outputs::into_series)
}

fn run_cs_scale(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cs_scale(inp(s, 0)?, p.f64("target_gross")?).map(Outputs::into_series)
}

fn run_cs_std(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cs_std(inp(s, 0)?).map(Outputs::into_series)
}

fn run_cs_sum(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cs_sum(inp(s, 0)?).map(Outputs::into_series)
}

fn run_cs_top_bottom(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cs_top_bottom(inp(s, 0)?, p.f64("top_pct")?, p.f64("bottom_pct")?).map(Outputs::into_series)
}

fn run_cs_top_n(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cs_top_n(inp(s, 0)?, p.usize("n")?).map(Outputs::into_series)
}

fn run_cs_weight_cap(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cs_weight_cap(inp(s, 0)?, p.f64("max_weight")?).map(Outputs::into_series)
}

fn run_cs_winsorize(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cs_winsorize(inp(s, 0)?, p.f64("lower")?, p.f64("upper")?).map(Outputs::into_series)
}

fn run_cs_zscore(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    cs_zscore(inp(s, 0)?).map(Outputs::into_series)
}

fn run_if_else(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    if_else(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?).map(Outputs::into_series)
}

fn run_ref(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ref_(inp(s, 0)?, p.text("symbol")?).map(Outputs::into_series)
}

fn run_session_start(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    session_start(inp(s, 0)?).map(Outputs::into_series)
}

fn run_tf_average_price(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    tf_average_price(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, inp(s, 3)?).map(Outputs::into_series)
}

fn run_tf_clip(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    tf_clip(inp(s, 0)?, p.opt_f64("lower")?, p.opt_f64("upper")?).map(Outputs::into_series)
}

fn run_tf_diff(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    tf_diff(inp(s, 0)?, p.usize("periods")?).map(Outputs::into_series)
}

fn run_tf_heikin_ashi(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    tf_heikin_ashi(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, inp(s, 3)?).map(Outputs::into_series)
}

fn run_tf_log(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    tf_log(inp(s, 0)?).map(Outputs::into_series)
}

fn run_tf_log_returns(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    tf_log_returns(inp(s, 0)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_tf_median_price(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    tf_median_price(inp(s, 0)?, inp(s, 1)?).map(Outputs::into_series)
}

fn run_tf_pct_change(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    tf_pct_change(inp(s, 0)?, p.usize("periods")?).map(Outputs::into_series)
}

fn run_tf_returns(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    tf_returns(inp(s, 0)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_tf_scale(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    tf_scale(inp(s, 0)?, p.f64("min_val")?, p.f64("max_val")?).map(Outputs::into_series)
}

fn run_tf_typical_price(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    tf_typical_price(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?).map(Outputs::into_series)
}

fn run_tf_weighted_close(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    tf_weighted_close(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?).map(Outputs::into_series)
}

fn run_ts_ad(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_ad(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, inp(s, 3)?).map(Outputs::into_series)
}

fn run_ts_addv(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_addv(inp(s, 0)?, inp(s, 1)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_adosc(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_adosc(
        inp(s, 0)?,
        inp(s, 1)?,
        inp(s, 2)?,
        inp(s, 3)?,
        p.usize("fast")?,
        p.usize("slow")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_adx(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_adx(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_ts_adxr(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_adxr(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_ts_alma(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_alma(
        inp(s, 0)?,
        p.usize("window")?,
        p.f64("offset")?,
        p.f64("sigma")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_amihud(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_amihud(inp(s, 0)?, inp(s, 1)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_anchored_vwap(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_anchored_vwap(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, inp(s, 3)?, inp(s, 4)?)
        .map(Outputs::into_series)
}

fn run_ts_apo(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_apo(inp(s, 0)?, p.usize("fast")?, p.usize("slow")?).map(Outputs::into_series)
}

fn run_ts_argmax(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_argmax(inp(s, 0)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_argmin(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_argmin(inp(s, 0)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_aroon(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_aroon(inp(s, 0)?, inp(s, 1)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_ts_aroon_osc(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_aroon_osc(inp(s, 0)?, inp(s, 1)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_ts_atr(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_atr(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_ts_atr_bands(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_atr_bands(
        inp(s, 0)?,
        inp(s, 1)?,
        inp(s, 2)?,
        p.usize("window")?,
        p.f64("mult")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_awesome_osc(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_awesome_osc(inp(s, 0)?, inp(s, 1)?, p.usize("fast")?, p.usize("slow")?)
        .map(Outputs::into_series)
}

fn run_ts_beta(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_beta(inp(s, 0)?, inp(s, 1)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_bollinger(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_bollinger(inp(s, 0)?, p.usize("window")?, p.f64("k")?, 0usize).map(Outputs::into_series)
}

fn run_ts_bop(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_bop(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, inp(s, 3)?).map(Outputs::into_series)
}

fn run_ts_cci(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_cci(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_ts_chaikin_vol(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_chaikin_vol(
        inp(s, 0)?,
        inp(s, 1)?,
        p.usize("period")?,
        p.usize("change_period")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_chande_kroll_stop(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_chande_kroll_stop(
        inp(s, 0)?,
        inp(s, 1)?,
        inp(s, 2)?,
        p.usize("p")?,
        p.f64("x")?,
        p.usize("q")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_choppiness(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_choppiness(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_ts_cmf(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_cmf(
        inp(s, 0)?,
        inp(s, 1)?,
        inp(s, 2)?,
        inp(s, 3)?,
        p.usize("period")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_cmo(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_cmo(inp(s, 0)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_ts_coppock(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_coppock(
        inp(s, 0)?,
        p.usize("wma_period")?,
        p.usize("fast_roc")?,
        p.usize("slow_roc")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_corr(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_corr(inp(s, 0)?, inp(s, 1)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_cov(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_cov(inp(s, 0)?, inp(s, 1)?, p.usize("window")?, p.usize("ddof")?).map(Outputs::into_series)
}

fn run_ts_decay_linear(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_decay_linear(inp(s, 0)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_delay(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_delay(inp(s, 0)?, p.usize("periods")?).map(Outputs::into_series)
}

fn run_ts_delta(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_delta(inp(s, 0)?, p.usize("periods")?).map(Outputs::into_series)
}

fn run_ts_dema(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_dema(inp(s, 0)?, p.usize("span")?).map(Outputs::into_series)
}

fn run_ts_donchian(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_donchian(inp(s, 0)?, inp(s, 1)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_dx(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_dx(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_ts_elder_ray(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_elder_ray(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, p.usize("span")?).map(Outputs::into_series)
}

fn run_ts_ema(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_ema(inp(s, 0)?, p.usize("span")?).map(Outputs::into_series)
}

fn run_ts_eom(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_eom(
        inp(s, 0)?,
        inp(s, 1)?,
        inp(s, 2)?,
        p.usize("window")?,
        p.f64("divisor")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_force_index(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_force_index(inp(s, 0)?, inp(s, 1)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_ts_garman_klass(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_garman_klass(
        inp(s, 0)?,
        inp(s, 1)?,
        inp(s, 2)?,
        inp(s, 3)?,
        p.usize("window")?,
        p.f64("periods_per_year")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_hma(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_hma(inp(s, 0)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_ichimoku(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_ichimoku(
        inp(s, 0)?,
        inp(s, 1)?,
        p.usize("tenkan_period")?,
        p.usize("kijun_period")?,
        p.usize("senkou_b_period")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_kama(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_kama(
        inp(s, 0)?,
        p.usize("period")?,
        p.usize("fast_span")?,
        p.usize("slow_span")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_keltner(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_keltner(
        inp(s, 0)?,
        inp(s, 1)?,
        inp(s, 2)?,
        p.usize("span")?,
        p.usize("atr_period")?,
        p.f64("mult")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_kurtosis(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_kurtosis(inp(s, 0)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_latch(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_latch(inp(s, 0)?, inp(s, 1)?, p.bool("initial")?).map(Outputs::into_series)
}

fn run_ts_linear_regression(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_linear_regression(inp(s, 0)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_macd(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_macd(
        inp(s, 0)?,
        p.usize("fast")?,
        p.usize("slow")?,
        p.usize("signal")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_mad(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_mad(inp(s, 0)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_mass_index(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_mass_index(inp(s, 0)?, inp(s, 1)?, p.usize("fast")?, p.usize("slow")?)
        .map(Outputs::into_series)
}

fn run_ts_max(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_max(inp(s, 0)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_median(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_median(inp(s, 0)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_mfi(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_mfi(
        inp(s, 0)?,
        inp(s, 1)?,
        inp(s, 2)?,
        inp(s, 3)?,
        p.usize("period")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_min(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_min(inp(s, 0)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_minus_di(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_minus_di(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_ts_minus_dm(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_minus_dm(inp(s, 0)?, inp(s, 1)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_ts_mom(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_mom(inp(s, 0)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_ts_natr(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_natr(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_ts_obv(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_obv(inp(s, 0)?, inp(s, 1)?).map(Outputs::into_series)
}

fn run_ts_parkinson(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_parkinson(
        inp(s, 0)?,
        inp(s, 1)?,
        p.usize("window")?,
        p.f64("periods_per_year")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_plus_di(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_plus_di(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_ts_plus_dm(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_plus_dm(inp(s, 0)?, inp(s, 1)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_ts_ppo(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_ppo(inp(s, 0)?, p.usize("fast")?, p.usize("slow")?).map(Outputs::into_series)
}

fn run_ts_psar(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_psar(inp(s, 0)?, inp(s, 1)?, p.f64("af_step")?, p.f64("af_max")?).map(Outputs::into_series)
}

fn run_ts_pvt(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_pvt(inp(s, 0)?, inp(s, 1)?).map(Outputs::into_series)
}

fn run_ts_quantile(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_quantile(inp(s, 0)?, p.usize("window")?, p.f64("q")?).map(Outputs::into_series)
}

fn run_ts_rank(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_rank(inp(s, 0)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_realized_vol(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_realized_vol(inp(s, 0)?, p.usize("window")?, p.f64("periods_per_year")?)
        .map(Outputs::into_series)
}

fn run_ts_roc(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_roc(inp(s, 0)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_ts_rogers_satchell(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_rogers_satchell(
        inp(s, 0)?,
        inp(s, 1)?,
        inp(s, 2)?,
        inp(s, 3)?,
        p.usize("window")?,
        p.f64("periods_per_year")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_rsi(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_rsi(inp(s, 0)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_ts_sem(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_sem(inp(s, 0)?, p.usize("window")?, 1usize).map(Outputs::into_series)
}

fn run_ts_sharpe(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_sharpe(
        inp(s, 0)?,
        p.usize("window")?,
        p.f64("periods_per_year")?,
        p.f64("rf")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_skew(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_skew(inp(s, 0)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_sma(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_sma(inp(s, 0)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_sortino(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_sortino(
        inp(s, 0)?,
        p.usize("window")?,
        p.f64("periods_per_year")?,
        p.f64("rf")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_spearman(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_spearman(inp(s, 0)?, inp(s, 1)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_squeeze(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_squeeze(
        inp(s, 0)?,
        inp(s, 1)?,
        inp(s, 2)?,
        p.usize("bb_window")?,
        p.f64("bb_mult")?,
        p.usize("kc_span")?,
        p.f64("kc_mult")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_std(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_std(inp(s, 0)?, p.usize("window")?, p.usize("ddof")?).map(Outputs::into_series)
}

fn run_ts_stoch(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_stoch(
        inp(s, 0)?,
        inp(s, 1)?,
        inp(s, 2)?,
        p.usize("k_period")?,
        p.usize("k_smooth")?,
        p.usize("d_smooth")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_stoch_fast(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_stoch_fast(
        inp(s, 0)?,
        inp(s, 1)?,
        inp(s, 2)?,
        p.usize("k_period")?,
        p.usize("d_smooth")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_stoch_rsi(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_stoch_rsi(
        inp(s, 0)?,
        p.usize("period")?,
        p.usize("fastk_period")?,
        p.usize("fastd_period")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_sum(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_sum(inp(s, 0)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_supertrend(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_supertrend(
        inp(s, 0)?,
        inp(s, 1)?,
        inp(s, 2)?,
        p.usize("period")?,
        p.f64("multiplier")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_t3(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_t3(inp(s, 0)?, p.usize("span")?, p.f64("vfactor")?).map(Outputs::into_series)
}

fn run_ts_tema(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_tema(inp(s, 0)?, p.usize("span")?).map(Outputs::into_series)
}

fn run_ts_trange(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_trange(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?).map(Outputs::into_series)
}

fn run_ts_trima(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_trima(inp(s, 0)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_trix(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_trix(inp(s, 0)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_ts_tsf(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_tsf(inp(s, 0)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_tsi(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_tsi(inp(s, 0)?, p.usize("slow")?, p.usize("fast")?).map(Outputs::into_series)
}

fn run_ts_ulcer_index(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_ulcer_index(inp(s, 0)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_ultimate_osc(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_ultimate_osc(
        inp(s, 0)?,
        inp(s, 1)?,
        inp(s, 2)?,
        p.usize("period1")?,
        p.usize("period2")?,
        p.usize("period3")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_var(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_var(inp(s, 0)?, p.usize("window")?, p.usize("ddof")?).map(Outputs::into_series)
}

fn run_ts_volume_osc(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_volume_osc(inp(s, 0)?, p.usize("fast")?, p.usize("slow")?).map(Outputs::into_series)
}

fn run_ts_vortex(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_vortex(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_ts_vwap(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_vwap(
        inp(s, 0)?,
        inp(s, 1)?,
        inp(s, 2)?,
        inp(s, 3)?,
        p.usize("window")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_vwma(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_vwma(inp(s, 0)?, inp(s, 1)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_willr(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_willr(inp(s, 0)?, inp(s, 1)?, inp(s, 2)?, p.usize("period")?).map(Outputs::into_series)
}

fn run_ts_winsorize(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_winsorize(
        inp(s, 0)?,
        p.usize("window")?,
        p.f64("lower")?,
        p.f64("upper")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_wma(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_wma(inp(s, 0)?, p.usize("window")?).map(Outputs::into_series)
}

fn run_ts_yang_zhang(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_yang_zhang(
        inp(s, 0)?,
        inp(s, 1)?,
        inp(s, 2)?,
        inp(s, 3)?,
        p.usize("window")?,
        p.f64("periods_per_year")?,
    )
    .map(Outputs::into_series)
}

fn run_ts_zlema(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_zlema(inp(s, 0)?, p.usize("span")?).map(Outputs::into_series)
}

fn run_ts_zscore(s: &[&Series], p: &Params) -> VtResult<Vec<Series>> {
    ts_zscore(inp(s, 0)?, p.usize("window")?, p.usize("ddof")?).map(Outputs::into_series)
}

/// Every built-in operator, sorted by name.
pub static SPECS: &[OperatorSpec] = &[
    OperatorSpec {
        name: "cdl_3blackcrows",
        inputs: &["open", "high", "low", "close"],
        params: &[],
        summary: r####"Three Black Crows pattern (-100 or 0)."####,
        doc: r####"Three Black Crows pattern (-100 or 0)."####,
        run: run_cdl_3blackcrows,
    },
    OperatorSpec {
        name: "cdl_3whitesoldiers",
        inputs: &["open", "high", "low", "close"],
        params: &[],
        summary: r####"Three Advancing White Soldiers pattern (+100 or 0)."####,
        doc: r####"Three Advancing White Soldiers pattern (+100 or 0)."####,
        run: run_cdl_3whitesoldiers,
    },
    OperatorSpec {
        name: "cdl_darkcloudcover",
        inputs: &["open", "high", "low", "close"],
        params: &[],
        summary: r####"Dark Cloud Cover pattern (bearish reversal into prior long white body). Returns -100 or 0."####,
        doc: r####"Dark Cloud Cover pattern (bearish reversal into prior long white body). Returns -100 or 0."####,
        run: run_cdl_darkcloudcover,
    },
    OperatorSpec {
        name: "cdl_doji",
        inputs: &["open", "high", "low", "close"],
        params: &[],
        summary: r####"Doji pattern detector (body <= 0.1 * 10-bar average range)."####,
        doc: r####"Doji pattern detector (body <= 0.1 * 10-bar average range).

Returns +100 where Doji occurs, 0 otherwise."####,
        run: run_cdl_doji,
    },
    OperatorSpec {
        name: "cdl_engulfing",
        inputs: &["open", "high", "low", "close"],
        params: &[],
        summary: r####"Engulfing pattern (+100 Bullish Engulfing, -100 Bearish Engulfing, 0 otherwise)."####,
        doc: r####"Engulfing pattern (+100 Bullish Engulfing, -100 Bearish Engulfing, 0 otherwise)."####,
        run: run_cdl_engulfing,
    },
    OperatorSpec {
        name: "cdl_eveningstar",
        inputs: &["open", "high", "low", "close"],
        params: &[],
        summary: r####"Evening Star pattern (3-candle bearish reversal). Returns -100 or 0."####,
        doc: r####"Evening Star pattern (3-candle bearish reversal). Returns -100 or 0."####,
        run: run_cdl_eveningstar,
    },
    OperatorSpec {
        name: "cdl_hammer",
        inputs: &["open", "high", "low", "close"],
        params: &[],
        summary: r####"Hammer pattern (small body, long lower shadow, very short upper shadow)."####,
        doc: r####"Hammer pattern (small body, long lower shadow, very short upper shadow).

Returns +100 when Hammer occurs, 0 otherwise."####,
        run: run_cdl_hammer,
    },
    OperatorSpec {
        name: "cdl_hangingman",
        inputs: &["open", "high", "low", "close"],
        params: &[],
        summary: r####"Hanging Man pattern (small body near top of range after an uptrend)."####,
        doc: r####"Hanging Man pattern (small body near top of range after an uptrend).

Returns -100 when Hanging Man occurs, 0 otherwise."####,
        run: run_cdl_hangingman,
    },
    OperatorSpec {
        name: "cdl_harami",
        inputs: &["open", "high", "low", "close"],
        params: &[],
        summary: r####"Harami pattern (+100 Bullish Harami, -100 Bearish Harami, 0 otherwise)."####,
        doc: r####"Harami pattern (+100 Bullish Harami, -100 Bearish Harami, 0 otherwise)."####,
        run: run_cdl_harami,
    },
    OperatorSpec {
        name: "cdl_invertedhammer",
        inputs: &["open", "high", "low", "close"],
        params: &[],
        summary: r####"Inverted Hammer pattern (small body, long upper shadow, gap below prior body)."####,
        doc: r####"Inverted Hammer pattern (small body, long upper shadow, gap below prior body).

Returns +100 when Inverted Hammer occurs, 0 otherwise."####,
        run: run_cdl_invertedhammer,
    },
    OperatorSpec {
        name: "cdl_marubozu",
        inputs: &["open", "high", "low", "close"],
        params: &[],
        summary: r####"Marubozu pattern (long body with very short shadows). Returns +100 or -100."####,
        doc: r####"Marubozu pattern (long body with very short shadows). Returns +100 or -100."####,
        run: run_cdl_marubozu,
    },
    OperatorSpec {
        name: "cdl_morningstar",
        inputs: &["open", "high", "low", "close"],
        params: &[],
        summary: r####"Morning Star pattern (3-candle bullish reversal). Returns +100 or 0."####,
        doc: r####"Morning Star pattern (3-candle bullish reversal). Returns +100 or 0."####,
        run: run_cdl_morningstar,
    },
    OperatorSpec {
        name: "cdl_piercing",
        inputs: &["open", "high", "low", "close"],
        params: &[],
        summary: r####"Piercing pattern (bullish reversal into prior long black body). Returns +100 or 0."####,
        doc: r####"Piercing pattern (bullish reversal into prior long black body). Returns +100 or 0."####,
        run: run_cdl_piercing,
    },
    OperatorSpec {
        name: "cdl_shootingstar",
        inputs: &["open", "high", "low", "close"],
        params: &[],
        summary: r####"Shooting Star pattern (small body, long upper shadow, gap above prior body)."####,
        doc: r####"Shooting Star pattern (small body, long upper shadow, gap above prior body).

Returns -100 when Shooting Star occurs, 0 otherwise."####,
        run: run_cdl_shootingstar,
    },
    OperatorSpec {
        name: "cs_count",
        inputs: &["s"],
        params: &[],
        summary: r####"Cross-sectional non-null count at each datetime."####,
        doc: r####"Cross-sectional non-null count at each datetime."####,
        run: run_cs_count,
    },
    OperatorSpec {
        name: "cs_demean",
        inputs: &["s"],
        params: &[],
        summary: r####"Cross-sectional de-meaning: x - cross_sectional_mean."####,
        doc: r####"Cross-sectional de-meaning: x - cross_sectional_mean."####,
        run: run_cs_demean,
    },
    OperatorSpec {
        name: "cs_max",
        inputs: &["s"],
        params: &[],
        summary: r####"Cross-sectional maximum at each datetime."####,
        doc: r####"Cross-sectional maximum at each datetime."####,
        run: run_cs_max,
    },
    OperatorSpec {
        name: "cs_mean",
        inputs: &["s"],
        params: &[],
        summary: r####"Cross-sectional mean at each datetime, repeated for each valid row."####,
        doc: r####"Cross-sectional mean at each datetime, repeated for each valid row."####,
        run: run_cs_mean,
    },
    OperatorSpec {
        name: "cs_min",
        inputs: &["s"],
        params: &[],
        summary: r####"Cross-sectional minimum at each datetime."####,
        doc: r####"Cross-sectional minimum at each datetime."####,
        run: run_cs_min,
    },
    OperatorSpec {
        name: "cs_neutralize",
        inputs: &["s", "group"],
        params: &[],
        summary: r####"Cross-sectional de-meaning inside each group at each timestamp."####,
        doc: r####"Cross-sectional de-meaning inside each group at each timestamp.

group can be a Series or column name (e.g. df['sector'] or 'sector').
Null values stay null."####,
        run: run_cs_neutralize,
    },
    OperatorSpec {
        name: "cs_quantile",
        inputs: &["s"],
        params: &[ParamSpec {
            name: "buckets",
            kind: Kind::Usize,
            default: Default::Int(5),
        }],
        summary: r####"Bucket number 1..buckets based on cross-sectional rank."####,
        doc: r####"Bucket number 1..buckets based on cross-sectional rank."####,
        run: run_cs_quantile,
    },
    OperatorSpec {
        name: "cs_rank",
        inputs: &["s"],
        params: &[ParamSpec {
            name: "pct",
            kind: Kind::Bool,
            default: Default::Bool(true),
        }],
        summary: r####"Cross-sectional percentile rank across all assets at each timestamp."####,
        doc: r####"Cross-sectional percentile rank across all assets at each timestamp.

Rank ties are assigned average rank. If pct=True, ranks are normalized to
[0.0, 1.0] using (rank - 1) / (count - 1), with a group of one yielding 0.5.
Null inputs are ignored and stay null."####,
        run: run_cs_rank,
    },
    OperatorSpec {
        name: "cs_scale",
        inputs: &["s"],
        params: &[ParamSpec {
            name: "target_gross",
            kind: Kind::F64,
            default: Default::Float(1.0),
        }],
        summary: r####"Scales weights cross-sectionally so sum(|w|) = target_gross at each bar."####,
        doc: r####"Scales weights cross-sectionally so sum(|w|) = target_gross at each bar.

All-zero cross sections stay zero. Null inputs stay null."####,
        run: run_cs_scale,
    },
    OperatorSpec {
        name: "cs_std",
        inputs: &["s"],
        params: &[],
        summary: r####"Cross-sectional standard deviation (ddof=1) at each datetime."####,
        doc: r####"Cross-sectional standard deviation (ddof=1) at each datetime."####,
        run: run_cs_std,
    },
    OperatorSpec {
        name: "cs_sum",
        inputs: &["s"],
        params: &[],
        summary: r####"Cross-sectional sum at each datetime, repeated for each valid row."####,
        doc: r####"Cross-sectional sum at each datetime, repeated for each valid row."####,
        run: run_cs_sum,
    },
    OperatorSpec {
        name: "cs_top_bottom",
        inputs: &["s"],
        params: &[
            ParamSpec {
                name: "top_pct",
                kind: Kind::F64,
                default: Default::Float(0.1),
            },
            ParamSpec {
                name: "bottom_pct",
                kind: Kind::F64,
                default: Default::Float(0.1),
            },
        ],
        summary: r####"Long top quantile (+1.0), short bottom quantile (-1.0), 0.0 otherwise."####,
        doc: r####"Long top quantile (+1.0), short bottom quantile (-1.0), 0.0 otherwise.

At least one symbol per side when the percentage rounds to zero, provided
there are at least two distinct symbols in the cross-section. Null inputs
stay null."####,
        run: run_cs_top_bottom,
    },
    OperatorSpec {
        name: "cs_top_n",
        inputs: &["s"],
        params: &[ParamSpec {
            name: "n",
            kind: Kind::Usize,
            default: Default::Required,
        }],
        summary: r####"True for the n largest values at each timestamp."####,
        doc: r####"True for the n largest values at each timestamp.

Ties are broken by symbol name so the result is deterministic.
Null inputs are never selected (return False)."####,
        run: run_cs_top_n,
    },
    OperatorSpec {
        name: "cs_weight_cap",
        inputs: &["s"],
        params: &[ParamSpec {
            name: "max_weight",
            kind: Kind::F64,
            default: Default::Float(0.1),
        }],
        summary: r####"Clips absolute value to max_weight, preserving sign. Nulls stay null."####,
        doc: r####"Clips absolute value to max_weight, preserving sign. Nulls stay null."####,
        run: run_cs_weight_cap,
    },
    OperatorSpec {
        name: "cs_winsorize",
        inputs: &["s"],
        params: &[
            ParamSpec {
                name: "lower",
                kind: Kind::F64,
                default: Default::Float(0.05),
            },
            ParamSpec {
                name: "upper",
                kind: Kind::F64,
                default: Default::Float(0.95),
            },
        ],
        summary: r####"Clips to cross-sectional quantiles at each datetime. Nulls stay null."####,
        doc: r####"Clips to cross-sectional quantiles at each datetime. Nulls stay null."####,
        run: run_cs_winsorize,
    },
    OperatorSpec {
        name: "cs_zscore",
        inputs: &["s"],
        params: &[],
        summary: r####"Cross-sectional Z-Score at each timestamp: (x - mean) / std."####,
        doc: r####"Cross-sectional Z-Score at each timestamp: (x - mean) / std.

Sample standard deviation (ddof=1) is used. If std is zero or count < 2,
the output is null."####,
        run: run_cs_zscore,
    },
    OperatorSpec {
        name: "if_else",
        inputs: &["cond", "a", "b"],
        params: &[],
        summary: r####"Conditional multiplexer: a where cond is True, b where cond is False."####,
        doc: r####"Conditional multiplexer: a where cond is True, b where cond is False.

Returns null where cond is null.

Parameters:
    cond: Boolean Series or expression
    a: Value or Series when cond is True
    b: Value or Series when cond is False"####,
        run: run_if_else,
    },
    OperatorSpec {
        name: "ref",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "symbol",
            kind: Kind::Text,
            default: Default::Required,
        }],
        summary: r####"Read a series for a specific symbol aligned to each datetime."####,
        doc: r####"Read a series for a specific symbol aligned to each datetime.

For every row, retrieves the value of x for the given symbol at the same
datetime. Returns null when that symbol has no bar at that datetime."####,
        run: run_ref,
    },
    OperatorSpec {
        name: "session_start",
        inputs: &["df_or_dt"],
        params: &[],
        summary: r####"Detects session start (first bar of each trading day)."####,
        doc: r####"Detects session start (first bar of each trading day).

Returns a boolean Series that is True on the first bar of each day."####,
        run: run_session_start,
    },
    OperatorSpec {
        name: "tf_average_price",
        inputs: &["open", "high", "low", "close"],
        params: &[],
        summary: r####"Average price: (O + H + L + C) / 4."####,
        doc: r####"Average price: (O + H + L + C) / 4."####,
        run: run_tf_average_price,
    },
    OperatorSpec {
        name: "tf_clip",
        inputs: &["s"],
        params: &[
            ParamSpec {
                name: "lower",
                kind: Kind::OptF64,
                default: Default::Null,
            },
            ParamSpec {
                name: "upper",
                kind: Kind::OptF64,
                default: Default::Null,
            },
        ],
        summary: r####"Clip values between lower and upper bounds."####,
        doc: r####"Clip values between lower and upper bounds."####,
        run: run_tf_clip,
    },
    OperatorSpec {
        name: "tf_diff",
        inputs: &["s"],
        params: &[ParamSpec {
            name: "periods",
            kind: Kind::Usize,
            default: Default::Int(1),
        }],
        summary: r####"Discrete difference over periods."####,
        doc: r####"Discrete difference over periods."####,
        run: run_tf_diff,
    },
    OperatorSpec {
        name: "tf_heikin_ashi",
        inputs: &["open", "high", "low", "close"],
        params: &[],
        summary: r####"Heikin-Ashi candlestick transform."####,
        doc: r####"Heikin-Ashi candlestick transform.

Returns:
    (ha_open, ha_high, ha_low, ha_close)"####,
        run: run_tf_heikin_ashi,
    },
    OperatorSpec {
        name: "tf_log",
        inputs: &["s"],
        params: &[],
        summary: r####"Natural logarithm of series."####,
        doc: r####"Natural logarithm of series."####,
        run: run_tf_log,
    },
    OperatorSpec {
        name: "tf_log_returns",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(1),
        }],
        summary: r####"Logarithmic returns over lookback period: ln(x / x.shift(period))."####,
        doc: r####"Logarithmic returns over lookback period: ln(x / x.shift(period))."####,
        run: run_tf_log_returns,
    },
    OperatorSpec {
        name: "tf_median_price",
        inputs: &["high", "low"],
        params: &[],
        summary: r####"Median price: (H + L) / 2."####,
        doc: r####"Median price: (H + L) / 2."####,
        run: run_tf_median_price,
    },
    OperatorSpec {
        name: "tf_pct_change",
        inputs: &["s"],
        params: &[ParamSpec {
            name: "periods",
            kind: Kind::Usize,
            default: Default::Int(1),
        }],
        summary: r####"Percentage change over periods."####,
        doc: r####"Percentage change over periods."####,
        run: run_tf_pct_change,
    },
    OperatorSpec {
        name: "tf_returns",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(1),
        }],
        summary: r####"Simple returns over lookback period: (x - x.shift(period)) / x.shift(period)."####,
        doc: r####"Simple returns over lookback period: (x - x.shift(period)) / x.shift(period)."####,
        run: run_tf_returns,
    },
    OperatorSpec {
        name: "tf_scale",
        inputs: &["s"],
        params: &[
            ParamSpec {
                name: "min_val",
                kind: Kind::F64,
                default: Default::Float(0.0),
            },
            ParamSpec {
                name: "max_val",
                kind: Kind::F64,
                default: Default::Float(1.0),
            },
        ],
        summary: r####"Min-Max scale series into [min_val, max_val]."####,
        doc: r####"Min-Max scale series into [min_val, max_val]."####,
        run: run_tf_scale,
    },
    OperatorSpec {
        name: "tf_typical_price",
        inputs: &["high", "low", "close"],
        params: &[],
        summary: r####"Typical price: (H + L + C) / 3."####,
        doc: r####"Typical price: (H + L + C) / 3."####,
        run: run_tf_typical_price,
    },
    OperatorSpec {
        name: "tf_weighted_close",
        inputs: &["high", "low", "close"],
        params: &[],
        summary: r####"Weighted close price: (H + L + 2 * C) / 4."####,
        doc: r####"Weighted close price: (H + L + 2 * C) / 4."####,
        run: run_tf_weighted_close,
    },
    OperatorSpec {
        name: "ts_ad",
        inputs: &["high", "low", "close", "volume"],
        params: &[],
        summary: r####"Chaikin Accumulation/Distribution Line (matches TA-Lib AD)."####,
        doc: r####"Chaikin Accumulation/Distribution Line (matches TA-Lib AD)."####,
        run: run_ts_ad,
    },
    OperatorSpec {
        name: "ts_addv",
        inputs: &["close", "volume"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Average Daily Traded / Dollar Value."####,
        doc: r####"Average Daily Traded / Dollar Value."####,
        run: run_ts_addv,
    },
    OperatorSpec {
        name: "ts_adosc",
        inputs: &["high", "low", "close", "volume"],
        params: &[
            ParamSpec {
                name: "fast",
                kind: Kind::Usize,
                default: Default::Int(3),
            },
            ParamSpec {
                name: "slow",
                kind: Kind::Usize,
                default: Default::Int(10),
            },
        ],
        summary: r####"Chaikin A/D Oscillator (matches TA-Lib ADOSC)."####,
        doc: r####"Chaikin A/D Oscillator (matches TA-Lib ADOSC)."####,
        run: run_ts_adosc,
    },
    OperatorSpec {
        name: "ts_adx",
        inputs: &["high", "low", "close"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(14),
        }],
        summary: r####"Average Directional Movement Index in [0, 100] (matches TA-Lib ADX)."####,
        doc: r####"Average Directional Movement Index in [0, 100] (matches TA-Lib ADX)."####,
        run: run_ts_adx,
    },
    OperatorSpec {
        name: "ts_adxr",
        inputs: &["high", "low", "close"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(14),
        }],
        summary: r####"Average Directional Movement Index Rating (matches TA-Lib ADXR)."####,
        doc: r####"Average Directional Movement Index Rating (matches TA-Lib ADXR)."####,
        run: run_ts_adxr,
    },
    OperatorSpec {
        name: "ts_alma",
        inputs: &["x"],
        params: &[
            ParamSpec {
                name: "window",
                kind: Kind::Usize,
                default: Default::Int(9),
            },
            ParamSpec {
                name: "offset",
                kind: Kind::F64,
                default: Default::Float(0.85),
            },
            ParamSpec {
                name: "sigma",
                kind: Kind::F64,
                default: Default::Float(6.0),
            },
        ],
        summary: r####"Arnaud Legoux Moving Average (ALMA)."####,
        doc: r####"Arnaud Legoux Moving Average (ALMA)."####,
        run: run_ts_alma,
    },
    OperatorSpec {
        name: "ts_amihud",
        inputs: &["close", "volume"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Amihud Illiquidity Ratio."####,
        doc: r####"Amihud Illiquidity Ratio."####,
        run: run_ts_amihud,
    },
    OperatorSpec {
        name: "ts_anchored_vwap",
        inputs: &["high", "low", "close", "volume", "anchor"],
        params: &[],
        summary: r####"Anchored or Session VWAP reset when anchor is True."####,
        doc: r####"Anchored or Session VWAP reset when anchor is True."####,
        run: run_ts_anchored_vwap,
    },
    OperatorSpec {
        name: "ts_apo",
        inputs: &["x"],
        params: &[
            ParamSpec {
                name: "fast",
                kind: Kind::Usize,
                default: Default::Int(12),
            },
            ParamSpec {
                name: "slow",
                kind: Kind::Usize,
                default: Default::Int(26),
            },
        ],
        summary: r####"Absolute Price Oscillator (matches TA-Lib APO)."####,
        doc: r####"Absolute Price Oscillator (matches TA-Lib APO)."####,
        run: run_ts_apo,
    },
    OperatorSpec {
        name: "ts_argmax",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Bars since rolling maximum (0 = current bar)."####,
        doc: r####"Bars since rolling maximum (0 = current bar)."####,
        run: run_ts_argmax,
    },
    OperatorSpec {
        name: "ts_argmin",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Bars since rolling minimum (0 = current bar)."####,
        doc: r####"Bars since rolling minimum (0 = current bar)."####,
        run: run_ts_argmin,
    },
    OperatorSpec {
        name: "ts_aroon",
        inputs: &["high", "low"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(25),
        }],
        summary: r####"Aroon indicators: returns (aroon_up, aroon_down) (matches TA-Lib AROON)."####,
        doc: r####"Aroon indicators: returns (aroon_up, aroon_down) (matches TA-Lib AROON)."####,
        run: run_ts_aroon,
    },
    OperatorSpec {
        name: "ts_aroon_osc",
        inputs: &["high", "low"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(25),
        }],
        summary: r####"Aroon Oscillator (matches TA-Lib AROONOSC)."####,
        doc: r####"Aroon Oscillator (matches TA-Lib AROONOSC)."####,
        run: run_ts_aroon_osc,
    },
    OperatorSpec {
        name: "ts_atr",
        inputs: &["high", "low", "close"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(14),
        }],
        summary: r####"Average True Range (matches TA-Lib ATR)."####,
        doc: r####"Average True Range (matches TA-Lib ATR)."####,
        run: run_ts_atr,
    },
    OperatorSpec {
        name: "ts_atr_bands",
        inputs: &["high", "low", "close"],
        params: &[
            ParamSpec {
                name: "window",
                kind: Kind::Usize,
                default: Default::Int(20),
            },
            ParamSpec {
                name: "mult",
                kind: Kind::F64,
                default: Default::Float(2.0),
            },
        ],
        summary: r####"ATR Bands around SMA: returns (upper, mid, lower)."####,
        doc: r####"ATR Bands around SMA: returns (upper, mid, lower)."####,
        run: run_ts_atr_bands,
    },
    OperatorSpec {
        name: "ts_awesome_osc",
        inputs: &["high", "low"],
        params: &[
            ParamSpec {
                name: "fast",
                kind: Kind::Usize,
                default: Default::Int(5),
            },
            ParamSpec {
                name: "slow",
                kind: Kind::Usize,
                default: Default::Int(34),
            },
        ],
        summary: r####"Awesome Oscillator (AO)."####,
        doc: r####"Awesome Oscillator (AO)."####,
        run: run_ts_awesome_osc,
    },
    OperatorSpec {
        name: "ts_beta",
        inputs: &["x", "benchmark"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(60),
        }],
        summary: r####"Rolling beta: cov(x, benchmark) / var(benchmark) (matches TA-Lib BETA)."####,
        doc: r####"Rolling beta: cov(x, benchmark) / var(benchmark) (matches TA-Lib BETA)."####,
        run: run_ts_beta,
    },
    OperatorSpec {
        name: "ts_bollinger",
        inputs: &["x"],
        params: &[
            ParamSpec {
                name: "window",
                kind: Kind::Usize,
                default: Default::Int(20),
            },
            ParamSpec {
                name: "k",
                kind: Kind::F64,
                default: Default::Float(2.0),
            },
        ],
        summary: r####"Bollinger Bands: returns (upper, mid, lower, percent_b, bandwidth)."####,
        doc: r####"Bollinger Bands: returns (upper, mid, lower, percent_b, bandwidth)."####,
        run: run_ts_bollinger,
    },
    OperatorSpec {
        name: "ts_bop",
        inputs: &["open", "high", "low", "close"],
        params: &[],
        summary: r####"Balance of Power (matches TA-Lib BOP)."####,
        doc: r####"Balance of Power (matches TA-Lib BOP)."####,
        run: run_ts_bop,
    },
    OperatorSpec {
        name: "ts_cci",
        inputs: &["high", "low", "close"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Commodity Channel Index (matches TA-Lib CCI)."####,
        doc: r####"Commodity Channel Index (matches TA-Lib CCI)."####,
        run: run_ts_cci,
    },
    OperatorSpec {
        name: "ts_chaikin_vol",
        inputs: &["high", "low"],
        params: &[
            ParamSpec {
                name: "period",
                kind: Kind::Usize,
                default: Default::Int(10),
            },
            ParamSpec {
                name: "change_period",
                kind: Kind::Usize,
                default: Default::Int(10),
            },
        ],
        summary: r####"Chaikin Volatility indicator."####,
        doc: r####"Chaikin Volatility indicator."####,
        run: run_ts_chaikin_vol,
    },
    OperatorSpec {
        name: "ts_chande_kroll_stop",
        inputs: &["high", "low", "close"],
        params: &[
            ParamSpec {
                name: "p",
                kind: Kind::Usize,
                default: Default::Int(10),
            },
            ParamSpec {
                name: "x",
                kind: Kind::F64,
                default: Default::Float(1.0),
            },
            ParamSpec {
                name: "q",
                kind: Kind::Usize,
                default: Default::Int(9),
            },
        ],
        summary: r####"Chande Kroll Stop: returns (stop_long, stop_short)."####,
        doc: r####"Chande Kroll Stop: returns (stop_long, stop_short)."####,
        run: run_ts_chande_kroll_stop,
    },
    OperatorSpec {
        name: "ts_choppiness",
        inputs: &["high", "low", "close"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(14),
        }],
        summary: r####"Choppiness Index (CHOP)."####,
        doc: r####"Choppiness Index (CHOP)."####,
        run: run_ts_choppiness,
    },
    OperatorSpec {
        name: "ts_cmf",
        inputs: &["high", "low", "close", "volume"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Chaikin Money Flow."####,
        doc: r####"Chaikin Money Flow."####,
        run: run_ts_cmf,
    },
    OperatorSpec {
        name: "ts_cmo",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(14),
        }],
        summary: r####"Chande Momentum Oscillator (matches TA-Lib CMO)."####,
        doc: r####"Chande Momentum Oscillator (matches TA-Lib CMO)."####,
        run: run_ts_cmo,
    },
    OperatorSpec {
        name: "ts_coppock",
        inputs: &["x"],
        params: &[
            ParamSpec {
                name: "wma_period",
                kind: Kind::Usize,
                default: Default::Int(10),
            },
            ParamSpec {
                name: "fast_roc",
                kind: Kind::Usize,
                default: Default::Int(11),
            },
            ParamSpec {
                name: "slow_roc",
                kind: Kind::Usize,
                default: Default::Int(14),
            },
        ],
        summary: r####"Coppock Curve."####,
        doc: r####"Coppock Curve."####,
        run: run_ts_coppock,
    },
    OperatorSpec {
        name: "ts_corr",
        inputs: &["x", "y"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Rolling Pearson correlation (matches TA-Lib CORREL)."####,
        doc: r####"Rolling Pearson correlation (matches TA-Lib CORREL)."####,
        run: run_ts_corr,
    },
    OperatorSpec {
        name: "ts_cov",
        inputs: &["x", "y"],
        params: &[
            ParamSpec {
                name: "window",
                kind: Kind::Usize,
                default: Default::Int(20),
            },
            ParamSpec {
                name: "ddof",
                kind: Kind::Usize,
                default: Default::Int(1),
            },
        ],
        summary: r####"Rolling covariance."####,
        doc: r####"Rolling covariance."####,
        run: run_ts_cov,
    },
    OperatorSpec {
        name: "ts_decay_linear",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(10),
        }],
        summary: r####"Linearly decaying weighted average (alias for ts_wma)."####,
        doc: r####"Linearly decaying weighted average (alias for ts_wma)."####,
        run: run_ts_decay_linear,
    },
    OperatorSpec {
        name: "ts_delay",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "periods",
            kind: Kind::Usize,
            default: Default::Int(1),
        }],
        summary: r####"Shift series by periods bars."####,
        doc: r####"Shift series by periods bars."####,
        run: run_ts_delay,
    },
    OperatorSpec {
        name: "ts_delta",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "periods",
            kind: Kind::Usize,
            default: Default::Int(1),
        }],
        summary: r####"Difference x - shift(x, periods)."####,
        doc: r####"Difference x - shift(x, periods)."####,
        run: run_ts_delta,
    },
    OperatorSpec {
        name: "ts_dema",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "span",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Double Exponential Moving Average: 2*EMA - EMA(EMA)."####,
        doc: r####"Double Exponential Moving Average: 2*EMA - EMA(EMA)."####,
        run: run_ts_dema,
    },
    OperatorSpec {
        name: "ts_donchian",
        inputs: &["high", "low"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Donchian Channels: returns (upper, mid, lower)."####,
        doc: r####"Donchian Channels: returns (upper, mid, lower)."####,
        run: run_ts_donchian,
    },
    OperatorSpec {
        name: "ts_dx",
        inputs: &["high", "low", "close"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(14),
        }],
        summary: r####"Directional Movement Index (matches TA-Lib DX)."####,
        doc: r####"Directional Movement Index (matches TA-Lib DX)."####,
        run: run_ts_dx,
    },
    OperatorSpec {
        name: "ts_elder_ray",
        inputs: &["high", "low", "close"],
        params: &[ParamSpec {
            name: "span",
            kind: Kind::Usize,
            default: Default::Int(13),
        }],
        summary: r####"Elder Ray: returns (bull_power, bear_power)."####,
        doc: r####"Elder Ray: returns (bull_power, bear_power)."####,
        run: run_ts_elder_ray,
    },
    OperatorSpec {
        name: "ts_ema",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "span",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Exponential Moving Average with span N (matches TA-Lib EMA)."####,
        doc: r####"Exponential Moving Average with span N (matches TA-Lib EMA)."####,
        run: run_ts_ema,
    },
    OperatorSpec {
        name: "ts_eom",
        inputs: &["high", "low", "volume"],
        params: &[
            ParamSpec {
                name: "window",
                kind: Kind::Usize,
                default: Default::Int(14),
            },
            ParamSpec {
                name: "divisor",
                kind: Kind::F64,
                default: Default::Float(10000.0),
            },
        ],
        summary: r####"Ease of Movement (matches TA-Lib EMV)."####,
        doc: r####"Ease of Movement (matches TA-Lib EMV)."####,
        run: run_ts_eom,
    },
    OperatorSpec {
        name: "ts_force_index",
        inputs: &["close", "volume"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(13),
        }],
        summary: r####"Elder's Force Index."####,
        doc: r####"Elder's Force Index."####,
        run: run_ts_force_index,
    },
    OperatorSpec {
        name: "ts_garman_klass",
        inputs: &["open", "high", "low", "close"],
        params: &[
            ParamSpec {
                name: "window",
                kind: Kind::Usize,
                default: Default::Int(20),
            },
            ParamSpec {
                name: "periods_per_year",
                kind: Kind::F64,
                default: Default::Required,
            },
        ],
        summary: r####"Garman-Klass volatility estimator."####,
        doc: r####"Garman-Klass volatility estimator."####,
        run: run_ts_garman_klass,
    },
    OperatorSpec {
        name: "ts_hma",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Hull Moving Average (HMA)."####,
        doc: r####"Hull Moving Average (HMA)."####,
        run: run_ts_hma,
    },
    OperatorSpec {
        name: "ts_ichimoku",
        inputs: &["high", "low"],
        params: &[
            ParamSpec {
                name: "tenkan_period",
                kind: Kind::Usize,
                default: Default::Int(9),
            },
            ParamSpec {
                name: "kijun_period",
                kind: Kind::Usize,
                default: Default::Int(26),
            },
            ParamSpec {
                name: "senkou_b_period",
                kind: Kind::Usize,
                default: Default::Int(52),
            },
        ],
        summary: r####"Ichimoku Kinko Hyo components: returns (tenkan, kijun, senkou_a, senkou_b)."####,
        doc: r####"Ichimoku Kinko Hyo components: returns (tenkan, kijun, senkou_a, senkou_b)."####,
        run: run_ts_ichimoku,
    },
    OperatorSpec {
        name: "ts_kama",
        inputs: &["x"],
        params: &[
            ParamSpec {
                name: "period",
                kind: Kind::Usize,
                default: Default::Int(10),
            },
            ParamSpec {
                name: "fast_span",
                kind: Kind::Usize,
                default: Default::Int(2),
            },
            ParamSpec {
                name: "slow_span",
                kind: Kind::Usize,
                default: Default::Int(30),
            },
        ],
        summary: r####"Kaufman Adaptive Moving Average (KAMA)."####,
        doc: r####"Kaufman Adaptive Moving Average (KAMA)."####,
        run: run_ts_kama,
    },
    OperatorSpec {
        name: "ts_keltner",
        inputs: &["high", "low", "close"],
        params: &[
            ParamSpec {
                name: "span",
                kind: Kind::Usize,
                default: Default::Int(20),
            },
            ParamSpec {
                name: "atr_period",
                kind: Kind::Usize,
                default: Default::Int(10),
            },
            ParamSpec {
                name: "mult",
                kind: Kind::F64,
                default: Default::Float(2.0),
            },
        ],
        summary: r####"Keltner Channels: returns (upper, mid, lower)."####,
        doc: r####"Keltner Channels: returns (upper, mid, lower)."####,
        run: run_ts_keltner,
    },
    OperatorSpec {
        name: "ts_kurtosis",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(30),
        }],
        summary: r####"Rolling sample excess kurtosis (matches TA-Lib KURTOSIS)."####,
        doc: r####"Rolling sample excess kurtosis (matches TA-Lib KURTOSIS)."####,
        run: run_ts_kurtosis,
    },
    OperatorSpec {
        name: "ts_latch",
        inputs: &["entry", "exit"],
        params: &[ParamSpec {
            name: "initial",
            kind: Kind::Bool,
            default: Default::Bool(false),
        }],
        summary: r####"Stateful latching per symbol: True on entry, False on exit (exit wins on collision)."####,
        doc: r####"Stateful latching per symbol: True on entry, False on exit (exit wins on collision).

Keeps previous state otherwise. Null in entry or exit counts as False."####,
        run: run_ts_latch,
    },
    OperatorSpec {
        name: "ts_linear_regression",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(14),
        }],
        summary: r####"Rolling linear regression: (slope, intercept, r_squared) (matches TA-Lib LINEARREG)."####,
        doc: r####"Rolling linear regression: (slope, intercept, r_squared) (matches TA-Lib LINEARREG)."####,
        run: run_ts_linear_regression,
    },
    OperatorSpec {
        name: "ts_macd",
        inputs: &["x"],
        params: &[
            ParamSpec {
                name: "fast",
                kind: Kind::Usize,
                default: Default::Int(12),
            },
            ParamSpec {
                name: "slow",
                kind: Kind::Usize,
                default: Default::Int(26),
            },
            ParamSpec {
                name: "signal",
                kind: Kind::Usize,
                default: Default::Int(9),
            },
        ],
        summary: r####"Moving Average Convergence Divergence: returns (macd, signal, hist)."####,
        doc: r####"Moving Average Convergence Divergence: returns (macd, signal, hist)."####,
        run: run_ts_macd,
    },
    OperatorSpec {
        name: "ts_mad",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Rolling Mean Absolute Deviation."####,
        doc: r####"Rolling Mean Absolute Deviation."####,
        run: run_ts_mad,
    },
    OperatorSpec {
        name: "ts_mass_index",
        inputs: &["high", "low"],
        params: &[
            ParamSpec {
                name: "fast",
                kind: Kind::Usize,
                default: Default::Int(9),
            },
            ParamSpec {
                name: "slow",
                kind: Kind::Usize,
                default: Default::Int(9),
            },
        ],
        summary: r####"Mass Index volatility bulge indicator (matches TA-Lib MASSI)."####,
        doc: r####"Mass Index volatility bulge indicator (matches TA-Lib MASSI)."####,
        run: run_ts_mass_index,
    },
    OperatorSpec {
        name: "ts_max",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Rolling maximum (matches TA-Lib MAX)."####,
        doc: r####"Rolling maximum (matches TA-Lib MAX)."####,
        run: run_ts_max,
    },
    OperatorSpec {
        name: "ts_median",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Rolling median (matches TA-Lib MEDIAN)."####,
        doc: r####"Rolling median (matches TA-Lib MEDIAN)."####,
        run: run_ts_median,
    },
    OperatorSpec {
        name: "ts_mfi",
        inputs: &["high", "low", "close", "volume"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(14),
        }],
        summary: r####"Money Flow Index in [0, 100] (matches TA-Lib MFI)."####,
        doc: r####"Money Flow Index in [0, 100] (matches TA-Lib MFI)."####,
        run: run_ts_mfi,
    },
    OperatorSpec {
        name: "ts_min",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Rolling minimum (matches TA-Lib MIN)."####,
        doc: r####"Rolling minimum (matches TA-Lib MIN)."####,
        run: run_ts_min,
    },
    OperatorSpec {
        name: "ts_minus_di",
        inputs: &["high", "low", "close"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(14),
        }],
        summary: r####"Minus Directional Indicator (-DI) (matches TA-Lib MINUS_DI)."####,
        doc: r####"Minus Directional Indicator (-DI) (matches TA-Lib MINUS_DI)."####,
        run: run_ts_minus_di,
    },
    OperatorSpec {
        name: "ts_minus_dm",
        inputs: &["high", "low"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(14),
        }],
        summary: r####"Minus Directional Movement (-DM) (matches TA-Lib MINUS_DM)."####,
        doc: r####"Minus Directional Movement (-DM) (matches TA-Lib MINUS_DM)."####,
        run: run_ts_minus_dm,
    },
    OperatorSpec {
        name: "ts_mom",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(10),
        }],
        summary: r####"Momentum: x - shift(x, period) (matches TA-Lib MOM)."####,
        doc: r####"Momentum: x - shift(x, period) (matches TA-Lib MOM)."####,
        run: run_ts_mom,
    },
    OperatorSpec {
        name: "ts_natr",
        inputs: &["high", "low", "close"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(14),
        }],
        summary: r####"Normalized Average True Range in percent (matches TA-Lib NATR)."####,
        doc: r####"Normalized Average True Range in percent (matches TA-Lib NATR)."####,
        run: run_ts_natr,
    },
    OperatorSpec {
        name: "ts_obv",
        inputs: &["close", "volume"],
        params: &[],
        summary: r####"On-Balance Volume (matches TA-Lib OBV)."####,
        doc: r####"On-Balance Volume (matches TA-Lib OBV)."####,
        run: run_ts_obv,
    },
    OperatorSpec {
        name: "ts_parkinson",
        inputs: &["high", "low"],
        params: &[
            ParamSpec {
                name: "window",
                kind: Kind::Usize,
                default: Default::Int(20),
            },
            ParamSpec {
                name: "periods_per_year",
                kind: Kind::F64,
                default: Default::Required,
            },
        ],
        summary: r####"Parkinson extreme-value volatility estimator."####,
        doc: r####"Parkinson extreme-value volatility estimator."####,
        run: run_ts_parkinson,
    },
    OperatorSpec {
        name: "ts_plus_di",
        inputs: &["high", "low", "close"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(14),
        }],
        summary: r####"Plus Directional Indicator (+DI) (matches TA-Lib PLUS_DI)."####,
        doc: r####"Plus Directional Indicator (+DI) (matches TA-Lib PLUS_DI)."####,
        run: run_ts_plus_di,
    },
    OperatorSpec {
        name: "ts_plus_dm",
        inputs: &["high", "low"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(14),
        }],
        summary: r####"Plus Directional Movement (+DM) (matches TA-Lib PLUS_DM)."####,
        doc: r####"Plus Directional Movement (+DM) (matches TA-Lib PLUS_DM)."####,
        run: run_ts_plus_dm,
    },
    OperatorSpec {
        name: "ts_ppo",
        inputs: &["x"],
        params: &[
            ParamSpec {
                name: "fast",
                kind: Kind::Usize,
                default: Default::Int(12),
            },
            ParamSpec {
                name: "slow",
                kind: Kind::Usize,
                default: Default::Int(26),
            },
        ],
        summary: r####"Percentage Price Oscillator (matches TA-Lib PPO)."####,
        doc: r####"Percentage Price Oscillator (matches TA-Lib PPO)."####,
        run: run_ts_ppo,
    },
    OperatorSpec {
        name: "ts_psar",
        inputs: &["high", "low"],
        params: &[
            ParamSpec {
                name: "af_step",
                kind: Kind::F64,
                default: Default::Float(0.02),
            },
            ParamSpec {
                name: "af_max",
                kind: Kind::F64,
                default: Default::Float(0.2),
            },
        ],
        summary: r####"Parabolic SAR (SAR)."####,
        doc: r####"Parabolic SAR (SAR)."####,
        run: run_ts_psar,
    },
    OperatorSpec {
        name: "ts_pvt",
        inputs: &["close", "volume"],
        params: &[],
        summary: r####"Price-Volume Trend (PVT)."####,
        doc: r####"Price-Volume Trend (PVT)."####,
        run: run_ts_pvt,
    },
    OperatorSpec {
        name: "ts_quantile",
        inputs: &["x"],
        params: &[
            ParamSpec {
                name: "window",
                kind: Kind::Usize,
                default: Default::Int(20),
            },
            ParamSpec {
                name: "q",
                kind: Kind::F64,
                default: Default::Float(0.5),
            },
        ],
        summary: r####"Rolling quantile."####,
        doc: r####"Rolling quantile."####,
        run: run_ts_quantile,
    },
    OperatorSpec {
        name: "ts_rank",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Percentile rank of newest value in lookback window in [0, 1]."####,
        doc: r####"Percentile rank of newest value in lookback window in [0, 1]."####,
        run: run_ts_rank,
    },
    OperatorSpec {
        name: "ts_realized_vol",
        inputs: &["x"],
        params: &[
            ParamSpec {
                name: "window",
                kind: Kind::Usize,
                default: Default::Int(20),
            },
            ParamSpec {
                name: "periods_per_year",
                kind: Kind::F64,
                default: Default::Required,
            },
        ],
        summary: r####"Realized Volatility annualized from rolling log returns."####,
        doc: r####"Realized Volatility annualized from rolling log returns."####,
        run: run_ts_realized_vol,
    },
    OperatorSpec {
        name: "ts_roc",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(10),
        }],
        summary: r####"Rate of Change percentage price change (matches TA-Lib ROC)."####,
        doc: r####"Rate of Change percentage price change (matches TA-Lib ROC)."####,
        run: run_ts_roc,
    },
    OperatorSpec {
        name: "ts_rogers_satchell",
        inputs: &["open", "high", "low", "close"],
        params: &[
            ParamSpec {
                name: "window",
                kind: Kind::Usize,
                default: Default::Int(20),
            },
            ParamSpec {
                name: "periods_per_year",
                kind: Kind::F64,
                default: Default::Required,
            },
        ],
        summary: r####"Rogers-Satchell non-zero-drift volatility estimator."####,
        doc: r####"Rogers-Satchell non-zero-drift volatility estimator."####,
        run: run_ts_rogers_satchell,
    },
    OperatorSpec {
        name: "ts_rsi",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(14),
        }],
        summary: r####"Relative Strength Index in [0, 100] (matches TA-Lib RSI)."####,
        doc: r####"Relative Strength Index in [0, 100] (matches TA-Lib RSI)."####,
        run: run_ts_rsi,
    },
    OperatorSpec {
        name: "ts_sem",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Rolling Standard Error of the Mean: std / sqrt(N)."####,
        doc: r####"Rolling Standard Error of the Mean: std / sqrt(N)."####,
        run: run_ts_sem,
    },
    OperatorSpec {
        name: "ts_sharpe",
        inputs: &["x"],
        params: &[
            ParamSpec {
                name: "window",
                kind: Kind::Usize,
                default: Default::Int(60),
            },
            ParamSpec {
                name: "periods_per_year",
                kind: Kind::F64,
                default: Default::Required,
            },
            ParamSpec {
                name: "rf",
                kind: Kind::F64,
                default: Default::Float(0.0),
            },
        ],
        summary: r####"Rolling annualized Sharpe ratio."####,
        doc: r####"Rolling annualized Sharpe ratio."####,
        run: run_ts_sharpe,
    },
    OperatorSpec {
        name: "ts_skew",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(30),
        }],
        summary: r####"Rolling skewness."####,
        doc: r####"Rolling skewness."####,
        run: run_ts_skew,
    },
    OperatorSpec {
        name: "ts_sma",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Simple Moving Average over lookback window."####,
        doc: r####"Simple Moving Average over lookback window."####,
        run: run_ts_sma,
    },
    OperatorSpec {
        name: "ts_sortino",
        inputs: &["x"],
        params: &[
            ParamSpec {
                name: "window",
                kind: Kind::Usize,
                default: Default::Int(60),
            },
            ParamSpec {
                name: "periods_per_year",
                kind: Kind::F64,
                default: Default::Required,
            },
            ParamSpec {
                name: "rf",
                kind: Kind::F64,
                default: Default::Float(0.0),
            },
        ],
        summary: r####"Rolling annualized Sortino ratio."####,
        doc: r####"Rolling annualized Sortino ratio."####,
        run: run_ts_sortino,
    },
    OperatorSpec {
        name: "ts_spearman",
        inputs: &["x", "y"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Rolling Spearman rank correlation."####,
        doc: r####"Rolling Spearman rank correlation."####,
        run: run_ts_spearman,
    },
    OperatorSpec {
        name: "ts_squeeze",
        inputs: &["high", "low", "close"],
        params: &[
            ParamSpec {
                name: "bb_window",
                kind: Kind::Usize,
                default: Default::Int(20),
            },
            ParamSpec {
                name: "bb_mult",
                kind: Kind::F64,
                default: Default::Float(2.0),
            },
            ParamSpec {
                name: "kc_span",
                kind: Kind::Usize,
                default: Default::Int(20),
            },
            ParamSpec {
                name: "kc_mult",
                kind: Kind::F64,
                default: Default::Float(1.5),
            },
        ],
        summary: r####"TTM Squeeze: returns (squeeze_on, momentum)."####,
        doc: r####"TTM Squeeze: returns (squeeze_on, momentum)."####,
        run: run_ts_squeeze,
    },
    OperatorSpec {
        name: "ts_std",
        inputs: &["x"],
        params: &[
            ParamSpec {
                name: "window",
                kind: Kind::Usize,
                default: Default::Int(20),
            },
            ParamSpec {
                name: "ddof",
                kind: Kind::Usize,
                default: Default::Int(1),
            },
        ],
        summary: r####"Rolling standard deviation."####,
        doc: r####"Rolling standard deviation."####,
        run: run_ts_std,
    },
    OperatorSpec {
        name: "ts_stoch",
        inputs: &["high", "low", "close"],
        params: &[
            ParamSpec {
                name: "k_period",
                kind: Kind::Usize,
                default: Default::Int(14),
            },
            ParamSpec {
                name: "k_smooth",
                kind: Kind::Usize,
                default: Default::Int(3),
            },
            ParamSpec {
                name: "d_smooth",
                kind: Kind::Usize,
                default: Default::Int(3),
            },
        ],
        summary: r####"Stochastic Oscillator (%K, %D) (matches TA-Lib STOCH)."####,
        doc: r####"Stochastic Oscillator (%K, %D) (matches TA-Lib STOCH)."####,
        run: run_ts_stoch,
    },
    OperatorSpec {
        name: "ts_stoch_fast",
        inputs: &["high", "low", "close"],
        params: &[
            ParamSpec {
                name: "k_period",
                kind: Kind::Usize,
                default: Default::Int(14),
            },
            ParamSpec {
                name: "d_smooth",
                kind: Kind::Usize,
                default: Default::Int(3),
            },
        ],
        summary: r####"Fast Stochastic (%K, %D) (matches TA-Lib STOCHF)."####,
        doc: r####"Fast Stochastic (%K, %D) (matches TA-Lib STOCHF)."####,
        run: run_ts_stoch_fast,
    },
    OperatorSpec {
        name: "ts_stoch_rsi",
        inputs: &["x"],
        params: &[
            ParamSpec {
                name: "period",
                kind: Kind::Usize,
                default: Default::Int(14),
            },
            ParamSpec {
                name: "fastk_period",
                kind: Kind::Usize,
                default: Default::Int(5),
            },
            ParamSpec {
                name: "fastd_period",
                kind: Kind::Usize,
                default: Default::Int(3),
            },
        ],
        summary: r####"Stochastic RSI (matches TA-Lib STOCHRSI)."####,
        doc: r####"Stochastic RSI (matches TA-Lib STOCHRSI)."####,
        run: run_ts_stoch_rsi,
    },
    OperatorSpec {
        name: "ts_sum",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Rolling sum over lookback window (matches TA-Lib SUM)."####,
        doc: r####"Rolling sum over lookback window (matches TA-Lib SUM)."####,
        run: run_ts_sum,
    },
    OperatorSpec {
        name: "ts_supertrend",
        inputs: &["high", "low", "close"],
        params: &[
            ParamSpec {
                name: "period",
                kind: Kind::Usize,
                default: Default::Int(10),
            },
            ParamSpec {
                name: "multiplier",
                kind: Kind::F64,
                default: Default::Float(3.0),
            },
        ],
        summary: r####"Supertrend indicator: returns (supertrend_line, direction)."####,
        doc: r####"Supertrend indicator: returns (supertrend_line, direction)."####,
        run: run_ts_supertrend,
    },
    OperatorSpec {
        name: "ts_t3",
        inputs: &["x"],
        params: &[
            ParamSpec {
                name: "span",
                kind: Kind::Usize,
                default: Default::Int(5),
            },
            ParamSpec {
                name: "vfactor",
                kind: Kind::F64,
                default: Default::Float(0.7),
            },
        ],
        summary: r####"Tillson T3 Moving Average."####,
        doc: r####"Tillson T3 Moving Average."####,
        run: run_ts_t3,
    },
    OperatorSpec {
        name: "ts_tema",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "span",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Triple Exponential Moving Average."####,
        doc: r####"Triple Exponential Moving Average."####,
        run: run_ts_tema,
    },
    OperatorSpec {
        name: "ts_trange",
        inputs: &["high", "low", "close"],
        params: &[],
        summary: r####"True Range (matches TA-Lib TRANGE)."####,
        doc: r####"True Range (matches TA-Lib TRANGE)."####,
        run: run_ts_trange,
    },
    OperatorSpec {
        name: "ts_trima",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Triangular Moving Average (TRIMA)."####,
        doc: r####"Triangular Moving Average (TRIMA)."####,
        run: run_ts_trima,
    },
    OperatorSpec {
        name: "ts_trix",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(30),
        }],
        summary: r####"1-day rate-of-change of a triple smoothed EMA (matches TA-Lib TRIX)."####,
        doc: r####"1-day rate-of-change of a triple smoothed EMA (matches TA-Lib TRIX)."####,
        run: run_ts_trix,
    },
    OperatorSpec {
        name: "ts_tsf",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(14),
        }],
        summary: r####"Time Series Forecast (matches TA-Lib TSF)."####,
        doc: r####"Time Series Forecast (matches TA-Lib TSF)."####,
        run: run_ts_tsf,
    },
    OperatorSpec {
        name: "ts_tsi",
        inputs: &["x"],
        params: &[
            ParamSpec {
                name: "slow",
                kind: Kind::Usize,
                default: Default::Int(25),
            },
            ParamSpec {
                name: "fast",
                kind: Kind::Usize,
                default: Default::Int(13),
            },
        ],
        summary: r####"True Strength Index (TSI)."####,
        doc: r####"True Strength Index (TSI)."####,
        run: run_ts_tsi,
    },
    OperatorSpec {
        name: "ts_ulcer_index",
        inputs: &["close"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(14),
        }],
        summary: r####"Ulcer Index downside risk volatility indicator."####,
        doc: r####"Ulcer Index downside risk volatility indicator."####,
        run: run_ts_ulcer_index,
    },
    OperatorSpec {
        name: "ts_ultimate_osc",
        inputs: &["high", "low", "close"],
        params: &[
            ParamSpec {
                name: "period1",
                kind: Kind::Usize,
                default: Default::Int(7),
            },
            ParamSpec {
                name: "period2",
                kind: Kind::Usize,
                default: Default::Int(14),
            },
            ParamSpec {
                name: "period3",
                kind: Kind::Usize,
                default: Default::Int(28),
            },
        ],
        summary: r####"Ultimate Oscillator (matches TA-Lib ULTOSC)."####,
        doc: r####"Ultimate Oscillator (matches TA-Lib ULTOSC)."####,
        run: run_ts_ultimate_osc,
    },
    OperatorSpec {
        name: "ts_var",
        inputs: &["x"],
        params: &[
            ParamSpec {
                name: "window",
                kind: Kind::Usize,
                default: Default::Int(20),
            },
            ParamSpec {
                name: "ddof",
                kind: Kind::Usize,
                default: Default::Int(1),
            },
        ],
        summary: r####"Rolling variance."####,
        doc: r####"Rolling variance."####,
        run: run_ts_var,
    },
    OperatorSpec {
        name: "ts_volume_osc",
        inputs: &["volume"],
        params: &[
            ParamSpec {
                name: "fast",
                kind: Kind::Usize,
                default: Default::Int(14),
            },
            ParamSpec {
                name: "slow",
                kind: Kind::Usize,
                default: Default::Int(28),
            },
        ],
        summary: r####"Percentage Volume Oscillator (matches TA-Lib PVO)."####,
        doc: r####"Percentage Volume Oscillator (matches TA-Lib PVO)."####,
        run: run_ts_volume_osc,
    },
    OperatorSpec {
        name: "ts_vortex",
        inputs: &["high", "low", "close"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(14),
        }],
        summary: r####"Vortex Indicator: returns (plus_vi, minus_vi)."####,
        doc: r####"Vortex Indicator: returns (plus_vi, minus_vi)."####,
        run: run_ts_vortex,
    },
    OperatorSpec {
        name: "ts_vwap",
        inputs: &["high", "low", "close", "volume"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Rolling Volume-Weighted Average Price."####,
        doc: r####"Rolling Volume-Weighted Average Price."####,
        run: run_ts_vwap,
    },
    OperatorSpec {
        name: "ts_vwma",
        inputs: &["close", "volume"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Volume-Weighted Moving Average."####,
        doc: r####"Volume-Weighted Moving Average."####,
        run: run_ts_vwma,
    },
    OperatorSpec {
        name: "ts_willr",
        inputs: &["high", "low", "close"],
        params: &[ParamSpec {
            name: "period",
            kind: Kind::Usize,
            default: Default::Int(14),
        }],
        summary: r####"Williams %R in [-100, 0] (matches TA-Lib WILLR)."####,
        doc: r####"Williams %R in [-100, 0] (matches TA-Lib WILLR)."####,
        run: run_ts_willr,
    },
    OperatorSpec {
        name: "ts_winsorize",
        inputs: &["x"],
        params: &[
            ParamSpec {
                name: "window",
                kind: Kind::Usize,
                default: Default::Int(20),
            },
            ParamSpec {
                name: "lower",
                kind: Kind::F64,
                default: Default::Float(0.05),
            },
            ParamSpec {
                name: "upper",
                kind: Kind::F64,
                default: Default::Float(0.95),
            },
        ],
        summary: r####"Rolling winsorization clipping to quantiles [lower, upper]."####,
        doc: r####"Rolling winsorization clipping to quantiles [lower, upper]."####,
        run: run_ts_winsorize,
    },
    OperatorSpec {
        name: "ts_wma",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "window",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Weighted Moving Average with linear weights 1..w."####,
        doc: r####"Weighted Moving Average with linear weights 1..w."####,
        run: run_ts_wma,
    },
    OperatorSpec {
        name: "ts_yang_zhang",
        inputs: &["open", "high", "low", "close"],
        params: &[
            ParamSpec {
                name: "window",
                kind: Kind::Usize,
                default: Default::Int(20),
            },
            ParamSpec {
                name: "periods_per_year",
                kind: Kind::F64,
                default: Default::Required,
            },
        ],
        summary: r####"Yang-Zhang minimum-variance composite volatility estimator."####,
        doc: r####"Yang-Zhang minimum-variance composite volatility estimator."####,
        run: run_ts_yang_zhang,
    },
    OperatorSpec {
        name: "ts_zlema",
        inputs: &["x"],
        params: &[ParamSpec {
            name: "span",
            kind: Kind::Usize,
            default: Default::Int(20),
        }],
        summary: r####"Zero-Lag Exponential Moving Average (ZLEMA)."####,
        doc: r####"Zero-Lag Exponential Moving Average (ZLEMA)."####,
        run: run_ts_zlema,
    },
    OperatorSpec {
        name: "ts_zscore",
        inputs: &["x"],
        params: &[
            ParamSpec {
                name: "window",
                kind: Kind::Usize,
                default: Default::Int(20),
            },
            ParamSpec {
                name: "ddof",
                kind: Kind::Usize,
                default: Default::Int(1),
            },
        ],
        summary: r####"Rolling Z-Score: (x - mean) / std."####,
        doc: r####"Rolling Z-Score: (x - mean) / std."####,
        run: run_ts_zscore,
    },
];

/// The calling convention of one operator by name.
pub fn spec(name: &str) -> Option<&'static OperatorSpec> {
    SPECS.iter().find(|s| s.name == name)
}

/// Runs the operator `name` on `inputs` with `given` parameters (defaults applied).
pub fn call(name: &str, inputs: &[&Series], given: Vec<(String, Value)>) -> VtResult<Vec<Series>> {
    let spec = spec(name).ok_or_else(|| {
        VtError::config(format!(
            "unknown operator '{name}'. List the operators with ta.list_operators()."
        ))
    })?;
    if inputs.len() != spec.inputs.len() {
        return Err(VtError::config(format!(
            "{name}() takes {} input Series ({}), got {}. Pass them in that order.",
            spec.inputs.len(),
            spec.inputs.join(", "),
            inputs.len()
        )));
    }
    let params = Params::resolve(spec, given)?;
    (spec.run)(inputs, &params)
}
