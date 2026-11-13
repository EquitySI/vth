//! `Rolling` and `Ewm` windows (Spec 04, section 6.3).
//!
//! `rolling(window)` looks at the last `window` bars of **each symbol**; the result is null until
//! the window holds `min_periods` non-null values (default `window`, so until the window is
//! full). There is no `center=True`. Each output is recomputed from its own window with a fixed
//! operation order, so the value at bar *t* never depends on bars outside the window (the prefix
//! property). `ewm` is a recursive per-symbol filter; nulls in the input give null output and
//! leave the filter state unchanged.

use vt_core::error::{VtError, VtResult};

use crate::series::Series;

/// A rolling window over a `Series`; build it with [`Series::rolling`].
#[derive(Debug, Clone)]
pub struct Rolling {
    series: Series,
    window: usize,
    min_periods: usize,
}

impl Rolling {
    pub(crate) fn new(
        series: Series,
        window: usize,
        min_periods: Option<usize>,
    ) -> VtResult<Rolling> {
        if window < 1 {
            return Err(VtError::config(
                "window must be >= 1, got 0. Pass a positive integer to rolling(window=...).",
            ));
        }
        let min_periods = min_periods.unwrap_or(window);
        if min_periods < 1 || min_periods > window {
            return Err(VtError::config(format!(
                "min_periods must be between 1 and window ({window}), got {min_periods}. \
                 Pass min_periods <= window to rolling(...)."
            )));
        }
        Ok(Rolling {
            series,
            window,
            min_periods,
        })
    }

    /// Window length in bars.
    pub fn window(&self) -> usize {
        self.window
    }

    /// Non-null values required before an output is produced.
    pub fn min_periods(&self) -> usize {
        self.min_periods
    }

    /// Applies `f(values, last)` to every window with enough observations. `values` holds the
    /// window's non-null values in time order; `last` is the newest value of the window (null if
    /// the newest bar is null).
    fn apply<F>(&self, min_periods: usize, f: F) -> VtResult<Series>
    where
        F: Fn(&[f64], Option<f64>) -> Option<f64>,
    {
        let window = self.window;
        self.series.map_segments(|segment| {
            segment
                .iter()
                .enumerate()
                .map(|(i, last)| {
                    let lo = (i + 1).saturating_sub(window);
                    let slice = segment.get(lo..=i).unwrap_or(&[]);
                    let values: Vec<f64> = slice.iter().flatten().copied().collect();
                    if values.len() < min_periods {
                        None
                    } else {
                        f(&values, *last)
                    }
                })
                .collect()
        })
    }

    /// Mean of the window.
    pub fn mean(&self) -> VtResult<Series> {
        self.apply(self.min_periods, |v, _| Some(sum(v) / v.len() as f64))
    }

    /// Sum of the window.
    pub fn sum(&self) -> VtResult<Series> {
        self.apply(self.min_periods, |v, _| Some(sum(v)))
    }

    /// Variance with `ddof` degrees of freedom (default 1); null when `count <= ddof`.
    pub fn var(&self, ddof: usize) -> VtResult<Series> {
        self.apply(self.min_periods, move |v, _| variance(v, ddof))
    }

    /// Standard deviation with `ddof` degrees of freedom (default 1).
    pub fn std(&self, ddof: usize) -> VtResult<Series> {
        self.apply(self.min_periods, move |v, _| {
            variance(v, ddof).map(f64::sqrt)
        })
    }

    /// Smallest value of the window.
    pub fn min(&self) -> VtResult<Series> {
        self.apply(self.min_periods, |v, _| v.iter().copied().reduce(f64::min))
    }

    /// Largest value of the window.
    pub fn max(&self) -> VtResult<Series> {
        self.apply(self.min_periods, |v, _| v.iter().copied().reduce(f64::max))
    }

    /// Median of the window.
    pub fn median(&self) -> VtResult<Series> {
        self.apply(self.min_periods, |v, _| quantile_of(v, 0.5))
    }

    /// Quantile `q` in `[0, 1]` of the window, linear interpolation between neighbours.
    pub fn quantile(&self, q: f64) -> VtResult<Series> {
        if !(0.0..=1.0).contains(&q) {
            return Err(VtError::config(format!(
                "quantile q must be between 0 and 1, got {q}. Pass a fraction such as 0.25."
            )));
        }
        self.apply(self.min_periods, move |v, _| quantile_of(v, q))
    }

