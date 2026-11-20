//! `DataFrame`: the bar panel as alpha code sees it (Spec 04, sections 2.1 and 7).
//!
//! It wraps one eager Polars frame that satisfies the panel contract (Spec 03, section 1), sorted
//! by `(symbol, datetime)`, plus the [`PanelIndex`] computed once. It carries the bar `interval`
//! and optionally the instruments table. The engine gives each alpha call its own
//! [`DataFrame::shallow_copy`], so `df['x'] = series` never leaks between runs; every copy has a
//! unique identity and Series of two copies cannot be combined.

use std::sync::Arc;

use polars::prelude::{BooleanChunked, Column, DataFrame as PlFrame, NewChunkedArray};
use vt_core::error::{VtError, VtResult};
use vt_core::panel::{
    canonical_interval, coerce_and_sort, datetime_values, infer_interval, interval_to_ns,
    symbol_values, validate_panel,
};
use vt_core::schema::{resolve_alias, COL_DATETIME, COL_SYMBOL};
use vt_core::types::DateTimeNs;

use crate::causality::require_not_in_alpha;
use crate::index::PanelIndex;
use crate::series::{DType, Parent, Series};

/// A validated bar panel.
#[derive(Debug, Clone)]
pub struct DataFrame {
    parent: Parent,
    frame: PlFrame,
    row_symbols: Arc<Vec<String>>,
    interval: String,
    instruments: Option<PlFrame>,
}

impl DataFrame {
    /// Builds a `DataFrame` from a panel that is already sorted by `(symbol, datetime)`; every
    /// rule of `validate_panel` is checked. `interval` (for example `"60m"`) is inferred from the
    /// most common gap when `None`.
    pub fn new(frame: PlFrame, interval: Option<&str>) -> VtResult<DataFrame> {
        validate_panel(&frame)?;
        let times: Vec<DateTimeNs> = datetime_values(&frame)?.into_iter().flatten().collect();
        let symbols: Vec<String> = symbol_values(&frame)?.into_iter().flatten().collect();
        let interval = match interval {
            Some(label) => {
                interval_to_ns(label)?;
                canonical_interval(label).to_owned()
            }
            None => infer_interval(&times, &symbols),
        };
        let index = Arc::new(PanelIndex::build(&times, &symbols));
        Ok(DataFrame {
            parent: Parent::new(index),
            frame,
            row_symbols: Arc::new(symbols),
            interval,
            instruments: None,
        })
    }

    /// Like [`DataFrame::new`], but first casts numeric columns to `Float64` and sorts the rows by
    /// `(symbol, datetime)`.
    pub fn normalize(frame: &PlFrame, interval: Option<&str>) -> VtResult<DataFrame> {
        DataFrame::new(coerce_and_sort(frame)?, interval)
    }

    /// The identity and index shared with every `Series` of this frame.
    pub fn parent(&self) -> &Parent {
        &self.parent
    }

    /// A copy with a **new identity** that shares the columns (nothing is copied). The engine
    /// hands one to every alpha call.
    pub fn shallow_copy(&self) -> DataFrame {
        let mut copy = self.clone();
        copy.parent = Parent::new(Arc::clone(&self.parent.index));
        copy
    }

    /// Column `name` as a `Series`. The names `raw_open`, `raw_high`, `raw_low` and `raw_close`
    /// are aliases of the price columns (Spec 03, section 1.4).
    pub fn column(&self, name: &str) -> VtResult<Series> {
        let actual = if self.frame.column(name).is_ok() {
            name
        } else {
            resolve_alias(name)
        };
        match self.frame.column(actual) {
            Ok(col) => {
                let series = col.as_materialized_series().clone().with_name(name.into());
                Series::from_polars(&self.parent, series)
            }
            Err(_) => Err(VtError::data(format!(
                "column '{name}' not found; available columns are {:?}. Check the spelling or add \
                 the column with df['{name}'] = series.",
                self.columns()
            ))),
        }
    }

    /// Adds or replaces a column on **this** frame. The Series must come from this frame. The
    /// index columns `datetime` and `symbol` cannot be replaced.
    pub fn set_column(&mut self, name: &str, series: &Series) -> VtResult<()> {
        if name == COL_DATETIME || name == COL_SYMBOL {
            return Err(VtError::alpha(format!(
                "column '{name}' is part of the panel index and cannot be replaced. Use another column name."
            )));
        }
        if !series.parent().same_as(&self.parent) {
            return Err(VtError::alpha(
                "Series come from different DataFrames. Assign only Series built from this `df`.",
            ));
        }
        let column = Column::from(series.polars().clone().with_name(name.into()));
        self.frame
            .with_column(column)
            .map_err(|e| VtError::internal(format!("cannot set column '{name}': {e}")))?;
        Ok(())
    }

