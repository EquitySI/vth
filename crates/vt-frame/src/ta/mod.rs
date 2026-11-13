//! Technical Analysis operator catalog (Spec 05).
#![allow(missing_docs)]
//!
//! Pure functions: inputs are `&Series`, outputs are `Series` or tuples of `Series`.
//! Time-series operators (`ts_`) execute per symbol segment;
//! Cross-sectional operators (`cs_`) execute per datetime group;
//! Price transforms (`tf_`) operate element-wise or recursively per symbol;
//! Candlestick patterns (`cdl_`) output +100, -100 or 0 per symbol.

pub mod cdl;
pub mod cs;
pub mod dispatch;
pub mod registry;
pub mod tf;
pub mod ts_momentum;
pub mod ts_stats;
pub mod ts_trend;
pub mod ts_volatility;
pub mod ts_volume;
pub mod util;

use crate::series::Series;
use vt_core::error::{VtError, VtResult};

pub use crate::indicators::Cols;

/// Grouping class of a TA operator.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    /// Time-series operator over a lookback, per symbol.
    Ts,
    /// Cross-sectional operator across symbols, per datetime.
    Cs,
    /// Single-bar transform of price columns.
    Tf,
    /// Candlestick pattern, returning +100, -100 or 0 per symbol.
    Cdl,
    /// General utility operator.
    Util,
}

impl Kind {
    /// Text label matching Spec 05.
    pub fn as_str(&self) -> &'static str {
        match self {
            Kind::Ts => "ts",
            Kind::Cs => "cs",
            Kind::Tf => "tf",
            Kind::Cdl => "cdl",
            Kind::Util => "util",
        }
    }
}

/// Memory class defining how far back an operator depends on history.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Memory {
    /// Output at t depends on exactly the last N bars.
    Finite,
    /// Output depends on all history with decaying geometric weights.
    Decaying,
    /// Output depends on the entire history from the start.
    Cumulative,
}

impl Memory {
    /// Text label matching Spec 05.
    pub fn as_str(&self) -> &'static str {
        match self {
            Memory::Finite => "finite",
            Memory::Decaying => "decaying",
            Memory::Cumulative => "cumulative",
        }
    }
}

/// Delivery tier.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Tier {
    /// Working set (Spec 05, section 4).
    Tier1 = 1,
    /// Standard suite (Spec 05, section 5).
    Tier2 = 2,
    /// Backlog suite (Spec 05, section 6).
    Tier3 = 3,
}

/// Metadata describing a registered built-in TA operator.
#[derive(Debug, Clone)]
pub struct OperatorInfo {
    /// Public operator function name (e.g. "ts_ema").
    pub name: &'static str,
    /// Grouping class.
    pub kind: Kind,
    /// Memory classification.
    pub memory: Memory,
    /// Delivery tier.
    pub tier: Tier,
    /// Output column names.
    pub outputs: &'static [&'static str],
    /// Forward-looking label helper (requires target_context).
    pub forward: bool,
}

/// Converts an f64 slice into a Vec<Option<f64>> turning NaN into None.
#[inline]
pub fn finish_slice(slice: &[f64]) -> Vec<Option<f64>> {
    slice
        .iter()
        .copied()
        .map(|x| if x.is_finite() { Some(x) } else { None })
        .collect()
}

/// Raw `f64` columns of the given Series (`NaN` for null), after checking they share a parent.
fn raw_columns(series: &[&Series]) -> VtResult<Vec<Vec<f64>>> {
    if let Some((first, rest)) = series.split_first() {
        for other in rest {
            first.check_parent(other)?;
        }
    }
    series
        .iter()
        .map(|s| {
            Ok(s.f64_values()?
                .into_iter()
                .map(|x| x.unwrap_or(f64::NAN))
                .collect())
        })
        .collect()
}

/// Lengths of the symbol segments of the panel `s` belongs to.
fn segment_lengths(s: &Series) -> Vec<usize> {
    s.parent().index.segments().map(|r| r.len()).collect()
}

/// Runs `f` on the full-panel columns of `inputs` in panel mode ([`crate::indicators::with_segments`]):
/// the indicator is evaluated by Polars once for the whole panel, `.over(symbol)`, and builds
/// one aligned `Series` per name in `names`.
pub fn map_panel<F>(inputs: &[&Series], names: &[&str], f: F) -> VtResult<Vec<Series>>
where
    F: FnOnce(&Cols<Vec<f64>>) -> Vec<Vec<f64>>,
{
    let Some(first) = inputs.first() else {
        return Err(VtError::internal(
            "an operator was run without input Series.",
        ));
    };
    let raw = Cols::new(raw_columns(inputs)?, Vec::new());
    let out = crate::indicators::with_segments(segment_lengths(first), || f(&raw));
    if out.len() != names.len() {
        return Err(VtError::internal(format!(
            "a kernel returned {} outputs for {} names.",
            out.len(),
            names.len()
        )));
    }
    out.into_iter()
        .zip(names)
        .map(|(values, name)| {
            if values.len() != first.len() {
                return Err(VtError::internal(format!(
                    "kernel '{name}' returned {} values for a panel of {}.",
                    values.len(),
                    first.len()
                )));
            }
            Series::from_f64(
                first.parent(),
                name,
                values
                    .into_iter()
                    .map(|v| v.is_finite().then_some(v))
                    .collect(),
            )
        })
        .collect()
}

/// Splits `n` outputs off a vector of Series.
pub fn take(out: &mut std::vec::IntoIter<Series>) -> VtResult<Series> {
    out.next()
        .ok_or_else(|| VtError::internal("a kernel returned too few outputs."))
}

