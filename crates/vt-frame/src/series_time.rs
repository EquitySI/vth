//! Time-axis methods of `Series` (Spec 04, section 6.3): per symbol, in datetime order.
//!
//! Every method runs on the rows of one symbol at a time, so nothing crosses the boundary between
//! two symbols. `shift(k<0)` and `bfill()` look at the future and raise `LookaheadBiasError`
//! outside `target_context()`. The cumulative methods depend on the first bar of the panel; see
//! Spec 06, section 5.

use vt_core::error::{VtError, VtResult};

use crate::causality::require_forward;
use crate::index::PanelIndex;
use crate::rolling::{Ewm, Rolling};
use crate::series::{Series, Values};

/// Applies `f` to the slice of every symbol segment and joins the results in row order.
fn per_segment<T: Clone>(
    index: &PanelIndex,
    values: &[Option<T>],
    f: impl Fn(&[Option<T>]) -> Vec<Option<T>>,
) -> Vec<Option<T>> {
    let mut out = Vec::with_capacity(values.len());
    for range in index.segments() {
        out.extend(f(values.get(range).unwrap_or(&[])));
    }
    out
}

fn shifted<T: Clone>(segment: &[Option<T>], periods: i64) -> Vec<Option<T>> {
    let n = segment.len();
    let k = usize::try_from(periods.unsigned_abs()).unwrap_or(usize::MAX);
    (0..n)
        .map(|i| {
            let source = if periods >= 0 {
                i.checked_sub(k)
            } else {
                i.checked_add(k).filter(|j| *j < n)
            };
            source.and_then(|j| segment.get(j)).cloned().flatten()
        })
        .collect()
}

fn forward_filled<T: Clone>(segment: &[Option<T>], limit: Option<usize>) -> Vec<Option<T>> {
    let mut last: Option<&T> = None;
    let mut run = 0usize;
    segment
        .iter()
        .map(|v| match v {
            Some(x) => {
                last = Some(x);
                run = 0;
                Some(x.clone())
            }
            None => {
                run += 1;
                last.filter(|_| limit.is_none_or(|l| run <= l)).cloned()
            }
        })
        .collect()
}

fn backward_filled<T: Clone>(segment: &[Option<T>]) -> Vec<Option<T>> {
    let mut next: Option<&T> = None;
    let mut out: Vec<Option<T>> = segment
        .iter()
        .rev()
        .map(|v| match v {
            Some(x) => {
                next = Some(x);
                Some(x.clone())
            }
            None => next.cloned(),
        })
        .collect();
    out.reverse();
    out
}

fn lagged(
    segment: &[Option<f64>],
    periods: usize,
    f: impl Fn(f64, f64) -> Option<f64>,
) -> Vec<Option<f64>> {
    segment
        .iter()
        .enumerate()
        .map(|(i, v)| {
            let previous = i
                .checked_sub(periods)
                .and_then(|j| segment.get(j))
                .copied()
                .flatten();
            match (v, previous) {
                (Some(now), Some(before)) => f(*now, before),
                _ => None,
            }
        })
        .collect()
}

fn cumulative(
    segment: &[Option<f64>],
    start: Option<f64>,
    step: impl Fn(f64, f64) -> f64,
) -> Vec<Option<f64>> {
    let mut acc = start;
    segment
        .iter()
        .map(|v| {
            let x = (*v)?;
            let next = acc.map_or(x, |a| step(a, x));
            acc = Some(next);
            Some(next)
        })
        .collect()
}

fn require_periods(what: &str, periods: i64) -> VtResult<usize> {
    usize::try_from(periods)
        .ok()
        .filter(|p| *p >= 1)
        .ok_or_else(|| {
            VtError::config(format!(
                "{what} needs periods >= 1, got {periods}. Pass a positive number of bars; \
             look-ahead is not available here."
            ))
        })
}

