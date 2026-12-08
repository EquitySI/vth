//! The weights of a strategy's members (Spec 40, section 4): `equal`, `inverse_vol` and
//! `risk_parity`, then the limits in order (cap, floor, change cap) and the risk share of every
//! traded member.
//!
//! The input is the daily net returns of one training window, one series per member, all of the
//! same days. Members are processed in name order and nothing is random, so the same input gives
//! the same bits on every run (section 13). A window that cannot be weighted as asked is reported
//! in [`Blend::problems`] and gets no weight at all: no value is ever filled in for it.

use std::collections::BTreeMap;

use crate::error::{VtError, VtResult};

/// The most sweeps `risk_parity` runs (Spec 40, section 12: fixed, a number of the method).
const MAX_ITERATIONS: usize = 500;
/// `risk_parity` stops when every risk share is this close to `1 / n`.
const SHARE_TOLERANCE: f64 = 1e-8;
/// The smallest Cholesky pivot of a correlation matrix that counts as positive definite.
const MIN_PIVOT: f64 = 1e-12;
/// Rounding noise allowed when a weight or a sum of weights is compared with a limit.
const WEIGHT_NOISE: f64 = 1e-12;
/// How far the previous weights may be from adding up to 1, or from the cap.
const PREVIOUS_NOISE: f64 = 1e-9;
/// A blend whose variance is below this part of its members' variances has no risk to share.
const NO_RISK: f64 = 1e-12;

/// A weighting method of version 1.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Method {
    /// `1 / n` each.
    Equal,
    /// Proportional to `1 / standard deviation`.
    InverseVol,
    /// Every member adds the same share of the blend's variance.
    RiskParity,
}

impl Method {
    /// The method named `name`, as a fit request spells it.
    pub fn parse(name: &str) -> VtResult<Method> {
        match name {
            "equal" => Ok(Method::Equal),
            "inverse_vol" => Ok(Method::InverseVol),
            "risk_parity" => Ok(Method::RiskParity),
            _ => Err(VtError::config(format!(
                "the weighting method '{name}' is not known. Use equal, inverse_vol or \
                 risk_parity."
            ))),
        }
    }

    /// The name of the method.
    pub fn as_str(self) -> &'static str {
        match self {
            Method::Equal => "equal",
            Method::InverseVol => "inverse_vol",
            Method::RiskParity => "risk_parity",
        }
    }
}

/// The limits on the weights (Spec 40, section 4.2), each a fraction of the gross of 1.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Limits {
    /// No member above it. Above 0, at most 1 (1 means no cap).
    pub cap: f64,
    /// A member below it is dropped from the window. 0 to 0.2, below the cap.
    pub floor: f64,
    /// No weight moves by more than this from the previous window. Above 0, at most 1.
    pub max_change: f64,
}

impl Limits {
    fn check(&self) -> VtResult<()> {
        let Limits {
            cap,
            floor,
            max_change,
        } = *self;
        if !(cap > 0.0 && cap <= 1.0) {
            return Err(VtError::config(format!(
                "weights.cap must be above 0 and at most 1, got {cap}. The default is 0.2."
            )));
        }
        if !(0.0..=0.2).contains(&floor) {
            return Err(VtError::config(format!(
                "weights.floor must be from 0 to 0.2, got {floor}. The default is 0.01."
            )));
        }
        if floor >= cap {
            return Err(VtError::config(format!(
                "weights.floor must be below weights.cap, got a floor of {floor} and a cap of \
                 {cap}. Lower the floor or raise the cap."
            )));
        }
        if !(max_change > 0.0 && max_change <= 1.0) {
            return Err(VtError::config(format!(
                "weights.max_change must be above 0 and at most 1, got {max_change}. The default \
                 is 0.1; 1 turns it off."
            )));
        }
        Ok(())
    }
}

/// The weights of one window.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Blend {
    /// The traded weight of every member that holds one; they add up to 1.
    pub weights: BTreeMap<String, f64>,
    /// The share of the blend's variance each traded member adds; they add up to 1. Empty when it
    /// cannot be measured: a traded member has no returns here, or the blend does not move.
    pub risk_shares: BTreeMap<String, f64>,
    /// The method used instead of the one asked for.
    pub fallback: Option<Method>,
    /// Why the window cannot be weighted. When there is any, there are no weights.
    pub problems: Vec<String>,
}

impl Blend {
    fn refused(problems: Vec<String>) -> Blend {
        Blend {
            problems,
            ..Blend::default()
        }
    }
}

/// The members of a window in name order, with their volatilities and correlation matrix.
struct Window<'a> {
    names: Vec<&'a str>,
    /// Sample standard deviation of each member's returns.
    sd: Vec<f64>,
    /// Sample correlation, one row per member.
    correlation: Vec<Vec<f64>>,
    days: usize,
}

