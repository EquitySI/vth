//! `RiskEngine`: the stops, breakers and weight pipeline of one run, driven bar by bar.
//!
//! The simulator calls it at fixed points of a bar (Spec 10, section 4.2): after the open fills
//! (`sync_positions`), for intrabar stops (`intrabar_exits`, `stop_executed`), after the close
//! (`on_bar_close`) and when it decides (`decide`). The engine never touches the account; it
//! reads positions and tells the simulator what to close, so the same engine serves the
//! backtest and paper trading (Spec 15).

use std::collections::{BTreeMap, BTreeSet};

use chrono_tz::Tz;
use serde_json::{json, Value};

use crate::metrics::local_day;
use crate::panel::format_ns;
use crate::profile::MarketProfile;
use crate::risk::breakers::{self, Breaker};
use crate::risk::config::RiskConfig;
use crate::risk::state::{BlockState, PositionRiskState, RiskState};
use crate::risk::stops::{intrabar_hit, stop_levels, RiskBar};
use crate::risk::weights::{apply_weight_pipeline, Allowed};
use crate::schema::{COL_DATETIME, COL_SYMBOL};
use crate::sim_account::Position;
use crate::types::{DateTimeNs, PositionMode, ReasonCode, StopExecution};

/// Wilder's average true range of one symbol, available after `period` true ranges.
#[derive(Debug, Clone, Default)]
struct AtrTracker {
    previous_close: Option<f64>,
    count: u32,
    sum: f64,
    value: Option<f64>,
}

impl AtrTracker {
    fn update(&mut self, bar: &RiskBar, period: u32) {
        if let Some(previous) = self.previous_close {
            let range = (bar.high - bar.low)
                .max((bar.high - previous).abs())
                .max((bar.low - previous).abs());
            let p = f64::from(period);
            match self.value {
                Some(atr) => self.value = Some((atr * (p - 1.0) + range) / p),
                None => {
                    self.count += 1;
                    self.sum += range;
                    if self.count >= period {
                        self.value = Some(self.sum / p);
                    }
                }
            }
        }
        self.previous_close = Some(bar.close);
    }
}

/// A position that an intrabar stop closes.
#[derive(Debug, Clone, PartialEq)]
pub struct StopExit {
    /// Instrument symbol.
    pub symbol: String,
    /// Why the position closes.
    pub reason: ReasonCode,
    /// Exit price before slippage.
    pub price: f64,
    /// The level that was crossed.
    pub level: f64,
    /// Sign of the position that closes.
    pub sign: i8,
}

/// The risk controls of one run.
#[derive(Debug, Clone)]
pub struct RiskEngine {
    config: RiskConfig,
    mode: PositionMode,
    tz: Option<Tz>,
    sectors: BTreeMap<String, String>,
    state: RiskState,
    atr: BTreeMap<String, AtrTracker>,
    /// Symbols blocked on the current bar (their counter starts at the next bar).
    fresh: BTreeSet<String>,
    /// Reasons for the closing orders of the current decision.
    pending_reasons: BTreeMap<String, ReasonCode>,
    events: Vec<Value>,
}

impl RiskEngine {
    /// Creates the engine for an account that starts with `initial_cash`. `sectors` maps symbols
    /// to sectors and is only read by the sector cap.
    pub fn new(
        config: RiskConfig,
        profile: &MarketProfile,
        initial_cash: f64,
        sectors: BTreeMap<String, String>,
    ) -> RiskEngine {
        let mode = config.resolved_position_mode(profile);
        RiskEngine {
            config,
            mode,
            tz: profile.timezone.parse::<Tz>().ok(),
            sectors,
            state: RiskState::new(initial_cash),
            atr: BTreeMap::new(),
            fresh: BTreeSet::new(),
            pending_reasons: BTreeMap::new(),
            events: Vec::new(),
        }
    }

    /// The configuration.
    pub fn config(&self) -> &RiskConfig {
        &self.config
    }

    /// The mutable state, for inspection or persistence.
    pub fn state(&self) -> &RiskState {
        &self.state
    }

