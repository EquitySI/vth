//! Position stops (Spec 09, section 4): levels, triggers and the exit price.
//!
//! Every function is pure. A short position mirrors every inequality of the long position; the
//! code does that with the sign `s` (`+1` long, `-1` short) so that there is one formula.

use crate::risk::config::RiskConfig;
use crate::risk::state::PositionRiskState;
use crate::types::ReasonCode;

/// The raw prices of one bar that a stop reads.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct RiskBar {
    /// Raw open.
    pub open: f64,
    /// Raw high.
    pub high: f64,
    /// Raw low.
    pub low: f64,
    /// Raw close.
    pub close: f64,
}

/// The exit levels of one position, from information at the previous bar close.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct StopLevels {
    /// The level that closes the position against us, and the reason it carries (the highest
    /// level for a long, the lowest for a short).
    pub stop: Option<(f64, ReasonCode)>,
    /// The take-profit level.
    pub target: Option<f64>,
}

/// A triggered stop: why, and the exit price before slippage.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct StopHit {
    /// `STOP_LOSS`, `TRAILING_STOP` or `TAKE_PROFIT`.
    pub reason: ReasonCode,
    /// Exit price before slippage.
    pub price: f64,
    /// The level that was crossed.
    pub level: f64,
}

/// Computes the stop and target levels of a position (Spec 09, section 4.2). `atr` is the ATR at
/// the previous bar close, when it is known.
pub fn stop_levels(
    config: &RiskConfig,
    position: &PositionRiskState,
    atr: Option<f64>,
) -> StopLevels {
    let s = f64::from(position.sign);
    let mut candidates: Vec<(f64, ReasonCode)> = Vec::new();
    if let Some(pct) = config.stop_loss_pct {
        candidates.push((position.entry_price * (1.0 - s * pct), ReasonCode::StopLoss));
    }
    if let Some(pct) = config.trailing_stop_pct {
        candidates.push((
            position.best_price * (1.0 - s * pct),
            ReasonCode::TrailingStop,
        ));
    }
    if let (Some(mult), Some(atr)) = (config.atr_stop_mult, atr) {
        candidates.push((
            position.best_price - s * mult * atr,
            ReasonCode::TrailingStop,
        ));
    }
    // The tightest level wins: the highest for a long, the lowest for a short. On a tie the
    // first candidate (the fixed stop) keeps its name.
    let mut stop: Option<(f64, ReasonCode)> = None;
    for candidate in candidates {
        stop = match stop {
            Some(best) if s * (candidate.0 - best.0) <= 0.0 => Some(best),
            _ => Some(candidate),
        };
    }
    let target = config
        .take_profit_pct
        .map(|pct| position.entry_price * (1.0 + s * pct));
    StopLevels { stop, target }
}

