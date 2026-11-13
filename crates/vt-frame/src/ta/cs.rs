//! Cross-sectional operators across assets.

use crate::series::{Series, Values};
use std::collections::HashMap;
use vt_core::error::VtResult;

fn for_each_group<F>(s: &Series, total_len: usize, mut f: F)
where
    F: FnMut(&[usize]),
{
    let mut has_groups = false;
    for rows in s.parent().index.groups() {
        has_groups = true;
        f(rows);
    }
    if !has_groups && total_len > 0 {
        let all_rows: Vec<usize> = (0..total_len).collect();
        f(&all_rows);
    }
}

pub fn cs_rank(s: &Series, pct: bool) -> VtResult<Series> {
    let input = s.f64_values()?;
    let n = input.len();
    let mut out: Vec<Option<f64>> = vec![None; n];

    for_each_group(s, n, |rows| {
        let mut non_null: Vec<(usize, f64)> = rows
            .iter()
            .filter_map(|&r| input.get(r).copied().flatten().map(|v| (r, v)))
            .collect();

        if non_null.is_empty() {
            return;
        }

        non_null.sort_by(|a, b| a.1.partial_cmp(&b.1).unwrap_or(std::cmp::Ordering::Equal));
        let cnt = non_null.len();

        let mut i = 0;
        while i < cnt {
            let mut j = i + 1;
            while j < cnt
                && (non_null.get(j).map(|x| x.1).unwrap_or(0.0)
                    - non_null.get(i).map(|x| x.1).unwrap_or(0.0))
                .abs()
                    < 1e-12
            {
                j += 1;
            }
            let avg_rank = ((i + 1 + j) as f64) / 2.0;
            let val = if pct {
                if cnt <= 1 {
                    0.5
                } else {
                    (avg_rank - 1.0) / (cnt as f64 - 1.0)
                }
            } else {
                avg_rank
            };

            for item in non_null.iter().take(j).skip(i) {
                if let Some(slot) = out.get_mut(item.0) {
                    *slot = Some(val);
                }
            }
            i = j;
        }
    });

    Series::from_f64(s.parent(), s.name(), out)
}

pub fn cs_zscore(s: &Series) -> VtResult<Series> {
    let input = s.f64_values()?;
    let n = input.len();
    let mut out: Vec<Option<f64>> = vec![None; n];

    for_each_group(s, n, |rows| {
        let non_null: Vec<(usize, f64)> = rows
            .iter()
            .filter_map(|&r| input.get(r).copied().flatten().map(|v| (r, v)))
            .collect();

        let cnt = non_null.len();
        if cnt < 2 {
            return;
        }

        let sum: f64 = non_null.iter().map(|x| x.1).sum();
        let mean = sum / (cnt as f64);
        let sum_sq: f64 = non_null
            .iter()
            .map(|x| {
                let d = x.1 - mean;
                d * d
            })
            .sum();
        let var = sum_sq / ((cnt - 1) as f64);
        let std_dev = libm::sqrt(var);

        if std_dev > 1e-14 {
            for item in non_null {
                if let Some(slot) = out.get_mut(item.0) {
                    *slot = Some((item.1 - mean) / std_dev);
                }
            }
        }
    });

    Series::from_f64(s.parent(), s.name(), out)
}

pub fn cs_demean(s: &Series) -> VtResult<Series> {
    let input = s.f64_values()?;
    let n = input.len();
    let mut out: Vec<Option<f64>> = vec![None; n];

    for_each_group(s, n, |rows| {
        let non_null: Vec<(usize, f64)> = rows
            .iter()
            .filter_map(|&r| input.get(r).copied().flatten().map(|v| (r, v)))
            .collect();

        let cnt = non_null.len();
        if cnt == 0 {
            return;
        }

        let sum: f64 = non_null.iter().map(|x| x.1).sum();
        let mean = sum / (cnt as f64);

        for item in non_null {
            if let Some(slot) = out.get_mut(item.0) {
                *slot = Some(item.1 - mean);
            }
        }
    });

    Series::from_f64(s.parent(), s.name(), out)
}

