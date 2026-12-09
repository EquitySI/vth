//! The bars of one leg, read once and cut to the book's dates (Spec 10, section 13.3, step 1).
//!
//! A leg's days are its dataset's bars on its profile's calendar. A bar's trading date is the
//! local date of the instant just before its end, so a 24-hour market whose daily bar ends at
//! midnight belongs to the day that ends there. Nothing is filled forward: a day without a bar is
//! a day the leg does not run.

use std::collections::BTreeMap;
use std::ops::Range;

use chrono::{DateTime, NaiveDate, Utc};
use polars::prelude::{DataFrame, DataType};

use crate::book::config::{BookConfig, LegInput};
use crate::calendar::TradingCalendar;
use crate::error::{Problem, VtResult};
use crate::panel::f64_values;
use crate::profile::ProfileKind;
use crate::schema::{COL_ADJ_FACTOR, COL_CONTRACT};
use crate::sim::ledger::{interval, read_rows, Row};
use crate::types::DateTimeNs;

/// One trading day of a leg: its bar time and the rows of that bar in `window`.
#[derive(Debug, Clone, PartialEq)]
pub(crate) struct LegDay {
    /// The trading date, in the leg's time zone.
    pub date: NaiveDate,
    /// The end of the leg's bars of the day (UTC ns).
    pub time: DateTimeNs,
    /// The rows of the day, as positions in [`LegData::window`].
    pub rows: Range<usize>,
}

/// A leg's bars, ready to step.
pub(crate) struct LegData<'a> {
    pub calendar: TradingCalendar,
    /// The symbols of the panel, sorted.
    pub names: Vec<&'a str>,
    /// Every row of the panel, in panel order.
    pub rows: Vec<Row>,
    /// The contract of each row (a `future` leg only).
    pub contracts: Vec<Option<&'a str>>,
    /// Row positions inside the book's dates, by bar time and then panel order.
    pub window: Vec<usize>,
    /// The days of the window, in order.
    pub days: Vec<LegDay>,
    /// The bar interval label of the whole panel.
    pub interval: String,
}

/// The instant `ns` as a UTC time.
pub(crate) fn utc(ns: DateTimeNs) -> DateTime<Utc> {
    DateTime::from_timestamp_nanos(ns)
}

/// The trading date of a bar that ends at `end`.
pub(crate) fn trading_date(calendar: &TradingCalendar, end: DateTimeNs) -> NaiveDate {
    calendar.trading_date(utc(end.saturating_sub(1)))
}

/// A number as short text: no trailing zeros (`0.9`, not `0.900000`).
pub(crate) fn short_number(x: f64) -> String {
    let text = format!("{x:.6}");
    let text = text.trim_end_matches('0').trim_end_matches('.');
    text.to_owned()
}

/// The label a dataset goes by in a message: `Dataset 'id'` or `The dataset of leg 'x'`.
pub(crate) fn dataset_label(leg: &LegInput<'_>) -> String {
    match leg.dataset {
        Some(name) => format!("Dataset '{name}'"),
        None => format!("The dataset of leg '{}'", leg.id),
    }
}

/// Reads the contract column; `Err` is the problem text.
fn read_contracts(panel: &DataFrame) -> Result<Vec<Option<&str>>, String> {
    let column = panel
        .column(COL_CONTRACT)
        .map_err(|_| "has no contract column; a futures leg needs one".to_owned())?;
    if column.dtype() != &DataType::String {
        return Err("has a contract column that is not text".to_owned());
    }
    let values = column
        .as_materialized_series()
        .str()
        .map_err(|_| "has a contract column that is not text".to_owned())?;
    let contracts: Vec<Option<&str>> = values.iter().collect();
    if contracts.iter().any(|c| c.is_none_or(str::is_empty)) {
        return Err("has bars without a contract; a futures leg needs one on every bar".to_owned());
    }
    Ok(contracts)
}

