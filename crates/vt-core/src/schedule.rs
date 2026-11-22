//! Schedule trigger math (Spec 32, sections 7.3 to 7.5).
//!
//! The 5-field cron subset, IANA time zones with the fixed daylight-saving rules, and the `once`
//! and `interval` triggers. Everything is pure: the caller passes the instant to search after and
//! the functions return fire times exactly; no clock, no I/O. The search walks local dates (at
//! most [`CRON_HORIZON_DAYS`]) instead of minutes, so a rare expression (29 February) is cheap.

use chrono::{
    DateTime, Datelike, Days, FixedOffset, LocalResult, NaiveDate, NaiveDateTime, Offset, TimeZone,
    Utc,
};
use chrono_tz::{GapInfo, Tz};

use crate::error::{VtError, VtResult};

/// Longest accepted cron expression (Spec 32, section 7.4).
const MAX_CRON_CHARS: usize = 100;

/// Days the cron search looks ahead: 9 years (Spec 32, section 7.4).
const CRON_HORIZON_DAYS: u64 = 3_288;

/// One parsed 5-field cron expression.
///
/// Each set is a bit mask: bit `n` set means the value `n` matches. The minute mask uses 0 to 59,
/// the hour mask 0 to 23, the day mask 1 to 31, the month mask 1 to 12 and the weekday mask 0 to 6
/// (Sunday is 0; an input 7 is normalized to 0). The two star flags remember whether the day and
/// weekday fields were written exactly as `*`, which decides the day rule.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct CronExpr {
    minute: u64,
    hour: u64,
    day: u64,
    month: u64,
    weekday: u64,
    day_star: bool,
    weekday_star: bool,
}

/// A schedule trigger (Spec 32, section 7.3).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Trigger {
    /// One instant; the time zone is for display only.
    Once {
        /// The fire instant in UTC.
        at: DateTime<Utc>,
    },
    /// Every `minutes` minutes after `anchor`.
    Interval {
        /// The distance between two fire times, 5 to 43 200 minutes.
        minutes: u32,
        /// The minute the trigger was set; fire times are `anchor + k * minutes`, `k >= 1`.
        anchor: DateTime<Utc>,
    },
    /// The cron expression evaluated in a time zone.
    Cron {
        /// The parsed expression.
        expr: CronExpr,
        /// The zone the wall-clock fields are read in.
        tz: Tz,
    },
}

/// True when `value` is in the bit set `mask`.
fn has(mask: u64, value: u64) -> bool {
    mask & (1u64 << value) != 0
}

fn cron_syntax(expr: &str, detail: &str) -> VtError {
    VtError::config(format!(
        "cron-syntax: '{expr}' is not a 5-field cron expression ({detail}). \
         Use 'minute hour day month weekday', for example '0 9 * * 1-5'."
    ))
}

fn cron_field(expr: &str, name: &str, detail: &str, low: u64, high: u64) -> VtError {
    VtError::config(format!(
        "cron-field: the {name} field of '{expr}' is invalid ({detail}). \
         Use values from {low} to {high}."
    ))
}

fn cron_frequency(expr: &str, detail: &str) -> VtError {
    VtError::config(format!(
        "cron-frequency: '{expr}' would fire more than once every 5 minutes ({detail}). \
         Space the minute values at least 5 apart."
    ))
}

fn cron_never(expr: &str) -> VtError {
    VtError::config(format!(
        "cron-never: '{expr}' has no fire time in the 9 years after 2000-01-01. \
         Check the day of month, month and day of week fields."
    ))
}

/// Reads a decimal number of a cron field; anything else is `cron-syntax`.
fn parse_digits(text: &str, name: &str, expr: &str) -> VtResult<u64> {
    if text.is_empty() || !text.bytes().all(|byte| byte.is_ascii_digit()) {
        return Err(cron_syntax(
            expr,
            &format!("the {name} value '{text}' is not a number"),
        ));
    }
    text.parse::<u64>()
        .map_err(|_| cron_syntax(expr, &format!("the {name} value '{text}' is too large")))
}

