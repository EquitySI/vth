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
pub mod tf;
pub mod ts_momentum;
pub mod ts_stats;
pub mod ts_trend;
pub mod ts_volatility;
pub mod ts_volume;
pub mod util;

use crate::series::Series;
use vt_core::error::{VtError, VtResult};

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

/// Helper: runs a 1-input kernel per symbol segment.
pub fn map_segments_1<F>(s: &Series, name: &str, f: F) -> VtResult<Series>
where
    F: Fn(&[f64]) -> Vec<f64>,
{
    let vals = s.f64_values()?;
    let raw: Vec<f64> = vals.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let n = raw.len();
    let mut out: Vec<Option<f64>> = Vec::with_capacity(n);

    for range in s.parent().index.segments() {
        let seg = raw.get(range.clone()).unwrap_or(&[]);
        let res = f(seg);
        if res.len() != seg.len() {
            return Err(VtError::internal(format!(
                "kernel '{name}' returned {} values for a segment of {}.",
                res.len(),
                seg.len()
            )));
        }
        for v in res {
            out.push(if v.is_finite() { Some(v) } else { None });
        }
    }
    Series::from_f64(s.parent(), name, out)
}

/// Helper: runs a 1-input kernel per symbol segment, returning 3 Series.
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
    let v = s.f64_values()?;
    let raw: Vec<f64> = v.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let n = raw.len();
    let mut out1: Vec<Option<f64>> = Vec::with_capacity(n);
    let mut out2: Vec<Option<f64>> = Vec::with_capacity(n);
    let mut out3: Vec<Option<f64>> = Vec::with_capacity(n);

    for range in s.parent().index.segments() {
        let seg = raw.get(range.clone()).unwrap_or(&[]);
        let (r1, r2, r3) = f(seg);
        for v in r1 {
            out1.push(if v.is_finite() { Some(v) } else { None });
        }
        for v in r2 {
            out2.push(if v.is_finite() { Some(v) } else { None });
        }
        for v in r3 {
            out3.push(if v.is_finite() { Some(v) } else { None });
        }
    }
    let res1 = Series::from_f64(s.parent(), name1, out1)?;
    let res2 = Series::from_f64(s.parent(), name2, out2)?;
    let res3 = Series::from_f64(s.parent(), name3, out3)?;
    Ok((res1, res2, res3))
}

/// Helper: runs a 2-input kernel per symbol segment, returning 1 Series.
pub fn map_segments_2<F>(s1: &Series, s2: &Series, name: &str, f: F) -> VtResult<Series>
where
    F: Fn(&[f64], &[f64]) -> Vec<f64>,
{
    s1.check_parent(s2)?;
    let v1 = s1.f64_values()?;
    let v2 = s2.f64_values()?;
    let raw1: Vec<f64> = v1.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let raw2: Vec<f64> = v2.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let n = raw1.len();
    let mut out: Vec<Option<f64>> = Vec::with_capacity(n);

    for range in s1.parent().index.segments() {
        let seg1 = raw1.get(range.clone()).unwrap_or(&[]);
        let seg2 = raw2.get(range.clone()).unwrap_or(&[]);
        let res = f(seg1, seg2);
        if res.len() != seg1.len() {
            return Err(VtError::internal(format!(
                "kernel '{name}' returned {} values for a segment of {}.",
                res.len(),
                seg1.len()
            )));
        }
        for v in res {
            out.push(if v.is_finite() { Some(v) } else { None });
        }
    }
    Series::from_f64(s1.parent(), name, out)
}

