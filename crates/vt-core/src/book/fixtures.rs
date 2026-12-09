//! Builders for the tests of books: small profiles, one-symbol panels and legs. Every number is
//! chosen so that the expected values are worked by hand in the test that uses them.

use std::collections::BTreeMap;

use polars::prelude::{DataFrame, NamedFrom, Series};
use serde_json::{json, Value};

use crate::book::check::check_book;
use crate::book::config::{BookConfig, HedgeRule, LegInput};
use crate::book::engine::run_book;
use crate::book::result::BookResult;
use crate::error::{Problem, VtResult};
use crate::panel::{datetime_series, parse_iso_utc};
use crate::profile::MarketProfile;
use crate::risk::config::RiskConfig;
use crate::rules::Instruments;
use crate::schema::{
    COL_CLOSE, COL_CONTRACT, COL_DATETIME, COL_HIGH, COL_LOW, COL_OPEN, COL_SYMBOL, COL_VOLUME,
};

/// The day of January 2026 that day 0 of a test is.
const FIRST_DAY: u32 = 5;

/// `2026-01-05` for day 0, `2026-01-06` for day 1, and so on.
pub(crate) fn date(day: u32) -> String {
    format!("2026-01-{:02}", FIRST_DAY + day)
}

/// `base` with the keys of `extra` set (a `null` removes the key).
pub(crate) fn merged(mut base: Value, extra: &Value) -> Value {
    if let (Some(map), Some(more)) = (base.as_object_mut(), extra.as_object()) {
        for (key, value) in more {
            if value.is_null() {
                map.remove(key);
            } else {
                map.insert(key.clone(), value.clone());
            }
        }
    }
    base
}

fn sessions(timezone: &str, session: &str) -> Value {
    json!({"timezone": timezone, "trading_sessions": [session], "weekmask": "1111111"})
}

fn make(base: Value, extra: &Value) -> MarketProfile {
    let value = merged(merged(base, &sessions("UTC", "09:00-15:00")), extra);
    MarketProfile::from_dict(&value).unwrap()
}

/// A `spot` profile in USD, no fee, whole units.
pub(crate) fn spot(extra: Value) -> MarketProfile {
    make(
        json!({"market_id": "t_spot", "currency": "USD", "trading_days_per_year": 365,
               "allow_short": false, "max_leverage": 1.0, "lot_size": 1, "min_notional": 0,
               "taker_fee_bps": 0, "maker_fee_bps": 0}),
        &extra,
    )
}

/// A `stock` profile in USD: 10 bps fee, 10 bps sell tax, settlement at T+2.
pub(crate) fn stock(extra: Value) -> MarketProfile {
    make(
        json!({"market_id": "t_stock", "kind": "stock", "currency": "USD",
               "trading_days_per_year": 365, "allow_short": false, "lot_size": 1,
               "min_notional": 0, "taker_fee_bps": 10, "settlement_days": 2,
               "sell_tax_bps": 10}),
        &extra,
    )
}

/// A `future` profile in USD: multiplier 10, 5 USD per contract, margins of 10 % and 5 %.
pub(crate) fn future(extra: Value) -> MarketProfile {
    make(
        json!({"market_id": "t_future", "kind": "future", "currency": "USD",
               "trading_days_per_year": 365, "allow_short": true, "max_leverage": 20,
               "lot_size": 1, "taker_fee_bps": 0, "fee_per_contract": 5,
               "contract_multiplier": 10, "initial_margin_pct": 0.1,
               "maintenance_margin_pct": 0.05, "at_expiry": "roll"}),
        &extra,
    )
}

/// One symbol's daily bars: `(day, open, close)`. The bar of a day ends at `end` (`HH:MM:SS`,
/// UTC) of that day. `contracts` gives the contract of each bar.
pub(crate) fn frame(
    symbol: &str,
    end: &str,
    bars: &[(u32, f64, f64)],
    contracts: Option<&[&str]>,
) -> DataFrame {
    let times: Vec<i64> = bars
        .iter()
        .map(|(day, _, _)| parse_iso_utc(&format!("{}T{end}Z", date(*day))).unwrap())
        .collect();
    let column = |f: fn(&(u32, f64, f64)) -> f64| -> Vec<f64> { bars.iter().map(f).collect() };
    let open = column(|b| b.1);
    let close = column(|b| b.2);
    let high: Vec<f64> = bars.iter().map(|b| b.1.max(b.2)).collect();
    let low: Vec<f64> = bars.iter().map(|b| b.1.min(b.2)).collect();
    let mut columns = vec![
        datetime_series(COL_DATETIME, times).unwrap().into(),
        Series::new(COL_SYMBOL.into(), vec![symbol; bars.len()]).into(),
        Series::new(COL_OPEN.into(), open).into(),
        Series::new(COL_HIGH.into(), high).into(),
        Series::new(COL_LOW.into(), low).into(),
        Series::new(COL_CLOSE.into(), close).into(),
        Series::new(COL_VOLUME.into(), vec![1.0e9; bars.len()]).into(),
    ];
    if let Some(contracts) = contracts {
        columns.push(Series::new(COL_CONTRACT.into(), contracts.to_vec()).into());
    }
    DataFrame::new(bars.len(), columns).unwrap()
}