/// The weights of the members whose daily returns are `returns`, after the limits.
///
/// `previous` holds the traded weights of the window before, for the change cap; a member that is
/// only there keeps a part of its weight while it leaves. An argument that no window could use
/// (a limit out of range) is a `ConfigError`; what is wrong with this window is in
/// [`Blend::problems`].
pub fn blend_weights(
    returns: &BTreeMap<String, Vec<f64>>,
    method: Method,
    limits: Limits,
    previous: Option<&BTreeMap<String, f64>>,
) -> VtResult<Blend> {
    limits.check()?;
    let mut problems = previous.map_or_else(Vec::new, |p| previous_problems(p, limits.cap));
    let window = match measure(returns) {
        Ok(window) if problems.is_empty() => window,
        Ok(_) => return Ok(Blend::refused(problems)),
        Err(found) => {
            problems.extend(found);
            return Ok(Blend::refused(problems));
        }
    };
    let (raw, fallback) = method_weights(&window, method);
    let target = match limited(&window.names, &raw, limits) {
        Ok(target) => target,
        Err(problem) => return Ok(Blend::refused(vec![problem])),
    };
    let weights = change_capped(target, previous, limits.max_change);
    Ok(Blend {
        risk_shares: risk_shares(&window, &weights),
        weights,
        fallback,
        problems: Vec::new(),
    })
}

fn previous_problems(previous: &BTreeMap<String, f64>, cap: f64) -> Vec<String> {
    let mut problems = Vec::new();
    for (name, &weight) in previous {
        if !weight.is_finite() || weight < 0.0 {
            problems.push(format!(
                "the previous weight of '{name}' is {weight}. Pass the traded weights of the \
                 window before."
            ));
        } else if weight > cap + PREVIOUS_NOISE {
            problems.push(format!(
                "the previous weight of '{name}' is {weight}, above the cap of {cap}. Pass the \
                 weights traded under this cap, or no previous weights."
            ));
        }
    }
    // the sum of no values is -0.0, which would be printed with its sign
    let total = previous.values().sum::<f64>() + 0.0;
    if problems.is_empty() && (total - 1.0).abs() > PREVIOUS_NOISE {
        problems.push(format!(
            "the previous weights add up to {total}, not 1. Pass the traded weights of the window \
             before, or no previous weights."
        ));
    }
    problems
}

/// Checks the returns and measures them; every member's problem is listed.
fn measure(returns: &BTreeMap<String, Vec<f64>>) -> Result<Window<'_>, Vec<String>> {
    if returns.is_empty() {
        return Err(vec![
            "there are no members. Pass the daily returns of at least one.".to_owned(),
        ]);
    }
    let mut problems = Vec::new();
    let days = returns.values().next().map_or(0, Vec::len);
    if returns.values().any(|r| r.len() != days) {
        let counts: Vec<String> = returns
            .iter()
            .map(|(name, r)| format!("{name}: {}", r.len()))
            .collect();
        problems.push(format!(
            "the members have different numbers of returns ({}). Pass the days all of them share.",
            counts.join(", ")
        ));
    }
    let mut names = Vec::with_capacity(returns.len());
    let mut sd = Vec::with_capacity(returns.len());
    let mut scaled = Vec::with_capacity(returns.len());
    for (name, values) in returns {
        match standardize(name, values) {
            Ok((deviation, z)) => {
                names.push(name.as_str());
                sd.push(deviation);
                scaled.push(z);
            }
            Err(problem) => problems.push(problem),
        }
    }
    if !problems.is_empty() {
        return Err(problems);
    }
    let degrees = (days - 1) as f64;
    let correlation = scaled
        .iter()
        .enumerate()
        .map(|(i, a)| {
            scaled
                .iter()
                .enumerate()
                .map(|(j, b)| if i == j { 1.0 } else { dot(a, b) / degrees })
                .collect()
        })
        .collect();
    Ok(Window {
        names,
        sd,
        correlation,
        days,
    })
}

/// The sample standard deviation of one member's returns and its returns in units of it.
fn standardize(name: &str, values: &[f64]) -> Result<(f64, Vec<f64>), String> {
    if values.len() < 2 {
        return Err(format!(
            "'{name}' has {} return(s); a standard deviation needs at least 2.",
            values.len()
        ));
    }
    if let Some(day) = values.iter().position(|v| !v.is_finite()) {
        return Err(format!(
            "'{name}' has a return that is not a finite number at position {day}. Fix the series \
             or leave the member out."
        ));
    }
    let still = format!(
        "'{name}' does not move in these returns (standard deviation 0). Leave it out of the \
         members."
    );
    if values.windows(2).all(|pair| pair.first() == pair.last()) {
        return Err(still);
    }
    let mean = values.iter().sum::<f64>() / values.len() as f64;
    let centred: Vec<f64> = values.iter().map(|v| v - mean).collect();
    let variance = dot(&centred, &centred) / (values.len() - 1) as f64;
    if !variance.is_finite() {
        return Err(format!(
            "'{name}' has returns too large to measure. Pass daily returns as fractions."
        ));
    }
    if variance <= 0.0 {
        return Err(still);
    }
    let deviation = variance.sqrt();
    Ok((deviation, centred.iter().map(|v| v / deviation).collect()))
}