/// Parses one comma-separated field into a bit mask.
///
/// The grammar is the subset of Spec 32, section 7.4: `*`, `N`, `A-B`, `*/S` and `A-B/S`. A
/// malformed item is `cron-syntax`; a number outside the field range, a reversed range or a zero
/// step is `cron-field`.
fn parse_field(text: &str, name: &str, low: u64, high: u64, expr: &str) -> VtResult<u64> {
    let mut mask = 0u64;
    for item in text.split(',') {
        if item.is_empty() {
            return Err(cron_syntax(
                expr,
                &format!("the {name} field has an empty item"),
            ));
        }
        let (body, step_text) = match item.split_once('/') {
            Some((body, step)) => (body, Some(step)),
            None => (item, None),
        };
        if body.is_empty() {
            return Err(cron_syntax(
                expr,
                &format!("the {name} item '{item}' is incomplete"),
            ));
        }
        let step = match step_text {
            None => 1u64,
            Some(step_text) => parse_digits(step_text, name, expr)?,
        };
        if step == 0 {
            return Err(cron_field(
                expr,
                name,
                &format!("step 0 in item '{item}'"),
                low,
                high,
            ));
        }
        if body == "*" {
            let mut value = low;
            loop {
                mask |= 1u64 << value;
                match value.checked_add(step) {
                    Some(next) if next <= high => value = next,
                    _ => break,
                }
            }
        } else if let Some((start, end)) = body.split_once('-') {
            let start = parse_digits(start, name, expr)?;
            let end = parse_digits(end, name, expr)?;
            if start > end || start < low || end > high {
                return Err(cron_field(
                    expr,
                    name,
                    &format!("range '{body}' is out of order or outside {low}-{high}"),
                    low,
                    high,
                ));
            }
            let mut value = start;
            loop {
                mask |= 1u64 << value;
                match value.checked_add(step) {
                    Some(next) if next <= end => value = next,
                    _ => break,
                }
            }
        } else {
            if step_text.is_some() {
                return Err(cron_syntax(
                    expr,
                    &format!("the {name} item '{item}' needs a range before '/'"),
                ));
            }
            let value = parse_digits(body, name, expr)?;
            if value < low || value > high {
                return Err(cron_field(
                    expr,
                    name,
                    &format!("'{body}' is outside {low}-{high}"),
                    low,
                    high,
                ));
            }
            mask |= 1u64 << value;
        }
    }
    if mask == 0 {
        return Err(cron_syntax(
            expr,
            &format!("the {name} field matches no value"),
        ));
    }
    Ok(mask)
}

/// Maps weekday 7 to Sunday 0 so the mask has bits 0 to 6 only.
fn normalize_weekday(mask: u64) -> u64 {
    if has(mask, 7) {
        (mask & !(1u64 << 7)) | 1
    } else {
        mask
    }
}

/// Refuses an expression that fires less than 5 minutes after its previous fire (Spec 32, 7.4).
fn check_frequency(expr: &CronExpr, text: &str) -> VtResult<()> {
    let mut previous: Option<u64> = None;
    let mut first: Option<u64> = None;
    let mut last: Option<u64> = None;
    for minute in 0..60u64 {
        if !has(expr.minute, minute) {
            continue;
        }
        if first.is_none() {
            first = Some(minute);
        }
        if let Some(previous) = previous {
            if minute - previous < 5 {
                return Err(cron_frequency(
                    text,
                    &format!(
                        "minutes {previous} and {minute} are {} apart",
                        minute - previous
                    ),
                ));
            }
        }
        previous = Some(minute);
        last = Some(minute);
    }
    // Two adjacent hours (including 23 and 0) make the last minute of one hour and the first of
    // the next consecutive fire times.
    let adjacent_hours =
        (0..24u64).any(|hour| has(expr.hour, hour) && has(expr.hour, (hour + 1) % 24));
    if adjacent_hours {
        if let (Some(first), Some(last)) = (first, last) {
            let gap = first + (60 - last);
            if gap < 5 {
                return Err(cron_frequency(
                    text,
                    &format!(
                        "the last minute {last} of one hour and the first minute {first} of the \
                         next are {gap} apart"
                    ),
                ));
            }
        }
    }
    Ok(())
}

/// Refuses an expression that has no fire time in the 9 years after 2000-01-01 (Spec 32, 7.4).
fn check_never(expr: &CronExpr, text: &str) -> VtResult<()> {
    let start = NaiveDate::from_ymd_opt(2000, 1, 1)
        .ok_or_else(|| VtError::internal("the fixed cron start date is invalid"))?;
    for offset in 0..CRON_HORIZON_DAYS {
        let Some(date) = start.checked_add_days(Days::new(offset)) else {
            break;
        };
        if expr.matches_date(date) {
            return Ok(());
        }
    }
    Err(cron_never(text))
}

