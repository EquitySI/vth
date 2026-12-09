//! The book loop (Spec 10, section 13.3; Spec 09, section 12.3).
//!
//! Every leg runs on its own days: it fills, settles, marks and runs its own breakers at each of
//! its own closes. The book decides only on the common open days, after every leg has marked that
//! day: each alpha leg runs its pipeline, each hedge leg sizes its target, the book check scales
//! the alpha legs when the legs together break a book limit, and each leg reconciles against its
//! own account. Nothing here reads a file or a clock.

use std::collections::BTreeMap;
use std::sync::Arc;

use serde_json::{json, Value};

use crate::book::check::{prepare, CommonDay, Prepared};
use crate::book::config::{BookConfig, HedgeRule, LegInput};
use crate::book::data::LegData;
use crate::book::hedge::{hedge_target_qty, realized_ratio, RatioStats};
use crate::book::result::{BookResult, LegResult};
use crate::error::{VtError, VtResult};
use crate::metrics::{BarStat, Metrics, MetricsInput, TradeStat};
use crate::panel::format_ns;
use crate::profile::{AtExpiry, ProfileKind};
use crate::progress::CancelToken;
use crate::risk::book::{book_scale, BookBreaker};
use crate::risk::engine::RiskEngine;
use crate::risk::weights::Allowed;
use crate::rules::SymbolRules;
use crate::schema::COL_DATETIME;
use crate::sim::fills::Bar;
use crate::sim::ledger::{count_by, interval};
use crate::sim::result::{
    BacktestResult, Diagnostics, EquityRow, PositionRow, TradeRow, ENGINE_VERSION,
};
use crate::sim::step::{PassThrough, Simulator, StepInput};
use crate::types::{DateTimeNs, Rejection, RuleCode};

/// Common days between two cancellation checks.
const CANCEL_EVERY: usize = 64;
/// Nanoseconds in a day, for the length of the run.
const DAY_NS: i64 = 86_400_000_000_000;
/// Days in a year, for the measured number of common open days per year.
const YEAR_DAYS: f64 = 365.25;

/// A leg under way: its simulator and everything it has produced so far.
struct LegRun {
    id: String,
    kind: ProfileKind,
    hedge: Option<HedgeRule>,
    rules: SymbolRules,
    /// `contract_multiplier` of a `future` leg, `1.0` otherwise: its prices are read in value.
    multiplier: f64,
    /// A held position opens again on the new contract (`at_expiry: roll`).
    reopen: bool,
    sim: Simulator,
    next_day: usize,
    contracts: BTreeMap<String, String>,
    bars: BTreeMap<String, Bar>,
    equity: Vec<EquityRow>,
    trades: Vec<TradeRow>,
    rejections: Vec<Rejection>,
    positions: Vec<PositionRow>,
    events: Vec<Value>,
    ratio: Option<RatioStats>,
}

/// The size a hedge leg wants on a decision day.
#[derive(Clone, Copy)]
struct HedgeSize {
    qty: f64,
    /// The value of one contract at the day's close (`price * multiplier`).
    value: f64,
    /// The exposure being hedged.
    exposure: f64,
    flat: bool,
}

impl LegRun {
    fn new(book: &BookConfig, input: &LegInput<'_>) -> VtResult<LegRun> {
        let config = book.leg_settings(input.weight);
        config.validate()?;
        let profile = Arc::new(input.profile.clone());
        let max_leverage = profile.max_leverage.min(input.risk.max_gross_leverage);
        let rules = SymbolRules::new(&profile, input.instruments)?;
        let engine = RiskEngine::new(
            input.risk.clone(),
            &profile,
            config.initial_cash,
            input.sectors.clone(),
        );
        let multiplier = match profile.kind {
            ProfileKind::Future => profile.contract_multiplier.unwrap_or(1.0),
            _ => 1.0,
        };
        let reopen = profile.at_expiry == Some(AtExpiry::Roll);
        let kind = profile.kind;
        let sim = Simulator::new(
            profile,
            &config,
            max_leverage,
            rules.clone(),
            Box::new(PassThrough),
        )?
        .with_risk(engine);
        Ok(LegRun {
            id: input.id.clone(),
            kind,
            ratio: input.hedge.as_ref().map(|h| RatioStats::new(h.ratio)),
            hedge: input.hedge.clone(),
            rules,
            multiplier,
            reopen,
            sim,
            next_day: 0,
            contracts: BTreeMap::new(),
            bars: BTreeMap::new(),
            equity: Vec::new(),
            trades: Vec::new(),
            rejections: Vec::new(),
            positions: Vec::new(),
            events: Vec::new(),
        })
    }