/// Helper: runs a 2-input kernel per symbol segment, returning 2 Series.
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
    s1.check_parent(s2)?;
    let v1 = s1.f64_values()?;
    let v2 = s2.f64_values()?;
    let raw1: Vec<f64> = v1.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let raw2: Vec<f64> = v2.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let n = raw1.len();
    let mut out1: Vec<Option<f64>> = Vec::with_capacity(n);
    let mut out2: Vec<Option<f64>> = Vec::with_capacity(n);

    for range in s1.parent().index.segments() {
        let seg1 = raw1.get(range.clone()).unwrap_or(&[]);
        let seg2 = raw2.get(range.clone()).unwrap_or(&[]);
        let (r1, r2) = f(seg1, seg2);
        for v in r1 {
            out1.push(if v.is_finite() { Some(v) } else { None });
        }
        for v in r2 {
            out2.push(if v.is_finite() { Some(v) } else { None });
        }
    }
    let res1 = Series::from_f64(s1.parent(), name1, out1)?;
    let res2 = Series::from_f64(s1.parent(), name2, out2)?;
    Ok((res1, res2))
}

/// Helper: runs a 3-input kernel per symbol segment, returning 1 Series.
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
    s1.check_parent(s2)?;
    s1.check_parent(s3)?;
    let v1 = s1.f64_values()?;
    let v2 = s2.f64_values()?;
    let v3 = s3.f64_values()?;
    let raw1: Vec<f64> = v1.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let raw2: Vec<f64> = v2.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let raw3: Vec<f64> = v3.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let n = raw1.len();
    let mut out: Vec<Option<f64>> = Vec::with_capacity(n);

    for range in s1.parent().index.segments() {
        let seg1 = raw1.get(range.clone()).unwrap_or(&[]);
        let seg2 = raw2.get(range.clone()).unwrap_or(&[]);
        let seg3 = raw3.get(range.clone()).unwrap_or(&[]);
        let res = f(seg1, seg2, seg3);
        for v in res {
            out.push(if v.is_finite() { Some(v) } else { None });
        }
    }
    Series::from_f64(s1.parent(), name, out)
}

/// Helper: runs a 3-input kernel per symbol segment, returning 2 Series.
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
    s1.check_parent(s2)?;
    s1.check_parent(s3)?;
    let v1 = s1.f64_values()?;
    let v2 = s2.f64_values()?;
    let v3 = s3.f64_values()?;
    let raw1: Vec<f64> = v1.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let raw2: Vec<f64> = v2.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let raw3: Vec<f64> = v3.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let n = raw1.len();
    let mut out1: Vec<Option<f64>> = Vec::with_capacity(n);
    let mut out2: Vec<Option<f64>> = Vec::with_capacity(n);

    for range in s1.parent().index.segments() {
        let seg1 = raw1.get(range.clone()).unwrap_or(&[]);
        let seg2 = raw2.get(range.clone()).unwrap_or(&[]);
        let seg3 = raw3.get(range.clone()).unwrap_or(&[]);
        let (r1, r2) = f(seg1, seg2, seg3);
        for v in r1 {
            out1.push(if v.is_finite() { Some(v) } else { None });
        }
        for v in r2 {
            out2.push(if v.is_finite() { Some(v) } else { None });
        }
    }
    let res1 = Series::from_f64(s1.parent(), name1, out1)?;
    let res2 = Series::from_f64(s1.parent(), name2, out2)?;
    Ok((res1, res2))
}

/// Helper: runs a 3-input kernel per symbol segment, returning 3 Series.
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
    s1.check_parent(s2)?;
    s1.check_parent(s3)?;
    let v1 = s1.f64_values()?;
    let v2 = s2.f64_values()?;
    let v3 = s3.f64_values()?;
    let raw1: Vec<f64> = v1.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let raw2: Vec<f64> = v2.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let raw3: Vec<f64> = v3.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let n = raw1.len();
    let mut out1: Vec<Option<f64>> = Vec::with_capacity(n);
    let mut out2: Vec<Option<f64>> = Vec::with_capacity(n);
    let mut out3: Vec<Option<f64>> = Vec::with_capacity(n);

    for range in s1.parent().index.segments() {
        let seg1 = raw1.get(range.clone()).unwrap_or(&[]);
        let seg2 = raw2.get(range.clone()).unwrap_or(&[]);
        let seg3 = raw3.get(range.clone()).unwrap_or(&[]);
        let (r1, r2, r3) = f(seg1, seg2, seg3);
        for v in r1 {
            out1.push(if v.is_finite() { Some(v) } else { None });
        }
        for v in r2 {
            out2.push(if v.is_finite() { Some(v) } else { None });
        }
        for v in r3 {
            out3.push(if v.is_finite() { Some(v) } else { None });
        }
    }
    let res1 = Series::from_f64(s1.parent(), name1, out1)?;
    let res2 = Series::from_f64(s1.parent(), name2, out2)?;
    let res3 = Series::from_f64(s1.parent(), name3, out3)?;
    Ok((res1, res2, res3))
}

