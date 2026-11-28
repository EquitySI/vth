//! `TradingCalendar` on the worked examples of Spec 07, section 4, a 24x7 profile and a
//! session-based weekday profile: holiday, weekend, year boundary and daylight saving.
#![allow(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::panic,
    clippy::indexing_slicing,
    reason = "tests may use them"
)]

use chrono::{DateTime, NaiveDate, Utc};
use serde_json::{json, Value};
use vt_core::calendar::{format_date_text, parse_date_text, TradingCalendar};
use vt_core::profile::MarketProfile;
use vt_core::schedule::{format_utc_text, parse_utc_text};

fn calendar(value: Value) -> TradingCalendar {
    let profile = MarketProfile::from_dict(&value).unwrap();
    TradingCalendar::new(&profile).unwrap()
}

/// The calendar fields of the built-in `binance_spot` profile (Spec 07, section 5.1).
fn binance_spot() -> TradingCalendar {
    calendar(json!({
        "market_id": "binance_spot",
        "currency": "USDT",
        "timezone": "UTC",
        "trading_sessions": ["00:00-24:00"],
        "weekmask": "1111111",
        "trading_days_per_year": 365,
        "allow_short": false,
        "lot_size": 0.00001,
        "taker_fee_bps": 10.0,
    }))
}

/// A weekday profile with a lunch break in Asia/Ho_Chi_Minh (UTC+7, no daylight saving).
fn weekday_sessions(holidays: &[&str]) -> TradingCalendar {
    calendar(json!({
        "market_id": "weekday_sessions",
        "currency": "VND",
        "timezone": "Asia/Ho_Chi_Minh",
        "trading_sessions": ["09:00-11:30", "13:00-15:00"],
        "weekmask": "1111100",
        "holidays": holidays,
        "trading_days_per_year": 250,
        "allow_short": false,
        "lot_size": 100.0,
        "taker_fee_bps": 15.0,
    }))
}

fn date(text: &str) -> NaiveDate {
    parse_date_text(text).unwrap()
}

fn utc(text: &str) -> DateTime<Utc> {
    parse_utc_text(text).unwrap()
}

#[test]
fn binance_spot_daily_bar_end_is_the_next_utc_midnight() {
    let end = binance_spot().daily_bar_end(date("2026-03-02")).unwrap();
    assert_eq!(format_utc_text(end), "2026-03-03T00:00:00Z");
}

#[test]
fn binance_spot_bar_start_of_a_60m_bar() {
    let start = binance_spot()
        .bar_start(utc("2026-03-02T13:00:00Z"), "60m")
        .unwrap();
    assert_eq!(format_utc_text(start), "2026-03-02T12:00:00Z");
    let legacy = binance_spot()
        .bar_start(utc("2026-03-02T13:00:00Z"), "1h")
        .unwrap();
    assert_eq!(legacy, start);
}

#[test]
fn binance_spot_trades_on_sunday() {
    assert!(binance_spot().is_trading_day(date("2026-03-01")));
}

#[test]
fn binance_spot_next_trading_day_crosses_the_year() {
    let next = binance_spot()
        .next_trading_day(date("2026-12-31"), 1)
        .unwrap();
    assert_eq!(format_date_text(next), "2027-01-01");
}

#[test]
fn binance_spot_daily_bar_starts_at_midnight_of_its_date() {
    let cal = binance_spot();
    let end = cal.daily_bar_end(date("2026-03-02")).unwrap();
    let start = cal.bar_start(end, "1d").unwrap();
    assert_eq!(format_utc_text(start), "2026-03-02T00:00:00Z");
    assert_eq!(cal.trading_date(end), date("2026-03-03"));
}

#[test]
fn binance_spot_is_open_at_every_instant() {
    let cal = binance_spot();
    assert!(cal.is_open(utc("2026-03-01T00:00:00Z")).unwrap());
    assert!(cal.is_open(utc("2026-03-01T23:59:59Z")).unwrap());
}

#[test]
fn weekday_daily_bar_end_is_the_close_of_the_last_session() {
    let cal = weekday_sessions(&[]);
    let open = cal.session_open(date("2026-03-02")).unwrap();
    let end = cal.daily_bar_end(date("2026-03-02")).unwrap();
    assert_eq!(format_utc_text(open), "2026-03-02T02:00:00Z");
    assert_eq!(format_utc_text(end), "2026-03-02T08:00:00Z");
    assert_eq!(cal.session_close(date("2026-03-02")).unwrap(), end);
    assert_eq!(cal.bar_start(end, "1d").unwrap(), open);
}

