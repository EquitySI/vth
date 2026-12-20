//! `Simulator::step`: one bar of the ledger (Spec 10, section 4.2).
//!
//! The same step is repeated by the backtest loop and, later, by the paper trading core. It is pure
//! in the sense of Spec 25: no clock, no I/O, no randomness; all state is in the `Simulator`.
//!
//! Order of work on a bar: (1) open fills, (2) stops, (3) close fills, (4) mark to market,
//! (5) breakers, (6) decide. Steps 2 and 5 run only when the simulator has a [`RiskEngine`]
//! ([`Simulator::with_risk`]); without one the weights are traded as the pipeline gives them.

use std::collections::BTreeMap;
use std::sync::Arc;

use chrono::NaiveDate;

use crate::account::{Account, Prices};
use crate::error::VtResult;
use crate::metrics::Metrics;
use crate::profile::MarketProfile;
use crate::reconciler::{reconcile_with, round_toward_zero, Cursor, ReconcileConfig};
use crate::risk::engine::RiskEngine;
use crate::risk::stops::RiskBar;
use crate::risk::weights::Allowed;
use crate::rules::SymbolRules;
use crate::sim::config::BacktestConfig;
use crate::sim::fills::{plan_fill, slipped_price, Bar, FillEnv, PendingOrder};
use crate::sim::history::History;
use crate::sim::kinds::KindAccount;
use crate::sim::result::{EquityRow, PositionRow, TradeRow};
use crate::sim::weights::WeightLog;
use crate::sim_account::SimAccount;
use crate::types::{
    DateTimeNs, Fill, FillAt, OrderIntent, OrderSide, ReasonCode, RejectCode, Rejection, RuleCode,
};

/// A weight after the weight pipeline, with the last rule that changed it.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct TargetWeight {
    /// Allowed weight (signed share of equity).
    pub weight: f64,
    /// Last pipeline step that changed the weight.
    pub rule: RuleCode,
}

/// The seam of the weight pipeline (Spec 09): raw weights in, allowed weights out.
///
/// The pipeline steps, stops and breakers are added by the risk lane. Until then the simulator
/// uses [`PassThrough`], so the weights passed to a backtest are the weights that are traded.
pub trait WeightPipeline {
    /// Allowed weights for the decision at `time`. A symbol missing from the result has target 0.
    fn apply(
        &mut self,
        time: DateTimeNs,
        raw: &BTreeMap<String, f64>,
        account: &SimAccount,
        prices: &Prices,
    ) -> BTreeMap<String, TargetWeight>;
}

/// The identity pipeline: every raw weight is allowed as given.
#[derive(Debug, Clone, Copy, Default)]
pub struct PassThrough;

impl WeightPipeline for PassThrough {
    fn apply(
        &mut self,
        _time: DateTimeNs,
        raw: &BTreeMap<String, f64>,
        _account: &SimAccount,
        _prices: &Prices,
    ) -> BTreeMap<String, TargetWeight> {
        raw.iter()
            .map(|(symbol, weight)| {
                let target = TargetWeight {
                    weight: *weight,
                    rule: RuleCode::None,
                };
                (symbol.clone(), target)
            })
            .collect()
    }
}

/// The input of one step.
pub struct StepInput<'a> {
    /// Bar time (UTC ns).
    pub time: DateTimeNs,
    /// Bars that exist at this time, by symbol.
    pub bars: &'a BTreeMap<String, Bar>,
    /// Raw weights of the alpha at this time, by symbol (already sanitized).
    pub raw_weights: &'a BTreeMap<String, f64>,
    /// True on the last bar time: pending orders are dropped and nothing is decided.
    pub last: bool,
}

/// Everything one step produced.
#[derive(Debug, Clone, PartialEq)]
pub struct StepOutput {
    /// The account after this bar's close.
    pub equity: EquityRow,
    /// Fills executed on this bar.
    pub trades: Vec<TradeRow>,
    /// Reductions and drops (fill model and reconciler).
    pub rejections: Vec<Rejection>,
    /// Decision rows (empty on the last bar).
    pub positions: Vec<PositionRow>,
}

/// Order-level checks of paper trading (Spec 15, section 7). They make no sense in a backtest, so
/// they are off unless the caller sets them.
#[derive(Debug, Clone, Copy, Default, PartialEq)]
pub struct OrderLimits {
    /// An order above this value is reduced to it.
    pub max_order_value: Option<f64>,
    /// At most this many orders per bar; the rest are dropped.
    pub max_orders_per_bar: Option<usize>,
}

/// The ledger state carried from bar to bar.
pub struct Simulator {
    config: BacktestConfig,
    rules: SymbolRules,
    account: KindAccount,
    pipeline: Box<dyn WeightPipeline>,
    risk: Option<RiskEngine>,
    limits: OrderLimits,
    notes: Vec<serde_json::Value>,
    pending: Vec<PendingOrder>,
    last_close: Prices,
    last_close_time: BTreeMap<String, DateTimeNs>,
    peak_equity: f64,
    order_seq: u64,
    fill_seq: u64,
    /// The bars and fills of the [`Simulator::step`] calls, for [`Simulator::metrics`].
    history: History,
    /// Per-bar buffers, refilled by every step (see [`refill`]) so that their keys are not
    /// allocated again on each bar. They carry nothing from one step to the next.
    closes: Prices,
    risk_bars: BTreeMap<String, RiskBar>,
    targets: BTreeMap<String, f64>,
    /// The reconciler's working copy of the account, kept for its allocations.
    scratch: Option<KindAccount>,
    /// The run weights of each step, when recording is on.
    pub(crate) weights: WeightLog,
}

/// Makes `map` hold exactly `items`, as `items.collect()` would: one entry per key, the last
/// value of a repeated key. When the keys are the ones `map` already holds, in the same order,
/// only the values are overwritten and no key is allocated.
pub(crate) fn refill<'k, V, I>(map: &mut BTreeMap<String, V>, items: I)
where
    I: Iterator<Item = (&'k str, V)> + Clone,
{
    let same_keys = map
        .keys()
        .map(String::as_str)
        .eq(items.clone().map(|(key, _)| key));
    if same_keys {
        for (slot, (_, value)) in map.values_mut().zip(items) {
            *slot = value;
        }
    } else {
        map.clear();
        for (key, value) in items {
            map.insert(key.to_owned(), value);
        }
    }
}

/// Sets `map[key] = value` for every item, as a loop of `insert` would. `items` must be sorted by
/// key without repeats; the existing keys are then found by one forward walk and only new keys are
/// allocated.
fn assign_sorted<'k, V>(
    map: &mut BTreeMap<String, V>,
    items: impl Iterator<Item = (&'k String, V)>,
) {
    let mut new_keys = Vec::new();
    let mut slots = map.iter_mut().peekable();
    for (key, value) in items {
        while slots.next_if(|(slot_key, _)| *slot_key < key).is_some() {}
        match slots.peek_mut() {
            Some((slot_key, slot)) if *slot_key == key => **slot = value,
            _ => new_keys.push((key, value)),
        }
    }
    for (key, value) in new_keys {
        map.insert(key.clone(), value);
    }
}

/// The keys of two sorted sequences without repeats, merged into one sorted sequence without
/// repeats (what concatenating, sorting and deduplicating them gives).
fn sorted_union<'k>(
    a: impl IntoIterator<Item = &'k str>,
    b: impl IntoIterator<Item = &'k str>,
) -> Vec<&'k str> {
    let (a, b) = (a.into_iter(), b.into_iter());
    let mut out = Vec::with_capacity(a.size_hint().0 + b.size_hint().0);
    let mut a = a.peekable();
    for key in b {
        while let Some(first) = a.next_if(|first| *first < key) {
            out.push(first);
        }
        // A key of both sequences is kept once.
        let _ = a.next_if_eq(&key);
        out.push(key);
    }
    out.extend(a);
    out
}

