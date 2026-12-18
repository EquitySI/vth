//! Metrics on hand-computed fixtures, including the `None` cases (Spec 10, sections 5 and 10).
#![allow(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::panic,
    clippy::indexing_slicing,
    reason = "tests may use them"
)]

use chrono::NaiveDate;
use serde_json::Value;
use vt_core::metrics::{daily_returns, BarStat, Metrics, MetricsInput, TradeStat, METRICS};

const NANOS: i64 = 1_000_000_000;
const DAY: i64 = 86_400 * NANOS;

fn metric(m: &MetricsInput, name: &str) -> Option<f64> {
    let def = METRICS.iter().find(|d| d.name == name).unwrap();
    (def.compute)(m)
}

fn bars_from_equity(equity: &[f64]) -> Vec<BarStat> {
    equity
        .iter()
        .enumerate()
        .map(|(i, e)| BarStat {
            datetime: (i as i64 + 1) * DAY,
            equity: *e,
            gross_exposure: 0.5,
            net_exposure: 0.25,
        })
        .collect()
}

fn input(initial: f64, equity: &[f64], trades: &[TradeStat], fees: f64) -> MetricsInput {
    MetricsInput::new(
        initial,
        0.0,
        365,
        "UTC",
        &bars_from_equity(equity),
        trades,
        fees,
    )
}

fn equity_from_returns(initial: f64, returns: &[f64]) -> Vec<f64> {
    let mut out = Vec::new();
    let mut e = initial;
    for r in returns {
        e *= 1.0 + r;
        out.push(e);
    }
    out
}

fn close(a: Option<f64>, b: f64) -> bool {
    a.is_some_and(|a| (a - b).abs() < 1e-9)
}

#[test]
fn total_return_and_drawdown_on_a_small_curve() {
    let m = input(
        10_000.0,
        &[10_000.0, 12_000.0, 9_000.0, 9_500.0, 12_500.0],
        &[],
        0.0,
    );
    assert!(close(metric(&m, "total_return"), 0.25));
    assert!(close(metric(&m, "max_drawdown"), 9_000.0 / 12_000.0 - 1.0));
    // peak on day 2, recovered on day 5: three calendar days
    assert_eq!(metric(&m, "max_drawdown_days"), Some(3.0));
}

#[test]
fn an_unrecovered_drawdown_runs_to_the_end() {
    let m = input(1_000.0, &[1_100.0, 1_000.0, 900.0, 950.0], &[], 0.0);
    assert_eq!(metric(&m, "max_drawdown_days"), Some(3.0));
}

#[test]
fn a_loss_on_the_first_day_counts_against_the_initial_cash() {
    let m = input(1_000.0, &[900.0, 950.0], &[], 0.0);
    assert!(close(metric(&m, "max_drawdown"), -0.1));
    assert!(close(metric(&m, "total_return"), -0.05));
}

#[test]
fn drawdown_is_never_positive() {
    let m = input(1_000.0, &[1_100.0, 1_200.0, 1_300.0], &[], 0.0);
    assert_eq!(metric(&m, "max_drawdown"), Some(0.0));
    assert_eq!(metric(&m, "calmar_ratio"), None);
}

#[test]
fn cagr_uses_calendar_days() {
    // 100 days from 1,000 to 1,100: 1.1 ** (365.25 / 100) - 1
    let curve: Vec<f64> = (0..100).map(|i| 1_000.0 + f64::from(i)).collect();
    let mut last = curve.clone();
    last[99] = 1_100.0;
    let m = input(1_000.0, &last, &[], 0.0);
    assert_eq!(m.calendar_days, 100.0);
    assert!(close(metric(&m, "cagr"), libm::pow(1.1, 3.6525) - 1.0));
}

#[test]
fn sharpe_matches_the_closed_form() {
    // returns alternate +2% and 0: mean 1%, sample std 1% * sqrt(20/19)
    let returns: Vec<f64> = (0..20)
        .map(|i| if i % 2 == 0 { 0.02 } else { 0.0 })
        .collect();
    let m = input(1_000.0, &equity_from_returns(1_000.0, &returns), &[], 0.0);
    let expected = (19.0_f64 / 20.0).sqrt() * 365.0_f64.sqrt();
    assert!(close(metric(&m, "sharpe_ratio"), expected));
    assert!(close(
        metric(&m, "annual_volatility"),
        0.01 * (20.0_f64 / 19.0).sqrt() * 365.0_f64.sqrt()
    ));
}

#[test]
fn sortino_matches_the_closed_form() {
    // +2% and -1% alternate: mean 0.5%, downside deviation sqrt(0.5 * 1e-4)
    let returns: Vec<f64> = (0..20)
        .map(|i| if i % 2 == 0 { 0.02 } else { -0.01 })
        .collect();
    let m = input(1_000.0, &equity_from_returns(1_000.0, &returns), &[], 0.0);
    let expected = 0.005 / (0.5_f64 * 1e-4).sqrt() * 365.0_f64.sqrt();
    assert!(close(metric(&m, "sortino_ratio"), expected));
}

