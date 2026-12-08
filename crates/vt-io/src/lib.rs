//! `vt-io`: the only crate that touches disk. It holds the OHLCV store: one time-major Parquet
//! dataset per bar size (`1m`, `1d`), tail-deduped appends, selections, panels and merges, all on
//! the Polars crate (Spec 25, Spec 27 section 6a). It also reads a dataset file into a panel and
//! holds the write lock that processes share (Spec 27, sections 11.5 and 11.6), and it keeps the
//! data cache of a process (section 12).

pub mod cache;
pub mod export;
pub mod lock;
pub mod panel;
pub mod read;
pub mod select;
pub mod store;

pub use cache::{CacheHost, CacheStatus, DataCache, EntryStatus};
pub use export::write_backtest_result;
pub use lock::{FileLock, LOCK_WAIT};
pub use panel::{interval_seconds, InstrumentSummary, Panel, PanelSelection};
pub use read::{load_dataset, DatasetCut};
pub use select::{Filter, Op, Selection, Value};
pub use store::{merge_tail, BarMeta, Store, STORED};
