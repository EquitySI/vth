//! `RiskConfig`: one object that controls the weight pipeline, stops and breakers (Spec 09,
//! section 2). Every protective feature is off by default; a default `RiskConfig` only applies
//! the mandate (position mode and gross limit).

use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};

use crate::dict::DictReader;
use crate::error::{Problem, VtError, VtResult};
use crate::profile::MarketProfile;
use crate::types::{PositionMode, StopExecution};

/// All keys a risk configuration accepts.
pub const RISK_KEYS: [&str; 14] = [
    "position_mode",
    "max_gross_leverage",
    "max_asset_weight",
    "max_sector_weight",
    "stop_loss_pct",
    "take_profit_pct",
    "trailing_stop_pct",
    "atr_stop_mult",
    "atr_stop_period",
    "max_holding_bars",
    "stop_cooldown_bars",
    "stop_execution",
    "max_portfolio_dd_pct",
    "daily_loss_limit_pct",
];

/// Default period of the ATR stop.
pub const DEFAULT_ATR_STOP_PERIOD: u32 = 14;

/// Risk configuration. Percent-named fields hold fractions (`0.05` is 5%).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct RiskConfig {
    /// Which signs of weight are allowed; `None` means `LONG_ONLY` if the profile forbids shorts,
    /// else `LONG_SHORT`.
    pub position_mode: Option<PositionMode>,
    /// Sum of absolute weights allowed (`> 0`, at most the profile's `max_leverage`).
    pub max_gross_leverage: f64,
    /// Per-symbol cap on the absolute weight (off when `None`).
    pub max_asset_weight: Option<f64>,
    /// Per-sector cap on the sum of absolute weights; needs the instruments `sector` column.
    pub max_sector_weight: Option<f64>,
    /// Exit when the price moves this fraction against the entry price, in `(0, 1]`.
    pub stop_loss_pct: Option<f64>,
    /// Exit when the price moves this fraction in favour, in `(0, 1]`.
    pub take_profit_pct: Option<f64>,
    /// Exit when the price falls back this fraction from the best price since entry, in `(0, 1]`.
    pub trailing_stop_pct: Option<f64>,
    /// Exit when the price falls back this many ATRs from the best price since entry.
    pub atr_stop_mult: Option<f64>,
    /// ATR period in bars for `atr_stop_mult`.
    pub atr_stop_period: u32,
    /// Time stop: close a position after this many bars.
    pub max_holding_bars: Option<u32>,
    /// Extra bars to stay out of a symbol after a stop.
    pub stop_cooldown_bars: u32,
    /// Whether a triggered stop executes inside the bar or on the next bar.
    pub stop_execution: StopExecution,
    /// Flatten and halt at this drawdown from the equity peak, in `(0, 1]`.
    pub max_portfolio_dd_pct: Option<f64>,
    /// Flatten and pause for the day at this daily loss, in `(0, 1]`.
    pub daily_loss_limit_pct: Option<f64>,
}

impl Default for RiskConfig {
    fn default() -> Self {
        RiskConfig {
            position_mode: None,
            max_gross_leverage: 1.0,
            max_asset_weight: None,
            max_sector_weight: None,
            stop_loss_pct: None,
            take_profit_pct: None,
            trailing_stop_pct: None,
            atr_stop_mult: None,
            atr_stop_period: DEFAULT_ATR_STOP_PERIOD,
            max_holding_bars: None,
            stop_cooldown_bars: 0,
            stop_execution: StopExecution::Intrabar,
            max_portfolio_dd_pct: None,
            daily_loss_limit_pct: None,
        }
    }
}

fn parse_enum<T: std::str::FromStr<Err = VtError>>(r: &mut DictReader<'_>, key: &str) -> Option<T> {
    let text = r.opt_str(key)?;
    match text.parse::<T>() {
        Ok(value) => Some(value),
        Err(err) => {
            r.problem(key, err.message);
            None
        }
    }
}

fn to_u32(r: &mut DictReader<'_>, key: &str, value: Option<u64>) -> Option<u32> {
    let v = value?;
    match u32::try_from(v) {
        Ok(x) => Some(x),
        Err(_) => {
            r.problem(key, format!("is too large, got {v}"));
            None
        }
    }
}

