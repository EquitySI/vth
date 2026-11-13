//! The data a backtest returns (Spec 10, section 6): tables, metrics, diagnostics, events and the
//! configuration that produced them.
//!
//! `summary()` and the assumptions text are in `summary.rs`. Parquet export and the Python-facing
//! table objects belong to `vt-io` and `vt-py`.

use std::collections::BTreeMap;

use serde_json::{json, Map, Value};

use crate::metrics::Metrics;
use crate::panel::format_ns;
use crate::profile::MarketProfile;
use crate::risk::config::RiskConfig;
use crate::schema::{COL_DATETIME, COL_SYMBOL};
use crate::sim::config::BacktestConfig;
use crate::types::{DateTimeNs, Fill, FillAt, Rejection, RuleCode};

/// One row of the equity table: the account after the close of one bar.
#[derive(Debug, Clone, PartialEq)]
pub struct EquityRow {
    /// Bar time (UTC ns).
    pub datetime: DateTimeNs,
    /// Cash balance.
    pub cash: f64,
    /// Signed market value of all positions.
    pub positions_value: f64,
    /// `cash + positions_value`.
    pub equity: f64,
    /// `equity / running_peak - 1`, zero or negative. The peak starts at the initial cash.
    pub drawdown: f64,
    /// Gross exposure as a fraction of equity.
    pub gross_exposure: f64,
    /// Net exposure as a fraction of equity.
    pub net_exposure: f64,
}

/// One fill with the realized PnL it produced.
#[derive(Debug, Clone, PartialEq)]
pub struct TradeRow {
    /// The fill.
    pub fill: Fill,
    /// Realized PnL net of the fee; `None` for a fill that only opened or added.
    pub pnl: Option<f64>,
}

/// One row of the positions frame (Spec 03, section 4).
#[derive(Debug, Clone, PartialEq)]
pub struct PositionRow {
    /// Decision time: the end of the bar the decision was computed on.
    pub datetime: DateTimeNs,
    /// Instrument symbol.
    pub symbol: String,
    /// The weight the alpha returned.
    pub raw_weight: f64,
    /// The weight after the weight pipeline.
    pub target_weight: f64,
    /// Raw close used for sizing.
    pub price: f64,
    /// Time of the bar `price` comes from (`<= datetime`).
    pub price_time: DateTimeNs,
    /// Last pipeline step that changed the weight.
    pub rule: RuleCode,
}

/// Facts about the run that are not metrics.
#[derive(Debug, Clone, PartialEq)]
pub struct Diagnostics {
    /// The prefix pre-check ran and passed. Set by the caller that ran it.
    pub checked: bool,
    /// Bars sampled by the pre-check.
    pub check_bars: u32,
    /// Decisions per `RuleCode` name (rows of the positions frame).
    pub rule_counts: BTreeMap<String, u64>,
    /// Rejections per `RejectCode` name.
    pub rejection_counts: BTreeMap<String, u64>,
    /// Number of bar times simulated.
    pub bars: usize,
    /// Number of symbols in the simulated panel.
    pub symbols: usize,
    /// Bar interval label.
    pub interval: String,
    /// Fill moment used.
    pub fill_at: FillAt,
    /// Fewer daily returns than ratio metrics need.
    pub too_short: bool,
}

/// The result of one backtest.
#[derive(Debug, Clone, PartialEq)]
pub struct BacktestResult {
    /// One row per bar time.
    pub equity: Vec<EquityRow>,
    /// One row per fill.
    pub trades: Vec<TradeRow>,
    /// The positions frame, when `record_positions` is on.
    pub positions: Option<Vec<PositionRow>>,
    /// Every reduced or dropped trade.
    pub rejections: Vec<Rejection>,
    /// Section 5 metrics.
    pub metrics: Metrics,
    /// Run facts.
    pub diagnostics: Diagnostics,
    /// Stops and breaker triggers (none until the loop integrates them).
    pub events: Vec<Value>,
    /// Settings used.
    pub config: BacktestConfig,
    /// Risk settings used.
    pub risk: RiskConfig,
    /// Market profile used.
    pub profile: MarketProfile,
}

/// A finite number as JSON, `null` otherwise (JSON has no NaN or infinity).
pub fn number(x: f64) -> Value {
    serde_json::Number::from_f64(x).map_or(Value::Null, Value::Number)
}

fn column<T>(rows: &[T], f: impl Fn(&T) -> Value) -> Value {
    Value::Array(rows.iter().map(f).collect())
}

