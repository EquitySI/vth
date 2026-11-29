//! The backtest: panel and weights in, [`BacktestResult`] out (Spec 10, sections 4.1 and 4.2).
//!
//! `run_backtest` extracts the panel and the weights into flat rows once, groups them by bar time
//! and repeats [`Simulator::step`] over the times from `start` to `end`. It evaluates no alpha: the
//! caller supplies one raw weight per panel row. The risk engine ([`RiskEngine`]) turns the raw
//! weights into allowed ones and runs the stops and breakers; alpha evaluation and the prefix
//! pre-check are layered on top by the caller.

use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;

use polars::prelude::DataFrame;

use crate::error::{VtError, VtResult};
use crate::metrics::{BarStat, Metrics, MetricsInput, TradeStat};
use crate::panel::{datetime_values, f64_values, infer_interval, symbol_values, validate_panel};
use crate::profile::MarketProfile;
use crate::progress::CancelToken;
use crate::risk::config::RiskConfig;
use crate::risk::engine::RiskEngine;
use crate::rules::{Instruments, SymbolRules};
use crate::schema::{COL_CLOSE, COL_HIGH, COL_LOW, COL_OPEN, COL_VOLUME};
use crate::sim::config::BacktestConfig;
use crate::sim::fills::Bar;
use crate::sim::result::{BacktestResult, Diagnostics, PositionRow, TradeRow, ENGINE_VERSION};
use crate::sim::step::{refill, PassThrough, Simulator, StepInput};
use crate::types::DateTimeNs;

/// Bars between two cancellation checks.
const CANCEL_EVERY: usize = 256;

/// Everything a backtest reads.
pub struct BacktestInput<'a> {
    /// The panel, sorted by `(symbol, datetime)` (Spec 03, section 1).
    pub panel: &'a DataFrame,
    /// One raw weight per panel row, in row order. `None` and NaN count as `0.0`; an infinite
    /// value is an error (Spec 03, section 3).
    pub weights: &'a [Option<f64>],
    /// Venue rules.
    pub profile: &'a MarketProfile,
    /// Simulation settings.
    pub config: &'a BacktestConfig,
    /// Risk settings: the mandate, caps, stops and breakers of Spec 09.
    pub risk: &'a RiskConfig,
    /// Per-symbol size overrides.
    pub instruments: &'a Instruments,
    /// Sector of each symbol, for `max_sector_weight` (empty when the run has no sectors).
    pub sectors: &'a BTreeMap<String, String>,
}

/// The numbers of one panel row after extraction; its symbol is at the same index of the symbol
/// column that [`read_rows`] returns beside it.
struct RowData {
    time: DateTimeNs,
    bar: Bar,
    weight: f64,
}

/// One panel row, its symbol borrowed from the symbol column.
struct Row<'a> {
    time: DateTimeNs,
    symbol: &'a str,
    bar: Bar,
    weight: f64,
}

/// The symbol column and the rows, in panel order. The symbols are moved out of the frame's
/// column, not copied.
fn read_rows(input: &BacktestInput<'_>) -> VtResult<(Vec<String>, Vec<RowData>)> {
    let frame = input.panel;
    let times = datetime_values(frame)?;
    let symbols = symbol_values(frame)?;
    let [open, high, low, close, volume] =
        [COL_OPEN, COL_HIGH, COL_LOW, COL_CLOSE, COL_VOLUME].map(|name| f64_values(frame, name));
    let (open, high, low, close, volume) = (open?, high?, low?, close?, volume?);
    if input.weights.len() != times.len() {
        return Err(VtError::data(format!(
            "got {} weights for a panel of {} rows. Pass one weight per row, in panel order.",
            input.weights.len(),
            times.len()
        )));
    }
    let mut names = Vec::with_capacity(times.len());
    let mut rows = Vec::with_capacity(times.len());
    for (i, (time, symbol)) in times.iter().zip(symbols).enumerate() {
        let number = |column: &[Option<f64>]| column.get(i).copied().flatten();
        let fields = (
            *time,
            symbol,
            number(&open),
            number(&high),
            number(&low),
            number(&close),
            number(&volume),
        );
        let (Some(time), Some(symbol), Some(o), Some(h), Some(l), Some(c), Some(v)) = fields else {
            return Err(VtError::data(format!(
                "null in a required column at row {i}. Run validate_panel first."
            )));
        };
        let weight = match input.weights.get(i).copied().flatten() {
            Some(w) if w.is_infinite() => {
                return Err(VtError::alpha_output(format!(
                    "the alpha returned an infinite weight at row {i} (symbol {symbol}). \
                     Guard divisions so that the output is finite."
                ))
                .with_detail("row", i.to_string()));
            }
            Some(w) if w.is_finite() => w,
            _ => 0.0,
        };
        names.push(symbol);
        rows.push(RowData {
            time,
            bar: Bar {
                open: o,
                high: h,
                low: l,
                close: c,
                volume: v,
            },
            weight,
        });
    }
    Ok((names, rows))
}

fn count_by<'a>(codes: impl Iterator<Item = &'a str>) -> BTreeMap<String, u64> {
    let mut counts = BTreeMap::new();
    for code in codes {
        *counts.entry(code.to_owned()).or_insert(0) += 1;
    }
    counts
}

