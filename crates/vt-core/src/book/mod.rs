//! Books: one backtest with one currency and one or two legs (Spec 10, section 13).
//!
//! A leg has its own profile, dataset and account; the book adds the legs up. [`check_book`]
//! lists every problem the core can see before any computation; [`run_book`] runs the legs over
//! their own days and decides on the days they share.

pub mod check;
pub mod config;
pub(crate) mod data;
pub mod engine;
#[cfg(test)]
mod fixtures;
pub mod hedge;
pub mod result;

pub use check::check_book;
pub use config::{BookConfig, HedgeRule, LegInput};
pub use engine::run_book;
pub use result::{BookResult, LegResult};
