//! Backtest metrics and the `METRICS` registry (Spec 10, section 5).
//!
//! Return metrics use **daily** equity: the last equity of each trading date in the profile time
//! zone. A bar belongs to the date of its last instant (`datetime - 1ns`), so a daily bar stamped
//! at midnight UTC counts for the day it covers. The first daily return is measured against the
//! initial cash, and the running peak starts at the initial cash.
//!
//! A metric that cannot be computed is `None`, never `0` and never infinite.

use chrono::{DateTime, Datelike, NaiveDate, Utc};
use chrono_tz::Tz;
use serde_json::{Map, Value};

use crate::types::DateTimeNs;

/// Fewer daily returns than this make the ratio metrics `None`.
pub const MIN_RETURNS: usize = 20;
/// Calendar days per year used to annualize.
pub const DAYS_PER_YEAR: f64 = 365.25;
/// A standard deviation at or below this counts as zero.
const ZERO_STD: f64 = 1e-14;

const NANOS: i64 = 1_000_000_000;

/// Equity and exposure of one bar, the metrics' view of an equity row.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct BarStat {
    /// Bar time (UTC ns).
    pub datetime: DateTimeNs,
    /// Account equity after the close.
    pub equity: f64,
    /// Gross exposure as a fraction of equity.
    pub gross_exposure: f64,
    /// Net exposure as a fraction of equity.
    pub net_exposure: f64,
}

/// The metrics' view of one fill.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct TradeStat {
    /// `qty * price`.
    pub value: f64,
    /// Realized PnL net of fee; `None` for an opening fill.
    pub pnl: Option<f64>,
}

/// One trading date and the last equity seen on it.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct DailyPoint {
    /// Days since 0001-01-01 of the date in the profile time zone.
    pub day: i64,
    /// Equity after the last bar of the date.
    pub equity: f64,
}

/// Everything the metric functions read. Built once by [`MetricsInput::new`].
#[derive(Debug, Clone, PartialEq)]
pub struct MetricsInput {
    /// Starting cash.
    pub initial_cash: f64,
    /// Annual risk-free rate.
    pub risk_free_rate: f64,
    /// Trading days per year of the profile.
    pub trading_days_per_year: f64,
    /// Daily equity points.
    pub daily: Vec<DailyPoint>,
    /// Daily simple returns.
    pub returns: Vec<f64>,
    /// Calendar days from the first to the last date, inclusive.
    pub calendar_days: f64,
    /// Equity after the last bar.
    pub equity_end: f64,
    /// Mean equity over bars.
    pub mean_equity: f64,
    /// Mean gross exposure over bars.
    pub mean_gross: f64,
    /// Mean net exposure over bars.
    pub mean_net: f64,
    /// Fills.
    pub trades: Vec<TradeStat>,
    /// Sum of fees.
    pub fees_paid: f64,
}

/// Days since 0001-01-01 of the bar's last instant in `tz` (UTC when `tz` is unknown).
pub(crate) fn local_day(end: DateTimeNs, tz: Option<Tz>) -> i64 {
    let last = end.saturating_sub(1);
    let secs = last.div_euclid(NANOS);
    let nanos = u32::try_from(last.rem_euclid(NANOS)).unwrap_or(0);
    let Some(utc) = DateTime::<Utc>::from_timestamp(secs, nanos) else {
        return secs.div_euclid(86_400);
    };
    let date = match tz {
        Some(tz) => utc.with_timezone(&tz).date_naive(),
        None => utc.date_naive(),
    };
    i64::from(date.num_days_from_ce())
}

/// The last equity of each trading date in `timezone` (UTC when unknown), in bar order.
fn daily_points(timezone: &str, bars: impl Iterator<Item = (DateTimeNs, f64)>) -> Vec<DailyPoint> {
    let tz = timezone.parse::<Tz>().ok();
    let mut daily: Vec<DailyPoint> = Vec::new();
    for (datetime, equity) in bars {
        let day = local_day(datetime, tz);
        match daily.last_mut() {
            Some(last) if last.day == day => last.equity = equity,
            _ => daily.push(DailyPoint { day, equity }),
        }
    }
    daily
}