/// Parses a 5-field cron expression and applies the frequency and never rules of Spec 32, 7.4.
///
/// Returns `ConfigError` whose message starts with `cron-syntax:`, `cron-field:`,
/// `cron-frequency:` or `cron-never:`.
pub fn parse_cron(expr: &str) -> VtResult<CronExpr> {
    if expr.chars().count() > MAX_CRON_CHARS {
        return Err(cron_syntax(
            expr,
            &format!("it is longer than {MAX_CRON_CHARS} characters"),
        ));
    }
    let parts: Vec<&str> = expr.split_whitespace().collect();
    let [minute, hour, day, month, weekday] = parts.as_slice() else {
        return Err(cron_syntax(
            expr,
            &format!("got {} fields instead of 5", parts.len()),
        ));
    };
    let parsed = CronExpr {
        minute: parse_field(minute, "minute", 0, 59, expr)?,
        hour: parse_field(hour, "hour", 0, 23, expr)?,
        day: parse_field(day, "day of month", 1, 31, expr)?,
        month: parse_field(month, "month", 1, 12, expr)?,
        weekday: normalize_weekday(parse_field(weekday, "day of week", 0, 7, expr)?),
        day_star: *day == "*",
        weekday_star: *weekday == "*",
    };
    check_frequency(&parsed, expr)?;
    check_never(&parsed, expr)?;
    Ok(parsed)
}

/// Parses an IANA time zone name accepted by `chrono-tz`; anything else is `timezone:`.
pub fn parse_timezone(name: &str) -> VtResult<Tz> {
    name.parse::<Tz>().map_err(|_| {
        VtError::config(format!(
            "timezone: unknown time zone '{name}'. Use an IANA name such as Asia/Ho_Chi_Minh or UTC."
        ))
    })
}

/// The exact UTC wire form of the schedule functions.
const UTC_WIRE_FORMAT: &str = "%Y-%m-%dT%H:%M:%SZ";

/// The exact local wire form of the schedule functions.
const LOCAL_WIRE_FORMAT: &str = "%Y-%m-%dT%H:%M:%S";

fn time_error(text: &str, form: &str, example: &str) -> VtError {
    VtError::config(format!(
        "time: '{text}' is not a time with the exact form {form}. Write it as {example}."
    ))
}

/// Parses a UTC time that is exactly `YYYY-MM-DDTHH:MM:SSZ`; anything else is `time:`.
pub fn parse_utc_text(text: &str) -> VtResult<DateTime<Utc>> {
    match NaiveDateTime::parse_from_str(text, UTC_WIRE_FORMAT) {
        Ok(naive) if naive.format(UTC_WIRE_FORMAT).to_string() == text => {
            Ok(DateTime::from_naive_utc_and_offset(naive, Utc))
        }
        _ => Err(time_error(
            text,
            "YYYY-MM-DDTHH:MM:SSZ",
            "2026-11-22T05:00:00Z",
        )),
    }
}

/// Formats a UTC time as `YYYY-MM-DDTHH:MM:SSZ`.
pub fn format_utc_text(at: DateTime<Utc>) -> String {
    at.format(UTC_WIRE_FORMAT).to_string()
}

/// Parses a local time that is exactly `YYYY-MM-DDTHH:MM:SS`; anything else is `time:`.
pub fn parse_local_text(text: &str) -> VtResult<NaiveDateTime> {
    match NaiveDateTime::parse_from_str(text, LOCAL_WIRE_FORMAT) {
        Ok(naive) if naive.format(LOCAL_WIRE_FORMAT).to_string() == text => Ok(naive),
        _ => Err(time_error(
            text,
            "YYYY-MM-DDTHH:MM:SS",
            "2026-11-22T12:00:00",
        )),
    }
}

/// Formats a local time as `YYYY-MM-DDTHH:MM:SS`.
pub fn format_local_text(local: NaiveDateTime) -> String {
    local.format(LOCAL_WIRE_FORMAT).to_string()
}