    /// The bar of a row in the units the account reads: a `future` price is a contract's value.
    fn scaled(&self, bar: Bar) -> Bar {
        let m = self.multiplier;
        Bar {
            open: bar.open * m,
            high: bar.high * m,
            low: bar.low * m,
            close: bar.close * m,
            volume: bar.volume,
        }
    }

    /// Runs the leg's day `index`: the roll, the fills, the stops, the mark and the breakers.
    fn advance_day(&mut self, data: &LegData<'_>, index: usize) {
        self.next_day = index + 1;
        let Some(day) = data.days.get(index) else {
            return;
        };
        self.bars.clear();
        let mut rolls: Vec<(String, String, String, Bar)> = Vec::new();
        for position in day.rows.clone() {
            let Some(&at) = data.window.get(position) else {
                continue;
            };
            let (Some(row), Some(contract)) = (data.rows.get(at), data.contracts.get(at)) else {
                continue;
            };
            let Some(name) = data.names.get(row.symbol) else {
                continue;
            };
            let bar = self.scaled(row.bar);
            self.bars.insert((*name).to_owned(), bar);
            let Some(contract) = contract else {
                continue;
            };
            let previous = self
                .contracts
                .insert((*name).to_owned(), (*contract).to_owned());
            if let Some(previous) = previous.filter(|p| p != contract) {
                rolls.push(((*name).to_owned(), previous, (*contract).to_owned(), bar));
            }
        }
        self.sim.begin_day(day.date);
        for (symbol, from, to, bar) in rolls {
            self.sim.roll_position(
                day.time,
                &symbol,
                &bar,
                self.reopen,
                (&from, &to),
                &mut self.trades,
                &mut self.rejections,
            );
        }
        let none = BTreeMap::new();
        let row = self.sim.advance(
            &StepInput {
                time: day.time,
                bars: &self.bars,
                raw_weights: &none,
                last: false,
            },
            &mut self.trades,
            &mut self.rejections,
        );
        self.equity.push(row);
        self.events.extend(self.sim.take_risk_events());
        if index + 1 == data.days.len() {
            self.sim.drop_pending();
        }
    }

    /// The raw weights of the leg's alpha on day `index`, for the symbols that have a bar.
    fn raw_weights(&self, data: &LegData<'_>, index: usize) -> BTreeMap<String, f64> {
        let mut raw = BTreeMap::new();
        let Some(day) = data.days.get(index) else {
            return raw;
        };
        for position in day.rows.clone() {
            let row = data.window.get(position).and_then(|at| data.rows.get(*at));
            if let Some((row, name)) = row.and_then(|r| Some((r, data.names.get(r.symbol)?))) {
                raw.insert((*name).to_owned(), row.weight);
            }
        }
        raw
    }

    /// The signed exposure, in the book currency, of weights that are fractions of the leg's
    /// equity.
    fn exposure(&self, allowed: &BTreeMap<String, Allowed>, equity: f64) -> (f64, f64) {
        let net: f64 = allowed.values().map(|(w, _)| w * equity).sum();
        let gross: f64 = allowed.values().map(|(w, _)| w.abs() * equity).sum();
        (net, gross)
    }

    fn size_hedge(&self, rule: &HedgeRule, exposure: f64, flat: bool) -> HedgeSize {
        let value = self.bars.get(&rule.symbol).map_or(0.0, |bar| bar.close);
        let lot = self.rules.get(&rule.symbol).lot_size;
        let qty = if flat {
            0.0
        } else {
            hedge_target_qty(exposure, rule.ratio, value, lot)
        };
        HedgeSize {
            qty,
            value,
            exposure,
            flat,
        }
    }

    fn order_alpha(
        &mut self,
        time: DateTimeNs,
        raw: &BTreeMap<String, f64>,
        allowed: &BTreeMap<String, Allowed>,
    ) {
        let input = StepInput {
            time,
            bars: &self.bars,
            raw_weights: raw,
            last: false,
        };
        self.sim
            .order_allowed(&input, allowed, &mut self.rejections, &mut self.positions);
    }