    /// Replaces the state with one saved earlier (paper trading restart).
    pub fn restore(&mut self, state: RiskState) {
        self.state = state;
    }

    /// Clears the halt after an operator decision (paper trading only).
    pub fn clear_halt(&mut self) {
        self.state.halted = false;
        self.state.peak_equity = self.state.last_equity;
    }

    /// Halts the account from outside: every decision from now on is flat, as after the drawdown
    /// breaker (a book's drawdown breaker, Spec 09, section 12.4). The caller records the event.
    pub fn halt(&mut self) {
        self.state.halted = true;
    }

    /// Takes the events recorded since the last call.
    pub fn take_events(&mut self) -> Vec<Value> {
        std::mem::take(&mut self.events)
    }

    /// True when any position stop is configured.
    fn has_stops(&self) -> bool {
        self.config.has_stops()
    }

    /// Aligns the tracked positions with the account after fills: new positions start with their
    /// average price as entry and best price, closed ones are forgotten.
    pub fn sync_positions(&mut self, held: &BTreeMap<String, Position>) {
        // Both maps are sorted (and `retain` visits in key order), so each side is read by one
        // forward walk; only symbols not tracked yet are inserted after the walk.
        let mut held_of = held.iter().peekable();
        self.state.positions.retain(|symbol, _| {
            while held_of.next_if(|(s, _)| *s < symbol).is_some() {}
            held_of
                .peek()
                .is_some_and(|(s, p)| *s == symbol && p.qty != 0.0)
        });
        let mut new_symbols = Vec::new();
        let mut tracked = self.state.positions.iter_mut().peekable();
        for (symbol, position) in held {
            if position.qty == 0.0 {
                continue;
            }
            let sign: i8 = if position.qty > 0.0 { 1 } else { -1 };
            let fresh = PositionRiskState {
                sign,
                entry_price: position.avg_price,
                best_price: position.avg_price,
                bars_held: 0,
            };
            while tracked.next_if(|(s, _)| *s < symbol).is_some() {}
            match tracked.peek_mut() {
                Some((s, state)) if *s == symbol => {
                    if state.sign == sign {
                        state.entry_price = position.avg_price;
                    } else {
                        **state = fresh;
                    }
                }
                _ => new_symbols.push((symbol, fresh)),
            }
        }
        for (symbol, fresh) in new_symbols {
            self.state.positions.insert(symbol.clone(), fresh);
        }
    }

    fn atr_of(&self, symbol: &str) -> Option<f64> {
        self.atr.get(symbol).and_then(|t| t.value)
    }

    /// Positions that an intrabar stop closes on this bar. Empty under `NEXT_BAR`.
    pub fn intrabar_exits(&self, bars: &BTreeMap<String, RiskBar>) -> Vec<StopExit> {
        if !self.has_stops() || self.config.stop_execution != StopExecution::Intrabar {
            return Vec::new();
        }
        let mut exits = Vec::new();
        for (symbol, position) in &self.state.positions {
            let Some(bar) = bars.get(symbol) else {
                continue;
            };
            let levels = stop_levels(&self.config, position, self.atr_of(symbol));
            if let Some(hit) = intrabar_hit(&levels, position.sign, bar) {
                exits.push(StopExit {
                    symbol: symbol.clone(),
                    reason: hit.reason,
                    price: hit.price,
                    level: hit.level,
                    sign: position.sign,
                });
            }
        }
        exits
    }

    fn block(&mut self, symbol: &str, sign: i8) {
        self.state.blocked.insert(
            symbol.to_owned(),
            BlockState {
                sign,
                bars_since_stop: 0,
                released_seen: false,
            },
        );
        self.fresh.insert(symbol.to_owned());
    }