/// The allowed weights of a decision, as the risk engine or the pipeline returned them. They are
/// read through [`AsTarget`], not copied into another map.
enum Decided {
    Risk(BTreeMap<String, Allowed>),
    Pipeline(BTreeMap<String, TargetWeight>),
}

/// A pipeline weight as a [`TargetWeight`].
trait AsTarget {
    fn target(&self) -> TargetWeight;
}

impl AsTarget for Allowed {
    fn target(&self) -> TargetWeight {
        TargetWeight {
            weight: self.0,
            rule: self.1,
        }
    }
}

impl AsTarget for TargetWeight {
    fn target(&self) -> TargetWeight {
        *self
    }
}

/// The buffers one step appends its trades, rejections and position rows to.
pub(crate) struct StepRows<'o> {
    pub(crate) trades: &'o mut Vec<TradeRow>,
    pub(crate) rejections: &'o mut Vec<Rejection>,
    pub(crate) positions: &'o mut Vec<PositionRow>,
}

/// `format!("{prefix}{n:06}")`: the prefix, then `n` with at least six digits.
fn sequence_id(prefix: char, n: u64) -> String {
    let mut digits = [b'0'; 20];
    let mut rest = n;
    let mut start = digits.len();
    while rest > 0 {
        start -= 1;
        if let Some(slot) = digits.get_mut(start) {
            *slot = b'0' + u8::try_from(rest % 10).unwrap_or_default();
        }
        rest /= 10;
    }
    let start = start.min(digits.len() - 6);
    let mut id = String::with_capacity(1 + digits.len() - start);
    id.push(prefix);
    for digit in digits.iter().skip(start) {
        id.push(char::from(*digit));
    }
    id
}

/// The raw prices of a bar, as the risk engine reads them.
fn risk_bar(bar: &Bar) -> RiskBar {
    RiskBar {
        open: bar.open,
        high: bar.high,
        low: bar.low,
        close: bar.close,
    }
}

impl Simulator {
    /// Creates a simulator. `max_leverage` is `min(profile.max_leverage, risk.max_gross_leverage)`.
    pub fn new(
        profile: Arc<MarketProfile>,
        config: &BacktestConfig,
        max_leverage: f64,
        rules: SymbolRules,
        pipeline: Box<dyn WeightPipeline>,
    ) -> VtResult<Simulator> {
        let history = History::new(&profile);
        let account = KindAccount::new(
            profile,
            config.initial_cash,
            max_leverage,
            config.cash_buffer_pct,
        )?;
        Ok(Simulator {
            config: config.clone(),
            rules,
            peak_equity: config.initial_cash,
            account,
            pipeline,
            risk: None,
            limits: OrderLimits::default(),
            notes: Vec::new(),
            pending: Vec::new(),
            last_close: Prices::new(),
            last_close_time: BTreeMap::new(),
            order_seq: 0,
            fill_seq: 0,
            history,
            closes: Prices::new(),
            risk_bars: BTreeMap::new(),
            targets: BTreeMap::new(),
            scratch: None,
            weights: WeightLog::default(),
        })
    }

    /// Adds the risk controls: the weight pipeline of Spec 09 replaces the pass-through, and
    /// stops and breakers run on every step.
    #[must_use]
    pub fn with_risk(mut self, engine: RiskEngine) -> Simulator {
        self.risk = Some(engine);
        self
    }

    /// Sets the order-level checks.
    #[must_use]
    pub fn with_order_limits(mut self, limits: OrderLimits) -> Simulator {
        self.limits = limits;
        self
    }

    /// The risk engine, when the simulator has one.
    pub fn risk(&self) -> Option<&RiskEngine> {
        self.risk.as_ref()
    }

    /// The risk engine for the paper trading loop (restore, clear a halt).
    pub fn risk_mut(&mut self) -> Option<&mut RiskEngine> {
        self.risk.as_mut()
    }

    /// Takes the stop, breaker and order-limit events recorded since the last call.
    pub fn take_risk_events(&mut self) -> Vec<serde_json::Value> {
        let mut events = self
            .risk
            .as_mut()
            .map(RiskEngine::take_events)
            .unwrap_or_default();
        events.append(&mut self.notes);
        events.append(&mut self.account.take_events());
        events
    }

    /// Reduces or drops intents that break the order limits and notes each change.
    fn apply_order_limits(
        &mut self,
        time: DateTimeNs,
        closes: &Prices,
        intents: Vec<OrderIntent>,
    ) -> Vec<OrderIntent> {
        let limits = self.limits;
        let mut kept: Vec<OrderIntent> = Vec::with_capacity(intents.len());
        for mut intent in intents {
            if let (Some(max), Some(&price)) = (limits.max_order_value, closes.get(&intent.symbol))
            {
                let value = intent.delta_qty.abs() * price;
                if value > max {
                    let lot = self.rules.get(&intent.symbol).lot_size;
                    let qty = round_toward_zero(max / price, lot);
                    self.notes.push(serde_json::json!({
                        "type": "ORDER_REDUCED",
                        (crate::schema::COL_DATETIME): crate::panel::format_ns(time),
                        (crate::schema::COL_SYMBOL): intent.symbol,
                        "wanted_value": value,
                        "limit": max,
                    }));
                    if qty <= 0.0 {
                        continue;
                    }
                    intent.delta_qty = qty.copysign(intent.delta_qty);
                }
            }
            kept.push(intent);
        }
        if let Some(max) = limits.max_orders_per_bar {
            if kept.len() > max {
                for dropped in kept.split_off(max) {
                    self.notes.push(serde_json::json!({
                        "type": "ORDER_LIMIT",
                        (crate::schema::COL_DATETIME): crate::panel::format_ns(time),
                        (crate::schema::COL_SYMBOL): dropped.symbol,
                        "limit": max,
                    }));
                }
            }
        }
        kept
    }