/// The UTC instant of a `local` wall-clock time in `tz` (Spec 32, section 7.5).
///
/// A non-existent local time (spring-forward gap) uses the UTC offset in effect just before the
/// transition, so `02:30` in a one-hour gap becomes `03:30` in the new local time. An ambiguous
/// local time (fall-back fold) uses the earlier instant.
pub fn local_to_utc(local: NaiveDateTime, tz: Tz) -> DateTime<Utc> {
    match tz.from_local_datetime(&local) {
        LocalResult::Single(at) => at.with_timezone(&Utc),
        LocalResult::Ambiguous(first, second) => {
            let earlier = if first <= second { first } else { second };
            earlier.with_timezone(&Utc)
        }
        LocalResult::None => match offset_before_gap(local, tz) {
            Some(offset) => utc_from_offset(local, offset),
            None => local.and_utc(),
        },
    }
}

/// The offset in effect just before the gap that contains `local`.
fn offset_before_gap(local: NaiveDateTime, tz: Tz) -> Option<FixedOffset> {
    let info = GapInfo::new(&local, &tz)?;
    let (_, offset) = info.begin?;
    Some(offset.fix())
}

/// Reads `local` with `offset`; a value that overflows the calendar falls back to the wall clock.
fn utc_from_offset(local: NaiveDateTime, offset: FixedOffset) -> DateTime<Utc> {
    match local.checked_sub_offset(offset) {
        Some(naive) => DateTime::from_naive_utc_and_offset(naive, Utc),
        None => local.and_utc(),
    }
}

/// The wall-clock time of `at` in `tz`.
pub fn utc_to_local(at: DateTime<Utc>, tz: Tz) -> NaiveDateTime {
    at.with_timezone(&tz).naive_local()
}

impl CronExpr {
    /// True when the day rule of Spec 32, 7.4 accepts `date`.
    fn matches_date(&self, date: NaiveDate) -> bool {
        if !has(self.month, u64::from(date.month())) {
            return false;
        }
        let day_matches = has(self.day, u64::from(date.day()));
        let weekday_matches = has(
            self.weekday,
            u64::from(date.weekday().num_days_from_sunday()),
        );
        if self.day_star {
            weekday_matches
        } else if self.weekday_star {
            day_matches
        } else {
            day_matches || weekday_matches
        }
    }

    /// The number of fire times in one local day.
    fn per_day(&self) -> u32 {
        self.minute.count_ones() * self.hour.count_ones()
    }

    /// Every local minute of `date` that matches, converted to UTC and kept when after `after`.
    fn best_on(&self, date: NaiveDate, tz: Tz, after: DateTime<Utc>) -> Option<DateTime<Utc>> {
        let mut best: Option<DateTime<Utc>> = None;
        for hour in 0..24u64 {
            if !has(self.hour, hour) {
                continue;
            }
            for minute in 0..60u64 {
                if !has(self.minute, minute) {
                    continue;
                }
                let hour = u32::try_from(hour).ok()?;
                let minute = u32::try_from(minute).ok()?;
                let Some(local) = date.and_hms_opt(hour, minute, 0) else {
                    continue;
                };
                let at = local_to_utc(local, tz);
                if at > after && best.is_none_or(|current| at < current) {
                    best = Some(at);
                }
            }
        }
        best
    }
}

/// The first cron fire time strictly after `after`, searching local dates for at most 9 years.
fn next_cron(expr: CronExpr, tz: Tz, after: DateTime<Utc>) -> Option<DateTime<Utc>> {
    let after_local = utc_to_local(after, tz);
    let start = after_local.date().checked_sub_days(Days::new(1))?;
    for offset in 0..CRON_HORIZON_DAYS {
        let date = start.checked_add_days(Days::new(offset))?;
        if !expr.matches_date(date) {
            continue;
        }
        if let Some(next) = expr.best_on(date, tz, after) {
            return Some(next);
        }
    }
    None
}