#[test]
fn the_risk_free_rate_lowers_the_ratios() {
    let returns: Vec<f64> = (0..20)
        .map(|i| if i % 2 == 0 { 0.02 } else { 0.0 })
        .collect();
    let equity = equity_from_returns(1_000.0, &returns);
    let plain = input(1_000.0, &equity, &[], 0.0);
    let mut with_rf = plain.clone();
    with_rf.risk_free_rate = 3.65;
    // rf per day = 0.01 = the mean return: excess mean is 0
    assert!(close(metric(&with_rf, "sharpe_ratio"), 0.0));
    assert!(metric(&plain, "sharpe_ratio") > metric(&with_rf, "sharpe_ratio"));
}

#[test]
fn too_few_returns_make_the_ratios_null() {
    let m = input(1_000.0, &[1_010.0, 1_020.0, 1_005.0], &[], 0.0);
    assert!(m.too_short());
    assert_eq!(metric(&m, "sharpe_ratio"), None);
    assert_eq!(metric(&m, "sortino_ratio"), None);
    assert_eq!(metric(&m, "calmar_ratio"), None);
    assert!(metric(&m, "annual_volatility").is_some());
}

#[test]
fn zero_volatility_makes_sharpe_null_not_infinite() {
    let m = input(1_000.0, &vec![1_000.0; 30], &[], 0.0);
    assert_eq!(metric(&m, "sharpe_ratio"), None);
    assert_eq!(metric(&m, "sortino_ratio"), None);
    assert_eq!(metric(&m, "max_drawdown"), Some(0.0));
    assert_eq!(metric(&m, "calmar_ratio"), None);
}

#[test]
fn var_95_interpolates_between_order_statistics() {
    // 21 returns -0.10 ..= 0.10 in steps of 0.01: rank 0.05 * 20 = 1 -> -0.09
    let returns: Vec<f64> = (0..21).map(|i| -0.10 + 0.01 * f64::from(i)).collect();
    let mut m = input(1_000.0, &[1_000.0; 21], &[], 0.0);
    m.returns = returns;
    assert!(close(metric(&m, "var_95"), -0.09));
}

#[test]
fn trade_metrics_on_a_hand_fixture() {
    let t = |value: f64, pnl: Option<f64>| TradeStat { value, pnl };
    let trades = [
        t(1_000.0, None),
        t(1_100.0, Some(100.0)),
        t(1_000.0, None),
        t(900.0, Some(-50.0)),
        t(800.0, Some(-30.0)),
        t(1_200.0, Some(50.0)),
    ];
    let m = input(10_000.0, &[10_000.0, 10_070.0], &trades, 7.0);
    assert_eq!(trades_count(&m), 6.0);
    assert_eq!(metric(&m, "round_trips"), Some(4.0));
    assert_eq!(metric(&m, "win_rate"), Some(0.5));
    // wins 150, losses 80
    assert!(close(metric(&m, "profit_factor"), 150.0 / 80.0));
    // mean win 75, mean loss 40
    assert!(close(metric(&m, "avg_win_loss_ratio"), 75.0 / 40.0));
    assert!(close(metric(&m, "fee_rate"), 0.0007));
    assert_eq!(metric(&m, "fees_paid"), Some(7.0));
}

fn trades_count(m: &MetricsInput) -> f64 {
    metric(m, "trades").unwrap_or(f64::NAN)
}

#[test]
fn trade_ratios_are_null_without_losses_or_wins() {
    let wins_only = [TradeStat {
        value: 10.0,
        pnl: Some(5.0),
    }];
    let m = input(1_000.0, &[1_000.0, 1_005.0], &wins_only, 0.0);
    assert_eq!(metric(&m, "profit_factor"), None);
    assert_eq!(metric(&m, "avg_win_loss_ratio"), None);
    assert_eq!(metric(&m, "win_rate"), Some(1.0));
    let none = input(1_000.0, &[1_000.0, 1_005.0], &[], 0.0);
    assert_eq!(metric(&none, "win_rate"), None);
    assert_eq!(metric(&none, "round_trips"), Some(0.0));
}

#[test]
fn turnover_is_annualized() {
    let trades = [
        TradeStat {
            value: 2_000.0,
            pnl: None,
        },
        TradeStat {
            value: 2_000.0,
            pnl: Some(1.0),
        },
    ];
    let m = input(1_000.0, &vec![1_000.0; 73], &trades, 0.0);
    // 4000 / (2 * 1000) * 365.25 / 73
    assert!(close(metric(&m, "turnover"), 2.0 * 365.25 / 73.0));
}

