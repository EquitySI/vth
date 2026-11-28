//! Trading calendar of a market profile (Spec 07, section 4).
//!
//! [`TradingCalendar`] answers the time questions of one profile: which local dates trade (the
//! weekmask and the holidays), when the sessions of a date open and close in UTC, whether an
//! instant is inside a session, and the start and end stamps of bars (Spec 03, section 1.3).
//! Local wall-clock times go through [`local_to_utc`] and [`utc_to_local`] of the schedule
//! module, so daylight saving follows the same rules everywhere. Pure: no clock, no I/O.

use std::collections::BTreeSet;

use chrono::{DateTime, Datelike, Days, NaiveDate, NaiveTime, TimeDelta, Utc};
use chrono_tz::Tz;

use crate::error::{VtError, VtResult};
use crate::panel::{canonical_interval, interval_to_ns};
use crate::profile::{parse_session, MarketProfile, Session};
use crate::schedule::{local_to_utc, parse_timezone, utc_to_local};

/// The exact wire form of a date.
const DATE_WIRE_FORMAT: &str = "%Y-%m-%d";

/// Minutes in one day: a session that ends here closes at the next local midnight.
const MINUTES_PER_DAY: u32 = 1_440;

/// Largest `n` accepted by [`TradingCalendar::next_trading_day`] (about a century of days).
pub const MAX_TRADING_DAY_STEPS: i64 = 36_600;

/// Longest range of [`TradingCalendar::trading_days`], in days (about a century).
pub const MAX_CALENDAR_SPAN_DAYS: i64 = 36_600;

/// The interval label of a daily bar.
const DAILY_INTERVAL: &str = "1d";

/// The calendar of one market profile.
#[derive(Debug, Clone, PartialEq)]
pub struct TradingCalendar {
    tz: Tz,
    sessions: Vec<Session>,
    weekmask: [bool; 7],
    holidays: BTreeSet<NaiveDate>,
}

/// Parses a date that is exactly `YYYY-MM-DD`; anything else is a `ConfigError`.
pub fn parse_date_text(text: &str) -> VtResult<NaiveDate> {
    match NaiveDate::parse_from_str(text, DATE_WIRE_FORMAT) {
        Ok(date) if format_date_text(date) == text => Ok(date),
        _ => Err(VtError::config(format!(
            "date: '{text}' is not a date with the exact form YYYY-MM-DD. Write it as 2026-03-02."
        ))),
    }
}

/// Formats a date as `YYYY-MM-DD`.
pub fn format_date_text(date: NaiveDate) -> String {
    date.format(DATE_WIRE_FORMAT).to_string()
}

fn parse_weekmask(text: &str) -> VtResult<[bool; 7]> {
    let invalid = || {
        VtError::config(format!(
            "weekmask: '{text}' must be 7 characters of 0 or 1, Monday first, with at least one 1."
        ))
    };
    let bytes = text.as_bytes();
    if bytes.len() != 7 {
        return Err(invalid());
    }
    let mut mask = [false; 7];
    for (slot, byte) in mask.iter_mut().zip(bytes) {
        match byte {
            b'0' => *slot = false,
            b'1' => *slot = true,
            _ => return Err(invalid()),
        }
    }
    if !mask.contains(&true) {
        return Err(invalid());
    }
    Ok(mask)
}

fn parse_sessions(texts: &[String]) -> VtResult<Vec<Session>> {
    let mut sessions = Vec::with_capacity(texts.len());
    for text in texts {
        let Some(session) = parse_session(text) else {
            return Err(VtError::config(format!(
                "trading_sessions: '{text}' is not HH:MM-HH:MM. Write it as 09:00-11:30."
            )));
        };
        sessions.push(session);
    }
    if sessions.is_empty() {
        return Err(VtError::config(
            "trading_sessions: a calendar needs at least one session such as 00:00-24:00.",
        ));
    }
    sessions.sort_by_key(|session| session.start_minute);
    Ok(sessions)
}

fn parse_holidays(texts: &[String]) -> VtResult<BTreeSet<NaiveDate>> {
    let mut holidays = BTreeSet::new();
    for text in texts {
        holidays.insert(parse_date_text(text)?);
    }
    Ok(holidays)
}

fn out_of_range(what: &str) -> VtError {
    VtError::config(format!(
        "date: {what} is outside the supported calendar range."
    ))
}

