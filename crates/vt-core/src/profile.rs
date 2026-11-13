//! `MarketProfile`: the trading rules of one venue (Spec 07, sections 2 and 3).
//!
//! A profile describes the venue, not the strategy: quantity step, costs, short and leverage
//! limits, and the trading calendar fields. YAML reading, `extends` and directories live in
//! `vt-io`; this module validates a merged dictionary once, collecting **every** problem.

use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};

use crate::dict::DictReader;
use crate::error::{Problem, VtError, VtResult};
use crate::panel::days_from_civil;

/// Default weekmask: all seven days (Monday first).
pub const DEFAULT_WEEKMASK: &str = "1111111";

/// All keys a profile accepts.
pub const PROFILE_KEYS: [&str; 16] = [
    "market_id",
    "description",
    "currency",
    "timezone",
    "trading_sessions",
    "weekmask",
    "holidays",
    "trading_days_per_year",
    "allow_short",
    "max_leverage",
    "lot_size",
    "min_qty",
    "min_notional",
    "tick_size",
    "taker_fee_bps",
    "maker_fee_bps",
];

/// Keys of removed features; they fail with a pointer to Spec 07, section 1.
pub const REMOVED_PROFILE_KEYS: [&str; 7] = [
    "account_model",
    "settlement_trading_days",
    "price_band_pct",
    "tax_on_sell_bps",
    "initial_margin_pct",
    "contract_multiplier",
    "price_scale",
];

/// Old spellings and the canonical field to use instead (Spec 03, section 8.1).
pub const RENAMED_PROFILE_KEYS: [(&str, &str); 1] = [("board_lot", "lot_size")];

/// The rules of one venue.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct MarketProfile {
    /// Canonical id, lowercase snake case (`^[a-z0-9_]+$`).
    pub market_id: String,
    /// One line for listings.
    pub description: String,
    /// Account (quote) currency, 3 to 5 upper-case letters.
    pub currency: String,
    /// IANA time zone name of the sessions.
    pub timezone: String,
    /// Local trading sessions `HH:MM-HH:MM`; `00:00-24:00` means all day.
    pub trading_sessions: Vec<String>,
    /// Trading weekdays, 7 characters of `0`/`1`, Monday first.
    pub weekmask: String,
    /// Non-trading days, ISO dates, sorted.
    pub holidays: Vec<String>,
    /// Used to annualize metrics (1 to 366).
    pub trading_days_per_year: u32,
    /// May a position be negative? Simulated only (no borrow cost).
    pub allow_short: bool,
    /// Highest gross leverage the account may reach (`>= 1`).
    pub max_leverage: f64,
    /// Default quantity step (`> 0`).
    pub lot_size: f64,
    /// Default smallest order quantity (`>= lot_size`).
    pub min_qty: f64,
    /// Default smallest order value in account currency (`>= 0`); exits are exempt.
    pub min_notional: f64,
    /// Price step (`> 0`); informational in version 1.
    pub tick_size: Option<f64>,
    /// Fee on traded value for market orders, basis points (`>= 0`).
    pub taker_fee_bps: f64,
    /// Fee for passive orders, basis points (`>= 0`); reserved.
    pub maker_fee_bps: f64,
}

/// A parsed trading session in minutes after local midnight (`end` up to 1440).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Session {
    /// Start minute, `0..1440`.
    pub start_minute: u32,
    /// End minute, `1..=1440`, greater than the start.
    pub end_minute: u32,
}

/// Parses `HH:MM-HH:MM`; `None` if malformed or out of range.
pub fn parse_session(text: &str) -> Option<Session> {
    let (start, end) = text.split_once('-')?;
    let minute = |s: &str| -> Option<u32> {
        let (h, m) = s.split_once(':')?;
        if h.len() != 2 || m.len() != 2 {
            return None;
        }
        let (h, m): (u32, u32) = (h.parse().ok()?, m.parse().ok()?);
        (m < 60 && (h < 24 || (h == 24 && m == 0))).then_some(h * 60 + m)
    };
    let (start_minute, end_minute) = (minute(start)?, minute(end)?);
    (start_minute < 1440 && end_minute > start_minute).then_some(Session {
        start_minute,
        end_minute,
    })
}