pub fn cs_scale(s: &Series, target_gross: f64) -> VtResult<Series> {
    let input = s.f64_values()?;
    let n = input.len();
    let mut out: Vec<Option<f64>> = vec![None; n];

    for_each_group(s, n, |rows| {
        let non_null: Vec<(usize, f64)> = rows
            .iter()
            .filter_map(|&r| input.get(r).copied().flatten().map(|v| (r, v)))
            .collect();

        if non_null.is_empty() {
            return;
        }

        let abs_sum: f64 = non_null.iter().map(|x| libm::fabs(x.1)).sum();
        if abs_sum == 0.0 {
            for item in non_null {
                if let Some(slot) = out.get_mut(item.0) {
                    *slot = Some(0.0);
                }
            }
        } else {
            for item in non_null {
                if let Some(slot) = out.get_mut(item.0) {
                    *slot = Some((item.1 / abs_sum) * target_gross);
                }
            }
        }
    });

    Series::from_f64(s.parent(), s.name(), out)
}

pub fn cs_sum(s: &Series) -> VtResult<Series> {
    let input = s.f64_values()?;
    let n = input.len();
    let mut out: Vec<Option<f64>> = vec![None; n];

    for_each_group(s, n, |rows| {
        let non_null: Vec<(usize, f64)> = rows
            .iter()
            .filter_map(|&r| input.get(r).copied().flatten().map(|v| (r, v)))
            .collect();

        if non_null.is_empty() {
            return;
        }

        let sum: f64 = non_null.iter().map(|x| x.1).sum();
        for item in non_null {
            if let Some(slot) = out.get_mut(item.0) {
                *slot = Some(sum);
            }
        }
    });

    Series::from_f64(s.parent(), s.name(), out)
}

pub fn cs_mean(s: &Series) -> VtResult<Series> {
    let input = s.f64_values()?;
    let n = input.len();
    let mut out: Vec<Option<f64>> = vec![None; n];

    for_each_group(s, n, |rows| {
        let non_null: Vec<(usize, f64)> = rows
            .iter()
            .filter_map(|&r| input.get(r).copied().flatten().map(|v| (r, v)))
            .collect();

        let cnt = non_null.len();
        if cnt == 0 {
            return;
        }

        let sum: f64 = non_null.iter().map(|x| x.1).sum();
        let mean = sum / (cnt as f64);
        for item in non_null {
            if let Some(slot) = out.get_mut(item.0) {
                *slot = Some(mean);
            }
        }
    });

    Series::from_f64(s.parent(), s.name(), out)
}

pub fn cs_std(s: &Series) -> VtResult<Series> {
    let input = s.f64_values()?;
    let n = input.len();
    let mut out: Vec<Option<f64>> = vec![None; n];

    for_each_group(s, n, |rows| {
        let non_null: Vec<(usize, f64)> = rows
            .iter()
            .filter_map(|&r| input.get(r).copied().flatten().map(|v| (r, v)))
            .collect();

        let cnt = non_null.len();
        if cnt < 2 {
            return;
        }

        let sum: f64 = non_null.iter().map(|x| x.1).sum();
        let mean = sum / (cnt as f64);
        let sum_sq: f64 = non_null
            .iter()
            .map(|x| {
                let d = x.1 - mean;
                d * d
            })
            .sum();
        let var = sum_sq / ((cnt - 1) as f64);
        let std_dev = libm::sqrt(var);

        for item in non_null {
            if let Some(slot) = out.get_mut(item.0) {
                *slot = Some(std_dev);
            }
        }
    });

    Series::from_f64(s.parent(), s.name(), out)
}

pub fn cs_count(s: &Series) -> VtResult<Series> {
    let input = s.f64_values()?;
    let n = input.len();
    let mut out: Vec<Option<f64>> = vec![None; n];

    for_each_group(s, n, |rows| {
        let non_null: Vec<(usize, f64)> = rows
            .iter()
            .filter_map(|&r| input.get(r).copied().flatten().map(|v| (r, v)))
            .collect();

        let cnt = non_null.len() as f64;
        for item in non_null {
            if let Some(slot) = out.get_mut(item.0) {
                *slot = Some(cnt);
            }
        }
    });

    Series::from_f64(s.parent(), s.name(), out)
}

pub fn cs_min(s: &Series) -> VtResult<Series> {
    let input = s.f64_values()?;
    let n = input.len();
    let mut out: Vec<Option<f64>> = vec![None; n];

    for_each_group(s, n, |rows| {
        let non_null: Vec<(usize, f64)> = rows
            .iter()
            .filter_map(|&r| input.get(r).copied().flatten().map(|v| (r, v)))
            .collect();

        if non_null.is_empty() {
            return;
        }

        let min_val = non_null.iter().fold(f64::INFINITY, |acc, x| acc.min(x.1));
        for item in non_null {
            if let Some(slot) = out.get_mut(item.0) {
                *slot = Some(min_val);
            }
        }
    });

    Series::from_f64(s.parent(), s.name(), out)
}

