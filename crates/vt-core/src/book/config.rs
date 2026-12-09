//! `BookConfig` and the legs of a book (Spec 10, section 13.2).
//!
//! The book file's mapping without its legs becomes a [`BookConfig`]; each leg is a [`LegInput`]
//! that carries its profile, its dataset and its weights already read by the caller. Nothing here
//! reads a file: the loading of datasets, profiles and alphas belongs to the service.

use std::collections::BTreeMap;

use chrono::NaiveDate;
use polars::prelude::DataFrame;
use serde_json::{Map, Value};

use crate::calendar::parse_date_text;
use crate::dict::DictReader;
use crate::error::Problem;
use crate::profile::MarketProfile;
use crate::risk::book::BookRisk;
use crate::risk::config::RiskConfig;
use crate::rules::Instruments;
use crate::schema::COL_SYMBOL;
use crate::sim::config::BacktestConfig;

/// The keys of a book mapping (the legs are passed apart; a `legs` key is ignored).
pub const BOOK_KEYS: [&str; 16] = [
    "name",
    "currency",
    "initial_cash",
    "interval",
    "start",
    "end",
    "fill_at",
    "slippage_bps",
    "max_volume_pct",
    "rebalance_tolerance_pct",
    "cash_buffer_pct",
    "risk_free_rate",
    "check",
    "check_samples",
    "risk",
    "legs",
];

/// The keys that [`BacktestConfig`] reads, taken from a book mapping for every leg.
const LEG_SETTING_KEYS: [&str; 8] = [
    "fill_at",
    "slippage_bps",
    "max_volume_pct",
    "rebalance_tolerance_pct",
    "cash_buffer_pct",
    "risk_free_rate",
    "check",
    "check_samples",
];

/// The longest leg id.
pub const MAX_LEG_ID_LEN: usize = 32;
/// The longest book name.
pub const MAX_NAME_LEN: usize = 64;

/// The settings of one book.
#[derive(Debug, Clone, PartialEq)]
pub struct BookConfig {
    /// A label for listings (`^[a-z0-9_]{1,64}$`).
    pub name: Option<String>,
    /// The base currency; every leg's profile has it.
    pub currency: String,
    /// Starting cash in `currency`; each leg starts with `weight` of it.
    pub initial_cash: f64,
    /// The bar interval; `1d` in this version.
    pub interval: String,
    /// First trading date of the run (the date in each leg's own time zone).
    pub start: NaiveDate,
    /// Last trading date of the run.
    pub end: NaiveDate,
    /// The simulation settings every leg uses (`initial_cash`, `start` and `end` are the book's).
    pub settings: BacktestConfig,
    /// The limits of the book.
    pub risk: BookRisk,
}

/// `{leg, ratio, symbol}`: a hedge leg hedges the alpha leg `leg` with `ratio` on `symbol`.
#[derive(Debug, Clone, PartialEq)]
pub struct HedgeRule {
    /// The id of the hedged alpha leg.
    pub leg: String,
    /// The share of the hedged exposure to offset (`> 0`).
    pub ratio: f64,
    /// The one symbol of the hedge leg's dataset that is traded.
    pub symbol: String,
}

impl HedgeRule {
    /// Reads `{leg, ratio, symbol}`. Every problem is returned, `field` naming the key.
    pub fn from_dict(value: &Value) -> Result<HedgeRule, Vec<Problem>> {
        let empty = Map::new();
        let mut r = DictReader::new(value, &empty, "hedge");
        r.reject_unknown(
            &["leg", "ratio", COL_SYMBOL],
            &[],
            &[],
            "Spec 10, section 13.2",
        );
        let rule = (r.req_str("leg"), r.req_f64("ratio"), r.req_str(COL_SYMBOL));
        let problems = std::mem::take(&mut r.problems);
        match rule {
            (Some(leg), Some(ratio), Some(symbol)) if problems.is_empty() => {
                Ok(HedgeRule { leg, ratio, symbol })
            }
            _ => Err(problems),
        }
    }
}

