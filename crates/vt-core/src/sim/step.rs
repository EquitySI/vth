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

use crate::account::{Account, Prices};
use crate::error::VtResult;
use crate::profile::MarketProfile;
use crate::reconciler::{reconcile, round_toward_zero, ReconcileConfig};
use crate::risk::engine::RiskEngine;
use crate::risk::stops::RiskBar;
use crate::rules::SymbolRules;
use crate::sim::config::BacktestConfig;
use crate::sim::fills::{plan_fill, slipped_price, Bar, FillEnv, PendingOrder};
use crate::sim::result::{EquityRow, PositionRow, TradeRow};
use crate::sim_account::SimAccount;
use crate::types::{DateTimeNs, Fill, FillAt, OrderIntent, OrderSide, Rejection, RuleCode};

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
    account: SimAccount,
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
        let account = SimAccount::new(
            profile,
            config.initial_cash,
            Some(max_leverage),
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

    /// The simulated account.
    pub fn account(&self) -> &SimAccount {
        &self.account
    }

    /// Orders decided on the previous bar and not yet executed.
    pub fn pending(&self) -> &[PendingOrder] {
        &self.pending
    }

    /// Runs steps 1 to 6 for one bar time.
    pub fn step(&mut self, input: &StepInput<'_>) -> StepOutput {
        let mut trades = Vec::new();
        let mut rejections = Vec::new();

        if self.config.fill_at == FillAt::NextOpen {
            self.execute_pending(input, &mut trades, &mut rejections);
            self.sync_risk();
        }
        self.run_stops(input, &mut trades);
        if self.config.fill_at == FillAt::NextClose {
            self.execute_pending(input, &mut trades, &mut rejections);
            self.sync_risk();
        }

        let closes: Prices = input
            .bars
            .iter()
            .map(|(symbol, bar)| (symbol.clone(), bar.close))
            .collect();
        self.account.mark(&closes);
        for (symbol, price) in &closes {
            self.last_close.insert(symbol.clone(), *price);
            self.last_close_time.insert(symbol.clone(), input.time);
        }
        let equity = self.equity_row(input.time);
        if let Some(risk) = self.risk.as_mut() {
            let bars = risk_bars(input.bars);
            risk.on_bar_close(input.time, &bars, equity.equity);
        }

        let mut positions = Vec::new();
        if input.last {
            self.pending.clear();
        } else {
            self.decide(input, &closes, &mut rejections, &mut positions);
        }
        StepOutput {
            equity,
            trades,
            rejections,
            positions,
        }
    }

    /// Aligns the risk engine's position memory with the account after fills.
    fn sync_risk(&mut self) {
        if let Some(risk) = self.risk.as_mut() {
            risk.sync_positions(self.account.positions());
        }
    }

    /// Step 2: closes the positions whose stop or target this bar crossed (`INTRABAR` model).
    fn run_stops(&mut self, input: &StepInput<'_>, trades: &mut Vec<TradeRow>) {
        let exits = match self.risk.as_ref() {
            Some(risk) => risk.intrabar_exits(&risk_bars(input.bars)),
            None => return,
        };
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
            let qty = held.abs();
            let fee = self.account.profile().taker_fee(qty * price);
            self.order_seq += 1;
            self.fill_seq += 1;
            let fill = Fill {
                fill_id: format!("F{:06}", self.fill_seq),
                client_id: format!("O{:06}", self.order_seq),
                symbol: exit.symbol.clone(),
                side,
                qty,
                price,
                fee,
                timestamp: input.time,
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
                risk.stop_executed(input.time, &exit, price);
            }
        }
        self.sync_risk();
    }

    fn equity_row(&mut self, time: DateTimeNs) -> EquityRow {
        let prices = &self.last_close;
        let equity = self.account.equity(prices);
        let positions_value = self.account.positions_value(prices);
        let gross = self.account.gross(prices);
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
            net_exposure: share(positions_value),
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
                fill_id: format!("F{:06}", self.fill_seq),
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
        let allowed = match self.risk.as_mut() {
            Some(risk) => risk
                .decide(input.raw_weights)
                .into_iter()
                .map(|(symbol, (weight, rule))| (symbol, TargetWeight { weight, rule }))
                .collect(),
            None => self
                .pipeline
                .apply(input.time, input.raw_weights, &self.account, closes),
        };
        let targets: BTreeMap<String, f64> = allowed
            .iter()
            .map(|(symbol, t)| (symbol.clone(), t.weight))
            .collect();
        let settings = ReconcileConfig {
            rebalance_tolerance_pct: self.config.rebalance_tolerance_pct,
            cash_buffer_pct: self.config.cash_buffer_pct,
        };
        let (intents, rejected) = reconcile(
            &targets,
            closes,
            &self.account,
            &self.rules,
            &settings,
            input.time,
        );
        rejections.extend(rejected);
        let intents = self.apply_order_limits(input.time, closes, intents);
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
                client_id: format!("O{:06}", self.order_seq),
                symbol: intent.symbol,
                delta_qty: intent.delta_qty,
                reason,
                decision_price,
            });
        }
        if let Some(risk) = self.risk.as_mut() {
            risk.finish_decision();
        }

        let mut universe: Vec<&str> = input.raw_weights.keys().map(String::as_str).collect();
        universe.extend(allowed.keys().map(String::as_str));
        universe.extend(self.account.positions().keys().map(String::as_str));
        universe.sort_unstable();
        universe.dedup();
        for symbol in universe {
            let (Some(&price), Some(&price_time)) = (
                self.last_close.get(symbol),
                self.last_close_time.get(symbol),
            ) else {
                continue;
            };
            let target = allowed.get(symbol).copied().unwrap_or(TargetWeight {
                weight: 0.0,
                rule: RuleCode::None,
            });
            positions.push(PositionRow {
                datetime: input.time,
                symbol: symbol.to_owned(),
                raw_weight: input.raw_weights.get(symbol).copied().unwrap_or(0.0),
                target_weight: target.weight,
                price,
                price_time,
                rule: target.rule,
            });
        }
    }
}

/// The raw prices of every bar of this time, as the risk engine reads them.
fn risk_bars(bars: &BTreeMap<String, Bar>) -> BTreeMap<String, RiskBar> {
    bars.iter()
        .map(|(symbol, bar)| {
            let converted = RiskBar {
                open: bar.open,
                high: bar.high,
                low: bar.low,
                close: bar.close,
            };
            (symbol.clone(), converted)
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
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
}