/// The first interval fire time strictly after `after`.
fn next_interval(
    minutes: u32,
    anchor: DateTime<Utc>,
    after: DateTime<Utc>,
) -> Option<DateTime<Utc>> {
    let step = i64::from(minutes).checked_mul(60)?;
    if step <= 0 {
        return None;
    }
    if after < anchor {
        return anchor.checked_add_signed(chrono::Duration::seconds(step));
    }
    let elapsed = after.signed_duration_since(anchor).num_seconds();
    let k = elapsed.checked_div(step)?.checked_add(1)?;
    let candidate = anchor.checked_add_signed(chrono::Duration::seconds(k.checked_mul(step)?))?;
    if candidate > after {
        Some(candidate)
    } else {
        anchor.checked_add_signed(chrono::Duration::seconds(
            k.checked_add(1)?.checked_mul(step)?,
        ))
    }
}

/// The first fire time strictly after `after` (Spec 32, section 8.1).
pub fn next_after(trigger: &Trigger, after: DateTime<Utc>) -> Option<DateTime<Utc>> {
    match trigger {
        Trigger::Once { at } => (*at > after).then_some(*at),
        Trigger::Interval { minutes, anchor } => next_interval(*minutes, *anchor, after),
        Trigger::Cron { expr, tz } => next_cron(*expr, *tz, after),
    }
}

/// The first `n` fire times strictly after `after`, ascending; fewer when the horizon ends.
pub fn next_n(trigger: &Trigger, after: DateTime<Utc>, n: usize) -> Vec<DateTime<Utc>> {
    let mut out = Vec::new();
    let mut cursor = after;
    while out.len() < n {
        let Some(next) = next_after(trigger, cursor) else {
            break;
        };
        out.push(next);
        cursor = next;
    }
    out
}

/// Fire times per day: 1 for `once`, `ceil(1440 / minutes)` for `interval`, the product of the
/// minute and hour sets for `cron` (Spec 32, section 8.1).
pub fn fires_per_day(trigger: &Trigger) -> u32 {
    match trigger {
        Trigger::Once { .. } => 1,
        Trigger::Interval { minutes, .. } => interval_fires_per_day(*minutes),
        Trigger::Cron { expr, .. } => cron_fires_per_day(expr),
    }
}

/// Fire times per day of an interval: `ceil(1440 / minutes)`.
pub fn interval_fires_per_day(minutes: u32) -> u32 {
    let minutes = u64::from(minutes).max(1);
    u32::try_from(1_440u64.div_ceil(minutes)).unwrap_or(u32::MAX)
}

/// Fire times per day of a cron expression: the sizes of the minute and hour sets (7.4).
pub fn cron_fires_per_day(expr: &CronExpr) -> u32 {
    expr.per_day()
}

#[cfg(test)]
mod tests {
    use super::*;
    use chrono::Timelike;
    use proptest::prelude::*;

    fn utc(text: &str) -> DateTime<Utc> {
        DateTime::parse_from_rfc3339(text)
            .unwrap()
            .with_timezone(&Utc)
    }

    fn zone(name: &str) -> Tz {
        parse_timezone(name).unwrap()
    }

    fn cron(expr: &str, tz: &str) -> Trigger {
        Trigger::Cron {
            expr: parse_cron(expr).unwrap(),
            tz: zone(tz),
        }
    }

    fn local(year: i32, month: u32, day: u32, hour: u32, minute: u32) -> NaiveDateTime {
        NaiveDate::from_ymd_opt(year, month, day)
            .unwrap()
            .and_hms_opt(hour, minute, 0)
            .unwrap()
    }

    fn text(times: Vec<DateTime<Utc>>) -> Vec<String> {
        times
            .into_iter()
            .map(|at| at.format("%Y-%m-%dT%H:%M:%SZ").to_string())
            .collect()
    }

    fn reason(err: &VtError) -> &str {
        err.message.split(':').next().unwrap_or("")
    }

    #[test]
    fn cron_weekdays_in_ho_chi_minh() {
        let trigger = cron("0 9 * * 1-5", "Asia/Ho_Chi_Minh");
        let times = next_n(&trigger, utc("2026-11-22T00:00:00Z"), 5);
        assert_eq!(
            text(times),
            [
                "2026-11-23T02:00:00Z",
                "2026-11-24T02:00:00Z",
                "2026-11-25T02:00:00Z",
                "2026-11-26T02:00:00Z",
                "2026-11-27T02:00:00Z",
            ]
        );
    }

    #[test]
    fn cron_spring_gap_uses_the_offset_before_the_transition() {
        let trigger = cron("30 2 * * *", "America/New_York");
        let times = next_n(&trigger, utc("2027-03-13T12:00:00Z"), 2);
        assert_eq!(
            text(times),
            ["2027-03-14T07:30:00Z", "2027-03-15T06:30:00Z"]
        );
    }