    /// Unbiased sample skewness of the window (needs 3 values; null when the window is constant).
    pub fn skew(&self) -> VtResult<Series> {
        self.apply(self.min_periods.max(3), |v, _| skewness(v))
    }

    /// Unbiased excess kurtosis of the window (needs 4 values; null when the window is constant).
    pub fn kurt(&self) -> VtResult<Series> {
        self.apply(self.min_periods.max(4), |v, _| kurtosis(v))
    }

    /// Rank of the newest value inside its window (ties share the average rank). With
    /// `pct=true` the rank is divided by the number of values, so it lies in `(0, 1]`.
    pub fn rank(&self, pct: bool) -> VtResult<Series> {
        self.apply(self.min_periods, move |v, last| {
            let x = last?;
            let less = v.iter().filter(|y| **y < x).count() as f64;
            let equal = v.iter().filter(|y| **y == x).count() as f64;
            let rank = less + (equal + 1.0) / 2.0;
            Some(if pct { rank / v.len() as f64 } else { rank })
        })
    }

    /// `(x - mean) / std` of the newest value against its window (`ddof` default 1); null when
    /// the standard deviation is zero.
    pub fn zscore(&self, ddof: usize) -> VtResult<Series> {
        self.apply(self.min_periods, move |v, last| {
            let x = last?;
            let std = variance(v, ddof)?.sqrt();
            (std > 0.0).then(|| (x - sum(v) / v.len() as f64) / std)
        })
    }

    /// Number of non-null values in the window. Unlike the other methods it ignores
    /// `min_periods`: the first bars of a symbol report their short windows.
    pub fn count(&self) -> VtResult<Series> {
        self.apply(0, |v, _| Some(v.len() as f64))
    }
}

fn sum(values: &[f64]) -> f64 {
    values.iter().fold(0.0, |acc, x| acc + x)
}

fn variance(values: &[f64], ddof: usize) -> Option<f64> {
    let n = values.len();
    if n <= ddof {
        return None;
    }
    let mean = sum(values) / n as f64;
    let squares = values
        .iter()
        .fold(0.0, |acc, x| acc + (x - mean) * (x - mean));
    Some(squares / (n - ddof) as f64)
}

fn quantile_of(values: &[f64], q: f64) -> Option<f64> {
    if values.is_empty() {
        return None;
    }
    let mut sorted = values.to_vec();
    sorted.sort_by(f64::total_cmp);
    let position = q * (sorted.len() - 1) as f64;
    let lower = position.floor();
    let fraction = position - lower;
    let lo = sorted.get(lower as usize).copied()?;
    let hi = sorted.get(lower as usize + 1).copied().unwrap_or(lo);
    Some(if fraction == 0.0 {
        lo
    } else {
        lo + (hi - lo) * fraction
    })
}

fn standardized_moment(values: &[f64], power: i32) -> Option<(f64, f64)> {
    let n = values.len() as f64;
    let mean = sum(values) / n;
    let std = variance(values, 1)?.sqrt();
    if std <= 0.0 || !std.is_finite() {
        return None;
    }
    let total = values.iter().fold(0.0, |acc, x| {
        acc + libm::pow((x - mean) / std, f64::from(power))
    });
    Some((n, total))
}

fn skewness(values: &[f64]) -> Option<f64> {
    let (n, total) = standardized_moment(values, 3)?;
    Some(n / ((n - 1.0) * (n - 2.0)) * total)
}

fn kurtosis(values: &[f64]) -> Option<f64> {
    let (n, total) = standardized_moment(values, 4)?;
    let lead = n * (n + 1.0) / ((n - 1.0) * (n - 2.0) * (n - 3.0));
    let tail = 3.0 * (n - 1.0) * (n - 1.0) / ((n - 2.0) * (n - 3.0));
    Some(lead * total - tail)
}

/// An exponentially weighted window; build it with [`Series::ewm`].
#[derive(Debug, Clone)]
pub struct Ewm {
    series: Series,
    alpha: f64,
    adjust: bool,
    min_periods: usize,
}