fn dot(a: &[f64], b: &[f64]) -> f64 {
    a.iter().zip(b).map(|(x, y)| x * y).sum()
}

fn normalized(values: Vec<f64>) -> Vec<f64> {
    let total: f64 = values.iter().sum();
    values.into_iter().map(|v| v / total).collect()
}

/// The weights of the method before any limit, and the method used instead if it could not.
fn method_weights(window: &Window<'_>, method: Method) -> (Vec<f64>, Option<Method>) {
    let equal = || vec![1.0 / window.names.len() as f64; window.names.len()];
    match method {
        Method::Equal => (equal(), None),
        Method::InverseVol => (inverse_vol(&window.sd), None),
        Method::RiskParity => match risk_parity(window) {
            Some(weights) => (weights, None),
            None => (inverse_vol(&window.sd), Some(Method::InverseVol)),
        },
    }
}

fn inverse_vol(sd: &[f64]) -> Vec<f64> {
    // relative to the calmest member, so that no weight overflows
    let calmest = sd.iter().copied().fold(f64::INFINITY, f64::min);
    normalized(sd.iter().map(|s| calmest / s).collect())
}

/// Risk parity by cyclical coordinate descent from equal weights, or `None` when the covariance
/// is not positive definite or the shares do not settle.
///
/// It solves on the correlation matrix for `y = weight * standard deviation`: at risk parity
/// every `y_i * (R y)_i` is the same.
fn risk_parity(window: &Window<'_>) -> Option<Vec<f64>> {
    let n = window.names.len();
    if n == 1 {
        return Some(vec![1.0]);
    }
    let r = &window.correlation;
    if window.days <= n || !positive_definite(r) {
        return None;
    }
    let widest = window.sd.iter().copied().fold(0.0, f64::max);
    let mut y: Vec<f64> = window.sd.iter().map(|s| s / widest).collect();
    // the solution has y' R y = 1, so the equal weights are scaled to it
    let scale = quadratic(r, &y).sqrt();
    if !(scale.is_finite() && scale > 0.0) {
        return None;
    }
    y.iter_mut().for_each(|v| *v /= scale);
    let budget = 1.0 / n as f64;
    for _ in 0..MAX_ITERATIONS {
        for (i, row) in r.iter().enumerate() {
            let own = y.get(i).copied()?;
            let others = dot(row, &y) - own;
            let root = (others * others + 4.0 * budget).sqrt();
            // the positive root of y^2 + others * y - budget, without cancellation
            let next = if others > 0.0 {
                2.0 * budget / (others + root)
            } else {
                (root - others) / 2.0
            };
            if !(next.is_finite() && next > 0.0) {
                return None;
            }
            *y.get_mut(i)? = next;
        }
        let total = quadratic(r, &y);
        let settled = r
            .iter()
            .zip(&y)
            .all(|(row, own)| (own * dot(row, &y) / total - budget).abs() <= SHARE_TOLERANCE);
        if settled {
            let calmest = window.sd.iter().copied().fold(f64::INFINITY, f64::min);
            let weights = y.iter().zip(&window.sd).map(|(v, s)| v * (calmest / s));
            return Some(normalized(weights.collect()));
        }
    }
    None
}

fn quadratic(matrix: &[Vec<f64>], v: &[f64]) -> f64 {
    matrix.iter().zip(v).map(|(row, x)| x * dot(row, v)).sum()
}

/// Whether the Cholesky factorisation of `matrix` has no pivot at or below [`MIN_PIVOT`].
fn positive_definite(matrix: &[Vec<f64>]) -> bool {
    let mut lower: Vec<Vec<f64>> = Vec::with_capacity(matrix.len());
    for (i, row) in matrix.iter().enumerate() {
        let mut next: Vec<f64> = Vec::with_capacity(i + 1);
        for (above, a) in lower.iter().zip(row) {
            let pivot = above.last().copied().unwrap_or(0.0);
            next.push((a - dot(&next, above)) / pivot);
        }
        let rest = row.get(i).copied().unwrap_or(0.0) - dot(&next, &next);
        if rest.is_nan() || rest <= MIN_PIVOT {
            return false;
        }
        next.push(rest.sqrt());
        lower.push(next);
    }
    true
}

