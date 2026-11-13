//! `Series`: one value per row of its parent panel (Spec 04, sections 2, 4 and 5).
//!
//! A `Series` owns an `Arc` Polars series plus the identity and index of its parent
//! [`DataFrame`](crate::dataframe::DataFrame). Every operation is eager and returns a new
//! `Series` with the same parent. **There is one missing value, null**: `NaN` and `±inf` produced
//! by an operation become null in exactly one place, [`Series::from_f64`] (the "finish" step).
//!
//! The operators live in `series_ops.rs`, the time-axis methods in `series_time.rs` and
//! `Rolling`/`Ewm` in `rolling.rs`. Authors of new operators (the `ta` lane) build on the helpers
//! here: [`Series::f64_values`], [`Series::from_f64`], [`Series::from_values`],
//! [`Series::map_segments`] and [`Series::map_groups`].

use std::fmt;
use std::sync::Arc;

use polars::prelude::{DataType, NamedFrom, Series as PlSeries, TimeUnit, TimeZone};
use vt_core::error::{VtError, VtResult};
use vt_core::types::DateTimeNs;

use crate::causality::require_not_in_alpha;
use crate::index::PanelIndex;

/// Identity token of a `DataFrame`; two `Series` can be combined only when their tokens are the
/// same allocation.
#[derive(Debug)]
pub struct ParentToken;

/// The parent of a `Series`: identity plus the shared index.
#[derive(Debug, Clone)]
pub struct Parent {
    /// Identity token (pointer equality).
    pub token: Arc<ParentToken>,
    /// Segment and group indexes of the parent panel.
    pub index: Arc<PanelIndex>,
}

impl Parent {
    /// A new parent with a fresh identity.
    pub fn new(index: Arc<PanelIndex>) -> Parent {
        Parent {
            token: Arc::new(ParentToken),
            index,
        }
    }

    /// Same identity (pointer equality of the token).
    pub fn same_as(&self, other: &Parent) -> bool {
        Arc::ptr_eq(&self.token, &other.token)
    }

    /// A number that is unique among live parents (for messages and debugging only).
    pub fn id(&self) -> usize {
        Arc::as_ptr(&self.token) as usize
    }
}

/// The data type of a `Series`.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DType {
    /// 64-bit float.
    Float64,
    /// 64-bit signed integer.
    Int64,
    /// Boolean.
    Boolean,
    /// Text.
    String,
    /// Datetime in nanoseconds, UTC.
    Datetime,
}

impl DType {
    /// Name as shown to users, for example `"Float64"`.
    pub fn as_str(self) -> &'static str {
        match self {
            DType::Float64 => "Float64",
            DType::Int64 => "Int64",
            DType::Boolean => "Boolean",
            DType::String => "String",
            DType::Datetime => "Datetime(ns, UTC)",
        }
    }
}

impl fmt::Display for DType {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

/// The values of a `Series` as plain vectors; `None` is null.
#[derive(Debug, Clone, PartialEq)]
pub enum Values {
    /// Floats.
    F64(Vec<Option<f64>>),
    /// Integers.
    I64(Vec<Option<i64>>),
    /// Booleans.
    Bool(Vec<Option<bool>>),
    /// Text.
    Str(Vec<Option<String>>),
    /// UTC nanoseconds.
    Datetime(Vec<Option<DateTimeNs>>),
}

impl Values {
    /// Number of values.
    pub fn len(&self) -> usize {
        match self {
            Values::F64(v) => v.len(),
            Values::I64(v) => v.len(),
            Values::Bool(v) => v.len(),
            Values::Str(v) => v.len(),
            Values::Datetime(v) => v.len(),
        }
    }

    /// True when there are no values.
    pub fn is_empty(&self) -> bool {
        self.len() == 0
    }

