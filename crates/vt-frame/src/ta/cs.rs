//! Cross-sectional operators (Spec 05, section 4.6).
//!
//! Every operator is a Polars expression evaluated `.over(datetime)`
//! ([`Series::pl_over_groups`]): the statistic is computed across the symbols that have a row at
//! each datetime. Null rule: a null input is ignored by the statistic and stays null in the
//! output (for selections it is never selected). Ties are broken by row order, which is symbol
//! order, so results are deterministic.

use polars::prelude::*;
use vt_core::error::VtResult;

use crate::series::{Series, Values};

fn null() -> Expr {
    lit(NULL).cast(DataType::Float64)
}

/// Number of non-null values of `x` in the group.
fn count(x: Expr) -> Expr {
    x.is_not_null().cast(DataType::Float64).sum()
}

/// `value` on rows where `x` is not null, null elsewhere.
fn keep(x: Expr, value: Expr) -> Expr {
    when(x.is_not_null()).then(value).otherwise(null())
}

/// Average rank (1-based) of `x` in its group; null stays null.
fn average_rank(x: Expr) -> Expr {
    x.rank(
        RankOptions {
            method: RankMethod::Average,
            descending: false,
        },
        None,
    )
    .cast(DataType::Float64)
}

/// Percentile rank `(rank - 1) / (count - 1)` in `[0, 1]`; a group of one gives `0.5`.
fn pct_rank(x: Expr) -> Expr {
    let n = count(x.clone());
    when(n.clone().lt_eq(lit(1.0)))
        .then(lit(0.5))
        .otherwise((average_rank(x.clone()) - lit(1.0)) / (n - lit(1.0)))
}

/// Rank across symbols at each datetime; `pct=true` gives `[0, 1]`.
pub fn cs_rank(s: &Series, pct: bool) -> VtResult<Series> {
    s.pl_over_groups(None, |x| {
        if pct {
            keep(x.clone(), pct_rank(x))
        } else {
            average_rank(x)
        }
    })
}

/// `(x - mean) / std` across symbols; a standard deviation of zero (or one symbol) gives null.
pub fn cs_zscore(s: &Series) -> VtResult<Series> {
    s.pl_over_groups(None, |x| {
        let sd = x.clone().std(1);
        when(
            count(x.clone())
                .lt(lit(2.0))
                .or(sd.clone().lt_eq(lit(1e-14))),
        )
        .then(null())
        .otherwise((x.clone() - x.mean()) / sd)
    })
}

/// `x - mean` across symbols.
pub fn cs_demean(s: &Series) -> VtResult<Series> {
    s.pl_over_groups(None, |x| x.clone() - x.mean())
}

/// Scales so that the sum of absolute values equals `target_gross`; all-zero stays zero.
pub fn cs_scale(s: &Series, target_gross: f64) -> VtResult<Series> {
    s.pl_over_groups(None, |x| {
        let gross = x.clone().abs().sum();
        keep(
            x.clone(),
            when(gross.clone().eq(lit(0.0)))
                .then(lit(0.0))
                .otherwise(x / gross * lit(target_gross)),
        )
    })
}

/// The sum across symbols, on every row that has a value.
pub fn cs_sum(s: &Series) -> VtResult<Series> {
    s.pl_over_groups(None, |x| keep(x.clone(), x.sum()))
}

/// The mean across symbols, on every row that has a value.
pub fn cs_mean(s: &Series) -> VtResult<Series> {
    s.pl_over_groups(None, |x| keep(x.clone(), x.mean()))
}

/// The sample standard deviation across symbols (null for fewer than two values).
pub fn cs_std(s: &Series) -> VtResult<Series> {
    s.pl_over_groups(None, |x| {
        keep(
            x.clone(),
            when(count(x.clone()).lt(lit(2.0)))
                .then(null())
                .otherwise(x.std(1)),
        )
    })
}

/// The number of non-null values across symbols, on every row that has a value.
pub fn cs_count(s: &Series) -> VtResult<Series> {
    s.pl_over_groups(None, |x| keep(x.clone(), count(x)))
}

/// The minimum across symbols, on every row that has a value.
pub fn cs_min(s: &Series) -> VtResult<Series> {
    s.pl_over_groups(None, |x| keep(x.clone(), x.min()))
}