    /// Opens positions that exist before the first bar (`signal` with holdings): each entry is
    /// `(symbol, signed quantity, average price)`. The purchase costs cash, so give the
    /// simulator `initial_cash` plus the cost to end with the cash you meant.
    pub fn seed_positions(&mut self, holdings: &[(String, f64, f64)]) {
        for (symbol, qty, price) in holdings {
            self.account.apply_trade(symbol, *qty, *price, 0.0);
        }
        self.sync_risk();
    }

    /// The average-cost account (positions, fees, realized PnL) of the simulator.
    pub fn account(&self) -> &SimAccount {
        self.account.inner()
    }

    /// The account of the kind of the profile: what the cash and the equity of a leg are.
    pub fn ledger(&self) -> &KindAccount {
        &self.account
    }

    /// Orders decided on the previous bar and not yet executed.
    pub fn pending(&self) -> &[PendingOrder] {
        &self.pending
    }

    /// The metrics of the bars stepped so far (Spec 10, section 5): what a backtest of the same
    /// bars gives. Only [`Simulator::step`] records them; the backtest loop keeps its own rows.
    pub fn metrics(&self) -> Metrics {
        let input = self.history.input(
            &self.config,
            self.account.profile(),
            self.account.fees_paid(),
        );
        Metrics::compute(&input)
    }

    /// Runs steps 1 to 6 for one bar time.
    pub fn step(&mut self, input: &StepInput<'_>) -> StepOutput {
        let mut trades = Vec::new();
        let mut rejections = Vec::new();
        let mut positions = Vec::new();
        let equity = self.step_into(
            input,
            StepRows {
                trades: &mut trades,
                rejections: &mut rejections,
                positions: &mut positions,
            },
        );
        self.history.record(&equity, &trades);
        StepOutput {
            equity,
            trades,
            rejections,
            positions,
        }
    }

    /// [`Simulator::step`] that appends the trades, rejections and position rows to `rows`
    /// (in the order `step` returns them) and returns the equity row.
    pub(crate) fn step_into(&mut self, input: &StepInput<'_>, rows: StepRows<'_>) -> EquityRow {
        let StepRows {
            trades,
            rejections,
            positions,
        } = rows;
        let equity = self.advance(input, trades, rejections);
        if input.last {
            self.pending.clear();
        } else {
            self.decide_on_closes(input, rejections, positions);
        }
        equity
    }

    /// Steps 1 to 5 of a bar: the fills, the stops, the mark to market and the breakers.
    pub(crate) fn advance(
        &mut self,
        input: &StepInput<'_>,
        trades: &mut Vec<TradeRow>,
        rejections: &mut Vec<Rejection>,
    ) -> EquityRow {
        let mut risk_bars = std::mem::take(&mut self.risk_bars);
        if self.risk.is_some() {
            let bars = input.bars.iter();
            refill(
                &mut risk_bars,
                bars.map(|(s, bar)| (s.as_str(), risk_bar(bar))),
            );
        }

        let synced = self.config.fill_at == FillAt::NextOpen;
        if synced {
            self.execute_pending(input, trades, rejections);
            self.sync_risk();
        }
        self.run_stops(input.time, &risk_bars, trades, rejections, synced);
        if self.config.fill_at == FillAt::NextClose {
            self.execute_pending(input, trades, rejections);
            self.sync_risk();
        }

        let mut closes = std::mem::take(&mut self.closes);
        let bars = input.bars.iter();
        refill(&mut closes, bars.map(|(s, bar)| (s.as_str(), bar.close)));
        self.account.mark(input.time, &closes);
        assign_sorted(&mut self.last_close, closes.iter().map(|(s, p)| (s, *p)));
        let times = closes.keys().map(|s| (s, input.time));
        assign_sorted(&mut self.last_close_time, times);
        let equity = self.equity_row(input.time);
        self.weights
            .record(&self.account, &self.last_close, &equity);
        if let Some(risk) = self.risk.as_mut() {
            risk.on_bar_close(input.time, &risk_bars, equity.equity);
        }
        self.closes = closes;
        self.risk_bars = risk_bars;
        equity
    }

    /// Step 6 on the closes of the bar that [`Simulator::advance`] just stepped.
    fn decide_on_closes(
        &mut self,
        input: &StepInput<'_>,
        rejections: &mut Vec<Rejection>,
        positions: &mut Vec<PositionRow>,
    ) {
        let closes = std::mem::take(&mut self.closes);
        self.decide(input, &closes, rejections, positions);
        self.closes = closes;
    }

    /// Aligns the risk engine's position memory with the account after fills.
    fn sync_risk(&mut self) {
        if let Some(risk) = self.risk.as_mut() {
            risk.sync_positions(self.account.positions());
        }
    }

    /// Step 2: closes the positions whose stop or target this bar crossed (`INTRABAR` model).
    /// `synced` says the risk engine was synced with the account just before the call.
    fn run_stops(
        &mut self,
        time: DateTimeNs,
        risk_bars: &BTreeMap<String, RiskBar>,
        trades: &mut Vec<TradeRow>,
        rejections: &mut Vec<Rejection>,
        synced: bool,
    ) {
        let exits = match self.risk.as_ref() {
            Some(risk) => risk.intrabar_exits(risk_bars),
            None => return,
        };
        if exits.is_empty() && synced {
            // Nothing changed since that sync, and a second sync with the same positions
            // changes nothing.
            return;
        }
        for exit in exits {
            let held = self.account.position_qty(&exit.symbol);
            if held == 0.0 {
                continue;
            }
            let side = if held > 0.0 {
                OrderSide::Sell
            } else {
                OrderSide::Buy
            };
            let price = slipped_price(exit.price, side, self.config.slippage_bps);
            // Shares bought and not settled yet cannot be sold: the stop waits for them.
            let qty = match self.account.sellable_qty(&exit.symbol) {
                Some(settled) if settled < held.abs() => {
                    rejections.push(Rejection {
                        datetime: time,
                        symbol: exit.symbol.clone(),
                        wanted_qty: -held,
                        allowed_qty: settled.copysign(-held),
                        code: RejectCode::Unsettled,
                    });
                    settled
                }
                _ => held.abs(),
            };
            if qty <= 0.0 {
                continue;
            }
            let fee = self.account.fee(qty, price);
            self.order_seq += 1;
            self.fill_seq += 1;
            let fill = Fill {
                fill_id: sequence_id('F', self.fill_seq),
                client_id: sequence_id('O', self.order_seq),
                symbol: exit.symbol.clone(),
                side,
                qty,
                price,
                fee,
                timestamp: time,
                reason: exit.reason,
            };
            let effect =
                self.account
                    .apply_trade(&fill.symbol, fill.signed_qty(), fill.price, fill.fee);
            trades.push(TradeRow {
                pnl: effect.reduces.then(|| effect.net()),
                fill,
            });
            // An order decided on the previous bar must not reopen what the stop just closed.
            self.pending.retain(|order| order.symbol != exit.symbol);
            if let Some(risk) = self.risk.as_mut() {
                risk.stop_executed(time, &exit, price);
            }
        }
        self.sync_risk();
    }

