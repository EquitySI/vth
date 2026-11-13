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
