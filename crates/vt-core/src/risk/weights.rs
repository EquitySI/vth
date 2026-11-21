//! The weight pipeline (Spec 09, section 3): raw alpha weights in, allowed weights out.
//!
//! A pure function. It never scales a weight up, never reads a clock and does not change the
//! `RiskState` it is given. Releasing a blocked symbol is the engine's job and happens before the
//! call, because it depends on the raw weights of the bar.

use std::collections::{BTreeMap, BTreeSet};

use crate::risk::config::RiskConfig;
use crate::risk::state::RiskState;
use crate::types::{PositionMode, RuleCode};

/// An allowed weight and the last pipeline step that changed it.
pub type Allowed = (f64, RuleCode);

/// Relative slack before a limit counts as exceeded, so a weight set that sits exactly on a
/// limit is not rescaled by rounding noise.
const LIMIT_SLACK: f64 = 1e-12;

fn set(slot: &mut Allowed, weight: f64, rule: RuleCode) {
    if weight != slot.0 {
        *slot = (weight, rule);
    }
}

/// Applies steps 0 to 7 of the pipeline to the raw weights of one bar time.
///
/// `mode` is the resolved position mode ([`RiskConfig::resolved_position_mode`]). `forced_zero`
/// holds symbols that a time stop closes on this bar. `sectors` maps a symbol to its sector;
/// symbols without a sector are not subject to the sector cap. Every symbol of `raw` appears in
/// the result.
pub fn apply_weight_pipeline(
    raw: &BTreeMap<String, f64>,
    config: &RiskConfig,
    mode: PositionMode,
    state: &RiskState,
    sectors: &BTreeMap<String, String>,
    forced_zero: &BTreeSet<String>,
) -> BTreeMap<String, Allowed> {
    // 0. Sanitize: null and NaN are zero, and an infinite value was refused by the caller.
    let mut out: BTreeMap<String, Allowed> = raw
        .iter()
        .map(|(symbol, w)| {
            let w = if w.is_finite() { *w } else { 0.0 };
            (symbol.clone(), (w, RuleCode::None))
        })
        .collect();

    // 1 and 2. Stopped symbols and the halt.
    let flat_all = state.halted || state.paused;
    for (symbol, slot) in &mut out {
        if state.blocked.contains_key(symbol) || forced_zero.contains(symbol) {
            set(slot, 0.0, RuleCode::Stopped);
        }
        if flat_all {
            set(slot, 0.0, RuleCode::Halted);
        }
    }

    // 3. Position mode.
    for slot in out.values_mut() {
        let weight = slot.0;
        match mode {
            PositionMode::LongOnly if weight < 0.0 => set(slot, 0.0, RuleCode::ModeClip),
            PositionMode::ShortOnly if weight > 0.0 => set(slot, 0.0, RuleCode::ModeClip),
            _ => {}
        }
    }

    // 4. Asset cap.
    if let Some(cap) = config.max_asset_weight {
        for slot in out.values_mut() {
            if slot.0.abs() > cap {
                let capped = slot.0.signum() * cap;
                set(slot, capped, RuleCode::AssetCap);
            }
        }
    }

    // 5. Sector cap: scale a sector down to the cap.
    if let Some(cap) = config.max_sector_weight {
        let mut sums: BTreeMap<&str, f64> = BTreeMap::new();
        for (symbol, slot) in &out {
            if let Some(sector) = sectors.get(symbol) {
                *sums.entry(sector.as_str()).or_insert(0.0) += slot.0.abs();
            }
        }
        let factors: BTreeMap<&str, f64> = sums
            .into_iter()
            .filter(|(_, sum)| *sum > cap * (1.0 + LIMIT_SLACK))
            .map(|(sector, sum)| (sector, cap / sum))
            .collect();
        for (symbol, slot) in &mut out {
            let factor = sectors
                .get(symbol)
                .and_then(|sector| factors.get(sector.as_str()));
            if let Some(factor) = factor {
                let scaled = slot.0 * factor;
                set(slot, scaled, RuleCode::SectorCap);
            }
        }
    }

    // 6. Balance: the larger side is scaled down to the smaller one.
    if mode == PositionMode::LongShortBalanced {
        let longs: f64 = out.values().map(|s| s.0.max(0.0)).sum();
        let shorts: f64 = out.values().map(|s| (-s.0).max(0.0)).sum();
        if longs <= 0.0 || shorts <= 0.0 {
            for slot in out.values_mut() {
                set(slot, 0.0, RuleCode::Balance);
            }
        } else if longs != shorts {
            let (side, factor) = if longs > shorts {
                (1.0, shorts / longs)
            } else {
                (-1.0, longs / shorts)
            };
            for slot in out.values_mut() {
                if slot.0 * side > 0.0 {
                    let scaled = slot.0 * factor;
                    set(slot, scaled, RuleCode::Balance);
                }
            }
        }
    }

    // 7. Gross limit.
    let gross: f64 = out.values().map(|s| s.0.abs()).sum();
    if gross > config.max_gross_leverage * (1.0 + LIMIT_SLACK) {
        let factor = config.max_gross_leverage / gross;
        for slot in out.values_mut() {
            let scaled = slot.0 * factor;
            set(slot, scaled, RuleCode::GrossScale);
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::risk::state::BlockState;

    fn raw(pairs: &[(&str, f64)]) -> BTreeMap<String, f64> {
        pairs.iter().map(|(s, w)| ((*s).to_owned(), *w)).collect()
    }

    fn run(
        weights: &[(&str, f64)],
        config: &RiskConfig,
        mode: PositionMode,
    ) -> BTreeMap<String, Allowed> {
        apply_weight_pipeline(
            &raw(weights),
            config,
            mode,
            &RiskState::new(1000.0),
            &BTreeMap::new(),
            &BTreeSet::new(),
        )
    }

    fn w(out: &BTreeMap<String, Allowed>, symbol: &str) -> f64 {
        out[symbol].0
    }

    fn near(a: f64, b: f64) -> bool {
        (a - b).abs() < 1e-12
    }

    #[test]
    fn w1_a_selection_alpha_is_scaled_to_the_gross_limit() {
        let out = run(
            &[("A", 1.0), ("B", 1.0), ("C", 1.0), ("D", 0.0)],
            &RiskConfig::default(),
            PositionMode::LongOnly,
        );
        assert!(near(w(&out, "A"), 1.0 / 3.0));
        assert!(near(w(&out, "C"), 1.0 / 3.0));
        assert_eq!(w(&out, "D"), 0.0);
        assert_eq!(out["A"].1, RuleCode::GrossScale);
        assert_eq!(out["D"].1, RuleCode::None);
    }

    #[test]
    fn w2_the_asset_cap_comes_before_the_gross_limit() {
        let config = RiskConfig {
            max_asset_weight: Some(0.4),
            ..RiskConfig::default()
        };
        let out = run(
            &[("A", 0.6), ("B", 0.3), ("C", 0.3)],
            &config,
            PositionMode::LongOnly,
        );
        assert!(near(w(&out, "A"), 0.4));
        assert!(near(w(&out, "B"), 0.3));
        assert_eq!(out["A"].1, RuleCode::AssetCap);
        assert_eq!(out["B"].1, RuleCode::None);
    }

    #[test]
    fn w3_long_only_clips_the_short_weights() {
        let out = run(
            &[("A", 0.5), ("B", -0.5)],
            &RiskConfig::default(),
            PositionMode::LongOnly,
        );
        assert_eq!(w(&out, "A"), 0.5);
        assert_eq!(w(&out, "B"), 0.0);
        assert_eq!(out["B"].1, RuleCode::ModeClip);
    }

    #[test]
    fn w4_balanced_scales_the_larger_side_down() {
        let config = RiskConfig {
            max_gross_leverage: 2.0,
            ..RiskConfig::default()
        };
        let out = run(
            &[("A", 0.6), ("B", 0.2), ("C", -0.4)],
            &config,
            PositionMode::LongShortBalanced,
        );
        assert!(near(w(&out, "A"), 0.3));
        assert!(near(w(&out, "B"), 0.1));
        assert!(near(w(&out, "C"), -0.4));
        let net: f64 = out.values().map(|s| s.0).sum();
        assert!(net.abs() < 1e-12);
        assert_eq!(out["A"].1, RuleCode::Balance);
        assert_eq!(out["C"].1, RuleCode::None);
    }

    #[test]
    fn w5_balanced_with_an_empty_side_holds_nothing() {
        let out = run(
            &[("A", 0.5), ("B", 0.5)],
            &RiskConfig::default(),
            PositionMode::LongShortBalanced,
        );
        assert_eq!(w(&out, "A"), 0.0);
        assert_eq!(w(&out, "B"), 0.0);
    }

    #[test]
    fn a_small_alpha_is_never_scaled_up() {
        let out = run(
            &[("A", 0.02), ("B", 0.02)],
            &RiskConfig::default(),
            PositionMode::LongOnly,
        );
        assert_eq!(w(&out, "A"), 0.02);
        assert_eq!(out["A"].1, RuleCode::None);
    }

    #[test]
    fn short_only_clips_the_long_weights() {
        let out = run(
            &[("A", 0.5), ("B", -0.5)],
            &RiskConfig::default(),
            PositionMode::ShortOnly,
        );
        assert_eq!(w(&out, "A"), 0.0);
        assert_eq!(w(&out, "B"), -0.5);
    }

    #[test]
    fn the_sector_cap_scales_the_whole_sector() {
        let config = RiskConfig {
            max_sector_weight: Some(0.4),
            ..RiskConfig::default()
        };
        let sectors: BTreeMap<String, String> = [("A", "bank"), ("B", "bank"), ("C", "tech")]
            .iter()
            .map(|(s, k)| ((*s).to_owned(), (*k).to_owned()))
            .collect();
        let out = apply_weight_pipeline(
            &raw(&[("A", 0.3), ("B", 0.3), ("C", 0.3)]),
            &config,
            PositionMode::LongOnly,
            &RiskState::new(1.0),
            &sectors,
            &BTreeSet::new(),
        );
        assert!(near(w(&out, "A"), 0.2));
        assert!(near(w(&out, "B"), 0.2));
        assert!(near(w(&out, "C"), 0.3));
        assert_eq!(out["A"].1, RuleCode::SectorCap);
        assert_eq!(out["C"].1, RuleCode::None);
    }

    #[test]
    fn a_blocked_symbol_and_a_halt_force_zero() {
        let mut state = RiskState::new(1000.0);
        state.blocked.insert(
            "A".into(),
            BlockState {
                sign: 1,
                bars_since_stop: 0,
                released_seen: false,
            },
        );
        let run_with = |state: &RiskState| {
            apply_weight_pipeline(
                &raw(&[("A", 0.4), ("B", 0.4)]),
                &RiskConfig::default(),
                PositionMode::LongOnly,
                state,
                &BTreeMap::new(),
                &BTreeSet::new(),
            )
        };
        let out = run_with(&state);
        assert_eq!(out["A"], (0.0, RuleCode::Stopped));
        assert_eq!(out["B"], (0.4, RuleCode::None));
        state.halted = true;
        let out = run_with(&state);
        assert_eq!(out["B"], (0.0, RuleCode::Halted));
    }

    #[test]
    fn a_time_stop_forces_zero_without_blocking() {
        let forced: BTreeSet<String> = ["A".to_owned()].into_iter().collect();
        let out = apply_weight_pipeline(
            &raw(&[("A", 0.4)]),
            &RiskConfig::default(),
            PositionMode::LongOnly,
            &RiskState::new(1.0),
            &BTreeMap::new(),
            &forced,
        );
        assert_eq!(out["A"], (0.0, RuleCode::Stopped));
    }

    #[test]
    fn random_weights_always_satisfy_every_enabled_limit() {
        // A fixed linear congruential sequence: deterministic, no unseeded randomness.
        let mut seed: u64 = 0x2545_F491_4F6C_DD1D;
        let mut next = move || {
            seed = seed
                .wrapping_mul(6_364_136_223_846_793_005)
                .wrapping_add(1_442_695_040_888_963_407);
            (seed >> 11) as f64 / (1u64 << 53) as f64
        };
        let config = RiskConfig {
            max_asset_weight: Some(0.3),
            max_gross_leverage: 1.5,
            ..RiskConfig::default()
        };
        for mode in [
            PositionMode::LongOnly,
            PositionMode::ShortOnly,
            PositionMode::LongShort,
            PositionMode::LongShortBalanced,
        ] {
            for _ in 0..200 {
                let weights: Vec<(String, f64)> = (0..8)
                    .map(|i| (format!("S{i}"), (next() - 0.5) * 4.0))
                    .collect();
                let pairs: Vec<(&str, f64)> =
                    weights.iter().map(|(s, w)| (s.as_str(), *w)).collect();
                let out = run(&pairs, &config, mode);
                let gross: f64 = out.values().map(|s| s.0.abs()).sum();
                assert!(gross <= 1.5 + 1e-9, "gross {gross}");
                for (symbol, input) in &weights {
                    let allowed = out[symbol].0;
                    assert!(allowed.abs() <= input.abs() + 1e-12, "scaled up");
                    assert!(allowed.abs() <= 0.3 + 1e-12, "asset cap");
                }
                if mode == PositionMode::LongShortBalanced {
                    let net: f64 = out.values().map(|s| s.0).sum();
                    assert!(net.abs() < 1e-12, "net {net}");
                }
            }
        }
    }

    #[test]
    fn the_pipeline_is_pure() {
        let state = RiskState::new(1000.0);
        let args = raw(&[("A", 0.9), ("B", -0.4)]);
        let call = || {
            apply_weight_pipeline(
                &args,
                &RiskConfig::default(),
                PositionMode::LongShort,
                &state,
                &BTreeMap::new(),
                &BTreeSet::new(),
            )
        };
        assert_eq!(call(), call());
        assert_eq!(state, RiskState::new(1000.0));
    }
}
