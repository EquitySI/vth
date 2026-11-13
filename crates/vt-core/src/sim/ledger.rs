//! The backtest: panel and weights in, [`BacktestResult`] out (Spec 10, sections 4.1 and 4.2).
//!
//! `run_backtest` extracts the panel and the weights into flat rows once, groups them by bar time
//! and repeats [`Simulator::step`] over the times from `start` to `end`. It evaluates no alpha: the
//! caller supplies one raw weight per panel row. Alpha evaluation, the prefix pre-check and the
//! full weight pipeline are layered on top by later tasks.

use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;

use polars::prelude::DataFrame;

use crate::error::{VtError, VtResult};
use crate::metrics::{BarStat, Metrics, MetricsInput, TradeStat};
use crate::panel::{datetime_values, f64_values, infer_interval, symbol_values, validate_panel};
use crate::profile::MarketProfile;
use crate::progress::CancelToken;
use crate::risk::config::RiskConfig;
use crate::rules::{Instruments, SymbolRules};
use crate::schema::{COL_CLOSE, COL_HIGH, COL_LOW, COL_OPEN, COL_VOLUME};
use crate::sim::config::BacktestConfig;
use crate::sim::fills::Bar;
use crate::sim::result::{BacktestResult, Diagnostics, PositionRow, TradeRow};
use crate::sim::step::{PassThrough, Simulator, StepInput};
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
    /// Risk settings. Only `max_gross_leverage` is applied for now; see
    /// [`unapplied_risk_controls`].
    pub risk: &'a RiskConfig,
    /// Per-symbol size overrides.
    pub instruments: &'a Instruments,
}

/// One panel row after extraction.
struct Row {
    time: DateTimeNs,
    symbol: String,
    bar: Bar,
    weight: f64,
}

/// Risk controls that are set but not enforced yet. The weight pipeline, stops and breakers are
/// added by the risk lane; until then a run that asks for them is refused instead of ignoring
/// them.
pub fn unapplied_risk_controls(risk: &RiskConfig) -> Vec<&'static str> {
    let flags = [
        ("position_mode", risk.position_mode.is_some()),
        ("max_asset_weight", risk.max_asset_weight.is_some()),
        ("max_sector_weight", risk.max_sector_weight.is_some()),
        ("stop_loss_pct", risk.stop_loss_pct.is_some()),
        ("take_profit_pct", risk.take_profit_pct.is_some()),
        ("trailing_stop_pct", risk.trailing_stop_pct.is_some()),
        ("atr_stop_mult", risk.atr_stop_mult.is_some()),
        ("max_holding_bars", risk.max_holding_bars.is_some()),
        ("max_portfolio_dd_pct", risk.max_portfolio_dd_pct.is_some()),
        ("daily_loss_limit_pct", risk.daily_loss_limit_pct.is_some()),
    ];
    flags
        .into_iter()
        .filter_map(|(name, set)| set.then_some(name))
        .collect()
}

fn read_rows(input: &BacktestInput<'_>) -> VtResult<Vec<Row>> {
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
    let mut rows = Vec::with_capacity(times.len());
    for (i, (time, symbol)) in times.iter().zip(&symbols).enumerate() {
        let number = |column: &[Option<f64>]| column.get(i).copied().flatten();
        let fields = (
            *time,
            symbol.clone(),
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
        rows.push(Row {
            time,
            symbol,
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
    Ok(rows)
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
    input.risk.validate(input.profile, true)?;
    let unapplied = unapplied_risk_controls(input.risk);
    if !unapplied.is_empty() {
        return Err(VtError::config(format!(
            "risk controls {} are not enforced by this engine version. Remove them from the \
             risk config, or apply them to the weights before the backtest.",
            unapplied.join(", ")
        )));
    }
    validate_panel(input.panel)?;
    let rows = read_rows(input)?;

    let all_times: Vec<DateTimeNs> = rows.iter().map(|r| r.time).collect();
    let all_symbols: Vec<String> = rows.iter().map(|r| r.symbol.clone()).collect();
    let interval = infer_interval(&all_times, &all_symbols);
    let symbol_count = all_symbols.iter().collect::<BTreeSet<_>>().len();

    let start = input.config.start.unwrap_or(DateTimeNs::MIN);
    let end = input.config.end.unwrap_or(DateTimeNs::MAX);
    let mut window: Vec<Row> = rows
        .into_iter()
        .filter(|r| r.time >= start && r.time <= end)
        .collect();
    window.sort_by_key(|r| r.time);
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
    let mut simulator = Simulator::new(
        profile,
        input.config,
        max_leverage,
        rules,
        Box::new(PassThrough),
    )?;

    let groups: Vec<&[Row]> = window.chunk_by(|a, b| a.time == b.time).collect();
    let mut equity = Vec::with_capacity(groups.len());
    let mut trades: Vec<TradeRow> = Vec::new();
    let mut rejections = Vec::new();
    let mut positions: Vec<PositionRow> = Vec::new();
    let last_index = groups.len().saturating_sub(1);
    for (index, group) in groups.iter().enumerate() {
        if index % CANCEL_EVERY == 0 {
            if let Some(token) = cancel {
                token.check()?;
            }
        }
        let Some(first) = group.first() else {
            continue;
        };
        let bars: BTreeMap<String, Bar> = group.iter().map(|r| (r.symbol.clone(), r.bar)).collect();
        let weights: BTreeMap<String, f64> =
            group.iter().map(|r| (r.symbol.clone(), r.weight)).collect();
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
        events: Vec::new(),
        config: input.config.clone(),
        risk: input.risk.clone(),
        profile: input.profile.clone(),
    })
}
