//! The run weights frame (Spec 03, section 4.1): the weight each held symbol has in the account
//! after a bar's fills, one row per bar and held symbol, the last bar included.
//!
//! The rows come from the account snapshot at the closes that make the bar's equity row, so the
//! account's own valuation (a `future` price is the value of one contract) is the only one used.
//! A [`Simulator`] records them only after [`Simulator::record_weights`]: the backtest loop turns
//! it on; paper trading and the legs of a book do not.

use polars::prelude::DataFrame;
use serde_json::json;

use crate::account::{Account, Prices};
use crate::error::VtResult;
use crate::panel::format_ns;
use crate::schema::{COL_DATETIME, COL_SYMBOL};
use crate::sim::kinds::KindAccount;
use crate::sim::result::{
    column, f64_column, frame, number, str_column, time_column, BacktestResult, Columns, EquityRow,
};
use crate::sim::step::Simulator;
use crate::types::DateTimeNs;

/// One row of the run weights frame.
#[derive(Debug, Clone, PartialEq)]
pub struct WeightRow {
    /// Bar time: the end of the bar whose fills and close the row reflects.
    pub datetime: DateTimeNs,
    /// A symbol held after the bar's fills.
    pub symbol: String,
    /// Signed held quantity; negative is short.
    pub quantity: f64,
    /// Signed `quantity * price` at the bar's close, as the account values it.
    pub market_value: f64,
    /// `market_value / equity` of the bar's equity row; `0.0` when that equity is not positive.
    pub weight: f64,
}

/// The rows recorded so far, or `None` while recording is off.
#[derive(Debug, Default)]
pub(crate) struct WeightLog {
    rows: Option<Vec<WeightRow>>,
}

impl WeightLog {
    /// Adds a row per position of `account` valued at `prices`, the closes that made `equity`.
    pub(crate) fn record(&mut self, account: &KindAccount, prices: &Prices, equity: &EquityRow) {
        let Some(rows) = self.rows.as_mut() else {
            return;
        };
        let share = |x: f64| {
            if equity.equity > 0.0 {
                x / equity.equity
            } else {
                0.0
            }
        };
        let snapshot = account.snapshot(prices, equity.datetime);
        rows.extend(snapshot.positions.into_iter().map(|p| WeightRow {
            datetime: equity.datetime,
            symbol: p.symbol,
            quantity: p.qty,
            market_value: p.market_value,
            weight: share(p.market_value),
        }));
    }
}

impl Simulator {
    /// Records the run weights of every following step, for [`Simulator::take_weights`].
    pub fn record_weights(mut self) -> Simulator {
        self.weights.rows = Some(Vec::new());
        self
    }

    /// The rows recorded so far, oldest bar first and by symbol within a bar; `None` when
    /// recording is off. Recording stops.
    pub fn take_weights(&mut self) -> Option<Vec<WeightRow>> {
        self.weights.rows.take()
    }
}

impl BacktestResult {
    /// Run weights columns in table order, or `None` when they were not recorded.
    pub fn weights_columns(&self) -> Option<Columns> {
        let rows = self.weights.as_ref()?;
        Some(vec![
            (COL_DATETIME, column(rows, |r| json!(format_ns(r.datetime)))),
            (COL_SYMBOL, column(rows, |r| json!(r.symbol))),
            ("quantity", column(rows, |r| number(r.quantity))),
            ("market_value", column(rows, |r| number(r.market_value))),
            ("weight", column(rows, |r| number(r.weight))),
        ])
    }

    /// Run weights frame: `datetime` is `Datetime(ns, UTC)`, `symbol` String, the rest
    /// `Float64`; `None` when they were not recorded.
    pub fn weights_frame(&self) -> VtResult<Option<DataFrame>> {
        let Some(rows) = self.weights.as_ref() else {
            return Ok(None);
        };
        frame(
            "weights",
            rows.len(),
            vec![
                time_column(COL_DATETIME, rows, |r| r.datetime)?,
                str_column(COL_SYMBOL, rows, |r| &r.symbol),
                f64_column("quantity", rows, |r| r.quantity),
                f64_column("market_value", rows, |r| r.market_value),
                f64_column("weight", rows, |r| r.weight),
            ],
        )
        .map(Some)
    }
}