/// Runs one backtest.
///
/// Rows after `config.end` are ignored; the account trades from `config.start` (earlier rows are
/// not simulated). Returns `ConfigError` for invalid settings or risk controls that are not
/// enforced yet, `DataError` for an invalid panel or a weight count that does not match,
/// `AlphaOutputError` for an infinite weight and `CancelledError` when `cancel` fires.
pub fn run_backtest(
    input: &BacktestInput<'_>,
    cancel: Option<&CancelToken>,
) -> VtResult<BacktestResult> {
    input.config.validate()?;
    input
        .risk
        .validate(input.profile, !input.sectors.is_empty())?;
    validate_panel(input.panel)?;
    let (all_symbols, data) = read_rows(input)?;
    let rows: Vec<Row<'_>> = data
        .into_iter()
        .zip(&all_symbols)
        .map(|(d, symbol)| Row {
            time: d.time,
            symbol,
            bar: d.bar,
            weight: d.weight,
        })
        .collect();

    let all_times: Vec<DateTimeNs> = rows.iter().map(|r| r.time).collect();
    let interval = infer_interval(&all_times, &all_symbols);
    let symbol_count = all_symbols.iter().collect::<BTreeSet<_>>().len();

    let start = input.config.start.unwrap_or(DateTimeNs::MIN);
    let end = input.config.end.unwrap_or(DateTimeNs::MAX);
    // By time, rows of one time in panel order: a stable sort by time. Sorting `(time, row)`
    // pairs gives that order without moving the rows.
    let mut order: Vec<(DateTimeNs, usize)> = rows
        .iter()
        .enumerate()
        .filter(|(_, r)| r.time >= start && r.time <= end)
        .map(|(i, r)| (r.time, i))
        .collect();
    order.sort_unstable();
    let window: Vec<&Row<'_>> = order.iter().filter_map(|(_, i)| rows.get(*i)).collect();
    if window.is_empty() {
        return Err(VtError::data(
            "no bars between start and end. Check the start and end of the backtest config \
             against the data range.",
        ));
    }

    let profile = Arc::new(input.profile.clone());
    let max_leverage = input
        .profile
        .max_leverage
        .min(input.risk.max_gross_leverage);
    let rules = SymbolRules::new(input.profile, input.instruments)?;
    let engine = RiskEngine::new(
        input.risk.clone(),
        input.profile,
        input.config.initial_cash,
        input.sectors.clone(),
    );
    let mut simulator = Simulator::new(
        profile,
        input.config,
        max_leverage,
        rules,
        Box::new(PassThrough),
    )?
    .with_risk(engine);

    let groups: Vec<&[&Row<'_>]> = window.chunk_by(|a, b| a.time == b.time).collect();
    let mut equity = Vec::with_capacity(groups.len());
    let mut trades: Vec<TradeRow> = Vec::new();
    let mut rejections = Vec::new();
    let mut positions: Vec<PositionRow> = Vec::new();
    let mut events: Vec<serde_json::Value> = Vec::new();
    let last_index = groups.len().saturating_sub(1);
    // Refilled for every bar time; their keys are reused while the set of symbols stays the same.
    let mut bars: BTreeMap<String, Bar> = BTreeMap::new();
    let mut weights: BTreeMap<String, f64> = BTreeMap::new();
    for (index, group) in groups.iter().enumerate() {
        if index % CANCEL_EVERY == 0 {
            if let Some(token) = cancel {
                token.check()?;
            }
        }
        let Some(first) = group.first() else {
            continue;
        };
        refill(&mut bars, group.iter().map(|r| (r.symbol, r.bar)));
        refill(&mut weights, group.iter().map(|r| (r.symbol, r.weight)));
        let out = simulator.step(&StepInput {
            time: first.time,
            bars: &bars,
            raw_weights: &weights,
            last: index == last_index,
        });
        equity.push(out.equity);
        trades.extend(out.trades);
        rejections.extend(out.rejections);
        positions.extend(out.positions);
        events.extend(simulator.take_risk_events());
    }

    let bar_stats: Vec<BarStat> = equity
        .iter()
        .map(|r| BarStat {
            datetime: r.datetime,
            equity: r.equity,
            gross_exposure: r.gross_exposure,
            net_exposure: r.net_exposure,
        })
        .collect();
    let trade_stats: Vec<TradeStat> = trades
        .iter()
        .map(|t| TradeStat {
            value: t.fill.value(),
            pnl: t.pnl,
        })
        .collect();
    let metrics_input = MetricsInput::new(
        input.config.initial_cash,
        input.config.risk_free_rate,
        input.profile.trading_days_per_year,
        &input.profile.timezone,
        &bar_stats,
        &trade_stats,
        simulator.account().fees_paid(),
    );
    let diagnostics = Diagnostics {
        checked: false,
        check_bars: 0,
        rule_counts: count_by(positions.iter().map(|p| p.rule.as_str())),
        rejection_counts: count_by(rejections.iter().map(|r| r.code.as_str())),
        bars: groups.len(),
        symbols: symbol_count,
        interval,
        fill_at: input.config.fill_at,
        too_short: metrics_input.too_short(),
    };
    Ok(BacktestResult {
        equity,
        trades,
        positions: input.config.record_positions.then_some(positions),
        rejections,
        metrics: Metrics::compute(&metrics_input),
        diagnostics,
        events,
        config: input.config.clone(),
        risk: input.risk.clone(),
        profile: input.profile.clone(),
        alpha_name: None,
        params: serde_json::Value::Object(serde_json::Map::new()),
        data_fingerprint: None,
        engine_version: ENGINE_VERSION.to_owned(),
    })
}
