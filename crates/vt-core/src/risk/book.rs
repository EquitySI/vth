//! `BookRisk`: the limits of a book on all its legs together (Spec 09, section 12).
//!
//! A leg keeps its own [`RiskConfig`](crate::risk::config::RiskConfig); the book adds a limit on
//! the net and the gross exposure of every leg together, and a drawdown breaker on the book
//! equity. Both levels apply and the stricter wins: the book never relaxes a leg limit.
//! [`book_scale`] and [`BookBreaker`] are pure rules; the book loop drives them.

use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};

use crate::dict::DictReader;
use crate::error::{Problem, VtError, VtResult};

/// All keys a book risk configuration accepts.
pub const BOOK_RISK_KEYS: [&str; 3] =
    ["max_net_exposure", "max_gross_leverage", "max_drawdown_pct"];

/// Relative slack before a limit counts as exceeded, so a book that sits exactly on a limit is
/// not rescaled by rounding noise.
const LIMIT_SLACK: f64 = 1e-12;

/// The limits of a book. Every limit is off when `None`.
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct BookRisk {
    /// `abs(sum of the legs' signed exposure) / book equity` at most this (`>= 0`).
    pub max_net_exposure: Option<f64>,
    /// `sum of the legs' gross exposure / book equity` at most this (`> 0`).
    pub max_gross_leverage: Option<f64>,
    /// Book drawdown from its peak that flattens every leg and halts the book (`> 0`, `< 1`).
    pub max_drawdown_pct: Option<f64>,
}

impl BookRisk {
    /// Builds the limits from a dictionary; missing keys are off. Every problem is returned.
    pub fn from_dict(value: &Value) -> Result<BookRisk, Vec<Problem>> {
        let empty = Map::new();
        let mut r = DictReader::new(value, &empty, "book risk");
        r.reject_unknown(&BOOK_RISK_KEYS, &[], &[], "Spec 09, section 12.2");
        let risk = BookRisk {
            max_net_exposure: r.opt_f64("max_net_exposure"),
            max_gross_leverage: r.opt_f64("max_gross_leverage"),
            max_drawdown_pct: r.opt_f64("max_drawdown_pct"),
        };
        let mut problems = std::mem::take(&mut r.problems);
        problems.extend(risk.field_problems());
        if problems.is_empty() {
            Ok(risk)
        } else {
            Err(problems)
        }
    }

    /// Like [`BookRisk::from_dict`], as one `ConfigError`.
    pub fn parse(value: &Value) -> VtResult<BookRisk> {
        BookRisk::from_dict(value)
            .map_err(|problems| VtError::config_problems("book risk", problems))
    }

    /// One problem per field that breaks its rule.
    pub fn field_problems(&self) -> Vec<Problem> {
        let mut problems = Vec::new();
        if let Some(v) = self
            .max_net_exposure
            .filter(|v| !(v.is_finite() && *v >= 0.0))
        {
            problems.push((
                "max_net_exposure".to_owned(),
                format!("must be >= 0, got {v}"),
            ));
        }
        if let Some(v) = self
            .max_gross_leverage
            .filter(|v| !(v.is_finite() && *v > 0.0))
        {
            problems.push((
                "max_gross_leverage".to_owned(),
                format!("must be > 0, got {v}"),
            ));
        }
        if let Some(v) = self
            .max_drawdown_pct
            .filter(|v| !(v.is_finite() && *v > 0.0 && *v < 1.0))
        {
            problems.push((
                "max_drawdown_pct".to_owned(),
                format!("must be above 0 and below 1 as a fraction (0.25 is 25%), got {v}"),
            ));
        }
        problems
    }

    /// JSON-safe dictionary.
    pub fn to_dict(&self) -> Value {
        serde_json::to_value(self).unwrap_or(Value::Null)
    }
}

/// The factor `f` that the book check of Spec 09, section 12.3 multiplies every alpha leg's
/// weights by: `min(1, max_gross_leverage / G, max_net_exposure / N)`, where `G` is `gross` and
/// `N` is `abs(net)`, each over `equity`; a limit that is `None` is left out. It never scales up.
/// `gross` and `net` are exposures in the book currency, `equity` the book equity; a book with no
/// equity left gets `0.0` when it has any exposure and a limit.
pub fn book_scale(risk: &BookRisk, gross: f64, net: f64, equity: f64) -> f64 {
    let net = net.abs();
    let mut factor = 1.0_f64;
    for (limit, exposure) in [
        (risk.max_gross_leverage, gross),
        (risk.max_net_exposure, net),
    ] {
        let Some(limit) = limit else {
            continue;
        };
        if exposure <= 0.0 {
            continue;
        }
        if equity <= 0.0 {
            return 0.0;
        }
        let share = exposure / equity;
        if share > limit * (1.0 + LIMIT_SLACK) {
            factor = factor.min(limit / share);
        }
    }
    factor
}

