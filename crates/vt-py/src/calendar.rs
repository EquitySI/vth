//! `TradingCalendar` exposed to Python (Spec 07, section 4).
//!
//! A thin class over `vt_core::calendar::TradingCalendar`. Dates are `YYYY-MM-DD` strings and
//! instants are UTC `YYYY-MM-DDTHH:MM:SSZ` strings, the wire forms of the schedule functions.
//! Every failure is a `ConfigError`.

use pyo3::prelude::*;
use vt_core::calendar::{format_date_text, parse_date_text, TradingCalendar};
use vt_core::schedule::{format_utc_text, parse_utc_text};

use crate::backtest::profile_from;
use crate::errors::VtPyResult;

/// The trading calendar of one market profile.
#[pyclass(frozen, name = "TradingCalendar", module = "vector_trading")]
pub struct PyTradingCalendar(TradingCalendar);

#[pymethods]
impl PyTradingCalendar {
    /// Builds the calendar of `profile`, a `MarketProfile` or a dict of its fields.
    #[new]
    fn new(profile: &Bound<'_, PyAny>) -> VtPyResult<Self> {
        let profile = profile_from(profile)?;
        Ok(Self(TradingCalendar::new(&profile)?))
    }

    /// True when `date` trades (weekmask and holidays).
    fn is_trading_day(&self, date: &str) -> VtPyResult<bool> {
        Ok(self.0.is_trading_day(parse_date_text(date)?))
    }

    /// The local date that the UTC instant `ts` belongs to.
    fn trading_date(&self, ts: &str) -> VtPyResult<String> {
        let date = self.0.trading_date(parse_utc_text(ts)?);
        Ok(format_date_text(date))
    }

    /// The trading day `n` trading days after `date` (a negative `n` goes back).
    #[pyo3(signature = (date, n=1))]
    fn next_trading_day(&self, date: &str, n: i64) -> VtPyResult<String> {
        let next = self.0.next_trading_day(parse_date_text(date)?, n)?;
        Ok(format_date_text(next))
    }

    /// The UTC open of the first session of `date`.
    fn session_open(&self, date: &str) -> VtPyResult<String> {
        let open = self.0.session_open(parse_date_text(date)?)?;
        Ok(format_utc_text(open))
    }

    /// The UTC close of the last session of `date`.
    fn session_close(&self, date: &str) -> VtPyResult<String> {
        let close = self.0.session_close(parse_date_text(date)?)?;
        Ok(format_utc_text(close))
    }

    /// True when the UTC instant `ts` is inside a session of a trading day.
    fn is_open(&self, ts: &str) -> VtPyResult<bool> {
        Ok(self.0.is_open(parse_utc_text(ts)?)?)
    }

    /// The UTC start of the bar that ends at `bar_end`, for an interval such as `"60m"`.
    fn bar_start(&self, bar_end: &str, interval: &str) -> VtPyResult<String> {
        let start = self.0.bar_start(parse_utc_text(bar_end)?, interval)?;
        Ok(format_utc_text(start))
    }

    /// The UTC stamp of the daily bar of `date`: its session close.
    fn daily_bar_end(&self, date: &str) -> VtPyResult<String> {
        let end = self.0.daily_bar_end(parse_date_text(date)?)?;
        Ok(format_utc_text(end))
    }

    /// Every trading day from `first` to `last`, both included.
    fn trading_days(&self, py: Python<'_>, first: &str, last: &str) -> VtPyResult<Vec<String>> {
        let first = parse_date_text(first)?;
        let last = parse_date_text(last)?;
        let days = py.detach(|| self.0.trading_days(first, last))?;
        Ok(days.into_iter().map(format_date_text).collect())
    }
}
