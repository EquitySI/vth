//! WGT-R1 (Spec 43, section 3.10): the limits that hold after the weight pipeline.
#![allow(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::panic,
    clippy::indexing_slicing,
    reason = "tests may use them"
)]

#[path = "logic_ranges.rs"]
mod logic_ranges;

use std::collections::{BTreeMap, BTreeSet};

use logic_ranges::rule;
use proptest::prelude::*;
use vt_core::risk::config::RiskConfig;
use vt_core::risk::state::{BlockState, RiskState};
use vt_core::risk::weights::apply_weight_pipeline;
use vt_core::types::PositionMode;

/// The tolerance of the rule, relative to a limit.
const SLACK: f64 = 1e-12;

/// Above every sum of drawn weights: a gross limit that is off.
const NO_LIMIT: f64 = 1e12;

#[derive(Debug, Clone)]
struct Case {
    /// Weight, sector (0: none), blocked after a stop, closed by a time stop.
    symbols: Vec<(f64, u8, bool, bool)>,
    asset: Option<f64>,
    sector: Option<f64>,
    gross: f64,
    mode: PositionMode,
    halted: bool,
}

fn cases() -> impl Strategy<Value = Case> {
    let weight = prop_oneof![
        6 => -2.0f64..2.0,
        2 => prop::sample::select(vec![0.0, 0.1, 0.25, 0.5, 1.0, -0.1, -0.25, -0.5, -1.0]),
        1 => (-12.0f64..6.0, any::<bool>()).prop_map(|(size, long)| {
            libm::pow(10.0, size) * if long { 1.0 } else { -1.0 }
        }),
        1 => prop::sample::select(vec![f64::NAN, -0.0]),
    ];
    let limit = || {
        prop_oneof![
            prop::sample::select(vec![0.1, 0.25, 0.3, 0.5, 1.0]),
            0.001f64..1.0
        ]
    };
    (
        prop::collection::vec(
            (
                weight,
                0u8..4,
                prop::bool::weighted(0.1),
                prop::bool::weighted(0.05),
            ),
            1..=12,
        ),
        prop::option::of(limit()),
        prop::option::of(limit()),
        prop_oneof![
            prop::sample::select(vec![0.5, 1.0, 1.5, 2.0, 3.0, 5.0]),
            0.01f64..5.0
        ],
        prop::sample::select(vec![
            PositionMode::LongOnly,
            PositionMode::ShortOnly,
            PositionMode::LongShort,
            PositionMode::LongShortBalanced,
        ]),
        prop::bool::weighted(0.1),
    )
        .prop_map(|(symbols, asset, sector, gross, mode, halted)| Case {
            symbols,
            asset,
            sector,
            gross,
            mode,
            halted,
        })
}

fn name(n: usize) -> String {
    format!("S{n:02}")
}

/// The real pipeline with these limits, for the symbols of the case in order.
fn weights(
    case: &Case,
    asset: Option<f64>,
    sector: Option<f64>,
    balance: bool,
    gross: f64,
) -> Vec<f64> {
    let symbols = || case.symbols.iter().enumerate();
    let raw: BTreeMap<String, f64> = symbols().map(|(n, s)| (name(n), s.0)).collect();
    let sectors = symbols()
        .filter(|(_, s)| s.1 > 0)
        .map(|(n, s)| (name(n), format!("sector {}", s.1)))
        .collect();
    let mut state = RiskState::new(1_000.0);
    state.halted = case.halted;
    for (n, _) in symbols().filter(|(_, s)| s.2) {
        let block = BlockState {
            sign: 1,
            bars_since_stop: 0,
            released_seen: false,
        };
        state.blocked.insert(name(n), block);
    }
    let closed: BTreeSet<String> = symbols()
        .filter(|(_, s)| s.3)
        .map(|(n, _)| name(n))
        .collect();
    let config = RiskConfig {
        max_asset_weight: asset,
        max_sector_weight: sector,
        max_gross_leverage: gross,
        ..RiskConfig::default()
    };
    let mode = match case.mode {
        PositionMode::LongShortBalanced if !balance => PositionMode::LongShort,
        mode => mode,
    };
    let out = apply_weight_pipeline(&raw, &config, mode, &state, &sectors, &closed);
    assert!(out.keys().eq(raw.keys()), "every symbol has a weight");
    out.values().map(|(weight, _)| *weight).collect()
}