    /// The data type of these values.
    pub fn dtype(&self) -> DType {
        match self {
            Values::F64(_) => DType::Float64,
            Values::I64(_) => DType::Int64,
            Values::Bool(_) => DType::Boolean,
            Values::Str(_) => DType::String,
            Values::Datetime(_) => DType::Datetime,
        }
    }
}

impl Values {
    /// Reads a Polars series of a supported type (`Float64`, `Int64`, `Boolean`, `String`,
    /// `Datetime`) into plain vectors.
    pub fn from_polars(series: &PlSeries) -> VtResult<Values> {
        let err = |e: polars::error::PolarsError| internal("cannot read Series values", e);
        Ok(match series.dtype() {
            DataType::Float64 => Values::F64(series.f64().map_err(err)?.iter().collect()),
            DataType::Int64 => Values::I64(series.i64().map_err(err)?.iter().collect()),
            DataType::Boolean => Values::Bool(series.bool().map_err(err)?.iter().collect()),
            DataType::String => Values::Str(
                series.str().map_err(err)?.iter().map(|v| v.map(str::to_owned)).collect(),
            ),
            DataType::Datetime(_, _) => {
                Values::Datetime(series.datetime().map_err(err)?.phys.iter().collect())
            }
            other => {
                return Err(VtError::data(format!(
                    "column '{}' has unsupported type {other}. Use Float64, Int64, Boolean, String or Datetime.",
                    series.name()
                )))
            }
        })
    }
}

/// A few rows of a `Series` with their keys, returned by `head` and `tail`.
#[derive(Debug, Clone, PartialEq)]
pub struct SeriesRows {
    /// Name of the Series.
    pub name: String,
    /// Bar end of each row (UTC ns).
    pub datetimes: Vec<DateTimeNs>,
    /// Symbol of each row.
    pub symbols: Vec<String>,
    /// The values.
    pub values: Values,
}

/// Turns `NaN` and `±inf` into null (the one place this happens).
pub fn finish_f64(values: Vec<Option<f64>>) -> Vec<Option<f64>> {
    values
        .into_iter()
        .map(|v| v.filter(|x| x.is_finite()))
        .collect()
}

fn internal(context: &str, err: impl fmt::Display) -> VtError {
    VtError::internal(format!(
        "{context}: {err}. This is a bug in vt-frame; please report it."
    ))
}

/// One value per row of the parent panel.
#[derive(Debug, Clone)]
pub struct Series {
    name: String,
    values: PlSeries,
    parent: Parent,
}

impl Series {
    /// Wraps a Polars series of the parent's length. Numeric columns other than `Float64` and
    /// `Int64` are cast (integers to `Int64`, floats to `Float64`).
    pub fn from_polars(parent: &Parent, series: PlSeries) -> VtResult<Series> {
        if series.len() != parent.index.n_rows() {
            return Err(VtError::alpha_output(format!(
                "Series has {} rows but its DataFrame has {}. Build Series from the DataFrame you were given.",
                series.len(),
                parent.index.n_rows()
            )));
        }
        let name = series.name().to_string();
        let dtype = series.dtype().clone();
        let values = match dtype {
            DataType::Float64 | DataType::Boolean | DataType::String | DataType::Int64 => series,
            DataType::Datetime(unit, _) => {
                let ns = if unit == TimeUnit::Nanoseconds {
                    series
                } else {
                    series
                        .cast(&DataType::Datetime(TimeUnit::Nanoseconds, None))
                        .map_err(|e| internal("cannot convert datetime unit", e))?
                };
                ns.cast(&DataType::Datetime(TimeUnit::Nanoseconds, Some(TimeZone::UTC)))
                    .map_err(|e| internal("cannot set UTC time zone", e))?
            }
            ref other if other.is_integer() => series
                .cast(&DataType::Int64)
                .map_err(|e| VtError::data(format!("column '{name}' cannot be cast to Int64: {e}.")))?,
            ref other if other.is_float() => series
                .cast(&DataType::Float64)
                .map_err(|e| VtError::data(format!("column '{name}' cannot be cast to Float64: {e}.")))?,
            other => {
                return Err(VtError::data(format!(
                    "column '{name}' has unsupported type {other}. Use Float64, Int64, Boolean, String or Datetime."
                )))
            }
        };
        Ok(Series {
            name,
            values,
            parent: parent.clone(),
        })
    }

