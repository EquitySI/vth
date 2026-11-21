//! Plain computational kernels over `&[f64]` slices (Spec 05, section 7).
#![allow(missing_docs)]
//!
//! Pure functions: no I/O, no clock, no unwrap, no indexing panic.
//! Transcendental math is provided by `libm`.

pub mod cdl;
pub mod momentum;
pub mod stats;
pub mod tf;
pub mod trend;
pub mod util;
pub mod volatility;
pub mod volume;

/// Safe access to a slice element; returns `f64::NAN` out of bounds.
#[inline(always)]
pub fn at(slice: &[f64], idx: usize) -> f64 {
    slice.get(idx).copied().unwrap_or(f64::NAN)
}

/// Safe assignment to a mutable slice element.
#[inline(always)]
pub fn set_at(vec: &mut [f64], idx: usize, val: f64) {
    if let Some(slot) = vec.get_mut(idx) {
        *slot = val;
    }
}

use crate::indicators::{current_segments, Cols};

/// Runs a loop kernel (a recursive indicator, Spec 05 section 7) once per symbol segment and
/// joins the outputs in row order. Outside panel mode ([`crate::indicators::with_segments`]) the
/// inputs are one segment. `f` receives the slices of one segment and returns `outputs` vectors
/// of the same length.
pub fn segmented(
    inputs: &[&[f64]],
    outputs: usize,
    f: impl Fn(&Cols<&[f64]>) -> Vec<Vec<f64>>,
) -> Vec<Vec<f64>> {
    let n = inputs.first().map_or(0, |c| c.len());
    let mut out: Vec<Vec<f64>> = vec![Vec::with_capacity(n); outputs];
    let mut start = 0;
    for len in current_segments(n) {
        let slices: Vec<&[f64]> = inputs
            .iter()
            .map(|c| c.get(start..start + len).unwrap_or(&[]))
            .collect();
        for (dst, src) in out.iter_mut().zip(f(&Cols::new(slices, &[]))) {
            dst.extend(src);
        }
        start += len;
    }
    out
}

/// Takes the first output of a [`segmented`] result.
fn first(mut out: Vec<Vec<f64>>) -> Vec<f64> {
    if out.is_empty() {
        Vec::new()
    } else {
        out.swap_remove(0)
    }
}
