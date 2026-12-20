//! The data a backtest returns (Spec 10, section 6): tables, metrics, diagnostics, events and the
//! configuration that produced them.
//!
//! `summary()` and the assumptions text are in `summary.rs`. The tables are built here as Polars
//! frames in memory; writing them to Parquet files belongs to `vt-io`, the Python-facing objects to
//! `vt-py`.

use std::collections::BTreeMap;

use polars::prelude::{Column, DataFrame, NamedFrom, Series};
use serde_json::{json, Map, Value};

use crate::error::{VtError, VtResult};
use crate::metrics::Metrics;
use crate::panel::{datetime_series, format_ns};
use crate::profile::MarketProfile;
use crate::risk::config::RiskConfig;
use crate::schema::{COL_DATETIME, COL_SYMBOL};
use crate::sim::config::BacktestConfig;
use crate::sim::weights::WeightRow;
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
    /// The run weights frame (Spec 03, section 4.1), when the run recorded it.
    pub weights: Option<Vec<WeightRow>>,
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
    /// Name of the alpha that produced the weights; `None` when the caller did not say.
    pub alpha_name: Option<String>,
    /// The alpha parameters used, as a JSON object (empty when the caller did not say).
    pub params: Value,
    /// Fingerprint of the input data; `None` when the caller did not say.
    pub data_fingerprint: Option<String>,
    /// Version of the engine that ran the backtest ([`ENGINE_VERSION`]).
    pub engine_version: String,
}

/// The engine version a result records: the version of this crate, compiled in.
pub const ENGINE_VERSION: &str = env!("CARGO_PKG_VERSION");

/// The tables `to_parquet` writes, with the file each one goes to.
pub const PARQUET_TABLES: [(&str, &str); 3] = [
    ("equity", "equity.parquet"),
    ("trades", "trades.parquet"),
    ("positions", "positions.parquet"),
];

/// The JSON file `to_parquet` writes next to the tables.
pub const RESULT_JSON_FILE: &str = "result.json";

/// A finite number as JSON, `null` otherwise (JSON has no NaN or infinity).
pub fn number(x: f64) -> Value {
    serde_json::Number::from_f64(x).map_or(Value::Null, Value::Number)
}

fn frame_err(table: &str, e: impl std::fmt::Display) -> VtError {
    VtError::internal(format!("cannot build the {table} table: {e}."))
}

pub(crate) fn f64_column<T>(name: &str, rows: &[T], f: impl Fn(&T) -> f64) -> Column {
    Series::new(name.into(), rows.iter().map(f).collect::<Vec<f64>>()).into()
}

pub(crate) fn str_column<T>(name: &str, rows: &[T], f: impl Fn(&T) -> &str) -> Column {
    Series::new(name.into(), rows.iter().map(f).collect::<Vec<&str>>()).into()
}

pub(crate) fn time_column<T>(
    name: &str,
    rows: &[T],
    f: impl Fn(&T) -> DateTimeNs,
) -> VtResult<Column> {
    Ok(datetime_series(name, rows.iter().map(f).collect())?.into())
}

pub(crate) fn frame(table: &str, height: usize, columns: Vec<Column>) -> VtResult<DataFrame> {
    DataFrame::new(height, columns).map_err(|e| frame_err(table, e))
}