pub fn cs_max(s: &Series) -> VtResult<Series> {
    let input = s.f64_values()?;
    let n = input.len();
    let mut out: Vec<Option<f64>> = vec![None; n];

    for_each_group(s, n, |rows| {
        let non_null: Vec<(usize, f64)> = rows
            .iter()
            .filter_map(|&r| input.get(r).copied().flatten().map(|v| (r, v)))
            .collect();

        if non_null.is_empty() {
            return;
        }

        let max_val = non_null
            .iter()
            .fold(f64::NEG_INFINITY, |acc, x| acc.max(x.1));
        for item in non_null {
            if let Some(slot) = out.get_mut(item.0) {
                *slot = Some(max_val);
            }
        }
    });

    Series::from_f64(s.parent(), s.name(), out)
}

pub fn cs_quantile(s: &Series, buckets: usize) -> VtResult<Series> {
    let input = s.f64_values()?;
    let n = input.len();
    let mut out: Vec<Option<f64>> = vec![None; n];

    for_each_group(s, n, |rows| {
        let mut non_null: Vec<(usize, f64)> = rows
            .iter()
            .filter_map(|&r| input.get(r).copied().flatten().map(|v| (r, v)))
            .collect();

        if non_null.is_empty() {
            return;
        }

        non_null.sort_by(|a, b| a.1.partial_cmp(&b.1).unwrap_or(std::cmp::Ordering::Equal));
        let cnt = non_null.len();

        let mut i = 0;
        while i < cnt {
            let mut j = i + 1;
            while j < cnt
                && (non_null.get(j).map(|x| x.1).unwrap_or(0.0)
                    - non_null.get(i).map(|x| x.1).unwrap_or(0.0))
                .abs()
                    < 1e-12
            {
                j += 1;
            }
            let avg_rank = ((i + 1 + j) as f64) / 2.0;
            let pct_rk = if cnt <= 1 {
                0.5
            } else {
                (avg_rank - 1.0) / (cnt as f64 - 1.0)
            };

            let b = libm::fmin(buckets as f64, libm::floor(pct_rk * (buckets as f64)) + 1.0);

            for item in non_null.iter().take(j).skip(i) {
                if let Some(slot) = out.get_mut(item.0) {
                    *slot = Some(b);
                }
            }
            i = j;
        }
    });

    Series::from_f64(s.parent(), s.name(), out)
}

pub fn cs_top_bottom(s: &Series, top_pct: f64, bottom_pct: f64) -> VtResult<Series> {
    let input = s.f64_values()?;
    let n = input.len();
    let mut out: Vec<Option<f64>> = vec![None; n];

    for_each_group(s, n, |rows| {
        let mut non_null: Vec<(usize, f64)> = rows
            .iter()
            .filter_map(|&r| input.get(r).copied().flatten().map(|v| (r, v)))
            .collect();

        let cnt = non_null.len();
        if cnt < 2 {
            for item in non_null {
                if let Some(slot) = out.get_mut(item.0) {
                    *slot = Some(0.0);
                }
            }
            return;
        }

        non_null.sort_by(|a, b| a.1.partial_cmp(&b.1).unwrap_or(std::cmp::Ordering::Equal));
        let n_top = 1.max(libm::round((cnt as f64) * top_pct) as usize);
        let n_bot = 1.max(libm::round((cnt as f64) * bottom_pct) as usize);

        for (rank_asc, item) in non_null.iter().enumerate() {
            let rk_asc_1 = rank_asc + 1;
            let rk_desc_1 = cnt - rank_asc;
            let val = if rk_desc_1 <= n_top {
                1.0
            } else if rk_asc_1 <= n_bot {
                -1.0
            } else {
                0.0
            };
            if let Some(slot) = out.get_mut(item.0) {
                *slot = Some(val);
            }
        }
    });

    Series::from_f64(s.parent(), s.name(), out)
}

