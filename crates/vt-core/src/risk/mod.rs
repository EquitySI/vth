//! Risk controls: the configuration, the weight pipeline, stops, breakers and the state they
//! share (Spec 09).
//!
//! [`config`] holds `RiskConfig`. [`weights`] is the pure pipeline from raw to allowed weights,
//! [`stops`] and [`breakers`] are the pure trigger rules, [`state`] is the only mutable risk
//! data and [`engine`] drives all of them bar by bar for the simulator.

pub mod book;
pub mod breakers;
pub mod config;
pub mod engine;
pub mod state;
pub mod stops;
pub mod weights;