    /// Records that the simulator closed the position of an intrabar stop: the symbol is blocked
    /// until the alpha lets go (Spec 09, section 4.5).
    pub fn stop_executed(&mut self, time: DateTimeNs, exit: &StopExit, fill_price: f64) {
        self.state.positions.remove(&exit.symbol);
        self.block(&exit.symbol, exit.sign);
        self.events.push(json!({
            "type": "STOP",
            "reason": exit.reason.as_str(),
            (COL_DATETIME): format_ns(time),
            (COL_SYMBOL): exit.symbol,
            "level": exit.level,
            "price": fill_price,
        }));
    }

    /// Bar close, after marking to market: next-bar stop detection, reference prices, ATR, block
    /// counters and the circuit breakers. `equity` is the account equity at this close.
    pub fn on_bar_close(
        &mut self,
        time: DateTimeNs,
        bars: &BTreeMap<String, RiskBar>,
        equity: f64,
    ) {
        if self.has_stops() && self.config.stop_execution == StopExecution::NextBar {
            self.detect_next_bar_stops(time, bars);
        }
        // The positions, `bars` and the trackers are sorted maps, so each is read by one forward
        // walk instead of a search per symbol.
        let mut bar_of = bars.iter().peekable();
        for (symbol, position) in &mut self.state.positions {
            while bar_of.next_if(|(s, _)| *s < symbol).is_some() {}
            if let Some((_, bar)) = bar_of.next_if(|(s, _)| *s == symbol) {
                position.best_price = if position.sign > 0 {
                    position.best_price.max(bar.high)
                } else {
                    position.best_price.min(bar.low)
                };
            }
            position.bars_held += 1;
        }
        let period = self.config.atr_stop_period;
        let mut new_symbols = Vec::new();
        let mut trackers = self.atr.iter_mut().peekable();
        for (symbol, bar) in bars {
            while trackers.next_if(|(s, _)| *s < symbol).is_some() {}
            match trackers.peek_mut() {
                Some((s, tracker)) if *s == symbol => tracker.update(bar, period),
                _ => new_symbols.push((symbol, bar)),
            }
        }
        for (symbol, bar) in new_symbols {
            self.atr
                .entry(symbol.clone())
                .or_default()
                .update(bar, period);
        }
        for (symbol, block) in &mut self.state.blocked {
            if !self.fresh.contains(symbol) {
                block.bars_since_stop += 1;
            }
        }
        self.fresh.clear();

        let day = local_day(time, self.tz);
        for trigger in breakers::evaluate(&mut self.state, &self.config, equity, day) {
            let flatten = match trigger.breaker {
                Breaker::Drawdown => "halted",
                Breaker::DailyLoss => "paused until the next trading day",
            };
            self.events.push(json!({
                "type": "BREAKER",
                "breaker": trigger.breaker.field(),
                (COL_DATETIME): format_ns(time),
                "equity": equity,
                "value": trigger.value,
                "limit": trigger.limit,
                "effect": flatten,
            }));
        }
    }

    /// `NEXT_BAR`: a stop that the closed bar crossed is acted on at the next fill. The symbol is
    /// blocked now and the weight pipeline closes it; the order carries the stop's reason.
    fn detect_next_bar_stops(&mut self, time: DateTimeNs, bars: &BTreeMap<String, RiskBar>) {
        let mut hits: Vec<(String, i8, ReasonCode, f64)> = Vec::new();
        for (symbol, position) in &self.state.positions {
            if self.state.blocked.contains_key(symbol) {
                continue;
            }
            let Some(bar) = bars.get(symbol) else {
                continue;
            };
            let levels = stop_levels(&self.config, position, self.atr_of(symbol));
            if let Some(hit) = intrabar_hit(&levels, position.sign, bar) {
                hits.push((symbol.clone(), position.sign, hit.reason, hit.level));
            }
        }
        for (symbol, sign, reason, level) in hits {
            self.block(&symbol, sign);
            self.pending_reasons.insert(symbol.clone(), reason);
            self.events.push(json!({
                "type": "STOP",
                "reason": reason.as_str(),
                (COL_DATETIME): format_ns(time),
                (COL_SYMBOL): symbol,
                "level": level,
                "price": Value::Null,
            }));
        }
    }

