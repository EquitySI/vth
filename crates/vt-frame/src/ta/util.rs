//! Utility operators (ref, if_else, ts_latch, session_start).

use crate::kernels::util;
use crate::series::{Series, Values};
use vt_core::error::VtResult;

/// Stateful latching per symbol: True on entry, False on exit (exit wins on collision).
pub fn ts_latch(entry: &Series, exit: &Series, initial: bool) -> VtResult<Series> {
    entry.check_parent(exit)?;
    let e_vals = entry.bool_values().or_else(|_| {
        entry.f64_values().map(|v| {
            v.into_iter()
                .map(|opt| opt.map(|x| x != 0.0 && !x.is_nan()))
                .collect::<Vec<_>>()
        })
    })?;
    let x_vals = exit.bool_values().or_else(|_| {
        exit.f64_values().map(|v| {
            v.into_iter()
                .map(|opt| opt.map(|x| x != 0.0 && !x.is_nan()))
                .collect::<Vec<_>>()
        })
    })?;

    let n = e_vals.len();
    let mut out: Vec<Option<bool>> = vec![Some(false); n];

    for range in entry.parent().index.segments() {
        let seg_len = range.end - range.start;
        let mut e_seg = Vec::with_capacity(seg_len);
        let mut x_seg = Vec::with_capacity(seg_len);
        for i in range.clone() {
            e_seg.push(e_vals.get(i).copied().flatten().unwrap_or(false));
            x_seg.push(x_vals.get(i).copied().flatten().unwrap_or(false));
        }
        let res = util::ts_latch(&e_seg, &x_seg, initial);
        for (i, val) in range.zip(res) {
            if let Some(slot) = out.get_mut(i) {
                *slot = Some(val);
            }
        }
    }

    Series::from_values(entry.parent(), "ts_latch", Values::Bool(out))
}

/// Conditional multiplexer: a where cond is True, b where cond is False.
pub fn if_else(cond: &Series, a: &Series, b: &Series) -> VtResult<Series> {
    cond.check_parent(a)?;
    cond.check_parent(b)?;

    let cond_vals = cond.bool_values().or_else(|_| {
        cond.f64_values().map(|v| {
            v.into_iter()
                .map(|opt| opt.map(|x| x != 0.0 && !x.is_nan()))
                .collect::<Vec<_>>()
        })
    })?;
    let a_vals = a.f64_values()?;
    let b_vals = b.f64_values()?;

    let n = cond_vals.len();
    let mut out: Vec<Option<f64>> = vec![None; n];

    for i in 0..n {
        match cond_vals.get(i).copied().flatten() {
            Some(true) => {
                if let Some(slot) = out.get_mut(i) {
                    *slot = a_vals.get(i).copied().flatten();
                }
            }
            Some(false) => {
                if let Some(slot) = out.get_mut(i) {
                    *slot = b_vals.get(i).copied().flatten();
                }
            }
            None => {}
        }
    }

    Series::from_f64(cond.parent(), "if_else", out)
}

/// Read a series for a specific symbol aligned to each datetime.
pub fn ref_(x: &Series, target_symbol: &str) -> VtResult<Series> {
    let vals = x.f64_values()?;
    let n = vals.len();
    let mut out: Vec<Option<f64>> = vec![None; n];
    let parent = x.parent();

    for rows in parent.index.groups() {
        let mut target_val = None;
        for &r in rows {
            if parent.index.symbol_at(r) == target_symbol {
                target_val = vals.get(r).copied().flatten();
                break;
            }
        }
        for &r in rows {
            if let Some(slot) = out.get_mut(r) {
                *slot = target_val;
            }
        }
    }

    let out_name = format!("{}_{}", x.name(), target_symbol);
    Series::from_f64(parent, &out_name, out)
}

/// Detects session start (first bar of each trading day). The trading day of a bar is the day of
/// its end moved by the panel's day offset (`DataFrame::with_day_offset`); with no offset it is
/// the UTC day.
pub fn session_start(s: &Series) -> VtResult<Series> {
    let parent = s.parent();
    let times = &parent.index.times;
    let offset = i128::from(parent.index.day_offset_ns);
    let n = s.len();
    let mut out: Vec<Option<bool>> = vec![Some(false); n];

    const NANOS_PER_DAY: i128 = 86_400_000_000_000;

    for range in parent.index.segments() {
        let mut prev_day: Option<i128> = None;
        for i in range {
            let t = times.get(i).copied().unwrap_or(0);
            let day = (i128::from(t) + offset).div_euclid(NANOS_PER_DAY);
            let is_start = match prev_day {
                None => true,
                Some(p) => day != p,
            };
            prev_day = Some(day);
            if let Some(slot) = out.get_mut(i) {
                *slot = Some(is_start);
            }
        }
    }

    Series::from_values(parent, "session_start", Values::Bool(out))
}