/// Named columns in table order (a JSON object would sort its keys).
pub type Columns = Vec<(&'static str, Value)>;

/// Columns as a JSON object.
pub fn table(columns: Columns) -> Value {
    let mut map = Map::new();
    for (name, values) in columns {
        map.insert(name.to_owned(), values);
    }
    Value::Object(map)
}

impl BacktestResult {
    /// Equity columns in table order; datetimes are ISO UTC strings.
    pub fn equity_columns(&self) -> Columns {
        let rows = &self.equity;
        vec![
            (COL_DATETIME, column(rows, |r| json!(format_ns(r.datetime)))),
            ("cash", column(rows, |r| number(r.cash))),
            (
                "positions_value",
                column(rows, |r| number(r.positions_value)),
            ),
            ("equity", column(rows, |r| number(r.equity))),
            ("drawdown", column(rows, |r| number(r.drawdown))),
            ("gross_exposure", column(rows, |r| number(r.gross_exposure))),
            ("net_exposure", column(rows, |r| number(r.net_exposure))),
        ]
    }

    /// Trades columns in table order.
    pub fn trades_columns(&self) -> Columns {
        let rows = &self.trades;
        vec![
            (
                COL_DATETIME,
                column(rows, |r| json!(format_ns(r.fill.timestamp))),
            ),
            (COL_SYMBOL, column(rows, |r| json!(r.fill.symbol))),
            ("side", column(rows, |r| json!(r.fill.side.as_str()))),
            ("qty", column(rows, |r| number(r.fill.qty))),
            ("price", column(rows, |r| number(r.fill.price))),
            ("value", column(rows, |r| number(r.fill.value()))),
            ("fee", column(rows, |r| number(r.fill.fee))),
            ("pnl", column(rows, |r| r.pnl.map_or(Value::Null, number))),
            ("reason", column(rows, |r| json!(r.fill.reason.as_str()))),
            ("fill_id", column(rows, |r| json!(r.fill.fill_id))),
            ("client_id", column(rows, |r| json!(r.fill.client_id))),
        ]
    }

    /// Positions-frame columns in table order, or `None` when it was not recorded.
    pub fn positions_columns(&self) -> Option<Columns> {
        let rows = self.positions.as_ref()?;
        Some(vec![
            (COL_DATETIME, column(rows, |r| json!(format_ns(r.datetime)))),
            (COL_SYMBOL, column(rows, |r| json!(r.symbol))),
            ("raw_weight", column(rows, |r| number(r.raw_weight))),
            ("target_weight", column(rows, |r| number(r.target_weight))),
            ("price", column(rows, |r| number(r.price))),
            (
                "price_time",
                column(rows, |r| json!(format_ns(r.price_time))),
            ),
            ("rule", column(rows, |r| json!(r.rule.as_str()))),
        ])
    }

    /// Rejection columns in table order.
    pub fn rejections_columns(&self) -> Columns {
        let rows = &self.rejections;
        vec![
            (COL_DATETIME, column(rows, |r| json!(format_ns(r.datetime)))),
            (COL_SYMBOL, column(rows, |r| json!(r.symbol))),
            ("wanted_qty", column(rows, |r| number(r.wanted_qty))),
            ("allowed_qty", column(rows, |r| number(r.allowed_qty))),
            ("code", column(rows, |r| json!(r.code.as_str()))),
        ]
    }

    /// Equity table as a JSON object of columns; datetimes are ISO UTC strings.
    pub fn equity_table(&self) -> Value {
        table(self.equity_columns())
    }

    /// Trades table as a JSON object of columns.
    pub fn trades_table(&self) -> Value {
        table(self.trades_columns())
    }

    /// Positions frame as a JSON object of columns, or `null` when it was not recorded.
    pub fn positions_table(&self) -> Value {
        self.positions_columns().map_or(Value::Null, table)
    }

    /// Rejections as a JSON object of columns.
    pub fn rejections_table(&self) -> Value {
        table(self.rejections_columns())
    }

    /// Diagnostics as a JSON object.
    pub fn diagnostics_dict(&self) -> Value {
        let d = &self.diagnostics;
        json!({
            "checked": d.checked,
            "check_bars": d.check_bars,
            "rule_counts": d.rule_counts,
            "rejection_counts": d.rejection_counts,
            "bars": d.bars,
            "symbols": d.symbols,
            "interval": d.interval,
            "fill_at": d.fill_at.as_str(),
            "too_short": d.too_short,
        })
    }

    /// The whole result as a JSON-safe dictionary (used by `--json`).
    pub fn to_dict(&self) -> Value {
        json!({
            "metrics": self.metrics.to_dict(),
            "diagnostics": self.diagnostics_dict(),
            "assumptions": self.assumptions(),
            "events": self.events,
            "equity": self.equity_table(),
            "trades": self.trades_table(),
            "positions": self.positions_table(),
            "rejections": self.rejections_table(),
            "config": serde_json::to_value(&self.config).unwrap_or(Value::Null),
            "risk": self.risk.to_dict(),
            "profile": self.profile.to_dict(),
        })
    }
}