    #[test]
    fn cron_fall_fold_uses_the_earlier_instant() {
        let trigger = cron("30 1 * * *", "America/New_York");
        let times = next_n(&trigger, utc("2027-11-06T12:00:00Z"), 2);
        assert_eq!(
            text(times),
            ["2027-11-07T05:30:00Z", "2027-11-08T06:30:00Z"]
        );
    }

    #[test]
    fn cron_day_of_month_or_weekday() {
        let trigger = cron("0 9 13 * 5", "UTC");
        let times = next_n(&trigger, utc("2026-11-12T00:00:00Z"), 6);
        assert_eq!(
            text(times),
            [
                "2026-11-13T09:00:00Z",
                "2026-11-20T09:00:00Z",
                "2026-11-27T09:00:00Z",
                "2026-12-04T09:00:00Z",
                "2026-12-11T09:00:00Z",
                "2026-12-13T09:00:00Z",
            ]
        );
    }

    #[test]
    fn cron_leap_day() {
        let trigger = cron("0 0 29 2 *", "UTC");
        let times = next_n(&trigger, utc("2026-01-01T00:00:00Z"), 1);
        assert_eq!(text(times), ["2028-02-29T00:00:00Z"]);
    }

    #[test]
    fn interval_is_strictly_after() {
        let trigger = Trigger::Interval {
            minutes: 30,
            anchor: utc("2026-11-22T05:00:00Z"),
        };
        assert_eq!(
            text(next_n(&trigger, utc("2026-11-22T05:45:00Z"), 2)),
            ["2026-11-22T06:00:00Z", "2026-11-22T06:30:00Z"]
        );
        assert_eq!(
            text(next_n(&trigger, utc("2026-11-22T06:00:00Z"), 1)),
            ["2026-11-22T06:30:00Z"]
        );
    }

    #[test]
    fn once_fires_once() {
        let trigger = Trigger::Once {
            at: utc("2026-12-01T02:00:00Z"),
        };
        assert_eq!(
            text(next_n(&trigger, utc("2026-11-22T05:00:00Z"), 1)),
            ["2026-12-01T02:00:00Z"]
        );
        assert!(next_n(&trigger, utc("2026-12-01T02:00:00Z"), 1).is_empty());
    }

    #[test]
    fn cron_refusals_use_the_spec_reasons() {
        for (expr, expected) in [
            ("*/2 * * * *", "cron-frequency"),
            ("0,2 9 * * *", "cron-frequency"),
            ("58,1 9,10 * * *", "cron-frequency"),
            ("0 0 31 2 *", "cron-never"),
            ("60 * * * *", "cron-field"),
            ("0 24 * * *", "cron-field"),
            ("5-1 * * * *", "cron-field"),
            ("*/0 * * * *", "cron-field"),
            ("* * * *", "cron-syntax"),
            ("0 9 * * MON", "cron-syntax"),
            ("1/2 * * * *", "cron-syntax"),
        ] {
            let err = parse_cron(expr).unwrap_err();
            assert_eq!(reason(&err), expected, "{expr}: {}", err.message);
        }
        assert!(parse_cron("55 9,10 * * *").is_ok());
    }

    #[test]
    fn timezone_refusal() {
        let err = parse_timezone("Mars/Base").unwrap_err();
        assert_eq!(reason(&err), "timezone");
        assert!(parse_timezone("Asia/Ho_Chi_Minh").is_ok());
    }

    #[test]
    fn wire_time_formats_are_exact() {
        assert_eq!(
            parse_utc_text("2026-11-22T05:00:00Z").unwrap(),
            utc("2026-11-22T05:00:00Z")
        );
        assert_eq!(
            format_utc_text(utc("2026-11-22T05:00:00Z")),
            "2026-11-22T05:00:00Z"
        );
        assert_eq!(
            parse_local_text("2026-11-22T12:00:00").unwrap(),
            local(2026, 11, 22, 12, 0)
        );
        assert_eq!(
            format_local_text(local(2026, 11, 22, 12, 0)),
            "2026-11-22T12:00:00"
        );
        for text in [
            "2026-11-22 05:00:00Z",
            "2026-11-22T05:00:00",
            "2026-11-22T05:00:00+00:00",
        ] {
            assert_eq!(reason(&parse_utc_text(text).unwrap_err()), "time", "{text}");
        }
        for text in ["2026-11-22T05:00:00Z", "2026-11-22 05:00:00"] {
            assert_eq!(
                reason(&parse_local_text(text).unwrap_err()),
                "time",
                "{text}"
            );
        }
    }

