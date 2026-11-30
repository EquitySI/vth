//! Cross-sectional operators (Spec 05, section 4.6).
//!
//! Every operator is a Polars expression evaluated `.over(datetime)`
//! ([`Series::pl_over_groups`]): the statistic is computed across the symbols that have a row at
//! each datetime. Null rule: a null input is ignored by the statistic and stays null in the
//! output (for selections it is never selected). Ties are broken by row order, which is symbol
//! order, so results are deterministic.

use polars::prelude::*;
use vt_core::error::{VtError, VtResult};

use crate::series::{DType, Series, Values};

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
///
/// Computed per datetime group in place of a Polars `.over(datetime)` expression, with the same
/// result as Polars' average rank: values sort ascending with `NaN` last, `-0.0` ties with `0.0`
/// and `NaN` ties with `NaN`; a tie group of ranks `first..=last` gets `0.5 * (first + last)`,
/// and the percentile is `(rank - 1) * (1 / (count - 1))`.
pub fn cs_rank(s: &Series, pct: bool) -> VtResult<Series> {
    if matches!(s.dtype(), DType::String | DType::Datetime) {
        return Err(VtError::type_error(format!(
            "operation needs a numeric or boolean Series, got {} Series '{}'. Select a numeric column.",
            s.dtype(),
            s.name()
        )));
    }
    let values: Vec<Option<f64>> = s
        .polars()
        .cast(&DataType::Float64)
        .and_then(|c| c.f64().map(|ca| ca.iter().collect()))
        .map_err(|e| {
            VtError::internal(format!(
                "Polars expression failed: {e}. This is a bug in vt-frame; please report it."
            ))
        })?;
    let mut out: Vec<Option<f64>> = vec![None; values.len()];
    let mut present: Vec<(f64, usize)> = Vec::new();
    for rows in group_rows(s) {
        present.clear();
        present.extend(
            rows.iter()
                .filter_map(|&r| values.get(r).copied().flatten().map(|v| (v, r))),
        );
        present.sort_by(|a, b| nan_last_cmp(a.0, b.0));
        let count = present.len() as f64;
        let mut start = 0;
        while start < present.len() {
            let tie = present.get(start).map_or(f64::NAN, |p| p.0);
            let end = present
                .iter()
                .skip(start)
                .position(|p| !total_eq(p.0, tie))
                .map_or(present.len(), |k| start + k);
            let first = (start + 1) as f64;
            let last = end as f64;
            let rank = 0.5 * (first + last);
            let value = if !pct {
                rank
            } else if count <= 1.0 {
                0.5
            } else {
                // Polars divides by a group's scalar as a product with its reciprocal.
                (rank - 1.0) * (1.0 / (count - 1.0))
            };
            for p in present.get(start..end).unwrap_or_default() {
                if let Some(slot) = out.get_mut(p.1) {
                    *slot = Some(value).filter(|v| v.is_finite());
                }
            }
            start = end;
        }
    }
    let ca: Float64Chunked = out.into_iter().collect_ca(s.name().into());
    Series::from_polars(s.parent(), ca.into_series())
}

/// The rows of each datetime group, as [`Series::pl_over_groups`] groups them: a row no group
/// lists falls in group 0.
fn group_rows(s: &Series) -> Vec<Vec<usize>> {
    let index = s.index();
    let mut groups: Vec<Vec<usize>> = index.groups().map(|_| Vec::new()).collect();
    let mut ids = vec![0usize; s.len()];
    for (g, rows) in index.groups().enumerate() {
        for row in rows {
            if let Some(slot) = ids.get_mut(*row) {
                *slot = g;
            }
        }
    }
    if groups.is_empty() && !ids.is_empty() {
        groups.push(Vec::new());
    }
    for (row, g) in ids.into_iter().enumerate() {
        if let Some(group) = groups.get_mut(g) {
            group.push(row);
        }
    }
    groups
}