#[test]
fn weekday_is_open_inside_sessions_only() {
    let cal = weekday_sessions(&[]);
    let cases = [
        ("2026-03-02T01:59:59Z", false),
        ("2026-03-02T02:00:00Z", true),
        ("2026-03-02T04:29:59Z", true),
        ("2026-03-02T04:30:00Z", false),
        ("2026-03-02T05:00:00Z", false),
        ("2026-03-02T06:00:00Z", true),
        ("2026-03-02T07:59:59Z", true),
        ("2026-03-02T08:00:00Z", false),
        ("2026-03-07T03:00:00Z", false),
    ];
    for (ts, open) in cases {
        assert_eq!(cal.is_open(utc(ts)).unwrap(), open, "{ts}");
    }
}

#[test]
fn weekday_trading_date_is_the_local_date() {
    let cal = weekday_sessions(&[]);
    assert_eq!(
        cal.trading_date(utc("2026-03-02T16:59:59Z")),
        date("2026-03-02")
    );
    assert_eq!(
        cal.trading_date(utc("2026-03-02T17:00:00Z")),
        date("2026-03-03")
    );
}

#[test]
fn weekday_skips_the_weekend() {
    let cal = weekday_sessions(&[]);
    assert!(!cal.is_trading_day(date("2026-03-07")));
    assert!(!cal.is_trading_day(date("2026-03-08")));
    let friday = date("2026-03-06");
    assert_eq!(cal.next_trading_day(friday, 1).unwrap(), date("2026-03-09"));
    assert_eq!(cal.next_trading_day(friday, 2).unwrap(), date("2026-03-10"));
    assert_eq!(
        cal.next_trading_day(date("2026-03-09"), -1).unwrap(),
        friday
    );
}

#[test]
fn weekday_skips_a_holiday() {
    let cal = weekday_sessions(&["2026-03-04"]);
    assert!(!cal.is_trading_day(date("2026-03-04")));
    assert!(!cal.is_open(utc("2026-03-04T03:00:00Z")).unwrap());
    let next = cal.next_trading_day(date("2026-03-03"), 1).unwrap();
    assert_eq!(next, date("2026-03-05"));
    let days = cal
        .trading_days(date("2026-03-02"), date("2026-03-08"))
        .unwrap();
    let shown: Vec<String> = days.into_iter().map(format_date_text).collect();
    assert_eq!(
        shown,
        ["2026-03-02", "2026-03-03", "2026-03-05", "2026-03-06"]
    );
}

#[test]
fn weekday_crosses_the_year_boundary() {
    let plain = weekday_sessions(&[]);
    let next = plain.next_trading_day(date("2026-12-31"), 1).unwrap();
    assert_eq!(next, date("2027-01-01"));
    let new_year = weekday_sessions(&["2027-01-01"]);
    let next = new_year.next_trading_day(date("2026-12-31"), 1).unwrap();
    assert_eq!(next, date("2027-01-04"));
    let back = new_year.next_trading_day(date("2027-01-04"), -1).unwrap();
    assert_eq!(back, date("2026-12-31"));
}

#[test]
fn a_session_follows_daylight_saving() {
    let cal = calendar(json!({
        "market_id": "new_york",
        "currency": "USD",
        "timezone": "America/New_York",
        "trading_sessions": ["09:30-16:00"],
        "weekmask": "1111100",
        "trading_days_per_year": 252,
        "allow_short": true,
        "lot_size": 1.0,
        "taker_fee_bps": 1.0,
    }));
    let before = cal.session_open(date("2026-03-06")).unwrap();
    let after = cal.session_open(date("2026-03-09")).unwrap();
    assert_eq!(format_utc_text(before), "2026-03-06T14:30:00Z");
    assert_eq!(format_utc_text(after), "2026-03-09T13:30:00Z");
    let close = cal.daily_bar_end(date("2026-03-09")).unwrap();
    assert_eq!(format_utc_text(close), "2026-03-09T20:00:00Z");
}

#[test]
fn an_unknown_interval_is_a_config_error() {
    let result = binance_spot().bar_start(utc("2026-03-02T13:00:00Z"), "7m");
    assert!(result.is_err());
}