/// Helper: runs a 4-input kernel per symbol segment, returning 1 Series.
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
    s1.check_parent(s2)?;
    s1.check_parent(s3)?;
    s1.check_parent(s4)?;
    let v1 = s1.f64_values()?;
    let v2 = s2.f64_values()?;
    let v3 = s3.f64_values()?;
    let v4 = s4.f64_values()?;
    let raw1: Vec<f64> = v1.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let raw2: Vec<f64> = v2.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let raw3: Vec<f64> = v3.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let raw4: Vec<f64> = v4.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let n = raw1.len();
    let mut out: Vec<Option<f64>> = Vec::with_capacity(n);

    for range in s1.parent().index.segments() {
        let seg1 = raw1.get(range.clone()).unwrap_or(&[]);
        let seg2 = raw2.get(range.clone()).unwrap_or(&[]);
        let seg3 = raw3.get(range.clone()).unwrap_or(&[]);
        let seg4 = raw4.get(range.clone()).unwrap_or(&[]);
        let res = f(seg1, seg2, seg3, seg4);
        for v in res {
            out.push(if v.is_finite() { Some(v) } else { None });
        }
    }
    Series::from_f64(s1.parent(), name, out)
}

/// Helper: runs a 4-input kernel per symbol segment, returning 4 Series.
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
    s1.check_parent(s2)?;
    s1.check_parent(s3)?;
    s1.check_parent(s4)?;
    let v1 = s1.f64_values()?;
    let v2 = s2.f64_values()?;
    let v3 = s3.f64_values()?;
    let v4 = s4.f64_values()?;
    let raw1: Vec<f64> = v1.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let raw2: Vec<f64> = v2.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let raw3: Vec<f64> = v3.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let raw4: Vec<f64> = v4.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect();
    let n = raw1.len();
    let mut out1: Vec<Option<f64>> = Vec::with_capacity(n);
    let mut out2: Vec<Option<f64>> = Vec::with_capacity(n);
    let mut out3: Vec<Option<f64>> = Vec::with_capacity(n);
    let mut out4: Vec<Option<f64>> = Vec::with_capacity(n);

    for range in s1.parent().index.segments() {
        let seg1 = raw1.get(range.clone()).unwrap_or(&[]);
        let seg2 = raw2.get(range.clone()).unwrap_or(&[]);
        let seg3 = raw3.get(range.clone()).unwrap_or(&[]);
        let seg4 = raw4.get(range.clone()).unwrap_or(&[]);
        let (r1, r2, r3, r4) = f(seg1, seg2, seg3, seg4);
        for v in r1 {
            out1.push(if v.is_finite() { Some(v) } else { None });
        }
        for v in r2 {
            out2.push(if v.is_finite() { Some(v) } else { None });
        }
        for v in r3 {
            out3.push(if v.is_finite() { Some(v) } else { None });
        }
        for v in r4 {
            out4.push(if v.is_finite() { Some(v) } else { None });
        }
    }
    let res1 = Series::from_f64(s1.parent(), name1, out1)?;
    let res2 = Series::from_f64(s1.parent(), name2, out2)?;
    let res3 = Series::from_f64(s1.parent(), name3, out3)?;
    let res4 = Series::from_f64(s1.parent(), name4, out4)?;
    Ok((res1, res2, res3, res4))
}

pub use cdl::*;
pub use cs::*;
pub use tf::*;
pub use ts_momentum::*;
pub use ts_stats::*;
pub use ts_trend::*;
pub use ts_volatility::*;
pub use ts_volume::*;
pub use util::*;