    /// Releases blocks the alpha let go of, then runs the weight pipeline (Spec 09, section 3).
    pub fn decide(&mut self, raw: &BTreeMap<String, f64>) -> BTreeMap<String, Allowed> {
        let cooldown = self.config.stop_cooldown_bars;
        let mut lifted = Vec::new();
        for (symbol, block) in &mut self.state.blocked {
            if block.bars_since_stop >= 1 {
                let weight = raw.get(symbol).copied().unwrap_or(0.0);
                let weight = if weight.is_finite() { weight } else { 0.0 };
                if weight == 0.0 || weight.signum() != f64::from(block.sign) {
                    block.released_seen = true;
                }
            }
            if block.released_seen && block.bars_since_stop >= cooldown {
                lifted.push(symbol.clone());
            }
        }
        for symbol in lifted {
            self.state.blocked.remove(&symbol);
        }

        let mut forced_zero = BTreeSet::new();
        if let Some(limit) = self.config.max_holding_bars {
            for (symbol, position) in &self.state.positions {
                if position.bars_held >= limit && !self.state.blocked.contains_key(symbol) {
                    forced_zero.insert(symbol.clone());
                    self.pending_reasons
                        .entry(symbol.clone())
                        .or_insert(ReasonCode::TimeStop);
                }
            }
        }
        apply_weight_pipeline(
            raw,
            &self.config,
            self.mode,
            &self.state,
            &self.sectors,
            &forced_zero,
        )
    }

    /// The reason a closing order of `symbol` carries on this decision, if the risk module wants
    /// the position closed.
    pub fn exit_reason(&self, symbol: &str) -> Option<ReasonCode> {
        if let Some(reason) = self.pending_reasons.get(symbol) {
            return Some(*reason);
        }
        if self.state.halted || self.state.paused {
            return Some(ReasonCode::BreakerFlatten);
        }
        None
    }