impl TradingCalendar {
    /// Builds the calendar of `profile`; a zone, session, weekmask or holiday that does not
    /// parse is a `ConfigError`.
    pub fn new(profile: &MarketProfile) -> VtResult<TradingCalendar> {
        Ok(TradingCalendar {
            tz: parse_timezone(&profile.timezone)?,
            sessions: parse_sessions(&profile.trading_sessions)?,
            weekmask: parse_weekmask(&profile.weekmask)?,
            holidays: parse_holidays(&profile.holidays)?,
        })
    }

    /// True when the weekmask trades on the weekday of `date` and `date` is not a holiday.
    pub fn is_trading_day(&self, date: NaiveDate) -> bool {
        let weekday = date.weekday().num_days_from_monday();
        let Ok(index) = usize::try_from(weekday) else {
            return false;
        };
        let Some(trades) = self.weekmask.get(index) else {
            return false;
        };
        *trades && !self.holidays.contains(&date)
    }

    /// The local date of `ts` in the profile time zone.
    ///
    /// The instant of a session that closes at 24:00 is the next local midnight, so it belongs
    /// to the next date; [`TradingCalendar::bar_start`] of a daily bar steps back one
    /// nanosecond first.
    pub fn trading_date(&self, ts: DateTime<Utc>) -> NaiveDate {
        utc_to_local(ts, self.tz).date()
    }

    /// The trading day `n` trading days after `date` (`n` below zero goes back, `0` is `date`).
    pub fn next_trading_day(&self, date: NaiveDate, n: i64) -> VtResult<NaiveDate> {
        if n.abs() > MAX_TRADING_DAY_STEPS {
            return Err(VtError::config(format!(
                "n: {n} is out of range. Pass at most {MAX_TRADING_DAY_STEPS} trading days \
                 either way."
            )));
        }
        let forward = n > 0;
        let mut day = date;
        for _ in 0..n.unsigned_abs() {
            day = self.step_to_trading_day(day, forward)?;
        }
        Ok(day)
    }

    /// The nearest trading day strictly after (or before) `date`.
    ///
    /// The weekmask has at least one trading weekday, so every 7 days without a holiday hold a
    /// trading day: the search ends within `7 * (holidays + 1)` days.
    fn step_to_trading_day(&self, date: NaiveDate, forward: bool) -> VtResult<NaiveDate> {
        let limit = 7 * (self.holidays.len() + 1);
        let mut day = date;
        for _ in 0..limit {
            let next = if forward {
                day.checked_add_days(Days::new(1))
            } else {
                day.checked_sub_days(Days::new(1))
            };
            day = next.ok_or_else(|| out_of_range("the next trading day"))?;
            if self.is_trading_day(day) {
                return Ok(day);
            }
        }
        Err(out_of_range("the next trading day"))
    }

    /// The UTC instant of `minute` after local midnight of `date`; 1440 is the next midnight.
    fn local_minute(&self, date: NaiveDate, minute: u32) -> VtResult<DateTime<Utc>> {
        let (day, minute) = if minute >= MINUTES_PER_DAY {
            let next = date.checked_add_days(Days::new(1));
            (next.ok_or_else(|| out_of_range("the session close"))?, 0)
        } else {
            (date, minute)
        };
        let time = NaiveTime::from_hms_opt(minute / 60, minute % 60, 0)
            .ok_or_else(|| VtError::internal(format!("minute {minute} is not a time of day")))?;
        Ok(local_to_utc(day.and_time(time), self.tz))
    }

    /// The UTC open of the first session of `date` (the weekmask and holidays are not read).
    pub fn session_open(&self, date: NaiveDate) -> VtResult<DateTime<Utc>> {
        let first = self
            .sessions
            .iter()
            .map(|session| session.start_minute)
            .min()
            .ok_or_else(|| VtError::internal("the calendar has no session"))?;
        self.local_minute(date, first)
    }

    /// The UTC close of the last session of `date`; for `00:00-24:00` the next local midnight.
    pub fn session_close(&self, date: NaiveDate) -> VtResult<DateTime<Utc>> {
        let last = self
            .sessions
            .iter()
            .map(|session| session.end_minute)
            .max()
            .ok_or_else(|| VtError::internal("the calendar has no session"))?;
        self.local_minute(date, last)
    }

    /// True when `ts` is inside a session (open included, close excluded) of a trading day.
    pub fn is_open(&self, ts: DateTime<Utc>) -> VtResult<bool> {
        let date = self.trading_date(ts);
        if !self.is_trading_day(date) {
            return Ok(false);
        }
        for session in &self.sessions {
            let open = self.local_minute(date, session.start_minute)?;
            let close = self.local_minute(date, session.end_minute)?;
            if open <= ts && ts < close {
                return Ok(true);
            }
        }
        Ok(false)
    }

