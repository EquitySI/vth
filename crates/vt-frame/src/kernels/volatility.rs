//! Volatility kernels (Spec 05).
//!
//! Every function here is a Polars expression in [`crate::indicators::volatility`]; this module
//! re-exports them under the kernel names that [`crate::ta`] and the Python binding use. There
//! is no loop over bars in this indicator family.

pub use crate::indicators::volatility::{
    atr, chaikin_vol, garman_klass, mass_index, natr, parkinson, realized_vol, rogers_satchell,
    trange, ulcer_index, yang_zhang,
};
