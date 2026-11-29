//! `vt-io`: the only crate that touches disk. It holds the OHLCV store: one time-major Parquet
//! dataset per bar size (`1m`, `1d`), tail-deduped appends, selections, panels and merges, all on
//! the Polars crate (Spec 25, Spec 27 section 6a).

pub mod export;
pub mod panel;
pub mod select;
pub mod store;

pub use export::write_backtest_result;
pub use panel::{interval_seconds, InstrumentSummary, Panel, PanelSelection};
pub use select::{Filter, Op, Selection, Value};
pub use store::{merge_tail, BarMeta, Store, STORED};