impl RiskConfig {
    /// Builds a config from a dictionary; missing keys take the defaults. Every problem is
    /// collected into one `ConfigError`.
    pub fn from_dict(value: &Value) -> VtResult<RiskConfig> {
        let empty = Map::new();
        let mut r = DictReader::new(value, &empty, "risk config");
        r.reject_unknown(&RISK_KEYS, &[], &[], "Spec 09, section 2");
        let d = RiskConfig::default();
        let position_mode = parse_enum::<PositionMode>(&mut r, "position_mode");
        let stop_execution = parse_enum::<StopExecution>(&mut r, "stop_execution");
        let atr_period = r.opt_u64("atr_stop_period");
        let atr_period = to_u32(&mut r, "atr_stop_period", atr_period);
        let holding = r.opt_u64("max_holding_bars");
        let holding = to_u32(&mut r, "max_holding_bars", holding);
        let cooldown = r.opt_u64("stop_cooldown_bars");
        let cooldown = to_u32(&mut r, "stop_cooldown_bars", cooldown);
        let config = RiskConfig {
            position_mode,
            max_gross_leverage: r
                .opt_f64("max_gross_leverage")
                .unwrap_or(d.max_gross_leverage),
            max_asset_weight: r.opt_f64("max_asset_weight"),
            max_sector_weight: r.opt_f64("max_sector_weight"),
            stop_loss_pct: r.opt_f64("stop_loss_pct"),
            take_profit_pct: r.opt_f64("take_profit_pct"),
            trailing_stop_pct: r.opt_f64("trailing_stop_pct"),
            atr_stop_mult: r.opt_f64("atr_stop_mult"),
            atr_stop_period: atr_period.unwrap_or(d.atr_stop_period),
            max_holding_bars: holding,
            stop_cooldown_bars: cooldown.unwrap_or(d.stop_cooldown_bars),
            stop_execution: stop_execution.unwrap_or(d.stop_execution),
            max_portfolio_dd_pct: r.opt_f64("max_portfolio_dd_pct"),
            daily_loss_limit_pct: r.opt_f64("daily_loss_limit_pct"),
        };
        let mut problems = std::mem::take(&mut r.problems);
        problems.extend(config.field_problems());
        if problems.is_empty() {
            Ok(config)
        } else {
            Err(VtError::config_problems("risk config", problems))
        }
    }

    /// JSON-safe dictionary with a stable key order (it is hashed).
    pub fn to_dict(&self) -> Value {
        serde_json::to_value(self).unwrap_or(Value::Null)
    }

    /// Checks the field rules that do not need a profile; returns one problem per bad field.
    pub fn field_problems(&self) -> Vec<Problem> {
        let mut problems = Vec::new();
        if !(self.max_gross_leverage.is_finite() && self.max_gross_leverage > 0.0) {
            problems.push((
                "max_gross_leverage".to_owned(),
                format!(
                    "must be > 0, got {}. Use 1.0 for no leverage.",
                    self.max_gross_leverage
                ),
            ));
        }
        for (name, value) in [
            ("stop_loss_pct", self.stop_loss_pct),
            ("take_profit_pct", self.take_profit_pct),
            ("trailing_stop_pct", self.trailing_stop_pct),
            ("max_portfolio_dd_pct", self.max_portfolio_dd_pct),
            ("daily_loss_limit_pct", self.daily_loss_limit_pct),
        ] {
            if let Some(v) = value {
                if !(v.is_finite() && v > 0.0 && v <= 1.0) {
                    problems.push((
                        name.to_owned(),
                        format!("must be in (0, 1] as a fraction (0.05 is 5%), got {v}"),
                    ));
                }
            }
        }
        for (name, value) in [
            ("max_asset_weight", self.max_asset_weight),
            ("max_sector_weight", self.max_sector_weight),
            ("atr_stop_mult", self.atr_stop_mult),
        ] {
            if let Some(v) = value {
                if !(v.is_finite() && v > 0.0) {
                    problems.push((name.to_owned(), format!("must be > 0, got {v}")));
                }
            }
        }
        if self.atr_stop_period == 0 {
            problems.push((
                "atr_stop_period".to_owned(),
                "must be >= 1 bar, got 0. An ATR needs at least one bar.".to_owned(),
            ));
        }
        if self.max_holding_bars == Some(0) {
            problems.push((
                "max_holding_bars".to_owned(),
                "must be >= 1 when set, got 0. Leave it unset to disable the time stop.".to_owned(),
            ));
        }
        problems
    }

