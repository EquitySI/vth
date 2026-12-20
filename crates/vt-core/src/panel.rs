//! Panel contract helpers: validation of the bar panel (Spec 03, section 1), coercion and sorting
//! of raw columns, and bar interval inference.
//!
//! The panel is a long table, one row per `(symbol, datetime)`, sorted by symbol then datetime.
//! [`validate_panel`] checks every rule of sections 1.1 and 1.2 and reports the column and the
//! first bad row. The richer report with warnings belongs to the data lane (Spec 14, section 4).

use std::collections::BTreeMap;

use polars::prelude::*;

use chrono::{DateTime, TimeZone as _, Utc};
use chrono_tz::OffsetComponents;

use crate::calendar::TradingCalendar;
use crate::error::{VtError, VtResult};
use crate::profile::MarketProfile;
use crate::schedule::parse_timezone;
use crate::schema::{
    COL_ADJ_FACTOR, COL_CLOSE, COL_DATETIME, COL_HIGH, COL_LOW, COL_OPEN, COL_SYMBOL, COL_VOLUME,
    REQUIRED_COLUMNS,
};
use crate::types::{DateTimeNs, NANOS_PER_SECOND};

/// The datetime column type of a panel: nanoseconds, UTC.
pub fn panel_datetime_dtype() -> DataType {
    DataType::Datetime(TimeUnit::Nanoseconds, Some(TimeZone::UTC))
}

/// Builds the datetime column of a panel from UTC nanoseconds.
pub fn datetime_series(name: &str, values: Vec<DateTimeNs>) -> VtResult<Series> {
    Series::new(name.into(), values)
        .cast(&panel_datetime_dtype())
        .map_err(|e| {
            VtError::data(format!(
                "cannot build datetime column '{name}': {e}. Pass UTC nanoseconds."
            ))
        })
}

fn column<'a>(frame: &'a DataFrame, name: &str) -> VtResult<&'a Series> {
    match frame.column(name) {
        Ok(col) => Ok(col.as_materialized_series()),
        Err(_) => Err(VtError::data(format!(
            "required column '{name}' is missing, panel columns are {:?}. \
             Add the column or rename it (required: {}).",
            frame
                .get_column_names()
                .iter()
                .map(|n| n.as_str())
                .collect::<Vec<_>>(),
            REQUIRED_COLUMNS.join(", ")
        ))),
    }
}

/// UTC nanoseconds of the `datetime` column; `None` marks a null. The column must be
/// `Datetime(ns, UTC)`; another unit would be misread, so it is rejected with advice.
pub fn datetime_values(frame: &DataFrame) -> VtResult<Vec<Option<DateTimeNs>>> {
    let series = column(frame, COL_DATETIME)?;
    if series.dtype() != &panel_datetime_dtype() {
        return Err(VtError::data(format!(
            "column 'datetime' must be Datetime(ns, UTC), got {}. Convert it to UTC timestamps with nanosecond precision that mark the bar end (load_data does this).",
            series.dtype()
        ))
        .with_detail("column", COL_DATETIME));
    }
    let dt = series
        .datetime()
        .map_err(|e| VtError::data(format!("column 'datetime' cannot be read: {e}.")))?;
    Ok(dt.phys.iter().collect())
}

/// Symbols of the `symbol` column; `None` marks a null.
pub fn symbol_values(frame: &DataFrame) -> VtResult<Vec<Option<String>>> {
    let series = column(frame, COL_SYMBOL)?;
    let text = series.str().map_err(|_| {
        VtError::data(format!(
            "column 'symbol' must be String, got {}. Cast it to text.",
            series.dtype()
        ))
    })?;
    Ok(text.iter().map(|s| s.map(str::to_owned)).collect())
}

/// Values of a numeric column as `f64`; `None` marks a null.
pub fn f64_values(frame: &DataFrame, name: &str) -> VtResult<Vec<Option<f64>>> {
    let series = column(frame, name)?;
    if !series.dtype().is_primitive_numeric() {
        return Err(VtError::data(format!(
            "column '{name}' must be numeric, got {}. Cast it to Float64.",
            series.dtype()
        )));
    }
    let cast = series
        .cast(&DataType::Float64)
        .map_err(|e| VtError::data(format!("column '{name}' cannot be cast to Float64: {e}.")))?;
    let values = cast
        .f64()
        .map_err(|e| VtError::data(format!("column '{name}': {e}")))?;
    Ok(values.iter().collect())
}

/// Casts the numeric columns to `Float64`, checks the key column types and returns the frame
/// sorted by `(symbol, datetime)`. It does not validate values; call [`validate_panel`] next.
pub fn coerce_and_sort(frame: &DataFrame) -> VtResult<DataFrame> {
    let mut columns: Vec<Column> = Vec::with_capacity(frame.width());
    for col in frame.columns() {
        let series = col.as_materialized_series();
        let name = series.name().as_str();
        if name == COL_DATETIME {
            let converts = matches!(series.dtype(), DataType::Datetime(_, Some(_)))
                && *series.dtype() != panel_datetime_dtype();
            if converts {
                let cast = series.cast(&panel_datetime_dtype()).map_err(|e| {
                    VtError::data(format!(
                        "column 'datetime' cannot be converted to UTC nanoseconds: {e}."
                    ))
                })?;
                columns.push(cast.into());
            } else {
                columns.push(col.clone());
            }
        } else if name == COL_SYMBOL {
            columns.push(col.clone());
        } else if series.dtype().is_primitive_numeric() && series.dtype() != &DataType::Float64 {
            let cast = series.cast(&DataType::Float64).map_err(|e| {
                VtError::data(format!("column '{name}' cannot be cast to Float64: {e}."))
            })?;
            columns.push(cast.into());
        } else {
            columns.push(col.clone());
        }
    }
    let cast = DataFrame::new(frame.height(), columns)
        .map_err(|e| VtError::data(format!("cannot rebuild the panel: {e}.")))?;
    // Fail early with a clear message when the key columns have the wrong types.
    datetime_values(&cast)?;
    symbol_values(&cast)?;
    cast.sort(
        [COL_SYMBOL, COL_DATETIME],
        SortMultipleOptions::default().with_maintain_order(true),
    )
    .map_err(|e| {
        VtError::data(format!(
            "cannot sort the panel by symbol and datetime: {e}."
        ))
    })
}

fn bad_row(
    rule: &str,
    column: &str,
    row: usize,
    symbol: &str,
    ns: DateTimeNs,
    fix: &str,
) -> VtError {
    VtError::data(format!(
        "{rule} in column '{column}' at row {row} (symbol '{symbol}', datetime {}). {fix}",
        format_ns(ns)
    ))
    .with_detail("column", column)
    .with_detail("row", row.to_string())
}

/// Formats UTC nanoseconds as `YYYY-MM-DDTHH:MM:SSZ` (civil date by Howard Hinnant's algorithm).
pub fn format_ns(ns: DateTimeNs) -> String {
    let secs = ns.div_euclid(NANOS_PER_SECOND);
    let days = secs.div_euclid(86_400);
    let rem = secs.rem_euclid(86_400);
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1_460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if m <= 2 { y + 1 } else { y };
    format!(
        "{y:04}-{m:02}-{d:02}T{:02}:{:02}:{:02}Z",
        rem / 3_600,
        rem % 3_600 / 60,
        rem % 60
    )
}

/// Days since 1970-01-01 of a civil date; `None` when the date does not exist.
pub fn days_from_civil(year: i64, month: i64, day: i64) -> Option<i64> {
    let leap = (year % 4 == 0 && year % 100 != 0) || year % 400 == 0;
    let month_days = match month {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        2 => 28 + i64::from(leap),
        _ => return None,
    };
    if day < 1 || day > month_days {
        return None;
    }
    let y = if month <= 2 { year - 1 } else { year };
    let era = y.div_euclid(400);
    let yoe = y.rem_euclid(400);
    let mp = (month + 9) % 12;
    let doy = (153 * mp + 2) / 5 + day - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    Some(era * 146_097 + doe - 719_468)
}

