//! Circuit breakers (Spec 09, section 5), evaluated at each bar close after marking to market.

use crate::risk::config::RiskConfig;
use crate::risk::state::RiskState;

/// Which breaker fired.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Breaker {
    /// `max_portfolio_dd_pct`: flatten and halt for the rest of the run.
    Drawdown,
    /// `daily_loss_limit_pct`: flatten and pause until the next trading day.
    DailyLoss,
}

impl Breaker {
    /// The name of the config field that holds the limit.
    pub fn field(self) -> &'static str {
        match self {
            Breaker::Drawdown => "max_portfolio_dd_pct",
            Breaker::DailyLoss => "daily_loss_limit_pct",
        }
    }
}

/// A breaker trigger with the measured value.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Trigger {
    /// The breaker that fired.
    pub breaker: Breaker,
    /// The measured drawdown or daily loss as a fraction.
    pub value: f64,
    /// The configured limit.
    pub limit: f64,
}

/// Updates the state for a bar that closed with `equity` on trading day `day` and returns the
/// breakers that fired on it.
///
/// The first bar of a new day rolls the day base to the previous close and clears a daily pause
/// before the loss is measured. The drawdown halt is never cleared here: a backtest keeps its
/// halt, and an operator clears it in paper trading.
pub fn evaluate(state: &mut RiskState, config: &RiskConfig, equity: f64, day: i64) -> Vec<Trigger> {
    if state.day != Some(day) {
        if state.day.is_some() {
            state.day_open_equity = state.last_equity;
        }
        state.day = Some(day);
        state.paused = false;
    }
    state.peak_equity = state.peak_equity.max(equity);
    let mut fired = Vec::new();
    if let Some(limit) = config.max_portfolio_dd_pct {
        if !state.halted && state.peak_equity > 0.0 {
            let drawdown = (state.peak_equity - equity) / state.peak_equity;
            if drawdown >= limit {
                state.halted = true;
                fired.push(Trigger {
                    breaker: Breaker::Drawdown,
                    value: drawdown,
                    limit,
                });
            }
        }
    }
    if let Some(limit) = config.daily_loss_limit_pct {
        if !state.halted && !state.paused && state.day_open_equity > 0.0 {
            let loss = (state.day_open_equity - equity) / state.day_open_equity;
            if loss >= limit {
                state.paused = true;
                fired.push(Trigger {
                    breaker: Breaker::DailyLoss,
                    value: loss,
                    limit,
                });
            }
        }
    }
    state.last_equity = equity;
    fired
}

#[cfg(test)]
mod tests {
    use super::*;

    fn drawdown_config(limit: f64) -> RiskConfig {
        RiskConfig {
            max_portfolio_dd_pct: Some(limit),
            ..RiskConfig::default()
        }
    }

    #[test]
    fn w9_the_drawdown_breaker_halts_at_the_limit() {
        let config = drawdown_config(0.15);
        let mut state = RiskState::new(100.0);
        assert!(evaluate(&mut state, &config, 100.0, 1).is_empty());
        assert!(
            evaluate(&mut state, &config, 85.5, 2).is_empty(),
            "14.5% is below 15%"
        );
        let fired = evaluate(&mut state, &config, 84.9, 3);
        assert_eq!(fired.len(), 1);
        assert_eq!(fired[0].breaker, Breaker::Drawdown);
        assert!((fired[0].value - 0.151).abs() < 1e-9);
        assert!(state.halted);
        // It fires once and the halt stays, even if the equity recovers.
        assert!(evaluate(&mut state, &config, 120.0, 4).is_empty());
        assert!(state.halted);
    }

    #[test]
    fn the_daily_loss_pauses_and_the_next_day_resumes() {
        let config = RiskConfig {
            daily_loss_limit_pct: Some(0.03),
            ..RiskConfig::default()
        };
        let mut state = RiskState::new(100.0);
        assert!(evaluate(&mut state, &config, 99.0, 1).is_empty());
        let fired = evaluate(&mut state, &config, 96.0, 1);
        assert_eq!(fired[0].breaker, Breaker::DailyLoss);
        assert!(state.paused);
        // Same day: still paused, and no second trigger.
        assert!(evaluate(&mut state, &config, 95.0, 1).is_empty());
        assert!(state.paused);
        // The first bar of the next day clears the pause and measures from the previous close.
        assert!(evaluate(&mut state, &config, 95.0, 2).is_empty());
        assert!(!state.paused);
        assert_eq!(state.day_open_equity, 95.0);
        let fired = evaluate(&mut state, &config, 92.0, 2);
        assert_eq!(fired.len(), 1);
    }

    #[test]
    fn no_limit_means_no_breaker() {
        let mut state = RiskState::new(100.0);
        assert!(evaluate(&mut state, &RiskConfig::default(), 1.0, 1).is_empty());
        assert!(!state.halted && !state.paused);
    }
}
