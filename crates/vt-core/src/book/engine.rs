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
            weights: None,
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

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;
    use crate::book::fixtures::{
        book, date, flat, frame, future, problems, run, spot, stock, TestLeg,
    };
    use crate::error::Problem;
    use crate::schema::COL_SYMBOL;
    use crate::types::RejectCode;

    const END: &str = "15:00:00";
    const EPS: f64 = 1e-6;

    fn at(day: u32) -> i64 {
        crate::panel::parse_iso_utc(&format!("{}T{END}Z", date(day))).unwrap()
    }

    fn codes(rows: &[Rejection]) -> Vec<(i64, String)> {
        rows.iter()
            .map(|r| (r.datetime, r.code.as_str().to_owned()))
            .collect()
    }

    /// Spec 10, section 13.4: bought shares cannot be sold before `settlement_days` have passed,
    /// and a sell is reduced to the settled quantity (`UNSETTLED`); the proceeds, after the fee
    /// and the sell tax, are cash all the same.
    #[test]
    fn a_stock_leg_cannot_sell_what_has_not_settled_and_pays_the_tax() {
        // 100 USD all days. Day 0 decides a buy of half the equity: 500 shares fill on day 1.
        // Day 1 decides a sell that fills on day 2, before the shares settle on day 3: cut to 0.
        // Day 2 decides it again; it fills on day 3 and sells all 500.
        let leg = TestLeg::alpha(
            "s",
            stock(json!({})),
            frame("A", END, &flat(100.0, 7), None),
            &[0.5, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
            1.0,
        );
        let result = run(&book(7, json!({})), &[leg]).unwrap();
        let leg = &result.legs[0].result;
        assert_eq!(
            codes(&leg.rejections),
            vec![(at(2), RejectCode::Unsettled.as_str().to_owned())],
            "{:?}",
            leg.rejections
        );
        assert_eq!(leg.rejections[0].wanted_qty, -500.0);
        assert_eq!(leg.rejections[0].allowed_qty, 0.0);
        let fills: Vec<(i64, f64, f64)> = leg
            .trades
            .iter()
            .map(|t| (t.fill.timestamp, t.fill.signed_qty(), t.fill.fee))
            .collect();
        assert_eq!(fills, vec![(at(1), 500.0, 50.0), (at(3), -500.0, 50.0)]);
        // 100 000 - (50 000 + 50) + (50 000 - 50 fee - 50 tax) = 99 850; the proceeds count as
        // cash at once, they are only unusable until day 5.
        let last = leg.equity.last().unwrap();
        assert!((last.cash - 99_850.0).abs() < EPS, "{last:?}");
        assert!((last.equity - 99_850.0).abs() < EPS);
        // The tax is not a fee: only the two fees are in `fees_paid`.
        assert_eq!(leg.metrics.get("fees_paid"), Some(100.0));
        assert!(
            leg.assumptions()[1].starts_with("Settlement T+2, sell tax 10 bps"),
            "{:?}",
            leg.assumptions()
        );
    }

    /// The cash of a sell is not usable for a buy before it settles.
    #[test]
    fn a_stock_leg_cannot_spend_the_proceeds_of_a_sell_before_they_settle() {
        // Day 0 buys all (it fills on day 1). The sell decided on day 3 fills on day 4; its cash
        // settles on day 6. The decisions of days 4 and 5 find no settled cash (`NO_CASH`); the
        // one of day 6 does, and its buy fills on day 7.
        let weights = [1.0, 1.0, 1.0, 0.0, 1.0, 1.0, 1.0, 1.0];
        let leg = TestLeg::alpha(
            "s",
            stock(json!({"taker_fee_bps": 0, "sell_tax_bps": 0})),
            frame("A", END, &flat(100.0, 8), None),
            &weights,
            1.0,
        );
        let result = run(&book(8, json!({})), &[leg]).unwrap();
        let leg = &result.legs[0].result;
        let buys: Vec<i64> = leg
            .trades
            .iter()
            .filter(|t| t.fill.signed_qty() > 0.0)
            .map(|t| t.fill.timestamp)
            .collect();
        assert_eq!(buys, vec![at(1), at(7)], "{:?}", leg.trades);
        let no_cash: Vec<i64> = leg
            .rejections
            .iter()
            .filter(|r| r.code == RejectCode::NoCash)
            .map(|r| r.datetime)
            .collect();
        assert_eq!(no_cash, vec![at(4), at(5)], "{:?}", leg.rejections);
    }

    fn event_kinds(events: &[Value]) -> Vec<(String, String)> {
        events
            .iter()
            .map(|e| {
                (
                    e["type"].as_str().unwrap_or("?").to_owned(),
                    e[COL_DATETIME].as_str().unwrap_or("?").to_owned(),
                )
            })
            .collect()
    }

    fn iso(day: u32) -> String {
        format!("{}T{END}Z", date(day))
    }

    /// Spec 10, section 13.4: a futures leg opens for the fee only, every close settles the gain
    /// or loss into cash, and the equity of the leg is its cash (trap f).
    #[test]
    fn a_future_leg_settles_every_day_and_its_equity_is_its_cash() {
        // 50 contracts of 1 000 USD (100 points x 10) open on day 1 at 100 points, fee 250.
        // Day 1 closes at 102 points: +50 x 20 = 1 000. Day 2 closes at 101: -50 x 10 = -500.
        let bars = [
            (0, 100.0, 100.0),
            (1, 100.0, 102.0),
            (2, 102.0, 101.0),
            (3, 101.0, 101.0),
        ];
        let leg = TestLeg::alpha(
            "f",
            future(json!({})),
            frame("F", END, &bars, Some(&["F1"; 4])),
            &[0.5; 4],
            1.0,
        );
        let result = run(&book(4, json!({})), &[leg]).unwrap();
        let leg = &result.legs[0].result;
        let equity: Vec<f64> = leg.equity.iter().map(|r| r.equity).collect();
        let want = [100_000.0, 100_750.0, 100_250.0, 100_250.0];
        for (got, want) in equity.iter().zip(want) {
            assert!((got - want).abs() < EPS, "{equity:?}");
        }
        for row in &leg.equity {
            assert_eq!(row.positions_value, 0.0);
            assert_eq!(row.equity, row.cash);
        }
        assert_eq!(leg.trades.len(), 1);
        let fill = &leg.trades[0].fill;
        assert_eq!(
            (fill.signed_qty(), fill.price, fill.fee),
            (50.0, 100.0, 250.0)
        );
        // The exposure is the contracts' value: 50 x 1 020 on day 1.
        let share = leg.equity[1].gross_exposure;
        assert!((share - 51_000.0 / 100_750.0).abs() < 1e-9, "{share}");
    }

    /// An opening order needs `initial_margin_pct` of its value in cash (`NO_MARGIN`).
    #[test]
    fn a_future_fill_without_the_margin_is_cut_to_what_the_cash_carries() {
        // 10 000 USD, 10 % margin: 100 contracts at 1 000 USD fit on day 0's close. The next open
        // gaps to 110 points (1 100 USD): 10 000 / 110 = 90.9 contracts have their margin.
        let bars = [(0, 100.0, 100.0), (1, 110.0, 110.0), (2, 110.0, 110.0)];
        let leg = TestLeg::alpha(
            "f",
            future(json!({"fee_per_contract": 0})),
            frame("F", END, &bars, Some(&["F1"; 3])),
            &[10.0; 3],
            1.0,
        )
        .risk(&json!({"max_gross_leverage": 20.0}));
        let book = book(3, json!({"initial_cash": 10_000.0}));
        let result = run(&book, &[leg]).unwrap();
        let leg = &result.legs[0].result;
        let cut: Vec<&Rejection> = leg
            .rejections
            .iter()
            .filter(|r| r.code == RejectCode::NoMargin)
            .collect();
        assert_eq!(cut.len(), 1, "{:?}", leg.rejections);
        assert_eq!(
            (cut[0].datetime, cut[0].wanted_qty, cut[0].allowed_qty),
            (at(1), 100.0, 90.0)
        );
        assert_eq!(leg.trades[0].fill.signed_qty(), 90.0);
        assert_eq!(leg.trades[0].fill.price, 110.0);
    }

    /// After a mark, cash below `maintenance_margin_pct` of the position value is a shortfall;
    /// it is an event, and it ends when the cash is back above the maintenance margin.
    #[test]
    fn a_future_leg_records_a_shortfall_and_its_cure() {
        // 100 contracts of 1 000 USD on 10 000 USD. Day 2 closes at 92 points: cash 2 000 against
        // 5 % of 92 000 = 4 600. The leg then sells down to 21 contracts at day 3's open and day
        // 3 closes at 97: cash 3 050 against 5 % of 20 370 = 1 018.5.
        let bars = [
            (0, 100.0, 100.0),
            (1, 100.0, 100.0),
            (2, 100.0, 92.0),
            (3, 92.0, 97.0),
            (4, 97.0, 97.0),
        ];
        let leg = TestLeg::alpha(
            "f",
            future(json!({"fee_per_contract": 0})),
            frame("F", END, &bars, Some(&["F1"; 5])),
            &[10.0; 5],
            1.0,
        )
        .risk(&json!({"max_gross_leverage": 20.0}));
        let book = book(5, json!({"initial_cash": 10_000.0}));
        let result = run(&book, &[leg]).unwrap();
        let leg = &result.legs[0].result;
        let kinds = event_kinds(&leg.events);
        assert_eq!(
            kinds,
            vec![
                ("SHORTFALL".to_owned(), iso(2)),
                ("SHORTFALL_CURED".to_owned(), iso(3))
            ]
        );
        assert!((leg.events[0]["equity"].as_f64().unwrap() - 2_000.0).abs() < EPS);
        assert!((leg.events[0]["required_margin"].as_f64().unwrap() - 4_600.0).abs() < EPS);
        let cash = leg.equity[3].equity;
        assert!((cash - 3_050.0).abs() < EPS, "{cash}");
    }

    fn rolling(at_expiry: &str) -> (BookResult, Vec<f64>) {
        // F1 trades on days 0 to 2 at 100 points, F2 from day 3 at 110: a 10 % jump between the
        // contracts. 50 contracts open on day 1 (fee 250 each way).
        let bars = [
            (0, 100.0, 100.0),
            (1, 100.0, 100.0),
            (2, 100.0, 100.0),
            (3, 110.0, 110.0),
            (4, 110.0, 110.0),
        ];
        let leg = TestLeg::alpha(
            "f",
            future(json!({"at_expiry": at_expiry})),
            frame("F", END, &bars, Some(&["F1", "F1", "F1", "F2", "F2"])),
            &[0.5; 5],
            1.0,
        );
        let result = run(&book(5, json!({})), &[leg]).unwrap();
        let equity = result.legs[0]
            .result
            .equity
            .iter()
            .map(|r| r.equity)
            .collect();
        (result, equity)
    }

    /// Spec 10, section 13.4: a position held across the end of a contract closes at the old
    /// contract's last mark and opens again at the new contract's fill price; the jump between
    /// the contracts is neither a gain nor a loss.
    #[test]
    fn a_roll_books_no_profit_from_the_jump_between_contracts() {
        let (result, equity) = rolling("roll");
        let leg = &result.legs[0].result;
        // 100 000 - 250 (open) - 250 (close) - 250 (open again): the 5 000 of the jump is not in.
        assert!((equity[3] - 99_250.0).abs() < EPS, "{equity:?}");
        let fills: Vec<(i64, f64, f64)> = leg
            .trades
            .iter()
            .take(3)
            .map(|t| (t.fill.timestamp, t.fill.signed_qty(), t.fill.price))
            .collect();
        assert_eq!(
            fills,
            vec![
                (at(1), 50.0, 100.0),
                (at(2), -50.0, 100.0),
                (at(3), 50.0, 110.0)
            ]
        );
        assert!(leg.assumptions()[1]
            .starts_with("Daily settlement, margin 10% to open and 5% to keep, rolled at expiry"));
        let roll = leg.events.iter().find(|e| e["type"] == "ROLL").unwrap();
        assert_eq!(roll["from"], "F1");
        assert_eq!(roll["to"], "F2");
        assert_eq!(roll["qty"], 50.0);
        let shown = &result.summary_dict()["legs"][0]["events"][0];
        assert_eq!(shown["kind"], "ROLL");
        assert_eq!(shown["t"], iso(3));
        assert_eq!(shown["detail"]["to"], "F2");
    }

    /// With `at_expiry: close` the position is closed at the old contract's last mark and stays
    /// closed (event `EXPIRY_CLOSE`).
    #[test]
    fn an_expiry_close_ends_the_position_without_a_jump_either() {
        let (result, equity) = rolling("close");
        let leg = &result.legs[0].result;
        assert!((equity[3] - 99_500.0).abs() < EPS, "{equity:?}");
        let fills: Vec<(i64, f64)> = leg
            .trades
            .iter()
            .take(2)
            .map(|t| (t.fill.timestamp, t.fill.signed_qty()))
            .collect();
        assert_eq!(fills, vec![(at(1), 50.0), (at(2), -50.0)]);
        let kinds = event_kinds(&leg.events);
        assert_eq!(kinds, vec![("EXPIRY_CLOSE".to_owned(), iso(3))]);
        assert_eq!(leg.equity[3].gross_exposure, 0.0);
    }

    /// A spot leg that holds 800 shares of 100 USD (80 % of the book) and a futures leg that
    /// hedges it with `ratio` on a contract of 970 USD (97 points).
    fn hedged(ratio: f64, base_risk: &Value, base_bars: &[(u32, f64, f64)]) -> [TestLeg; 2] {
        let days = base_bars.len();
        let hedge_bars = flat(97.0, days as u32);
        [
            TestLeg::alpha(
                "s",
                spot(json!({})),
                frame("A", END, base_bars, None),
                &vec![1.0; days],
                0.8,
            )
            .risk(base_risk),
            TestLeg::hedge(
                "h",
                future(json!({})),
                frame("F", END, &hedge_bars, Some(&vec!["F1"; days])),
                ("s", ratio, "F"),
                0.2,
            ),
        ]
    }

    fn signed(leg: &LegResult) -> Vec<(i64, f64)> {
        leg.result
            .trades
            .iter()
            .map(|t| (t.fill.timestamp, t.fill.signed_qty()))
            .collect()
    }

    /// Spec 10, section 13.3, step 4: the target is `round(-ratio * E / (price * m))` lots, and
    /// the realized ratio `-qty * price * m / E` is recorded.
    #[test]
    fn a_hedge_leg_is_sized_in_lots_and_records_its_realized_ratio() {
        // E = 80 000 USD, one contract = 970 USD: 82.47 lots, so 82, a ratio of 0.99425.
        let legs = hedged(1.0, &json!({}), &flat(100.0, 6));
        let result = run(&book(6, json!({})), &legs).unwrap();
        let hedge = result.leg("h").unwrap();
        assert_eq!(signed(hedge)[0], (at(1), -82.0));
        assert_eq!(hedge.result.trades[0].fill.price, 97.0);
        let stats = hedge.hedge_ratio.as_ref().unwrap();
        let (mean, min, max) = stats.summary().unwrap();
        let want = 82.0 * 970.0 / 80_000.0;
        for got in [mean, min, max] {
            assert!((got - want).abs() < 1e-12, "{got}");
        }
        let shown = &result.summary_dict()["legs"][1];
        assert_eq!(
            shown["hedge"],
            json!({"leg": "s", "ratio": 1.0, COL_SYMBOL: "F"})
        );
        assert_eq!(shown["hedge_ratio"]["target"], 1.0);
        assert!((shown["hedge_ratio"]["mean"].as_f64().unwrap() - want).abs() < 1e-12);
        assert_eq!(shown["alpha"], Value::Null);
        assert_eq!(shown["kind"], "future");
    }

    /// Spec 09, section 12.3: the book check scales every alpha leg by one factor and the hedge
    /// follows its scaled base leg, so its ratio stays within one lot of the target.
    #[test]
    fn the_book_scale_keeps_the_hedge_ratio_within_one_lot() {
        // G = (80 000 + 82 x 970) / 100 000 = 1.5954 against a limit of 1.0: f = 0.6268.
        let legs = hedged(1.0, &json!({}), &flat(100.0, 6));
        let book = book(6, json!({"risk": {"max_gross_leverage": 1.0}}));
        let result = run(&book, &legs).unwrap();
        let scale: Vec<&Value> = result
            .events
            .iter()
            .filter(|e| e["type"] == "BOOK_SCALE")
            .collect();
        assert_eq!(scale.len(), 5, "one for each decision");
        let factor = scale[0]["factor"].as_f64().unwrap();
        assert!((factor - 1.0 / 1.5954).abs() < 1e-9, "{factor}");
        assert!(scale[0]["gross"].as_f64().unwrap() > 1.5);
        // What lot rounding leaves over is reported: 52 lots overshoot the limit by a little.
        let after = scale[0]["gross_after"].as_f64().unwrap();
        assert!(after > 1.0 && after < 1.01, "{after}");
        let base = &result.leg("s").unwrap().result;
        let rows = base.positions.as_ref().unwrap();
        assert!((rows[0].target_weight - factor).abs() < 1e-12);
        assert_eq!(rows[0].rule, RuleCode::BookScale);
        let exposure = factor * 80_000.0;
        let ratio = result.leg("h").unwrap().hedge_ratio.as_ref().unwrap();
        let (mean, _, _) = ratio.summary().unwrap();
        assert!(
            (mean - 1.0).abs() <= 0.5 * 970.0 / exposure + 1e-9,
            "{mean}"
        );
        assert_eq!(signed(result.leg("h").unwrap())[0], (at(1), -52.0));
    }

    /// Spec 09, section 12.1: a leg limit and a book limit both apply; the stricter wins.
    #[test]
    fn the_stricter_of_the_leg_and_the_book_limit_wins() {
        let leg_limit = json!({"max_gross_leverage": 0.5});
        let weight_of = |risk: Value| -> (f64, RuleCode) {
            let legs = hedged(1.0, &leg_limit, &flat(100.0, 6));
            let result = run(&book(6, json!({"risk": risk})), &legs).unwrap();
            let rows = result.leg("s").unwrap().result.positions.clone().unwrap();
            (rows[0].target_weight, rows[0].rule)
        };
        // The leg's 0.5 is the stricter: the book check does not touch it.
        assert_eq!(
            weight_of(json!({"max_gross_leverage": 2.0})),
            (0.5, RuleCode::GrossScale)
        );
        // G = (40 000 + 41 x 970) / 100 000 = 0.79770 against 0.6: the book is the stricter.
        let (weight, rule) = weight_of(json!({"max_gross_leverage": 0.6}));
        assert!((weight - 0.5 * 0.6 / 0.7977).abs() < 1e-9, "{weight}");
        assert_eq!(rule, RuleCode::BookScale);
    }

    /// The book never relaxes anything and caps the net exposure the same way.
    #[test]
    fn the_net_exposure_limit_scales_the_alpha_legs() {
        // Half hedged: N = (80 000 - 41 x 970) / 100 000 = 0.4023 against 0.2.
        let legs = hedged(0.5, &json!({}), &flat(100.0, 6));
        let book = book(6, json!({"risk": {"max_net_exposure": 0.2}}));
        let result = run(&book, &legs).unwrap();
        let factor = result.events[0]["factor"].as_f64().unwrap();
        assert!((factor - 0.2 / 0.4023).abs() < 1e-9, "{factor}");
    }

    /// Spec 09, section 12.4: a leg breaker on the base leg closes the hedge, whose base is flat.
    #[test]
    fn a_leg_breaker_on_the_base_leg_closes_its_hedge() {
        // The base falls 20 % on day 2: its 10 % drawdown breaker halts it and its target is 0.
        let bars = [
            (0, 100.0, 100.0),
            (1, 100.0, 100.0),
            (2, 100.0, 80.0),
            (3, 80.0, 80.0),
            (4, 80.0, 80.0),
            (5, 80.0, 80.0),
        ];
        let legs = hedged(1.0, &json!({"max_portfolio_dd_pct": 0.1}), &bars);
        let result = run(&book(6, json!({})), &legs).unwrap();
        let base = result.leg("s").unwrap();
        assert_eq!(signed(base), vec![(at(1), 800.0), (at(3), -800.0)]);
        let hedge = result.leg("h").unwrap();
        assert_eq!(signed(hedge), vec![(at(1), -82.0), (at(3), 82.0)]);
        let breaker = &base.result.events[0];
        assert_eq!(breaker["type"], "BREAKER");
        assert_eq!(breaker["breaker"], "max_portfolio_dd_pct");
        assert_eq!(breaker[COL_DATETIME], iso(2));
    }

    /// Spec 09, section 12.4: the book drawdown flattens both legs and halts the book; the run
    /// goes on flat.
    #[test]
    fn a_book_drawdown_flattens_both_legs() {
        let bars = [
            (0, 100.0, 100.0),
            (1, 100.0, 100.0),
            (2, 100.0, 80.0),
            (3, 80.0, 80.0),
            (4, 80.0, 80.0),
            (5, 80.0, 80.0),
        ];
        let legs = hedged(1.0, &json!({}), &bars);
        let book = book(6, json!({"risk": {"max_drawdown_pct": 0.1}}));
        let result = run(&book, &legs).unwrap();
        let halt = &result.events[0];
        assert_eq!(halt["type"], "BREAKER");
        assert_eq!(halt["breaker"], "book_max_drawdown_pct");
        assert_eq!(halt[COL_DATETIME], iso(2));
        assert_eq!(halt["effect"], "halted");
        for leg in &result.legs {
            let net: f64 = signed(leg).iter().map(|(_, q)| q).sum();
            assert_eq!(net, 0.0, "{} ends flat", leg.id);
            assert_eq!(leg.result.trades.len(), 2, "{}", leg.id);
        }
        let hedge = result.leg("h").unwrap().result.positions.as_ref().unwrap();
        assert_eq!(hedge[2].rule, RuleCode::Halted);
        assert_eq!(result.equity.len(), 6);
    }

    /// Spec 10, section 13.3: the book decides at the latest bar end of the day; every input is
    /// at or before it and every fill after it, with the legs in two time zones.
    #[test]
    fn the_decision_time_is_the_latest_close_and_nothing_fills_before_it() {
        // New York 09:30-16:00 closes at 21:00 UTC; Tokyo 09:00-15:00 closes at 06:00 UTC of the
        // same date.
        let ny = spot(json!({"timezone": "America/New_York", "trading_sessions": ["09:30-16:00"]}));
        let tokyo = future(json!({"timezone": "Asia/Tokyo", "trading_sessions": ["09:00-15:00"]}));
        let legs = [
            TestLeg::alpha(
                "n",
                ny,
                frame("A", "21:00:00", &flat(100.0, 5), None),
                &[1.0; 5],
                0.8,
            ),
            TestLeg::hedge(
                "t",
                tokyo,
                frame("F", "06:00:00", &flat(97.0, 5), Some(&["F1"; 5])),
                ("n", 1.0, "F"),
                0.2,
            ),
        ];
        let result = run(&book(5, json!({})), &legs).unwrap();
        let decision =
            |day: u32| crate::panel::parse_iso_utc(&format!("{}T21:00:00Z", date(day))).unwrap();
        let times: Vec<i64> = result.equity.iter().map(|r| r.datetime).collect();
        assert_eq!(times, (0..5).map(decision).collect::<Vec<_>>());
        for leg in &result.legs {
            let first = leg.result.trades.first().unwrap().fill.timestamp;
            assert!(first > decision(0), "{} fills at {first}", leg.id);
            // Every fill is after the decision of the day before it.
            for trade in &leg.result.trades {
                let before = (0..5)
                    .map(decision)
                    .filter(|t| *t < trade.fill.timestamp)
                    .count();
                assert!(before >= 1, "{} fills at {}", leg.id, trade.fill.timestamp);
            }
            // Every input of a decision is at or before the decision time.
            for row in leg.result.positions.as_ref().unwrap() {
                let day = (0..5).map(decision).find(|t| *t >= row.datetime).unwrap();
                assert!(row.price_time <= row.datetime && row.datetime <= day);
            }
        }
        assert_eq!(problems(&book(5, json!({})), &legs), Vec::<Problem>::new());
    }

    /// A day that only one leg trades is not a common open day: nothing is filled forward, the
    /// book writes no row for it, and the leg that trades keeps marking.
    #[test]
    fn a_holiday_on_one_leg_leaves_a_day_the_book_does_not_decide() {
        let a_bars = flat(100.0, 6);
        let mut b_bars = flat(50.0, 6);
        b_bars.remove(3);
        let legs = [
            TestLeg::alpha(
                "a",
                spot(json!({})),
                frame("A", END, &a_bars, None),
                &[1.0; 6],
                0.5,
            ),
            TestLeg::alpha(
                "b",
                spot(json!({})),
                frame("B", END, &b_bars, None),
                &[1.0; 5],
                0.5,
            ),
        ];
        let result = run(&book(6, json!({})), &legs).unwrap();
        assert_eq!(result.common_days, 5);
        let times: Vec<i64> = result.equity.iter().map(|r| r.datetime).collect();
        assert_eq!(times, vec![at(0), at(1), at(2), at(4), at(5)]);
        assert_eq!(result.leg("a").unwrap().days, 6);
        assert_eq!(result.leg("b").unwrap().days, 5);
        let marks: Vec<i64> = result
            .leg("a")
            .unwrap()
            .result
            .equity
            .iter()
            .map(|r| r.datetime)
            .collect();
        assert!(marks.contains(&at(3)));
        // The order that `b` decided on day 2 fills on its own next day, day 4.
        assert_eq!(signed(result.leg("b").unwrap())[0].0, at(1));
        let again = run(&book(6, json!({})), &legs).unwrap();
        assert_eq!(result, again, "a book run twice gives the same result");
    }

    /// A stop cannot sell what has not settled either: the exit is cut to the settled shares.
    #[test]
    fn a_stop_on_a_stock_leg_sells_only_what_has_settled() {
        // 500 shares fill on day 1 at 100 and settle on day 3. Day 2 falls through the 5 % stop
        // at 95; the stop cannot sell the unsettled shares and says so.
        let bars = [
            (0, 100.0, 100.0),
            (1, 100.0, 100.0),
            (2, 100.0, 90.0),
            (3, 90.0, 90.0),
            (4, 90.0, 90.0),
        ];
        let leg = TestLeg::alpha(
            "s",
            stock(json!({})),
            frame("A", END, &bars, None),
            &[0.5, 0.5, 0.0, 0.0, 0.0],
            1.0,
        )
        .risk(&json!({"stop_loss_pct": 0.05}));
        let result = run(&book(5, json!({})), &[leg]).unwrap();
        let leg = &result.legs[0].result;
        let cut: Vec<&Rejection> = leg
            .rejections
            .iter()
            .filter(|r| r.code == RejectCode::Unsettled)
            .collect();
        assert!(!cut.is_empty(), "{:?}", leg.rejections);
        assert_eq!((cut[0].datetime, cut[0].allowed_qty), (at(2), 0.0));
        let sold: f64 = leg
            .trades
            .iter()
            .filter(|t| t.fill.signed_qty() < 0.0)
            .map(|t| t.fill.qty)
            .sum();
        let held: f64 = leg.trades.iter().map(|t| t.fill.signed_qty()).sum();
        assert!(sold <= 500.0 && held >= 0.0, "sold {sold}, held {held}");
        assert!(leg.trades.iter().all(|t| t.fill.timestamp != at(2)));
    }
}
