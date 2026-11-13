//! Running Polars expressions on a `Series`, once per symbol segment of its panel.
//!
//! This is the building block of every time-axis operation (`shift`, `rolling`, `ewm`,
//! cumulative methods, fills): the operation is a Polars expression and Polars evaluates it with
//! `.over(segment)`, so a window never crosses from one symbol into the next and no element loop
//! runs in this crate.

use polars::prelude::*;
use vt_core::error::{VtError, VtResult};

use crate::series::{DType, Series};

/// Name of the temporary segment-id column.
const SEG: &str = "__seg";
/// Name of the temporary value column.
const VAL: &str = "x";
/// Name of the temporary datetime-group column.
const GRP: &str = "__grp";
/// Name of the temporary extra key column.
const KEY: &str = "__key";

impl Series {
    /// Evaluates `build(x)` for the values `x` of every symbol segment (`.over(symbol)`) and
    /// returns an aligned `Series` with the same name. Any dtype goes in; floating-point results
    /// have `NaN` and infinity turned into null (the "finish" step of Spec 04).
    pub(crate) fn pl_over(&self, build: impl FnOnce(Expr) -> Expr) -> VtResult<Series> {
        let internal = |e: PolarsError| {
            VtError::internal(format!(
                "Polars expression failed: {e}. This is a bug in vt-frame; please report it."
            ))
        };
        let n = self.len();
        let groups: Int64Chunked = self
            .index()
            .segments()
            .enumerate()
            .flat_map(|(g, range)| std::iter::repeat_n(g as i64, range.len()))
            .collect_ca(SEG.into());
        let values = self.polars().clone().with_name(VAL.into());
        let frame = DataFrame::new(n, vec![values.into_column(), groups.into_column()])
            .map_err(internal)?;
        let expr = build(col(VAL)).over([col(SEG)]).map_err(internal)?;
        let out = frame
            .lazy()
            .select([expr.alias(self.name())])
            .collect()
            .map_err(internal)?;
        let column = out.columns().first().ok_or_else(|| {
            VtError::internal("Polars returned no column. This is a bug in vt-frame.")
        })?;
        let mut series = column.as_materialized_series().clone();
        if let Ok(floats) = series.f64() {
            let finite: Float64Chunked = floats.apply(|v| v.filter(|x| x.is_finite()));
            series = finite.into_series();
        }
        Series::from_polars(self.parent(), series.with_name(self.name().into()))
    }

    /// Like [`Series::pl_over`] for numeric input: booleans and integers are cast to `Float64`
    /// first, text and datetime Series raise `TypeError`.
    pub(crate) fn pl_over_f64(&self, build: impl FnOnce(Expr) -> Expr) -> VtResult<Series> {
        if matches!(self.dtype(), DType::String | DType::Datetime) {
            return Err(VtError::type_error(format!(
                "operation needs a numeric or boolean Series, got {} Series '{}'. Select a numeric column.",
                self.dtype(),
                self.name()
            )));
        }
        self.pl_over(|x| build(x.cast(DataType::Float64)))
    }

    /// Evaluates `build(x)` for the values of every datetime group (`.over(datetime)`), the
    /// building block of the cross-sectional operators. With `key`, every datetime group is split
    /// further by the values of that Series (for example a sector).
    pub(crate) fn pl_over_groups(
        &self,
        key: Option<&Series>,
        build: impl FnOnce(Expr) -> Expr,
    ) -> VtResult<Series> {
        let internal = |e: PolarsError| {
            VtError::internal(format!(
                "Polars expression failed: {e}. This is a bug in vt-frame; please report it."
            ))
        };
        if matches!(self.dtype(), DType::String | DType::Datetime) {
            return Err(VtError::type_error(format!(
                "operation needs a numeric or boolean Series, got {} Series '{}'. Select a numeric column.",
                self.dtype(),
                self.name()
            )));
        }
        let n = self.len();
        let mut ids = vec![0i64; n];
        for (g, rows) in self.index().groups().enumerate() {
            for row in rows {
                if let Some(slot) = ids.get_mut(*row) {
                    *slot = g as i64;
                }
            }
        }
        let groups: Int64Chunked = ids.into_iter().collect_ca(GRP.into());
        let values = self
            .polars()
            .cast(&DataType::Float64)
            .map_err(internal)?
            .with_name(VAL.into());
        let mut columns = vec![values.into_column(), groups.into_column()];
        let mut keys = vec![col(GRP)];
        if let Some(k) = key {
            columns.push(k.polars().clone().with_name(KEY.into()).into_column());
            keys.push(col(KEY));
        }
        let frame = DataFrame::new(n, columns).map_err(internal)?;
        let expr = build(col(VAL)).over(keys).map_err(internal)?;
        let expr = if key.is_some() {
            when(col(KEY).is_null())
                .then(lit(NULL).cast(DataType::Float64))
                .otherwise(expr)
        } else {
            expr
        };
        let out = frame
            .lazy()
            .select([expr.cast(DataType::Float64).alias(self.name())])
            .collect()
            .map_err(internal)?;
        let column = out.columns().first().ok_or_else(|| {
            VtError::internal("Polars returned no column. This is a bug in vt-frame.")
        })?;
        let series = column.as_materialized_series().clone();
        let finite: Float64Chunked = series
            .f64()
            .map_err(internal)?
            .apply(|v| v.filter(|x| x.is_finite()));
        Series::from_polars(
            self.parent(),
            finite.into_series().with_name(self.name().into()),
        )
    }
}