/// Parses `YYYY-MM-DD`, or `YYYY-MM-DDTHH:MM:SS` followed by `Z`, as UTC nanoseconds.
/// Date-only text means midnight UTC. Returns `None` for any other form.
pub fn parse_iso_utc(text: &str) -> Option<DateTimeNs> {
    let text = text.trim();
    let (date_part, time_part) = match text.split_once(['T', ' ']) {
        Some((d, t)) => (d, Some(t)),
        None => (text, None),
    };
    let mut date = date_part.split('-');
    let year: i64 = date.next()?.parse().ok()?;
    let month: i64 = date.next()?.parse().ok()?;
    let day: i64 = date.next()?.parse().ok()?;
    if date.next().is_some() || date_part.len() != 10 {
        return None;
    }
    let days = days_from_civil(year, month, day)?;
    let mut seconds = days * 86_400;
    if let Some(time) = time_part {
        let time = time.strip_suffix('Z')?;
        let mut parts = time.split(':');
        let hour: i64 = parts.next()?.parse().ok()?;
        let minute: i64 = parts.next()?.parse().ok()?;
        let second: i64 = parts.next().map_or(Some(0), |p| p.parse().ok())?;
        if parts.next().is_some()
            || !(0..24).contains(&hour)
            || !(0..60).contains(&minute)
            || !(0..60).contains(&second)
        {
            return None;
        }
        seconds += hour * 3_600 + minute * 60 + second;
    }
    seconds.checked_mul(NANOS_PER_SECOND)
}

/// UTC nanoseconds of the instant `days` days, `seconds` seconds and `micros` microseconds after
/// 1970-01-01 (the fields of a `timedelta` from the epoch); `None` outside the nanosecond range
/// of `i64`.
pub fn ns_from_epoch_parts(days: i64, seconds: i64, micros: i64) -> Option<DateTimeNs> {
    days.checked_mul(86_400)?
        .checked_add(seconds)?
        .checked_mul(1_000_000)?
        .checked_add(micros)?
        .checked_mul(1_000)
}

/// 2024-01-01T00:00:00Z in seconds: the instant whose standard offset is a zone's day offset.
const DAY_OFFSET_AT: i64 = 1_704_067_200;

/// Nanoseconds from the UTC day to the trading day of `profile`, for
/// `vt_frame::DataFrame::with_day_offset`: the standard UTC offset (daylight saving time
/// left out) of the profile's time zone on 2024-01-01, so one fixed offset for the whole panel.
/// Asia/Ho_Chi_Minh gives 7 h, America/New_York -5 h and UTC 0. A time zone that does not parse
/// is a `ConfigError`.
pub fn day_offset_ns(profile: &MarketProfile) -> VtResult<i64> {
    let zone = parse_timezone(&profile.timezone)?;
    let at = DateTime::from_timestamp(DAY_OFFSET_AT, 0)
        .ok_or_else(|| VtError::internal("the day offset instant is out of range"))?;
    zone.offset_from_utc_datetime(&at.naive_utc())
        .base_utc_offset()
        .num_nanoseconds()
        .ok_or_else(|| VtError::internal("a time zone offset is out of range"))
}

/// Checks the panel contract (Spec 03, sections 1.1 and 1.2) and returns `DataError` naming the
/// column and the first bad row. The frame must already be sorted by `(symbol, datetime)`.
pub fn validate_panel(frame: &DataFrame) -> VtResult<()> {
    for name in REQUIRED_COLUMNS {
        column(frame, name)?;
    }
    if frame.height() == 0 {
        return Err(VtError::data(
            "the panel has no rows. Load a file that contains at least one bar.",
        ));
    }
    let times = datetime_values(frame)?;
    let symbols = symbol_values(frame)?;
    let prices: Vec<(&str, Vec<Option<f64>>)> =
        [COL_OPEN, COL_HIGH, COL_LOW, COL_CLOSE, COL_VOLUME]
            .into_iter()
            .map(|name| f64_values(frame, name).map(|v| (name, v)))
            .collect::<VtResult<_>>()?;
    check_nulls(&times, &symbols, &prices)?;
    check_symbols_and_order(&times, &symbols)?;
    check_prices(&times, &symbols, &prices)?;
    check_adj_factor(frame, &times, &symbols)
}

fn at<T: Copy>(values: &[Option<T>], row: usize) -> Option<T> {
    values.get(row).copied().flatten()
}

fn check_nulls(
    times: &[Option<DateTimeNs>],
    symbols: &[Option<String>],
    prices: &[(&str, Vec<Option<f64>>)],
) -> VtResult<()> {
    if let Some(row) = times.iter().position(Option::is_none) {
        return Err(VtError::data(format!(
            "null in required column 'datetime' at row {row}. Drop or fill the row."
        ))
        .with_detail("column", COL_DATETIME)
        .with_detail("row", row.to_string()));
    }
    if let Some(row) = symbols.iter().position(Option::is_none) {
        return Err(VtError::data(format!(
            "null in required column 'symbol' at row {row}. Drop or fill the row."
        ))
        .with_detail("column", COL_SYMBOL)
        .with_detail("row", row.to_string()));
    }
    for (name, values) in prices {
        if let Some(row) = values.iter().position(Option::is_none) {
            return Err(VtError::data(format!(
                "null in required column '{name}' at row {row}. Drop or fill the row."
            ))
            .with_detail("column", *name)
            .with_detail("row", row.to_string()));
        }
    }
    Ok(())
}

fn check_symbols_and_order(
    times: &[Option<DateTimeNs>],
    symbols: &[Option<String>],
) -> VtResult<()> {
    let mut previous: Option<(&str, DateTimeNs)> = None;
    for (row, (time, symbol)) in times.iter().zip(symbols).enumerate() {
        let (Some(time), Some(symbol)) = (time, symbol.as_deref()) else {
            continue;
        };
        if symbol.is_empty() {
            return Err(VtError::data(format!(
                "empty symbol in column 'symbol' at row {row}. Give every row a symbol."
            ))
            .with_detail("column", COL_SYMBOL)
            .with_detail("row", row.to_string()));
        }
        if let Some((prev_symbol, prev_time)) = previous {
            if prev_symbol == symbol && prev_time == *time {
                return Err(bad_row(
                    "duplicate (symbol, datetime) key",
                    COL_DATETIME,
                    row,
                    symbol,
                    *time,
                    "Keep one row per symbol and bar end.",
                ));
            }
            if (prev_symbol, prev_time) > (symbol, *time) {
                return Err(bad_row(
                    "rows are not sorted by symbol then datetime",
                    COL_DATETIME,
                    row,
                    symbol,
                    *time,
                    "Sort the panel by (symbol, datetime), or load it with load_data().",
                ));
            }
        }
        previous = Some((symbol, *time));
    }
    Ok(())
}

fn check_prices(
    times: &[Option<DateTimeNs>],
    symbols: &[Option<String>],
    prices: &[(&str, Vec<Option<f64>>)],
) -> VtResult<()> {
    let get = |name: &str, row: usize| -> f64 {
        prices
            .iter()
            .find(|(n, _)| *n == name)
            .and_then(|(_, v)| at(v, row))
            .unwrap_or(f64::NAN)
    };
    for row in 0..times.len() {
        let time = at(times, row).unwrap_or(0);
        let symbol = symbols.get(row).and_then(|s| s.as_deref()).unwrap_or("");
        let (open, high, low, close, volume) = (
            get(COL_OPEN, row),
            get(COL_HIGH, row),
            get(COL_LOW, row),
            get(COL_CLOSE, row),
            get(COL_VOLUME, row),
        );
        for (name, value) in [
            (COL_OPEN, open),
            (COL_HIGH, high),
            (COL_LOW, low),
            (COL_CLOSE, close),
        ] {
            if !(value.is_finite() && value > 0.0) {
                return Err(bad_row(
                    &format!("non-positive or non-finite price {value}"),
                    name,
                    row,
                    symbol,
                    time,
                    "Prices must be finite and > 0.",
                ));
            }
        }
        if high < open.max(close) {
            return Err(bad_row(
                &format!("high {high} is below max(open, close)"),
                COL_HIGH,
                row,
                symbol,
                time,
                "Fix the bar so that high >= max(open, close).",
            ));
        }
        if low > open.min(close) {
            return Err(bad_row(
                &format!("low {low} is above min(open, close)"),
                COL_LOW,
                row,
                symbol,
                time,
                "Fix the bar so that low <= min(open, close).",
            ));
        }
        if !(volume.is_finite() && volume >= 0.0) {
            return Err(bad_row(
                &format!("negative or non-finite volume {volume}"),
                COL_VOLUME,
                row,
                symbol,
                time,
                "Volume must be finite and >= 0.",
            ));
        }
    }
    Ok(())
}

