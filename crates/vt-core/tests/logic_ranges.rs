//! The number ranges of the money rules (Spec 43, section 3.10), and the generators that draw from
//! them. `logic_reconciler.rs` and `logic_account.rs` include this file as a module, so there is one
//! generator, and the tests at the end hold it to `vector_trading/extensions/logic/ranges.json`.
#![allow(
    dead_code,
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::panic,
    clippy::indexing_slicing,
    reason = "tests may use them, and no suite uses all of the module"
)]

use std::collections::BTreeMap;
use std::sync::Arc;

use proptest::prelude::*;
use proptest::strategy::ValueTree;
use proptest::test_runner::TestRunner;
use serde::Deserialize;
use serde_json::json;
use vt_core::profile::MarketProfile;

/// The most decimal places a [`Dec`] has.
const PLACES: u32 = 12;
const ONE: i128 = 10i128.pow(PLACES);

/// A quantity stays under 1e15 units of its last decimal place (Spec 08, section 3.5): an f64 then
/// holds the decimal without a doubt.
const MAX_UNITS: i128 = 1_000_000_000_000_000;

#[derive(Debug, Clone, Copy, Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Range {
    pub(crate) min: f64,
    pub(crate) max: f64,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Ranges {
    pub(crate) about: String,
    pub(crate) rules: Vec<String>,
    pub(crate) decimal_places: u32,
    pub(crate) profile: BTreeMap<String, Range>,
    pub(crate) account: BTreeMap<String, Range>,
}

/// `ranges.json`; a missing or an unknown field fails.
pub(crate) fn ranges() -> Ranges {
    serde_json::from_str(include_str!(
        "../../../vector_trading/extensions/logic/ranges.json"
    ))
    .expect("ranges.json")
}

/// An exact decimal, in units of `1e-12`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub(crate) struct Dec(pub i128);

impl Dec {
    pub(crate) fn of(x: f64) -> Dec {
        let text = format!("{x}");
        let (whole, part) = text.split_once('.').unwrap_or((&text, ""));
        assert!(part.len() <= PLACES as usize, "{x} has over 12 places");
        let units: i128 = format!("{whole}{part:0<12}").parse().expect("a number");
        Dec(units)
    }

    /// The nearest f64.
    pub(crate) fn f64(self) -> f64 {
        format!("{}e-{PLACES}", self.0).parse().expect("a number")
    }

    /// The fewest decimal places that hold it.
    pub(crate) fn places(self) -> u32 {
        (0..=PLACES)
            .find(|p| self.0 % 10i128.pow(PLACES - p) == 0)
            .expect("at most 12")
    }

    /// `count` lots of this size, at most, that an f64 holds without a doubt.
    pub(crate) fn most_lots(self, count: i128) -> i128 {
        let units = self.0 / 10i128.pow(PLACES - self.places());
        count.min((MAX_UNITS - 1) / units).max(1)
    }
}

/// Decimals of `range`: its two ends, one unit of the last place beside a whole number, and values of
/// every size with 0 to `places` decimals.
pub(crate) fn decimals(range: Range, places: u32) -> impl Strategy<Value = Dec> + Clone {
    let (low, high) = (Dec::of(range.min), Dec::of(range.max));
    let from = range.min.max(1e-12);
    (0u32..16, 0..=places, 0.0f64..=1.0).prop_map(move |(kind, places, at)| {
        let last = 10i128.pow(PLACES - places);
        let value = from * libm::pow(range.max / from, at);
        let units = match kind {
            0 | 1 => low.0,
            2 | 3 => high.0,
            4 => (value.round() as i128) * ONE + last,
            _ => ((value * libm::pow(10.0, f64::from(places))).round() as i128) * last,
        };
        Dec(units.clamp(low.0, high.0))
    })
}

/// Whole numbers of `range`, of every size.
pub(crate) fn counts(range: Range) -> impl Strategy<Value = i128> + Clone {
    prop_oneof![1 => 1i128..=12, 3 => decimals(range, 0).prop_map(|d| d.0 / ONE)]
}