/// The stop that a bar triggers inside the bar, with its exit price (Spec 09, section 4.3).
///
/// A gap through the level exits at the open. A bar that touches both the stop and the target
/// triggers the stop: bar data cannot tell which came first, so the worse outcome is assumed.
pub fn intrabar_hit(levels: &StopLevels, sign: i8, bar: &RiskBar) -> Option<StopHit> {
    let s = f64::from(sign);
    let against = if sign > 0 { bar.low } else { bar.high };
    let favour = if sign > 0 { bar.high } else { bar.low };
    if let Some((level, reason)) = levels.stop {
        if s * (bar.open - level) <= 0.0 {
            return Some(StopHit {
                reason,
                price: bar.open,
                level,
            });
        }
        if s * (against - level) <= 0.0 {
            return Some(StopHit {
                reason,
                price: level,
                level,
            });
        }
    }
    if let Some(level) = levels.target {
        if s * (bar.open - level) >= 0.0 {
            return Some(StopHit {
                reason: ReasonCode::TakeProfit,
                price: bar.open,
                level,
            });
        }
        if s * (favour - level) >= 0.0 {
            return Some(StopHit {
                reason: ReasonCode::TakeProfit,
                price: level,
                level,
            });
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    fn long(entry: f64, best: f64) -> PositionRiskState {
        PositionRiskState {
            sign: 1,
            entry_price: entry,
            best_price: best,
            bars_held: 1,
        }
    }

    fn bar(open: f64, high: f64, low: f64) -> RiskBar {
        RiskBar {
            open,
            high,
            low,
            close: open,
        }
    }

    fn config() -> RiskConfig {
        RiskConfig {
            stop_loss_pct: Some(0.05),
            ..RiskConfig::default()
        }
    }

    #[test]
    fn w6_a_gap_through_the_stop_exits_at_the_open() {
        let levels = stop_levels(&config(), &long(100.0, 100.0), None);
        assert_eq!(levels.stop.map(|l| l.0), Some(95.0));
        let hit = intrabar_hit(&levels, 1, &bar(92.0, 93.0, 90.0)).unwrap();
        assert_eq!(hit.price, 92.0);
        assert_eq!(hit.reason, ReasonCode::StopLoss);
    }

    #[test]
    fn touching_the_stop_exits_at_the_level() {
        let levels = stop_levels(&config(), &long(100.0, 100.0), None);
        let hit = intrabar_hit(&levels, 1, &bar(99.0, 100.0, 94.0)).unwrap();
        assert_eq!(hit.price, 95.0);
        assert!(intrabar_hit(&levels, 1, &bar(99.0, 100.0, 95.5)).is_none());
    }

    #[test]
    fn w7_the_stop_wins_when_a_bar_touches_both() {
        let config = RiskConfig {
            take_profit_pct: Some(0.10),
            ..config()
        };
        let levels = stop_levels(&config, &long(100.0, 100.0), None);
        let hit = intrabar_hit(&levels, 1, &bar(100.0, 111.0, 94.0)).unwrap();
        assert_eq!(hit.price, 95.0);
        assert_eq!(hit.reason, ReasonCode::StopLoss);
    }

    #[test]
    fn the_take_profit_fills_at_its_level_or_at_a_gap_open() {
        let config = RiskConfig {
            take_profit_pct: Some(0.10),
            ..RiskConfig::default()
        };
        let levels = stop_levels(&config, &long(100.0, 100.0), None);
        let hit = intrabar_hit(&levels, 1, &bar(105.0, 111.0, 104.0)).unwrap();
        assert!((hit.price - 110.0).abs() < 1e-9);
        assert_eq!(hit.reason, ReasonCode::TakeProfit);
        let gap = intrabar_hit(&levels, 1, &bar(115.0, 120.0, 114.0)).unwrap();
        assert_eq!(gap.price, 115.0);
    }

    #[test]
    fn the_tightest_of_fixed_trailing_and_atr_levels_wins() {
        let config = RiskConfig {
            stop_loss_pct: Some(0.10),
            trailing_stop_pct: Some(0.04),
            atr_stop_mult: Some(2.0),
            ..RiskConfig::default()
        };
        // fixed 90, trailing 120 * 0.96 = 115.2, atr 120 - 2 * 3 = 114
        let levels = stop_levels(&config, &long(100.0, 120.0), Some(3.0));
        let (level, reason) = levels.stop.unwrap();
        assert!((level - 115.2).abs() < 1e-9);
        assert_eq!(reason, ReasonCode::TrailingStop);
        // Without an ATR the ATR stop is off.
        let no_atr = stop_levels(&config, &long(100.0, 120.0), None);
        assert!((no_atr.stop.unwrap().0 - 115.2).abs() < 1e-9);
    }

    #[test]
    fn a_short_position_mirrors_the_long_one() {
        let config = RiskConfig {
            stop_loss_pct: Some(0.05),
            take_profit_pct: Some(0.10),
            ..RiskConfig::default()
        };
        let long_levels = stop_levels(&config, &long(100.0, 100.0), None);
        let short = PositionRiskState {
            sign: -1,
            entry_price: 100.0,
            best_price: 100.0,
            bars_held: 1,
        };
        let short_levels = stop_levels(&config, &short, None);
        assert_eq!(short_levels.stop.map(|l| l.0), Some(105.0));
        assert!((short_levels.target.unwrap() - 90.0).abs() < 1e-9);
        // The mirrored bar (prices reflected around the entry) gives the mirrored exit.
        let long_hit = intrabar_hit(&long_levels, 1, &bar(99.0, 100.0, 94.0)).unwrap();
        let short_hit = intrabar_hit(&short_levels, -1, &bar(101.0, 106.0, 100.0)).unwrap();
        assert_eq!(long_hit.price, 95.0);
        assert_eq!(short_hit.price, 105.0);
        assert_eq!(long_hit.reason, short_hit.reason);
        // A short gap through the stop exits at the open.
        let gap = intrabar_hit(&short_levels, -1, &bar(108.0, 109.0, 107.0)).unwrap();
        assert_eq!(gap.price, 108.0);
    }
}
