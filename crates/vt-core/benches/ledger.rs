//! `criterion` benchmarks of the backtest ledger alone: `run_backtest` on a panel and fixed
//! weights, with no alpha (Spec 25 section 14, Spec 02 section 7, Spec 20 section 10).
//!
//! | Bench | Data | Budget |
//! |---|---|---|
//! | `ledger/8x4320` | 8 symbols x 4,320 hourly bars | under 50 ms |
//! | `ledger/100x10000` | 100 symbols x 10,000 hourly bars | under 5 s |
//!
//! Criterion reports the time; it does not fail on a budget. `tests/python/test_perf.py` checks
//! the same two sizes against their budgets through `_core.simulate`. Run with
//! `cargo bench -p vt-core --bench ledger`.

use std::collections::BTreeMap;
use std::hint::black_box;
use std::time::Duration;

use criterion::Criterion;
use polars::prelude::{DataFrame, NamedFrom, Series};
use serde_json::json;
use vt_core::error::{VtError, VtResult};
use vt_core::panel::datetime_series;
use vt_core::profile::MarketProfile;
use vt_core::risk::config::RiskConfig;
use vt_core::rules::Instruments;
use vt_core::sim::config::BacktestConfig;
use vt_core::sim::ledger::{run_backtest, BacktestInput};

const HOUR_NS: i64 = 3_600 * 1_000_000_000;
/// 2024-01-01T01:00:00Z, the end of the first bar.
const FIRST_BAR_END_NS: i64 = 1_704_070_800 * 1_000_000_000;

/// One panel and one raw weight per row.
struct Case {
    panel: DataFrame,
    weights: Vec<Option<f64>>,
}

/// A deterministic panel sorted by `(symbol, datetime)`: each symbol's close follows its own
/// sine wave, and the weight switches the symbol in and out every 24 bars, so the ledger trades.
fn case(symbols: usize, bars: usize) -> VtResult<Case> {
    let rows = symbols * bars;
    let mut times = Vec::with_capacity(rows);
    let mut names = Vec::with_capacity(rows);
    let mut open = Vec::with_capacity(rows);
    let mut high = Vec::with_capacity(rows);
    let mut low = Vec::with_capacity(rows);
    let mut close = Vec::with_capacity(rows);
    let mut volume = Vec::with_capacity(rows);
    let mut weights = Vec::with_capacity(rows);
    let share = 1.0 / symbols as f64;
    for s in 0..symbols {
        let name = format!("S{s:03}USDT");
        let phase = s as f64;
        let mut previous = 100.0 + 10.0 * libm::sin(phase);
        for b in 0..bars {
            let t = b as f64;
            let price = 100.0 + 10.0 * libm::sin(phase + t / 50.0) + 0.5 * libm::cos(t / 3.0);
            times.push(FIRST_BAR_END_NS + b as i64 * HOUR_NS);
            names.push(name.clone());
            open.push(previous);
            high.push(previous.max(price) * 1.001);
            low.push(previous.min(price) * 0.999);
            close.push(price);
            volume.push(1.0e6);
            weights.push(Some(if (b / 24 + s) % 2 == 0 { share } else { 0.0 }));
            previous = price;
        }
    }
    let panel = DataFrame::new(
        rows,
        vec![
            datetime_series("datetime", times)?.into(),
            Series::new("symbol".into(), names).into(),
            Series::new("open".into(), open).into(),
            Series::new("high".into(), high).into(),
            Series::new("low".into(), low).into(),
            Series::new("close".into(), close).into(),
            Series::new("volume".into(), volume).into(),
        ],
    )
    .map_err(|e| VtError::data(e.to_string()))?;
    Ok(Case { panel, weights })
}

fn profile() -> VtResult<MarketProfile> {
    MarketProfile::from_dict(&json!({
        "market_id": "bench", "currency": "USDT", "timezone": "UTC",
        "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
        "allow_short": false, "max_leverage": 1.0,
        "lot_size": 0.0001, "min_notional": 5.0, "taker_fee_bps": 10.0
    }))
}

/// The ledger alone: no alpha and no look-ahead pre-check.
fn config() -> BacktestConfig {
    BacktestConfig {
        check: false,
        ..BacktestConfig::default()
    }
}

fn bench_size(c: &mut Criterion, symbols: usize, bars: usize, samples: usize) -> VtResult<()> {
    let Case { panel, weights } = case(symbols, bars)?;
    let profile = profile()?;
    let config = config();
    let risk = RiskConfig::default();
    let instruments = Instruments::new();
    let sectors = BTreeMap::new();
    let input = BacktestInput {
        panel: &panel,
        weights: &weights,
        profile: &profile,
        config: &config,
        risk: &risk,
        instruments: &instruments,
        sectors: &sectors,
    };
    // A failing run would time an error path; refuse to bench it.
    run_backtest(&input, None)?;
    let mut group = c.benchmark_group("ledger");
    group.sample_size(samples);
    group.measurement_time(Duration::from_secs(10));
    group.bench_function(format!("{symbols}x{bars}"), |b| {
        b.iter(|| black_box(run_backtest(black_box(&input), None)))
    });
    group.finish();
    Ok(())
}

fn ledger(c: &mut Criterion) {
    for (symbols, bars, samples) in [(8, 4_320, 50), (100, 10_000, 10)] {
        if let Err(err) = bench_size(c, symbols, bars, samples) {
            abort_setup(&err.to_string());
        }
    }
}

/// A set-up failure stops the bench with its message instead of timing an error path.
#[allow(
    clippy::panic,
    reason = "a bench that cannot set up must stop, not report a time"
)]
fn abort_setup(message: &str) -> ! {
    panic!("ledger bench set-up failed: {message}")
}

fn main() {
    let mut criterion = Criterion::default().configure_from_args();
    ledger(&mut criterion);
    criterion.final_summary();
}