/// The simple return of each daily point; the first against `initial_cash`, and `0` after an
/// equity at or below zero.
fn simple_returns(initial_cash: f64, daily: &[DailyPoint]) -> Vec<f64> {
    let mut returns = Vec::with_capacity(daily.len());
    let mut previous = initial_cash;
    for point in daily {
        returns.push(if previous > 0.0 {
            point.equity / previous - 1.0
        } else {
            0.0
        });
        previous = point.equity;
    }
    returns
}

/// One trading date of a run: the date in the profile time zone, its last equity and the simple
/// return the metrics use for it.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct DailyReturn {
    /// The date in the profile time zone.
    pub date: NaiveDate,
    /// Equity after the last bar of the date.
    pub equity: f64,
    /// Simple return of the date: against the previous date's equity, the first against the
    /// initial cash.
    pub ret: f64,
}

/// The daily series the return metrics read, from `(bar time, equity)` rows in time order: the
/// same day bucketing and returns as [`MetricsInput::new`]. A day that has no calendar date is
/// left out.
pub fn daily_returns(
    initial_cash: f64,
    timezone: &str,
    bars: &[(DateTimeNs, f64)],
) -> Vec<DailyReturn> {
    let daily = daily_points(timezone, bars.iter().copied());
    let returns = simple_returns(initial_cash, &daily);
    daily
        .iter()
        .zip(returns)
        .filter_map(|(point, ret)| {
            let day = i32::try_from(point.day).ok()?;
            Some(DailyReturn {
                date: NaiveDate::from_num_days_from_ce_opt(day)?,
                equity: point.equity,
                ret,
            })
        })
        .collect()
}

fn mean(values: &[f64]) -> Option<f64> {
    if values.is_empty() {
        return None;
    }
    Some(values.iter().sum::<f64>() / values.len() as f64)
}

/// Sample standard deviation (`ddof = 1`).
fn std_dev(values: &[f64]) -> Option<f64> {
    if values.len() < 2 {
        return None;
    }
    let m = mean(values)?;
    let ss: f64 = values.iter().map(|x| (x - m) * (x - m)).sum();
    Some((ss / (values.len() - 1) as f64).sqrt())
}

/// Percentile with linear interpolation between order statistics.
fn percentile(values: &[f64], q: f64) -> Option<f64> {
    if values.is_empty() {
        return None;
    }
    let mut sorted = values.to_vec();
    sorted.sort_by(f64::total_cmp);
    let rank = q * (sorted.len() - 1) as f64;
    let lo = rank.floor();
    let frac = rank - lo;
    let i = lo as usize;
    let a = sorted.get(i).copied()?;
    let b = sorted.get(i + 1).copied().unwrap_or(a);
    Some(a + (b - a) * frac)
}

impl MetricsInput {
    /// Builds the daily series and the per-bar means. `timezone` is the profile time zone name.
    pub fn new(
        initial_cash: f64,
        risk_free_rate: f64,
        trading_days_per_year: u32,
        timezone: &str,
        bars: &[BarStat],
        trades: &[TradeStat],
        fees_paid: f64,
    ) -> MetricsInput {
        let daily = daily_points(timezone, bars.iter().map(|b| (b.datetime, b.equity)));
        let returns = simple_returns(initial_cash, &daily);
        let calendar_days = match (daily.first(), daily.last()) {
            (Some(a), Some(b)) => (b.day - a.day + 1) as f64,
            _ => 0.0,
        };
        let column = |f: fn(&BarStat) -> f64| {
            let values: Vec<f64> = bars.iter().map(f).collect();
            mean(&values).unwrap_or(0.0)
        };
        MetricsInput {
            initial_cash,
            risk_free_rate,
            trading_days_per_year: f64::from(trading_days_per_year),
            returns,
            calendar_days,
            equity_end: bars.last().map_or(initial_cash, |b| b.equity),
            mean_equity: column(|b| b.equity),
            mean_gross: column(|b| b.gross_exposure),
            mean_net: column(|b| b.net_exposure),
            daily,
            trades: trades.to_vec(),
            fees_paid,
        }
    }

