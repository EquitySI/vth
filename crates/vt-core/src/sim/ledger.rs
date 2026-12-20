//! The backtest: panel and weights in, [`BacktestResult`] out (Spec 10, sections 4.1 and 4.2).
//!
//! `run_backtest` extracts the panel and the weights into flat rows once, groups them by bar time
//! and repeats [`Simulator::step`] over the times from `start` to `end`. It evaluates no alpha: the
//! caller supplies one raw weight per panel row. The risk engine ([`RiskEngine`]) turns the raw
//! weights into allowed ones and runs the stops and breakers; alpha evaluation and the prefix
//! pre-check are layered on top by the caller.

use std::collections::BTreeMap;
use std::sync::Arc;

use polars::prelude::{DataFrame, DataType, Series};

use crate::error::{VtError, VtResult};
use crate::metrics::{BarStat, Metrics, MetricsInput, TradeStat};
use crate::panel::{datetime_values, infer_interval, validate_panel};
use crate::profile::MarketProfile;
use crate::progress::CancelToken;
use crate::risk::config::RiskConfig;
use crate::risk::engine::RiskEngine;
use crate::rules::{Instruments, SymbolRules};
use crate::schema::{COL_CLOSE, COL_HIGH, COL_LOW, COL_OPEN, COL_SYMBOL, COL_VOLUME};
use crate::sim::config::BacktestConfig;
use crate::sim::fills::Bar;
use crate::sim::result::{BacktestResult, Diagnostics, PositionRow, TradeRow, ENGINE_VERSION};
use crate::sim::step::{PassThrough, Simulator, StepInput, StepRows};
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

/// One panel row. `symbol` indexes the symbol list that [`read_rows`] returns beside the rows.
pub(crate) struct Row {
    pub(crate) time: DateTimeNs,
    pub(crate) symbol: usize,
    pub(crate) bar: Bar,
    pub(crate) weight: f64,
}