/// One leg with everything the engine needs to run it.
pub struct LegInput<'a> {
    /// The leg id (`^[a-z0-9_]{1,32}$`).
    pub id: String,
    /// The leg's market profile.
    pub profile: &'a MarketProfile,
    /// The leg's bars, sorted by `(symbol, datetime)`.
    pub panel: &'a DataFrame,
    /// One raw weight per panel row for an alpha leg; `None` for a hedge leg.
    pub weights: Option<&'a [Option<f64>]>,
    /// The hedge rule of a hedge leg; `None` for an alpha leg.
    pub hedge: Option<HedgeRule>,
    /// The leg's share of the book's `initial_cash` (`> 0`).
    pub weight: f64,
    /// The leg's own risk limits.
    pub risk: &'a RiskConfig,
    /// Per-symbol size overrides.
    pub instruments: &'a Instruments,
    /// Sector of each symbol, for `max_sector_weight`.
    pub sectors: &'a BTreeMap<String, String>,
    /// The dataset id, for the summary and the messages.
    pub dataset: Option<&'a str>,
    /// The alpha that produced the weights.
    pub alpha_name: Option<&'a str>,
    /// The alpha parameters.
    pub params: Option<&'a Value>,
    /// The fingerprint of the dataset.
    pub data_fingerprint: Option<&'a str>,
}

impl BookConfig {
    /// Reads the mapping of a book. Every problem is returned, `field` naming the book path.
    pub fn from_dict(value: &Value) -> Result<BookConfig, Vec<Problem>> {
        let empty = Map::new();
        let mut r = DictReader::new(value, &empty, "book");
        r.reject_unknown(&BOOK_KEYS, &[], &[], "Spec 10, section 13.2");
        let name = r.opt_str("name");
        let currency = r.req_str("currency");
        let initial_cash = r.req_f64("initial_cash");
        let interval = r.req_str("interval");
        let start = date(&mut r, "start");
        let end = date(&mut r, "end");
        let settings = read_settings(value, &mut r);
        let risk = match value.get("risk").filter(|v| !v.is_null()) {
            Some(risk) => match BookRisk::from_dict(risk) {
                Ok(risk) => Some(risk),
                Err(problems) => {
                    for (field, message) in problems {
                        r.problem(&format!("risk.{field}"), message);
                    }
                    None
                }
            },
            None => Some(BookRisk::default()),
        };
        if let Some(name) = &name {
            if !is_id(name, MAX_NAME_LEN) {
                r.problem("name", "must match ^[a-z0-9_]{1,64}$.");
            }
        }
        if let Some(cash) = initial_cash.filter(|c| !(c.is_finite() && *c > 0.0)) {
            r.problem("initial_cash", format!("must be > 0, got {cash}."));
        }
        if let (Some(start), Some(end)) = (start, end) {
            if start >= end {
                r.problem("end", "must be after start.");
            }
        }
        let problems = std::mem::take(&mut r.problems);
        let (Some(currency), Some(initial_cash), Some(interval), Some(start), Some(end)) =
            (currency, initial_cash, interval, start, end)
        else {
            return Err(problems);
        };
        let (Some(settings), Some(risk)) = (settings, risk) else {
            return Err(problems);
        };
        if !problems.is_empty() {
            return Err(problems);
        }
        Ok(BookConfig {
            name,
            currency,
            initial_cash,
            interval,
            start,
            end,
            settings,
            risk,
        })
    }

    /// The simulation settings of the leg that gets `weight` of the book's cash.
    pub fn leg_settings(&self, weight: f64) -> BacktestConfig {
        BacktestConfig {
            initial_cash: self.initial_cash * weight,
            start: None,
            end: None,
            ..self.settings.clone()
        }
    }
}

/// True for a lower-case id of `1..=max` letters, digits and underscores.
pub fn is_id(text: &str, max: usize) -> bool {
    !text.is_empty()
        && text.len() <= max
        && text
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_')
}

fn date(r: &mut DictReader<'_>, key: &str) -> Option<NaiveDate> {
    let text = r.req_str(key)?;
    match parse_date_text(&text) {
        Ok(date) => Some(date),
        Err(_) => {
            r.problem(
                key,
                format!("'{text}' is not a date with the form YYYY-MM-DD."),
            );
            None
        }
    }
}