    /// True when there are too few daily returns for the ratio metrics.
    pub fn too_short(&self) -> bool {
        self.returns.len() < MIN_RETURNS
    }

    fn excess(&self) -> Vec<f64> {
        let rf_daily = self.risk_free_rate / self.trading_days_per_year;
        self.returns.iter().map(|r| r - rf_daily).collect()
    }

    fn drawdowns(&self) -> Vec<f64> {
        let mut peak = self.initial_cash;
        let mut out = Vec::with_capacity(self.daily.len());
        for point in &self.daily {
            peak = peak.max(point.equity);
            out.push(if peak > 0.0 {
                point.equity / peak - 1.0
            } else {
                0.0
            });
        }
        out
    }
}

fn total_return(m: &MetricsInput) -> Option<f64> {
    (m.initial_cash > 0.0).then(|| m.equity_end / m.initial_cash - 1.0)
}

fn cagr(m: &MetricsInput) -> Option<f64> {
    if m.calendar_days < 1.0 || m.initial_cash <= 0.0 {
        return None;
    }
    let ratio = m.equity_end / m.initial_cash;
    if ratio <= 0.0 {
        return Some(-1.0);
    }
    Some(libm::pow(ratio, DAYS_PER_YEAR / m.calendar_days) - 1.0)
}

fn annual_volatility(m: &MetricsInput) -> Option<f64> {
    std_dev(&m.returns).map(|s| s * m.trading_days_per_year.sqrt())
}

fn sharpe_ratio(m: &MetricsInput) -> Option<f64> {
    if m.too_short() {
        return None;
    }
    let excess = m.excess();
    let std = std_dev(&m.returns)?;
    if std <= ZERO_STD {
        return None;
    }
    Some(mean(&excess)? / std * m.trading_days_per_year.sqrt())
}

fn sortino_ratio(m: &MetricsInput) -> Option<f64> {
    if m.too_short() {
        return None;
    }
    let excess = m.excess();
    let down: Vec<f64> = excess.iter().map(|x| x.min(0.0) * x.min(0.0)).collect();
    let deviation = mean(&down)?.sqrt();
    if deviation <= ZERO_STD {
        return None;
    }
    Some(mean(&excess)? / deviation * m.trading_days_per_year.sqrt())
}

fn max_drawdown(m: &MetricsInput) -> Option<f64> {
    m.drawdowns().into_iter().reduce(f64::min)
}

fn max_drawdown_days(m: &MetricsInput) -> Option<f64> {
    let first = m.daily.first()?;
    let last = m.daily.last()?;
    let mut peak = m.initial_cash;
    let mut peak_day = first.day - 1;
    let mut underwater = false;
    let mut longest = 0_i64;
    for point in &m.daily {
        if point.equity >= peak {
            if underwater {
                longest = longest.max(point.day - peak_day);
            }
            peak = point.equity;
            peak_day = point.day;
            underwater = false;
        } else {
            underwater = true;
        }
    }
    if underwater {
        longest = longest.max(last.day - peak_day);
    }
    Some(longest as f64)
}

fn calmar_ratio(m: &MetricsInput) -> Option<f64> {
    if m.too_short() {
        return None;
    }
    let drawdown = max_drawdown(m)?;
    if drawdown == 0.0 {
        return None;
    }
    Some(cagr(m)? / drawdown.abs())
}

fn var_95(m: &MetricsInput) -> Option<f64> {
    percentile(&m.returns, 0.05)
}

