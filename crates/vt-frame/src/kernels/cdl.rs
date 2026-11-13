//! Candlestick pattern kernels (Spec 05).
//!
//! Every function here is a Polars expression in [`crate::indicators::cdl`]; this module
//! re-exports them under the kernel names that [`crate::ta`] and the Python binding use. There
//! is no loop over bars in this indicator family.

pub use crate::indicators::cdl::{
    cdl_3blackcrows, cdl_3whitesoldiers, cdl_darkcloudcover, cdl_doji, cdl_engulfing,
    cdl_eveningstar, cdl_hammer, cdl_hangingman, cdl_harami, cdl_invertedhammer, cdl_marubozu,
    cdl_morningstar, cdl_piercing, cdl_shootingstar,
};