    /// Forgets the reasons of the decision that was just turned into orders.
    pub fn finish_decision(&mut self) {
        self.pending_reasons.clear();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn profile() -> MarketProfile {
        MarketProfile::from_dict(&json!({
            "market_id": "t", "currency": "USDT", "timezone": "UTC",
            "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
            "allow_short": true, "max_leverage": 3.0, "lot_size": 0.01,
            "min_notional": 5.0, "taker_fee_bps": 10.0
        }))
        .unwrap()
    }

    fn engine(config: RiskConfig) -> RiskEngine {
        RiskEngine::new(config, &profile(), 1000.0, BTreeMap::new())
    }

    fn long_position(price: f64) -> BTreeMap<String, Position> {
        [(
            "A".to_owned(),
            Position {
                qty: 1.0,
                avg_price: price,
            },
        )]
        .into_iter()
        .collect()
    }

    fn bars(open: f64, high: f64, low: f64, close: f64) -> BTreeMap<String, RiskBar> {
        [(
            "A".to_owned(),
            RiskBar {
                open,
                high,
                low,
                close,
            },
        )]
        .into_iter()
        .collect()
    }

    fn raw(weight: f64) -> BTreeMap<String, f64> {
        [("A".to_owned(), weight)].into_iter().collect()
    }

    #[test]
    fn atr_is_wilders_average_after_the_period() {
        let mut tracker = AtrTracker::default();
        let bar = |h, l, c| RiskBar {
            open: c,
            high: h,
            low: l,
            close: c,
        };
        tracker.update(&bar(11.0, 9.0, 10.0), 2);
        assert_eq!(tracker.value, None);
        tracker.update(&bar(12.0, 10.0, 11.0), 2); // TR 2
        assert_eq!(tracker.value, None);
        tracker.update(&bar(14.0, 11.0, 13.0), 2); // TR 3, ATR = (2 + 3) / 2
        assert_eq!(tracker.value, Some(2.5));
        tracker.update(&bar(14.0, 12.0, 13.0), 2); // TR 2, ATR = (2.5 + 2) / 2
        assert_eq!(tracker.value, Some(2.25));
    }

    #[test]
    fn the_first_bar_of_a_new_symbol_starts_its_atr() {
        let config = RiskConfig {
            atr_stop_period: 2,
            ..RiskConfig::default()
        };
        let mut engine = engine(config);
        engine.on_bar_close(1, &bars(10.0, 11.0, 9.0, 10.0), 1000.0);
        engine.on_bar_close(2, &bars(11.0, 12.0, 10.0, 11.0), 1000.0); // TR 2
        assert_eq!(engine.atr_of("A"), None);
        engine.on_bar_close(3, &bars(13.0, 14.0, 11.0, 13.0), 1000.0); // TR 3
        assert_eq!(engine.atr_of("A"), Some(2.5));
    }

    #[test]
    fn w8_a_stopped_symbol_is_re_entered_only_after_the_alpha_lets_go() {
        let config = RiskConfig {
            stop_loss_pct: Some(0.05),
            ..RiskConfig::default()
        };
        let mut engine = engine(config);
        engine.sync_positions(&long_position(100.0));
        let exits = engine.intrabar_exits(&bars(99.0, 100.0, 90.0, 92.0));
        assert_eq!(exits.len(), 1);
        assert_eq!(exits[0].price, 95.0);
        engine.stop_executed(10, &exits[0], 95.0);
        engine.sync_positions(&BTreeMap::new());
        engine.on_bar_close(10, &bars(99.0, 100.0, 90.0, 92.0), 950.0);
        // Bar 10's own decision: the alpha still asks for the stopped side.
        assert_eq!(
            engine.decide(&raw(1.0))["A"],
            (0.0, crate::types::RuleCode::Stopped)
        );
        for t in 11..=14 {
            engine.on_bar_close(t, &bars(92.0, 93.0, 91.0, 92.0), 950.0);
            assert_eq!(engine.decide(&raw(1.0))["A"].0, 0.0, "bar {t}");
        }
        engine.on_bar_close(15, &bars(92.0, 93.0, 91.0, 92.0), 950.0);
        assert_eq!(engine.decide(&raw(0.0))["A"].0, 0.0);
        assert!(engine.state().blocked.is_empty(), "released at bar 15");
        engine.on_bar_close(16, &bars(92.0, 93.0, 91.0, 92.0), 950.0);
        assert_eq!(engine.decide(&raw(1.0))["A"].0, 1.0);
    }

    #[test]
    fn the_cooldown_keeps_the_symbol_out_after_the_alpha_let_go() {
        let config = RiskConfig {
            stop_loss_pct: Some(0.05),
            stop_cooldown_bars: 3,
            ..RiskConfig::default()
        };
        let mut engine = engine(config);
        engine.sync_positions(&long_position(100.0));
        let exits = engine.intrabar_exits(&bars(99.0, 100.0, 90.0, 92.0));
        engine.stop_executed(1, &exits[0], 95.0);
        engine.sync_positions(&BTreeMap::new());
        engine.on_bar_close(1, &bars(99.0, 100.0, 90.0, 92.0), 950.0);
        engine.decide(&raw(1.0));
        // Bar 2: the alpha lets go, but only 1 of the 3 cooldown bars has passed.
        engine.on_bar_close(2, &bars(92.0, 93.0, 91.0, 92.0), 950.0);
        assert_eq!(engine.decide(&raw(0.0))["A"].0, 0.0);
        // Bar 3: the alpha asks again; 2 bars have passed, so the symbol is still blocked.
        engine.on_bar_close(3, &bars(92.0, 93.0, 91.0, 92.0), 950.0);
        assert_eq!(
            engine.decide(&raw(1.0))["A"].0,
            0.0,
            "bar 3 is in the cooldown"
        );
        engine.on_bar_close(4, &bars(92.0, 93.0, 91.0, 92.0), 950.0);
        assert_eq!(engine.decide(&raw(1.0))["A"].0, 1.0, "3 bars have passed");
    }

    #[test]
    fn next_bar_detects_after_the_close_and_blocks_with_the_stop_reason() {
        let config = RiskConfig {
            stop_loss_pct: Some(0.05),
            stop_execution: StopExecution::NextBar,
            ..RiskConfig::default()
        };
        let mut engine = engine(config);
        engine.sync_positions(&long_position(100.0));
        assert!(engine
            .intrabar_exits(&bars(99.0, 100.0, 90.0, 92.0))
            .is_empty());
        engine.on_bar_close(1, &bars(99.0, 100.0, 90.0, 92.0), 950.0);
        assert!(engine.state().blocked.contains_key("A"));
        assert_eq!(engine.exit_reason("A"), Some(ReasonCode::StopLoss));
        assert_eq!(engine.decide(&raw(1.0))["A"].0, 0.0);
        engine.finish_decision();
        assert_eq!(engine.exit_reason("A"), None);
    }

    #[test]
    fn the_time_stop_closes_after_the_holding_period_without_blocking() {
        let config = RiskConfig {
            max_holding_bars: Some(2),
            ..RiskConfig::default()
        };
        let mut engine = engine(config);
        engine.sync_positions(&long_position(100.0));
        engine.on_bar_close(1, &bars(100.0, 101.0, 99.0, 100.0), 1000.0);
        assert_eq!(engine.decide(&raw(1.0))["A"].0, 1.0);
        engine.on_bar_close(2, &bars(100.0, 101.0, 99.0, 100.0), 1000.0);
        assert_eq!(engine.decide(&raw(1.0))["A"].0, 0.0);
        assert_eq!(engine.exit_reason("A"), Some(ReasonCode::TimeStop));
        assert!(engine.state().blocked.is_empty());
    }

    #[test]
    fn a_breaker_flattens_with_its_own_reason_and_records_an_event() {
        let config = RiskConfig {
            max_portfolio_dd_pct: Some(0.15),
            ..RiskConfig::default()
        };
        let mut engine = engine(config);
        engine.sync_positions(&long_position(100.0));
        engine.on_bar_close(1, &bars(100.0, 100.0, 80.0, 80.0), 840.0);
        assert!(engine.state().halted);
        assert_eq!(
            engine.decide(&raw(1.0))["A"],
            (0.0, crate::types::RuleCode::Halted)
        );
        assert_eq!(engine.exit_reason("A"), Some(ReasonCode::BreakerFlatten));
        let events = engine.take_events();
        assert_eq!(events[0]["type"], "BREAKER");
        assert_eq!(events[0]["breaker"], "max_portfolio_dd_pct");
        assert!(engine.take_events().is_empty());
    }

    #[test]
    fn the_best_price_follows_the_extreme_since_entry() {
        let mut engine = engine(RiskConfig::default());
        engine.sync_positions(&long_position(100.0));
        engine.on_bar_close(1, &bars(100.0, 108.0, 99.0, 105.0), 1000.0);
        engine.on_bar_close(2, &bars(105.0, 107.0, 101.0, 102.0), 1000.0);
        let tracked = engine.state().positions["A"];
        assert_eq!(tracked.best_price, 108.0);
        assert_eq!(tracked.bars_held, 2);
    }

    #[test]
    fn the_state_can_be_saved_and_restored() {
        let mut engine = engine(RiskConfig::default());
        engine.sync_positions(&long_position(100.0));
        engine.on_bar_close(1, &bars(100.0, 108.0, 99.0, 105.0), 1000.0);
        let saved = engine.state().to_dict();
        let mut fresh = self::engine(RiskConfig::default());
        fresh.restore(RiskState::from_dict(&saved).unwrap());
        assert_eq!(fresh.state(), engine.state());
    }

    /// Every subset of five symbols, as sorted lists without repeats.
    fn symbol_sets() -> Vec<Vec<&'static str>> {
        let symbols = ["A", "AB", "B", "C", "D"];
        (0..32u32)
            .map(|mask| {
                symbols
                    .iter()
                    .enumerate()
                    .filter(|(i, _)| mask & (1 << i) != 0)
                    .map(|(_, s)| *s)
                    .collect()
            })
            .collect()
    }

