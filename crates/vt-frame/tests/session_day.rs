//! `ta.session_start` and the session VWAP follow the trading day of the panel's profile.
//!
//! The golden file `tests/golden/session_day/hourly_plus7.csv` holds hourly 24/7 bars of two
//! symbols (B starts five bars late) from 2024-01-01T10:00:00Z, and the values the session rule
//! gives them: a bar starts a session when it is the first bar of its symbol or the day of its
//! end, moved by the day offset, differs from that of the bar before; the anchored VWAP is the
//! volume-weighted typical price `(high + low + close) / 3` since the last session start. The
//! columns `session_start` and `anchored_vwap` are for a profile in Asia/Ho_Chi_Minh (+7 h, so
//! the sessions start at the bars ending 17:00 UTC); `session_start_utc` and
//! `anchored_vwap_utc` are for a panel with no profile (the UTC day).

// reason: this file is test code; panicking on a broken fixture is the intended failure mode.
#![allow(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::indexing_slicing,
    clippy::panic
)]

use std::fs;
use std::path::PathBuf;

use polars::prelude::{Column, DataFrame as PlFrame, NamedFrom, Series as PlSeries};
use vt_core::panel::{datetime_series, day_offset_ns};
use vt_core::profile::{MarketProfile, ProfileKind};
use vt_frame::ta::dispatch;
use vt_frame::{DataFrame, Series};

const HOUR: i64 = 3_600_000_000_000;
const RTOL: f64 = 1e-12;

/// The golden rows: the header and the cells of every row, split on commas.
struct Golden {
    header: Vec<String>,
    rows: Vec<Vec<String>>,
}

impl Golden {
    fn read() -> Golden {
        let path = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .join("../../tests/golden/session_day/hourly_plus7.csv");
        let text = fs::read_to_string(&path)
            .unwrap_or_else(|e| panic!("cannot read {}: {e}", path.display()));
        let mut lines = text
            .lines()
            .map(|l| l.split(',').map(str::to_owned).collect::<Vec<_>>());
        let header = lines.next().unwrap();
        let rows: Vec<Vec<String>> = lines.collect();
        assert!(rows.iter().all(|r| r.len() == header.len()));
        Golden { header, rows }
    }

    fn cells(&self, name: &str) -> Vec<&str> {
        let at = self.header.iter().position(|h| h == name).unwrap();
        self.rows.iter().map(|r| r[at].as_str()).collect()
    }

    fn floats(&self, name: &str) -> Vec<f64> {
        self.cells(name)
            .iter()
            .map(|c| c.parse().unwrap())
            .collect()
    }

    fn flags(&self, name: &str) -> Vec<Option<bool>> {
        self.cells(name).iter().map(|c| Some(*c == "1")).collect()
    }

    /// The panel of the golden bars; the open is the close.
    fn panel(&self) -> DataFrame {
        let times: Vec<i64> = self
            .cells("datetime")
            .iter()
            .map(|c| c.parse().unwrap())
            .collect();
        let columns: Vec<Column> = vec![
            datetime_series("datetime", times).unwrap().into(),
            PlSeries::new("symbol".into(), self.cells("symbol")).into(),
            PlSeries::new("open".into(), self.floats("close")).into(),
            PlSeries::new("high".into(), self.floats("high")).into(),
            PlSeries::new("low".into(), self.floats("low")).into(),
            PlSeries::new("close".into(), self.floats("close")).into(),
            PlSeries::new("volume".into(), self.floats("volume")).into(),
        ];
        DataFrame::new(PlFrame::new(self.rows.len(), columns).unwrap(), Some("60m")).unwrap()
    }
}

/// A 24/7 profile in `timezone`.
fn profile(timezone: &str) -> MarketProfile {
    MarketProfile {
        market_id: "all_day".to_owned(),
        description: String::new(),
        currency: "USD".to_owned(),
        timezone: timezone.to_owned(),
        trading_sessions: vec!["00:00-24:00".to_owned()],
        weekmask: "1111111".to_owned(),
        holidays: Vec::new(),
        trading_days_per_year: 365,
        allow_short: true,
        max_leverage: 1.0,
        lot_size: 1.0,
        min_qty: 1.0,
        min_notional: 0.0,
        tick_size: None,
        taker_fee_bps: 0.0,
        maker_fee_bps: 0.0,
        kind: ProfileKind::default(),
        settlement_days: None,
        sell_tax_bps: None,
        contract_multiplier: None,
        initial_margin_pct: None,
        maintenance_margin_pct: None,
        fee_per_contract: None,
        at_expiry: None,
    }
}

