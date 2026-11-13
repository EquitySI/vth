//! The positions frame (Spec 03, section 4): the table that carries decisions out of the alpha
//! layer. This module checks its contract; the engine builds the frame.
//!
//! Invariant tested for every row: `price_time <= datetime` (the price never comes from the
//! future of the decision).

use std::str::FromStr;

use polars::prelude::*;

use crate::error::{VtError, VtResult};
use crate::panel::{datetime_values, f64_values, format_ns, symbol_values};
use crate::schema::{
    COL_DATETIME, COL_PRICE, COL_PRICE_TIME, COL_RAW_WEIGHT, COL_RULE, COL_TARGET_WEIGHT,
    POSITIONS_COLUMNS,
};
use crate::types::RuleCode;

fn bad(message: String, column: &str, row: usize) -> VtError {
    VtError::data(message)
        .with_detail("column", column)
        .with_detail("row", row.to_string())
}

/// Checks that `frame` is a positions frame: the seven columns with the right types, finite
/// weights, a positive price, a known `rule` code, and `price_time <= datetime` on every row.
pub fn validate_positions_frame(frame: &DataFrame) -> VtResult<()> {
    for name in POSITIONS_COLUMNS {
        if frame.column(name).is_err() {
            return Err(VtError::data(format!(
                "positions frame is missing column '{name}'. Expected columns: {}.",
                POSITIONS_COLUMNS.join(", ")
            )));
        }
    }
    let decided = datetime_values(frame)?;
    let symbols = symbol_values(frame)?;
    let price_times = {
        let series = frame
            .column(COL_PRICE_TIME)
            .map_err(|e| VtError::data(e.to_string()))?;
        let dt = series.as_materialized_series().datetime().map_err(|_| {
            VtError::data(format!(
                "column '{COL_PRICE_TIME}' must be Datetime(ns, UTC), got {}. Convert it to UTC timestamps.",
                series.dtype()
            ))
        })?;
        dt.phys.iter().collect::<Vec<_>>()
    };
    let raw = f64_values(frame, COL_RAW_WEIGHT)?;
    let target = f64_values(frame, COL_TARGET_WEIGHT)?;
    let price = f64_values(frame, COL_PRICE)?;
    let rules: Vec<Option<String>> = {
        let series = frame
            .column(COL_RULE)
            .map_err(|e| VtError::data(e.to_string()))?;
        let text = series.as_materialized_series().str().map_err(|_| {
            VtError::data(format!(
                "column '{COL_RULE}' must be String, got {}.",
                series.dtype()
            ))
        })?;
        text.iter().map(|v| v.map(str::to_owned)).collect()
    };
    for row in 0..frame.height() {
        let (Some(Some(at)), Some(Some(from))) = (decided.get(row), price_times.get(row)) else {
            return Err(bad(
                format!("null datetime or price_time at row {row}."),
                COL_DATETIME,
                row,
            ));
        };
        if from > at {
            let symbol = symbols.get(row).cloned().flatten().unwrap_or_default();
            return Err(bad(
                format!(
                    "price_time {} is after datetime {} at row {row} (symbol '{symbol}'). \
                     A decision may only use a price from its own bar or earlier.",
                    format_ns(*from),
                    format_ns(*at)
                ),
                COL_PRICE_TIME,
                row,
            ));
        }
        for (name, values) in [(COL_RAW_WEIGHT, &raw), (COL_TARGET_WEIGHT, &target)] {
            if !values
                .get(row)
                .copied()
                .flatten()
                .is_some_and(f64::is_finite)
            {
                return Err(bad(
                    format!("{name} must be a finite number at row {row}."),
                    name,
                    row,
                ));
            }
        }
        if !price
            .get(row)
            .copied()
            .flatten()
            .is_some_and(|p| p.is_finite() && p > 0.0)
        {
            return Err(bad(
                format!("price must be > 0 at row {row}."),
                COL_PRICE,
                row,
            ));
        }
        let rule = rules.get(row).cloned().flatten().unwrap_or_default();
        if RuleCode::from_str(&rule).is_err() {
            return Err(bad(
                format!("unknown rule code '{rule}' at row {row}."),
                COL_RULE,
                row,
            ));
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::panel::datetime_series;

    const H: i64 = 3_600_000_000_000;

    fn frame(price_times: Vec<i64>) -> DataFrame {
        let n = price_times.len();
        let columns: Vec<Column> = vec![
            datetime_series("datetime", vec![H, 2 * H]).unwrap().into(),
            Series::new("symbol".into(), ["A", "A"]).into(),
            Series::new("raw_weight".into(), [0.5, 1.0]).into(),
            Series::new("target_weight".into(), [0.5, 0.25]).into(),
            Series::new("price".into(), [10.0, 11.0]).into(),
            datetime_series("price_time", price_times).unwrap().into(),
            Series::new("rule".into(), ["NONE", "GROSS_SCALE"]).into(),
        ];
        DataFrame::new(n, columns).unwrap()
    }

    #[test]
    fn a_valid_frame_passes() {
        assert!(validate_positions_frame(&frame(vec![H, 2 * H])).is_ok());
        // an earlier price is fine (the last known bar before a halt)
        assert!(validate_positions_frame(&frame(vec![H, H])).is_ok());
    }

    #[test]
    fn price_time_after_datetime_is_rejected_with_row_and_column() {
        let err = validate_positions_frame(&frame(vec![H, 3 * H])).unwrap_err();
        assert!(
            err.message.contains("price_time") && err.message.contains("row 1"),
            "{}",
            err.message
        );
        assert_eq!(
            err.details.get("column").map(String::as_str),
            Some("price_time")
        );
        assert_eq!(err.details.get("row").map(String::as_str), Some("1"));
    }

    #[test]
    fn missing_column_unknown_rule_and_bad_numbers_are_rejected() {
        let missing = frame(vec![H, 2 * H]).drop("rule").unwrap();
        assert!(validate_positions_frame(&missing)
            .unwrap_err()
            .message
            .contains("'rule'"));

        let mut unknown = frame(vec![H, 2 * H]);
        unknown
            .replace(
                "rule",
                Column::from(Series::new("rule".into(), ["NONE", "MAGIC"])),
            )
            .unwrap();
        assert!(validate_positions_frame(&unknown)
            .unwrap_err()
            .message
            .contains("MAGIC"));

        let mut nan = frame(vec![H, 2 * H]);
        nan.replace(
            "target_weight",
            Column::from(Series::new("target_weight".into(), [0.5, f64::NAN])),
        )
        .unwrap();
        assert!(validate_positions_frame(&nan)
            .unwrap_err()
            .message
            .contains("target_weight"));

        let mut free = frame(vec![H, 2 * H]);
        free.replace(
            "price",
            Column::from(Series::new("price".into(), [10.0, 0.0])),
        )
        .unwrap();
        assert!(validate_positions_frame(&free)
            .unwrap_err()
            .message
            .contains("price must be > 0"));
    }
}