    /// Builds a `Series` of the parent's length from plain values. For floats, `NaN` and
    /// infinity become null.
    pub fn from_values(parent: &Parent, name: &str, values: Values) -> VtResult<Series> {
        let expected = parent.index.n_rows();
        if values.len() != expected {
            return Err(VtError::alpha_output(format!(
                "Series has {} values but its DataFrame has {expected} rows. Return one value per row.",
                values.len()
            )));
        }
        let polars = match values {
            Values::F64(v) => PlSeries::new(name.into(), finish_f64(v)),
            Values::I64(v) => PlSeries::new(name.into(), v),
            Values::Bool(v) => PlSeries::new(name.into(), v),
            Values::Str(v) => PlSeries::new(name.into(), v),
            Values::Datetime(v) => PlSeries::new(name.into(), v)
                .cast(&DataType::Datetime(
                    TimeUnit::Nanoseconds,
                    Some(TimeZone::UTC),
                ))
                .map_err(|e| internal("cannot build datetime Series", e))?,
        };
        Ok(Series {
            name: name.to_owned(),
            values: polars,
            parent: parent.clone(),
        })
    }

    /// The "finish" step: builds a float `Series` with `NaN` and `±inf` turned into null.
    pub fn from_f64(parent: &Parent, name: &str, values: Vec<Option<f64>>) -> VtResult<Series> {
        Series::from_values(parent, name, Values::F64(values))
    }

    /// A new `Series` with the same parent and a result of `values` named like `self`.
    pub fn like(&self, values: Values) -> VtResult<Series> {
        Series::from_values(&self.parent, &self.name, values)
    }

    /// Same values under another name.
    pub fn rename(&self, name: &str) -> Series {
        let mut out = self.clone();
        out.name = name.to_owned();
        out.values = out.values.with_name(name.into());
        out
    }

    /// Name of the Series (the column name for `df['close']`).
    pub fn name(&self) -> &str {
        &self.name
    }

    /// Number of rows.
    pub fn len(&self) -> usize {
        self.values.len()
    }

    /// True when the parent has no rows.
    pub fn is_empty(&self) -> bool {
        self.values.is_empty()
    }

    /// The data type.
    pub fn dtype(&self) -> DType {
        match self.values.dtype() {
            DataType::Float64 => DType::Float64,
            DataType::Int64 => DType::Int64,
            DataType::Boolean => DType::Boolean,
            DataType::String => DType::String,
            _ => DType::Datetime,
        }
    }

    /// The parent identity and index.
    pub fn parent(&self) -> &Parent {
        &self.parent
    }

    /// The shared index of the parent panel.
    pub fn index(&self) -> &Arc<PanelIndex> {
        &self.parent.index
    }

    /// True when both Series come from the same `DataFrame`.
    pub fn same_parent(&self, other: &Series) -> bool {
        self.parent.same_as(&other.parent)
    }

    /// Fails with `AlphaError("Series come from different DataFrames")` unless the parents match.
    pub fn check_parent(&self, other: &Series) -> VtResult<()> {
        if self.same_parent(other) {
            Ok(())
        } else {
            Err(VtError::alpha(
                "Series come from different DataFrames. Build every Series from the single `df` \
                 passed to the alpha; do not mix Series of different frames.",
            ))
        }
    }

    /// The underlying Polars series (cheap `Arc` clone). Not available while an alpha runs.
    pub fn to_polars(&self) -> VtResult<PlSeries> {
        require_not_in_alpha("to_polars()")?;
        Ok(self.values.clone())
    }

    /// The Polars series without the guard check, for the crate and the data layer.
    pub fn polars(&self) -> &PlSeries {
        &self.values
    }

    /// The values as plain vectors.
    pub fn values(&self) -> VtResult<Values> {
        Values::from_polars(&self.values)
    }

