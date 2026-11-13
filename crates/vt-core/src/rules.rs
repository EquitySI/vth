//! Per-symbol size rules (Spec 08, section 2).
//!
//! The reconciler and the fill model read the quantity step, the minimum quantity and the minimum
//! order value of a symbol from here. An instruments row overrides the profile value; a missing
//! value falls back to the profile. The file loader lives in `vt-io`; this module only takes
//! values that are already in memory.

use std::collections::BTreeMap;

use polars::prelude::DataFrame;

use crate::error::{VtError, VtResult};
use crate::panel::{f64_values, symbol_values};
use crate::profile::MarketProfile;
use crate::schema::{COL_LOT_SIZE, COL_MIN_NOTIONAL, COL_MIN_QTY, COL_SYMBOL};

/// The size rules that apply to one symbol.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct TradingRules {
    /// Quantity step.
    pub lot_size: f64,
    /// Smallest quantity of one order (never below `lot_size`).
    pub min_qty: f64,
    /// Smallest order value in account currency.
    pub min_notional: f64,
}

/// One row of the instruments table: the optional overrides of one symbol.
#[derive(Debug, Clone, Copy, Default, PartialEq)]
pub struct InstrumentRules {
    /// Overrides the profile quantity step.
    pub lot_size: Option<f64>,
    /// Overrides the profile minimum quantity.
    pub min_qty: Option<f64>,
    /// Overrides the profile minimum order value.
    pub min_notional: Option<f64>,
}

/// Instruments table rows by symbol.
pub type Instruments = BTreeMap<String, InstrumentRules>;

/// Reads an instruments table (Spec 03, section 2): a `symbol` column and any of `lot_size`,
/// `min_qty` and `min_notional`. A null or missing value keeps the profile default. Returns
/// `DataError` when the `symbol` column is missing or not text.
pub fn instruments_from_frame(frame: &DataFrame) -> VtResult<Instruments> {
    let symbols = symbol_values(frame)?;
    let read = |name: &str| -> VtResult<Vec<Option<f64>>> {
        if frame.column(name).is_ok() {
            f64_values(frame, name)
        } else {
            Ok(vec![None; symbols.len()])
        }
    };
    let (lot, qty, notional) = (
        read(COL_LOT_SIZE)?,
        read(COL_MIN_QTY)?,
        read(COL_MIN_NOTIONAL)?,
    );
    let mut table = Instruments::new();
    for (i, symbol) in symbols.iter().enumerate() {
        let Some(symbol) = symbol else {
            return Err(VtError::data(format!(
                "null in column '{COL_SYMBOL}' of the instruments table at row {i}. \
                 Drop or fill the row."
            )));
        };
        let at = |column: &[Option<f64>]| column.get(i).copied().flatten();
        table.insert(
            symbol.clone(),
            InstrumentRules {
                lot_size: at(&lot),
                min_qty: at(&qty),
                min_notional: at(&notional),
            },
        );
    }
    Ok(table)
}

/// Looks up the [`TradingRules`] of a symbol: instruments row first, profile default second.
#[derive(Debug, Clone)]
pub struct SymbolRules {
    default: TradingRules,
    overrides: BTreeMap<String, InstrumentRules>,
}

fn positive(value: f64) -> bool {
    value.is_finite() && value > 0.0
}

fn check(symbol: &str, field: &str, value: Option<f64>) -> VtResult<()> {
    match value {
        Some(v) if !positive(v) => Err(VtError::data(format!(
            "instruments value {field} of '{symbol}' must be a positive number, got {v}. \
             Fix the row or leave it empty to use the profile value."
        ))
        .with_detail(COL_SYMBOL, symbol)
        .with_detail("column", field)),
        _ => Ok(()),
    }
}

impl SymbolRules {
    /// Rules with the profile values only.
    pub fn from_profile(profile: &MarketProfile) -> SymbolRules {
        SymbolRules {
            default: TradingRules {
                lot_size: profile.lot_size,
                min_qty: profile.min_qty.max(profile.lot_size),
                min_notional: profile.min_notional,
            },
            overrides: BTreeMap::new(),
        }
    }