/// The maximum across symbols, on every row that has a value.
pub fn cs_max(s: &Series) -> VtResult<Series> {
    s.pl_over_groups(None, |x| keep(x.clone(), x.max()))
}

/// Bucket number `1..=buckets` of the percentile rank.
pub fn cs_quantile(s: &Series, buckets: usize) -> VtResult<Series> {
    let b = buckets as f64;
    s.pl_over_groups(None, |x| {
        let scaled = keep(x.clone(), pct_rank(x)) * lit(b);
        let raw = scaled.cast(DataType::Int64).cast(DataType::Float64) + lit(1.0);
        when(raw.clone().gt(lit(b))).then(lit(b)).otherwise(raw)
    })
}

/// Rounds a non-negative number half away from zero (what `libm::round` does).
fn round_half_up(x: Expr) -> Expr {
    (x + lit(0.5)).cast(DataType::Int64).cast(DataType::Float64)
}

/// `+1` for the top, `-1` for the bottom, `0` otherwise; at least one symbol per side.
pub fn cs_top_bottom(s: &Series, top_pct: f64, bottom_pct: f64) -> VtResult<Series> {
    s.pl_over_groups(None, |x| {
        let n = count(x.clone());
        let n_top = when(round_half_up(n.clone() * lit(top_pct)).lt(lit(1.0)))
            .then(lit(1.0))
            .otherwise(round_half_up(n.clone() * lit(top_pct)));
        let n_bot = when(round_half_up(n.clone() * lit(bottom_pct)).lt(lit(1.0)))
            .then(lit(1.0))
            .otherwise(round_half_up(n.clone() * lit(bottom_pct)));
        let asc = x
            .clone()
            .rank(
                RankOptions {
                    method: RankMethod::Ordinal,
                    descending: false,
                },
                None,
            )
            .cast(DataType::Float64);
        let desc = n.clone() - asc.clone() + lit(1.0);
        keep(
            x,
            when(n.lt(lit(2.0))).then(lit(0.0)).otherwise(
                when(desc.lt_eq(n_top))
                    .then(lit(1.0))
                    .otherwise(when(asc.lt_eq(n_bot)).then(lit(-1.0)).otherwise(lit(0.0))),
            ),
        )
    })
}

/// `True` for the `n` largest values at each datetime. Ties are broken by symbol order.
pub fn cs_top_n(s: &Series, n: usize) -> VtResult<Series> {
    let flags = s.pl_over_groups(None, |x| {
        let rank = x
            .clone()
            .rank(
                RankOptions {
                    method: RankMethod::Ordinal,
                    descending: true,
                },
                None,
            )
            .cast(DataType::Float64);
        keep(
            x,
            when(rank.lt_eq(lit(n as f64)))
                .then(lit(1.0))
                .otherwise(lit(0.0)),
        )
    })?;
    let bools: Vec<Option<bool>> = flags
        .f64_values()?
        .into_iter()
        .map(|v| Some(v == Some(1.0)))
        .collect();
    Series::from_values(s.parent(), s.name(), Values::Bool(bools))
}

/// Clips the absolute value to `max_weight`.
pub fn cs_weight_cap(s: &Series, max_weight: f64) -> VtResult<Series> {
    let cap = max_weight.abs();
    s.pl_over_groups(None, |x| {
        when(x.clone().gt(lit(cap)))
            .then(lit(cap))
            .otherwise(when(x.clone().lt(lit(-cap))).then(lit(-cap)).otherwise(x))
    })
}

/// Clips to the cross-sectional `lower` and `upper` quantiles (nearest rank).
pub fn cs_winsorize(s: &Series, lower: f64, upper: f64) -> VtResult<Series> {
    s.pl_over_groups(None, |x| {
        let lo = x.clone().quantile(lit(lower), QuantileMethod::Nearest);
        let hi = x.clone().quantile(lit(upper), QuantileMethod::Nearest);
        keep(
            x.clone(),
            when(x.clone().lt(lo.clone()))
                .then(lo)
                .otherwise(when(x.clone().gt(hi.clone())).then(hi).otherwise(x)),
        )
    })
}

/// Demeans inside each group of `group` (for example a sector) at each datetime.
pub fn cs_neutralize(s: &Series, group: &Series) -> VtResult<Series> {
    s.check_parent(group)?;
    s.pl_over_groups(Some(group), |x| x.clone() - x.mean())
}