    /// Numeric values as `f64`: floats as they are, integers converted, booleans as `0.0`/`1.0`.
    /// Text and datetime Series raise `TypeError`.
    pub fn f64_values(&self) -> VtResult<Vec<Option<f64>>> {
        match self.values()? {
            Values::F64(v) => Ok(v),
            Values::I64(v) => Ok(v.into_iter().map(|x| x.map(|i| i as f64)).collect()),
            Values::Bool(v) => Ok(v.into_iter().map(|x| x.map(f64::from)).collect()),
            Values::Str(_) | Values::Datetime(_) => Err(VtError::type_error(format!(
                "operation needs a numeric or boolean Series, got {} Series '{}'. Select a numeric column.",
                self.dtype(),
                self.name
            ))),
        }
    }

    /// Booleans; any other type raises `TypeError` with advice.
    pub fn bool_values(&self) -> VtResult<Vec<Option<bool>>> {
        match self.values()? {
            Values::Bool(v) => Ok(v),
            _ => Err(VtError::type_error(format!(
                "&, | and ~ need boolean Series, got {} Series '{}'. Compare first, for example \
                 (x > 0) & (y > 0).",
                self.dtype(),
                self.name
            ))),
        }
    }

    /// Applies `f` to the values of each symbol segment (rows of one symbol, in datetime
    /// order) and joins the results into one aligned float Series. `f` must return one value per
    /// input value. This is the building block of every time-axis operation.
    pub fn map_segments<F>(&self, f: F) -> VtResult<Series>
    where
        F: Fn(&[Option<f64>]) -> Vec<Option<f64>>,
    {
        let input = self.f64_values()?;
        let mut out: Vec<Option<f64>> = Vec::with_capacity(input.len());
        for range in self.parent.index.segments() {
            let segment = input.get(range.clone()).unwrap_or(&[]);
            let result = f(segment);
            if result.len() != segment.len() {
                return Err(VtError::internal(format!(
                    "a time-axis kernel returned {} values for a segment of {}. This is a bug in the operator.",
                    result.len(),
                    segment.len()
                )));
            }
            out.extend(result);
        }
        Series::from_f64(&self.parent, &self.name, out)
    }

    /// Applies `f` to the values of each datetime group (one value per symbol that has a row at
    /// that datetime, in sorted symbol order) and scatters the results back to the rows. This is
    /// the building block of every cross-sectional operation.
    pub fn map_groups<F>(&self, f: F) -> VtResult<Series>
    where
        F: Fn(&[Option<f64>]) -> Vec<Option<f64>>,
    {
        let input = self.f64_values()?;
        let mut out: Vec<Option<f64>> = vec![None; input.len()];
        for rows in self.parent.index.groups() {
            let group: Vec<Option<f64>> = rows
                .iter()
                .map(|row| input.get(*row).copied().flatten())
                .collect();
            let result = f(&group);
            if result.len() != rows.len() {
                return Err(VtError::internal(format!(
                    "a cross-sectional kernel returned {} values for a group of {}. This is a bug in the operator.",
                    result.len(),
                    rows.len()
                )));
            }
            for (row, value) in rows.iter().zip(result) {
                if let Some(slot) = out.get_mut(*row) {
                    *slot = value;
                }
            }
        }
        Series::from_f64(&self.parent, &self.name, out)
    }

    /// The first `n` rows with their datetime and symbol. Not available while an alpha is being
    /// evaluated.
    pub fn head(&self, n: usize) -> VtResult<SeriesRows> {
        require_not_in_alpha("head()")?;
        self.rows(0..n.min(self.len()))
    }

    /// The last `n` rows with their datetime and symbol; see [`Series::head`].
    pub fn tail(&self, n: usize) -> VtResult<SeriesRows> {
        require_not_in_alpha("tail()")?;
        let len = self.len();
        self.rows(len.saturating_sub(n)..len)
    }