    /// The start of the bar stamped `bar_end` (Spec 03, section 1.3).
    ///
    /// An intraday or weekly bar starts `interval` before its end. A daily bar (`1d`) starts at
    /// the first session open of its trading date, the date of the instant just before its end.
    pub fn bar_start(&self, bar_end: DateTime<Utc>, interval: &str) -> VtResult<DateTime<Utc>> {
        if canonical_interval(interval) == DAILY_INTERVAL {
            let last_instant = bar_end
                .checked_sub_signed(TimeDelta::nanoseconds(1))
                .ok_or_else(|| out_of_range("the bar start"))?;
            return self.session_open(self.trading_date(last_instant));
        }
        let length = TimeDelta::nanoseconds(interval_to_ns(interval)?);
        bar_end
            .checked_sub_signed(length)
            .ok_or_else(|| out_of_range("the bar start"))
    }

    /// The stamp of the daily bar of `date`: its session close.
    pub fn daily_bar_end(&self, date: NaiveDate) -> VtResult<DateTime<Utc>> {
        self.session_close(date)
    }

    /// Every trading day from `first` to `last`, both included; empty when `last < first`.
    /// A range longer than [`MAX_CALENDAR_SPAN_DAYS`] is a `ConfigError`.
    pub fn trading_days(&self, first: NaiveDate, last: NaiveDate) -> VtResult<Vec<NaiveDate>> {
        let span = last.signed_duration_since(first).num_days();
        if span > MAX_CALENDAR_SPAN_DAYS {
            return Err(VtError::config(format!(
                "range: {first} to {last} spans {span} days. Pass at most \
                 {MAX_CALENDAR_SPAN_DAYS} days."
            )));
        }
        let days = first
            .iter_days()
            .take_while(|day| *day <= last)
            .filter(|day| self.is_trading_day(*day))
            .collect();
        Ok(days)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn profile(sessions: &[&str], weekmask: &str) -> MarketProfile {
        let value = serde_json::json!({
            "market_id": "test_market",
            "currency": "USD",
            "timezone": "UTC",
            "trading_sessions": sessions,
            "weekmask": weekmask,
            "trading_days_per_year": 250,
            "allow_short": false,
            "lot_size": 1.0,
            "taker_fee_bps": 1.0,
        });
        MarketProfile::from_dict(&value).unwrap()
    }

    fn date(text: &str) -> NaiveDate {
        parse_date_text(text).unwrap()
    }

    #[test]
    fn date_text_is_exact() {
        assert_eq!(format_date_text(date("2026-03-02")), "2026-03-02");
        assert!(parse_date_text("2026-3-2").is_err());
        assert!(parse_date_text("2026-02-30").is_err());
        assert!(parse_date_text(" 2026-03-02").is_err());
    }

    #[test]
    fn a_bad_field_is_a_config_error() {
        let base = profile(&["00:00-24:00"], "1111111");
        let mut no_weekday = base.clone();
        no_weekday.weekmask = "0000000".into();
        let mut bad_holiday = base.clone();
        bad_holiday.holidays = vec!["2026-13-01".into()];
        let mut no_session = base.clone();
        no_session.trading_sessions = vec![];
        let mut bad_zone = base;
        bad_zone.timezone = "Mars/Olympus".into();
        for bad in [no_weekday, bad_holiday, no_session, bad_zone] {
            assert!(TradingCalendar::new(&bad).is_err());
        }
    }

    #[test]
    fn next_trading_day_bounds_its_step() {
        let calendar = TradingCalendar::new(&profile(&["00:00-24:00"], "1111111")).unwrap();
        let start = date("2026-01-01");
        assert!(calendar
            .next_trading_day(start, MAX_TRADING_DAY_STEPS + 1)
            .is_err());
        assert_eq!(calendar.next_trading_day(start, 0).unwrap(), start);
        assert_eq!(
            calendar.next_trading_day(start, -1).unwrap(),
            date("2025-12-31")
        );
    }

    #[test]
    fn trading_days_of_an_empty_range_is_empty() {
        let calendar = TradingCalendar::new(&profile(&["00:00-24:00"], "1111100")).unwrap();
        let days = calendar.trading_days(date("2026-01-02"), date("2026-01-01"));
        assert!(days.unwrap().is_empty());
        let long = calendar.trading_days(date("1900-01-01"), date("2026-01-01"));
        assert!(long.is_err());
    }
}