    #[test]
    fn local_to_utc_gap_and_fold() {
        let ny = zone("America/New_York");
        assert_eq!(
            local_to_utc(local(2027, 3, 14, 2, 30), ny),
            utc("2027-03-14T07:30:00Z")
        );
        assert_eq!(
            local_to_utc(local(2027, 11, 7, 1, 30), ny),
            utc("2027-11-07T05:30:00Z")
        );
        assert_eq!(
            utc_to_local(utc("2027-11-07T05:30:00Z"), ny),
            local(2027, 11, 7, 1, 30)
        );
        assert_eq!(
            utc_to_local(utc("2027-11-07T06:30:00Z"), ny),
            local(2027, 11, 7, 1, 30)
        );
        assert_eq!(
            utc_to_local(utc("2027-03-14T07:30:00Z"), ny),
            local(2027, 3, 14, 3, 30)
        );
    }

    #[test]
    fn fires_per_day_counts() {
        let once = Trigger::Once {
            at: utc("2026-12-01T02:00:00Z"),
        };
        assert_eq!(fires_per_day(&once), 1);
        for (minutes, expected) in [(5, 288), (30, 48), (1_440, 1), (43_200, 1)] {
            let trigger = Trigger::Interval {
                minutes,
                anchor: utc("2026-11-22T05:00:00Z"),
            };
            assert_eq!(fires_per_day(&trigger), expected, "{minutes}");
        }
        assert_eq!(fires_per_day(&cron("0 9 * * 1-5", "UTC")), 1);
        assert_eq!(fires_per_day(&cron("*/5 * * * *", "UTC")), 288);
        assert_eq!(fires_per_day(&cron("0 0-23/2 * * *", "UTC")), 12);
    }

    #[test]
    fn weekday_seven_is_sunday() {
        let trigger = cron("0 0 * * 7", "UTC");
        // 2026-11-22 is a Sunday.
        assert_eq!(
            text(next_n(&trigger, utc("2026-11-21T00:00:00Z"), 1)),
            ["2026-11-22T00:00:00Z"]
        );
    }

    fn field(options: &'static [&'static str]) -> impl Strategy<Value = String> {
        prop::sample::select(options).prop_map(str::to_string)
    }

    fn cron_text() -> impl Strategy<Value = String> {
        (
            field(&["0", "5", "0,5,10", "*/5", "0-30/10", "55", "*/15", "12,42"]),
            field(&["9", "*", "9,10", "0-23/2", "0,12", "0,23", "*/6"]),
            field(&["*", "13", "1-7", "*/2", "29"]),
            field(&["*", "2", "1-6", "*/3"]),
            field(&["*", "1-5", "5", "0,7"]),
        )
            .prop_map(|(minute, hour, day, month, weekday)| {
                format!("{minute} {hour} {day} {month} {weekday}")
            })
    }

    proptest! {
        #[test]
        fn next_after_is_strictly_later_and_matches(
            expression in cron_text(),
            seconds in 1_700_000_000i64..1_800_000_000i64,
        ) {
            let expr = parse_cron(&expression).expect("generated expression is valid");
            let tz = zone("Asia/Ho_Chi_Minh");
            let trigger = Trigger::Cron { expr, tz };
            let after = DateTime::from_timestamp_secs(seconds).expect("timestamp in range");
            let next = next_after(&trigger, after);
            prop_assert!(next.is_some(), "no fire time for '{}' after {}", expression, after);
            let next = next.expect("checked above");
            prop_assert!(next > after, "'{}' returned {} for {}", expression, next, after);
            let local = utc_to_local(next, tz);
            prop_assert!(expr.matches_date(local.date()), "'{}' on {}", expression, local);
            prop_assert!(has(expr.minute, u64::from(local.time().minute())));
            prop_assert!(has(expr.hour, u64::from(local.time().hour())));
        }
    }
}