    fn rows(&self, range: std::ops::Range<usize>) -> VtResult<SeriesRows> {
        let index = &self.parent.index;
        let datetimes = range
            .clone()
            .map(|row| index.times.get(row).copied().unwrap_or(0))
            .collect();
        let symbols = range
            .clone()
            .map(|row| index.symbol_at(row).to_owned())
            .collect();
        let values = match self.values()? {
            Values::F64(v) => Values::F64(v.get(range).unwrap_or(&[]).to_vec()),
            Values::I64(v) => Values::I64(v.get(range).unwrap_or(&[]).to_vec()),
            Values::Bool(v) => Values::Bool(v.get(range).unwrap_or(&[]).to_vec()),
            Values::Str(v) => Values::Str(v.get(range).unwrap_or(&[]).to_vec()),
            Values::Datetime(v) => Values::Datetime(v.get(range).unwrap_or(&[]).to_vec()),
        };
        Ok(SeriesRows {
            name: self.name.clone(),
            datetimes,
            symbols,
            values,
        })
    }

    /// All values as a plain list, `None` for null. Not available while an alpha is being
    /// evaluated (it would allow Python loops over values).
    pub fn to_list(&self) -> VtResult<Values> {
        require_not_in_alpha("to_list()")?;
        self.values()
    }
}

#[cfg(test)]
pub(crate) mod testkit {
    //! Small panels for the unit tests of this crate.

    use super::*;
    use crate::dataframe::DataFrame;
    use polars::prelude::{Column, DataFrame as PlFrame};
    use vt_core::panel::datetime_series;

    pub const H: i64 = 3_600_000_000_000;

    /// A (symbol, time) panel with a `close` column; symbols must be sorted, times increasing.
    pub fn panel(rows: &[(&str, i64, f64)]) -> DataFrame {
        let times: Vec<i64> = rows.iter().map(|r| r.1 * H).collect();
        let symbols: Vec<&str> = rows.iter().map(|r| r.0).collect();
        let close: Vec<f64> = rows.iter().map(|r| r.2).collect();
        let open: Vec<f64> = close.clone();
        let high: Vec<f64> = close.iter().map(|c| c + 1.0).collect();
        let low: Vec<f64> = close.iter().map(|c| (c - 1.0).max(0.5)).collect();
        let volume: Vec<f64> = vec![100.0; rows.len()];
        let columns: Vec<Column> = vec![
            datetime_series("datetime", times).unwrap().into(),
            PlSeries::new("symbol".into(), symbols).into(),
            PlSeries::new("open".into(), open).into(),
            PlSeries::new("high".into(), high).into(),
            PlSeries::new("low".into(), low).into(),
            PlSeries::new("close".into(), close).into(),
            PlSeries::new("volume".into(), volume).into(),
        ];
        DataFrame::new(PlFrame::new(rows.len(), columns).unwrap(), Some("1h")).unwrap()
    }

    /// Two symbols with three bars each; A closes 1,2,3 and B closes 10,20,30.
    pub fn two_symbol_panel() -> DataFrame {
        panel(&[
            ("A", 1, 1.0),
            ("A", 2, 2.0),
            ("A", 3, 3.0),
            ("B", 1, 10.0),
            ("B", 2, 20.0),
            ("B", 3, 30.0),
        ])
    }

    pub fn floats(s: &Series) -> Vec<Option<f64>> {
        s.f64_values().unwrap()
    }
}

#[cfg(test)]
mod tests {
    use super::testkit::*;
    use super::*;
    use vt_core::error::ErrorKind;

    #[test]
    fn column_series_has_one_value_per_row_and_a_name() {
        let df = two_symbol_panel();
        let close = df.column("close").unwrap();
        assert_eq!(close.name(), "close");
        assert_eq!(close.len(), 6);
        assert_eq!(close.dtype(), DType::Float64);
        assert_eq!(floats(&close)[3], Some(10.0));
    }

