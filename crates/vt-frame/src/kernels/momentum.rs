//! Momentum kernels (Spec 05).
//!
//! Every function here is a Polars expression in [`crate::indicators::momentum`]; this module
//! re-exports them under the kernel names that [`crate::ta`] and the Python binding use. There
//! is no loop over bars in this indicator family.

pub use crate::indicators::momentum::{
    adx_suite, adxr, apo, aroon, aroon_osc, awesome_osc, bop, cci, choppiness, cmo, coppock,
    elder_ray, macd, mom, ppo, roc, rsi, squeeze, stoch, stoch_fast, stoch_rsi, trix, tsi,
    ultimate_osc, vortex, willr,
};