#[test]
fn intraday_bars_collapse_to_the_last_equity_of_each_local_date() {
    // 1h bars: ends at 01:00 .. 48:00 UTC. The bar ending 24:00 belongs to day 1.
    let hour = 3_600 * NANOS;
    let bars: Vec<BarStat> = (1..=48)
        .map(|h| BarStat {
            datetime: i64::from(h) * hour,
            equity: 1_000.0 + f64::from(h),
            gross_exposure: 0.0,
            net_exposure: 0.0,
        })
        .collect();
    let m = MetricsInput::new(1_000.0, 0.0, 365, "UTC", &bars, &[], 0.0);
    assert_eq!(m.daily.len(), 2);
    assert_eq!(m.daily[0].equity, 1_024.0);
    assert_eq!(m.daily[1].equity, 1_048.0);
    assert_eq!(m.calendar_days, 2.0);
}

#[test]
fn the_profile_time_zone_decides_the_date() {
    // 2026-03-02T20:00Z is already 2026-03-03 in Asia/Ho_Chi_Minh (UTC+7).
    let at = |h: i64| (1_772_409_600 + h * 3_600) * NANOS; // 2026-03-02T00:00Z + h
    let bars = [
        BarStat {
            datetime: at(15),
            equity: 1.0,
            gross_exposure: 0.0,
            net_exposure: 0.0,
        },
        BarStat {
            datetime: at(20),
            equity: 2.0,
            gross_exposure: 0.0,
            net_exposure: 0.0,
        },
    ];
    let utc = MetricsInput::new(1.0, 0.0, 365, "UTC", &bars, &[], 0.0);
    let hcm = MetricsInput::new(1.0, 0.0, 365, "Asia/Ho_Chi_Minh", &bars, &[], 0.0);
    assert_eq!(utc.daily.len(), 1);
    assert_eq!(hcm.daily.len(), 2);
}

#[test]
fn the_registry_lists_every_key_once_with_a_description() {
    let mut names: Vec<&str> = METRICS.iter().map(|m| m.name).collect();
    assert!(METRICS.iter().all(|m| !m.description.is_empty()));
    names.sort_unstable();
    names.dedup();
    assert_eq!(names.len(), METRICS.len());
}

#[test]
fn computed_metrics_serialize_with_null_for_missing() {
    let m = Metrics::compute(&input(1_000.0, &[1_000.0, 1_010.0], &[], 0.0));
    let json = m.to_dict();
    assert_eq!(json["sharpe_ratio"], Value::Null);
    assert!(json["total_return"].is_number());
    assert_eq!(m.get("trades"), Some(0.0));
    assert_eq!(m.get("nope"), None);
    assert_eq!(m.iter().count(), METRICS.len());
}

#[test]
fn daily_returns_are_the_series_the_metrics_read() {
    let equity = [1_010.0, 1_000.0, 1_030.0, 1_030.0];
    let m = input(1_000.0, &equity, &[], 0.0);
    let rows: Vec<(i64, f64)> = bars_from_equity(&equity)
        .iter()
        .map(|b| (b.datetime, b.equity))
        .collect();
    let daily = daily_returns(1_000.0, "UTC", &rows);
    let returns: Vec<f64> = daily.iter().map(|d| d.ret).collect();
    assert_eq!(returns, m.returns);
    assert!((daily[0].ret - 0.01).abs() < 1e-12);
    assert_eq!(daily[3].ret, 0.0);
    assert_eq!(daily[2].equity, 1_030.0);
    // The first bar ends at 1970-01-02T00:00Z: its last instant is on 1970-01-01.
    assert_eq!(daily[0].date, NaiveDate::from_ymd_opt(1970, 1, 1).unwrap());
    assert_eq!(daily[3].date, NaiveDate::from_ymd_opt(1970, 1, 4).unwrap());
}

#[test]
fn daily_returns_bucket_by_the_profile_time_zone() {
    // 2026-03-02T15:00Z and 20:00Z: one UTC date, two dates in Asia/Ho_Chi_Minh (UTC+7).
    let at = |h: i64| (1_772_409_600 + h * 3_600) * NANOS;
    let rows = [(at(15), 110.0), (at(20), 121.0)];
    let utc = daily_returns(100.0, "UTC", &rows);
    assert_eq!(utc.len(), 1);
    assert!((utc[0].ret - 0.21).abs() < 1e-12);
    let hcm = daily_returns(100.0, "Asia/Ho_Chi_Minh", &rows);
    assert_eq!(hcm.len(), 2);
    assert_eq!(hcm[0].date, NaiveDate::from_ymd_opt(2026, 3, 2).unwrap());
    assert_eq!(hcm[1].date, NaiveDate::from_ymd_opt(2026, 3, 3).unwrap());
    assert!((hcm[1].ret - 0.1).abs() < 1e-12);
    // An unknown zone reads as UTC, as the metrics do.
    assert_eq!(daily_returns(100.0, "Nowhere/City", &rows), utc);
}

#[test]
fn daily_returns_of_no_bars_are_empty_and_a_zero_equity_gives_a_zero_return() {
    assert!(daily_returns(100.0, "UTC", &[]).is_empty());
    let rows = [(DAY, 0.0), (2 * DAY, 50.0)];
    let daily = daily_returns(100.0, "UTC", &rows);
    assert_eq!(daily[0].ret, -1.0);
    assert_eq!(daily[1].ret, 0.0);
}