    /// `sync_positions` as it was written with a search per symbol, the reference for the walk.
    fn sync_by_search(state: &mut RiskState, held: &BTreeMap<String, Position>) {
        state
            .positions
            .retain(|symbol, _| held.get(symbol).is_some_and(|p| p.qty != 0.0));
        for (symbol, position) in held {
            if position.qty == 0.0 {
                continue;
            }
            let sign: i8 = if position.qty > 0.0 { 1 } else { -1 };
            match state.positions.get_mut(symbol) {
                Some(tracked) if tracked.sign == sign => tracked.entry_price = position.avg_price,
                _ => {
                    let fresh = PositionRiskState {
                        sign,
                        entry_price: position.avg_price,
                        best_price: position.avg_price,
                        bars_held: 0,
                    };
                    state.positions.insert(symbol.clone(), fresh);
                }
            }
        }
    }

    fn tracking(symbols: &[&str]) -> BTreeMap<String, PositionRiskState> {
        symbols
            .iter()
            .enumerate()
            .map(|(i, s)| {
                let state = PositionRiskState {
                    sign: if i % 2 == 0 { 1 } else { -1 },
                    entry_price: 10.0 + i as f64,
                    best_price: 11.0 + i as f64,
                    bars_held: 3,
                };
                ((*s).to_owned(), state)
            })
            .collect()
    }