    /// Starts the trading day `day` of the leg (the settlement of a `stock` account).
    pub(crate) fn begin_day(&mut self, day: NaiveDate) {
        self.account.begin_day(day);
    }

    /// Drops the orders that have not filled (the leg's last bar decides nothing).
    pub(crate) fn drop_pending(&mut self) {
        self.pending.clear();
    }

    /// The closes the leg last marked at, by symbol.
    pub(crate) fn last_closes(&self) -> &Prices {
        &self.last_close
    }

    /// The equity of the leg at its last closes.
    pub(crate) fn equity_now(&self) -> f64 {
        self.account.equity(&self.last_close)
    }

    /// The weight pipeline of the leg's risk engine on the raw weights of a decision (Spec 09,
    /// section 12.3, step 1). Without a risk engine the weights pass unchanged.
    pub(crate) fn allowed_weights(
        &mut self,
        raw: &BTreeMap<String, f64>,
    ) -> BTreeMap<String, Allowed> {
        match self.risk.as_mut() {
            Some(risk) => risk.decide(raw),
            None => raw
                .iter()
                .map(|(symbol, weight)| (symbol.clone(), (*weight, RuleCode::None)))
                .collect(),
        }
    }

    /// True while a breaker of the leg's risk engine has the leg flat (halted or paused).
    pub(crate) fn flat_by_breaker(&self) -> bool {
        self.risk
            .as_ref()
            .is_some_and(|risk| risk.state().halted || risk.state().paused)
    }

    /// Halts the leg: its next decisions are flat (the book's drawdown breaker).
    pub(crate) fn halt(&mut self) {
        if let Some(risk) = self.risk.as_mut() {
            risk.halt();
        }
    }

    /// Orders that take the leg to `allowed` (weights of the leg's equity), replacing any order
    /// that has not filled yet, and appends the decision rows.
    pub(crate) fn order_allowed(
        &mut self,
        input: &StepInput<'_>,
        allowed: &BTreeMap<String, Allowed>,
        rejections: &mut Vec<Rejection>,
        positions: &mut Vec<PositionRow>,
    ) {
        self.pending.clear();
        let closes = std::mem::take(&mut self.closes);
        self.order(input, &closes, allowed, rejections);
        self.position_rows(input, allowed, positions);
        self.closes = closes;
    }

    /// Orders that take `symbol` to `target_qty` contracts or shares (a hedge leg), replacing any
    /// order that has not filled yet, and appends the decision row. The rules of the reconciler
    /// apply: a change below the rebalance tolerance, below the minimum size or short on a profile
    /// that forbids it is reported and dropped; an exit is always allowed.
    pub(crate) fn order_target_qty(
        &mut self,
        input: &StepInput<'_>,
        symbol: &str,
        target_qty: f64,
        rule: RuleCode,
        rejections: &mut Vec<Rejection>,
        positions: &mut Vec<PositionRow>,
    ) {
        self.pending.clear();
        let closes = std::mem::take(&mut self.closes);
        let equity = self.account.equity(&closes).max(0.0);
        let held = self.account.position_qty(symbol);
        let mut intents = Vec::new();
        let mut weight = 0.0;
        if let Some(&price) = closes.get(symbol).filter(|p| p.is_finite() && **p > 0.0) {
            if equity > 0.0 {
                weight = target_qty * price / equity;
            }
            let rules = self.rules.get(symbol);
            let delta = target_qty - held;
            let reject = |wanted: f64, code: RejectCode| Rejection {
                datetime: input.time,
                symbol: symbol.to_owned(),
                wanted_qty: wanted,
                allowed_qty: 0.0,
                code,
            };
            let exit_all = target_qty == 0.0 && held != 0.0;
            if delta == 0.0 {
                // Nothing to trade.
            } else if !exit_all
                && delta.abs() * price < self.config.rebalance_tolerance_pct * equity
            {
                rejections.push(reject(delta, RejectCode::BelowTolerance));
            } else if !exit_all && delta.abs() < rules.min_qty {
                rejections.push(reject(delta, RejectCode::BelowMinQty));
            } else if !exit_all && delta.abs() * price < rules.min_notional {
                rejections.push(reject(delta, RejectCode::BelowMinNotional));
            } else if target_qty < 0.0 && !self.account.profile().allow_short {
                rejections.push(reject(delta, RejectCode::NoShort));
            } else {
                intents.push(OrderIntent {
                    symbol: symbol.to_owned(),
                    delta_qty: delta,
                    reason: ReasonCode::Rebalance,
                });
            }
        } else if held != 0.0 {
            rejections.push(Rejection {
                datetime: input.time,
                symbol: symbol.to_owned(),
                wanted_qty: -held,
                allowed_qty: 0.0,
                code: RejectCode::NoPrice,
            });
        }
        self.enqueue(input.time, &closes, intents);
        let allowed: BTreeMap<String, Allowed> =
            [(symbol.to_owned(), (weight, rule))].into_iter().collect();
        self.position_rows(input, &allowed, positions);
        self.closes = closes;
    }