fn valid_market_id(id: &str) -> bool {
    !id.is_empty()
        && id
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_')
}

fn valid_iso_date(text: &str) -> bool {
    let mut parts = text.split('-');
    let (Some(y), Some(m), Some(d), None) =
        (parts.next(), parts.next(), parts.next(), parts.next())
    else {
        return false;
    };
    if text.len() != 10 {
        return false;
    }
    match (y.parse::<i64>(), m.parse::<i64>(), d.parse::<i64>()) {
        (Ok(y), Ok(m), Ok(d)) => days_from_civil(y, m, d).is_some(),
        _ => false,
    }
}

impl MarketProfile {
    /// Validates a dictionary (already merged by the loader) and builds the profile. Every
    /// problem is collected before the one `ProfileValidationError` is returned.
    pub fn from_dict(value: &Value) -> VtResult<MarketProfile> {
        let empty = Map::new();
        let mut r = DictReader::new(value, &empty, "profile");
        r.reject_unknown(
            &PROFILE_KEYS,
            &REMOVED_PROFILE_KEYS,
            &RENAMED_PROFILE_KEYS,
            "Spec 07, section 1",
        );

        let market_id = r.req_str("market_id");
        let description = r.opt_str("description").unwrap_or_default();
        let currency = r.req_str("currency");
        let timezone = r.req_str("timezone");
        let sessions = r.opt_str_list("trading_sessions");
        if !r.has("trading_sessions") {
            r.problem("trading_sessions", "is required");
        }
        let weekmask = r
            .opt_str("weekmask")
            .unwrap_or_else(|| DEFAULT_WEEKMASK.to_owned());
        let holidays = r.opt_str_list("holidays").unwrap_or_default();
        let days = r.opt_u64("trading_days_per_year");
        if !r.has("trading_days_per_year") {
            r.problem("trading_days_per_year", "is required");
        }
        let allow_short = r.opt_bool("allow_short");
        if !r.has("allow_short") {
            r.problem("allow_short", "is required");
        }
        let max_leverage = r.opt_f64("max_leverage").unwrap_or(1.0);
        let lot_size = r.req_f64("lot_size");
        let min_qty = r.opt_f64("min_qty");
        let min_notional = r.opt_f64("min_notional").unwrap_or(0.0);
        let tick_size = r.opt_f64("tick_size");
        let taker = r.req_f64("taker_fee_bps");
        let maker = r.opt_f64("maker_fee_bps");
        let mut problems = std::mem::take(&mut r.problems);

        if let Some(id) = &market_id {
            if !valid_market_id(id) {
                problems.push((
                    "market_id".into(),
                    format!("'{id}' must match ^[a-z0-9_]+$ (lowercase snake case)"),
                ));
            }
        }
        if let Some(c) = &currency {
            if !(3..=5).contains(&c.len()) || !c.bytes().all(|b| b.is_ascii_uppercase()) {
                problems.push((
                    "currency".into(),
                    format!("'{c}' must be 3 to 5 upper-case letters, for example USDT"),
                ));
            }
        }
        if let Some(tz) = &timezone {
            if tz.parse::<chrono_tz::Tz>().is_err() {
                problems.push((
                    "timezone".into(),
                    format!(
                        "'{tz}' is not an IANA time zone name, for example UTC or Asia/Ho_Chi_Minh"
                    ),
                ));
            }
        }
        let sessions = sessions.unwrap_or_default();
        validate_sessions(&sessions, r.has("trading_sessions"), &mut problems);
        if weekmask.len() != 7 || !weekmask.bytes().all(|b| b == b'0' || b == b'1') {
            problems.push((
                "weekmask".into(),
                format!("'{weekmask}' must be 7 characters of 0 or 1, Monday first"),
            ));
        } else if !weekmask.contains('1') {
            problems.push((
                "weekmask".into(),
                "must contain at least one trading day (a 1)".into(),
            ));
        }
        for (i, day) in holidays.iter().enumerate() {
            if !valid_iso_date(day) {
                problems.push((
                    format!("holidays[{i}]"),
                    format!("'{day}' is not an ISO date YYYY-MM-DD"),
                ));
            }
        }
        if let Some(d) = days {
            if !(1..=366).contains(&d) {
                problems.push((
                    "trading_days_per_year".into(),
                    format!("must be between 1 and 366, got {d}"),
                ));
            }
        }
        if max_leverage < 1.0 {
            problems.push((
                "max_leverage".into(),
                format!("max_leverage must be 1.0 or more, got {max_leverage}"),
            ));
        }
        if let Some(lot) = lot_size {
            if lot <= 0.0 {
                problems.push(("lot_size".into(), format!("must be > 0, got {lot}")));
            }
        }
        let min_qty_value = min_qty.or(lot_size);
        if let (Some(q), Some(lot)) = (min_qty, lot_size) {
            if lot > 0.0 && q < lot {
                problems.push((
                    "min_qty".into(),
                    format!("min_qty must be at least lot_size ({lot}), got {q}"),
                ));
            }
        }
        if min_notional < 0.0 {
            problems.push((
                "min_notional".into(),
                format!("must be >= 0, got {min_notional}"),
            ));
        }
        if let Some(t) = tick_size {
            if t <= 0.0 {
                problems.push(("tick_size".into(), format!("must be > 0, got {t}")));
            }
        }
        for (name, fee) in [("taker_fee_bps", taker), ("maker_fee_bps", maker)] {
            if let Some(f) = fee {
                if f < 0.0 {
                    problems.push((name.into(), format!("must be >= 0, got {f}")));
                }
            }
        }

        let label = market_id.clone().unwrap_or_else(|| "<unnamed>".to_owned());
        if !problems.is_empty() {
            return Err(VtError::profile_validation(&label, problems));
        }
        let (
            Some(market_id),
            Some(currency),
            Some(timezone),
            Some(days),
            Some(allow_short),
            Some(lot_size),
            Some(taker),
        ) = (
            market_id,
            currency,
            timezone,
            days,
            allow_short,
            lot_size,
            taker,
        )
        else {
            return Err(VtError::internal(
                "profile validation passed with a missing field",
            ));
        };
        let mut holidays = holidays;
        holidays.sort();
        holidays.dedup();
        Ok(MarketProfile {
            market_id,
            description,
            currency,
            timezone,
            trading_sessions: sessions,
            weekmask,
            holidays,
            trading_days_per_year: u32::try_from(days).unwrap_or(365),
            allow_short,
            max_leverage,
            lot_size,
            min_qty: min_qty_value.unwrap_or(lot_size),
            min_notional,
            tick_size,
            taker_fee_bps: taker,
            maker_fee_bps: maker.unwrap_or(taker),
        })
    }