fn check_adj_factor(
    frame: &DataFrame,
    times: &[Option<DateTimeNs>],
    symbols: &[Option<String>],
) -> VtResult<()> {
    if frame.column(COL_ADJ_FACTOR).is_err() {
        return Ok(());
    }
    let values = f64_values(frame, COL_ADJ_FACTOR)?;
    for (row, value) in values.iter().enumerate() {
        if *value != Some(1.0) {
            let symbol = symbols.get(row).and_then(|s| s.as_deref()).unwrap_or("");
            return Err(bad_row(
                "adj_factor other than 1.0 is not supported in this version",
                COL_ADJ_FACTOR,
                row,
                symbol,
                at(times, row).unwrap_or(0),
                "Use already adjusted prices without the column.",
            ));
        }
    }
    Ok(())
}

/// Whether a problem rejects the panel or only flags it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Severity {
    /// The loader rejects the panel.
    Error,
    /// The panel loads; the problem is reported.
    Warning,
}

impl Severity {
    /// `"error"` or `"warning"`.
    pub fn as_str(self) -> &'static str {
        match self {
            Severity::Error => "error",
            Severity::Warning => "warning",
        }
    }
}

/// The validation rules of Spec 14, section 4, in report order.
pub const PANEL_RULES: [(&str, Severity); 15] = [
    ("missing_column", Severity::Error),
    ("wrong_type", Severity::Error),
    ("null_value", Severity::Error),
    ("duplicate_key", Severity::Error),
    ("non_positive_price", Severity::Error),
    ("high_low_order", Severity::Error),
    ("negative_volume", Severity::Error),
    ("unsupported_adj_factor", Severity::Error),
    ("empty_panel", Severity::Error),
    ("mixed_interval", Severity::Warning),
    ("outside_session", Severity::Warning),
    ("non_trading_day", Severity::Warning),
    ("price_jump", Severity::Warning),
    ("stale_symbol", Severity::Warning),
    ("short_history", Severity::Warning),
];

/// Share of gaps that may differ from the inferred interval before `mixed_interval` fires.
pub const MIXED_INTERVAL_SHARE: f64 = 0.05;
/// Largest one-bar close change, as a fraction, before `price_jump` fires.
pub const PRICE_JUMP_LIMIT: f64 = 0.5;
/// Most panel bars a symbol's last bar may lie before the panel end before `stale_symbol` fires.
pub const STALE_SYMBOL_BARS: usize = 20;
/// Fewest bars a symbol needs before `short_history` stops firing.
pub const SHORT_HISTORY_BARS: usize = 60;

/// One problem of a panel: the rule, its severity, the symbol and bar end it concerns (when it
/// concerns one) and a message with the fix.
#[derive(Debug, Clone, PartialEq)]
pub struct PanelProblem {
    /// Rule id from [`PANEL_RULES`].
    pub rule: &'static str,
    /// Severity of the rule.
    pub severity: Severity,
    /// Symbol of the row, when the row has one.
    pub symbol: Option<String>,
    /// Bar end of the row in UTC nanoseconds, when the row has a readable one.
    pub datetime: Option<DateTimeNs>,
    /// What is wrong and how to fix it.
    pub message: String,
}

/// A cell read leniently: a value, a null, or a value of the wrong type.
#[derive(Debug, Clone, Copy, PartialEq)]
enum Cell<T> {
    Value(T),
    Null,
    Bad,
}

impl<T: Copy> Cell<T> {
    fn value(self) -> Option<T> {
        match self {
            Cell::Value(v) => Some(v),
            Cell::Null | Cell::Bad => None,
        }
    }
}

fn null_or_bad<T>(series: &Series) -> Vec<Cell<T>> {
    series
        .is_null()
        .iter()
        .map(|null| {
            if null == Some(true) {
                Cell::Null
            } else {
                Cell::Bad
            }
        })
        .collect()
}

/// Bar ends as UTC nanoseconds from a datetime (a naive one is read as UTC), integer
/// (nanoseconds) or ISO text column; any other cell is `Bad`.
fn lenient_times(series: &Series) -> Vec<Cell<DateTimeNs>> {
    let scale = match series.dtype() {
        DataType::Datetime(TimeUnit::Nanoseconds, _) => 1,
        DataType::Datetime(TimeUnit::Microseconds, _) => 1_000,
        DataType::Datetime(TimeUnit::Milliseconds, _) => 1_000_000,
        DataType::String => {
            return match series.str() {
                Ok(text) => text
                    .iter()
                    .map(|cell| match cell {
                        None => Cell::Null,
                        Some(t) => parse_iso_utc(t).map_or(Cell::Bad, Cell::Value),
                    })
                    .collect(),
                Err(_) => null_or_bad(series),
            };
        }
        dtype if dtype.is_integer() => {
            return match series.cast(&DataType::Int64) {
                Ok(cast) => match cast.i64() {
                    Ok(values) => values
                        .iter()
                        .map(|v| v.map_or(Cell::Null, Cell::Value))
                        .collect(),
                    Err(_) => null_or_bad(series),
                },
                Err(_) => null_or_bad(series),
            };
        }
        _ => return null_or_bad(series),
    };
    match series.datetime() {
        Ok(dt) => dt
            .phys
            .iter()
            .map(|v| match v {
                None => Cell::Null,
                Some(v) => v.checked_mul(scale).map_or(Cell::Bad, Cell::Value),
            })
            .collect(),
        Err(_) => null_or_bad(series),
    }
}

/// Symbols as text; an empty symbol counts as a null.
fn lenient_symbols(series: &Series) -> Vec<Cell<String>> {
    let text = match series.dtype() {
        DataType::String => series.clone(),
        _ => match series.cast(&DataType::String) {
            Ok(cast) => cast,
            Err(_) => return null_or_bad(series),
        },
    };
    match text.str() {
        Ok(values) => values
            .iter()
            .map(|cell| match cell {
                None | Some("") => Cell::Null,
                Some(s) => Cell::Value(s.to_owned()),
            })
            .collect(),
        Err(_) => null_or_bad(series),
    }
}

/// Numbers as `f64` from a numeric or text column; text that is not a number is `Bad`.
fn lenient_numbers(series: &Series) -> Vec<Cell<f64>> {
    if series.dtype().is_primitive_numeric() {
        return match series.cast(&DataType::Float64) {
            Ok(cast) => match cast.f64() {
                Ok(values) => values
                    .iter()
                    .map(|v| v.map_or(Cell::Null, Cell::Value))
                    .collect(),
                Err(_) => null_or_bad(series),
            },
            Err(_) => null_or_bad(series),
        };
    }
    match series.str() {
        Ok(text) => text
            .iter()
            .map(|cell| match cell {
                None => Cell::Null,
                Some(t) => t.trim().parse::<f64>().map_or(Cell::Bad, Cell::Value),
            })
            .collect(),
        Err(_) => null_or_bad(series),
    }
}

fn rule_severity(rule: &str) -> Severity {
    PANEL_RULES
        .iter()
        .find(|(name, _)| *name == rule)
        .map_or(Severity::Error, |(_, severity)| *severity)
}

fn rule_rank(rule: &str) -> usize {
    PANEL_RULES
        .iter()
        .position(|(name, _)| *name == rule)
        .unwrap_or(PANEL_RULES.len())
}

/// ` (symbol 'A', datetime 2024-01-01T00:00:00Z)`, or the part that is known.
fn place(symbol: Option<&str>, datetime: Option<DateTimeNs>) -> String {
    match (symbol, datetime) {
        (Some(s), Some(t)) => format!(" (symbol '{s}', datetime {})", format_ns(t)),
        (Some(s), None) => format!(" (symbol '{s}')"),
        (None, Some(t)) => format!(" (datetime {})", format_ns(t)),
        (None, None) => String::new(),
    }
}

fn problem(
    rule: &'static str,
    symbol: Option<&str>,
    datetime: Option<DateTimeNs>,
    what: &str,
    fix: &str,
) -> PanelProblem {
    PanelProblem {
        rule,
        severity: rule_severity(rule),
        symbol: symbol.map(str::to_owned),
        datetime,
        message: format!("{what}{}. {fix}", place(symbol, datetime)),
    }
}

/// The columns of a panel, read leniently; a missing column is `None`.
struct LenientPanel {
    times: Option<Vec<Cell<DateTimeNs>>>,
    symbols: Option<Vec<Cell<String>>>,
    prices: Vec<(&'static str, Option<Vec<Cell<f64>>>)>,
    adj_factor: Option<Vec<Cell<f64>>>,
}

impl LenientPanel {
    fn read(frame: &DataFrame) -> LenientPanel {
        let numbers = |name: &str| {
            frame
                .column(name)
                .ok()
                .map(|c| lenient_numbers(c.as_materialized_series()))
        };
        LenientPanel {
            times: frame
                .column(COL_DATETIME)
                .ok()
                .map(|c| lenient_times(c.as_materialized_series())),
            symbols: frame
                .column(COL_SYMBOL)
                .ok()
                .map(|c| lenient_symbols(c.as_materialized_series())),
            prices: [COL_OPEN, COL_HIGH, COL_LOW, COL_CLOSE, COL_VOLUME]
                .into_iter()
                .map(|name| (name, numbers(name)))
                .collect(),
            adj_factor: numbers(COL_ADJ_FACTOR),
        }
    }