fn wgt_r1(case: &Case) -> Result<(), String> {
    let all = weights(case, case.asset, case.sector, true, case.gross);
    let wrong = |what: String| Err(format!("WGT-R1: {case:?}, expected {what}, got {all:?}"));
    let within = |sum: f64, limit: f64| sum <= limit * (1.0 + SLACK);

    // Each step alone: the pipeline with one more limit on than before.
    let raw: Vec<f64> = case
        .symbols
        .iter()
        .map(|s| if s.0.is_nan() { 0.0 } else { s.0 })
        .collect();
    let steps = [
        (
            "the stop, the halt or the mode",
            weights(case, None, None, false, NO_LIMIT),
        ),
        (
            "the asset cap",
            weights(case, case.asset, None, false, NO_LIMIT),
        ),
        (
            "the sector cap",
            weights(case, case.asset, case.sector, false, NO_LIMIT),
        ),
        (
            "the balance",
            weights(case, case.asset, case.sector, true, NO_LIMIT),
        ),
        ("the gross limit", all.clone()),
    ];
    let mut before = &raw;
    for (step, after) in &steps {
        for (n, (old, new)) in before.iter().zip(after).enumerate() {
            if new.abs() > old.abs() || (*new != 0.0 && new.signum() != old.signum()) {
                return wrong(format!(
                    "{step} to make S{n:02} no larger than {old}, not {new}"
                ));
            }
        }
        before = after;
    }

    for (n, (weight, symbol)) in all.iter().zip(&case.symbols).enumerate() {
        if (case.halted || symbol.2 || symbol.3) && *weight != 0.0 {
            return wrong(format!("S{n:02} at 0, halted or stopped"));
        }
        let side = match case.mode {
            PositionMode::LongOnly => *weight >= 0.0,
            PositionMode::ShortOnly => *weight <= 0.0,
            PositionMode::LongShort | PositionMode::LongShortBalanced => true,
        };
        if !side {
            return wrong(format!("S{n:02} on the side of the mode"));
        }
        if case.asset.is_some_and(|cap| !within(weight.abs(), cap)) {
            return wrong(format!("S{n:02} within the asset cap"));
        }
    }
    for sector in 1..4 {
        let sum: f64 = all
            .iter()
            .zip(&case.symbols)
            .filter(|(_, s)| s.1 == sector)
            .map(|(w, _)| w.abs())
            .sum();
        if case.sector.is_some_and(|cap| !within(sum, cap)) {
            return wrong(format!("sector {sector} within its cap, not {sum}"));
        }
    }
    let gross: f64 = all.iter().map(|w| w.abs()).sum();
    if !within(gross, case.gross) {
        return wrong(format!("a gross weight within {}, not {gross}", case.gross));
    }
    let net: f64 = all.iter().sum();
    if case.mode == PositionMode::LongShortBalanced && net.abs() > SLACK * gross {
        return wrong(format!("a net weight of 0, not {net}"));
    }
    Ok(())
}

/// Gross 1.5 with a limit of 1.
fn over_the_limit() -> Case {
    Case {
        symbols: vec![(0.9, 0, false, false), (0.6, 0, false, false)],
        asset: None,
        sector: None,
        gross: 1.0,
        mode: PositionMode::LongOnly,
        halted: false,
    }
}

#[test]
fn wgt_r1_every_limit_holds_and_no_step_scales_up() {
    let halted = Case {
        halted: true,
        ..over_the_limit()
    };
    rule(&[over_the_limit(), halted], &cases(), wgt_r1);
}

#[test]
fn a_gross_weight_of_1_5_is_cut_by_a_third() {
    let case = over_the_limit();
    let got = weights(&case, None, None, true, 1.0);
    for (weight, (raw, ..)) in got.iter().zip(&case.symbols) {
        assert!((weight - raw * 2.0 / 3.0).abs() <= SLACK, "{got:?}");
    }
}