pub(crate) fn column<T>(rows: &[T], f: impl Fn(&T) -> Value) -> Value {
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

/// The equity columns of `rows` in table order; datetimes are ISO UTC strings.
pub fn equity_columns_of(rows: &[EquityRow]) -> Columns {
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

impl BacktestResult {
    /// Equity columns in table order; datetimes are ISO UTC strings.
    pub fn equity_columns(&self) -> Columns {
        equity_columns_of(&self.equity)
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

    /// Equity table as a frame: `datetime` is `Datetime(ns, UTC)`, the rest `Float64`.
    pub fn equity_frame(&self) -> VtResult<DataFrame> {
        let rows = &self.equity;
        frame(
            "equity",
            rows.len(),
            vec![
                time_column(COL_DATETIME, rows, |r| r.datetime)?,
                f64_column("cash", rows, |r| r.cash),
                f64_column("positions_value", rows, |r| r.positions_value),
                f64_column("equity", rows, |r| r.equity),
                f64_column("drawdown", rows, |r| r.drawdown),
                f64_column("gross_exposure", rows, |r| r.gross_exposure),
                f64_column("net_exposure", rows, |r| r.net_exposure),
            ],
        )
    }

    /// Trades table as a frame, columns as in [`Self::trades_columns`]; `pnl` is null for
    /// opening fills.
    pub fn trades_frame(&self) -> VtResult<DataFrame> {
        let rows = &self.trades;
        let pnl: Vec<Option<f64>> = rows.iter().map(|r| r.pnl).collect();
        frame(
            "trades",
            rows.len(),
            vec![
                time_column(COL_DATETIME, rows, |r| r.fill.timestamp)?,
                str_column(COL_SYMBOL, rows, |r| &r.fill.symbol),
                str_column("side", rows, |r| r.fill.side.as_str()),
                f64_column("qty", rows, |r| r.fill.qty),
                f64_column("price", rows, |r| r.fill.price),
                f64_column("value", rows, |r| r.fill.value()),
                f64_column("fee", rows, |r| r.fill.fee),
                Series::new("pnl".into(), pnl).into(),
                str_column("reason", rows, |r| r.fill.reason.as_str()),
                str_column("fill_id", rows, |r| &r.fill.fill_id),
                str_column("client_id", rows, |r| &r.fill.client_id),
            ],
        )
    }

    /// Positions frame, or `None` when it was not recorded.
    pub fn positions_frame(&self) -> VtResult<Option<DataFrame>> {
        let Some(rows) = self.positions.as_ref() else {
            return Ok(None);
        };
        frame(
            "positions",
            rows.len(),
            vec![
                time_column(COL_DATETIME, rows, |r| r.datetime)?,
                str_column(COL_SYMBOL, rows, |r| &r.symbol),
                f64_column("raw_weight", rows, |r| r.raw_weight),
                f64_column("target_weight", rows, |r| r.target_weight),
                f64_column("price", rows, |r| r.price),
                time_column("price_time", rows, |r| r.price_time)?,
                str_column("rule", rows, |r| r.rule.as_str()),
            ],
        )
        .map(Some)
    }

    /// The `result.json` that `to_parquet` writes: [`Self::to_dict`] without the three tables
    /// that go to Parquet files, plus `files`, the file of each table (`null` for a positions
    /// frame that was not recorded).
    pub fn result_json(&self) -> VtResult<String> {
        let mut dict = self.to_dict();
        let mut files = Map::new();
        if let Value::Object(map) = &mut dict {
            for (table, file) in PARQUET_TABLES {
                let present = !map.remove(table).is_some_and(|v| v.is_null());
                let name = if present { json!(file) } else { Value::Null };
                files.insert(table.to_owned(), name);
            }
            map.insert("files".to_owned(), Value::Object(files));
        }
        serde_json::to_string_pretty(&dict).map_err(|e| frame_err(RESULT_JSON_FILE, e))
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
            "alpha_name": self.alpha_name,
            "params": self.params,
            "data_fingerprint": self.data_fingerprint,
            "engine_version": self.engine_version,
        })
    }
}

#[cfg(test)]
mod tests {
    use polars::prelude::{DataType, TimeUnit, TimeZone};

    use super::*;
    use crate::metrics::MetricsInput;
    use crate::types::{OrderSide, ReasonCode};

    const T0: DateTimeNs = 1_700_000_000_000_000_000;

    fn result(positions: Option<Vec<PositionRow>>, trades: Vec<TradeRow>) -> BacktestResult {
        let metrics = MetricsInput::new(10_000.0, 0.0, 365, "UTC", &[], &[], 0.0);
        BacktestResult {
            equity: vec![EquityRow {
                datetime: T0,
                cash: 9_000.0,
                positions_value: 1_000.0,
                equity: 10_000.0,
                drawdown: 0.0,
                gross_exposure: 0.1,
                net_exposure: 0.1,
            }],
            trades,
            positions,
            weights: None,
            rejections: Vec::new(),
            metrics: Metrics::compute(&metrics),
            diagnostics: Diagnostics {
                checked: false,
                check_bars: 0,
                rule_counts: BTreeMap::new(),
                rejection_counts: BTreeMap::new(),
                bars: 1,
                symbols: 1,
                interval: "1h".to_owned(),
                fill_at: FillAt::NextOpen,
                too_short: true,
            },
            events: Vec::new(),
            config: BacktestConfig::default(),
            risk: RiskConfig::default(),
            profile: MarketProfile::from_dict(&json!({
                "market_id": "test", "currency": "USDT", "timezone": "UTC",
                "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
                "allow_short": false, "lot_size": 0.01, "taker_fee_bps": 10.0
            }))
            .unwrap(),
            alpha_name: Some("mom".to_owned()),
            params: json!({"lookback": 5}),
            data_fingerprint: Some("vt1:abc".to_owned()),
            engine_version: ENGINE_VERSION.to_owned(),
        }
    }

    fn trade(pnl: Option<f64>) -> TradeRow {
        TradeRow {
            fill: Fill {
                fill_id: "f1".to_owned(),
                client_id: "c1".to_owned(),
                symbol: "BTC".to_owned(),
                side: OrderSide::Buy,
                qty: 2.0,
                price: 50.0,
                fee: 0.1,
                timestamp: T0,
                reason: ReasonCode::Rebalance,
            },
            pnl,
        }
    }

    fn utc() -> DataType {
        DataType::Datetime(TimeUnit::Nanoseconds, Some(TimeZone::UTC))
    }

    fn dtypes(frame: &DataFrame) -> Vec<(String, DataType)> {
        frame
            .columns()
            .iter()
            .map(|c| (c.name().to_string(), c.dtype().clone()))
            .collect()
    }

    #[test]
    fn the_frames_have_the_table_columns_and_dtypes() {
        let r = result(Some(Vec::new()), vec![trade(None)]);
        let equity = r.equity_frame().unwrap();
        let names: Vec<&str> = r.equity_columns().iter().map(|(n, _)| *n).collect();
        assert_eq!(
            dtypes(&equity)
                .iter()
                .map(|(n, _)| n.as_str())
                .collect::<Vec<_>>(),
            names
        );
        assert_eq!(dtypes(&equity)[0].1, utc());
        assert!(dtypes(&equity)[1..]
            .iter()
            .all(|(_, t)| *t == DataType::Float64));
        let trades = r.trades_frame().unwrap();
        let types: Vec<DataType> = dtypes(&trades).into_iter().map(|(_, t)| t).collect();
        assert_eq!(
            types,
            vec![
                utc(),
                DataType::String,
                DataType::String,
                DataType::Float64,
                DataType::Float64,
                DataType::Float64,
                DataType::Float64,
                DataType::Float64,
                DataType::String,
                DataType::String,
                DataType::String,
            ]
        );
        assert_eq!(trades.height(), 1);
        assert_eq!(trades.column("pnl").unwrap().null_count(), 1);
        assert_eq!(
            trades.column("value").unwrap().f64().unwrap().get(0),
            Some(100.0)
        );
    }

    #[test]
    fn empty_tables_keep_their_columns_and_dtypes() {
        let r = result(Some(Vec::new()), Vec::new());
        let trades = r.trades_frame().unwrap();
        assert_eq!(trades.height(), 0);
        assert_eq!(trades.width(), r.trades_columns().len());
        assert_eq!(trades.column(COL_DATETIME).unwrap().dtype(), &utc());
        let positions = r.positions_frame().unwrap().unwrap();
        assert_eq!(positions.height(), 0);
        assert_eq!(positions.column("price_time").unwrap().dtype(), &utc());
        assert!(result(None, Vec::new())
            .positions_frame()
            .unwrap()
            .is_none());
    }

    #[test]
    fn to_dict_carries_the_run_identity() {
        let d = result(None, Vec::new()).to_dict();
        assert_eq!(d["alpha_name"], json!("mom"));
        assert_eq!(d["params"], json!({"lookback": 5}));
        assert_eq!(d["data_fingerprint"], json!("vt1:abc"));
        assert_eq!(d["engine_version"], json!(ENGINE_VERSION));
    }

    #[test]
    fn result_json_is_to_dict_without_the_parquet_tables() {
        let r = result(None, Vec::new());
        let parsed: Value = serde_json::from_str(&r.result_json().unwrap()).unwrap();
        let mut expected = r.to_dict();
        let map = expected.as_object_mut().unwrap();
        for (table, _) in PARQUET_TABLES {
            map.remove(table);
        }
        map.insert(
            "files".to_owned(),
            json!({"equity": "equity.parquet", "trades": "trades.parquet", "positions": null}),
        );
        assert_eq!(parsed, expected);
    }
}