impl Ewm {
    pub(crate) fn new(
        series: Series,
        span: Option<f64>,
        halflife: Option<f64>,
        alpha: Option<f64>,
        adjust: bool,
        min_periods: Option<usize>,
    ) -> VtResult<Ewm> {
        let given = [span.is_some(), halflife.is_some(), alpha.is_some()];
        if given.iter().filter(|g| **g).count() != 1 {
            return Err(VtError::config(
                "ewm needs exactly one of span, halflife or alpha, got a different number. \
                 Pass one, for example ewm(span=20).",
            ));
        }
        let alpha = match (span, halflife, alpha) {
            (Some(s), _, _) if s >= 1.0 && s.is_finite() => 2.0 / (s + 1.0),
            (Some(s), _, _) => {
                return Err(VtError::config(format!(
                    "span must be >= 1, got {s}. Pass a span of at least 1 bar."
                )))
            }
            (_, Some(h), _) if h > 0.0 && h.is_finite() => 1.0 - libm::exp(libm::log(0.5) / h),
            (_, Some(h), _) => {
                return Err(VtError::config(format!(
                    "halflife must be > 0, got {h}. Pass a positive number of bars."
                )))
            }
            (_, _, Some(a)) if a > 0.0 && a <= 1.0 => a,
            (_, _, Some(a)) => {
                return Err(VtError::config(format!(
                    "alpha must be in (0, 1], got {a}. Pass a smoothing factor such as 0.1."
                )))
            }
            _ => return Err(VtError::internal("ewm parameter check failed")),
        };
        let min_periods = min_periods.unwrap_or(1);
        if min_periods < 1 {
            return Err(VtError::config(
                "min_periods must be >= 1, got 0. Pass min_periods >= 1 to ewm(...).",
            ));
        }
        Ok(Ewm {
            series,
            alpha,
            adjust,
            min_periods,
        })
    }

    /// The smoothing factor after conversion from span or halflife.
    pub fn alpha(&self) -> f64 {
        self.alpha
    }

    /// Exponentially weighted mean.
    pub fn mean(&self) -> VtResult<Series> {
        self.filter(|state| state.mean())
    }

    /// Exponentially weighted variance (bias-corrected like the sample variance); needs 2
    /// observations.
    pub fn var(&self) -> VtResult<Series> {
        self.filter(|state| state.variance())
    }

    /// Exponentially weighted standard deviation.
    pub fn std(&self) -> VtResult<Series> {
        self.filter(|state| state.variance().map(f64::sqrt))
    }

    fn filter<F>(&self, read: F) -> VtResult<Series>
    where
        F: Fn(&EwmState) -> Option<f64>,
    {
        let (alpha, adjust, min_periods) = (self.alpha, self.adjust, self.min_periods);
        self.series.map_segments(|segment| {
            let mut state = EwmState::new(alpha, adjust);
            segment
                .iter()
                .map(|value| {
                    let x = (*value)?;
                    state.push(x);
                    (state.count >= min_periods).then(|| read(&state)).flatten()
                })
                .collect()
        })
    }
}

/// Running weighted sums of the filter: `w`, `w^2`, `w*x`, `w*x^2`.
struct EwmState {
    decay: f64,
    new_weight: f64,
    count: usize,
    s1: f64,
    s2: f64,
    sx: f64,
    sxx: f64,
}

impl EwmState {
    fn new(alpha: f64, adjust: bool) -> EwmState {
        // adjust=true: new observations weigh 1 and old ones decay by (1-alpha).
        // adjust=false: the weights sum to 1; a new observation weighs alpha.
        EwmState {
            decay: 1.0 - alpha,
            new_weight: if adjust { 1.0 } else { alpha },
            count: 0,
            s1: 0.0,
            s2: 0.0,
            sx: 0.0,
            sxx: 0.0,
        }
    }

    fn push(&mut self, x: f64) {
        if self.count == 0 {
            // the first observation always carries weight 1
            self.s1 = 1.0;
            self.s2 = 1.0;
            self.sx = x;
            self.sxx = x * x;
        } else {
            let d = self.decay;
            let a = self.new_weight;
            self.s1 = d * self.s1 + a;
            self.s2 = d * d * self.s2 + a * a;
            self.sx = d * self.sx + a * x;
            self.sxx = d * self.sxx + a * x * x;
        }
        self.count += 1;
    }

    fn mean(&self) -> Option<f64> {
        (self.s1 > 0.0).then(|| self.sx / self.s1)
    }