/// True when the panel has an `adj_factor` column with a value other than 1.0.
fn adjusts_prices(panel: &DataFrame) -> VtResult<bool> {
    if panel.column(COL_ADJ_FACTOR).is_err() {
        return Ok(false);
    }
    let values = f64_values(panel, COL_ADJ_FACTOR)?;
    Ok(values
        .iter()
        .flatten()
        .any(|v| (*v - 1.0).abs() > f64::EPSILON))
}

impl<'a> LegData<'a> {
    /// Reads the leg's bars. A problem of the dataset is returned as `(field, message)` with the
    /// field `legs[index].dataset`.
    pub(crate) fn read(
        book: &BookConfig,
        index: usize,
        leg: &'a LegInput<'a>,
    ) -> Result<LegData<'a>, Vec<Problem>> {
        let field = format!("legs[{index}].dataset");
        let one = |message: String| vec![(field.clone(), message)];
        let label = dataset_label(leg);
        if adjusts_prices(leg.panel).map_err(|e| one(e.message))? {
            return Err(one(format!(
                "{label} has adj_factor values other than 1.0; books use raw prices."
            )));
        }
        crate::panel::validate_panel(leg.panel).map_err(|e| one(e.message))?;
        let blanks = vec![None; leg.panel.height()];
        let weights = leg.weights.unwrap_or(&blanks);
        if leg.weights.is_some_and(|w| w.len() != leg.panel.height()) {
            return Err(one(format!(
                "{label} has {} rows but the leg has {} weights; pass one weight per row.",
                leg.panel.height(),
                leg.weights.map_or(0, <[_]>::len)
            )));
        }
        let (names, rows) = read_rows(leg.panel, weights).map_err(|e| one(e.message))?;
        let contracts = if leg.profile.kind == ProfileKind::Future {
            read_contracts(leg.panel).map_err(|why| one(format!("{label} {why}.")))?
        } else {
            vec![None; rows.len()]
        };
        let calendar = TradingCalendar::new(leg.profile).map_err(|e| one(e.message))?;
        let interval = interval(&rows);
        let mut dates: BTreeMap<DateTimeNs, NaiveDate> = BTreeMap::new();
        let mut window: Vec<(DateTimeNs, usize)> = Vec::new();
        for (position, row) in rows.iter().enumerate() {
            let date = *dates
                .entry(row.time)
                .or_insert_with(|| trading_date(&calendar, row.time));
            if date >= book.start && date <= book.end {
                window.push((row.time, position));
            }
        }
        window.sort_unstable();
        let window: Vec<usize> = window.into_iter().map(|(_, position)| position).collect();
        let days = days_of(&rows, &window, &dates);
        Ok(LegData {
            calendar,
            names,
            rows,
            contracts,
            window,
            days,
            interval,
        })
    }

    /// The first and last trading date of the whole panel (not only the window).
    pub(crate) fn span(&self) -> Option<(NaiveDate, NaiveDate)> {
        let mut dates = self
            .rows
            .iter()
            .map(|r| trading_date(&self.calendar, r.time));
        let first = dates.next()?;
        let (lo, hi) = dates.fold((first, first), |(lo, hi), d| (lo.min(d), hi.max(d)));
        Some((lo, hi))
    }
}

/// The days of the window: one per bar time.
fn days_of(rows: &[Row], window: &[usize], dates: &BTreeMap<DateTimeNs, NaiveDate>) -> Vec<LegDay> {
    let mut days: Vec<LegDay> = Vec::new();
    for (position, index) in window.iter().enumerate() {
        let Some(row) = rows.get(*index) else {
            continue;
        };
        match days.last_mut() {
            Some(day) if day.time == row.time => day.rows.end = position + 1,
            _ => {
                let Some(date) = dates.get(&row.time) else {
                    continue;
                };
                days.push(LegDay {
                    date: *date,
                    time: row.time,
                    rows: position..position + 1,
                });
            }
        }
    }
    days
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn short_numbers_have_no_trailing_zeros() {
        assert_eq!(short_number(0.9), "0.9");
        assert_eq!(short_number(1.0), "1");
        assert_eq!(short_number(0.8999999999999999), "0.9");
        assert_eq!(short_number(0.125), "0.125");
    }
}