    /// Column names in frame order.
    pub fn columns(&self) -> Vec<String> {
        self.frame
            .get_column_names()
            .iter()
            .map(|n| n.to_string())
            .collect()
    }

    /// `(column, dtype)` pairs in frame order.
    pub fn dtypes(&self) -> VtResult<Vec<(String, DType)>> {
        self.columns()
            .into_iter()
            .map(|name| self.column(&name).map(|s| (name, s.dtype())))
            .collect()
    }

    /// `(rows, columns)`.
    pub fn shape(&self) -> (usize, usize) {
        (self.frame.height(), self.frame.width())
    }

    /// Sorted list of symbols.
    pub fn symbols(&self) -> &[String] {
        &self.parent.index.symbols
    }

    /// The symbol of every row, in panel order.
    pub fn symbol_column(&self) -> Vec<String> {
        self.row_symbols.as_ref().clone()
    }

    /// Bar interval label, for example `"60m"`.
    pub fn interval(&self) -> &str {
        &self.interval
    }

    /// Number of rows.
    pub fn n_rows(&self) -> usize {
        self.frame.height()
    }

    /// First datetime (UTC ns), `None` for an empty frame.
    pub fn start(&self) -> Option<DateTimeNs> {
        self.parent.index.dt_values.first().copied()
    }

    /// Last datetime (UTC ns).
    pub fn end(&self) -> Option<DateTimeNs> {
        self.parent.index.dt_values.last().copied()
    }

    /// Distinct datetimes, sorted.
    pub fn datetimes(&self) -> &[DateTimeNs] {
        &self.parent.index.dt_values
    }

    /// The instruments table, if one was attached.
    pub fn instruments(&self) -> Option<&PlFrame> {
        self.instruments.as_ref()
    }

    /// Attaches the instruments table (Spec 03, section 2). The `symbol` column is required.
    pub fn with_instruments(mut self, instruments: PlFrame) -> VtResult<DataFrame> {
        if instruments.column(COL_SYMBOL).is_err() {
            return Err(VtError::data(
                "the instruments table has no 'symbol' column. Add a 'symbol' column.",
            ));
        }
        self.instruments = Some(instruments);
        Ok(self)
    }

    /// The first `n` rows as a Polars frame. Not available while an alpha is being evaluated.
    pub fn head(&self, n: usize) -> VtResult<PlFrame> {
        require_not_in_alpha("df.head()")?;
        Ok(self.frame.head(Some(n)))
    }

    /// The last `n` rows as a Polars frame. Not available while an alpha is being evaluated.
    pub fn tail(&self, n: usize) -> VtResult<PlFrame> {
        require_not_in_alpha("df.tail()")?;
        Ok(self.frame.tail(Some(n)))
    }

    /// The underlying Polars frame. Not available while an alpha is being evaluated.
    pub fn to_polars(&self) -> VtResult<PlFrame> {
        require_not_in_alpha("df.to_polars()")?;
        Ok(self.frame.clone())
    }

    /// The underlying Polars frame without the guard check, for the engine and the data layer.
    pub fn polars(&self) -> &PlFrame {
        &self.frame
    }

    /// A new `DataFrame` restricted to `start <= datetime <= end` (either bound may be `None`).
    /// Not available while an alpha is being evaluated.
    pub fn slice_time(
        &self,
        start: Option<DateTimeNs>,
        end: Option<DateTimeNs>,
    ) -> VtResult<DataFrame> {
        require_not_in_alpha("df.slice_time()")?;
        self.restrict_time(start, end)
    }

    /// A new `DataFrame` with the last `n` datetimes (all symbols). Used by the checker and the
    /// paper trading buffer.
    pub fn last_n_bars(&self, n: usize) -> VtResult<DataFrame> {
        if n == 0 {
            return Err(VtError::config(
                "last_n_bars needs n >= 1, got 0. Pass the number of bars to keep.",
            ));
        }
        let times = self.datetimes();
        let first = times.len().saturating_sub(n);
        self.restrict_time(times.get(first).copied(), None)
    }