fn trades(m: &MetricsInput) -> Option<f64> {
    Some(m.trades.len() as f64)
}

fn pnls(m: &MetricsInput) -> Vec<f64> {
    m.trades.iter().filter_map(|t| t.pnl).collect()
}

fn round_trips(m: &MetricsInput) -> Option<f64> {
    Some(pnls(m).len() as f64)
}

fn win_rate(m: &MetricsInput) -> Option<f64> {
    let all = pnls(m);
    if all.is_empty() {
        return None;
    }
    let wins = all.iter().filter(|p| **p > 0.0).count();
    Some(wins as f64 / all.len() as f64)
}

fn split_pnl(m: &MetricsInput) -> (Vec<f64>, Vec<f64>) {
    let all = pnls(m);
    let wins = all.iter().copied().filter(|p| *p > 0.0).collect();
    let losses = all.iter().copied().filter(|p| *p < 0.0).collect();
    (wins, losses)
}

fn profit_factor(m: &MetricsInput) -> Option<f64> {
    let (wins, losses) = split_pnl(m);
    let lost: f64 = losses.iter().sum::<f64>().abs();
    if lost == 0.0 {
        return None;
    }
    Some(wins.iter().sum::<f64>() / lost)
}

fn avg_win_loss_ratio(m: &MetricsInput) -> Option<f64> {
    let (wins, losses) = split_pnl(m);
    let avg_loss = mean(&losses)?.abs();
    if avg_loss == 0.0 {
        return None;
    }
    Some(mean(&wins)? / avg_loss)
}

fn turnover(m: &MetricsInput) -> Option<f64> {
    if m.mean_equity <= 0.0 || m.calendar_days < 1.0 {
        return None;
    }
    let traded: f64 = m.trades.iter().map(|t| t.value.abs()).sum();
    Some(traded / (2.0 * m.mean_equity) * (DAYS_PER_YEAR / m.calendar_days))
}

fn avg_gross_exposure(m: &MetricsInput) -> Option<f64> {
    (!m.daily.is_empty()).then_some(m.mean_gross)
}

fn avg_net_exposure(m: &MetricsInput) -> Option<f64> {
    (!m.daily.is_empty()).then_some(m.mean_net)
}

fn fees_paid(m: &MetricsInput) -> Option<f64> {
    Some(m.fees_paid)
}

fn fee_rate(m: &MetricsInput) -> Option<f64> {
    (m.initial_cash > 0.0).then(|| m.fees_paid / m.initial_cash)
}

/// One registered metric: key, one-line description, the function that computes it and the
/// direction an objective ranks it in (Spec 12 section 4).
pub struct MetricDef {
    /// Key in the result dictionary.
    pub name: &'static str,
    /// One-line description (`vth metrics list`).
    pub description: &'static str,
    /// Computes the metric; `None` when it cannot be computed.
    pub compute: fn(&MetricsInput) -> Option<f64>,
    /// True when a smaller value is better (volatility, drawdown days, turnover, fees);
    /// false when a larger one is.
    pub lower_is_better: bool,
}

macro_rules! metric {
    ($name:literal, $f:ident, $desc:literal) => {
        MetricDef {
            name: $name,
            description: $desc,
            compute: $f,
            lower_is_better: false,
        }
    };
    ($name:literal, $f:ident, $desc:literal, lower) => {
        MetricDef {
            name: $name,
            description: $desc,
            compute: $f,
            lower_is_better: true,
        }
    };
}

