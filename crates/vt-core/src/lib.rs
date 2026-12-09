//! `vt-core`: the pure domain core of Vector Trading Harness.
//!
//! Types, errors, column schema, progress and cancellation, the panel contract, the market
//! profile, the trading calendar, the configuration objects, the simulated account, the
//! reconciler, the fill model, the backtest ledger and the metrics. No disk, network, database,
//! process, environment or clock access and no PyO3 (Spec 25, section 5.1). Later lanes add the
//! account, reconciler, weight pipeline, simulator and metrics next to these modules.

pub mod account;
pub mod blend;
pub mod book;
pub mod calendar;
pub mod dict;
pub mod error;
pub mod metrics;
pub mod panel;
pub mod positions;
pub mod profile;
pub mod progress;
pub mod reconciler;
pub mod risk;
pub mod rules;
pub mod schedule;
pub mod schema;
pub mod sim;
pub mod sim_account;
pub mod types;