    /// The position mode after the default is applied for `profile`.
    pub fn resolved_position_mode(&self, profile: &MarketProfile) -> PositionMode {
        self.position_mode.unwrap_or(if profile.allow_short {
            PositionMode::LongShort
        } else {
            PositionMode::LongOnly
        })
    }

    /// Full validation against the profile and the instruments table (Spec 09, section 2.1).
    pub fn validate(&self, profile: &MarketProfile, has_sector_column: bool) -> VtResult<()> {
        let mut problems = self.field_problems();
        if !profile.allow_short {
            if let Some(mode) = self.position_mode.filter(|m| *m != PositionMode::LongOnly) {
                problems.push((
                    "position_mode".to_owned(),
                    format!(
                        "profile {} does not allow short positions, so {mode} is not possible. \
                         Use LONG_ONLY or a profile with allow_short: true.",
                        profile.market_id
                    ),
                ));
            }
        }
        if self.max_gross_leverage > profile.max_leverage {
            problems.push((
                "max_gross_leverage".to_owned(),
                format!(
                    "{} is above the ceiling of profile {} ({}). Lower it or raise max_leverage in the profile.",
                    self.max_gross_leverage, profile.market_id, profile.max_leverage
                ),
            ));
        }
        if self.max_sector_weight.is_some() && !has_sector_column {
            problems.push((
                "max_sector_weight".to_owned(),
                "needs a 'sector' column in the instruments table. Pass --instruments PATH."
                    .to_owned(),
            ));
        }
        if problems.is_empty() {
            Ok(())
        } else {
            Err(VtError::config_problems("risk config", problems))
        }
    }

    /// True when any stop is enabled.
    pub fn has_stops(&self) -> bool {
        self.stop_loss_pct.is_some()
            || self.take_profit_pct.is_some()
            || self.trailing_stop_pct.is_some()
            || self.atr_stop_mult.is_some()
            || self.max_holding_bars.is_some()
    }