    /// A position held across the end of a contract (Spec 10, section 13.4): it closes at the old
    /// contract's last mark; when `reopen` is true it opens again on the new contract at this bar's
    /// fill price, with fees and slippage on both trades. The jump between the two contracts is
    /// never booked: the position is settled at its last mark before it closes, and the new one
    /// starts at its own fill price. The event is `ROLL` or, without `reopen`, `EXPIRY_CLOSE`.
    #[allow(
        clippy::too_many_arguments,
        reason = "one roll names its symbol, bar, contracts and rows"
    )]
    pub(crate) fn roll_position(
        &mut self,
        time: DateTimeNs,
        symbol: &str,
        bar: &Bar,
        reopen: bool,
        contracts: (&str, &str),
        trades: &mut Vec<TradeRow>,
        rejections: &mut Vec<Rejection>,
    ) {
        let held = self.account.position_qty(symbol);
        let Some(&last_mark) = self.last_close.get(symbol).filter(|_| held != 0.0) else {
            return;
        };
        let closed_at = self.last_close_time.get(symbol).copied().unwrap_or(time);
        let (close_side, open_side) = if held > 0.0 {
            (OrderSide::Sell, OrderSide::Buy)
        } else {
            (OrderSide::Buy, OrderSide::Sell)
        };
        let qty = held.abs();
        let close_price = slipped_price(last_mark, close_side, self.config.slippage_bps);
        self.fill_now(symbol, close_side, qty, close_price, closed_at, trades);
        let (from, to) = contracts;
        if !reopen {
            self.notes.push(serde_json::json!({
                "type": "EXPIRY_CLOSE",
                (crate::schema::COL_DATETIME): crate::panel::format_ns(time),
                (crate::schema::COL_SYMBOL): symbol,
                "contract": from,
                "qty": held,
            }));
            self.sync_risk();
            return;
        }
        let reference = crate::sim::fills::reference_price(bar, self.config.fill_at);
        let open_price = slipped_price(reference, open_side, self.config.slippage_bps);
        let mut open_qty = qty;
        let limit = self
            .account
            .fill_limit(symbol, open_side, qty, open_price, &self.last_close);
        if let Some(limit) = limit {
            let lot = self.rules.get(symbol).lot_size;
            let allowed = round_toward_zero(limit.max_qty, lot);
            if open_qty > allowed {
                rejections.push(Rejection {
                    datetime: time,
                    symbol: symbol.to_owned(),
                    wanted_qty: held,
                    allowed_qty: allowed.copysign(held),
                    code: limit.code,
                });
                open_qty = allowed;
            }
        }
        if open_qty > 0.0 {
            self.fill_now(symbol, open_side, open_qty, open_price, time, trades);
        }
        self.notes.push(serde_json::json!({
            "type": "ROLL",
            (crate::schema::COL_DATETIME): crate::panel::format_ns(time),
            (crate::schema::COL_SYMBOL): symbol,
            "from": from,
            "to": to,
            "qty": open_qty.copysign(held),
        }));
        self.sync_risk();
    }

    /// Executes a fill at once, outside the pending orders (a roll).
    fn fill_now(
        &mut self,
        symbol: &str,
        side: OrderSide,
        qty: f64,
        price: f64,
        time: DateTimeNs,
        trades: &mut Vec<TradeRow>,
    ) {
        self.order_seq += 1;
        self.fill_seq += 1;
        let fill = Fill {
            fill_id: sequence_id('F', self.fill_seq),
            client_id: sequence_id('O', self.order_seq),
            symbol: symbol.to_owned(),
            side,
            qty,
            price,
            fee: self.account.fee(qty, price),
            timestamp: time,
            reason: ReasonCode::Rebalance,
        };
        let effect =
            self.account
                .apply_trade(&fill.symbol, fill.signed_qty(), fill.price, fill.fee);
        trades.push(TradeRow {
            pnl: effect.reduces.then(|| effect.net()),
            fill,
        });
    }

    fn equity_row(&mut self, time: DateTimeNs) -> EquityRow {
        let prices = &self.last_close;
        let positions_value = self.account.positions_value(prices);
        // `SimAccount::equity` is `cash + positions_value`; the sum is not computed twice.
        let equity = self.account.cash() + positions_value;
        let gross = self.account.gross(prices);
        let net = self.account.net(prices);
        self.peak_equity = self.peak_equity.max(equity);
        let share = |x: f64| if equity > 0.0 { x / equity } else { 0.0 };
        EquityRow {
            datetime: time,
            cash: self.account.cash(),
            positions_value,
            equity,
            drawdown: if self.peak_equity > 0.0 {
                equity / self.peak_equity - 1.0
            } else {
                0.0
            },
            gross_exposure: share(gross),
            net_exposure: share(net),
        }
    }

    /// Executes and clears the pending orders against this bar.
    fn execute_pending(
        &mut self,
        input: &StepInput<'_>,
        trades: &mut Vec<TradeRow>,
        rejections: &mut Vec<Rejection>,
    ) {
        let orders = std::mem::take(&mut self.pending);
        let mut filled: BTreeMap<String, f64> = BTreeMap::new();
        for order in orders {
            let already = filled.get(&order.symbol).copied().unwrap_or(0.0);
            let plan = {
                let env = FillEnv {
                    time: input.time,
                    config: &self.config,
                    rules: self.rules.get(&order.symbol),
                    account: &self.account,
                    prices: &self.last_close,
                };
                plan_fill(&env, &order, input.bars.get(&order.symbol), already)
            };
            rejections.extend(plan.rejections);
            if plan.qty <= 0.0 {
                continue;
            }
            self.fill_seq += 1;
            let side = if order.delta_qty > 0.0 {
                OrderSide::Buy
            } else {
                OrderSide::Sell
            };
            let fill = Fill {
                fill_id: sequence_id('F', self.fill_seq),
                client_id: order.client_id.clone(),
                symbol: order.symbol.clone(),
                side,
                qty: plan.qty,
                price: plan.price,
                fee: plan.fee,
                timestamp: input.time,
                reason: order.reason,
            };
            let effect =
                self.account
                    .apply_trade(&fill.symbol, fill.signed_qty(), fill.price, fill.fee);
            *filled.entry(order.symbol).or_insert(0.0) += plan.qty;
            trades.push(TradeRow {
                pnl: effect.reduces.then(|| effect.net()),
                fill,
            });
        }
    }

    /// Step 6: weight pipeline, reconciler, pending orders and positions-frame rows.
    fn decide(
        &mut self,
        input: &StepInput<'_>,
        closes: &Prices,
        rejections: &mut Vec<Rejection>,
        positions: &mut Vec<PositionRow>,
    ) {
        let decided = match self.risk.as_mut() {
            Some(risk) => Decided::Risk(risk.decide(input.raw_weights)),
            None => Decided::Pipeline(self.pipeline.apply(
                input.time,
                input.raw_weights,
                self.account.inner(),
                closes,
            )),
        };
        match &decided {
            Decided::Risk(allowed) => self.order(input, closes, allowed, rejections),
            Decided::Pipeline(allowed) => self.order(input, closes, allowed, rejections),
        }
        match &decided {
            Decided::Risk(allowed) => self.position_rows(input, allowed, positions),
            Decided::Pipeline(allowed) => self.position_rows(input, allowed, positions),
        }
    }

    /// The reconciler on the allowed weights, then the order limits and the pending orders.
    fn order<T: AsTarget>(
        &mut self,
        input: &StepInput<'_>,
        closes: &Prices,
        allowed: &BTreeMap<String, T>,
        rejections: &mut Vec<Rejection>,
    ) {
        let mut targets = std::mem::take(&mut self.targets);
        refill(
            &mut targets,
            allowed.iter().map(|(s, t)| (s.as_str(), t.target().weight)),
        );
        let settings = ReconcileConfig {
            rebalance_tolerance_pct: self.config.rebalance_tolerance_pct,
            cash_buffer_pct: self.config.cash_buffer_pct,
        };
        let intents = reconcile_with(
            &targets,
            closes,
            &self.account,
            &self.rules,
            &settings,
            input.time,
            &mut self.scratch,
            rejections,
        );
        self.targets = targets;
        self.enqueue(input.time, closes, intents);
    }

    /// Turns the intents of a decision into pending orders, after the order limits.
    fn enqueue(&mut self, time: DateTimeNs, closes: &Prices, intents: Vec<OrderIntent>) {
        let intents = self.apply_order_limits(time, closes, intents);
        for intent in intents {
            let Some(&decision_price) = closes.get(&intent.symbol) else {
                continue;
            };
            self.order_seq += 1;
            let held = self.account.position_qty(&intent.symbol);
            let closing = held != 0.0 && (held > 0.0) != (intent.delta_qty > 0.0);
            let reason = match self.risk.as_ref() {
                Some(risk) if closing => risk.exit_reason(&intent.symbol).unwrap_or(intent.reason),
                _ => intent.reason,
            };
            self.pending.push(PendingOrder {
                client_id: sequence_id('O', self.order_seq),
                symbol: intent.symbol,
                delta_qty: intent.delta_qty,
                reason,
                decision_price,
            });
        }
        if let Some(risk) = self.risk.as_mut() {
            risk.finish_decision();
        }
    }

    /// The positions-frame rows of a decision.
    fn position_rows<T: AsTarget>(
        &self,
        input: &StepInput<'_>,
        allowed: &BTreeMap<String, T>,
        positions: &mut Vec<PositionRow>,
    ) {
        let universe = sorted_union(
            sorted_union(
                input.raw_weights.keys().map(String::as_str),
                allowed.keys().map(String::as_str),
            ),
            self.account.positions().keys().map(String::as_str),
        );
        // `universe` is sorted, so each map is read by one forward walk instead of a search.
        let mut last_close = Cursor::new(&self.last_close);
        let mut last_close_time = Cursor::new(&self.last_close_time);
        let mut allowed = Cursor::new(allowed);
        let mut raw = Cursor::new(input.raw_weights);
        positions.reserve(universe.len());
        for symbol in universe {
            let (Some(&price), Some(&price_time)) =
                (last_close.get(symbol), last_close_time.get(symbol))
            else {
                continue;
            };
            let none = TargetWeight {
                weight: 0.0,
                rule: RuleCode::None,
            };
            let target = allowed.get(symbol).map_or(none, AsTarget::target);
            positions.push(PositionRow {
                datetime: input.time,
                symbol: symbol.to_owned(),
                raw_weight: raw.get(symbol).copied().unwrap_or(0.0),
                target_weight: target.weight,
                price,
                price_time,
                rule: target.rule,
            });
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::metrics::{BarStat, MetricsInput, TradeStat};
    use serde_json::json;

    fn profile() -> Arc<MarketProfile> {
        Arc::new(
            MarketProfile::from_dict(&json!({
                "market_id": "t", "currency": "USDT", "timezone": "UTC",
                "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
                "allow_short": false, "lot_size": 0.01, "min_notional": 5.0,
                "taker_fee_bps": 10.0
            }))
            .unwrap(),
        )
    }

    fn simulator(config: &BacktestConfig) -> Simulator {
        let p = profile();
        let rules = SymbolRules::from_profile(&p);
        Simulator::new(p, config, 1.0, rules, Box::new(PassThrough)).unwrap()
    }

    fn bar(open: f64, close: f64) -> Bar {
        Bar {
            open,
            high: open.max(close),
            low: open.min(close),
            close,
            volume: 1e9,
        }
    }

    fn weights(pairs: &[(&str, f64)]) -> BTreeMap<String, f64> {
        pairs.iter().map(|(s, w)| ((*s).to_owned(), *w)).collect()
    }

    fn bars(pairs: &[(&str, Bar)]) -> BTreeMap<String, Bar> {
        pairs.iter().map(|(s, b)| ((*s).to_owned(), *b)).collect()
    }

    fn zero_slippage() -> BacktestConfig {
        BacktestConfig {
            slippage_bps: 0.0,
            ..BacktestConfig::default()
        }
    }

    #[test]
    fn the_first_bar_decides_and_the_second_fills_at_its_open() {
        let mut sim = simulator(&zero_slippage());
        let w = weights(&[("A", 1.0)]);
        let t0 = bars(&[("A", bar(100.0, 100.0))]);
        let out0 = sim.step(&StepInput {
            time: 1,
            bars: &t0,
            raw_weights: &w,
            last: false,
        });
        assert!(out0.trades.is_empty());
        assert_eq!(out0.equity.equity, 10_000.0);
        assert_eq!(sim.pending().len(), 1);
        // 10_000 * 0.998 / (100 * 1.001) = 99.70
        assert!((sim.pending()[0].delta_qty - 99.70).abs() < 1e-9);

        let t1 = bars(&[("A", bar(102.0, 110.0))]);
        let out1 = sim.step(&StepInput {
            time: 2,
            bars: &t1,
            raw_weights: &w,
            last: true,
        });
        assert_eq!(out1.trades.len(), 1);
        let fill = &out1.trades[0].fill;
        assert_eq!(fill.timestamp, 2);
        assert_eq!(fill.price, 102.0);
        // The bar gapped up from the decision price of 100, so the affordability check cuts the
        // quantity: 9_980 / (102 * 1.001) = 97.74 after rounding down to the lot.
        assert!((fill.qty - 97.74).abs() < 1e-9);
        assert!((fill.fee - 97.74 * 102.0 * 0.001).abs() < 1e-9);
        assert_eq!(out1.rejections[0].code, crate::types::RejectCode::NoCash);
        assert_eq!(fill.fill_id, "F000001");
        assert_eq!(fill.client_id, "O000001");
        assert!(out1.trades[0].pnl.is_none());
        assert!(sim.pending().is_empty(), "the last bar decides nothing");
        assert!(out1.positions.is_empty());
    }

    #[test]
    fn next_close_fills_at_the_close_of_the_following_bar() {
        let config = BacktestConfig {
            fill_at: FillAt::NextClose,
            slippage_bps: 0.0,
            ..BacktestConfig::default()
        };
        let mut sim = simulator(&config);
        let w = weights(&[("A", 1.0)]);
        sim.step(&StepInput {
            time: 1,
            bars: &bars(&[("A", bar(100.0, 100.0))]),
            raw_weights: &w,
            last: false,
        });
        let out = sim.step(&StepInput {
            time: 2,
            bars: &bars(&[("A", bar(90.0, 110.0))]),
            raw_weights: &w,
            last: true,
        });
        assert_eq!(out.trades[0].fill.price, 110.0);
    }

    #[test]
    fn the_equity_row_marks_to_the_close_and_tracks_drawdown() {
        let mut sim = simulator(&zero_slippage());
        let w = weights(&[("A", 1.0)]);
        sim.step(&StepInput {
            time: 1,
            bars: &bars(&[("A", bar(100.0, 100.0))]),
            raw_weights: &w,
            last: false,
        });
        let out = sim.step(&StepInput {
            time: 2,
            bars: &bars(&[("A", bar(100.0, 90.0))]),
            raw_weights: &w,
            last: false,
        });
        let e = out.equity;
        // 99.70 bought at 100 with fee 9.97, valued at 90
        let cash = 10_000.0 - 99.70 * 100.0 - 9.97;
        assert!((e.cash - cash).abs() < 1e-9);
        assert!((e.positions_value - 99.70 * 90.0).abs() < 1e-9);
        assert!((e.equity - (cash + 99.70 * 90.0)).abs() < 1e-9);
        assert!(e.drawdown < 0.0);
        assert!((e.drawdown - (e.equity / 10_000.0 - 1.0)).abs() < 1e-12);
        assert!(e.gross_exposure > 0.8 && e.gross_exposure < 1.0);
    }

    #[test]
    fn a_decision_never_fills_on_its_own_bar() {
        let mut sim = simulator(&zero_slippage());
        let out = sim.step(&StepInput {
            time: 1,
            bars: &bars(&[("A", bar(100.0, 100.0))]),
            raw_weights: &weights(&[("A", 1.0)]),
            last: false,
        });
        assert!(out.trades.is_empty());
    }

    #[test]
    fn positions_rows_carry_price_and_the_time_it_comes_from() {
        let mut sim = simulator(&zero_slippage());
        let w = weights(&[("A", 0.5), ("B", 0.5)]);
        let b = bars(&[("A", bar(10.0, 10.0)), ("B", bar(20.0, 20.0))]);
        let out = sim.step(&StepInput {
            time: 5,
            bars: &b,
            raw_weights: &w,
            last: false,
        });
        assert_eq!(out.positions.len(), 2);
        for row in &out.positions {
            assert_eq!(row.datetime, 5);
            assert!(row.price_time <= row.datetime);
            assert_eq!(row.rule, RuleCode::None);
        }
        assert_eq!(out.positions[0].symbol, "A");
        assert_eq!(out.positions[0].price, 10.0);
    }

    #[test]
    fn a_symbol_without_a_bar_is_valued_at_its_last_close_and_skipped_for_fills() {
        let mut sim = simulator(&zero_slippage());
        let w = weights(&[("A", 1.0)]);
        sim.step(&StepInput {
            time: 1,
            bars: &bars(&[("A", bar(100.0, 100.0))]),
            raw_weights: &w,
            last: false,
        });
        sim.step(&StepInput {
            time: 2,
            bars: &bars(&[("A", bar(100.0, 120.0))]),
            raw_weights: &w,
            last: false,
        });
        // A has no bar on time 3
        let out = sim.step(&StepInput {
            time: 3,
            bars: &BTreeMap::new(),
            raw_weights: &BTreeMap::new(),
            last: false,
        });
        assert!((out.equity.positions_value - 99.70 * 120.0).abs() < 1e-9);
        assert!(out
            .rejections
            .iter()
            .any(|r| r.code == crate::types::RejectCode::NoPrice));
        assert!(out.trades.is_empty());
    }

    #[test]
    fn refill_gives_the_map_collect_would_build() {
        let collect = |items: &[(&str, f64)]| -> BTreeMap<String, f64> {
            items.iter().map(|(s, v)| ((*s).to_owned(), *v)).collect()
        };
        let mut map = BTreeMap::new();
        let steps: [&[(&str, f64)]; 6] = [
            &[("A", 1.0), ("B", 2.0)],
            &[("A", 3.0), ("B", 4.0)],
            &[("A", 5.0)],
            &[("A", 6.0), ("C", 7.0)],
            &[("C", 8.0), ("A", 9.0), ("C", 10.0)],
            &[],
        ];
        for items in steps {
            refill(&mut map, items.iter().copied());
            assert_eq!(map, collect(items), "after {items:?}");
        }
    }

    #[test]
    fn refill_rebuilds_the_map_when_as_many_symbols_are_different_ones() {
        let mut map = BTreeMap::new();
        refill(&mut map, [("A", 1.0), ("B", 2.0)].into_iter());
        // Two entries every time: only the symbols, or their order, change.
        let steps = [
            [("A", 3.0), ("C", 4.0)],
            [("B", 5.0), ("C", 6.0)],
            [("C", 7.0), ("B", 8.0)],
        ];
        for items in steps {
            refill(&mut map, items.into_iter());
            let want: BTreeMap<String, f64> =
                items.iter().map(|(s, v)| ((*s).to_owned(), *v)).collect();
            assert_eq!(map, want, "after {items:?}");
        }
    }

    /// Every subset of five keys, as sorted lists without repeats.
    fn key_sets() -> Vec<Vec<&'static str>> {
        let keys = ["A", "AB", "B", "C", "D"];
        (0..32u32)
            .map(|mask| {
                keys.iter()
                    .enumerate()
                    .filter(|(i, _)| mask & (1 << i) != 0)
                    .map(|(_, k)| *k)
                    .collect()
            })
            .collect()
    }

    fn numbered(keys: &[&str], base: f64) -> BTreeMap<String, f64> {
        keys.iter()
            .enumerate()
            .map(|(i, k)| ((*k).to_owned(), base + i as f64))
            .collect()
    }

    #[test]
    fn sorted_union_is_sort_and_dedup_of_both() {
        for a in key_sets() {
            for b in key_sets() {
                let mut want: Vec<&str> = a.iter().chain(&b).copied().collect();
                want.sort_unstable();
                want.dedup();
                assert_eq!(sorted_union(a.iter().copied(), b.iter().copied()), want);
            }
        }
    }

    #[test]
    fn assign_sorted_is_a_loop_of_insert() {
        for old in key_sets() {
            for new in key_sets() {
                let mut want = numbered(&old, 0.0);
                let items = numbered(&new, 100.0);
                for (k, v) in &items {
                    want.insert(k.clone(), *v);
                }
                let mut got = numbered(&old, 0.0);
                assign_sorted(&mut got, items.iter().map(|(k, v)| (k, *v)));
                assert_eq!(got, want, "{old:?} then {new:?}");
            }
        }
    }

    #[test]
    fn cursor_reads_what_get_reads() {
        for keys in key_sets() {
            let map = numbered(&keys, 0.0);
            for asked in key_sets() {
                let mut cursor = Cursor::new(&map);
                for key in &asked {
                    assert_eq!(cursor.get(key), map.get(*key), "{keys:?} at {key}");
                }
            }
        }
    }

    #[test]
    fn a_symbol_that_loses_its_bar_has_no_close_on_the_next_bar() {
        let mut sim = simulator(&zero_slippage());
        let w = weights(&[("A", 0.4), ("B", 0.4)]);
        let both = bars(&[("A", bar(100.0, 100.0)), ("B", bar(50.0, 50.0))]);
        for time in 1..=2 {
            sim.step(&StepInput {
                time,
                bars: &both,
                raw_weights: &w,
                last: false,
            });
        }
        assert!(sim.account().position_qty("B") > 0.0);
        let out = sim.step(&StepInput {
            time: 3,
            bars: &bars(&[("A", bar(100.0, 100.0))]),
            raw_weights: &w,
            last: false,
        });
        let no_price: Vec<&str> = out
            .rejections
            .iter()
            .filter(|r| r.code == crate::types::RejectCode::NoPrice)
            .map(|r| r.symbol.as_str())
            .collect();
        assert_eq!(no_price, ["B"], "B is held and has no close on bar 3");
        let b_row = out.positions.iter().find(|p| p.symbol == "B").unwrap();
        assert_eq!(b_row.price_time, 2, "B is valued at its bar-2 close");
    }

    #[test]
    fn order_limits_reduce_and_drop_orders() {
        let mut sim = simulator(&zero_slippage()).with_order_limits(OrderLimits {
            max_order_value: Some(1_000.0),
            max_orders_per_bar: Some(1),
        });
        let w = weights(&[("A", 0.5), ("B", 0.5)]);
        let t0 = bars(&[("A", bar(100.0, 100.0)), ("B", bar(50.0, 50.0))]);
        sim.step(&StepInput {
            time: 1,
            bars: &t0,
            raw_weights: &w,
            last: false,
        });
        assert_eq!(sim.pending().len(), 1, "one order per bar");
        let first = &sim.pending()[0];
        assert!(
            first.delta_qty * 100.0 <= 1_000.0 + 1e-9 || first.delta_qty * 50.0 <= 1_000.0 + 1e-9
        );
        let events = sim.take_risk_events();
        assert!(events.iter().any(|e| e["type"] == "ORDER_REDUCED"));
        assert!(events.iter().any(|e| e["type"] == "ORDER_LIMIT"));
    }

    #[test]
    fn sequence_id_is_the_format_it_replaces() {
        let numbers = [
            0,
            1,
            9,
            10,
            99_999,
            999_999,
            1_000_000,
            123_456_789,
            u64::MAX,
        ];
        for n in numbers {
            assert_eq!(sequence_id('F', n), format!("F{n:06}"));
            assert_eq!(sequence_id('O', n), format!("O{n:06}"));
        }
    }

    #[test]
    fn step_into_appends_what_step_returns() {
        let mut by_step = simulator(&zero_slippage());
        let mut by_rows = simulator(&zero_slippage());
        let mut trades = Vec::new();
        let mut rejections = Vec::new();
        let mut positions = Vec::new();
        let mut want = (Vec::new(), Vec::new(), Vec::new());
        for time in 1..=6 {
            let price = 100.0 + time as f64;
            let w = weights(&[("A", 0.3 * (time % 3) as f64), ("B", 0.2), ("C", 0.1)]);
            let mut quotes = vec![("A", bar(price, price + 1.0)), ("C", bar(10.0, 10.5))];
            if time % 2 == 0 {
                quotes.push(("B", bar(50.0, 49.0)));
            }
            let b = bars(&quotes);
            let input = StepInput {
                time,
                bars: &b,
                raw_weights: &w,
                last: time == 6,
            };
            let out = by_step.step(&input);
            let row = by_rows.step_into(
                &input,
                StepRows {
                    trades: &mut trades,
                    rejections: &mut rejections,
                    positions: &mut positions,
                },
            );
            assert_eq!(row, out.equity);
            want.0.extend(out.trades);
            want.1.extend(out.rejections);
            want.2.extend(out.positions);
        }
        assert!(!trades.is_empty());
        assert_eq!((trades, rejections, positions), want);
    }

    /// `Metrics::compute` of every equity row and fill that `step` returned.
    fn metrics_of(sim: &Simulator, rows: &[EquityRow], trades: &[TradeRow]) -> Metrics {
        let bars: Vec<BarStat> = rows.iter().map(BarStat::from).collect();
        let fills: Vec<TradeStat> = trades.iter().map(TradeStat::from).collect();
        let profile = sim.account().profile();
        Metrics::compute(&MetricsInput::new(
            sim.config.initial_cash,
            sim.config.risk_free_rate,
            profile.trading_days_per_year,
            &profile.timezone,
            &bars,
            &fills,
            sim.account().fees_paid(),
        ))
    }

    /// Steps `count` bars six hours apart, buying and selling in turn, and returns what `step`
    /// returned.
    fn trade(sim: &mut Simulator, count: i64) -> (Vec<EquityRow>, Vec<TradeRow>) {
        const SIX_HOURS: i64 = 6 * 3_600_000_000_000;
        let mut rows = Vec::new();
        let mut trades = Vec::new();
        for n in 1..=count {
            let price = 100.0 + f64::from(u8::try_from(n % 7).unwrap()) * 1.3;
            let out = sim.step(&StepInput {
                time: n * SIX_HOURS,
                bars: &bars(&[("A", bar(price, price + 0.7))]),
                raw_weights: &weights(&[("A", if n % 5 < 3 { 0.9 } else { 0.0 })]),
                last: false,
            });
            rows.push(out.equity);
            trades.extend(out.trades);
        }
        (rows, trades)
    }

    #[test]
    fn the_metrics_after_n_steps_are_those_of_the_same_ledger() {
        // 1, 5 and 120 bars: part of a day, two days, and more than the 20 daily returns of the
        // ratios.
        for count in [1, 5, 120] {
            let mut sim = simulator(&BacktestConfig::default());
            let (rows, trades) = trade(&mut sim, count);
            let metrics = sim.metrics();
            assert_eq!(metrics, metrics_of(&sim, &rows, &trades), "{count} bars");
            if count == 120 {
                assert!(metrics.get("sharpe_ratio").is_some());
                assert!(metrics.get("turnover").unwrap() > 0.0);
                assert!(metrics.get("round_trips").unwrap() > 0.0);
            }
        }
    }

    #[test]
    fn fewer_than_20_daily_returns_give_no_sharpe() {
        let mut sim = simulator(&BacktestConfig::default());
        // 19 days of four bars.
        trade(&mut sim, 76);
        let metrics = sim.metrics();
        assert_eq!(metrics.get("sharpe_ratio"), None);
        assert!(metrics.get("total_return").is_some());
        assert!(metrics.get("max_drawdown").is_some());
    }

    #[test]
    fn the_equity_row_holds_the_account_equity() {
        let mut sim = simulator(&zero_slippage());
        let w = weights(&[("A", 0.5), ("B", 0.4)]);
        for time in 1..=4 {
            let price = 100.0 + 0.37 * time as f64;
            let b = bars(&[("A", bar(price, price * 1.01)), ("B", bar(50.0, 50.3))]);
            let out = sim.step(&StepInput {
                time,
                bars: &b,
                raw_weights: &w,
                last: false,
            });
            let equity = sim.account().equity(&sim.last_close);
            assert_eq!(out.equity.equity.to_bits(), equity.to_bits());
        }
    }
}
