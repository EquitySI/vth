//! Candlestick pattern operators.

use crate::kernels::cdl;
use crate::series::Series;
use vt_core::error::VtResult;

use super::map_segments_4;

pub fn cdl_doji(open: &Series, high: &Series, low: &Series, close: &Series) -> VtResult<Series> {
    map_segments_4(open, high, low, close, "cdl_doji", cdl::cdl_doji)
}

pub fn cdl_hammer(open: &Series, high: &Series, low: &Series, close: &Series) -> VtResult<Series> {
    map_segments_4(open, high, low, close, "cdl_hammer", cdl::cdl_hammer)
}

pub fn cdl_hangingman(
    open: &Series,
    high: &Series,
    low: &Series,
    close: &Series,
) -> VtResult<Series> {
    map_segments_4(
        open,
        high,
        low,
        close,
        "cdl_hangingman",
        cdl::cdl_hangingman,
    )
}

pub fn cdl_shootingstar(
    open: &Series,
    high: &Series,
    low: &Series,
    close: &Series,
) -> VtResult<Series> {
    map_segments_4(
        open,
        high,
        low,
        close,
        "cdl_shootingstar",
        cdl::cdl_shootingstar,
    )
}

pub fn cdl_invertedhammer(
    open: &Series,
    high: &Series,
    low: &Series,
    close: &Series,
) -> VtResult<Series> {
    map_segments_4(
        open,
        high,
        low,
        close,
        "cdl_invertedhammer",
        cdl::cdl_invertedhammer,
    )
}

pub fn cdl_engulfing(
    open: &Series,
    high: &Series,
    low: &Series,
    close: &Series,
) -> VtResult<Series> {
    map_segments_4(open, high, low, close, "cdl_engulfing", cdl::cdl_engulfing)
}

pub fn cdl_harami(open: &Series, high: &Series, low: &Series, close: &Series) -> VtResult<Series> {
    map_segments_4(open, high, low, close, "cdl_harami", cdl::cdl_harami)
}

pub fn cdl_morningstar(
    open: &Series,
    high: &Series,
    low: &Series,
    close: &Series,
) -> VtResult<Series> {
    map_segments_4(
        open,
        high,
        low,
        close,
        "cdl_morningstar",
        cdl::cdl_morningstar,
    )
}

pub fn cdl_eveningstar(
    open: &Series,
    high: &Series,
    low: &Series,
    close: &Series,
) -> VtResult<Series> {
    map_segments_4(
        open,
        high,
        low,
        close,
        "cdl_eveningstar",
        cdl::cdl_eveningstar,
    )
}

pub fn cdl_piercing(
    open: &Series,
    high: &Series,
    low: &Series,
    close: &Series,
) -> VtResult<Series> {
    map_segments_4(open, high, low, close, "cdl_piercing", cdl::cdl_piercing)
}

pub fn cdl_darkcloudcover(
    open: &Series,
    high: &Series,
    low: &Series,
    close: &Series,
) -> VtResult<Series> {
    map_segments_4(
        open,
        high,
        low,
        close,
        "cdl_darkcloudcover",
        cdl::cdl_darkcloudcover,
    )
}

pub fn cdl_marubozu(
    open: &Series,
    high: &Series,
    low: &Series,
    close: &Series,
) -> VtResult<Series> {
    map_segments_4(open, high, low, close, "cdl_marubozu", cdl::cdl_marubozu)
}

pub fn cdl_3whitesoldiers(
    open: &Series,
    high: &Series,
    low: &Series,
    close: &Series,
) -> VtResult<Series> {
    map_segments_4(
        open,
        high,
        low,
        close,
        "cdl_3whitesoldiers",
        cdl::cdl_3whitesoldiers,
    )
}

pub fn cdl_3blackcrows(
    open: &Series,
    high: &Series,
    low: &Series,
    close: &Series,
) -> VtResult<Series> {
    map_segments_4(
        open,
        high,
        low,
        close,
        "cdl_3blackcrows",
        cdl::cdl_3blackcrows,
    )
}