/// The method's weights under the cap and the floor (steps 2 and 3 of section 4.2).
fn limited(names: &[&str], raw: &[f64], limits: Limits) -> Result<BTreeMap<String, f64>, String> {
    let Limits { cap, floor, .. } = limits;
    let first = capped(raw.to_vec(), cap).ok_or_else(|| infeasible(names, cap, &[], floor))?;
    let (kept, dropped): (Vec<_>, Vec<_>) = names
        .iter()
        .copied()
        .zip(first)
        .partition(|(_, w)| *w >= floor - WEIGHT_NOISE);
    let kept_names: Vec<&str> = kept.iter().map(|(name, _)| *name).collect();
    let dropped: Vec<&str> = dropped.iter().map(|(name, _)| *name).collect();
    if kept.is_empty() {
        return Err(format!(
            "every member is below the floor of {floor} ({}). Lower the floor or use fewer \
             members.",
            dropped.join(", ")
        ));
    }
    let weights = if dropped.is_empty() {
        kept.into_iter().map(|(_, w)| w).collect()
    } else {
        let rest = normalized(kept.into_iter().map(|(_, w)| w).collect());
        capped(rest, cap).ok_or_else(|| infeasible(&kept_names, cap, &dropped, floor))?
    };
    Ok(kept_names
        .into_iter()
        .map(str::to_owned)
        .zip(weights)
        .collect())
}

/// `weights` (adding up to 1) with none above `cap`: the excess is shared among the others in
/// proportion to their weights, until none is above. `None` when there are too few members.
fn capped(mut weights: Vec<f64>, cap: f64) -> Option<Vec<f64>> {
    let n = weights.len() as f64;
    if n * cap < 1.0 - WEIGHT_NOISE {
        return None;
    }
    if n * cap <= 1.0 + WEIGHT_NOISE {
        return Some(vec![1.0 / n; weights.len()]);
    }
    let mut at_cap = vec![false; weights.len()];
    loop {
        let mut moved = false;
        for (weight, fixed) in weights.iter_mut().zip(&mut at_cap) {
            if !*fixed && *weight > cap {
                *weight = cap;
                *fixed = true;
                moved = true;
            }
        }
        if !moved {
            return Some(weights);
        }
        let fixed = at_cap.iter().filter(|f| **f).count() as f64;
        let free: f64 = weights
            .iter()
            .zip(&at_cap)
            .filter(|(_, fixed)| !**fixed)
            .map(|(w, _)| w)
            .sum();
        // every member left is at the cap, or has no weight to take a part of the excess with
        if free <= 0.0 {
            return Some(weights);
        }
        let share = (1.0 - cap * fixed) / free;
        for (weight, fixed) in weights.iter_mut().zip(&at_cap) {
            if !*fixed {
                *weight *= share;
            }
        }
    }
}

/// Why the cap cannot be met, with the smallest cap that works.
fn infeasible(names: &[&str], cap: f64, dropped: &[&str], floor: f64) -> String {
    let after = if dropped.is_empty() {
        String::new()
    } else {
        format!("after the floor of {floor} drops {}, ", dropped.join(", "))
    };
    // rounded up, so that the number shown is enough
    let enough = (10_000.0 / names.len() as f64).ceil() / 10_000.0;
    let needed = (1.0 / cap - WEIGHT_NOISE).ceil();
    format!(
        "{after}{} member(s) ({}) cannot meet a cap of {cap}, which needs at least {needed}. Add \
         candidates or raise the cap to {enough} or more.",
        names.len(),
        names.join(", ")
    )
}

/// `target`, or only a step from `previous` towards it: `p + k * (t - p)` with the largest `k` up
/// to 1 at which no weight moves by more than `max_change`.
fn change_capped(
    target: BTreeMap<String, f64>,
    previous: Option<&BTreeMap<String, f64>>,
    max_change: f64,
) -> BTreeMap<String, f64> {
    let Some(previous) = previous else {
        return target;
    };
    let mut moves: BTreeMap<&str, (f64, f64)> = previous
        .iter()
        .map(|(name, &p)| (name.as_str(), (p, 0.0)))
        .collect();
    for (name, &t) in &target {
        moves.entry(name.as_str()).or_insert((0.0, 0.0)).1 = t;
    }
    let largest = moves
        .values()
        .fold(0.0, |m, (p, t)| f64::max(m, (t - p).abs()));
    if largest <= max_change + WEIGHT_NOISE {
        return target;
    }
    let step = max_change / largest;
    moves
        .into_iter()
        .map(|(name, (p, t))| (name.to_owned(), p + step * (t - p)))
        .filter(|(_, weight)| *weight > WEIGHT_NOISE)
        .collect()
}

