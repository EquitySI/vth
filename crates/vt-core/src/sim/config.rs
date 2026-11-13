//! `BacktestConfig`: the settings of one backtest (Spec 10, section 3).

use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};

use crate::dict::DictReader;
use crate::error::{Problem, VtError, VtResult};
use crate::panel::{format_ns, parse_iso_utc};
use crate::types::{DateTimeNs, FillAt};

/// All keys a backtest configuration accepts.
pub const BACKTEST_KEYS: [&str; 12] = [
    "initial_cash",
    "fill_at",
    "slippage_bps",
    "max_volume_pct",
    "rebalance_tolerance_pct",
    "cash_buffer_pct",
    "start",
    "end",
    "risk_free_rate",
    "check",
    "check_samples",
    "record_positions",
];

/// Settings of one backtest. Percent-named fields hold fractions; `_bps` fields basis points.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct BacktestConfig {
    /// Starting cash in the profile currency (`> 0`).
    pub initial_cash: f64,
    /// Orders decided at the close of bar t fill at the open (`NEXT_OPEN`) or close
    /// (`NEXT_CLOSE`) of bar t+1.
    pub fill_at: FillAt,
    /// Buys fill this many basis points above, sells below the reference price (`>= 0`).
    pub slippage_bps: f64,
    /// If set, a fill cannot exceed this fraction of the bar's volume, in `(0, 1]`.
    pub max_volume_pct: Option<f64>,
    /// Smallest weight change worth trading, as a fraction of equity (`>= 0`).
    pub rebalance_tolerance_pct: f64,
    /// Fraction of equity kept as cash when sizing buys, in `[0, 1)`.
    pub cash_buffer_pct: f64,
    /// First bar (UTC ns) on which the account may trade; earlier bars only warm indicators.
    pub start: Option<DateTimeNs>,
    /// Last bar (UTC ns); later data is removed before the alpha runs.
    pub end: Option<DateTimeNs>,
    /// Annual risk-free rate for Sharpe and Sortino (fraction).
    pub risk_free_rate: f64,
    /// Run the prefix pre-check before simulating.
    pub check: bool,
    /// Bars sampled by the pre-check (`>= 1`).
    pub check_samples: u32,
    /// Save the positions frame as an artifact.
    pub record_positions: bool,
}

impl Default for BacktestConfig {
    fn default() -> Self {
        BacktestConfig {
            initial_cash: 10_000.0,
            fill_at: FillAt::NextOpen,
            slippage_bps: 5.0,
            max_volume_pct: None,
            rebalance_tolerance_pct: 0.0025,
            cash_buffer_pct: 0.002,
            start: None,
            end: None,
            risk_free_rate: 0.0,
            check: true,
            check_samples: 5,
            record_positions: true,
        }
    }
}

fn read_time(r: &mut DictReader<'_>, key: &str) -> Option<DateTimeNs> {
    let text = r.opt_str(key)?;
    match parse_iso_utc(&text) {
        Some(ns) => Some(ns),
        None => {
            r.problem(
                key,
                format!("'{text}' is not an ISO UTC datetime such as 2026-03-02T07:45:00Z"),
            );
            None
        }
    }
}