    fn variance(&self) -> Option<f64> {
        let mean = self.mean()?;
        let denominator = self.s1 * self.s1 - self.s2;
        if self.count < 2 || denominator <= 0.0 {
            return None;
        }
        let biased = (self.sxx / self.s1 - mean * mean).max(0.0);
        Some(biased * self.s1 * self.s1 / denominator)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::series::testkit::*;
    use vt_core::error::ErrorKind;

    fn close() -> Series {
        two_symbol_panel().column("close").unwrap()
    }

    fn approx(a: Option<f64>, b: f64) -> bool {
        a.is_some_and(|x| (x - b).abs() < 1e-12)
    }

    #[test]
    fn rolling_mean_is_null_for_the_first_rows_of_each_symbol() {
        let mean = floats(&close().rolling(3, None).unwrap().mean().unwrap());
        assert_eq!(mean, vec![None, None, Some(2.0), None, None, Some(20.0)]);
    }

    #[test]
    fn rolling_window_never_crosses_symbols() {
        // with window 2, the first bar of B must not use the last bar of A
        let mean = floats(&close().rolling(2, None).unwrap().mean().unwrap());
        assert_eq!(
            mean,
            vec![None, Some(1.5), Some(2.5), None, Some(15.0), Some(25.0)]
        );
    }

    #[test]
    fn min_periods_relaxes_the_warm_up() {
        let sum = floats(&close().rolling(3, Some(1)).unwrap().sum().unwrap());
        assert_eq!(
            sum,
            vec![
                Some(1.0),
                Some(3.0),
                Some(6.0),
                Some(10.0),
                Some(30.0),
                Some(60.0)
            ]
        );
    }

    #[test]
    fn nulls_inside_the_window_block_the_default_min_periods() {
        let c = close();
        let holes = c.where_(&c.ne(2.0).unwrap(), None).unwrap();
        let mean = floats(&holes.rolling(2, None).unwrap().mean().unwrap());
        assert_eq!(mean[..3], [None, None, None]);
        let relaxed = floats(&holes.rolling(2, Some(1)).unwrap().mean().unwrap());
        assert_eq!(relaxed[..3], [Some(1.0), Some(1.0), Some(3.0)]);
    }

    #[test]
    fn rolling_validation() {
        for bad in [(0, None), (3, Some(0)), (3, Some(4))] {
            let err = close().rolling(bad.0, bad.1).unwrap_err();
            assert_eq!(err.kind, ErrorKind::Config, "{bad:?}");
        }
    }

    fn one_symbol(values: &[f64]) -> Series {
        let rows: Vec<(&str, i64, f64)> = values
            .iter()
            .enumerate()
            .map(|(i, v)| ("A", i as i64 + 1, *v))
            .collect();
        panel(&rows).column("close").unwrap()
    }

    #[test]
    fn rolling_statistics_match_hand_values() {
        let s = one_symbol(&[2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0]);
        let r = s.rolling(4, None).unwrap();
        // window [2,4,4,4]: mean 3.5, sample var = (2.25+.25+.25+.25)/3 = 1.0
        assert!(approx(floats(&r.mean().unwrap())[3], 3.5));
        assert!(approx(floats(&r.var(1).unwrap())[3], 1.0));
        assert!(approx(floats(&r.std(1).unwrap())[3], 1.0));
        assert!(approx(floats(&r.var(0).unwrap())[3], 0.75));
        assert!(approx(floats(&r.sum().unwrap())[4], 17.0));
        assert!(approx(floats(&r.min().unwrap())[4], 4.0));
        assert!(approx(floats(&r.max().unwrap())[7], 9.0));
        assert!(approx(floats(&r.median().unwrap())[7], 6.0));
        assert!(approx(floats(&r.median().unwrap())[3], 4.0));
    }

    #[test]
    fn quantile_interpolates_linearly() {
        let s = one_symbol(&[1.0, 2.0, 3.0, 4.0]);
        let r = s.rolling(4, None).unwrap();
        assert!(approx(floats(&r.quantile(0.5).unwrap())[3], 2.5));
        assert!(approx(floats(&r.quantile(0.25).unwrap())[3], 1.75));
        assert!(approx(floats(&r.quantile(0.0).unwrap())[3], 1.0));
        assert!(approx(floats(&r.quantile(1.0).unwrap())[3], 4.0));
        assert_eq!(r.quantile(1.5).unwrap_err().kind, ErrorKind::Config);
    }

    #[test]
    fn skew_and_kurt_match_pandas_definitions() {
        // pandas: pd.Series([1,2,3,10]).rolling(4).skew() = 1.8... compute by hand:
        let s = one_symbol(&[1.0, 2.0, 3.0, 10.0]);
        let r = s.rolling(4, None).unwrap();
        let (mean, var) = (4.0, (9.0 + 4.0 + 1.0 + 36.0) / 3.0);
        let std = f64::sqrt(var);
        let m3: f64 = [1.0, 2.0, 3.0, 10.0]
            .iter()
            .map(|x| ((x - mean) / std).powi(3))
            .sum();
        let expected_skew = 4.0 / (3.0 * 2.0) * m3;
        assert!(approx(floats(&r.skew().unwrap())[3], expected_skew));
        let m4: f64 = [1.0, 2.0, 3.0, 10.0]
            .iter()
            .map(|x| ((x - mean) / std).powi(4))
            .sum();
        let expected_kurt = 4.0 * 5.0 / (3.0 * 2.0 * 1.0) * m4 - 3.0 * 9.0 / (2.0 * 1.0);
        assert!(approx(floats(&r.kurt().unwrap())[3], expected_kurt));
        // symmetric data has zero skew
        let sym = one_symbol(&[1.0, 2.0, 3.0]);
        assert!(approx(
            floats(&sym.rolling(3, None).unwrap().skew().unwrap())[2],
            0.0
        ));
    }

    #[test]
    fn skew_and_kurt_need_enough_values_and_variance() {
        let two = one_symbol(&[1.0, 2.0]);
        assert_eq!(
            floats(&two.rolling(2, None).unwrap().skew().unwrap()),
            vec![None, None]
        );
        let flat = one_symbol(&[5.0, 5.0, 5.0, 5.0]);
        let r = flat.rolling(4, None).unwrap();
        assert_eq!(floats(&r.skew().unwrap())[3], None);
        assert_eq!(floats(&r.kurt().unwrap())[3], None);
    }

    #[test]
    fn rank_is_the_position_of_the_newest_value() {
        let s = one_symbol(&[3.0, 1.0, 2.0, 5.0]);
        let r = s.rolling(3, None).unwrap();
        // window [3,1,2]: newest 2 has rank 2 of 3
        assert!(approx(floats(&r.rank(false).unwrap())[2], 2.0));
        assert!(approx(floats(&r.rank(true).unwrap())[2], 2.0 / 3.0));
        // window [1,2,5]: newest is the largest
        assert!(approx(floats(&r.rank(true).unwrap())[3], 1.0));
        // ties share the average rank
        let tied = one_symbol(&[1.0, 1.0, 1.0]);
        assert!(approx(
            floats(&tied.rolling(3, None).unwrap().rank(false).unwrap())[2],
            2.0
        ));
    }

    #[test]
    fn zscore_compares_the_newest_value_to_its_window() {
        let s = one_symbol(&[1.0, 2.0, 3.0, 4.0]);
        let z = floats(&s.rolling(3, None).unwrap().zscore(1).unwrap());
        // window [2,3,4]: mean 3, std 1 -> z of 4 is 1
        assert!(approx(z[3], 1.0));
        let flat = one_symbol(&[2.0, 2.0, 2.0]);
        assert_eq!(
            floats(&flat.rolling(3, None).unwrap().zscore(1).unwrap())[2],
            None
        );
    }

    #[test]
    fn count_ignores_min_periods() {
        let c = close();
        let counts = floats(&c.rolling(3, None).unwrap().count().unwrap());
        assert_eq!(
            counts,
            vec![
                Some(1.0),
                Some(2.0),
                Some(3.0),
                Some(1.0),
                Some(2.0),
                Some(3.0)
            ]
        );
        let holes = c.where_(&c.ne(2.0).unwrap(), None).unwrap();
        assert_eq!(
            floats(&holes.rolling(3, None).unwrap().count().unwrap())[..3],
            [Some(1.0), Some(1.0), Some(2.0)]
        );
    }

    #[test]
    fn rolling_prefix_property() {
        // the value at bar t must not change when later bars are removed
        let full = one_symbol(&[3.0, 1.0, 4.0, 1.0, 5.0, 9.0, 2.0, 6.0]);
        let prefix = one_symbol(&[3.0, 1.0, 4.0, 1.0, 5.0]);
        let f = |s: &Series| floats(&s.rolling(3, None).unwrap().std(1).unwrap());
        assert_eq!(f(&full)[..5], f(&prefix)[..]);
        let g = |s: &Series| floats(&s.rolling(3, None).unwrap().rank(true).unwrap());
        assert_eq!(g(&full)[..5], g(&prefix)[..]);
    }

    #[test]
    fn two_symbol_isolation_for_rolling() {
        let only_a = panel(&[("A", 1, 1.0), ("A", 2, 2.0), ("A", 3, 3.0)])
            .column("close")
            .unwrap();
        let both = close();
        let f = |s: &Series| floats(&s.rolling(2, None).unwrap().mean().unwrap());
        assert_eq!(f(&both)[..3], f(&only_a)[..]);
    }

    #[test]
    fn ewm_parameters() {
        let s = close();
        assert!(approx(
            Some(s.ewm(Some(3.0), None, None, false, None).unwrap().alpha()),
            0.5
        ));
        assert!(approx(
            Some(s.ewm(None, Some(1.0), None, false, None).unwrap().alpha()),
            0.5
        ));
        assert!(approx(
            Some(s.ewm(None, None, Some(0.3), false, None).unwrap().alpha()),
            0.3
        ));
        for bad in [
            s.ewm(None, None, None, false, None),
            s.ewm(Some(3.0), None, Some(0.5), false, None),
            s.ewm(Some(0.5), None, None, false, None),
            s.ewm(None, Some(0.0), None, false, None),
            s.ewm(None, None, Some(0.0), false, None),
            s.ewm(None, None, Some(1.5), false, None),
            s.ewm(None, None, Some(0.5), false, Some(0)),
        ] {
            assert_eq!(bad.unwrap_err().kind, ErrorKind::Config);
        }
    }

    #[test]
    fn ewm_mean_adjust_false_is_the_recursive_filter() {
        let s = one_symbol(&[1.0, 2.0, 3.0]);
        let m = floats(
            &s.ewm(None, None, Some(0.5), false, None)
                .unwrap()
                .mean()
                .unwrap(),
        );
        assert!(approx(m[0], 1.0));
        assert!(approx(m[1], 1.5));
        assert!(approx(m[2], 2.25));
    }

    #[test]
    fn ewm_mean_adjust_true_is_the_weighted_average() {
        let s = one_symbol(&[1.0, 2.0, 3.0]);
        let m = floats(
            &s.ewm(None, None, Some(0.5), true, None)
                .unwrap()
                .mean()
                .unwrap(),
        );
        assert!(approx(m[0], 1.0));
        assert!(approx(m[1], (2.0 + 0.5) / 1.5));
        assert!(approx(m[2], (3.0 + 0.5 * 2.0 + 0.25) / 1.75));
    }

    #[test]
    fn ewm_min_periods_and_isolation() {
        let m = floats(
            &close()
                .ewm(None, None, Some(0.5), false, Some(2))
                .unwrap()
                .mean()
                .unwrap(),
        );
        assert_eq!(m[0], None);
        assert!(approx(m[1], 1.5));
        assert_eq!(m[3], None, "the first bar of B starts a new filter");
        assert!(approx(m[4], 15.0));
    }

    #[test]
    fn ewm_skips_null_inputs() {
        let c = close();
        let holes = c.where_(&c.ne(2.0).unwrap(), None).unwrap();
        let m = floats(
            &holes
                .ewm(None, None, Some(0.5), false, None)
                .unwrap()
                .mean()
                .unwrap(),
        );
        assert!(approx(m[0], 1.0));
        assert_eq!(m[1], None);
        assert!(
            approx(m[2], 2.0),
            "state carries over the null unchanged: 0.5*1 + 0.5*3"
        );
    }

    #[test]
    fn ewm_variance_with_equal_weights_matches_the_sample_variance() {
        // alpha = 1 with adjust=true would weigh only the newest; use adjust=true, alpha tiny
        // so that weights are almost equal and the variance approaches the sample variance
        let s = one_symbol(&[1.0, 2.0, 3.0, 4.0]);
        let v = floats(
            &s.ewm(None, None, Some(1e-9), true, None)
                .unwrap()
                .var()
                .unwrap(),
        );
        assert!((v[3].unwrap() - 5.0 / 3.0).abs() < 1e-6);
        assert_eq!(v[0], None, "one observation has no variance");
        let sd = floats(
            &s.ewm(None, None, Some(1e-9), true, None)
                .unwrap()
                .std()
                .unwrap(),
        );
        assert!((sd[3].unwrap() - f64::sqrt(5.0 / 3.0)).abs() < 1e-6);
    }

    #[test]
    fn ewm_prefix_property() {
        let full = one_symbol(&[3.0, 1.0, 4.0, 1.0, 5.0, 9.0]);
        let prefix = one_symbol(&[3.0, 1.0, 4.0, 1.0]);
        let f = |s: &Series| {
            floats(
                &s.ewm(Some(3.0), None, None, true, None)
                    .unwrap()
                    .std()
                    .unwrap(),
            )
        };
        assert_eq!(f(&full)[..4], f(&prefix)[..]);
    }
}
