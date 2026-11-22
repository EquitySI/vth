//! Schedule trigger functions exposed to Python (Spec 32, section 8.1).
//!
//! Four thin bindings over `vt_core::schedule`: `schedule_next`, `schedule_check`,
//! `schedule_local_to_utc` and `schedule_utc_to_local`. Times are UTC
//! `YYYY-MM-DDTHH:MM:SSZ`; local times are `YYYY-MM-DDTHH:MM:SS`. Every failure is a
//! `ConfigError` whose message starts with the reason (`kind`, `time`, `count`, `interval`,
//! `timezone`, `cron-syntax`, `cron-field`, `cron-frequency`, `cron-never`).

use pyo3::prelude::*;
use vt_core::error::VtError;
use vt_core::schedule::{
    cron_fires_per_day, format_local_text, format_utc_text, interval_fires_per_day, local_to_utc,
    next_n, parse_cron, parse_local_text, parse_timezone, parse_utc_text, utc_to_local, Trigger,
};

use crate::errors::VtPyResult;

/// Smallest interval in minutes.
const MIN_INTERVAL_MINUTES: u32 = 5;
/// Largest interval in minutes (30 days).
const MAX_INTERVAL_MINUTES: u32 = 43_200;
/// Smallest `count` of `schedule_next`.
const MIN_COUNT: i64 = 1;
/// Largest `count` of `schedule_next`.
const MAX_COUNT: i64 = 1_000;

fn kind_error(kind: &str) -> VtError {
    VtError::config(format!(
        "kind: unknown trigger kind '{kind}'. Use 'once', 'interval' or 'cron'."
    ))
}

/// Validates a zone that is optional for `once` and `interval`.
fn validate_optional_timezone(name: &str) -> VtPyResult<()> {
    if name.is_empty() {
        return Ok(());
    }
    parse_timezone(name).map(|_| ())?;
    Ok(())
}

/// Parses the interval spec: a whole number of minutes from 5 to 43 200.
fn parse_interval_minutes(spec: &str) -> VtPyResult<u32> {
    let invalid = || {
        VtError::config(format!(
            "interval: '{spec}' is not a whole number of minutes between {MIN_INTERVAL_MINUTES} \
             and {MAX_INTERVAL_MINUTES}. Use a value such as 30."
        ))
    };
    if spec.is_empty() || !spec.bytes().all(|byte| byte.is_ascii_digit()) {
        return Err(invalid().into());
    }
    let minutes = spec.parse::<u32>().map_err(|_| invalid())?;
    if !(MIN_INTERVAL_MINUTES..=MAX_INTERVAL_MINUTES).contains(&minutes) {
        return Err(invalid().into());
    }
    Ok(minutes)
}

/// Validates the requested number of future fire times.
fn check_count(count: i64) -> VtPyResult<usize> {
    if !(MIN_COUNT..=MAX_COUNT).contains(&count) {
        return Err(VtError::config(format!(
            "count: {count} is out of range {MIN_COUNT}-{MAX_COUNT}. \
             Pass a count between 1 and 1000."
        ))
        .into());
    }
    usize::try_from(count)
        .map_err(|_| VtError::internal(format!("count {count} cannot be a length")).into())
}

/// Builds a trigger from the wire strings of `schedule_next`.
fn build_trigger(kind: &str, spec: &str, timezone: &str, anchor: &str) -> VtPyResult<Trigger> {
    match kind {
        "once" => {
            validate_optional_timezone(timezone)?;
            Ok(Trigger::Once {
                at: parse_utc_text(spec)?,
            })
        }
        "interval" => {
            validate_optional_timezone(timezone)?;
            Ok(Trigger::Interval {
                minutes: parse_interval_minutes(spec)?,
                anchor: parse_utc_text(anchor)?,
            })
        }
        "cron" => {
            let expr = parse_cron(spec)?;
            let tz = parse_timezone(timezone)?;
            Ok(Trigger::Cron { expr, tz })
        }
        other => Err(kind_error(other).into()),
    }
}

/// The first `count` fire times strictly after `after`, as UTC strings in ascending order.
#[pyfunction]
pub fn schedule_next(
    py: Python<'_>,
    kind: &str,
    spec: &str,
    timezone: &str,
    anchor: &str,
    after: &str,
    count: i64,
) -> VtPyResult<Vec<String>> {
    let trigger = build_trigger(kind, spec, timezone, anchor)?;
    let after = parse_utc_text(after)?;
    let count = check_count(count)?;
    let times = py.detach(move || next_n(&trigger, after, count));
    Ok(times.into_iter().map(format_utc_text).collect())
}

/// Fire times per day of a trigger (Spec 32, section 8.1).
#[pyfunction]
pub fn schedule_check(kind: &str, spec: &str, timezone: &str) -> VtPyResult<u32> {
    match kind {
        "once" => {
            validate_optional_timezone(timezone)?;
            parse_utc_text(spec)?;
            Ok(1)
        }
        "interval" => {
            validate_optional_timezone(timezone)?;
            Ok(interval_fires_per_day(parse_interval_minutes(spec)?))
        }
        "cron" => {
            let expr = parse_cron(spec)?;
            parse_timezone(timezone)?;
            Ok(cron_fires_per_day(&expr))
        }
        other => Err(kind_error(other).into()),
    }
}

/// Converts a local wall-clock time to UTC in `timezone` (Spec 32, section 7.5).
#[pyfunction]
pub fn schedule_local_to_utc(local: &str, timezone: &str) -> VtPyResult<String> {
    let tz = parse_timezone(timezone)?;
    let local = parse_local_text(local)?;
    Ok(format_utc_text(local_to_utc(local, tz)))
}

/// Converts a UTC time to the wall clock of `timezone` (Spec 32, section 7.5).
#[pyfunction]
pub fn schedule_utc_to_local(utc: &str, timezone: &str) -> VtPyResult<String> {
    let tz = parse_timezone(timezone)?;
    let at = parse_utc_text(utc)?;
    Ok(format_local_text(utc_to_local(at, tz)))
}