/// The distinct symbols, borrowed from the panel's symbol column, and the rows in panel order.
/// The panel is validated, so it is sorted by `(symbol, datetime)`: each symbol is one run of
/// rows, and the symbol list is sorted and without repeats.
pub(crate) fn read_rows<'p>(
    frame: &'p DataFrame,
    weights: &[Option<f64>],
) -> VtResult<(Vec<&'p str>, Vec<Row>)> {
    let times = datetime_values(frame)?;
    let symbols = frame
        .column(COL_SYMBOL)
        .map_err(|e| VtError::data(format!("column 'symbol' cannot be read: {e}.")))?
        .as_materialized_series()
        .str()
        .map_err(|_| VtError::data("column 'symbol' must be String. Cast it to text."))?;
    let [open, high, low, close, volume] =
        [COL_OPEN, COL_HIGH, COL_LOW, COL_CLOSE, COL_VOLUME].map(|name| float_column(frame, name));
    let (open, high, low, close, volume) = (open?, high?, low?, close?, volume?);
    let [open, high, low, close, volume] =
        [&open, &high, &low, &close, &volume].map(|column| column.f64().map(|c| c.iter()));
    let (mut open, mut high, mut low, mut close, mut volume) = (
        open.map_err(read_error)?,
        high.map_err(read_error)?,
        low.map_err(read_error)?,
        close.map_err(read_error)?,
        volume.map_err(read_error)?,
    );
    if weights.len() != times.len() {
        return Err(VtError::data(format!(
            "got {} weights for a panel of {} rows. Pass one weight per row, in panel order.",
            weights.len(),
            times.len()
        )));
    }
    let mut names: Vec<&'p str> = Vec::new();
    let mut rows = Vec::with_capacity(times.len());
    for (i, (time, symbol)) in times.iter().zip(symbols.iter()).enumerate() {
        let fields = (
            *time,
            symbol,
            open.next().flatten(),
            high.next().flatten(),
            low.next().flatten(),
            close.next().flatten(),
            volume.next().flatten(),
        );
        let (Some(time), Some(symbol), Some(o), Some(h), Some(l), Some(c), Some(v)) = fields else {
            return Err(VtError::data(format!(
                "null in a required column at row {i}. Run validate_panel first."
            )));
        };
        let weight = match weights.get(i).copied().flatten() {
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
        if names.last() != Some(&symbol) {
            names.push(symbol);
        }
        rows.push(Row {
            time,
            symbol: names.len() - 1,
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

/// A numeric column cast to `Float64`, the values `panel::f64_values` reads.
fn float_column(frame: &DataFrame, name: &str) -> VtResult<Series> {
    frame
        .column(name)
        .map_err(|e| VtError::data(format!("column '{name}' cannot be read: {e}.")))?
        .as_materialized_series()
        .cast(&DataType::Float64)
        .map_err(|e| VtError::data(format!("column '{name}' cannot be cast to Float64: {e}.")))
}

fn read_error(e: polars::error::PolarsError) -> VtError {
    VtError::data(format!("a price column cannot be read: {e}."))
}

/// The bar interval label of the rows given (a run passes the rows of its window), as
/// [`infer_interval`] gives it for a panel.
///
/// `infer_interval` counts the positive gaps between neighbouring rows of one symbol. The
/// sequence `0, g1, 0, g2, ...` of one symbol has exactly the gaps `g1, g2, ...` (each step back
/// to 0 is negative), so it is passed in place of the panel and its symbol strings.
pub(crate) fn interval<'a>(rows: impl IntoIterator<Item = &'a Row>) -> String {
    let mut times = Vec::new();
    let mut previous: Option<&Row> = None;
    for row in rows {
        if let Some(a) = previous {
            if a.symbol == row.symbol && row.time > a.time {
                times.push(0);
                times.push(row.time - a.time);
            }
        }
        previous = Some(row);
    }
    let symbols = vec![String::new(); times.len()];
    infer_interval(&times, &symbols)
}

/// Sets `map` to the `(symbol, value)` items of one bar time. `ids` holds the symbols of the
/// previous call: when they are the same, only the values are overwritten. Either way the map
/// equals what collecting the items gives.
pub(crate) fn refill_group<V>(
    map: &mut BTreeMap<String, V>,
    ids: &[usize],
    names: &[&str],
    group: &[&Row],
    value: impl Fn(&Row) -> V,
) {
    let same = ids.len() == group.len() && ids.iter().zip(group).all(|(id, r)| *id == r.symbol);
    if same {
        for (slot, row) in map.values_mut().zip(group) {
            *slot = value(row);
        }
    } else {
        map.clear();
        for row in group {
            if let Some(name) = names.get(row.symbol) {
                map.insert((*name).to_owned(), value(row));
            }
        }
    }
}

pub(crate) fn count_by<'a>(codes: impl Iterator<Item = &'a str>) -> BTreeMap<String, u64> {
    let mut counts: BTreeMap<&str, u64> = BTreeMap::new();
    for code in codes {
        *counts.entry(code).or_insert(0) += 1;
    }
    counts
        .into_iter()
        .map(|(code, n)| (code.to_owned(), n))
        .collect()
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
    let (names, rows) = read_rows(input.panel, input.weights)?;

    let start = input.config.start.unwrap_or(DateTimeNs::MIN);
    let end = input.config.end.unwrap_or(DateTimeNs::MAX);
    // By time, rows of one time in panel order: a stable sort by time. Sorting `(time, row)`
    // pairs gives that order without moving the rows. The pairs are unique, so any sort gives
    // the same order; the stable sort merges the per-symbol runs, which are already sorted.
    let mut order: Vec<(DateTimeNs, usize)> = rows
        .iter()
        .enumerate()
        .filter(|(_, r)| r.time >= start && r.time <= end)
        .map(|(i, r)| (r.time, i))
        .collect();
    order.sort();
    let window: Vec<&Row> = order.iter().filter_map(|(_, i)| rows.get(*i)).collect();
    if window.is_empty() {
        return Err(VtError::data(
            "no bars between start and end. Check the start and end of the backtest config \
             against the data range.",
        ));
    }

    // What the diagnostics say about the data is about the window: a symbol that exists only
    // after `end` is not one of the run (appending bars after `end` changes no output).
    let mut seen = vec![false; names.len()];
    for row in &window {
        if let Some(flag) = seen.get_mut(row.symbol) {
            *flag = true;
        }
    }
    let symbol_count = seen.iter().filter(|s| **s).count();
    let interval = interval(rows.iter().filter(|r| r.time >= start && r.time <= end));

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
    .with_risk(engine)
    .record_weights();

    let groups: Vec<&[&Row]> = window.chunk_by(|a, b| a.time == b.time).collect();
    let mut equity = Vec::with_capacity(groups.len());
    let mut trades: Vec<TradeRow> = Vec::new();
    // Most runs record about one rejection and one position row per panel row or fewer.
    let mut rejections = Vec::with_capacity(window.len());
    let mut positions: Vec<PositionRow> = Vec::with_capacity(window.len());
    let mut events: Vec<serde_json::Value> = Vec::new();
    let last_index = groups.len().saturating_sub(1);
    // Refilled for every bar time; their keys are reused while the set of symbols stays the same.
    let mut bars: BTreeMap<String, Bar> = BTreeMap::new();
    let mut weights: BTreeMap<String, f64> = BTreeMap::new();
    let mut ids: Vec<usize> = Vec::new();
    for (index, group) in groups.iter().enumerate() {
        if index % CANCEL_EVERY == 0 {
            if let Some(token) = cancel {
                token.check()?;
            }
        }
        let Some(first) = group.first() else {
            continue;
        };
        refill_group(&mut bars, &ids, &names, group, |r| r.bar);
        refill_group(&mut weights, &ids, &names, group, |r| r.weight);
        ids.clear();
        ids.extend(group.iter().map(|r| r.symbol));
        let row = simulator.step_into(
            &StepInput {
                time: first.time,
                bars: &bars,
                raw_weights: &weights,
                last: index == last_index,
            },
            StepRows {
                trades: &mut trades,
                rejections: &mut rejections,
                positions: &mut positions,
            },
        );
        equity.push(row);
        events.extend(simulator.take_risk_events());
    }

    let bar_stats: Vec<BarStat> = equity.iter().map(BarStat::from).collect();
    let trade_stats: Vec<TradeStat> = trades.iter().map(TradeStat::from).collect();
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
        weights: simulator.take_weights(),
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

#[cfg(test)]
mod tests {
    use super::*;

    const HOUR: i64 = 3_600_000_000_000;

    fn row(symbol: usize, hour: i64, value: f64) -> Row {
        Row {
            time: hour * HOUR,
            symbol,
            bar: Bar {
                open: value,
                high: value,
                low: value,
                close: value,
                volume: 1.0,
            },
            weight: value / 10.0,
        }
    }

    #[test]
    fn interval_is_what_infer_interval_gives_for_the_panel() {
        let names = ["A", "B", "C"];
        let panels: Vec<Vec<(usize, i64)>> = vec![
            vec![],
            vec![(0, 1)],
            vec![(0, 1), (0, 2), (0, 3), (1, 1), (1, 2)],
            // Two gaps of 2 h and two of 1 h: the tie goes to the smaller gap.
            vec![(0, 1), (0, 3), (0, 5), (1, 2), (1, 3), (1, 4), (2, 10)],
            // A symbol listed after the last bar of the one before it.
            vec![(0, 1), (0, 25), (1, 49), (1, 73), (2, 74)],
            vec![(0, 0), (0, 168), (0, 336), (1, 1), (1, 169)],
            vec![(0, 0), (0, 4), (1, 0), (1, 4), (1, 8), (2, 0), (2, 1)],
        ];
        for panel in panels {
            let rows: Vec<Row> = panel.iter().map(|(s, h)| row(*s, *h, 1.0)).collect();
            let times: Vec<DateTimeNs> = rows.iter().map(|r| r.time).collect();
            let symbols: Vec<String> = rows.iter().map(|r| names[r.symbol].to_owned()).collect();
            assert_eq!(
                interval(&rows),
                infer_interval(&times, &symbols),
                "{panel:?}"
            );
        }
    }

    #[test]
    fn refill_group_gives_the_map_collect_would_build() {
        let names = ["A", "AB", "B", "C"];
        let groups: [&[usize]; 7] = [
            &[0, 1, 2],
            &[0, 1, 2],
            &[0, 2],
            &[],
            &[3],
            &[0, 1, 2, 3],
            &[0, 1, 2, 3],
        ];
        let mut map = BTreeMap::new();
        let mut ids: Vec<usize> = Vec::new();
        for (n, group) in groups.iter().enumerate() {
            let rows: Vec<Row> = group
                .iter()
                .map(|s| row(*s, 1, (n * 10 + s) as f64))
                .collect();
            let refs: Vec<&Row> = rows.iter().collect();
            refill_group(&mut map, &ids, &names, &refs, |r| r.weight);
            ids = group.to_vec();
            let want: BTreeMap<String, f64> = rows
                .iter()
                .map(|r| (names[r.symbol].to_owned(), r.weight))
                .collect();
            assert_eq!(map, want, "group {n}");
        }
    }

    #[test]
    fn count_by_counts_each_code_once_per_row() {
        let counts = count_by(["NO_CASH", "BELOW_TOLERANCE", "NO_CASH"].into_iter());
        let want: BTreeMap<String, u64> =
            [("BELOW_TOLERANCE".to_owned(), 1), ("NO_CASH".to_owned(), 2)]
                .into_iter()
                .collect();
        assert_eq!(counts, want);
        assert!(count_by(std::iter::empty()).is_empty());
    }
}