    /// Time restriction without the guard check, for the engine (which removes data after `end`
    /// before the alpha is evaluated).
    pub fn restrict_time(
        &self,
        start: Option<DateTimeNs>,
        end: Option<DateTimeNs>,
    ) -> VtResult<DataFrame> {
        let keep: Vec<bool> = self
            .parent
            .index
            .times
            .iter()
            .map(|t| start.is_none_or(|s| *t >= s) && end.is_none_or(|e| *t <= e))
            .collect();
        if keep.iter().all(|k| *k) {
            return Ok(self.shallow_copy());
        }
        if !keep.iter().any(|k| *k) {
            return Err(VtError::data(
                "the time range contains no bars. Widen start/end or check the data range.",
            ));
        }
        let mask = BooleanChunked::from_slice("keep".into(), &keep);
        let filtered = self
            .frame
            .filter(&mask)
            .map_err(|e| VtError::internal(format!("cannot filter the panel by time: {e}")))?;
        let mut out = DataFrame::new(filtered, Some(&self.interval))?;
        out.instruments = self.instruments.clone();
        Ok(out)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::causality::AlphaEvalGuard;
    use crate::series::testkit::*;
    use polars::prelude::{NamedFrom, Series as PlSeries};
    use vt_core::error::ErrorKind;

    #[test]
    fn properties_of_a_two_symbol_panel() {
        let df = two_symbol_panel();
        assert_eq!(df.shape(), (6, 7));
        assert_eq!(df.symbols(), ["A", "B"]);
        assert_eq!(df.interval(), "60m");
        assert_eq!((df.start(), df.end()), (Some(H), Some(3 * H)));
        assert_eq!(df.columns()[..2], ["datetime", "symbol"]);
        let dtypes = df.dtypes().unwrap();
        assert_eq!(dtypes[0], ("datetime".to_owned(), DType::Datetime));
        assert_eq!(dtypes[1], ("symbol".to_owned(), DType::String));
        assert_eq!(dtypes[5], ("close".to_owned(), DType::Float64));
    }

    #[test]
    fn interval_is_inferred_when_not_given() {
        let df = two_symbol_panel();
        let again = DataFrame::new(df.polars().clone(), None).unwrap();
        assert_eq!(again.interval(), "60m");
        assert!(DataFrame::new(df.polars().clone(), Some("7x")).is_err());
    }

    #[test]
    fn raw_aliases_return_the_price_columns() {
        let df = two_symbol_panel();
        for (alias, real) in [
            ("raw_close", "close"),
            ("raw_open", "open"),
            ("raw_high", "high"),
            ("raw_low", "low"),
        ] {
            assert_eq!(
                floats(&df.column(alias).unwrap()),
                floats(&df.column(real).unwrap())
            );
        }
    }

    #[test]
    fn missing_column_lists_the_available_ones() {
        let err = two_symbol_panel().column("nope").unwrap_err();
        assert_eq!(err.kind, ErrorKind::Data);
        assert!(err.message.contains("'nope'") && err.message.contains("close"));
    }

    #[test]
    fn assignment_adds_and_replaces_on_this_frame_only() {
        let mut df = two_symbol_panel();
        let copy = df.shallow_copy();
        let doubled = df.column("close").unwrap().mul(2.0).unwrap();
        df.set_column("x", &doubled).unwrap();
        assert_eq!(floats(&df.column("x").unwrap())[1], Some(4.0));
        assert!(
            copy.column("x").is_err(),
            "a shallow copy must not see the new column"
        );
        let tripled = df.column("close").unwrap().mul(3.0).unwrap();
        df.set_column("x", &tripled).unwrap();
        assert_eq!(floats(&df.column("x").unwrap())[1], Some(6.0));
        assert_eq!(df.shape().1, 8);
    }

    #[test]
    fn assignment_rules() {
        let mut df = two_symbol_panel();
        let other = two_symbol_panel();
        let foreign = other.column("close").unwrap();
        assert_eq!(
            df.set_column("x", &foreign).unwrap_err().kind,
            ErrorKind::Alpha
        );
        let own = df.column("close").unwrap();
        assert_eq!(
            df.set_column("symbol", &own).unwrap_err().kind,
            ErrorKind::Alpha
        );
        assert_eq!(
            df.set_column("datetime", &own).unwrap_err().kind,
            ErrorKind::Alpha
        );
    }

    #[test]
    fn copies_have_distinct_identities() {
        let df = two_symbol_panel();
        let copy = df.shallow_copy();
        assert!(!df.parent().same_as(copy.parent()));
        let a = df.column("close").unwrap();
        let b = copy.column("close").unwrap();
        assert_eq!(a.add(&b).unwrap_err().kind, ErrorKind::Alpha);
    }

    #[test]
    fn slice_time_is_inclusive_on_both_ends() {
        let df = two_symbol_panel();
        let part = df.slice_time(Some(2 * H), Some(2 * H)).unwrap();
        assert_eq!(part.shape().0, 2);
        assert_eq!(part.symbols(), ["A", "B"]);
        let tail = df.slice_time(Some(2 * H), None).unwrap();
        assert_eq!(tail.shape().0, 4);
        let all = df.slice_time(None, None).unwrap();
        assert_eq!(all.shape().0, 6);
        assert_eq!(
            df.slice_time(Some(10 * H), None).unwrap_err().kind,
            ErrorKind::Data
        );
    }

    #[test]
    fn last_n_bars_keeps_the_last_datetimes_for_every_symbol() {
        let df = two_symbol_panel();
        let last2 = df.last_n_bars(2).unwrap();
        assert_eq!(last2.shape().0, 4);
        assert_eq!(last2.start(), Some(2 * H));
        assert_eq!(df.last_n_bars(100).unwrap().shape().0, 6);
        assert_eq!(df.last_n_bars(0).unwrap_err().kind, ErrorKind::Config);
    }

    #[test]
    fn last_n_bars_with_unbalanced_symbols() {
        let df = panel(&[("A", 1, 1.0), ("A", 2, 2.0), ("A", 3, 3.0), ("B", 3, 30.0)]);
        let last = df.last_n_bars(1).unwrap();
        assert_eq!(last.shape().0, 2);
        assert_eq!(last.symbols(), ["A", "B"]);
    }

    #[test]
    fn inspection_is_banned_during_alpha_evaluation() {
        let df = two_symbol_panel();
        assert!(df.head(2).is_ok() && df.tail(2).is_ok() && df.to_polars().is_ok());
        let _eval = AlphaEvalGuard::enter();
        for result in [
            df.head(2).map(|_| ()),
            df.tail(2).map(|_| ()),
            df.to_polars().map(|_| ()),
            df.slice_time(None, None).map(|_| ()),
        ] {
            assert_eq!(result.unwrap_err().kind, ErrorKind::BannedMethod);
        }
        assert!(df.last_n_bars(2).is_ok());
        assert_eq!(df.shape(), (6, 7));
    }

    #[test]
    fn invalid_panels_are_rejected_at_construction() {
        let df = two_symbol_panel();
        let bad = df.polars().clone().drop("volume").unwrap();
        assert_eq!(DataFrame::new(bad, None).unwrap_err().kind, ErrorKind::Data);
    }

    #[test]
    fn instruments_need_a_symbol_column() {
        let df = two_symbol_panel();
        let good =
            PlFrame::new(2, vec![PlSeries::new("symbol".into(), ["A", "B"]).into()]).unwrap();
        assert!(df
            .clone()
            .with_instruments(good)
            .unwrap()
            .instruments()
            .is_some());
        let bad = PlFrame::new(2, vec![PlSeries::new("sector".into(), ["x", "y"]).into()]).unwrap();
        assert!(df.with_instruments(bad).is_err());
    }

    #[test]
    fn extra_numeric_columns_pass_through() {
        let df = two_symbol_panel();
        let mut frame = df.polars().clone();
        frame
            .with_column(Column::from(PlSeries::new(
                "trades".into(),
                [1i64, 2, 3, 4, 5, 6],
            )))
            .unwrap();
        let df = DataFrame::new(frame, None).unwrap();
        let trades = df.column("trades").unwrap();
        assert_eq!(trades.dtype(), DType::Int64);
        assert_eq!(floats(&trades)[5], Some(6.0));
    }

    #[test]
    fn normalize_sorts_and_casts() {
        let df = two_symbol_panel();
        let reversed = df.polars().reverse();
        let fixed = DataFrame::normalize(&reversed, Some("1h")).unwrap();
        assert_eq!(floats(&fixed.column("close").unwrap())[0], Some(1.0));
    }
}