    /// True when any portfolio breaker is enabled.
    pub fn has_breakers(&self) -> bool {
        self.max_portfolio_dd_pct.is_some() || self.daily_loss_limit_pct.is_some()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::error::ErrorKind;
    use serde_json::json;

    fn spot() -> MarketProfile {
        MarketProfile::from_dict(&json!({
            "market_id": "binance_spot", "currency": "USDT", "timezone": "UTC",
            "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
            "allow_short": false, "lot_size": 0.00001, "taker_fee_bps": 10.0
        }))
        .unwrap()
    }

    fn shorting() -> MarketProfile {
        MarketProfile::from_dict(&json!({
            "market_id": "research", "currency": "USDT", "timezone": "UTC",
            "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
            "allow_short": true, "max_leverage": 2.0, "lot_size": 0.01, "taker_fee_bps": 10.0
        }))
        .unwrap()
    }

    #[test]
    fn defaults_only_apply_the_mandate() {
        let c = RiskConfig::default();
        assert_eq!(c.max_gross_leverage, 1.0);
        assert!(!c.has_stops() && !c.has_breakers());
        assert_eq!(c.stop_execution, StopExecution::Intrabar);
        assert_eq!(c.atr_stop_period, 14);
        assert_eq!(RiskConfig::from_dict(&json!({})).unwrap(), c);
        assert!(c.validate(&spot(), false).is_ok());
    }

    #[test]
    fn position_mode_default_follows_the_profile() {
        let c = RiskConfig::default();
        assert_eq!(c.resolved_position_mode(&spot()), PositionMode::LongOnly);
        assert_eq!(
            c.resolved_position_mode(&shorting()),
            PositionMode::LongShort
        );
        let explicit = RiskConfig {
            position_mode: Some(PositionMode::ShortOnly),
            ..c
        };
        assert_eq!(
            explicit.resolved_position_mode(&shorting()),
            PositionMode::ShortOnly
        );
    }

    #[test]
    fn spec_yaml_example_loads() {
        let c = RiskConfig::from_dict(&json!({
            "position_mode": "long_only", "max_gross_leverage": 1.0, "max_asset_weight": 0.10,
            "stop_loss_pct": 0.06, "trailing_stop_pct": 0.04, "max_portfolio_dd_pct": 0.12
        }))
        .unwrap();
        assert_eq!(c.position_mode, Some(PositionMode::LongOnly));
        assert!(c.has_stops() && c.has_breakers());
        assert!(c.validate(&spot(), false).is_ok());
    }

    #[test]
    fn percentages_must_be_in_zero_one() {
        for field in [
            "stop_loss_pct",
            "take_profit_pct",
            "trailing_stop_pct",
            "max_portfolio_dd_pct",
            "daily_loss_limit_pct",
        ] {
            for bad in [0.0, -0.1, 1.5] {
                let err = RiskConfig::from_dict(&json!({ field: bad })).unwrap_err();
                assert_eq!(err.kind, ErrorKind::Config);
                assert!(
                    err.problems.iter().any(|(f, _)| f == field),
                    "{field}={bad}"
                );
            }
            assert!(RiskConfig::from_dict(&json!({ field: 1.0 })).is_ok());
        }
    }

    #[test]
    fn other_field_rules() {
        let err = RiskConfig::from_dict(&json!({
            "max_gross_leverage": 0, "atr_stop_period": 0, "max_holding_bars": 0,
            "atr_stop_mult": -1, "max_asset_weight": 0, "stop_cooldown_bars": -2,
            "stop_execution": "SOMETIME", "position_mode": "sideways", "typo_field": 1
        }))
        .unwrap_err();
        let fields: Vec<_> = err.problems.iter().map(|(f, _)| f.as_str()).collect();
        for f in [
            "max_gross_leverage",
            "atr_stop_period",
            "max_holding_bars",
            "atr_stop_mult",
            "max_asset_weight",
            "stop_cooldown_bars",
            "stop_execution",
            "position_mode",
            "typo_field",
        ] {
            assert!(fields.contains(&f), "{f} in {fields:?}");
        }
    }

    #[test]
    fn profile_rules() {
        let long_short = RiskConfig {
            position_mode: Some(PositionMode::LongShort),
            ..Default::default()
        };
        let err = long_short.validate(&spot(), false).unwrap_err();
        assert!(err
            .message
            .contains("profile binance_spot does not allow short positions"));
        assert!(long_short.validate(&shorting(), false).is_ok());

        let leveraged = RiskConfig {
            max_gross_leverage: 3.0,
            ..Default::default()
        };
        let err = leveraged.validate(&shorting(), false).unwrap_err();
        assert!(err.message.contains("ceiling of profile research (2)"));

        let sector = RiskConfig {
            max_sector_weight: Some(0.3),
            ..Default::default()
        };
        assert!(sector
            .validate(&spot(), false)
            .unwrap_err()
            .message
            .contains("sector"));
        assert!(sector.validate(&spot(), true).is_ok());
    }

    #[test]
    fn round_trips_through_dict() {
        let c = RiskConfig {
            position_mode: Some(PositionMode::LongShortBalanced),
            max_gross_leverage: 2.0,
            max_asset_weight: Some(0.1),
            stop_loss_pct: Some(0.05),
            atr_stop_mult: Some(2.5),
            max_holding_bars: Some(30),
            stop_cooldown_bars: 3,
            stop_execution: StopExecution::NextBar,
            ..Default::default()
        };
        let again = RiskConfig::from_dict(&c.to_dict()).unwrap();
        assert_eq!(c, again);
        assert_eq!(c.to_dict().to_string(), again.to_dict().to_string());
    }
}