/// Helper: a 1-input kernel evaluated for the whole panel.
pub fn map_segments_1<F>(s: &Series, name: &str, f: F) -> VtResult<Series>
where
    F: Fn(&[f64]) -> Vec<f64>,
{
    let mut out = map_panel(&[s], &[name], |r| vec![f(&r[0])])?.into_iter();
    take(&mut out)
}

/// Helper: a 1-input kernel with 3 outputs.
pub fn map_segments_1_out3<F>(
    s: &Series,
    name1: &str,
    name2: &str,
    name3: &str,
    f: F,
) -> VtResult<(Series, Series, Series)>
where
    F: Fn(&[f64]) -> (Vec<f64>, Vec<f64>, Vec<f64>),
{
    let mut out = map_panel(&[s], &[name1, name2, name3], |r| {
        let (a, b, c) = f(&r[0]);
        vec![a, b, c]
    })?
    .into_iter();
    Ok((take(&mut out)?, take(&mut out)?, take(&mut out)?))
}

/// Helper: a 2-input kernel with 1 output.
pub fn map_segments_2<F>(s1: &Series, s2: &Series, name: &str, f: F) -> VtResult<Series>
where
    F: Fn(&[f64], &[f64]) -> Vec<f64>,
{
    let mut out = map_panel(&[s1, s2], &[name], |r| vec![f(&r[0], &r[1])])?.into_iter();
    take(&mut out)
}

/// Helper: a 2-input kernel with 2 outputs.
pub fn map_segments_2_out2<F>(
    s1: &Series,
    s2: &Series,
    name1: &str,
    name2: &str,
    f: F,
) -> VtResult<(Series, Series)>
where
    F: Fn(&[f64], &[f64]) -> (Vec<f64>, Vec<f64>),
{
    let mut out = map_panel(&[s1, s2], &[name1, name2], |r| {
        let (a, b) = f(&r[0], &r[1]);
        vec![a, b]
    })?
    .into_iter();
    Ok((take(&mut out)?, take(&mut out)?))
}

/// Helper: a 3-input kernel with 1 output.
pub fn map_segments_3<F>(
    s1: &Series,
    s2: &Series,
    s3: &Series,
    name: &str,
    f: F,
) -> VtResult<Series>
where
    F: Fn(&[f64], &[f64], &[f64]) -> Vec<f64>,
{
    let mut out = map_panel(&[s1, s2, s3], &[name], |r| vec![f(&r[0], &r[1], &r[2])])?.into_iter();
    take(&mut out)
}

/// Helper: a 3-input kernel with 2 outputs.
pub fn map_segments_3_out2<F>(
    s1: &Series,
    s2: &Series,
    s3: &Series,
    name1: &str,
    name2: &str,
    f: F,
) -> VtResult<(Series, Series)>
where
    F: Fn(&[f64], &[f64], &[f64]) -> (Vec<f64>, Vec<f64>),
{
    let mut out = map_panel(&[s1, s2, s3], &[name1, name2], |r| {
        let (a, b) = f(&r[0], &r[1], &r[2]);
        vec![a, b]
    })?
    .into_iter();
    Ok((take(&mut out)?, take(&mut out)?))
}

/// Helper: a 3-input kernel with 3 outputs.
#[allow(clippy::too_many_arguments)]
pub fn map_segments_3_out3<F>(
    s1: &Series,
    s2: &Series,
    s3: &Series,
    name1: &str,
    name2: &str,
    name3: &str,
    f: F,
) -> VtResult<(Series, Series, Series)>
where
    F: Fn(&[f64], &[f64], &[f64]) -> (Vec<f64>, Vec<f64>, Vec<f64>),
{
    let mut out = map_panel(&[s1, s2, s3], &[name1, name2, name3], |r| {
        let (a, b, c) = f(&r[0], &r[1], &r[2]);
        vec![a, b, c]
    })?
    .into_iter();
    Ok((take(&mut out)?, take(&mut out)?, take(&mut out)?))
}

/// Helper: a 4-input kernel with 1 output.
pub fn map_segments_4<F>(
    s1: &Series,
    s2: &Series,
    s3: &Series,
    s4: &Series,
    name: &str,
    f: F,
) -> VtResult<Series>
where
    F: Fn(&[f64], &[f64], &[f64], &[f64]) -> Vec<f64>,
{
    let mut out = map_panel(&[s1, s2, s3, s4], &[name], |r| {
        vec![f(&r[0], &r[1], &r[2], &r[3])]
    })?
    .into_iter();
    take(&mut out)
}

/// Helper: a 4-input kernel with 4 outputs.
#[allow(clippy::too_many_arguments)]
pub fn map_segments_4_out4<F>(
    s1: &Series,
    s2: &Series,
    s3: &Series,
    s4: &Series,
    name1: &str,
    name2: &str,
    name3: &str,
    name4: &str,
    f: F,
) -> VtResult<(Series, Series, Series, Series)>
where
    F: Fn(&[f64], &[f64], &[f64], &[f64]) -> (Vec<f64>, Vec<f64>, Vec<f64>, Vec<f64>),
{
    let mut out = map_panel(&[s1, s2, s3, s4], &[name1, name2, name3, name4], |r| {
        let (a, b, c, d) = f(&r[0], &r[1], &r[2], &r[3]);
        vec![a, b, c, d]
    })?
    .into_iter();
    Ok((
        take(&mut out)?,
        take(&mut out)?,
        take(&mut out)?,
        take(&mut out)?,
    ))
}

pub use cdl::*;
pub use cs::*;
pub use registry::{list_operators, operator};
pub use tf::*;
pub use ts_momentum::*;
pub use ts_stats::*;
pub use ts_trend::*;
pub use ts_volatility::*;
pub use ts_volume::*;
pub use util::*;