    fn order_hedge(&mut self, time: DateTimeNs, size: HedgeSize, scaled: bool) {
        let Some(rule) = self.hedge.clone() else {
            return;
        };
        let code = if size.flat {
            RuleCode::Halted
        } else if scaled && size.qty != 0.0 {
            RuleCode::BookScale
        } else {
            RuleCode::None
        };
        let none = BTreeMap::new();
        let input = StepInput {
            time,
            bars: &self.bars,
            raw_weights: &none,
            last: false,
        };
        self.sim.order_target_qty(
            &input,
            &rule.symbol,
            size.qty,
            code,
            &mut self.rejections,
            &mut self.positions,
        );
        if let (false, Some(ratio), Some(stats)) = (
            size.flat,
            realized_ratio(size.qty, size.value, size.exposure),
            self.ratio.as_mut(),
        ) {
            stats.add(ratio);
        }
    }

    /// The leg's own result, built as [`run_backtest`](crate::sim::ledger::run_backtest) builds
    /// one. The prices of a `future` leg go back to points.
    fn finish(self, book: &BookConfig, input: &LegInput<'_>, data: &LegData<'_>) -> LegResult {
        let config = book.leg_settings(input.weight);
        let m = self.multiplier;
        let mut trades = self.trades;
        let mut positions = self.positions;
        if m != 1.0 {
            for trade in &mut trades {
                trade.fill.price /= m;
            }
            for row in &mut positions {
                row.price /= m;
            }
        }
        let bar_stats: Vec<BarStat> = self.equity.iter().map(BarStat::from).collect();
        let trade_stats: Vec<TradeStat> = trades.iter().map(TradeStat::from).collect();
        let metrics_input = MetricsInput::new(
            config.initial_cash,
            config.risk_free_rate,
            input.profile.trading_days_per_year,
            &input.profile.timezone,
            &bar_stats,
            &trade_stats,
            self.sim.ledger().fees_paid(),
        );
        let diagnostics = Diagnostics {
            checked: false,
            check_bars: 0,
            rule_counts: count_by(positions.iter().map(|p| p.rule.as_str())),
            rejection_counts: count_by(self.rejections.iter().map(|r| r.code.as_str())),
            bars: self.equity.len(),
            symbols: data.names.len(),
            interval: interval(&data.rows),
            fill_at: config.fill_at,
            too_short: metrics_input.too_short(),
        };
        let days = self.equity.len();
        let fills = trades.len();
        let result = BacktestResult {
            equity: self.equity,
            trades,
            positions: config.record_positions.then_some(positions),
            rejections: self.rejections,
            metrics: Metrics::compute(&metrics_input),
            diagnostics,
            events: self.events,
            config,
            risk: input.risk.clone(),
            profile: input.profile.clone(),
            alpha_name: input.alpha_name.map(str::to_owned),
            params: input
                .params
                .cloned()
                .unwrap_or_else(|| Value::Object(serde_json::Map::new())),
            data_fingerprint: input.data_fingerprint.map(str::to_owned),
            engine_version: ENGINE_VERSION.to_owned(),
        };
        LegResult {
            id: self.id,
            kind: self.kind,
            weight: input.weight,
            dataset: input.dataset.map(str::to_owned),
            hedge: self.hedge,
            hedge_ratio: self.ratio,
            days,
            fills,
            result,
        }
    }
}