/// `session_start` and the session VWAP of `df`, run as an alpha runs them.
fn session(df: &DataFrame) -> (Vec<Option<bool>>, Vec<Option<f64>>) {
    let column = |name: &str| df.column(name).unwrap();
    let close = column("close");
    let start = dispatch::call("session_start", &[&close], Vec::new()).unwrap();
    let [start] = <[Series; 1]>::try_from(start).unwrap();
    let inputs = [
        column("high"),
        column("low"),
        close,
        column("volume"),
        start.clone(),
    ];
    let refs: Vec<&Series> = inputs.iter().collect();
    let vwap = dispatch::call("ts_anchored_vwap", &refs, Vec::new()).unwrap();
    (start.bool_values().unwrap(), vwap[0].f64_values().unwrap())
}

fn assert_close(actual: &[Option<f64>], expected: &[f64], what: &str) {
    assert_eq!(actual.len(), expected.len(), "{what}");
    for (row, (a, e)) in actual.iter().zip(expected).enumerate() {
        let a = a.unwrap_or_else(|| panic!("{what}: row {row} is null"));
        assert!(
            (a - e).abs() <= RTOL * e.abs(),
            "{what}: row {row} is {a}, want {e}"
        );
    }
}

#[test]
fn the_session_starts_at_the_profile_midnight() {
    let golden = Golden::read();
    let offset = day_offset_ns(&profile("Asia/Ho_Chi_Minh")).unwrap();
    assert_eq!(offset, 7 * HOUR);
    let df = golden.panel().with_day_offset(offset).unwrap();
    let (start, vwap) = session(&df);
    assert_eq!(start, golden.flags("session_start"));
    assert_close(&vwap, &golden.floats("anchored_vwap"), "anchored_vwap");
}

#[test]
fn with_no_profile_the_session_is_the_utc_day() {
    let golden = Golden::read();
    let df = golden.panel();
    assert_eq!(df.day_offset_ns(), 0);
    let (start, vwap) = session(&df);
    assert_eq!(start, golden.flags("session_start_utc"));
    assert_close(
        &vwap,
        &golden.floats("anchored_vwap_utc"),
        "anchored_vwap_utc",
    );
    let utc = df
        .with_day_offset(day_offset_ns(&profile("UTC")).unwrap())
        .unwrap();
    assert_eq!(session(&utc).0, golden.flags("session_start_utc"));
}

#[test]
fn a_cut_panel_keeps_the_day_offset() {
    let golden = Golden::read();
    let df = golden.panel().with_day_offset(7 * HOUR).unwrap();
    let first = df.datetimes()[3];
    let cut = df.restrict_time(Some(first), None).unwrap();
    assert_eq!(cut.day_offset_ns(), 7 * HOUR);
    assert_eq!(df.last_n_bars(10).unwrap().day_offset_ns(), 7 * HOUR);
    assert_eq!(df.shallow_copy().day_offset_ns(), 7 * HOUR);
    // the cut starts a session at its first bar, then at the bars ending 17:00 UTC
    let (start, _) = session(&cut);
    let times = cut.parent().index.times.clone();
    let symbols = cut.symbol_column();
    for (row, flag) in start.iter().enumerate() {
        let first_of_symbol = row == 0 || symbols[row - 1] != symbols[row];
        let local_midnight = (times[row] + 7 * HOUR).rem_euclid(24 * HOUR) == 0;
        assert_eq!(*flag, Some(first_of_symbol || local_midnight), "row {row}");
    }
}

#[test]
fn a_new_offset_gives_a_new_identity_and_must_be_under_a_day() {
    let df = Golden::read().panel();
    let moved = df.clone().with_day_offset(HOUR).unwrap();
    assert!(!moved.parent().same_as(df.parent()));
    for bad in [24 * HOUR, -24 * HOUR, i64::MIN, i64::MAX] {
        let err = df.clone().with_day_offset(bad).unwrap_err();
        assert_eq!(err.kind, vt_core::error::ErrorKind::Config, "{bad}");
    }
    assert!(df.clone().with_day_offset(-23 * HOUR).is_ok());
}

#[test]
fn bars_at_the_ends_of_the_nanosecond_range_have_a_day() {
    let n = 4;
    let times = vec![i64::MIN, i64::MIN + HOUR, i64::MAX - HOUR, i64::MAX];
    let prices = vec![10.0; n];
    let columns: Vec<Column> = vec![
        datetime_series("datetime", times).unwrap().into(),
        PlSeries::new("symbol".into(), vec!["A"; n]).into(),
        PlSeries::new("open".into(), prices.clone()).into(),
        PlSeries::new("high".into(), prices.clone()).into(),
        PlSeries::new("low".into(), prices.clone()).into(),
        PlSeries::new("close".into(), prices).into(),
        PlSeries::new("volume".into(), vec![1.0; n]).into(),
    ];
    let df = DataFrame::new(PlFrame::new(n, columns).unwrap(), Some("60m")).unwrap();
    for offset in [-23 * HOUR, 0, 23 * HOUR] {
        let moved = df.clone().with_day_offset(offset).unwrap();
        let (start, _) = session(&moved);
        assert_eq!(start[0], Some(true));
        assert_eq!(start[2], Some(true), "offset {offset}");
    }
}