    fn time(&self, row: usize) -> Option<DateTimeNs> {
        self.times
            .as_ref()
            .and_then(|t| t.get(row))
            .and_then(|c| c.value())
    }

    fn symbol(&self, row: usize) -> Option<&str> {
        match self.symbols.as_ref().and_then(|s| s.get(row)) {
            Some(Cell::Value(s)) => Some(s.as_str()),
            _ => None,
        }
    }

    fn price(&self, name: &str, row: usize) -> Option<f64> {
        self.prices
            .iter()
            .find(|(n, _)| *n == name)
            .and_then(|(_, values)| values.as_ref())
            .and_then(|values| values.get(row))
            .and_then(|c| c.value())
    }
}

/// One symbol's clean bars (readable key, first of a duplicated key): bar end and close.
type SymbolBars<'a> = (&'a str, Vec<(DateTimeNs, Option<f64>)>);

/// Every problem of a panel by the rules of Spec 14, section 4: the errors that
/// [`validate_panel`] stops at, each listed, and the warnings. The frame may be unsorted and its
/// columns may have any type; rows are read in `(symbol, datetime)` order. The calendar rules
/// (`outside_session`, `non_trading_day`) run only with a `profile`, which also lets
/// `mixed_interval` skip non-trading days and session breaks. Problems come in the order of
/// [`PANEL_RULES`], then of the rows. A profile whose calendar does not build is a `ConfigError`.
pub fn panel_problems(
    frame: &DataFrame,
    profile: Option<&MarketProfile>,
) -> VtResult<Vec<PanelProblem>> {
    let calendar = profile.map(TradingCalendar::new).transpose()?;
    let mut out = Vec::new();
    for name in REQUIRED_COLUMNS {
        if frame.column(name).is_err() {
            out.push(problem(
                "missing_column",
                None,
                None,
                &format!("required column '{name}' is missing"),
                &format!(
                    "Add the column or rename it (required: {}).",
                    REQUIRED_COLUMNS.join(", ")
                ),
            ));
        }
    }
    if frame.height() == 0 {
        out.push(problem(
            "empty_panel",
            None,
            None,
            "the panel has no rows",
            "Load a file that contains at least one bar.",
        ));
        return Ok(out);
    }
    let panel = LenientPanel::read(frame);
    let mut order: Vec<usize> = (0..frame.height()).collect();
    order.sort_by_key(|&row| {
        let (symbol, time) = (panel.symbol(row), panel.time(row));
        (symbol.is_none() || time.is_none(), symbol, time, row)
    });
    let mut clean: Vec<SymbolBars<'_>> = Vec::new();
    let mut previous: Option<(&str, DateTimeNs)> = None;
    for &row in &order {
        let (symbol, time) = (panel.symbol(row), panel.time(row));
        cell_problems(&panel, row, symbol, time, &mut out);
        row_problems(&panel, row, symbol, time, &mut out);
        let (Some(symbol), Some(time)) = (symbol, time) else {
            continue;
        };
        if previous == Some((symbol, time)) {
            out.push(problem(
                "duplicate_key",
                Some(symbol),
                Some(time),
                "duplicate (symbol, datetime) key",
                "Keep one row per symbol and bar end.",
            ));
            continue;
        }
        previous = Some((symbol, time));
        let close = panel.price(COL_CLOSE, row);
        match clean.last_mut() {
            Some((last, bars)) if *last == symbol => bars.push((time, close)),
            _ => clean.push((symbol, vec![(time, close)])),
        }
    }
    warnings(&clean, calendar.as_ref(), &mut out)?;
    out.sort_by_key(|p| rule_rank(p.rule));
    Ok(out)
}

/// `wrong_type` and `null_value` of the cells of one row.
fn cell_problems(
    panel: &LenientPanel,
    row: usize,
    symbol: Option<&str>,
    time: Option<DateTimeNs>,
    out: &mut Vec<PanelProblem>,
) {
    let cell = |values: &Option<Vec<Cell<_>>>| values.as_ref().and_then(|v| v.get(row)).map(unit);
    let mut kinds: Vec<(&str, Option<Cell<()>>, bool)> = vec![
        (
            COL_DATETIME,
            panel.times.as_ref().and_then(|v| v.get(row)).map(unit),
            true,
        ),
        (
            COL_SYMBOL,
            panel.symbols.as_ref().and_then(|v| v.get(row)).map(unit),
            true,
        ),
    ];
    for (name, values) in &panel.prices {
        kinds.push((*name, cell(values), true));
    }
    kinds.push((COL_ADJ_FACTOR, cell(&panel.adj_factor), false));
    for (name, cell, required) in kinds {
        match cell {
            Some(Cell::Bad) => out.push(problem(
                "wrong_type",
                symbol,
                time,
                &format!("column '{name}' holds a value of the wrong type"),
                "Datetimes are UTC timestamps or ISO text ending in Z, symbols are text, \
                 prices and volume are numbers.",
            )),
            Some(Cell::Null) if required => out.push(problem(
                "null_value",
                symbol,
                time,
                &format!("null or empty value in required column '{name}'"),
                "Drop or fill the row.",
            )),
            _ => {}
        }
    }
}

fn unit<T>(cell: &Cell<T>) -> Cell<()> {
    match cell {
        Cell::Value(_) => Cell::Value(()),
        Cell::Null => Cell::Null,
        Cell::Bad => Cell::Bad,
    }
}

/// The price, volume and `adj_factor` rules of one row.
fn row_problems(
    panel: &LenientPanel,
    row: usize,
    symbol: Option<&str>,
    time: Option<DateTimeNs>,
    out: &mut Vec<PanelProblem>,
) {
    let get = |name: &str| panel.price(name, row);
    for name in [COL_OPEN, COL_HIGH, COL_LOW, COL_CLOSE] {
        if let Some(value) = get(name) {
            if !(value.is_finite() && value > 0.0) {
                out.push(problem(
                    "non_positive_price",
                    symbol,
                    time,
                    &format!("{name} {value} is not a finite price above 0"),
                    "Prices must be finite and > 0.",
                ));
            }
        }
    }
    if let (Some(open), Some(high), Some(low), Some(close)) =
        (get(COL_OPEN), get(COL_HIGH), get(COL_LOW), get(COL_CLOSE))
    {
        if high < open.max(close) || low > open.min(close) {
            out.push(problem(
                "high_low_order",
                symbol,
                time,
                &format!("high {high} and low {low} do not contain open {open} and close {close}"),
                "Fix the bar so that low <= min(open, close) and high >= max(open, close).",
            ));
        }
    }
    if let Some(volume) = get(COL_VOLUME) {
        if !(volume.is_finite() && volume >= 0.0) {
            out.push(problem(
                "negative_volume",
                symbol,
                time,
                &format!("volume {volume} is negative or not finite"),
                "Volume must be finite and >= 0.",
            ));
        }
    }
    if let Some(values) = &panel.adj_factor {
        let value = values.get(row).copied();
        let unsupported = match value {
            Some(Cell::Value(v)) => v != 1.0,
            Some(Cell::Null) => true,
            Some(Cell::Bad) | None => false,
        };
        if unsupported {
            out.push(problem(
                "unsupported_adj_factor",
                symbol,
                time,
                "adj_factor other than 1.0 is not supported in this version",
                "Use already adjusted prices without the column.",
            ));
        }
    }
}

const DAY_NS: i64 = 86_400 * NANOS_PER_SECOND;

fn utc(ns: DateTimeNs) -> DateTime<Utc> {
    DateTime::from_timestamp_nanos(ns)
}

/// True when a gap from the bar ending `prev` to the bar ending `cur` only skips closed time:
/// non-trading days between daily bars, or a session break before an intraday bar that opens a
/// session.
fn gap_is_a_break(
    calendar: &TradingCalendar,
    prev: DateTimeNs,
    cur: DateTimeNs,
    interval: i64,
) -> bool {
    if interval >= DAY_NS {
        let first = calendar
            .trading_date(utc(prev.saturating_sub(1)))
            .succ_opt();
        let last = calendar.trading_date(utc(cur.saturating_sub(1))).pred_opt();
        return match (first, last) {
            (Some(first), Some(last)) => calendar
                .trading_days(first, last)
                .is_ok_and(|days| days.is_empty()),
            _ => false,
        };
    }
    let before_start = cur.saturating_sub(interval).saturating_sub(1);
    calendar.is_open(utc(before_start)).is_ok_and(|open| !open)
}