pub fn cs_top_n(s: &Series, n: usize) -> VtResult<Series> {
    let input = s.f64_values()?;
    let total_len = input.len();
    let mut out: Vec<Option<bool>> = vec![Some(false); total_len];

    for_each_group(s, total_len, |rows| {
        let mut non_null: Vec<(usize, f64)> = rows
            .iter()
            .filter_map(|&r| input.get(r).copied().flatten().map(|v| (r, v)))
            .collect();

        // Sort descending by value; stable sort preserves row order on tie
        non_null.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap_or(std::cmp::Ordering::Equal));

        for (rank, item) in non_null.iter().enumerate() {
            if let Some(slot) = out.get_mut(item.0) {
                *slot = Some(rank < n);
            }
        }
    });

    Series::from_values(s.parent(), s.name(), Values::Bool(out))
}

pub fn cs_weight_cap(s: &Series, max_weight: f64) -> VtResult<Series> {
    let cap = libm::fabs(max_weight);
    let input = s.f64_values()?;
    let out: Vec<Option<f64>> = input
        .into_iter()
        .map(|opt| opt.map(|v| libm::fmax(-cap, libm::fmin(cap, v))))
        .collect();
    Series::from_f64(s.parent(), s.name(), out)
}

pub fn cs_winsorize(s: &Series, lower: f64, upper: f64) -> VtResult<Series> {
    let input = s.f64_values()?;
    let n = input.len();
    let mut out: Vec<Option<f64>> = vec![None; n];

    for_each_group(s, n, |rows| {
        let mut non_null: Vec<(usize, f64)> = rows
            .iter()
            .filter_map(|&r| input.get(r).copied().flatten().map(|v| (r, v)))
            .collect();

        let cnt = non_null.len();
        if cnt == 0 {
            return;
        }

        non_null.sort_by(|a, b| a.1.partial_cmp(&b.1).unwrap_or(std::cmp::Ordering::Equal));
        let idx_l = (libm::round(lower * ((cnt - 1) as f64)) as usize).min(cnt - 1);
        let idx_u = (libm::round(upper * ((cnt - 1) as f64)) as usize).min(cnt - 1);

        let q_low = non_null.get(idx_l).map(|x| x.1).unwrap_or(0.0);
        let q_high = non_null.get(idx_u).map(|x| x.1).unwrap_or(0.0);

        for item in non_null {
            if let Some(slot) = out.get_mut(item.0) {
                *slot = Some(libm::fmax(q_low, libm::fmin(q_high, item.1)));
            }
        }
    });

    Series::from_f64(s.parent(), s.name(), out)
}

pub fn cs_neutralize(s: &Series, group: &Series) -> VtResult<Series> {
    s.check_parent(group)?;
    let input = s.f64_values()?;
    let grp_keys: Vec<Option<String>> = match group.values()? {
        Values::Str(v) => v,
        Values::I64(v) => v
            .into_iter()
            .map(|opt| opt.map(|x| x.to_string()))
            .collect(),
        Values::F64(v) => v
            .into_iter()
            .map(|opt| opt.map(|x| x.to_string()))
            .collect(),
        Values::Bool(v) => v
            .into_iter()
            .map(|opt| opt.map(|x| x.to_string()))
            .collect(),
        Values::Datetime(v) => v
            .into_iter()
            .map(|opt| opt.map(|x| x.to_string()))
            .collect(),
    };

    let n = input.len();
    let mut out: Vec<Option<f64>> = vec![None; n];

    for_each_group(s, n, |rows| {
        let mut cat_sums: HashMap<&str, (f64, usize)> = HashMap::new();
        for &r in rows {
            if let (Some(val), Some(key)) = (
                input.get(r).copied().flatten(),
                grp_keys.get(r).and_then(|k| k.as_deref()),
            ) {
                let entry = cat_sums.entry(key).or_insert((0.0, 0));
                entry.0 += val;
                entry.1 += 1;
            }
        }

        for &r in rows {
            if let (Some(val), Some(key)) = (
                input.get(r).copied().flatten(),
                grp_keys.get(r).and_then(|k| k.as_deref()),
            ) {
                if let Some(&(sum, cnt)) = cat_sums.get(key) {
                    if cnt > 0 {
                        let mean = sum / (cnt as f64);
                        if let Some(slot) = out.get_mut(r) {
                            *slot = Some(val - mean);
                        }
                    }
                }
            }
        }
    });

    Series::from_f64(s.parent(), s.name(), out)
}