/// The settings of section 3 that the book mapping carries, read by [`BacktestConfig`].
fn read_settings(value: &Value, r: &mut DictReader<'_>) -> Option<BacktestConfig> {
    let mut map = Map::new();
    for key in LEG_SETTING_KEYS {
        if let Some(v) = value.get(key).filter(|v| !v.is_null()) {
            map.insert(key.to_owned(), v.clone());
        }
    }
    match BacktestConfig::from_dict(&Value::Object(map)) {
        Ok(config) => Some(config),
        Err(err) => {
            if err.problems.is_empty() {
                r.problem("settings", err.message);
            }
            for (field, message) in err.problems {
                r.problem(&field, message);
            }
            None
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn book() -> Value {
        json!({
            "name": "vn_hedged", "currency": "VND", "initial_cash": 1_000_000_000.0,
            "interval": "1d", "start": "2024-01-02", "end": "2025-12-31",
            "fill_at": "NEXT_OPEN", "slippage_bps": 5.0,
            "risk": {"max_net_exposure": 0.3, "max_gross_leverage": 2.0, "max_drawdown_pct": 0.25}
        })
    }

    #[test]
    fn the_mapping_of_the_spec_example_is_read() {
        let config = BookConfig::from_dict(&book()).unwrap();
        assert_eq!(config.currency, "VND");
        assert_eq!(config.start.to_string(), "2024-01-02");
        assert_eq!(config.settings.slippage_bps, 5.0);
        assert_eq!(config.risk.max_drawdown_pct, Some(0.25));
        let leg = config.leg_settings(0.8);
        assert!((leg.initial_cash - 800_000_000.0).abs() < 1e-6);
        assert_eq!((leg.start, leg.end), (None, None));
    }

    #[test]
    fn every_problem_is_listed_with_its_field() {
        let mut value = book();
        value["initial_cash"] = json!(-1.0);
        value["end"] = json!("2023-01-01");
        value["name"] = json!("Not Valid");
        value["slippage_bps"] = json!(-2.0);
        value["risk"] = json!({"max_drawdown_pct": 2.0});
        value["extra"] = json!(1);
        let problems = BookConfig::from_dict(&value).unwrap_err();
        let fields: Vec<&str> = problems.iter().map(|(f, _)| f.as_str()).collect();
        assert!(fields.contains(&"initial_cash"), "{fields:?}");
        assert!(fields.contains(&"end"));
        assert!(fields.contains(&"name"));
        assert!(fields.contains(&"slippage_bps"));
        assert!(fields.contains(&"risk.max_drawdown_pct"));
        assert!(fields.contains(&"extra"));
    }

    #[test]
    fn required_fields_are_reported_when_missing() {
        let problems = BookConfig::from_dict(&json!({})).unwrap_err();
        let fields: Vec<&str> = problems.iter().map(|(f, _)| f.as_str()).collect();
        for key in ["currency", "initial_cash", "interval", "start", "end"] {
            assert!(fields.contains(&key), "{key} in {fields:?}");
        }
    }

    #[test]
    fn a_hedge_rule_is_read_with_every_problem() {
        let rule = HedgeRule::from_dict(&json!({"leg": "s", "ratio": 1.0, "symbol": "F"})).unwrap();
        assert_eq!(
            (rule.leg.as_str(), rule.ratio, rule.symbol.as_str()),
            ("s", 1.0, "F")
        );
        let problems = HedgeRule::from_dict(&json!({"ratio": "x", "size": 1})).unwrap_err();
        let fields: Vec<&str> = problems.iter().map(|(f, _)| f.as_str()).collect();
        for key in ["leg", "ratio", "symbol", "size"] {
            assert!(fields.contains(&key), "{key} in {fields:?}");
        }
    }

    #[test]
    fn ids_are_lower_case_words() {
        assert!(is_id("stocks", MAX_LEG_ID_LEN));
        assert!(is_id("hedge_2", MAX_LEG_ID_LEN));
        assert!(!is_id("", MAX_LEG_ID_LEN));
        assert!(!is_id("Stocks", MAX_LEG_ID_LEN));
        assert!(!is_id("a-b", MAX_LEG_ID_LEN));
        assert!(!is_id(&"a".repeat(33), MAX_LEG_ID_LEN));
    }
}