/// The warning rules over the clean bars of each symbol.
fn warnings(
    clean: &[SymbolBars<'_>],
    calendar: Option<&TradingCalendar>,
    out: &mut Vec<PanelProblem>,
) -> VtResult<()> {
    if clean.is_empty() {
        return Ok(());
    }
    let mut times = Vec::new();
    let mut names = Vec::new();
    for (symbol, bars) in clean {
        for (time, _) in bars {
            times.push(*time);
            names.push((*symbol).to_owned());
        }
    }
    let label = infer_interval(&times, &names);
    let interval = interval_to_ns(&label)?;
    mixed_interval(clean, calendar, &label, interval, out);
    if let Some(calendar) = calendar {
        calendar_warnings(clean, calendar, interval, out)?;
    }
    for (symbol, bars) in clean {
        for pair in bars.windows(2) {
            let [(_, Some(prev)), (time, Some(close))] = pair else {
                continue;
            };
            let change = close / prev - 1.0;
            if prev.is_finite() && *prev > 0.0 && change.abs() > PRICE_JUMP_LIMIT {
                out.push(problem(
                    "price_jump",
                    Some(*symbol),
                    Some(*time),
                    &format!(
                        "close changes by {:.0}% in one bar, from {prev} to {close}",
                        change * 100.0
                    ),
                    "Check the bar for bad data.",
                ));
            }
        }
    }
    let grid: std::collections::BTreeSet<DateTimeNs> = times.iter().copied().collect();
    let total = grid.len();
    for (symbol, bars) in clean {
        if let Some((last, _)) = bars.last() {
            let after = total.saturating_sub(grid.range(..=*last).count());
            if after > STALE_SYMBOL_BARS {
                out.push(problem(
                    "stale_symbol",
                    Some(*symbol),
                    Some(*last),
                    &format!(
                        "the last bar of the symbol is {after} panel bars before the panel end"
                    ),
                    "Check that the symbol still trades, or drop it.",
                ));
            }
        }
        if bars.len() < SHORT_HISTORY_BARS {
            let first = bars.first().map(|(t, _)| *t);
            out.push(problem(
                "short_history",
                Some(*symbol),
                first,
                &format!(
                    "the symbol has {} bars, fewer than {SHORT_HISTORY_BARS}",
                    bars.len()
                ),
                "Load a longer history or expect its rolling values to start late.",
            ));
        }
    }
    Ok(())
}

fn mixed_interval(
    clean: &[SymbolBars<'_>],
    calendar: Option<&TradingCalendar>,
    label: &str,
    interval: i64,
    out: &mut Vec<PanelProblem>,
) {
    let mut gaps = 0usize;
    let mut odd = 0usize;
    let mut first: Option<(&str, DateTimeNs)> = None;
    for (symbol, bars) in clean {
        for pair in bars.windows(2) {
            let [(prev, _), (cur, _)] = pair else {
                continue;
            };
            gaps += 1;
            let differs = cur.checked_sub(*prev) != Some(interval)
                && !calendar.is_some_and(|c| gap_is_a_break(c, *prev, *cur, interval));
            if differs {
                odd += 1;
                first = first.or(Some((*symbol, *cur)));
            }
        }
    }
    let Some((symbol, time)) = first else {
        return;
    };
    let share = odd as f64 / gaps as f64;
    if share > MIXED_INTERVAL_SHARE {
        out.push(problem(
            "mixed_interval",
            Some(symbol),
            Some(time),
            &format!(
                "{odd} of {gaps} gaps ({:.1}%) differ from the inferred interval {label}; \
                 the first ends here",
                share * 100.0
            ),
            "Resample the panel to one interval or fill the missing bars.",
        ));
    }
}

/// `non_trading_day` for every bar, and `outside_session` for intraday bars of a trading day.
fn calendar_warnings(
    clean: &[SymbolBars<'_>],
    calendar: &TradingCalendar,
    interval: i64,
    out: &mut Vec<PanelProblem>,
) -> VtResult<()> {
    for (symbol, bars) in clean {
        for (time, _) in bars {
            let last_instant = utc(time.saturating_sub(1));
            let date = calendar.trading_date(last_instant);
            if !calendar.is_trading_day(date) {
                out.push(problem(
                    "non_trading_day",
                    Some(*symbol),
                    Some(*time),
                    &format!("the bar falls on {date}, not a trading day of the profile"),
                    "Drop the bar or check the profile's weekmask and holidays.",
                ));
            } else if interval < DAY_NS && !calendar.is_open(last_instant)? {
                out.push(problem(
                    "outside_session",
                    Some(*symbol),
                    Some(*time),
                    "the bar ends outside the profile's trading sessions",
                    "Drop the bar or check the profile's trading_sessions and timezone.",
                ));
            }
        }
    }
    Ok(())
}

/// Standard interval labels and their length in seconds, smallest first.
const INTERVALS: [(&str, i64); 14] = [
    ("1s", 1),
    ("5s", 5),
    ("15s", 15),
    ("30s", 30),
    ("1m", 60),
    ("3m", 180),
    ("5m", 300),
    ("15m", 900),
    ("30m", 1_800),
    ("60m", 3_600),
    ("120m", 7_200),
    ("240m", 14_400),
    ("720m", 43_200),
    ("1d", 86_400),
];

/// The canonical name of a bar size: bar sizes are minutes and days, so the hour names of earlier
/// versions (`1h`, `2h`, `4h`, `12h`) are the minute names `60m`, `120m`, `240m`, `720m`.
pub fn canonical_interval(label: &str) -> &str {
    match label {
        "1h" => "60m",
        "2h" => "120m",
        "4h" => "240m",
        "12h" => "720m",
        other => other,
    }
}

/// Length in nanoseconds of an interval label such as `"60m"` (`"1h"` still works); weeks (`"1w"`) are accepted too.
pub fn interval_to_ns(label: &str) -> VtResult<i64> {
    if label == "1w" {
        return Ok(7 * 86_400 * NANOS_PER_SECOND);
    }
    let label = canonical_interval(label);
    for (name, secs) in INTERVALS {
        if name == label {
            return Ok(secs * NANOS_PER_SECOND);
        }
    }
    Err(VtError::config(format!(
        "interval must be one of {}, 1w, got '{label}'. Pass a supported interval such as '60m'.",
        INTERVALS.map(|(n, _)| n).join(", ")
    )))
}

/// Infers the interval label from the most common gap between consecutive rows of a symbol.
/// Returns the closest standard label; `"1d"` when no symbol has two bars.
pub fn infer_interval(times: &[DateTimeNs], symbols: &[String]) -> String {
    let mut counts: BTreeMap<i64, usize> = BTreeMap::new();
    for (pair_t, pair_s) in times.windows(2).zip(symbols.windows(2)) {
        if let ([a, b], [sa, sb]) = (pair_t, pair_s) {
            if sa == sb && b > a {
                *counts.entry(b.saturating_sub(*a)).or_default() += 1;
            }
        }
    }
    // Most common gap; ties resolve to the smaller gap (BTreeMap order, first maximum wins).
    let mut best: Option<(i64, usize)> = None;
    for (gap, count) in counts {
        if best.is_none_or(|(_, c)| count > c) {
            best = Some((gap, count));
        }
    }
    let Some((gap, _)) = best else {
        return "1d".to_owned();
    };
    let gap_secs = gap / NANOS_PER_SECOND;
    if gap_secs >= 7 * 86_400 {
        return "1w".to_owned();
    }
    let mut chosen = ("1d", 86_400);
    let mut best_dist = i64::MAX;
    for (name, secs) in INTERVALS {
        let dist = (secs - gap_secs).abs();
        if dist < best_dist {
            best_dist = dist;
            chosen = (name, secs);
        }
    }
    chosen.0.to_owned()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::error::ErrorKind;

    const H: i64 = 3_600 * NANOS_PER_SECOND;

    struct Rows {
        times: Vec<i64>,
        symbols: Vec<&'static str>,
        open: Vec<f64>,
        high: Vec<f64>,
        low: Vec<f64>,
        close: Vec<f64>,
        volume: Vec<f64>,
    }

    fn good() -> Rows {
        Rows {
            times: vec![H, 2 * H, H, 2 * H],
            symbols: vec!["A", "A", "B", "B"],
            open: vec![10.0, 11.0, 20.0, 21.0],
            high: vec![12.0, 13.0, 22.0, 23.0],
            low: vec![9.0, 10.0, 19.0, 20.0],
            close: vec![11.0, 12.0, 21.0, 22.0],
            volume: vec![5.0, 6.0, 7.0, 8.0],
        }
    }

    fn frame(rows: &Rows) -> DataFrame {
        DataFrame::new(
            rows.times.len(),
            vec![
                datetime_series("datetime", rows.times.clone())
                    .unwrap()
                    .into(),
                Series::new("symbol".into(), rows.symbols.clone()).into(),
                Series::new("open".into(), rows.open.clone()).into(),
                Series::new("high".into(), rows.high.clone()).into(),
                Series::new("low".into(), rows.low.clone()).into(),
                Series::new("close".into(), rows.close.clone()).into(),
                Series::new("volume".into(), rows.volume.clone()).into(),
            ],
        )
        .unwrap()
    }

    fn message(rows: &Rows) -> String {
        let err = validate_panel(&frame(rows)).unwrap_err();
        assert_eq!(err.kind, ErrorKind::Data);
        err.message
    }

    #[test]
    fn a_good_panel_validates() {
        assert!(validate_panel(&frame(&good())).is_ok());
    }

    #[test]
    fn missing_column_names_the_column() {
        let f = frame(&good()).drop("volume").unwrap();
        let err = validate_panel(&f).unwrap_err();
        assert!(err.message.contains("'volume'"), "{}", err.message);
    }

    #[test]
    fn empty_panel_is_rejected() {
        let f = frame(&good()).head(Some(0));
        assert!(validate_panel(&f).unwrap_err().message.contains("no rows"));
    }

    #[test]
    fn duplicate_key_names_column_and_row() {
        let mut rows = good();
        rows.times[1] = H;
        let msg = message(&rows);
        assert!(msg.contains("duplicate") && msg.contains("row 1"), "{msg}");
    }

    #[test]
    fn unsorted_rows_are_rejected() {
        let mut rows = good();
        rows.times.swap(0, 1);
        assert!(message(&rows).contains("not sorted"));
    }

    #[test]
    fn price_rules() {
        let mut rows = good();
        rows.open[2] = 0.0;
        let msg = message(&rows);
        assert!(msg.contains("'open'") && msg.contains("row 2"), "{msg}");

        let mut rows = good();
        rows.high[1] = 10.5;
        assert!(message(&rows).contains("'high'"));

        let mut rows = good();
        rows.low[3] = 21.5;
        assert!(message(&rows).contains("'low'"));

        let mut rows = good();
        rows.volume[0] = -1.0;
        assert!(message(&rows).contains("'volume'"));
    }

    #[test]
    fn null_in_required_column_is_rejected() {
        let rows = good();
        let mut f = frame(&rows);
        let with_null = Series::new("close".into(), [Some(1.0), None, Some(3.0), Some(4.0)]);
        f.replace("close", Column::from(with_null)).unwrap();
        let err = validate_panel(&f).unwrap_err();
        assert!(err.message.contains("null") && err.message.contains("'close'"));
        assert_eq!(err.details.get("row").map(String::as_str), Some("1"));
    }

    #[test]
    fn adj_factor_must_be_one() {
        let rows = good();
        let mut f = frame(&rows);
        f.with_column(Column::from(Series::new(
            "adj_factor".into(),
            [1.0, 1.0, 1.0, 1.0],
        )))
        .unwrap();
        assert!(validate_panel(&f).is_ok());
        f.with_column(Column::from(Series::new(
            "adj_factor".into(),
            [1.0, 0.5, 1.0, 1.0],
        )))
        .unwrap();
        let msg = validate_panel(&f).unwrap_err().message;
        assert!(
            msg.contains("adj_factor other than 1.0 is not supported in this version"),
            "{msg}"
        );
    }

    #[test]
    fn wrong_datetime_type_is_rejected() {
        let rows = good();
        let mut f = frame(&rows);
        f.replace(
            "datetime",
            Column::from(Series::new("datetime".into(), [1i64, 2, 3, 4])),
        )
        .unwrap();
        assert!(validate_panel(&f)
            .unwrap_err()
            .message
            .contains("Datetime(ns, UTC)"));
    }

    #[test]
    fn datetime_column_must_be_nanoseconds_utc() {
        let rows = good();
        let mut f = frame(&rows);
        let micros = Series::new("datetime".into(), [1i64, 2, 1, 2])
            .cast(&DataType::Datetime(
                TimeUnit::Microseconds,
                Some(TimeZone::UTC),
            ))
            .unwrap();
        f.replace("datetime", Column::from(micros.clone())).unwrap();
        let msg = validate_panel(&f).unwrap_err().message;
        assert!(
            msg.contains("must be Datetime(ns, UTC), got datetime["),
            "{msg}"
        );
        let naive = Series::new("datetime".into(), [1i64, 2, 1, 2])
            .cast(&DataType::Datetime(TimeUnit::Nanoseconds, None))
            .unwrap();
        f.replace("datetime", Column::from(naive)).unwrap();
        assert!(validate_panel(&f)
            .unwrap_err()
            .message
            .contains("Datetime(ns, UTC)"));
        // an aware column of another unit is converted by coerce_and_sort
        f.replace("datetime", Column::from(micros)).unwrap();
        let fixed = coerce_and_sort(&f).unwrap();
        assert!(validate_panel(&fixed).is_ok());
        assert_eq!(datetime_values(&fixed).unwrap()[0], Some(1_000));
    }

    #[test]
    fn coerce_and_sort_casts_and_orders() {
        let rows = good();
        let mut f = frame(&rows);
        f.replace(
            "volume",
            Column::from(Series::new("volume".into(), [5i64, 6, 7, 8])),
        )
        .unwrap();
        let reversed = f.reverse();
        let fixed = coerce_and_sort(&reversed).unwrap();
        assert!(validate_panel(&fixed).is_ok());
        assert_eq!(f64_values(&fixed, "volume").unwrap()[0], Some(5.0));
    }

    #[test]
    fn interval_inference_uses_the_most_common_gap() {
        let times = [0, H, 2 * H, 3 * H, 0, H, 2 * H, 6 * H];
        let symbols: Vec<String> = ["A", "A", "A", "A", "B", "B", "B", "B"]
            .map(String::from)
            .to_vec();
        assert_eq!(infer_interval(&times, &symbols), "60m");
        let daily = [0, 24 * H, 48 * H];
        let one: Vec<String> = vec!["A".into(); 3];
        assert_eq!(infer_interval(&daily, &one), "1d");
        assert_eq!(infer_interval(&[0], &["A".to_owned()]), "1d");
        let five = [0, 300 * NANOS_PER_SECOND, 600 * NANOS_PER_SECOND];
        assert_eq!(infer_interval(&five, &one), "5m");
    }

    #[test]
    fn interval_labels_convert_to_nanoseconds() {
        assert_eq!(interval_to_ns("1h").unwrap(), H);
        assert_eq!(interval_to_ns("60m").unwrap(), H);
        assert_eq!(interval_to_ns("120m").unwrap(), 2 * H);
        assert_eq!(interval_to_ns("1d").unwrap(), 24 * H);
        assert_eq!(interval_to_ns("1w").unwrap(), 7 * 24 * H);
        assert!(interval_to_ns("7x").is_err());
    }

    #[test]
    fn parse_iso_round_trips_with_format() {
        for text in [
            "2026-03-03T00:00:00Z",
            "1970-01-01T00:00:00Z",
            "2024-02-29T12:34:56Z",
        ] {
            assert_eq!(format_ns(parse_iso_utc(text).unwrap()), text);
        }
        assert_eq!(
            parse_iso_utc("2026-03-02"),
            parse_iso_utc("2026-03-02T00:00:00Z")
        );
        assert_eq!(
            parse_iso_utc("2026-03-02T07:45:00Z").unwrap() % (60 * NANOS_PER_SECOND),
            0
        );
    }

    #[test]
    fn parse_iso_rejects_bad_text() {
        for text in [
            "2026-13-01",
            "2026-02-30",
            "2023-02-29",
            "yesterday",
            "2026-03-02T25:00:00Z",
            "2026-03-02T07:45:00",
            "2026-3-2",
        ] {
            assert_eq!(parse_iso_utc(text), None, "{text}");
        }
    }

    #[test]
    fn format_ns_prints_iso_utc() {
        assert_eq!(format_ns(0), "1970-01-01T00:00:00Z");
        // 2026-03-03T00:00:00Z
        assert_eq!(
            format_ns(1_772_496_000 * NANOS_PER_SECOND),
            "2026-03-03T00:00:00Z"
        );
        assert_eq!(format_ns(-NANOS_PER_SECOND), "1969-12-31T23:59:59Z");
    }

    /// `ns_from_epoch_parts` of the instant `micros` microseconds after 1970-01-01, split as a
    /// `timedelta` splits it (whole days, then seconds and microseconds of the day).
    fn from_micros(micros: i64) -> Option<DateTimeNs> {
        let days = micros.div_euclid(86_400_000_000);
        let of_day = micros.rem_euclid(86_400_000_000);
        ns_from_epoch_parts(days, of_day / 1_000_000, of_day % 1_000_000)
    }

    #[test]
    fn epoch_parts_convert_inside_the_nanosecond_range_only() {
        assert_eq!(from_micros(0), Some(0));
        assert_eq!(from_micros(-1), Some(-1_000));
        assert_eq!(ns_from_epoch_parts(-1, 86_399, 999_999), Some(-1_000));
        let last = i64::MAX / 1_000;
        assert_eq!(from_micros(last), Some(last * 1_000));
        assert_eq!(from_micros(last + 1), None);
        let first = i64::MIN / 1_000;
        assert_eq!(from_micros(first), Some(first * 1_000));
        // the microsecond of the first nanosecond starts before it
        assert_eq!(from_micros(i64::MIN.div_euclid(1_000)), None);
        assert_eq!(ns_from_epoch_parts(i64::MAX, 0, 0), None);
        assert_eq!(ns_from_epoch_parts(i64::MIN, 0, 0), None);
    }

    // -- panel_problems (Spec 14, section 4) ----------------------------------------------------

    const D: i64 = 24 * H;

    /// `n` clean bars per symbol, `step` apart, the first ending at `step`.
    fn bars(symbols: &[&'static str], n: i64, step: i64) -> Rows {
        let mut rows = Rows {
            times: vec![],
            symbols: vec![],
            open: vec![],
            high: vec![],
            low: vec![],
            close: vec![],
            volume: vec![],
        };
        for symbol in symbols {
            for i in 1..=n {
                rows.times.push(i * step);
                rows.symbols.push(*symbol);
                rows.open.push(10.0);
                rows.high.push(11.0);
                rows.low.push(9.0);
                rows.close.push(10.0);
                rows.volume.push(1.0);
            }
        }
        rows
    }

    fn found(f: &DataFrame, profile: Option<&MarketProfile>) -> Vec<PanelProblem> {
        panel_problems(f, profile).unwrap()
    }

    /// `(symbol, datetime)` of every problem of `rule`.
    fn only(problems: &[PanelProblem], rule: &str) -> Vec<(Option<String>, Option<i64>)> {
        problems
            .iter()
            .filter(|p| p.rule == rule)
            .map(|p| (p.symbol.clone(), p.datetime))
            .collect()
    }

    fn bar(symbol: &str, ns: i64) -> (Option<String>, Option<i64>) {
        (Some(symbol.to_owned()), Some(ns))
    }

    fn severity_of(problems: &[PanelProblem], rule: &str) -> Severity {
        problems.iter().find(|p| p.rule == rule).unwrap().severity
    }

    fn calendar_profile(sessions: &[&str], weekmask: &str, holidays: &[&str]) -> MarketProfile {
        let value = serde_json::json!({
            "market_id": "test_market",
            "currency": "USD",
            "timezone": "UTC",
            "trading_sessions": sessions,
            "weekmask": weekmask,
            "holidays": holidays,
            "trading_days_per_year": 250,
            "allow_short": false,
            "lot_size": 1.0,
            "taker_fee_bps": 1.0,
        });
        MarketProfile::from_dict(&value).unwrap()
    }

    #[test]
    fn a_clean_long_panel_has_no_problems() {
        assert_eq!(found(&frame(&bars(&["A", "B"], 60, H)), None), vec![]);
    }

    #[test]
    fn missing_column_problem_has_no_bar() {
        let f = frame(&bars(&["A"], 60, H)).drop("volume").unwrap();
        let problems = found(&f, None);
        assert_eq!(only(&problems, "missing_column"), vec![(None, None)]);
        assert_eq!(severity_of(&problems, "missing_column"), Severity::Error);
        assert!(
            problems[0].message.contains("'volume'"),
            "{}",
            problems[0].message
        );
    }

    #[test]
    fn wrong_type_names_symbol_and_datetime() {
        let mut f = frame(&bars(&["A"], 60, H));
        let mut text: Vec<String> = vec!["10".to_owned(); 60];
        text[1] = "ten".to_owned();
        f.replace("close", Column::from(Series::new("close".into(), text)))
            .unwrap();
        let problems = found(&f, None);
        assert_eq!(only(&problems, "wrong_type"), vec![bar("A", 2 * H)]);
        assert_eq!(severity_of(&problems, "wrong_type"), Severity::Error);
    }

    #[test]
    fn wrong_type_in_the_datetime_column_names_the_symbol() {
        let mut f = frame(&bars(&["A"], 60, H));
        let mut text: Vec<String> = (1..=60).map(|i| format_ns(i * H)).collect();
        text[0] = "yesterday".to_owned();
        f.replace(
            "datetime",
            Column::from(Series::new("datetime".into(), text)),
        )
        .unwrap();
        let problems = found(&f, None);
        assert_eq!(
            only(&problems, "wrong_type"),
            vec![(Some("A".to_owned()), None)]
        );
    }

    #[test]
    fn null_value_names_symbol_and_datetime() {
        let mut f = frame(&bars(&["A"], 60, H));
        let mut close: Vec<Option<f64>> = vec![Some(10.0); 60];
        close[3] = None;
        f.replace("close", Column::from(Series::new("close".into(), close)))
            .unwrap();
        let problems = found(&f, None);
        assert_eq!(only(&problems, "null_value"), vec![bar("A", 4 * H)]);
        assert_eq!(severity_of(&problems, "null_value"), Severity::Error);
    }

    #[test]
    fn duplicate_key_names_symbol_and_datetime() {
        let mut rows = bars(&["A"], 60, H);
        rows.times[1] = H;
        let problems = found(&frame(&rows), None);
        assert_eq!(only(&problems, "duplicate_key"), vec![bar("A", H)]);
        assert_eq!(severity_of(&problems, "duplicate_key"), Severity::Error);
    }

    #[test]
    fn non_positive_price_names_symbol_and_datetime() {
        let mut rows = bars(&["A"], 60, H);
        rows.low[2] = 0.0;
        let problems = found(&frame(&rows), None);
        assert_eq!(only(&problems, "non_positive_price"), vec![bar("A", 3 * H)]);
        assert_eq!(
            severity_of(&problems, "non_positive_price"),
            Severity::Error
        );
    }

    #[test]
    fn high_low_order_names_symbol_and_datetime() {
        let mut rows = bars(&["A"], 60, H);
        rows.high[4] = 9.5;
        rows.low[6] = 10.5;
        let problems = found(&frame(&rows), None);
        assert_eq!(
            only(&problems, "high_low_order"),
            vec![bar("A", 5 * H), bar("A", 7 * H)]
        );
        assert_eq!(severity_of(&problems, "high_low_order"), Severity::Error);
    }

    #[test]
    fn negative_volume_names_symbol_and_datetime() {
        let mut rows = bars(&["A"], 60, H);
        rows.volume[5] = -1.0;
        let problems = found(&frame(&rows), None);
        assert_eq!(only(&problems, "negative_volume"), vec![bar("A", 6 * H)]);
        assert_eq!(severity_of(&problems, "negative_volume"), Severity::Error);
    }

    #[test]
    fn unsupported_adj_factor_names_symbol_and_datetime() {
        let mut f = frame(&bars(&["A"], 60, H));
        let mut adj = vec![1.0; 60];
        adj[7] = 0.5;
        f.with_column(Column::from(Series::new("adj_factor".into(), adj)))
            .unwrap();
        let problems = found(&f, None);
        assert_eq!(
            only(&problems, "unsupported_adj_factor"),
            vec![bar("A", 8 * H)]
        );
        assert_eq!(
            severity_of(&problems, "unsupported_adj_factor"),
            Severity::Error
        );
    }

    #[test]
    fn empty_panel_is_the_only_problem() {
        let f = frame(&bars(&["A"], 60, H)).head(Some(0));
        let problems = found(&f, None);
        assert_eq!(problems.len(), 1);
        assert_eq!(only(&problems, "empty_panel"), vec![(None, None)]);
        assert_eq!(severity_of(&problems, "empty_panel"), Severity::Error);
    }

    #[test]
    fn mixed_interval_names_the_first_odd_gap() {
        let mut rows = bars(&["A"], 60, H);
        // gaps 50 to 55 are two hours: 6 of 59 gaps, more than 5%
        for (i, time) in rows.times.iter_mut().enumerate().skip(50) {
            *time += H * (i.min(55) as i64 - 49);
        }
        let first = rows.times[50];
        let problems = found(&frame(&rows), None);
        assert_eq!(only(&problems, "mixed_interval"), vec![bar("A", first)]);
        assert_eq!(severity_of(&problems, "mixed_interval"), Severity::Warning);
        // 2 odd gaps of 59 stay under 5%
        let mut few = bars(&["A"], 60, H);
        for (i, time) in few.times.iter_mut().enumerate().skip(50) {
            *time += H * (i.min(51) as i64 - 49);
        }
        assert_eq!(only(&found(&frame(&few), None), "mixed_interval"), vec![]);
    }

    #[test]
    fn the_day_offset_is_the_standard_offset_of_the_profile_zone() {
        let mut profile = calendar_profile(&["00:00-24:00"], "1111111", &[]);
        // standard time: no daylight saving in New York's or Sydney's offset
        for (zone, minutes) in [
            ("UTC", 0),
            ("Asia/Ho_Chi_Minh", 7 * 60),
            ("America/New_York", -5 * 60),
            ("Australia/Sydney", 10 * 60),
            ("Asia/Kolkata", 5 * 60 + 30),
        ] {
            profile.timezone = zone.to_owned();
            let want = minutes * 60 * NANOS_PER_SECOND;
            assert_eq!(day_offset_ns(&profile).unwrap(), want, "{zone}");
        }
        profile.timezone = "Mars/Olympus".to_owned();
        assert_eq!(day_offset_ns(&profile).unwrap_err().kind, ErrorKind::Config);
    }

    #[test]
    fn a_gap_across_the_whole_nanosecond_range_is_one_odd_gap() {
        let ends = [i64::MIN, i64::MAX];
        let one: Vec<String> = vec!["A".into(); 2];
        assert_eq!(infer_interval(&ends, &one), "1w");
        let mut rows = bars(&["A"], 2, H);
        rows.times = ends.to_vec();
        let all_day = calendar_profile(&["00:00-24:00"], "1111111", &[]);
        for profile in [None, Some(&all_day)] {
            let problems = found(&frame(&rows), profile);
            assert_eq!(only(&problems, "mixed_interval"), vec![bar("A", i64::MAX)]);
        }
        let clean = [("A", vec![(i64::MIN, None), (i64::MAX, None)])];
        let mut out = Vec::new();
        mixed_interval(&clean, None, "60m", H, &mut out);
        assert_eq!(only(&out, "mixed_interval"), vec![bar("A", i64::MAX)]);
    }

    /// Daily bars of the weekdays of 13 weeks from Monday 1970-01-05, each stamped at the next
    /// midnight (the close of a 00:00-24:00 session).
    fn weekday_bars() -> Rows {
        let mut rows = bars(&[], 0, D);
        for day in (4..4 + 91).filter(|d| (d - 4) % 7 < 5) {
            rows.times.push((day + 1) * D);
            rows.symbols.push("A");
            rows.open.push(10.0);
            rows.high.push(11.0);
            rows.low.push(9.0);
            rows.close.push(10.0);
            rows.volume.push(1.0);
        }
        rows
    }

    #[test]
    fn mixed_interval_skips_weekends_and_session_breaks_with_a_profile() {
        let f = frame(&weekday_bars());
        assert_eq!(
            only(&found(&f, None), "mixed_interval"),
            vec![bar("A", 12 * D)]
        );
        let weekdays = calendar_profile(&["00:00-24:00"], "1111100", &[]);
        assert_eq!(found(&f, Some(&weekdays)), vec![]);
        // hourly bars of a 09:00-12:00 session on 30 days: the overnight gaps are breaks
        let mut rows = bars(&[], 0, H);
        for day in 0..30 {
            for hour in [10, 11, 12] {
                rows.times.push(day * D + hour * H);
                rows.symbols.push("A");
                rows.open.push(10.0);
                rows.high.push(11.0);
                rows.low.push(9.0);
                rows.close.push(10.0);
                rows.volume.push(1.0);
            }
        }
        let f = frame(&rows);
        assert_eq!(
            only(&found(&f, None), "mixed_interval"),
            vec![bar("A", D + 10 * H)]
        );
        let morning = calendar_profile(&["09:00-12:00"], "1111111", &[]);
        assert_eq!(found(&f, Some(&morning)), vec![]);
    }

    #[test]
    fn outside_session_names_symbol_and_datetime() {
        let rows = bars(&["A"], 60, H);
        let profile = calendar_profile(&["00:00-12:00", "13:00-24:00"], "1111111", &[]);
        let problems = found(&frame(&rows), Some(&profile));
        // the bar ending at 13:00 covers 12:00-13:00, the closed hour
        assert_eq!(
            only(&problems, "outside_session"),
            vec![bar("A", 13 * H), bar("A", D + 13 * H)]
        );
        assert_eq!(severity_of(&problems, "outside_session"), Severity::Warning);
        assert_eq!(only(&found(&frame(&rows), None), "outside_session"), vec![]);
    }

    #[test]
    fn non_trading_day_names_symbol_and_datetime() {
        // 1970-01-01 is a Thursday: day 1 is Friday (a holiday here), day 2 Saturday
        let mut rows = bars(&["A"], 3, D);
        rows.times = vec![D, 2 * D, 3 * D];
        let profile = calendar_profile(&["00:00-24:00"], "1111100", &["1970-01-02"]);
        let problems = found(&frame(&rows), Some(&profile));
        assert_eq!(
            only(&problems, "non_trading_day"),
            vec![bar("A", 2 * D), bar("A", 3 * D)]
        );
        assert_eq!(severity_of(&problems, "non_trading_day"), Severity::Warning);
        assert_eq!(only(&found(&frame(&rows), None), "non_trading_day"), vec![]);
    }

    #[test]
    fn price_jump_names_symbol_and_datetime() {
        let mut rows = bars(&["A"], 60, H);
        rows.close[10] = 16.0;
        rows.high[10] = 16.0;
        let problems = found(&frame(&rows), None);
        assert_eq!(only(&problems, "price_jump"), vec![bar("A", 11 * H)]);
        assert_eq!(severity_of(&problems, "price_jump"), Severity::Warning);
    }

    /// Symbol `A` with `a` bars and symbol `B` with `b` bars, hourly from the same start.
    fn two(a: i64, b: i64) -> DataFrame {
        let mut rows = bars(&["A"], a, H);
        let other = bars(&["B"], b, H);
        rows.times.extend(other.times);
        rows.symbols.extend(other.symbols);
        rows.open.extend(other.open);
        rows.high.extend(other.high);
        rows.low.extend(other.low);
        rows.close.extend(other.close);
        rows.volume.extend(other.volume);
        frame(&rows)
    }

    #[test]
    fn stale_symbol_names_the_last_bar() {
        let problems = found(&two(81, 60), None);
        assert_eq!(only(&problems, "stale_symbol"), vec![bar("B", 60 * H)]);
        assert_eq!(severity_of(&problems, "stale_symbol"), Severity::Warning);
        // 20 bars before the panel end is not stale yet
        assert_eq!(only(&found(&two(80, 60), None), "stale_symbol"), vec![]);
    }

    #[test]
    fn short_history_names_the_first_bar() {
        let problems = found(&two(59, 60), None);
        assert_eq!(only(&problems, "short_history"), vec![bar("A", H)]);
        assert_eq!(severity_of(&problems, "short_history"), Severity::Warning);
    }

    #[test]
    fn unsorted_input_is_read_in_key_order_and_errors_come_first() {
        let mut rows = bars(&["A"], 59, H);
        rows.volume[3] = -1.0;
        let f = frame(&rows).reverse();
        let problems = found(&f, None);
        let rules: Vec<&str> = problems.iter().map(|p| p.rule).collect();
        assert_eq!(rules, vec!["negative_volume", "short_history"]);
        assert_eq!(only(&problems, "negative_volume"), vec![bar("A", 4 * H)]);
    }

    #[test]
    fn validate_panel_still_fails_fast_on_the_first_problem() {
        let mut rows = bars(&["A"], 60, H);
        rows.volume[1] = -1.0;
        rows.volume[2] = -1.0;
        assert_eq!(
            found(&frame(&rows), None).len(),
            2,
            "panel_problems lists both rows"
        );
        assert!(validate_panel(&frame(&rows)).is_err());
    }
}