/// The numbers of a profile.
#[derive(Debug, Clone, Copy)]
pub(crate) struct Market {
    pub(crate) lot_size: Dec,
    pub(crate) min_qty: Dec,
    pub(crate) min_notional: Dec,
    pub(crate) tick_size: Dec,
    pub(crate) taker_fee_bps: Dec,
    pub(crate) maker_fee_bps: Dec,
    pub(crate) max_leverage: Dec,
    pub(crate) allow_short: bool,
}

impl Market {
    /// Each number under its name in `ranges.json`.
    pub(crate) fn numbers(&self) -> [(&'static str, Dec); 7] {
        [
            ("lot_size", self.lot_size),
            ("min_qty", self.min_qty),
            ("min_notional", self.min_notional),
            ("tick_size", self.tick_size),
            ("taker_fee_bps", self.taker_fee_bps),
            ("maker_fee_bps", self.maker_fee_bps),
            ("max_leverage", self.max_leverage),
        ]
    }

    pub(crate) fn profile(&self) -> Arc<MarketProfile> {
        let mut dict = json!({
            "market_id": "t", "currency": "USDT", "timezone": "UTC",
            "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
            "allow_short": self.allow_short,
        });
        for (name, value) in self.numbers() {
            dict[name] = json!(value.f64());
        }
        Arc::new(MarketProfile::from_dict(&dict).expect("a profile"))
    }
}

/// The market of the examples in Spec 08, section 5: lot 0.01, 10 bps, no minimum.
pub(crate) fn example(max_leverage: f64, allow_short: bool) -> Market {
    Market {
        lot_size: Dec::of(0.01),
        min_qty: Dec::of(0.01),
        min_notional: Dec(0),
        tick_size: Dec::of(0.01),
        taker_fee_bps: Dec::of(10.0),
        maker_fee_bps: Dec::of(10.0),
        max_leverage: Dec::of(max_leverage),
        allow_short,
    }
}

/// Profiles whose numbers are drawn from `ranges.json`.
pub(crate) fn markets() -> impl Strategy<Value = Market> + Clone {
    let ranges = ranges();
    let field = |name: &str| decimals(ranges.profile[name], ranges.decimal_places);
    (
        field("lot_size"),
        prop_oneof![Just(None), field("min_qty").prop_map(Some)],
        field("min_notional"),
        field("tick_size"),
        field("taker_fee_bps"),
        field("maker_fee_bps"),
        field("max_leverage"),
        any::<bool>(),
    )
        .prop_map(
            |(lot, min_qty, notional, tick, taker, maker, leverage, short)| Market {
                lot_size: lot,
                min_qty: min_qty.unwrap_or(lot).max(lot),
                min_notional: notional,
                tick_size: tick,
                taker_fee_bps: taker,
                maker_fee_bps: maker,
                max_leverage: leverage,
                allow_short: short,
            },
        )
}

/// Tries the fixed cases first, those of `logic.json`, then drawn ones: 1,000 in a normal test run,
/// as many as `LOGIC_CASES` says under the gate. `keeps` says what is wrong with a case.
pub(crate) fn rule<S: Strategy>(
    fixed: &[S::Value],
    drawn: &S,
    keeps: impl Fn(&S::Value) -> Result<(), String>,
) {
    for case in fixed {
        let found = keeps(case);
        assert!(found.is_ok(), "{}", found.unwrap_err());
    }
    let cases = std::env::var("LOGIC_CASES").map_or(1_000, |n| n.parse().expect("a number"));
    let config = ProptestConfig {
        cases,
        failure_persistence: None,
        ..ProptestConfig::default()
    };
    let found =
        TestRunner::new(config).run(drawn, |case| keeps(&case).map_err(TestCaseError::fail));
    assert!(found.is_ok(), "{}", found.unwrap_err());
}

/// The numbers of the built-in profile and of the five that left the core for their official
/// plugins, by file name.
fn built_in() -> Vec<(String, BTreeMap<String, f64>)> {
    let root = concat!(env!("CARGO_MANIFEST_DIR"), "/../..");
    let mut found = Vec::new();
    let folders = ["vector_trading/profiles", "tests/fixtures/profiles"];
    for entry in folders
        .iter()
        .flat_map(|folder| std::fs::read_dir(format!("{root}/{folder}")).expect("the profiles"))
    {
        let path = entry.expect("an entry").path();
        if path.extension().is_none_or(|e| e != "yaml") {
            continue;
        }
        let text = std::fs::read_to_string(&path).expect("a profile");
        let numbers = text
            .lines()
            .filter_map(|line| line.split_once(':'))
            .filter_map(|(key, value)| {
                let value = value.split('#').next()?.trim().parse().ok()?;
                Some((key.to_owned(), value))
            })
            .collect();
        found.push((path.display().to_string(), numbers));
    }
    found.sort_by(|a, b| a.0.cmp(&b.0));
    found
}

/// The one range that ends beyond the built-in profiles: a package may have a leverage up to this.
const MAX_LEVERAGE: f64 = 20.0;

/// The largest value of a built-in profile is the end of a range, and every other one lies inside.
/// The one exception is `max_leverage`, which ends at [`MAX_LEVERAGE`].
#[test]
fn ranges_hold_every_built_in_profile() {
    let ranges = ranges();
    assert_eq!(ranges.decimal_places, PLACES);
    let mut largest: BTreeMap<&str, f64> = BTreeMap::new();
    let profiles = built_in();
    assert!(profiles.len() >= 6, "{} built-in profiles", profiles.len());
    for (file, numbers) in &profiles {
        for (name, range) in &ranges.profile {
            // A profile without a smallest quantity takes one lot (Spec 07).
            let value = match numbers.get(name) {
                None if name == "min_qty" => numbers["lot_size"],
                found => *found.unwrap_or_else(|| panic!("{file}: no {name}")),
            };
            let inside = (range.min..=range.max).contains(&value);
            assert!(inside, "{file}: {name} {value} is not in {range:?}");
            assert!(Dec::of(value).places() <= ranges.decimal_places);
            let most = largest.entry(name).or_insert(value);
            *most = most.max(value);
        }
    }
    for (name, range) in &ranges.profile {
        let end = match name.as_str() {
            "max_leverage" => MAX_LEVERAGE,
            other => largest[other],
        };
        assert_eq!(range.max, end, "the end of {name}");
    }
}

/// The generator draws exactly the ranges of the file: nothing outside, both ends of each, and
/// numbers with the most decimals.
#[test]
fn ranges_are_what_the_generators_draw() {
    let ranges = ranges();
    let mut drawn: BTreeMap<&str, (Dec, Dec, u32)> = BTreeMap::new();
    let config = ProptestConfig {
        cases: 3_000,
        failure_persistence: None,
        ..ProptestConfig::default()
    };
    let mut runner = TestRunner::new_with_rng(
        config,
        proptest::test_runner::TestRng::deterministic_rng(
            proptest::test_runner::RngAlgorithm::ChaCha,
        ),
    );
    let markets = markets();
    for _ in 0..3_000 {
        let market = markets.new_tree(&mut runner).expect("a market").current();
        for (name, value) in market.numbers() {
            let seen = drawn.entry(name).or_insert((value, value, 0));
            *seen = (
                seen.0.min(value),
                seen.1.max(value),
                seen.2.max(value.places()),
            );
        }
    }
    assert!(drawn.keys().eq(ranges.profile.keys()), "{:?}", drawn.keys());
    for (name, range) in &ranges.profile {
        let ends = (
            Dec::of(range.min),
            Dec::of(range.max),
            ranges.decimal_places,
        );
        assert_eq!(drawn[name.as_str()], ends, "what is drawn for {name}");
    }
    for name in ["cash_buffer_pct", "price_ticks", "order_lots"] {
        assert!(ranges.account.contains_key(name), "{name}");
    }
    assert_eq!(ranges.account.len(), 3);
}