    /// JSON-safe dictionary with a stable key order (it is hashed).
    pub fn to_dict(&self) -> Value {
        serde_json::to_value(self).unwrap_or(Value::Null)
    }

    /// Fee of one fill: `value * taker_fee_bps / 10000`.
    pub fn taker_fee(&self, value: f64) -> f64 {
        value * self.taker_fee_bps * crate::types::BPS
    }

    /// Parsed trading sessions (valid after construction).
    pub fn sessions(&self) -> Vec<Session> {
        self.trading_sessions
            .iter()
            .filter_map(|s| parse_session(s))
            .collect()
    }
}

fn validate_sessions(sessions: &[String], present: bool, problems: &mut Vec<Problem>) {
    if present && sessions.is_empty() {
        problems.push((
            "trading_sessions".into(),
            "must contain at least one HH:MM-HH:MM session".into(),
        ));
        return;
    }
    let mut previous_end = 0;
    for (i, text) in sessions.iter().enumerate() {
        match parse_session(text) {
            None => problems.push((
                format!("trading_sessions[{i}]"),
                format!("'{text}' is not HH:MM-HH:MM"),
            )),
            Some(session) => {
                if session.start_minute < previous_end {
                    problems.push((
                        format!("trading_sessions[{i}]"),
                        format!("'{text}' overlaps or precedes the previous session; sessions must increase"),
                    ));
                }
                previous_end = session.end_minute;
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::error::ErrorKind;
    use serde_json::json;

    pub(crate) fn spot() -> Value {
        json!({
            "market_id": "binance_spot",
            "description": "Binance spot market, default fee tier, USDT quote",
            "currency": "USDT",
            "timezone": "UTC",
            "trading_sessions": ["00:00-24:00"],
            "weekmask": "1111111",
            "trading_days_per_year": 365,
            "allow_short": false,
            "max_leverage": 1.0,
            "lot_size": 0.00001,
            "min_notional": 5.0,
            "tick_size": 0.01,
            "taker_fee_bps": 10.0,
            "maker_fee_bps": 10.0
        })
    }

    fn problems_of(value: Value) -> Vec<Problem> {
        let err = MarketProfile::from_dict(&value).unwrap_err();
        assert_eq!(err.kind, ErrorKind::ProfileValidation);
        err.problems
    }

    #[test]
    fn binance_spot_validates_and_defaults_apply() {
        let p = MarketProfile::from_dict(&spot()).unwrap();
        assert_eq!(p.market_id, "binance_spot");
        assert_eq!(p.min_qty, p.lot_size);
        assert!(!p.allow_short);
        assert_eq!(
            p.sessions(),
            vec![Session {
                start_minute: 0,
                end_minute: 1440
            }]
        );
        assert!((p.taker_fee(1000.0) - 1.0).abs() < 1e-12);
    }

    #[test]
    fn optional_fields_default() {
        let mut v = spot();
        for key in [
            "weekmask",
            "max_leverage",
            "min_notional",
            "maker_fee_bps",
            "description",
            "tick_size",
        ] {
            v.as_object_mut().unwrap().remove(key);
        }
        let p = MarketProfile::from_dict(&v).unwrap();
        assert_eq!(p.weekmask, "1111111");
        assert_eq!(p.max_leverage, 1.0);
        assert_eq!(p.min_notional, 0.0);
        assert_eq!(p.maker_fee_bps, p.taker_fee_bps);
        assert_eq!(p.tick_size, None);
    }

    #[test]
    fn reports_every_problem_at_once_with_field_names() {
        let mut v = spot();
        let o = v.as_object_mut().unwrap();
        o.insert("lot_size".into(), json!(0));
        o.insert("trading_sessions".into(), json!(["00:00-24:00", "9am-5pm"]));
        o.insert("board_lot".into(), json!(1));
        let problems = problems_of(v);
        assert_eq!(problems.len(), 3, "{problems:?}");
        assert!(problems.contains(&("lot_size".into(), "must be > 0, got 0".into())));
        assert!(
            problems
                .iter()
                .any(|(f, m)| f == "trading_sessions[1]"
                    && m.contains("'9am-5pm' is not HH:MM-HH:MM"))
        );
        assert!(problems
            .iter()
            .any(|(f, m)| f == "board_lot" && m.contains("did you mean 'lot_size'")));
    }

    #[test]
    fn removed_keys_point_to_spec_07() {
        let mut v = spot();
        v.as_object_mut()
            .unwrap()
            .insert("account_model".into(), json!("cash"));
        let problems = problems_of(v);
        assert_eq!(
            problems[0].1,
            "Field 'account_model' is not supported in this version (see Spec 07, section 1)."
        );
    }

    #[test]
    fn cross_field_rules() {
        let mut v = spot();
        v.as_object_mut()
            .unwrap()
            .insert("min_qty".into(), json!(0.000001));
        assert!(problems_of(v)[0]
            .1
            .contains("min_qty must be at least lot_size"));
        let mut v = spot();
        v.as_object_mut()
            .unwrap()
            .insert("max_leverage".into(), json!(0.5));
        assert!(problems_of(v)[0]
            .1
            .contains("max_leverage must be 1.0 or more"));
    }

    #[test]
    fn field_rules() {
        let cases = [
            ("market_id", json!("Binance-Spot"), "market_id"),
            ("currency", json!("usdt"), "currency"),
            ("timezone", json!("Mars/Base"), "timezone"),
            ("weekmask", json!("11111"), "weekmask"),
            ("weekmask", json!("0000000"), "weekmask"),
            ("trading_days_per_year", json!(400), "trading_days_per_year"),
            ("taker_fee_bps", json!(-1), "taker_fee_bps"),
            ("min_notional", json!(-5), "min_notional"),
            ("tick_size", json!(0), "tick_size"),
            ("holidays", json!(["2026-02-30"]), "holidays[0]"),
            ("allow_short", json!("yes"), "allow_short"),
        ];
        for (key, bad, field) in cases {
            let mut v = spot();
            v.as_object_mut().unwrap().insert(key.into(), bad.clone());
            let problems = problems_of(v);
            assert!(
                problems.iter().any(|(f, _)| f == field),
                "{key}={bad}: {problems:?}"
            );
        }
    }

    #[test]
    fn sessions_must_increase_without_overlap() {
        let mut v = spot();
        v.as_object_mut().unwrap().insert(
            "trading_sessions".into(),
            json!(["13:00-15:00", "09:00-11:30"]),
        );
        assert!(problems_of(v)[0].1.contains("overlaps or precedes"));
        let mut v = spot();
        v.as_object_mut().unwrap().insert(
            "trading_sessions".into(),
            json!(["09:00-11:30", "13:00-15:00"]),
        );
        assert_eq!(MarketProfile::from_dict(&v).unwrap().sessions().len(), 2);
    }

    #[test]
    fn missing_required_fields_are_listed() {
        let problems = problems_of(json!({"market_id": "x"}));
        let fields: Vec<_> = problems.iter().map(|(f, _)| f.as_str()).collect();
        for required in [
            "currency",
            "timezone",
            "trading_sessions",
            "trading_days_per_year",
            "allow_short",
            "lot_size",
            "taker_fee_bps",
        ] {
            assert!(fields.contains(&required), "{required} in {fields:?}");
        }
    }

    #[test]
    fn to_dict_round_trips_and_is_stable() {
        let p = MarketProfile::from_dict(&spot()).unwrap();
        let again = MarketProfile::from_dict(&p.to_dict()).unwrap();
        assert_eq!(p, again);
        assert_eq!(p.to_dict().to_string(), again.to_dict().to_string());
        let keys: Vec<_> = p.to_dict().as_object().unwrap().keys().cloned().collect();
        let mut sorted = keys.clone();
        sorted.sort();
        assert_eq!(keys, sorted);
    }

    #[test]
    fn has_no_position_mode_or_removed_fields() {
        let keys: Vec<_> = MarketProfile::from_dict(&spot())
            .unwrap()
            .to_dict()
            .as_object()
            .unwrap()
            .keys()
            .cloned()
            .collect();
        assert!(!keys.iter().any(|k| k == "position_mode"));
        for removed in REMOVED_PROFILE_KEYS {
            assert!(!keys.iter().any(|k| k == removed));
        }
    }

    #[test]
    fn session_parser() {
        assert_eq!(
            parse_session("00:00-24:00"),
            Some(Session {
                start_minute: 0,
                end_minute: 1440
            })
        );
        assert_eq!(parse_session("09:30-11:30").unwrap().start_minute, 570);
        for bad in [
            "9:00-10:00",
            "10:00-09:00",
            "10:00-10:00",
            "24:00-24:00",
            "00:00-24:30",
            "ab-cd",
            "",
        ] {
            assert_eq!(parse_session(bad), None, "{bad}");
        }
    }
}