/// `w_i * (C w)_i / w' C w` of every traded member, when all of them have returns here.
fn risk_shares(window: &Window<'_>, weights: &BTreeMap<String, f64>) -> BTreeMap<String, f64> {
    let held = window
        .names
        .iter()
        .filter(|name| weights.contains_key(**name))
        .count();
    if held != weights.len() {
        return BTreeMap::new();
    }
    let widest = window.sd.iter().copied().fold(0.0, f64::max);
    let y: Vec<f64> = window
        .names
        .iter()
        .zip(&window.sd)
        .map(|(name, s)| weights.get(*name).copied().unwrap_or(0.0) * (s / widest))
        .collect();
    let total = quadratic(&window.correlation, &y);
    if total.is_nan() || total <= NO_RISK * dot(&y, &y) {
        return BTreeMap::new();
    }
    window
        .names
        .iter()
        .zip(&window.correlation)
        .zip(&y)
        .filter(|((name, _), _)| weights.contains_key(**name))
        .map(|((name, row), own)| ((*name).to_owned(), own * dot(row, &y) / total))
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    const OPEN: Limits = Limits {
        cap: 1.0,
        floor: 0.0,
        max_change: 1.0,
    };

    fn returns(series: &[(&str, &[f64])]) -> BTreeMap<String, Vec<f64>> {
        series
            .iter()
            .map(|(name, values)| ((*name).to_owned(), values.to_vec()))
            .collect()
    }

    fn weights(list: &[(&str, f64)]) -> BTreeMap<String, f64> {
        list.iter()
            .map(|(name, w)| ((*name).to_owned(), *w))
            .collect()
    }

    /// Series with chosen standard deviations and no correlation between them: the columns of a
    /// Hadamard matrix of order 8 (each is +1 or -1 in a pattern orthogonal to the others).
    fn orthogonal(scales: &[(&str, f64)]) -> BTreeMap<String, Vec<f64>> {
        let patterns: [[f64; 8]; 4] = [
            [1.0, -1.0, 1.0, -1.0, 1.0, -1.0, 1.0, -1.0],
            [1.0, 1.0, -1.0, -1.0, 1.0, 1.0, -1.0, -1.0],
            [1.0, -1.0, -1.0, 1.0, 1.0, -1.0, -1.0, 1.0],
            [1.0, 1.0, 1.0, 1.0, -1.0, -1.0, -1.0, -1.0],
        ];
        scales
            .iter()
            .zip(patterns)
            .map(|((name, scale), pattern)| {
                let values = pattern.iter().map(|p| p * scale).collect();
                ((*name).to_owned(), values)
            })
            .collect()
    }

    fn blend(returns: &BTreeMap<String, Vec<f64>>, method: Method, limits: Limits) -> Blend {
        blend_weights(returns, method, limits, None).unwrap()
    }

    fn assert_weights(found: &BTreeMap<String, f64>, wanted: &[(&str, f64)]) {
        assert_eq!(
            found.keys().map(String::as_str).collect::<Vec<_>>(),
            wanted.iter().map(|(n, _)| *n).collect::<Vec<_>>()
        );
        for (name, w) in wanted {
            let got = found.get(*name).copied().unwrap();
            assert!((got - w).abs() < 1e-7, "{name}: {got} is not {w}");
        }
    }

    fn total(values: &BTreeMap<String, f64>) -> f64 {
        values.values().sum()
    }

    fn refused(found: &Blend, part: &str) {
        assert!(found.weights.is_empty(), "{found:?}");
        assert!(found.risk_shares.is_empty(), "{found:?}");
        assert!(
            found.problems.iter().any(|p| p.contains(part)),
            "{part}: {:?}",
            found.problems
        );
    }

    #[test]
    fn equal_gives_each_member_one_over_n() {
        let r = orthogonal(&[("c", 0.04), ("a", 0.01), ("b", 0.02)]);
        let found = blend(&r, Method::Equal, OPEN);
        assert_weights(
            &found.weights,
            &[("a", 1.0 / 3.0), ("b", 1.0 / 3.0), ("c", 1.0 / 3.0)],
        );
        // uncorrelated members: the share of each is its variance over the sum, 1, 4 and 16
        assert_weights(
            &found.risk_shares,
            &[("a", 1.0 / 21.0), ("b", 4.0 / 21.0), ("c", 16.0 / 21.0)],
        );
        assert_eq!(found.fallback, None);
        assert!(found.problems.is_empty());
    }

    #[test]
    fn inverse_vol_weights_by_one_over_the_standard_deviation() {
        let r = orthogonal(&[("a", 0.01), ("b", 0.02), ("c", 0.04)]);
        let found = blend(&r, Method::InverseVol, OPEN);
        assert_weights(
            &found.weights,
            &[("a", 4.0 / 7.0), ("b", 2.0 / 7.0), ("c", 1.0 / 7.0)],
        );
        assert!((total(&found.risk_shares) - 1.0).abs() < 1e-12);
    }

    #[test]
    fn risk_parity_of_uncorrelated_members_is_inverse_vol() {
        let r = orthogonal(&[("a", 0.01), ("b", 0.02), ("c", 0.04)]);
        let found = blend(&r, Method::RiskParity, OPEN);
        assert_eq!(found.fallback, None);
        assert_weights(
            &found.weights,
            &[("a", 4.0 / 7.0), ("b", 2.0 / 7.0), ("c", 1.0 / 7.0)],
        );
        for share in found.risk_shares.values() {
            assert!((share - 1.0 / 3.0).abs() < 1e-8);
        }
    }

    #[test]
    fn risk_parity_gives_two_correlated_members_equal_shares() {
        // two members always have risk parity weights proportional to 1 / sd, whatever their
        // correlation
        let r = returns(&[
            ("a", &[0.01, -0.01, 0.02, -0.02, 0.01]),
            ("b", &[0.03, -0.02, 0.05, -0.03, 0.00]),
        ]);
        let parity = blend(&r, Method::RiskParity, OPEN);
        let inverse = blend(&r, Method::InverseVol, OPEN);
        for (name, w) in &inverse.weights {
            assert!((parity.weights.get(name).unwrap() - w).abs() < 1e-7);
        }
        for share in parity.risk_shares.values() {
            assert!((share - 0.5).abs() < 1e-8);
        }
    }

    #[test]
    fn risk_parity_of_three_correlated_members_equalises_the_shares() {
        let r = returns(&[
            ("a", &[0.010, -0.012, 0.018, -0.020, 0.011, 0.004, -0.007]),
            ("b", &[0.030, -0.020, 0.050, -0.030, 0.001, 0.012, -0.015]),
            ("c", &[-0.004, 0.006, 0.001, 0.003, -0.009, 0.002, 0.005]),
        ]);
        let found = blend(&r, Method::RiskParity, OPEN);
        assert_eq!(found.fallback, None);
        assert!((total(&found.weights) - 1.0).abs() < 1e-12);
        for share in found.risk_shares.values() {
            assert!((share - 1.0 / 3.0).abs() < 1e-8, "{share}");
        }
    }

    #[test]
    fn a_covariance_that_is_not_positive_definite_falls_back_to_inverse_vol() {
        // b is twice a: a singular covariance
        let r = returns(&[
            ("a", &[0.01, -0.01, 0.02, -0.02]),
            ("b", &[0.02, -0.02, 0.04, -0.04]),
        ]);
        let found = blend(&r, Method::RiskParity, OPEN);
        assert_eq!(found.fallback, Some(Method::InverseVol));
        assert_weights(&found.weights, &[("a", 2.0 / 3.0), ("b", 1.0 / 3.0)]);
        assert!(found.problems.is_empty());
        // fewer days than members is singular too
        let short = returns(&[("a", &[0.01, -0.01]), ("b", &[0.02, -0.05])]);
        let found = blend(&short, Method::RiskParity, OPEN);
        assert_eq!(found.fallback, Some(Method::InverseVol));
    }

    #[test]
    fn a_blend_that_does_not_move_has_no_risk_shares() {
        let r = returns(&[("a", &[0.01, -0.01, 0.02]), ("b", &[-0.01, 0.01, -0.02])]);
        let found = blend(&r, Method::Equal, OPEN);
        assert_weights(&found.weights, &[("a", 0.5), ("b", 0.5)]);
        assert!(found.risk_shares.is_empty());
    }

    #[test]
    fn the_cap_shares_the_excess_in_proportion_until_none_is_above() {
        // method weights 8/15, 4/15, 2/15, 1/15; a cap of 0.3 fixes a, then b
        let r = orthogonal(&[("a", 0.01), ("b", 0.02), ("c", 0.04), ("d", 0.08)]);
        let limits = Limits { cap: 0.3, ..OPEN };
        let found = blend(&r, Method::InverseVol, limits);
        assert_weights(
            &found.weights,
            &[("a", 0.3), ("b", 0.3), ("c", 0.8 / 3.0), ("d", 0.4 / 3.0)],
        );
        assert!((total(&found.weights) - 1.0).abs() < 1e-12);
    }

    #[test]
    fn a_cap_of_one_over_n_is_equal_weight() {
        let r = orthogonal(&[("a", 0.01), ("b", 0.02), ("c", 0.04), ("d", 0.08)]);
        let limits = Limits { cap: 0.25, ..OPEN };
        let found = blend(&r, Method::InverseVol, limits);
        assert_weights(
            &found.weights,
            &[("a", 0.25), ("b", 0.25), ("c", 0.25), ("d", 0.25)],
        );
    }

    #[test]
    fn an_infeasible_cap_is_named_with_the_smallest_cap_that_works() {
        let r = orthogonal(&[("a", 0.01), ("b", 0.02), ("c", 0.04), ("d", 0.08)]);
        let limits = Limits { cap: 0.2, ..OPEN };
        let found = blend(&r, Method::Equal, limits);
        refused(&found, "4 member(s) (a, b, c, d) cannot meet a cap of 0.2");
        refused(&found, "needs at least 5");
        refused(&found, "raise the cap to 0.25 or more");
    }

    #[test]
    fn one_member_is_weighted_only_without_a_cap_below_one() {
        let r = returns(&[("a", &[0.01, -0.02, 0.03])]);
        for method in [Method::Equal, Method::InverseVol, Method::RiskParity] {
            let found = blend(&r, method, OPEN);
            assert_weights(&found.weights, &[("a", 1.0)]);
            assert_weights(&found.risk_shares, &[("a", 1.0)]);
        }
        let capped = blend(&r, Method::Equal, Limits { cap: 0.2, ..OPEN });
        refused(&capped, "1 member(s) (a) cannot meet a cap of 0.2");
    }

    #[test]
    fn the_floor_drops_a_member_and_the_cap_runs_again() {
        // method weights 8/15, 4/15, 2/15, 1/15
        let r = orthogonal(&[("a", 0.01), ("b", 0.02), ("c", 0.04), ("d", 0.08)]);
        let limits = Limits {
            cap: 0.5,
            floor: 0.1,
            max_change: 1.0,
        };
        let found = blend(&r, Method::InverseVol, limits);
        assert_weights(
            &found.weights,
            &[("a", 0.5), ("b", 1.0 / 3.0), ("c", 1.0 / 6.0)],
        );
        assert!((total(&found.risk_shares) - 1.0).abs() < 1e-12);
    }

    #[test]
    fn a_floor_that_leaves_too_few_members_or_none_is_a_problem() {
        let r = orthogonal(&[("a", 0.01), ("b", 0.02), ("c", 0.04), ("d", 0.08)]);
        let tight = Limits {
            cap: 0.3,
            floor: 0.15,
            max_change: 1.0,
        };
        let found = blend(&r, Method::InverseVol, tight);
        refused(&found, "after the floor of 0.15 drops d");
        let many: Vec<(String, Vec<f64>)> = (0..10)
            .map(|i| (format!("m{i}"), vec![0.01, -0.01, 0.02]))
            .collect();
        let none = Limits {
            cap: 0.5,
            floor: 0.2,
            max_change: 1.0,
        };
        let found = blend(&many.into_iter().collect(), Method::Equal, none);
        refused(&found, "every member is below the floor of 0.2");
    }

    #[test]
    fn the_change_cap_moves_only_a_step_towards_the_target() {
        let r = orthogonal(&[("a", 0.01), ("b", 0.02), ("c", 0.04)]);
        let limits = Limits {
            max_change: 0.1,
            ..OPEN
        };
        // target a 4/7, b 2/7, c 1/7 and d leaves; a moves the most, so a binds the step
        let previous = weights(&[("a", 0.25), ("b", 0.25), ("c", 0.25), ("d", 0.25)]);
        let found = blend_weights(&r, Method::InverseVol, limits, Some(&previous)).unwrap();
        let k = 0.1 / (4.0 / 7.0 - 0.25);
        assert_weights(
            &found.weights,
            &[
                ("a", 0.35),
                ("b", 0.25 + k * (2.0 / 7.0 - 0.25)),
                ("c", 0.25 + k * (1.0 / 7.0 - 0.25)),
                ("d", 0.25 * (1.0 - k)),
            ],
        );
        assert!((total(&found.weights) - 1.0).abs() < 1e-12);
        // d has no returns in this window, so no share can be measured
        assert!(found.risk_shares.is_empty());
    }

    #[test]
    fn the_change_cap_keeps_the_cap_and_does_not_bind_on_a_small_move() {
        let r = orthogonal(&[("a", 0.01), ("b", 0.02), ("c", 0.04), ("d", 0.08)]);
        let limits = Limits {
            cap: 0.3,
            floor: 0.0,
            max_change: 0.05,
        };
        let previous = weights(&[("a", 0.1), ("b", 0.3), ("c", 0.3), ("d", 0.3)]);
        let found = blend_weights(&r, Method::InverseVol, limits, Some(&previous)).unwrap();
        assert!((total(&found.weights) - 1.0).abs() < 1e-12);
        assert!(found.weights.values().all(|w| *w <= 0.3 + 1e-12));
        assert!(found.risk_shares.len() == 4);
        let same = weights(&[("a", 0.3), ("b", 0.3), ("c", 0.27), ("d", 0.13)]);
        let near = blend_weights(&r, Method::InverseVol, limits, Some(&same)).unwrap();
        assert_weights(
            &near.weights,
            &[("a", 0.3), ("b", 0.3), ("c", 0.8 / 3.0), ("d", 0.4 / 3.0)],
        );
    }

    #[test]
    fn previous_weights_that_are_not_weights_are_refused() {
        let r = orthogonal(&[("a", 0.01), ("b", 0.02)]);
        let limits = Limits { cap: 0.6, ..OPEN };
        for (previous, part) in [
            (weights(&[("a", 0.5), ("b", 0.2)]), "add up to"),
            (weights(&[]), "add up to 0"),
            (weights(&[("a", f64::NAN), ("b", 0.5)]), "is NaN"),
            (weights(&[("a", -0.5), ("b", 1.5)]), "is -0.5"),
            (weights(&[("a", 0.9), ("b", 0.1)]), "above the cap"),
        ] {
            let found = blend_weights(&r, Method::Equal, limits, Some(&previous)).unwrap();
            refused(&found, part);
        }
    }

    #[test]
    fn bad_returns_are_named_and_give_no_weight() {
        for (series, part) in [
            (returns(&[]), "there are no members"),
            (returns(&[("a", &[])]), "'a' has 0 return(s)"),
            (returns(&[("a", &[0.01])]), "'a' has 1 return(s)"),
            (
                returns(&[("a", &[0.01, f64::NAN]), ("b", &[0.01, 0.02])]),
                "'a' has a return that is not a finite number at position 1",
            ),
            (
                returns(&[("a", &[0.01, 0.02]), ("b", &[f64::INFINITY, 0.02])]),
                "'b' has a return that is not a finite number at position 0",
            ),
            (
                returns(&[("a", &[0.01, 0.02, 0.0]), ("b", &[0.01, 0.02])]),
                "different numbers of returns (a: 3, b: 2)",
            ),
            (
                returns(&[("a", &[0.001; 5]), ("b", &[0.01, 0.0, 0.02, 0.0, 0.01])]),
                "'a' does not move",
            ),
            (returns(&[("a", &[1e200, -1e200])]), "too large to measure"),
            (returns(&[("a", &[1e-200, 2e-200])]), "does not move"),
        ] {
            for method in [Method::Equal, Method::InverseVol, Method::RiskParity] {
                refused(&blend(&series, method, OPEN), part);
            }
        }
    }

    #[test]
    fn every_bad_member_is_listed() {
        let r = returns(&[("a", &[0.1, 0.1]), ("b", &[f64::NAN, 0.1])]);
        assert_eq!(blend(&r, Method::Equal, OPEN).problems.len(), 2);
    }

    #[test]
    fn limits_out_of_range_are_a_config_error() {
        let r = orthogonal(&[("a", 0.01), ("b", 0.02)]);
        for limits in [
            Limits { cap: 0.0, ..OPEN },
            Limits { cap: 1.5, ..OPEN },
            Limits {
                cap: f64::NAN,
                ..OPEN
            },
            Limits {
                floor: -0.1,
                ..OPEN
            },
            Limits { floor: 0.3, ..OPEN },
            Limits {
                cap: 0.1,
                floor: 0.1,
                max_change: 1.0,
            },
            Limits {
                max_change: 0.0,
                ..OPEN
            },
            Limits {
                max_change: f64::INFINITY,
                ..OPEN
            },
        ] {
            assert!(
                blend_weights(&r, Method::Equal, limits, None).is_err(),
                "{limits:?}"
            );
        }
        assert!(Method::parse("min_variance").is_err());
        assert_eq!(
            Method::parse("risk_parity").unwrap().as_str(),
            "risk_parity"
        );
    }

    #[test]
    fn the_same_input_gives_the_same_bits() {
        let r = returns(&[
            ("a", &[0.010, -0.012, 0.018, -0.020, 0.011, 0.004, -0.007]),
            ("b", &[0.030, -0.020, 0.050, -0.030, 0.001, 0.012, -0.015]),
            ("c", &[-0.004, 0.006, 0.001, 0.003, -0.009, 0.002, 0.005]),
        ]);
        let limits = Limits {
            cap: 0.5,
            floor: 0.01,
            max_change: 0.1,
        };
        let previous = weights(&[("a", 0.4), ("b", 0.4), ("c", 0.2)]);
        let first = blend_weights(&r, Method::RiskParity, limits, Some(&previous)).unwrap();
        for _ in 0..3 {
            let again = blend_weights(&r, Method::RiskParity, limits, Some(&previous)).unwrap();
            let bits = |b: &Blend| -> Vec<u64> {
                b.weights
                    .values()
                    .chain(b.risk_shares.values())
                    .map(|v| v.to_bits())
                    .collect()
            };
            assert_eq!(bits(&first), bits(&again));
        }
    }
}