impl Series {
    /// Moves values `periods` bars later within each symbol; the first `periods` rows of each
    /// symbol become null. `periods < 0` looks at the future and needs `target_context()`.
    pub fn shift(&self, periods: i64) -> VtResult<Series> {
        if periods < 0 {
            require_forward(&format!("shift({periods})"))?;
        }
        let index = self.index();
        let values = match self.values()? {
            Values::F64(v) => Values::F64(per_segment(index, &v, |s| shifted(s, periods))),
            Values::I64(v) => Values::I64(per_segment(index, &v, |s| shifted(s, periods))),
            Values::Bool(v) => Values::Bool(per_segment(index, &v, |s| shifted(s, periods))),
            Values::Str(v) => Values::Str(per_segment(index, &v, |s| shifted(s, periods))),
            Values::Datetime(v) => {
                Values::Datetime(per_segment(index, &v, |s| shifted(s, periods)))
            }
        };
        self.like(values)
    }

    /// `x[t] - x[t - periods]` per symbol (`periods >= 1`).
    pub fn diff(&self, periods: i64) -> VtResult<Series> {
        let k = require_periods("diff", periods)?;
        self.map_segments(|s| lagged(s, k, |now, before| Some(now - before)))
    }

    /// `x[t] / x[t - periods] - 1` per symbol (`periods >= 1`); a zero denominator gives null.
    pub fn pct_change(&self, periods: i64) -> VtResult<Series> {
        let k = require_periods("pct_change", periods)?;
        self.map_segments(|s| {
            lagged(s, k, |now, before| {
                (before != 0.0).then(|| now / before - 1.0)
            })
        })
    }

    /// Forward fill within each symbol; `limit` caps the number of consecutive fills.
    pub fn ffill(&self, limit: Option<usize>) -> VtResult<Series> {
        let index = self.index();
        let values = match self.values()? {
            Values::F64(v) => Values::F64(per_segment(index, &v, |s| forward_filled(s, limit))),
            Values::I64(v) => Values::I64(per_segment(index, &v, |s| forward_filled(s, limit))),
            Values::Bool(v) => Values::Bool(per_segment(index, &v, |s| forward_filled(s, limit))),
            Values::Str(v) => Values::Str(per_segment(index, &v, |s| forward_filled(s, limit))),
            Values::Datetime(v) => {
                Values::Datetime(per_segment(index, &v, |s| forward_filled(s, limit)))
            }
        };
        self.like(values)
    }

    /// Backward fill within each symbol. Uses future bars: needs `target_context()`.
    pub fn bfill(&self) -> VtResult<Series> {
        require_forward("bfill()")?;
        let index = self.index();
        let values = match self.values()? {
            Values::F64(v) => Values::F64(per_segment(index, &v, backward_filled)),
            Values::I64(v) => Values::I64(per_segment(index, &v, backward_filled)),
            Values::Bool(v) => Values::Bool(per_segment(index, &v, backward_filled)),
            Values::Str(v) => Values::Str(per_segment(index, &v, backward_filled)),
            Values::Datetime(v) => Values::Datetime(per_segment(index, &v, backward_filled)),
        };
        self.like(values)
    }

    /// Running sum per symbol. Nulls stay null and do not reset the sum. **Cumulative**: the
    /// result depends on the first bar of the panel.
    pub fn cumsum(&self) -> VtResult<Series> {
        self.map_segments(|s| cumulative(s, None, |a, x| a + x))
    }

    /// Running product per symbol; see [`Series::cumsum`] for null handling.
    pub fn cumprod(&self) -> VtResult<Series> {
        self.map_segments(|s| cumulative(s, None, |a, x| a * x))
    }

    /// Running maximum per symbol; see [`Series::cumsum`] for null handling.
    pub fn cummax(&self) -> VtResult<Series> {
        self.map_segments(|s| cumulative(s, None, f64::max))
    }

    /// Running minimum per symbol; see [`Series::cumsum`] for null handling.
    pub fn cummin(&self) -> VtResult<Series> {
        self.map_segments(|s| cumulative(s, None, f64::min))
    }

    /// A rolling window of `window` bars per symbol. The result is null until the window has
    /// `min_periods` non-null values (default: `window`, so until the window is full).
    pub fn rolling(&self, window: usize, min_periods: Option<usize>) -> VtResult<Rolling> {
        Rolling::new(self.clone(), window, min_periods)
    }

