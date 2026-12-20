//! Simulation: the backtest configuration, the fill model, the per-bar step, the ledger loop and
//! the result (Spec 10).
//!
//! The weight pipeline, stops and breakers plug into [`step`] through its `WeightPipeline` seam
//! and its reserved steps; they are added by the risk lane.

pub mod config;
pub mod fills;
pub mod future;
mod history;
pub mod kinds;
pub mod ledger;
pub mod result;
pub mod step;
pub mod stock;
pub mod summary;
pub mod weights;