impl BacktestConfig {
    /// Builds a config from a dictionary; missing keys take the defaults. `start` and `end` are
    /// ISO UTC strings. Every problem is collected into one `ConfigError`.
    pub fn from_dict(value: &Value) -> VtResult<BacktestConfig> {
        let empty = Map::new();
        let mut r = DictReader::new(value, &empty, "backtest config");
        r.reject_unknown(&BACKTEST_KEYS, &[], &[], "Spec 10, section 3");
        let d = BacktestConfig::default();
        let fill_at = match r.opt_str("fill_at") {
            Some(text) => match text.parse::<FillAt>() {
                Ok(v) => Some(v),
                Err(err) => {
                    r.problem("fill_at", err.message);
                    None
                }
            },
            None => None,
        };
        let samples = r.opt_u64("check_samples");
        let samples = match samples.map(u32::try_from) {
            Some(Ok(v)) => Some(v),
            Some(Err(_)) => {
                r.problem("check_samples", "is too large");
                None
            }
            None => None,
        };
        let config = BacktestConfig {
            initial_cash: r.opt_f64("initial_cash").unwrap_or(d.initial_cash),
            fill_at: fill_at.unwrap_or(d.fill_at),
            slippage_bps: r.opt_f64("slippage_bps").unwrap_or(d.slippage_bps),
            max_volume_pct: r.opt_f64("max_volume_pct"),
            rebalance_tolerance_pct: r
                .opt_f64("rebalance_tolerance_pct")
                .unwrap_or(d.rebalance_tolerance_pct),
            cash_buffer_pct: r.opt_f64("cash_buffer_pct").unwrap_or(d.cash_buffer_pct),
            start: read_time(&mut r, "start"),
            end: read_time(&mut r, "end"),
            risk_free_rate: r.opt_f64("risk_free_rate").unwrap_or(d.risk_free_rate),
            check: r.opt_bool("check").unwrap_or(d.check),
            check_samples: samples.unwrap_or(d.check_samples),
            record_positions: r.opt_bool("record_positions").unwrap_or(d.record_positions),
        };
        let mut problems = std::mem::take(&mut r.problems);
        problems.extend(config.field_problems());
        if problems.is_empty() {
            Ok(config)
        } else {
            Err(VtError::config_problems("backtest config", problems))
        }
    }

    /// JSON-safe dictionary with a stable key order; datetimes are ISO strings with `Z`.
    pub fn to_dict(&self) -> Value {
        let mut value = serde_json::to_value(self).unwrap_or(Value::Null);
        if let Some(map) = value.as_object_mut() {
            for (key, time) in [("start", self.start), ("end", self.end)] {
                map.insert(
                    key.to_owned(),
                    time.map_or(Value::Null, |ns| Value::String(format_ns(ns))),
                );
            }
        }
        value
    }

    /// Checks every field rule; returns one problem per bad field.
    pub fn validate(&self) -> VtResult<()> {
        let problems = self.field_problems();
        if problems.is_empty() {
            Ok(())
        } else {
            Err(VtError::config_problems("backtest config", problems))
        }
    }