    #[test]
    fn sync_positions_gives_what_a_search_gives() {
        for tracked in symbol_sets() {
            for held in symbol_sets() {
                let mut e = engine(RiskConfig::default());
                e.state.positions = tracking(&tracked);
                // Long, short and flat in turn: new, kept, flipped and dropped symbols.
                let held: BTreeMap<String, Position> = held
                    .iter()
                    .enumerate()
                    .map(|(i, s)| {
                        let qty = [1.5, -2.0, 0.0][i % 3];
                        let position = Position {
                            qty,
                            avg_price: 20.0 + i as f64,
                        };
                        ((*s).to_owned(), position)
                    })
                    .collect();
                let mut want = e.state.clone();
                sync_by_search(&mut want, &held);
                e.sync_positions(&held);
                assert_eq!(e.state, want, "{tracked:?} with {held:?}");
            }
        }
    }

    #[test]
    fn on_bar_close_reads_the_bars_a_search_reads() {
        for tracked in symbol_sets() {
            for barred in symbol_sets() {
                for known in symbol_sets() {
                    let mut e = engine(RiskConfig::default());
                    e.state.positions = tracking(&tracked);
                    for (i, s) in known.iter().enumerate() {
                        let mut tracker = AtrTracker::default();
                        tracker.update(&bars(1.0, 2.0 + i as f64, 0.5, 1.5)["A"], 1);
                        e.atr.insert((*s).to_owned(), tracker);
                    }
                    let bar_map: BTreeMap<String, RiskBar> = barred
                        .iter()
                        .enumerate()
                        .map(|(i, s)| {
                            let i = i as f64;
                            let bar = RiskBar {
                                open: 10.0 + i,
                                high: 13.0 + i,
                                low: 8.0 - i,
                                close: 11.0 + i,
                            };
                            ((*s).to_owned(), bar)
                        })
                        .collect();
                    let mut want = e.clone();
                    for (symbol, position) in &mut want.state.positions {
                        if let Some(bar) = bar_map.get(symbol) {
                            position.best_price = if position.sign > 0 {
                                position.best_price.max(bar.high)
                            } else {
                                position.best_price.min(bar.low)
                            };
                        }
                        position.bars_held += 1;
                    }
                    for (symbol, bar) in &bar_map {
                        let period = want.config.atr_stop_period;
                        want.atr
                            .entry(symbol.clone())
                            .or_default()
                            .update(bar, period);
                    }
                    e.on_bar_close(5, &bar_map, 1000.0);
                    let case = format!("{tracked:?} {barred:?} {known:?}");
                    assert_eq!(e.state.positions, want.state.positions, "{case}");
                    assert_eq!(format!("{:?}", e.atr), format!("{:?}", want.atr), "{case}");
                }
            }
        }
    }
}