/// Runs a book: checks it, then steps its legs over the common open days.
///
/// Returns `ConfigError` with every problem of [`check_book`](crate::book::check::check_book) when
/// the book cannot run, and `CancelledError` when `cancel` fires.
pub fn run_book(
    book: &BookConfig,
    legs: &[LegInput<'_>],
    cancel: Option<&CancelToken>,
) -> VtResult<BookResult> {
    let Prepared { legs: data, common } =
        prepare(book, legs).map_err(|problems| VtError::config_problems("book", problems))?;
    let mut runs = legs
        .iter()
        .map(|leg| LegRun::new(book, leg))
        .collect::<VtResult<Vec<LegRun>>>()?;
    let mut breaker = BookBreaker::new(book.initial_cash);
    let mut rows: Vec<EquityRow> = Vec::with_capacity(common.len());
    let mut events: Vec<Value> = Vec::new();
    let mut peak = book.initial_cash;
    for (n, day) in common.iter().enumerate() {
        if n % CANCEL_EVERY == 0 {
            if let Some(token) = cancel {
                token.check()?;
            }
        }
        for ((run, read), until) in runs.iter_mut().zip(&data).zip(&day.day_of_leg) {
            while run.next_day <= *until {
                let next = run.next_day;
                run.advance_day(read, next);
            }
        }
        let row = book_row(&runs, day.time, &mut peak);
        if let Some(trigger) = breaker.on_row(&book.risk, row.equity) {
            for run in &mut runs {
                run.sim.halt();
            }
            events.push(json!({
                "type": "BREAKER",
                "breaker": "book_max_drawdown_pct",
                (COL_DATETIME): format_ns(day.time),
                "equity": row.equity,
                "value": trigger.value,
                "limit": trigger.limit,
                "effect": "halted",
            }));
        }
        rows.push(row);
        let last = data
            .iter()
            .zip(&day.day_of_leg)
            .any(|(read, d)| d + 1 >= read.days.len());
        if !last {
            decide(book, &mut runs, &data, day, &mut events);
        }
    }
    for (run, read) in runs.iter_mut().zip(&data) {
        while run.next_day < read.days.len() {
            let next = run.next_day;
            run.advance_day(read, next);
        }
    }
    let results: Vec<LegResult> = runs
        .into_iter()
        .zip(legs.iter().zip(&data))
        .map(|(run, (input, read))| run.finish(book, input, read))
        .collect();
    Ok(BookResult::new(book, &common, rows, results, events))
}

/// The book's row on a common open day: the sum of its legs at their marks of that day.
fn book_row(runs: &[LegRun], time: DateTimeNs, peak: &mut f64) -> EquityRow {
    let mut cash = 0.0;
    let mut positions_value = 0.0;
    let mut equity = 0.0;
    let mut gross = 0.0;
    let mut net = 0.0;
    for run in runs {
        if let Some(row) = run.equity.last() {
            cash += row.cash;
            positions_value += row.positions_value;
            equity += row.equity;
        }
        let prices = run.sim.last_closes();
        gross += run.sim.ledger().gross(prices);
        net += run.sim.ledger().net(prices);
    }
    *peak = peak.max(equity);
    let share = |x: f64| if equity > 0.0 { x / equity } else { 0.0 };
    EquityRow {
        datetime: time,
        cash,
        positions_value,
        equity,
        drawdown: if *peak > 0.0 {
            equity / *peak - 1.0
        } else {
            0.0
        },
        gross_exposure: share(gross),
        net_exposure: share(net),
    }
}

/// One decision of the book on a common open day (Spec 09, section 12.3).
fn decide(
    book: &BookConfig,
    runs: &mut [LegRun],
    data: &[LegData<'_>],
    day: &CommonDay,
    events: &mut Vec<Value>,
) {
    let count = runs.len();
    let times: Vec<DateTimeNs> = data
        .iter()
        .zip(&day.day_of_leg)
        .map(|(read, d)| read.days.get(*d).map_or(day.time, |x| x.time))
        .collect();
    let equities: Vec<f64> = runs.iter().map(|run| run.sim.equity_now()).collect();
    let book_equity: f64 = equities.iter().sum();

    // 1. Each alpha leg runs its own pipeline on its own raw weights.
    let mut raws: Vec<BTreeMap<String, f64>> = vec![BTreeMap::new(); count];
    let mut allowed: Vec<BTreeMap<String, Allowed>> = vec![BTreeMap::new(); count];
    for i in 0..count {
        let (Some(run), Some(read), Some(d)) =
            (runs.get_mut(i), data.get(i), day.day_of_leg.get(i))
        else {
            continue;
        };
        if run.hedge.is_none() {
            let raw = run.raw_weights(read, *d);
            let chosen = run.sim.allowed_weights(&raw);
            if let (Some(slot), Some(slot_raw)) = (allowed.get_mut(i), raws.get_mut(i)) {
                *slot = chosen;
                *slot_raw = raw;
            }
        }
    }

    // 2. Each hedge leg sizes its target from the targets of the leg it hedges.
    let sizes =
        |runs: &[LegRun], allowed: &[BTreeMap<String, Allowed>]| -> Vec<Option<HedgeSize>> {
            runs.iter()
                .map(|run| {
                    let rule = run.hedge.as_ref()?;
                    let base = runs.iter().position(|other| other.id == rule.leg)?;
                    let weights = allowed.get(base)?;
                    let (exposure, _) = runs.get(base)?.exposure(weights, *equities.get(base)?);
                    Some(run.size_hedge(rule, exposure, run.sim.flat_by_breaker()))
                })
                .collect()
        };
    let mut hedges = sizes(runs, &allowed);

    // 3. The book check: one pass, never a loop, never scaling up.
    let measure = |runs: &[LegRun],
                   allowed: &[BTreeMap<String, Allowed>],
                   hedges: &[Option<HedgeSize>]|
     -> (f64, f64) {
        let mut gross = 0.0;
        let mut net = 0.0;
        for (i, run) in runs.iter().enumerate() {
            match (
                hedges.get(i).copied().flatten(),
                allowed.get(i),
                equities.get(i),
            ) {
                (Some(size), _, _) => {
                    gross += (size.qty * size.value).abs();
                    net += size.qty * size.value;
                }
                (None, Some(weights), Some(equity)) => {
                    let (n, g) = run.exposure(weights, *equity);
                    gross += g;
                    net += n;
                }
                _ => {}
            }
        }
        (gross, net)
    };
    let (gross, net) = measure(runs, &allowed, &hedges);
    let factor = book_scale(&book.risk, gross, net, book_equity);
    let scaled = factor < 1.0;
    if scaled {
        for weights in &mut allowed {
            for (weight, rule) in weights.values_mut() {
                if *weight != 0.0 {
                    *weight *= factor;
                    *rule = RuleCode::BookScale;
                }
            }
        }
        hedges = sizes(runs, &allowed);
        let (gross_after, net_after) = measure(runs, &allowed, &hedges);
        let share = |x: f64| {
            if book_equity > 0.0 {
                x / book_equity
            } else {
                0.0
            }
        };
        events.push(json!({
            "type": "BOOK_SCALE",
            (COL_DATETIME): format_ns(day.time),
            "factor": factor,
            "gross": share(gross),
            "net": share(net),
            "gross_after": share(gross_after),
            "net_after": share(net_after),
        }));
    }

    // 4. Each leg reconciles against its own account at its own bar.
    for i in 0..count {
        let (Some(run), Some(time)) = (runs.get_mut(i), times.get(i)) else {
            continue;
        };
        match hedges.get(i).copied().flatten() {
            Some(size) => run.order_hedge(*time, size, scaled),
            None => {
                let (Some(raw), Some(weights)) = (raws.get(i), allowed.get(i)) else {
                    continue;
                };
                run.order_alpha(*time, raw, weights);
            }
        }
    }
}

/// The measured number of common open days per year: the days of the run scaled to 365.25 days.
pub(crate) fn days_per_year(common: &[CommonDay]) -> u32 {
    let (Some(first), Some(last)) = (common.first(), common.last()) else {
        return 1;
    };
    let span = (last.time - first.time) as f64 / DAY_NS as f64 + 1.0;
    let per_year = (common.len() as f64 * YEAR_DAYS / span).round();
    if per_year >= 1.0 && per_year <= f64::from(u32::MAX) {
        per_year as u32
    } else {
        1
    }
}

/// The book metrics of Spec 05 on the book rows.
pub(crate) fn book_metrics(
    book: &BookConfig,
    rows: &[EquityRow],
    legs: &[LegResult],
    per_year: u32,
) -> Metrics {
    let bar_stats: Vec<BarStat> = rows.iter().map(BarStat::from).collect();
    let mut trades: Vec<(DateTimeNs, usize, TradeStat)> = Vec::new();
    for (leg, result) in legs.iter().enumerate() {
        for trade in &result.result.trades {
            trades.push((trade.fill.timestamp, leg, TradeStat::from(trade)));
        }
    }
    trades.sort_by_key(|(time, leg, _)| (*time, *leg));
    let trade_stats: Vec<TradeStat> = trades.into_iter().map(|(_, _, stat)| stat).collect();
    let fees: f64 = legs
        .iter()
        .flat_map(|l| l.result.trades.iter())
        .map(|t| t.fill.fee)
        .sum();
    let input = MetricsInput::new(
        book.initial_cash,
        book.settings.risk_free_rate,
        per_year,
        "UTC",
        &bar_stats,
        &trade_stats,
        fees,
    );
    Metrics::compute(&input)
}