    fn field_problems(&self) -> Vec<Problem> {
        let mut problems = Vec::new();
        let mut bad = |field: &str, text: String| problems.push((field.to_owned(), text));
        if !(self.initial_cash.is_finite() && self.initial_cash > 0.0) {
            bad(
                "initial_cash",
                format!(
                    "must be > 0, got {}. Set the starting cash.",
                    self.initial_cash
                ),
            );
        }
        if !(self.slippage_bps.is_finite() && self.slippage_bps >= 0.0) {
            bad(
                "slippage_bps",
                format!("must be >= 0 basis points, got {}", self.slippage_bps),
            );
        }
        if let Some(v) = self.max_volume_pct {
            if !(v.is_finite() && v > 0.0 && v <= 1.0) {
                bad(
                    "max_volume_pct",
                    format!("must be in (0, 1] as a fraction of bar volume, got {v}"),
                );
            }
        }
        if !(self.rebalance_tolerance_pct.is_finite() && self.rebalance_tolerance_pct >= 0.0) {
            bad(
                "rebalance_tolerance_pct",
                format!(
                    "must be >= 0 (0.0025 is 0.25%), got {}",
                    self.rebalance_tolerance_pct
                ),
            );
        }
        if !(self.cash_buffer_pct.is_finite() && (0.0..1.0).contains(&self.cash_buffer_pct)) {
            bad(
                "cash_buffer_pct",
                format!("must be in [0, 1), got {}", self.cash_buffer_pct),
            );
        }
        if !self.risk_free_rate.is_finite() || self.risk_free_rate <= -1.0 {
            bad(
                "risk_free_rate",
                format!(
                    "must be a finite annual rate above -1, got {}",
                    self.risk_free_rate
                ),
            );
        }
        if self.check && self.check_samples == 0 {
            bad(
                "check_samples",
                "must be >= 1 when check is true. Set check: false to skip the pre-check."
                    .to_owned(),
            );
        }
        if let (Some(start), Some(end)) = (self.start, self.end) {
            if start > end {
                bad(
                    "start",
                    format!(
                        "{} is after end {}. Swap them or widen the range.",
                        format_ns(start),
                        format_ns(end)
                    ),
                );
            }
        }
        problems
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::error::ErrorKind;
    use serde_json::json;

    #[test]
    fn defaults_match_spec_10() {
        let c = BacktestConfig::default();
        assert_eq!(c.initial_cash, 10_000.0);
        assert_eq!(c.fill_at, FillAt::NextOpen);
        assert_eq!(c.slippage_bps, 5.0);
        assert_eq!(c.max_volume_pct, None);
        assert_eq!(c.rebalance_tolerance_pct, 0.0025);
        assert_eq!(c.cash_buffer_pct, 0.002);
        assert_eq!((c.start, c.end), (None, None));
        assert_eq!(c.risk_free_rate, 0.0);
        assert!(c.check && c.record_positions);
        assert_eq!(c.check_samples, 5);
        assert!(c.validate().is_ok());
        assert_eq!(BacktestConfig::from_dict(&json!({})).unwrap(), c);
    }

    #[test]
    fn loads_values_and_iso_times() {
        let c = BacktestConfig::from_dict(&json!({
            "initial_cash": 50000, "fill_at": "next_close", "slippage_bps": 0,
            "max_volume_pct": 0.1, "start": "2026-01-01", "end": "2026-03-02T07:45:00Z",
            "check": false, "check_samples": 0
        }))
        .unwrap();
        assert_eq!(c.fill_at, FillAt::NextClose);
        assert_eq!(c.start, parse_iso_utc("2026-01-01T00:00:00Z"));
        assert_eq!(format_ns(c.end.unwrap()), "2026-03-02T07:45:00Z");
        assert!(!c.check);
    }

    #[test]
    fn every_bad_field_is_reported_together() {
        let err = BacktestConfig::from_dict(&json!({
            "initial_cash": 0, "slippage_bps": -1, "max_volume_pct": 2, "rebalance_tolerance_pct": -0.1,
            "cash_buffer_pct": 1, "start": "tomorrow", "check_samples": 0, "fill_at": "LATER", "slipage_bps": 2
        }))
        .unwrap_err();
        assert_eq!(err.kind, ErrorKind::Config);
        let fields: Vec<_> = err.problems.iter().map(|(f, _)| f.as_str()).collect();
        for f in [
            "initial_cash",
            "slippage_bps",
            "max_volume_pct",
            "rebalance_tolerance_pct",
            "cash_buffer_pct",
            "start",
            "check_samples",
            "fill_at",
            "slipage_bps",
        ] {
            assert!(fields.contains(&f), "{f} in {fields:?}");
        }
        assert!(err
            .problems
            .iter()
            .any(|(f, m)| f == "slipage_bps" && m.contains("'slippage_bps'")));
    }

    #[test]
    fn start_after_end_is_rejected() {
        let err = BacktestConfig::from_dict(&json!({"start": "2026-03-02", "end": "2026-01-01"}))
            .unwrap_err();
        assert!(err.message.contains("is after end"));
    }

    #[test]
    fn round_trips_through_dict() {
        let c = BacktestConfig {
            initial_cash: 1234.5,
            fill_at: FillAt::NextClose,
            max_volume_pct: Some(0.25),
            start: parse_iso_utc("2026-01-01"),
            end: parse_iso_utc("2026-02-01T10:00:00Z"),
            check_samples: 9,
            record_positions: false,
            ..Default::default()
        };
        let dict = c.to_dict();
        assert_eq!(dict["start"], json!("2026-01-01T00:00:00Z"));
        let again = BacktestConfig::from_dict(&dict).unwrap();
        assert_eq!(c, again);
        assert_eq!(dict.to_string(), again.to_dict().to_string());
    }
}
