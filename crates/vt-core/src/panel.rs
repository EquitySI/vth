//! Panel contract helpers: validation of the bar panel (Spec 03, section 1), coercion and sorting
//! of raw columns, and bar interval inference.
//!
//! The panel is a long table, one row per `(symbol, datetime)`, sorted by symbol then datetime.
//! [`validate_panel`] checks every rule of sections 1.1 and 1.2 and reports the column and the
//! first bad row. The richer report with warnings belongs to the data lane (Spec 14, section 4).

use std::collections::BTreeMap;

use polars::prelude::*;

use crate::error::{VtError, VtResult};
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
                *counts.entry(b - a).or_default() += 1;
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
}