/// Bars that stay at `price` on days `0..days`.
pub(crate) fn flat(price: f64, days: u32) -> Vec<(u32, f64, f64)> {
    (0..days).map(|d| (d, price, price)).collect()
}

/// A leg and everything it borrows.
pub(crate) struct TestLeg {
    pub id: String,
    pub profile: MarketProfile,
    pub panel: DataFrame,
    pub weights: Option<Vec<Option<f64>>>,
    pub hedge: Option<HedgeRule>,
    pub weight: f64,
    pub risk: RiskConfig,
    pub instruments: Instruments,
    pub sectors: BTreeMap<String, String>,
}

impl TestLeg {
    /// An alpha leg: one raw weight per bar of the panel.
    pub(crate) fn alpha(
        id: &str,
        profile: MarketProfile,
        panel: DataFrame,
        weights: &[f64],
        weight: f64,
    ) -> TestLeg {
        TestLeg {
            id: id.to_owned(),
            profile,
            panel,
            weights: Some(weights.iter().map(|w| Some(*w)).collect()),
            hedge: None,
            weight,
            risk: RiskConfig::default(),
            instruments: Instruments::new(),
            sectors: BTreeMap::new(),
        }
    }

    /// A hedge leg that hedges the alpha leg `base` with `ratio` on `symbol`.
    pub(crate) fn hedge(
        id: &str,
        profile: MarketProfile,
        panel: DataFrame,
        (base, ratio, symbol): (&str, f64, &str),
        weight: f64,
    ) -> TestLeg {
        TestLeg {
            weights: None,
            hedge: Some(HedgeRule {
                leg: base.to_owned(),
                ratio,
                symbol: symbol.to_owned(),
            }),
            ..TestLeg::alpha(id, profile, panel, &[], weight)
        }
    }

    /// The leg with the risk limits of `risk`.
    pub(crate) fn risk(mut self, risk: &Value) -> TestLeg {
        self.risk = RiskConfig::from_dict(risk).unwrap();
        self
    }

    pub(crate) fn input(&self) -> LegInput<'_> {
        LegInput {
            id: self.id.clone(),
            profile: &self.profile,
            panel: &self.panel,
            weights: self.weights.as_deref(),
            hedge: self.hedge.clone(),
            weight: self.weight,
            risk: &self.risk,
            instruments: &self.instruments,
            sectors: &self.sectors,
            dataset: None,
            alpha_name: None,
            params: None,
            data_fingerprint: None,
        }
    }
}

/// A book of 100 000 USD over the first `days` days of the fixtures that fills at the next open,
/// with no slippage, no cash buffer and a rebalance tolerance of 5 %; `extra` sets or removes
/// keys.
pub(crate) fn book(days: u32, extra: Value) -> BookConfig {
    let base = json!({
        "currency": "USD", "initial_cash": 100_000.0, "interval": "1d",
        "start": date(0), "end": date(days - 1), "fill_at": "NEXT_OPEN",
        "slippage_bps": 0.0, "cash_buffer_pct": 0.0, "rebalance_tolerance_pct": 0.05,
        "max_volume_pct": 1.0,
    });
    BookConfig::from_dict(&merged(base, &extra)).unwrap()
}

pub(crate) fn run(book: &BookConfig, legs: &[TestLeg]) -> VtResult<BookResult> {
    let inputs: Vec<LegInput<'_>> = legs.iter().map(TestLeg::input).collect();
    run_book(book, &inputs, None)
}

pub(crate) fn problems(book: &BookConfig, legs: &[TestLeg]) -> Vec<Problem> {
    let inputs: Vec<LegInput<'_>> = legs.iter().map(TestLeg::input).collect();
    check_book(book, &inputs)
}
