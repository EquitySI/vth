//! `vt-frame`: `Series` and `DataFrame` for alpha code (Spec 04, Spec 25 section 8).
//!
//! Pure: no disk, network, environment, clock or PyO3. A [`DataFrame`] owns a Polars frame sorted
//! by `(symbol, datetime)` plus two indexes computed once ([`PanelIndex`]); a [`Series`] has
//! exactly one value per row of its parent. Time-axis operations run per symbol segment,
//! cross-sectional ones per datetime group. The `ta` operators and kernels are added by the TA
//! lane in `ta/` and `kernels/`.

pub mod blocked;
pub mod causality;
pub mod dataframe;
pub mod index;
pub mod indicators;
pub mod kernels;
pub mod rolling;
pub mod series;
pub mod series_elem;
mod series_expr;
pub mod series_ops;
pub mod series_time;
pub mod ta;

pub use dataframe::DataFrame;
pub use index::PanelIndex;
pub use rolling::{Ewm, Rolling};
pub use series::{DType, Parent, Series, SeriesRows, Values};
pub use series_ops::{BinOp, CastTo, CmpOp, LogicOp, Operand, Scalar};