    /// An exponentially weighted window per symbol; give exactly one of `span`, `halflife`,
    /// `alpha`.
    pub fn ewm(
        &self,
        span: Option<f64>,
        halflife: Option<f64>,
        alpha: Option<f64>,
        adjust: bool,
        min_periods: Option<usize>,
    ) -> VtResult<Ewm> {
        Ewm::new(self.clone(), span, halflife, alpha, adjust, min_periods)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::causality::TargetGuard;
    use crate::series::testkit::*;
    use vt_core::error::ErrorKind;

    fn close() -> Series {
        two_symbol_panel().column("close").unwrap()
    }

    #[test]
    fn shift_gives_null_in_the_first_row_of_each_symbol() {
        let shifted = close().shift(1).unwrap();
        assert_eq!(
            floats(&shifted),
            vec![None, Some(1.0), Some(2.0), None, Some(10.0), Some(20.0)]
        );
        let by_two = close().shift(2).unwrap();
        assert_eq!(
            floats(&by_two),
            vec![None, None, Some(1.0), None, None, Some(10.0)]
        );
        assert_eq!(floats(&close().shift(0).unwrap()), floats(&close()));
    }

    #[test]
    fn shift_works_on_every_dtype() {
        let df = two_symbol_panel();
        let flags = df
            .column("close")
            .unwrap()
            .gt(1.5)
            .unwrap()
            .shift(1)
            .unwrap();
        assert_eq!(
            flags.bool_values().unwrap()[..3],
            [None, Some(false), Some(true)]
        );
        let sym = df.column("symbol").unwrap().shift(1).unwrap();
        assert_eq!(
            sym.values().unwrap(),
            Values::Str(vec![
                None,
                Some("A".into()),
                Some("A".into()),
                None,
                Some("B".into()),
                Some("B".into())
            ])
        );
        let dt = df.column("datetime").unwrap().shift(1).unwrap();
        assert!(
            matches!(dt.values().unwrap(), Values::Datetime(v) if v[0].is_none() && v[1] == Some(H))
        );
    }

    #[test]
    fn negative_shift_needs_target_context() {
        let err = close().shift(-1).unwrap_err();
        assert_eq!(err.kind, ErrorKind::Lookahead);
        let _guard = TargetGuard::enter().unwrap();
        let ahead = close().shift(-1).unwrap();
        assert_eq!(
            floats(&ahead),
            vec![Some(2.0), Some(3.0), None, Some(20.0), Some(30.0), None]
        );
    }

    #[test]
    fn bfill_needs_target_context_and_fills_within_a_symbol() {
        let c = close();
        let holes = c
            .where_(&c.ne(2.0).unwrap().and(&c.ne(30.0).unwrap()).unwrap(), None)
            .unwrap();
        assert_eq!(holes.bfill().unwrap_err().kind, ErrorKind::Lookahead);
        let _guard = TargetGuard::enter().unwrap();
        // A: 1,null,3 -> 1,3,3 ; B: 10,20,null -> 10,20,null (nothing after to fill from)
        assert_eq!(
            floats(&holes.bfill().unwrap()),
            vec![
                Some(1.0),
                Some(3.0),
                Some(3.0),
                Some(10.0),
                Some(20.0),
                None
            ]
        );
    }

    #[test]
    fn diff_and_pct_change_are_per_symbol() {
        assert_eq!(
            floats(&close().diff(1).unwrap()),
            vec![None, Some(1.0), Some(1.0), None, Some(10.0), Some(10.0)]
        );
        assert_eq!(
            floats(&close().diff(2).unwrap()),
            vec![None, None, Some(2.0), None, None, Some(20.0)]
        );
        let pct = floats(&close().pct_change(1).unwrap());
        assert_eq!(pct[..3], [None, Some(1.0), Some(0.5)]);
        assert_eq!(pct[3], None);
        assert_eq!(pct[4], Some(1.0));
    }

    #[test]
    fn diff_and_pct_change_reject_non_positive_periods() {
        for periods in [0, -1] {
            assert_eq!(close().diff(periods).unwrap_err().kind, ErrorKind::Config);
            assert_eq!(
                close().pct_change(periods).unwrap_err().kind,
                ErrorKind::Config
            );
        }
    }

    #[test]
    fn pct_change_by_zero_gives_null() {
        let df = panel(&[("A", 1, 1.0), ("A", 2, 2.0), ("A", 3, 3.0)]);
        let c = df.column("close").unwrap();
        let zero_first = c.sub(1.0).unwrap(); // 0, 1, 2
        assert_eq!(
            floats(&zero_first.pct_change(1).unwrap()),
            vec![None, None, Some(1.0)]
        );
    }

    #[test]
    fn ffill_fills_within_a_symbol_and_honours_the_limit() {
        let c = close();
        let holes = c
            .where_(
                &c.ne(2.0)
                    .unwrap()
                    .and(&c.ne(3.0).unwrap())
                    .unwrap()
                    .and(&c.ne(10.0).unwrap())
                    .unwrap(),
                None,
            )
            .unwrap();
        // A: 1,null,null  B: null,20,30
        assert_eq!(
            floats(&holes.ffill(None).unwrap()),
            vec![
                Some(1.0),
                Some(1.0),
                Some(1.0),
                None,
                Some(20.0),
                Some(30.0)
            ]
        );
        assert_eq!(
            floats(&holes.ffill(Some(1)).unwrap()),
            vec![Some(1.0), Some(1.0), None, None, Some(20.0), Some(30.0)]
        );
    }

    #[test]
    fn ffill_does_not_leak_across_symbols() {
        // last bar of A is null; the first bar of B must stay null (B has no earlier value)
        let df = panel(&[("A", 1, 1.0), ("A", 2, 2.0), ("B", 1, 9.0), ("B", 2, 8.0)]);
        let c = df.column("close").unwrap();
        let holes = c
            .where_(&c.ne(2.0).unwrap().and(&c.ne(9.0).unwrap()).unwrap(), None)
            .unwrap();
        assert_eq!(
            floats(&holes.ffill(None).unwrap()),
            vec![Some(1.0), Some(1.0), None, Some(8.0)]
        );
    }

    #[test]
    fn cumulative_methods_run_per_symbol_and_skip_nulls() {
        let c = close();
        assert_eq!(
            floats(&c.cumsum().unwrap()),
            vec![
                Some(1.0),
                Some(3.0),
                Some(6.0),
                Some(10.0),
                Some(30.0),
                Some(60.0)
            ]
        );
        assert_eq!(floats(&c.cumprod().unwrap())[2], Some(6.0));
        assert_eq!(floats(&c.cummax().unwrap()), floats(&c));
        let falling = c.neg().unwrap();
        assert_eq!(floats(&falling.cummin().unwrap()), floats(&falling));
        assert_eq!(
            floats(&falling.cummax().unwrap())[..3],
            [Some(-1.0), Some(-1.0), Some(-1.0)]
        );
        let holes = c.where_(&c.ne(2.0).unwrap(), None).unwrap();
        assert_eq!(
            floats(&holes.cumsum().unwrap())[..3],
            [Some(1.0), None, Some(4.0)]
        );
    }

    #[test]
    fn two_symbol_isolation_for_time_axis_ops() {
        let only_a = panel(&[("A", 1, 1.0), ("A", 2, 2.0), ("A", 3, 3.0)])
            .column("close")
            .unwrap();
        let both = close();
        type Op = fn(&Series) -> Series;
        let ops: [(&str, Op); 6] = [
            ("shift", |s| s.shift(1).unwrap()),
            ("diff", |s| s.diff(1).unwrap()),
            ("pct_change", |s| s.pct_change(1).unwrap()),
            ("ffill", |s| s.ffill(None).unwrap()),
            ("cumsum", |s| s.cumsum().unwrap()),
            ("cummax", |s| s.cummax().unwrap()),
        ];
        for (name, op) in ops {
            assert_eq!(floats(&op(&both))[..3], floats(&op(&only_a))[..], "{name}");
        }
    }
}