/// The drawdown breaker of the book (Spec 09, section 12.4): once the equity of a book row is
/// `max_drawdown_pct` below its peak the book is halted, and it stays halted for the run.
#[derive(Debug, Clone, PartialEq)]
pub struct BookBreaker {
    peak: f64,
    halted: bool,
}

/// A trigger of the book breaker.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct BookTrigger {
    /// The drawdown measured.
    pub value: f64,
    /// The limit it reached.
    pub limit: f64,
}

impl BookBreaker {
    /// A breaker for a book that starts with `initial_cash`.
    pub fn new(initial_cash: f64) -> BookBreaker {
        BookBreaker {
            peak: initial_cash,
            halted: false,
        }
    }

    /// True once the breaker has fired.
    pub fn halted(&self) -> bool {
        self.halted
    }

    /// Evaluates a book row. Returns the trigger on the row that halts the book.
    pub fn on_row(&mut self, risk: &BookRisk, equity: f64) -> Option<BookTrigger> {
        self.peak = self.peak.max(equity);
        if self.halted || self.peak <= 0.0 {
            return None;
        }
        let limit = risk.max_drawdown_pct?;
        let value = (self.peak - equity) / self.peak;
        if value >= limit {
            self.halted = true;
            return Some(BookTrigger { value, limit });
        }
        None
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn risk(net: Option<f64>, gross: Option<f64>) -> BookRisk {
        BookRisk {
            max_net_exposure: net,
            max_gross_leverage: gross,
            max_drawdown_pct: None,
        }
    }

    #[test]
    fn a_book_inside_its_limits_is_not_scaled() {
        let r = risk(Some(0.3), Some(2.0));
        assert_eq!(book_scale(&r, 1.5e9, 0.2e9, 1e9), 1.0);
        assert_eq!(book_scale(&BookRisk::default(), 9e9, 9e9, 1e9), 1.0);
    }

    #[test]
    fn the_stricter_of_the_net_and_the_gross_limit_sets_the_factor() {
        let r = risk(Some(0.3), Some(2.0));
        // Gross 2.5 against 2.0: 0.8. Net 0.3 inside its limit.
        assert!((book_scale(&r, 2.5e9, 0.3e9, 1e9) - 0.8).abs() < 1e-12);
        // Net 0.6 against 0.3: 0.5, stricter than the gross factor 2.0 / 1.9 > 1.
        assert!((book_scale(&r, 1.9e9, -0.6e9, 1e9) - 0.5).abs() < 1e-12);
        // Both over: the smaller factor wins.
        assert!((book_scale(&r, 4.0e9, 0.6e9, 1e9) - 0.5).abs() < 1e-12);
    }

    #[test]
    fn the_book_never_scales_up_and_a_zero_net_limit_flattens() {
        let r = risk(Some(0.0), None);
        assert_eq!(book_scale(&r, 1e9, 0.0, 1e9), 1.0);
        assert_eq!(book_scale(&r, 1e9, 1.0, 1e9), 0.0);
        let r = risk(None, Some(5.0));
        assert_eq!(book_scale(&r, 1e9, 1e9, 1e9), 1.0);
    }

    #[test]
    fn a_book_with_no_equity_and_exposure_is_flattened() {
        let r = risk(None, Some(1.0));
        assert_eq!(book_scale(&r, 1e6, 1e6, 0.0), 0.0);
        assert_eq!(book_scale(&r, 0.0, 0.0, 0.0), 1.0);
    }

    #[test]
    fn the_drawdown_breaker_halts_at_the_limit_and_stays_halted() {
        // Spec 09 W9: peak 100, equity 84.9, limit 0.15.
        let r = BookRisk {
            max_drawdown_pct: Some(0.15),
            ..BookRisk::default()
        };
        let mut b = BookBreaker::new(100.0);
        assert_eq!(b.on_row(&r, 90.0), None);
        let trigger = b.on_row(&r, 84.9).unwrap();
        assert!((trigger.value - 0.151).abs() < 1e-12);
        assert_eq!(trigger.limit, 0.15);
        assert!(b.halted());
        assert_eq!(b.on_row(&r, 50.0), None);
        assert_eq!(
            BookBreaker::new(100.0).on_row(&BookRisk::default(), 1.0),
            None
        );
    }

    #[test]
    fn every_bad_field_is_listed_at_once() {
        let problems = BookRisk::from_dict(&json!({
            "max_net_exposure": -1.0, "max_gross_leverage": 0.0, "max_drawdown_pct": 1.0,
            "stop": 3
        }))
        .unwrap_err();
        let fields: Vec<&str> = problems.iter().map(|(f, _)| f.as_str()).collect();
        assert_eq!(
            fields,
            [
                "stop",
                "max_net_exposure",
                "max_gross_leverage",
                "max_drawdown_pct"
            ]
        );
        assert!(BookRisk::from_dict(&json!({}))
            .unwrap()
            .max_drawdown_pct
            .is_none());
    }
}
