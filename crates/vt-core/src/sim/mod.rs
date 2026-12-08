//! Simulation: the backtest configuration, the fill model, the per-bar step, the ledger loop and
//! the result (Spec 10).
//!
//! The weight pipeline, stops and breakers plug into [`step`] through its `WeightPipeline` seam
//! and its reserved steps; they are added by the risk lane.

pub mod config;
pub mod fills;
mod history;
pub mod ledger;
pub mod result;
pub mod step;
pub mod summary;