/// All metrics in output order. Add a metric by adding one line here.
pub static METRICS: [MetricDef; 19] = [
    metric!(
        "total_return",
        total_return,
        "Final equity divided by initial cash, minus 1"
    ),
    metric!(
        "cagr",
        cagr,
        "Compound annual growth rate over the calendar days of the run"
    ),
    metric!(
        "annual_volatility",
        annual_volatility,
        "Standard deviation of daily returns times sqrt(trading days per year)",
        lower
    ),
    metric!(
        "sharpe_ratio",
        sharpe_ratio,
        "Mean daily excess return over its standard deviation, annualized"
    ),
    metric!(
        "sortino_ratio",
        sortino_ratio,
        "Mean daily excess return over downside deviation, annualized"
    ),
    metric!(
        "max_drawdown",
        max_drawdown,
        "Worst equity decline from a running peak, as a negative fraction"
    ),
    metric!(
        "max_drawdown_days",
        max_drawdown_days,
        "Longest calendar-day stretch from a peak to its recovery",
        lower
    ),
    metric!(
        "calmar_ratio",
        calmar_ratio,
        "CAGR divided by the absolute maximum drawdown"
    ),
    metric!("var_95", var_95, "5th percentile of daily returns"),
    metric!("trades", trades, "Number of fills"),
    metric!(
        "round_trips",
        round_trips,
        "Number of fills that closed or reduced a position"
    ),
    metric!(
        "win_rate",
        win_rate,
        "Share of round trips with positive PnL net of fees"
    ),
    metric!(
        "profit_factor",
        profit_factor,
        "Sum of winning PnL over the absolute sum of losing PnL"
    ),
    metric!(
        "avg_win_loss_ratio",
        avg_win_loss_ratio,
        "Mean winning PnL over the absolute mean losing PnL"
    ),
    metric!(
        "turnover",
        turnover,
        "Traded value over twice the mean equity, annualized",
        lower
    ),
    metric!(
        "avg_gross_exposure",
        avg_gross_exposure,
        "Mean gross exposure as a fraction of equity"
    ),
    metric!(
        "avg_net_exposure",
        avg_net_exposure,
        "Mean net exposure as a fraction of equity"
    ),
    metric!(
        "fees_paid",
        fees_paid,
        "Total fees in account currency",
        lower
    ),
    metric!(
        "fee_rate",
        fee_rate,
        "Fees paid divided by initial cash",
        lower
    ),
];

/// Computed metrics in registry order.
#[derive(Debug, Clone, PartialEq)]
pub struct Metrics {
    items: Vec<(&'static str, Option<f64>)>,
}

impl Metrics {
    /// Runs every registered metric on `input`.
    pub fn compute(input: &MetricsInput) -> Metrics {
        Metrics {
            items: METRICS
                .iter()
                .map(|def| {
                    let value = (def.compute)(input).filter(|v| v.is_finite());
                    (def.name, value)
                })
                .collect(),
        }
    }

    /// The value of `key`; `None` when unknown or not computable.
    pub fn get(&self, key: &str) -> Option<f64> {
        self.items
            .iter()
            .find(|(k, _)| *k == key)
            .and_then(|(_, v)| *v)
    }

    /// `(key, value)` pairs in registry order.
    pub fn iter(&self) -> impl Iterator<Item = (&'static str, Option<f64>)> + '_ {
        self.items.iter().copied()
    }

    /// JSON object; a metric that cannot be computed is `null`.
    pub fn to_dict(&self) -> Value {
        let mut map = Map::new();
        for (key, value) in &self.items {
            let json = value
                .and_then(serde_json::Number::from_f64)
                .map_or(Value::Null, Value::Number);
            map.insert((*key).to_owned(), json);
        }
        Value::Object(map)
    }
}

#[cfg(test)]
mod tests {
    use super::METRICS;

    #[test]
    fn volatility_drawdown_days_turnover_and_fees_rank_lowest_first() {
        let lower: Vec<&str> = METRICS
            .iter()
            .filter(|m| m.lower_is_better)
            .map(|m| m.name)
            .collect();
        assert_eq!(
            lower,
            [
                "annual_volatility",
                "max_drawdown_days",
                "turnover",
                "fees_paid",
                "fee_rate"
            ]
        );
    }
}