    /// Rules with instruments overrides. Returns `DataError` for a non-positive override.
    pub fn new(profile: &MarketProfile, instruments: &Instruments) -> VtResult<SymbolRules> {
        let mut rules = SymbolRules::from_profile(profile);
        for (symbol, row) in instruments {
            check(symbol, "lot_size", row.lot_size)?;
            check(symbol, "min_qty", row.min_qty)?;
            check(symbol, "min_notional", row.min_notional)?;
        }
        rules.overrides = instruments.clone();
        Ok(rules)
    }

    /// The rules of `symbol`. `min_qty` is never below `lot_size`.
    pub fn get(&self, symbol: &str) -> TradingRules {
        let Some(row) = self.overrides.get(symbol) else {
            return self.default;
        };
        let lot_size = row.lot_size.unwrap_or(self.default.lot_size);
        TradingRules {
            lot_size,
            min_qty: row.min_qty.unwrap_or(self.default.min_qty).max(lot_size),
            min_notional: row.min_notional.unwrap_or(self.default.min_notional),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn profile(lot: f64, min_qty: f64, min_notional: f64) -> MarketProfile {
        MarketProfile::from_dict(&json!({
            "market_id": "t", "currency": "USDT", "timezone": "UTC",
            "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
            "allow_short": false, "lot_size": lot, "min_qty": min_qty,
            "min_notional": min_notional, "taker_fee_bps": 10.0
        }))
        .unwrap()
    }

    #[test]
    fn profile_values_apply_when_there_is_no_row() {
        let rules = SymbolRules::from_profile(&profile(0.01, 0.05, 5.0));
        let r = rules.get("ANY");
        assert_eq!((r.lot_size, r.min_qty, r.min_notional), (0.01, 0.05, 5.0));
    }

    #[test]
    fn min_qty_is_never_below_lot_size() {
        let mut table = Instruments::new();
        table.insert(
            "X".into(),
            InstrumentRules {
                lot_size: Some(0.1),
                min_qty: Some(0.01),
                min_notional: None,
            },
        );
        let rules = SymbolRules::new(&profile(0.01, 0.01, 5.0), &table).unwrap();
        assert_eq!(rules.get("X").min_qty, 0.1);
    }

    #[test]
    fn a_row_overrides_only_the_values_it_has() {
        let mut table = Instruments::new();
        table.insert(
            "BTC".into(),
            InstrumentRules {
                lot_size: Some(0.00001),
                min_qty: None,
                min_notional: Some(10.0),
            },
        );
        let rules = SymbolRules::new(&profile(0.01, 0.01, 5.0), &table).unwrap();
        let btc = rules.get("BTC");
        assert_eq!(btc.lot_size, 0.00001);
        assert_eq!(btc.min_qty, 0.01);
        assert_eq!(btc.min_notional, 10.0);
        assert_eq!(rules.get("ETH").lot_size, 0.01);
    }

    #[test]
    fn a_non_positive_override_is_rejected() {
        let mut table = Instruments::new();
        table.insert(
            "BTC".into(),
            InstrumentRules {
                lot_size: Some(-1.0),
                ..InstrumentRules::default()
            },
        );
        let err = SymbolRules::new(&profile(0.01, 0.01, 5.0), &table).unwrap_err();
        assert!(err.message.contains("BTC"));
    }

    #[test]
    fn an_instruments_frame_becomes_a_table_with_nulls_as_defaults() {
        use polars::prelude::{NamedFrom, Series};
        let frame = DataFrame::new(
            2,
            vec![
                Series::new("symbol".into(), ["BTC", "ETH"]).into(),
                Series::new("lot_size".into(), [Some(0.00001), None]).into(),
                Series::new("min_notional".into(), [Some(10.0), Some(20.0)]).into(),
            ],
        )
        .unwrap();
        let table = instruments_from_frame(&frame).unwrap();
        let rules = SymbolRules::new(&profile(0.01, 0.01, 5.0), &table).unwrap();
        assert_eq!(rules.get("BTC").lot_size, 0.00001);
        assert_eq!(rules.get("BTC").min_notional, 10.0);
        assert_eq!(rules.get("ETH").lot_size, 0.01);
        assert_eq!(rules.get("ETH").min_notional, 20.0);
    }
}