    #[test]
    fn finish_turns_nan_and_infinity_into_null() {
        let df = two_symbol_panel();
        let parent = df.parent();
        let values = vec![
            Some(1.0),
            Some(f64::NAN),
            Some(f64::INFINITY),
            Some(f64::NEG_INFINITY),
            None,
            Some(2.0),
        ];
        let s = Series::from_f64(parent, "x", values).unwrap();
        assert_eq!(
            floats(&s),
            vec![Some(1.0), None, None, None, None, Some(2.0)]
        );
    }

    #[test]
    fn wrong_length_is_an_alpha_output_error() {
        let df = two_symbol_panel();
        let err = Series::from_f64(df.parent(), "x", vec![Some(1.0)]).unwrap_err();
        assert_eq!(err.kind, ErrorKind::AlphaOutput);
    }

    #[test]
    fn parents_are_compared_by_identity() {
        let a = two_symbol_panel();
        let b = two_symbol_panel();
        let sa = a.column("close").unwrap();
        let sb = b.column("close").unwrap();
        assert!(sa.same_parent(&a.column("open").unwrap()));
        let err = sa.check_parent(&sb).unwrap_err();
        assert_eq!(err.kind, ErrorKind::Alpha);
        assert!(err
            .message
            .contains("Series come from different DataFrames"));
    }

    #[test]
    fn map_segments_never_crosses_symbols() {
        let df = two_symbol_panel();
        let close = df.column("close").unwrap();
        let first_of_segment = close
            .map_segments(|seg| {
                seg.iter()
                    .enumerate()
                    .map(|(i, v)| if i == 0 { None } else { *v })
                    .collect()
            })
            .unwrap();
        assert_eq!(
            floats(&first_of_segment),
            vec![None, Some(2.0), Some(3.0), None, Some(20.0), Some(30.0)]
        );
    }

    #[test]
    fn map_groups_works_per_datetime_with_unbalanced_panels() {
        // B has no bar at t=1.
        let df = panel(&[("A", 1, 1.0), ("A", 2, 2.0), ("B", 2, 20.0)]);
        let close = df.column("close").unwrap();
        let counts = close
            .map_groups(|group| vec![Some(group.len() as f64); group.len()])
            .unwrap();
        assert_eq!(floats(&counts), vec![Some(1.0), Some(2.0), Some(2.0)]);
    }

    #[test]
    fn text_series_are_not_numeric() {
        let df = two_symbol_panel();
        let symbol = df.column("symbol").unwrap();
        assert_eq!(symbol.dtype(), DType::String);
        assert_eq!(symbol.f64_values().unwrap_err().kind, ErrorKind::Type);
    }

    #[test]
    fn inspection_is_banned_during_alpha_evaluation() {
        let df = two_symbol_panel();
        let close = df.column("close").unwrap();
        assert!(close.to_list().is_ok());
        assert!(close.to_polars().is_ok());
        let _eval = crate::causality::AlphaEvalGuard::enter();
        assert_eq!(close.to_list().unwrap_err().kind, ErrorKind::BannedMethod);
        assert_eq!(close.to_polars().unwrap_err().kind, ErrorKind::BannedMethod);
        assert_eq!(close.head(2).unwrap_err().kind, ErrorKind::BannedMethod);
        assert_eq!(close.tail(2).unwrap_err().kind, ErrorKind::BannedMethod);
        // name, dtype and len are always allowed
        assert_eq!(
            (close.name(), close.len(), close.dtype()),
            ("close", 6, DType::Float64)
        );
    }

    #[test]
    fn head_and_tail_return_datetime_symbol_value() {
        let df = two_symbol_panel();
        let close = df.column("close").unwrap();
        let head = close.head(2).unwrap();
        assert_eq!(head.symbols, ["A", "A"]);
        assert_eq!(head.datetimes, [H, 2 * H]);
        assert_eq!(head.values, Values::F64(vec![Some(1.0), Some(2.0)]));
        let tail = close.tail(1).unwrap();
        assert_eq!((tail.symbols[0].as_str(), tail.datetimes[0]), ("B", 3 * H));
        assert_eq!(close.head(100).unwrap().values.len(), 6);
    }
}