/// Ascending order with every `NaN` after every number; `-0.0` and `0.0` compare equal.
fn nan_last_cmp(a: f64, b: f64) -> std::cmp::Ordering {
    match (a.is_nan(), b.is_nan()) {
        (false, false) => a.partial_cmp(&b).unwrap_or(std::cmp::Ordering::Equal),
        (false, true) => std::cmp::Ordering::Less,
        (true, false) => std::cmp::Ordering::Greater,
        (true, true) => std::cmp::Ordering::Equal,
    }
}

/// Equality with `NaN` equal to `NaN` (Polars' comparison of floats).
fn total_eq(a: f64, b: f64) -> bool {
    a == b || (a.is_nan() && b.is_nan())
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

#[cfg(test)]
mod tests {
    // reason: test code; a panic on a broken fixture is the intended failure.
    #![allow(clippy::unwrap_used, clippy::indexing_slicing)]

    use super::*;
    use crate::ta::ts_trend::tests::{bits, check_cases, fuzz_panels, panel, Case};

    /// Main's `cs_rank`, kept here as the reference: a Polars expression `.over(datetime)`.
    fn main_cs_rank(s: &Series, pct: bool) -> VtResult<Series> {
        s.pl_over_groups(None, |x| {
            if pct {
                keep(x.clone(), pct_rank(x))
            } else {
                average_rank(x)
            }
        })
    }

    fn run(x: &Series, call: &str) -> Series {
        cs_rank(x, call == "pct=True").unwrap()
    }

    const CASES: &[Case] = &[
        Case {
            name: "many ties",
            rows: GRID5,
            x: "0000000000000000,3ff0000000000000,0000000000000000,3ff00\
                00000000000,0000000000000000,3ff0000000000000,0000000000\
                000000,3ff0000000000000,0000000000000000,3ff000000000000\
                0,0000000000000000,3ff0000000000000,0000000000000000,3ff\
                0000000000000,0000000000000000,3ff0000000000000,00000000\
                00000000,3ff0000000000000,0000000000000000,3ff0000000000\
                000",
            expected: &[
                (
                    "pct=True",
                    "3fe0000000000000,3fe0000000000000,3fe0000000000000,3fe00\
                    00000000000,3fe0000000000000,3fe0000000000000,3fe0000000\
                    000000,3fe0000000000000,3fe0000000000000,3fe000000000000\
                    0,3fe0000000000000,3fe0000000000000,3fe0000000000000,3fe\
                    0000000000000,3fe0000000000000,3fe0000000000000,3fe00000\
                    00000000,3fe0000000000000,3fe0000000000000,3fe0000000000\
                    000",
                ),
                (
                    "pct=False",
                    "4008000000000000,4008000000000000,4008000000000000,40080\
                    00000000000,4008000000000000,4008000000000000,4008000000\
                    000000,4008000000000000,4008000000000000,400800000000000\
                    0,4008000000000000,4008000000000000,4008000000000000,400\
                    8000000000000,4008000000000000,4008000000000000,40080000\
                    00000000,4008000000000000,4008000000000000,4008000000000\
                    000",
                ),
            ],
        },
        Case {
            name: "zero ties",
            rows: GRID5,
            x: "8000000000000000,0000000000000000,0000000000000000,80000\
                00000000000,0000000000000000,0000000000000000,8000000000\
                000000,0000000000000000,0000000000000000,800000000000000\
                0,0000000000000000,0000000000000000,8000000000000000,000\
                0000000000000,0000000000000000,8000000000000000,00000000\
                00000000,0000000000000000,8000000000000000,0000000000000\
                000",
            expected: &[
                (
                    "pct=True",
                    "3fe0000000000000,3fe0000000000000,3fe0000000000000,3fe00\
                    00000000000,3fe0000000000000,3fe0000000000000,3fe0000000\
                    000000,3fe0000000000000,3fe0000000000000,3fe000000000000\
                    0,3fe0000000000000,3fe0000000000000,3fe0000000000000,3fe\
                    0000000000000,3fe0000000000000,3fe0000000000000,3fe00000\
                    00000000,3fe0000000000000,3fe0000000000000,3fe0000000000\
                    000",
                ),
                (
                    "pct=False",
                    "4008000000000000,4008000000000000,4008000000000000,40080\
                    00000000000,4008000000000000,4008000000000000,4008000000\
                    000000,4008000000000000,4008000000000000,400800000000000\
                    0,4008000000000000,4008000000000000,4008000000000000,400\
                    8000000000000,4008000000000000,4008000000000000,40080000\
                    00000000,4008000000000000,4008000000000000,4008000000000\
                    000",
                ),
            ],
        },
        Case {
            name: "only -0.0",
            rows: GRID5,
            x: "8000000000000000,8000000000000000,8000000000000000,80000\
                00000000000,8000000000000000,8000000000000000,8000000000\
                000000,8000000000000000,8000000000000000,800000000000000\
                0,8000000000000000,8000000000000000,8000000000000000,800\
                0000000000000,8000000000000000,8000000000000000,80000000\
                00000000,8000000000000000,8000000000000000,8000000000000\
                000",
            expected: &[
                (
                    "pct=True",
                    "3fe0000000000000,3fe0000000000000,3fe0000000000000,3fe00\
                    00000000000,3fe0000000000000,3fe0000000000000,3fe0000000\
                    000000,3fe0000000000000,3fe0000000000000,3fe000000000000\
                    0,3fe0000000000000,3fe0000000000000,3fe0000000000000,3fe\
                    0000000000000,3fe0000000000000,3fe0000000000000,3fe00000\
                    00000000,3fe0000000000000,3fe0000000000000,3fe0000000000\
                    000",
                ),
                (
                    "pct=False",
                    "4008000000000000,4008000000000000,4008000000000000,40080\
                    00000000000,4008000000000000,4008000000000000,4008000000\
                    000000,4008000000000000,4008000000000000,400800000000000\
                    0,4008000000000000,4008000000000000,4008000000000000,400\
                    8000000000000,4008000000000000,4008000000000000,40080000\
                    00000000,4008000000000000,4008000000000000,4008000000000\
                    000",
                ),
            ],
        },
        Case {
            name: "nan kinds",
            rows: GRID5,
            x: "0000000000000000,fff8000000000000,4000000000000000,7ff00\
                00000000001,4010000000000000,7ff8000000000000,4018000000\
                000000,7ff8deadbeef0001,4020000000000000,fff400000000012\
                3,4024000000000000,fff8000000000000,4028000000000000,7ff\
                0000000000001,402c000000000000,7ff8000000000000,40300000\
                00000000,7ff8deadbeef0001,4032000000000000,fff4000000000\
                123",
            expected: &[
                (
                    "pct=True",
                    "0000000000000000,3fe0000000000000,0000000000000000,3fe00\
                    00000000000,3fd0000000000000,3fe0000000000000,3fd0000000\
                    000000,3fe0000000000000,3fe0000000000000,3fe000000000000\
                    0,3fe0000000000000,3fe0000000000000,3fe8000000000000,3fe\
                    0000000000000,3fe8000000000000,3fe0000000000000,3ff00000\
                    00000000,3fe0000000000000,3ff0000000000000,3fe0000000000\
                    000",
                ),
                (
                    "pct=False",
                    "3ff0000000000000,4008000000000000,3ff0000000000000,40080\
                    00000000000,4000000000000000,4008000000000000,4000000000\
                    000000,4008000000000000,4008000000000000,400800000000000\
                    0,4008000000000000,4008000000000000,4010000000000000,400\
                    8000000000000,4010000000000000,4008000000000000,40140000\
                    00000000,4008000000000000,4014000000000000,4008000000000\
                    000",
                ),
            ],
        },
        Case {
            name: "all nan",
            rows: GRID5,
            x: "7ff8000000000000,fff8000000000000,7ff8deadbeef0001,7ff00\
                00000000001,fff4000000000123,7ff8000000000000,fff8000000\
                000000,7ff8deadbeef0001,7ff0000000000001,fff400000000012\
                3,7ff8000000000000,fff8000000000000,7ff8deadbeef0001,7ff\
                0000000000001,fff4000000000123,7ff8000000000000,fff80000\
                00000000,7ff8deadbeef0001,7ff0000000000001,fff4000000000\
                123",
            expected: &[
                (
                    "pct=True",
                    "3fe0000000000000,3fe0000000000000,3fe0000000000000,3fe00\
                    00000000000,3fe0000000000000,3fe0000000000000,3fe0000000\
                    000000,3fe0000000000000,3fe0000000000000,3fe000000000000\
                    0,3fe0000000000000,3fe0000000000000,3fe0000000000000,3fe\
                    0000000000000,3fe0000000000000,3fe0000000000000,3fe00000\
                    00000000,3fe0000000000000,3fe0000000000000,3fe0000000000\
                    000",
                ),
                (
                    "pct=False",
                    "4008000000000000,4008000000000000,4008000000000000,40080\
                    00000000000,4008000000000000,4008000000000000,4008000000\
                    000000,4008000000000000,4008000000000000,400800000000000\
                    0,4008000000000000,4008000000000000,4008000000000000,400\
                    8000000000000,4008000000000000,4008000000000000,40080000\
                    00000000,4008000000000000,4008000000000000,4008000000000\
                    000",
                ),
            ],
        },
        Case {
            name: "nan ties with values",
            rows: GRID5,
            x: "3ff0000000000000,7ff8000000000000,3ff0000000000000,fff80\
                00000000000,4000000000000000,3ff0000000000000,7ff8000000\
                000000,3ff0000000000000,fff8000000000000,400000000000000\
                0,3ff0000000000000,7ff8000000000000,3ff0000000000000,fff\
                8000000000000,4000000000000000,3ff0000000000000,7ff80000\
                00000000,3ff0000000000000,fff8000000000000,4000000000000\
                000",
            expected: &[
                (
                    "pct=True",
                    "3fc0000000000000,3fec000000000000,3fc0000000000000,3fec0\
                    00000000000,3fe0000000000000,3fc0000000000000,3fec000000\
                    000000,3fc0000000000000,3fec000000000000,3fe000000000000\
                    0,3fc0000000000000,3fec000000000000,3fc0000000000000,3fe\
                    c000000000000,3fe0000000000000,3fc0000000000000,3fec0000\
                    00000000,3fc0000000000000,3fec000000000000,3fe0000000000\
                    000",
                ),
                (
                    "pct=False",
                    "3ff8000000000000,4012000000000000,3ff8000000000000,40120\
                    00000000000,4008000000000000,3ff8000000000000,4012000000\
                    000000,3ff8000000000000,4012000000000000,400800000000000\
                    0,3ff8000000000000,4012000000000000,3ff8000000000000,401\
                    2000000000000,4008000000000000,3ff8000000000000,40120000\
                    00000000,3ff8000000000000,4012000000000000,4008000000000\
                    000",
                ),
            ],
        },
        Case {
            name: "some nulls",
            rows: GRID5,
            x: "-,3ff0000000000000,4000000000000000,-,0000000000000000,3\
                ff0000000000000,-,4008000000000000,0000000000000000,-,40\
                00000000000000,4008000000000000,-,3ff0000000000000,40000\
                00000000000,-,0000000000000000,3ff0000000000000,-,400800\
                0000000000",
            expected: &[
                (
                    "pct=True",
                    "-,3fe0000000000000,3fe0000000000000,-,3fe0000000000000,3\
                    fe0000000000000,-,3fe0000000000000,3fe0000000000000,-,3f\
                    e0000000000000,3fe0000000000000,-,3fe0000000000000,3fe00\
                    00000000000,-,3fe0000000000000,3fe0000000000000,-,3fe000\
                    0000000000",
                ),
                (
                    "pct=False",
                    "-,4004000000000000,4000000000000000,-,4000000000000000,4\
                    004000000000000,-,4000000000000000,4000000000000000,-,40\
                    00000000000000,4000000000000000,-,4004000000000000,40000\
                    00000000000,-,4000000000000000,4004000000000000,-,400000\
                    0000000000",
                ),
            ],
        },
        Case {
            name: "null bar",
            rows: GRID5,
            x: "0000000000000000,-,4000000000000000,4008000000000000,401\
                0000000000000,-,4018000000000000,401c000000000000,402000\
                0000000000,-,4024000000000000,4026000000000000,402800000\
                0000000,-,402c000000000000,402e000000000000,403000000000\
                0000,-,4032000000000000,4033000000000000",
            expected: &[
                (
                    "pct=True",
                    "0000000000000000,-,0000000000000000,0000000000000000,3fd\
                    0000000000000,-,3fd0000000000000,3fd0000000000000,3fe000\
                    0000000000,-,3fe0000000000000,3fe0000000000000,3fe800000\
                    0000000,-,3fe8000000000000,3fe8000000000000,3ff000000000\
                    0000,-,3ff0000000000000,3ff0000000000000",
                ),
                (
                    "pct=False",
                    "3ff0000000000000,-,3ff0000000000000,3ff0000000000000,400\
                    0000000000000,-,4000000000000000,4000000000000000,400800\
                    0000000000,-,4008000000000000,4008000000000000,401000000\
                    0000000,-,4010000000000000,4010000000000000,401400000000\
                    0000,-,4014000000000000,4014000000000000",
                ),
            ],
        },
        Case {
            name: "null symbol",
            rows: GRID5,
            x: "-,-,-,-,c010000000000000,c014000000000000,c0180000000000\
                00,c01c000000000000,c020000000000000,c022000000000000,c0\
                24000000000000,c026000000000000,c028000000000000,c02a000\
                000000000,c02c000000000000,c02e000000000000,c03000000000\
                0000,c031000000000000,c032000000000000,c033000000000000",
            expected: &[
                (
                    "pct=True",
                    "-,-,-,-,3ff0000000000000,3ff0000000000000,3ff00000000000\
                    00,3ff0000000000000,3fe5555555555555,3fe5555555555555,3f\
                    e5555555555555,3fe5555555555555,3fd5555555555555,3fd5555\
                    555555555,3fd5555555555555,3fd5555555555555,000000000000\
                    0000,0000000000000000,0000000000000000,0000000000000000",
                ),
                (
                    "pct=False",
                    "-,-,-,-,4010000000000000,4010000000000000,40100000000000\
                    00,4010000000000000,4008000000000000,4008000000000000,40\
                    08000000000000,4008000000000000,4000000000000000,4000000\
                    000000000,4000000000000000,4000000000000000,3ff000000000\
                    0000,3ff0000000000000,3ff0000000000000,3ff0000000000000",
                ),
            ],
        },
        Case {
            name: "all null",
            rows: GRID5,
            x: "-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-",
            expected: &[
                ("pct=True", "-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-"),
                ("pct=False", "-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-"),
            ],
        },
        Case {
            name: "infinities",
            rows: GRID5,
            x: "7ff0000000000000,fff0000000000000,0000000000000000,7ff00\
                00000000000,3ff0000000000000,7ff0000000000000,fff0000000\
                000000,0000000000000000,7ff0000000000000,3ff000000000000\
                0,7ff0000000000000,fff0000000000000,0000000000000000,7ff\
                0000000000000,3ff0000000000000,7ff0000000000000,fff00000\
                00000000,0000000000000000,7ff0000000000000,3ff0000000000\
                000",
            expected: &[
                (
                    "pct=True",
                    "3fec000000000000,0000000000000000,3fd0000000000000,3fec0\
                    00000000000,3fe0000000000000,3fec000000000000,0000000000\
                    000000,3fd0000000000000,3fec000000000000,3fe000000000000\
                    0,3fec000000000000,0000000000000000,3fd0000000000000,3fe\
                    c000000000000,3fe0000000000000,3fec000000000000,00000000\
                    00000000,3fd0000000000000,3fec000000000000,3fe0000000000\
                    000",
                ),
                (
                    "pct=False",
                    "4012000000000000,3ff0000000000000,4000000000000000,40120\
                    00000000000,4008000000000000,4012000000000000,3ff0000000\
                    000000,4000000000000000,4012000000000000,400800000000000\
                    0,4012000000000000,3ff0000000000000,4000000000000000,401\
                    2000000000000,4008000000000000,4012000000000000,3ff00000\
                    00000000,4000000000000000,4012000000000000,4008000000000\
                    000",
                ),
            ],
        },
        Case {
            name: "specials",
            rows: GRID5,
            x: "0000000000000000,8000000000000000,3ff0000000000000,bff00\
                00000000000,7ff0000000000000,fff0000000000000,-,7fe1ccf3\
                85ebc8a0,ffe1ccf385ebc8a0,0000000000000001,8000000000000\
                001,0000000000000000,8000000000000000,3ff0000000000000,b\
                ff0000000000000,7ff0000000000000,fff0000000000000,-,7fe1\
                ccf385ebc8a0,ffe1ccf385ebc8a0",
            expected: &[
                (
                    "pct=True",
                    "3fe4000000000000,3fd5555555555555,3fe5555555555555,3fd00\
                    00000000000,3ff0000000000000,0000000000000000,-,3fe80000\
                    00000000,3fd0000000000000,3fe5555555555555,3fd5555555555\
                    555,3fe0000000000000,3fe4000000000000,3ff0000000000000,0\
                    000000000000000,3ff0000000000000,0000000000000000,-,3ff0\
                    000000000000,0000000000000000",
                ),
                (
                    "pct=False",
                    "400c000000000000,4000000000000000,4008000000000000,40000\
                    00000000000,4014000000000000,3ff0000000000000,-,40100000\
                    00000000,4000000000000000,4008000000000000,4000000000000\
                    000,4008000000000000,400c000000000000,4010000000000000,3\
                    ff0000000000000,4014000000000000,3ff0000000000000,-,4010\
                    000000000000,3ff0000000000000",
                ),
            ],
        },
        Case {
            name: "huge and tiny",
            rows: GRID5,
            x: "7e37e43c8800759c,fe37e43c8800759c,01a56e1fc2f8f359,81a56\
                e1fc2f8f359,3ff0000000000000,7e37e43c8800759c,fe37e43c88\
                00759c,01a56e1fc2f8f359,81a56e1fc2f8f359,3ff000000000000\
                0,7e37e43c8800759c,fe37e43c8800759c,01a56e1fc2f8f359,81a\
                56e1fc2f8f359,3ff0000000000000,7e37e43c8800759c,fe37e43c\
                8800759c,01a56e1fc2f8f359,81a56e1fc2f8f359,3ff0000000000\
                000",
            expected: &[
                (
                    "pct=True",
                    "3ff0000000000000,0000000000000000,3fe0000000000000,3fd00\
                    00000000000,3fe8000000000000,3ff0000000000000,0000000000\
                    000000,3fe0000000000000,3fd0000000000000,3fe800000000000\
                    0,3ff0000000000000,0000000000000000,3fe0000000000000,3fd\
                    0000000000000,3fe8000000000000,3ff0000000000000,00000000\
                    00000000,3fe0000000000000,3fd0000000000000,3fe8000000000\
                    000",
                ),
                (
                    "pct=False",
                    "4014000000000000,3ff0000000000000,4008000000000000,40000\
                    00000000000,4010000000000000,4014000000000000,3ff0000000\
                    000000,4008000000000000,4000000000000000,401000000000000\
                    0,4014000000000000,3ff0000000000000,4008000000000000,400\
                    0000000000000,4010000000000000,4014000000000000,3ff00000\
                    00000000,4008000000000000,4000000000000000,4010000000000\
                    000",
                ),
            ],
        },
        Case {
            name: "cancellation",
            rows: GRID5,
            x: "4341c37937e08000,4341c37937e08001,3ff0000000000000,4341c\
                37937e08000,4341c37937e08000,4341c37937e08000,4341c37937\
                e08001,3ff0000000000000,4341c37937e08000,4341c37937e0800\
                0,4341c37937e08000,4341c37937e08001,3ff0000000000000,434\
                1c37937e08000,4341c37937e08000,4341c37937e08000,4341c379\
                37e08001,3ff0000000000000,4341c37937e08000,4341c37937e08\
                000",
            expected: &[
                (
                    "pct=True",
                    "3fe0000000000000,3ff0000000000000,0000000000000000,3fe00\
                    00000000000,3fe0000000000000,3fe0000000000000,3ff0000000\
                    000000,0000000000000000,3fe0000000000000,3fe000000000000\
                    0,3fe0000000000000,3ff0000000000000,0000000000000000,3fe\
                    0000000000000,3fe0000000000000,3fe0000000000000,3ff00000\
                    00000000,0000000000000000,3fe0000000000000,3fe0000000000\
                    000",
                ),
                (
                    "pct=False",
                    "4008000000000000,4014000000000000,3ff0000000000000,40080\
                    00000000000,4008000000000000,4008000000000000,4014000000\
                    000000,3ff0000000000000,4008000000000000,400800000000000\
                    0,4008000000000000,4014000000000000,3ff0000000000000,400\
                    8000000000000,4008000000000000,4008000000000000,40140000\
                    00000000,3ff0000000000000,4008000000000000,4008000000000\
                    000",
                ),
            ],
        },
        Case {
            name: "uneven panel",
            rows: UNEVEN,
            x: "4008000000000000,3ff0000000000000,4000000000000000,3ff00\
                00000000000,4008000000000000,4000000000000000,4000000000\
                000000",
            expected: &[
                (
                    "pct=True",
                    "3fe0000000000000,3fe0000000000000,3fe0000000000000,3fe00\
                    00000000000,3fe0000000000000,3fe0000000000000,3fe0000000\
                    000000",
                ),
                (
                    "pct=False",
                    "3ff8000000000000,3ff8000000000000,4000000000000000,3ff80\
                    00000000000,3ff8000000000000,4000000000000000,4000000000\
                    000000",
                ),
            ],
        },
        Case {
            name: "single-symbol bars",
            rows: SINGLE_BARS,
            x: "3ff0000000000000,-,4000000000000000,4010000000000000,400\
                8000000000000",
            expected: &[
                (
                    "pct=True",
                    "3fe0000000000000,-,3fe0000000000000,3fe0000000000000,3fe\
                    0000000000000",
                ),
                (
                    "pct=False",
                    "3ff0000000000000,-,3ff0000000000000,3ff0000000000000,3ff\
                    0000000000000",
                ),
            ],
        },
        Case {
            name: "single symbol",
            rows: A6,
            x: "3ff0000000000000,-,8000000000000000,7ff8000000000000,7ff\
                0000000000000,4000000000000000",
            expected: &[
                (
                    "pct=True",
                    "3fe0000000000000,-,3fe0000000000000,3fe0000000000000,3fe\
                    0000000000000,3fe0000000000000",
                ),
                (
                    "pct=False",
                    "3ff0000000000000,-,3ff0000000000000,3ff0000000000000,3ff\
                    0000000000000,3ff0000000000000",
                ),
            ],
        },
        Case {
            name: "six symbols",
            rows: SIX,
            x: "3fd3333333333333,3ff0000000000000,3fb999999999999a,40080\
                00000000000,3fd999999999999a,4000000000000000,3fe0000000\
                000000,4010000000000000,3feccccccccccccd,000000000000000\
                0,3fc999999999999a,4014000000000000",
            expected: &[
                (
                    "pct=True",
                    "3fd999999999999a,3fc999999999999a,0000000000000000,3fe33\
                    33333333334,3fe3333333333334,3fd999999999999a,3fe9999999\
                    99999a,3fe999999999999a,3ff0000000000000,000000000000000\
                    0,3fc999999999999a,3ff0000000000000",
                ),
                (
                    "pct=False",
                    "4008000000000000,4000000000000000,3ff0000000000000,40100\
                    00000000000,4010000000000000,4008000000000000,4014000000\
                    000000,4014000000000000,4018000000000000,3ff000000000000\
                    0,4000000000000000,4018000000000000",
                ),
            ],
        },
    ];
    const GRID5: &[(&str, i64)] = &[
        ("A", 1),
        ("A", 2),
        ("A", 3),
        ("A", 4),
        ("B", 1),
        ("B", 2),
        ("B", 3),
        ("B", 4),
        ("C", 1),
        ("C", 2),
        ("C", 3),
        ("C", 4),
        ("D", 1),
        ("D", 2),
        ("D", 3),
        ("D", 4),
        ("E", 1),
        ("E", 2),
        ("E", 3),
        ("E", 4),
    ];
    const UNEVEN: &[(&str, i64)] = &[
        ("A", 1),
        ("A", 2),
        ("A", 3),
        ("B", 2),
        ("C", 1),
        ("C", 3),
        ("D", 3),
    ];
    const SINGLE_BARS: &[(&str, i64)] = &[("A", 1), ("A", 4), ("B", 2), ("B", 4), ("C", 3)];
    const A6: &[(&str, i64)] = &[("A", 1), ("A", 2), ("A", 3), ("A", 4), ("A", 5), ("A", 6)];
    const SIX: &[(&str, i64)] = &[
        ("A", 1),
        ("A", 2),
        ("B", 1),
        ("B", 2),
        ("C", 1),
        ("C", 2),
        ("D", 1),
        ("D", 2),
        ("E", 1),
        ("E", 2),
        ("F", 1),
        ("F", 2),
    ];

    #[test]
    fn cs_rank_gives_main_s_bits() {
        assert_eq!(check_cases(CASES, "pct=", run), 36);
    }

    #[test]
    fn cs_rank_matches_main_s_expression_on_random_panels() {
        for (k, x) in fuzz_panels(300, 4740).iter().enumerate() {
            for pct in [true, false] {
                let main = main_cs_rank(x, pct).unwrap();
                let head = cs_rank(x, pct).unwrap();
                assert_eq!(bits(&head), bits(&main), "panel {k} pct {pct}");
                assert_eq!(head.name(), main.name());
            }
        }
    }

    #[test]
    fn cs_rank_reads_booleans_and_refuses_text_as_main_does() {
        let rows = [("A", 1), ("B", 1), ("C", 1)];
        let df = panel(&rows, &[Some(0), Some(0x3ff0_0000_0000_0000), None]);
        let x = df.column("x").unwrap();
        let flags = vec![Some(true), Some(false), None];
        let flags = Series::from_values(x.parent(), "flag", Values::Bool(flags)).unwrap();
        for pct in [true, false] {
            let main = main_cs_rank(&flags, pct).unwrap();
            assert_eq!(bits(&cs_rank(&flags, pct).unwrap()), bits(&main));
        }
        let symbol = df.column("symbol").unwrap();
        let main = main_cs_rank(&symbol, true).unwrap_err().to_string();
        assert_eq!(cs_rank(&symbol, true).unwrap_err().to_string(), main);
    }
}
