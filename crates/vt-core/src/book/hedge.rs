//! Hedge sizing (Spec 10, section 13.3, step 4).
//!
//! With `E` the signed exposure, in the book currency, of the targets of the hedged leg, `price`
//! the hedge leg's close of the day and `m` the contract multiplier, the target is
//! `round(-ratio * E / (price * m))` lots, half away from zero. Callers pass the contract value
//! `price * m` as `value`. The realized ratio `-qty * value / E` is recorded for each decision.

/// The quantity, a whole number of lots, that hedges `exposure` at `ratio`. Zero when there is
/// nothing to hedge or the contract has no usable value.
pub fn hedge_target_qty(exposure: f64, ratio: f64, value: f64, lot_size: f64) -> f64 {
    let usable = exposure.is_finite()
        && ratio.is_finite()
        && value.is_finite()
        && value > 0.0
        && lot_size.is_finite()
        && lot_size > 0.0;
    if !usable || exposure == 0.0 {
        return 0.0;
    }
    // `f64::round` rounds half away from zero; adding 0.0 turns -0.0 into 0.0.
    (-ratio * exposure / (value * lot_size)).round() * lot_size + 0.0
}

/// The share of `exposure` that `qty` contracts at contract value `value` offset, or `None`
/// when there is no exposure.
pub fn realized_ratio(qty: f64, value: f64, exposure: f64) -> Option<f64> {
    (exposure != 0.0 && exposure.is_finite()).then(|| -qty * value / exposure)
}

/// The realized ratios of a hedge leg over its decisions.
#[derive(Debug, Clone, PartialEq)]
pub struct RatioStats {
    /// The ratio the book file asked for.
    pub target: f64,
    count: u64,
    sum: f64,
    min: f64,
    max: f64,
}

impl RatioStats {
    /// No decision yet.
    pub fn new(target: f64) -> RatioStats {
        RatioStats {
            target,
            count: 0,
            sum: 0.0,
            min: f64::INFINITY,
            max: f64::NEG_INFINITY,
        }
    }

    /// Records the ratio of one decision.
    pub fn add(&mut self, ratio: f64) {
        self.count += 1;
        self.sum += ratio;
        self.min = self.min.min(ratio);
        self.max = self.max.max(ratio);
    }

    /// `(mean, min, max)` over the decisions, or `None` when no decision had an exposure.
    pub fn summary(&self) -> Option<(f64, f64, f64)> {
        (self.count > 0).then(|| (self.sum / self.count as f64, self.min, self.max))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_target_offsets_the_exposure_in_whole_lots() {
        // 800 million long, contract value 125 million (1250 points x 100_000): 6.4 lots.
        let qty = hedge_target_qty(800_000_000.0, 1.0, 125_000_000.0, 1.0);
        assert_eq!(qty, -6.0);
        let ratio = realized_ratio(qty, 125_000_000.0, 800_000_000.0).unwrap();
        assert!((ratio - 0.9375).abs() < 1e-12);
    }

    #[test]
    fn half_a_lot_rounds_away_from_zero() {
        assert_eq!(hedge_target_qty(250.0, 1.0, 100.0, 1.0), -3.0);
        assert_eq!(hedge_target_qty(-250.0, 1.0, 100.0, 1.0), 3.0);
        assert_eq!(hedge_target_qty(249.0, 1.0, 100.0, 1.0), -2.0);
    }

    #[test]
    fn a_short_base_is_hedged_long_and_a_ratio_scales_the_hedge() {
        assert_eq!(hedge_target_qty(-1_000.0, 0.5, 100.0, 1.0), 5.0);
        assert_eq!(hedge_target_qty(1_000.0, 0.5, 100.0, 1.0), -5.0);
    }

    #[test]
    fn a_lot_size_above_one_gives_multiples_of_it() {
        assert_eq!(hedge_target_qty(1_000.0, 1.0, 100.0, 5.0), -10.0);
        assert_eq!(hedge_target_qty(1_240.0, 1.0, 100.0, 5.0), -10.0);
        assert_eq!(hedge_target_qty(1_260.0, 1.0, 100.0, 5.0), -15.0);
    }

    #[test]
    fn nothing_to_hedge_gives_zero_and_never_minus_zero() {
        let zero = hedge_target_qty(0.0, 1.0, 100.0, 1.0);
        assert!(zero == 0.0 && zero.is_sign_positive());
        let tiny = hedge_target_qty(1.0, 1.0, 100.0, 1.0);
        assert!(tiny == 0.0 && tiny.is_sign_positive());
        assert_eq!(hedge_target_qty(1_000.0, 1.0, 0.0, 1.0), 0.0);
        assert_eq!(hedge_target_qty(f64::NAN, 1.0, 100.0, 1.0), 0.0);
        assert_eq!(realized_ratio(0.0, 100.0, 0.0), None);
    }

    #[test]
    fn the_stats_keep_the_mean_and_the_extremes() {
        let mut stats = RatioStats::new(1.0);
        assert_eq!(stats.summary(), None);
        for ratio in [0.9, 1.1, 1.0] {
            stats.add(ratio);
        }
        let (mean, min, max) = stats.summary().unwrap();
        assert!((mean - 1.0).abs() < 1e-12);
        assert_eq!((min, max), (0.9, 1.1));
    }
}
