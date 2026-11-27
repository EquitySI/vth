//! Selections: which bars of the store a caller means (Spec 27, section 6a).
//!
//! Fields narrow the selection (AND); the values of one field widen it (OR). A selection is
//! turned into one Polars predicate that is applied to each partition as it is read.

use polars::prelude::{col, lit, DataType, Expr, Schema};
use vt_core::error::{VtError, VtResult};
use vt_core::panel::parse_iso_utc;

/// A filter value.
#[derive(Debug, Clone, PartialEq)]
pub enum Value {
    /// No value (for `is_null`).
    Null,
    /// A number.
    Num(f64),
    /// Text (also an ISO datetime for a datetime column).
    Text(String),
    /// A list (for `in`, `not_in`, `between`).
    List(Vec<Value>),
}

/// A comparison on one column.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Op {
    /// Equal.
    Eq,
    /// Not equal.
    Ne,
    /// Greater.
    Gt,
    /// Greater or equal.
    Ge,
    /// Less.
    Lt,
    /// Less or equal.
    Le,
    /// In a list.
    In,
    /// Not in a list.
    NotIn,
    /// Between two values, both included.
    Between,
    /// Text contains.
    Contains,
    /// Text starts with.
    StartsWith,
    /// Is null.
    IsNull,
    /// Is not null.
    NotNull,
}

impl Op {
    /// The operator named `name` (`eq`, `ne`, `gt`, `ge`, `lt`, `le`, `in`, `not_in`, `between`,
    /// `contains`, `starts_with`, `is_null`, `not_null`).
    pub fn parse(name: &str) -> VtResult<Op> {
        Ok(match name {
            "eq" => Op::Eq,
            "ne" => Op::Ne,
            "gt" => Op::Gt,
            "ge" => Op::Ge,
            "lt" => Op::Lt,
            "le" => Op::Le,
            "in" => Op::In,
            "not_in" => Op::NotIn,
            "between" => Op::Between,
            "contains" => Op::Contains,
            "starts_with" => Op::StartsWith,
            "is_null" => Op::IsNull,
            "not_null" => Op::NotNull,
            other => {
                return Err(VtError::config(format!(
                    "filter operator '{other}' is unknown. Use eq, ne, gt, ge, lt, le, in, not_in, \
                     between, contains, starts_with, is_null or not_null."
                )))
            }
        })
    }
}

/// One filter on any column.
#[derive(Debug, Clone)]
pub struct Filter {
    /// The column name.
    pub column: String,
    /// The operator.
    pub op: Op,
    /// The value (a list for `in`, `not_in`, `between`).
    pub value: Value,
}

/// Which bars of the store.
#[derive(Debug, Clone, Default)]
pub struct Selection {
    /// Vendor symbols or instrument names (a symbol matches every market that lists it).
    pub symbols: Vec<String>,
    /// Exact instrument (panel) names.
    pub instruments: Vec<String>,
    /// Markets.
    pub markets: Vec<String>,
    /// Sources.
    pub sources: Vec<String>,
    /// One bar size (`1m` or `1d`); both when `None`.
    pub interval: Option<String>,
    /// First bar end, UTC nanoseconds, included.
    pub start: Option<i64>,
    /// Last bar end, UTC nanoseconds, included.
    pub end: Option<i64>,
    /// Filters on any column.
    pub filters: Vec<Filter>,
}

/// The names a selector value matches: itself as written (`kPEPE.PERP`, a base58 pool) and its
/// upper case, the spelling tickers are stored in (`btcusdt` finds `BTCUSDT`).
fn spellings(values: &[String]) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    for value in values {
        let value = value.trim();
        if value.is_empty() {
            continue;
        }
        for spelling in [value.to_owned(), value.to_uppercase()] {
            if !out.contains(&spelling) {
                out.push(spelling);
            }
        }
    }
    out
}

fn any_of(column: &str, values: &[String]) -> Option<Expr> {
    values
        .iter()
        .map(|v| col(column).eq(lit(v.clone())))
        .reduce(|a, b| a.or(b))
}

impl Selection {
    /// Whether nothing narrows the selection (used to refuse a delete of everything).
    pub fn is_unrestricted(&self) -> bool {
        self.symbols.is_empty()
            && self.instruments.is_empty()
            && self.markets.is_empty()
            && self.sources.is_empty()
            && self.interval.is_none()
            && self.filters.is_empty()
    }

    /// The predicate of this selection on a frame of `schema`, or `None` when it keeps all rows.
    pub fn predicate(&self, schema: &Schema) -> VtResult<Option<Expr>> {
        let mut parts: Vec<Expr> = Vec::new();
        let symbols = spellings(&self.symbols);
        if let (Some(a), Some(b)) = (any_of("instrument", &symbols), any_of("symbol", &symbols)) {
            parts.push(a.or(b));
        }
        if let Some(e) = any_of("instrument", &spellings(&self.instruments)) {
            parts.push(e);
        }
        if let Some(e) = any_of("market", &self.markets) {
            parts.push(e);
        }
        if let Some(e) = any_of("source", &self.sources) {
            parts.push(e);
        }
        if let Some(interval) = &self.interval {
            parts.push(col("interval").eq(lit(interval.clone())));
        }
        if let Some(start) = self.start {
            parts.push(col("datetime").cast(DataType::Int64).gt_eq(lit(start)));
        }
        if let Some(end) = self.end {
            parts.push(col("datetime").cast(DataType::Int64).lt_eq(lit(end)));
        }
        for filter in &self.filters {
            parts.push(filter.expr(schema)?);
        }
        Ok(parts.into_iter().reduce(|a, b| a.and(b)))
    }
}

impl Filter {
    fn expr(&self, schema: &Schema) -> VtResult<Expr> {
        let Some(dtype) = schema.get(self.column.as_str()) else {
            let known: Vec<&str> = schema.iter_names().map(|n| n.as_str()).collect();
            return Err(VtError::config(format!(
                "filter column '{}' does not exist; the columns are {}. Check the spelling.",
                self.column,
                known.join(", ")
            )));
        };
        let numeric = dtype.is_primitive_numeric();
        let datetime = matches!(dtype, DataType::Datetime(..));
        let base = if numeric {
            col(self.column.as_str()).cast(DataType::Float64)
        } else if datetime {
            col(self.column.as_str()).cast(DataType::Int64)
        } else {
            col(self.column.as_str())
        };
        let one = |value: &Value| -> VtResult<Expr> {
            let bad = |what: &str| {
                VtError::config(format!(
                    "filter on '{}' needs {what}, got {value:?}. Fix the value.",
                    self.column
                ))
            };
            match value {
                Value::Num(n) if numeric => Ok(lit(*n)),
                Value::Num(n) if datetime => Ok(lit(*n as i64)),
                Value::Num(n) => Ok(lit(n.to_string())),
                Value::Text(t) if numeric => t
                    .trim()
                    .parse::<f64>()
                    .map(lit)
                    .map_err(|_| bad("a number")),
                Value::Text(t) if datetime => parse_iso_utc(t)
                    .map(lit)
                    .ok_or_else(|| bad("an ISO datetime such as 2024-03-01T00:00:00Z")),
                Value::Text(t) => Ok(lit(t.clone())),
                Value::Null | Value::List(_) => Err(bad("a single value")),
            }
        };
        let items = |value: &Value| -> VtResult<Vec<Expr>> {
            match value {
                Value::List(list) => list.iter().map(one).collect(),
                other => Ok(vec![one(other)?]),
            }
        };
        let any = |exprs: Vec<Expr>| -> Expr {
            exprs
                .into_iter()
                .map(|e| base.clone().eq(e))
                .reduce(|a, b| a.or(b))
                .unwrap_or_else(|| lit(false))
        };
        Ok(match self.op {
            Op::Eq => base.eq(one(&self.value)?),
            Op::Ne => base.neq(one(&self.value)?),
            Op::Gt => base.gt(one(&self.value)?),
            Op::Ge => base.gt_eq(one(&self.value)?),
            Op::Lt => base.lt(one(&self.value)?),
            Op::Le => base.lt_eq(one(&self.value)?),
            Op::In => any(items(&self.value)?),
            Op::NotIn => any(items(&self.value)?).not(),
            Op::Between => {
                let bounds = items(&self.value)?;
                let (Some(lo), Some(hi)) = (bounds.first(), bounds.get(1)) else {
                    return Err(VtError::config(format!(
                        "filter 'between' on '{}' needs two values [low, high].",
                        self.column
                    )));
                };
                base.clone().gt_eq(lo.clone()).and(base.lt_eq(hi.clone()))
            }
            Op::Contains => base.str().contains_literal(one(&self.value)?),
            Op::StartsWith => base.str().starts_with(one(&self.value)?),
            Op::IsNull => base.is_null(),
            Op::NotNull => base.is_not_null(),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::store::{BarMeta, Store};
    use polars::prelude::{Column, DataFrame, IntoLazy};
    use tempfile::TempDir;
    use vt_core::panel::datetime_series;

    const POOL: &str = "solana:Czfq3xZZDmsdGdUyrNLtRhGc47cXcZtLG4crryfu44zE";
    const EVM: &str = "eth:0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640";

    /// `(instrument, symbol)` pairs as the store holds them.
    const STORED: [(&str, &str); 5] = [
        ("kPEPE.PERP", "kPEPE"),
        ("BTCUSDT.PERP", "BTCUSDT"),
        ("KPEPE_HL", "KPEPE_HL"),
        (POOL, POOL),
        (EVM, EVM),
    ];

    fn kept_from(rows: &[(&str, &str)], selection: &Selection) -> Vec<String> {
        let frame = DataFrame::new(
            rows.len(),
            vec![
                Column::new(
                    "instrument".into(),
                    rows.iter().map(|r| r.0).collect::<Vec<_>>(),
                ),
                Column::new(
                    "symbol".into(),
                    rows.iter().map(|r| r.1).collect::<Vec<_>>(),
                ),
            ],
        )
        .unwrap();
        let predicate = selection.predicate(frame.schema()).unwrap().unwrap();
        let out = frame.lazy().filter(predicate).collect().unwrap();
        out.column("instrument")
            .unwrap()
            .str()
            .unwrap()
            .iter()
            .flatten()
            .map(str::to_owned)
            .collect()
    }

    fn kept(selection: &Selection) -> Vec<String> {
        kept_from(&STORED, selection)
    }

    fn by(symbols: &[&str], instruments: &[&str]) -> Selection {
        Selection {
            symbols: symbols.iter().map(|s| (*s).to_owned()).collect(),
            instruments: instruments.iter().map(|s| (*s).to_owned()).collect(),
            ..Selection::default()
        }
    }

    #[test]
    fn instruments_match_as_written() {
        assert_eq!(kept(&by(&[], &["kPEPE.PERP"])), ["kPEPE.PERP"]);
        assert_eq!(kept(&by(&[], &[&format!(" {POOL} ")])), [POOL]);
        assert_eq!(kept(&by(&[], &[EVM])), [EVM]);
        assert_eq!(kept(&by(&[], &["KPEPE_HL"])), ["KPEPE_HL"]);
    }

    #[test]
    fn symbols_match_the_symbol_or_the_instrument_as_written() {
        assert_eq!(kept(&by(&["kPEPE"], &[])), ["kPEPE.PERP"]);
        assert_eq!(kept(&by(&["kPEPE.PERP"], &[])), ["kPEPE.PERP"]);
        assert_eq!(kept(&by(&[POOL], &[])), [POOL]);
    }

    #[test]
    fn tickers_stored_in_capitals_match_in_any_case() {
        assert_eq!(kept(&by(&[], &["btcusdt.perp"])), ["BTCUSDT.PERP"]);
        assert_eq!(kept(&by(&[], &["BtcUsdt.Perp"])), ["BTCUSDT.PERP"]);
        assert_eq!(kept(&by(&["btcusdt"], &[])), ["BTCUSDT.PERP"]);
        assert_eq!(kept(&by(&[], &["kpepe_hl"])), ["KPEPE_HL"]);
    }

    #[test]
    fn a_mixed_case_name_in_another_case_matches_nothing() {
        assert!(kept(&by(&[], &["kpepe.perp"])).is_empty());
        assert!(kept(&by(&[], &["KPEPE.PERP"])).is_empty());
        assert!(kept(&by(&["KPEPE"], &[])).is_empty());
        assert!(kept(&by(&[], &[&POOL.to_lowercase()])).is_empty());
        assert!(kept(&by(&[], &[&EVM.to_uppercase()])).is_empty());
        assert!(kept(&by(&[], &["NOPE"])).is_empty());
    }

    #[test]
    fn with_both_spellings_stored_the_capitals_match_only_themselves() {
        let rows = [("kPEPE.PERP", "kPEPE"), ("KPEPE.PERP", "KPEPE")];
        assert_eq!(kept_from(&rows, &by(&[], &["KPEPE.PERP"])), ["KPEPE.PERP"]);
        assert_eq!(kept_from(&rows, &by(&["KPEPE"], &[])), ["KPEPE.PERP"]);
        // the old rule (upper case) is kept, so the mixed spelling also finds the capitals
        assert_eq!(
            kept_from(&rows, &by(&[], &["kPEPE.PERP"])),
            ["kPEPE.PERP", "KPEPE.PERP"]
        );
    }

    #[test]
    fn several_values_widen_and_blank_values_are_ignored() {
        assert_eq!(
            kept(&by(&[], &["kPEPE.PERP", "btcusdt.perp", "  "])),
            ["kPEPE.PERP", "BTCUSDT.PERP"]
        );
        assert_eq!(kept(&by(&["kPEPE"], &["KPEPE_HL"])), Vec::<String>::new());
    }

    fn bars(symbol: &str) -> DataFrame {
        let ends: Vec<i64> = (1..=3)
            .map(|i| 1_794_787_200_000_000_000 + i * 60_000_000_000)
            .collect();
        let n = ends.len();
        DataFrame::new(
            n,
            vec![
                datetime_series("datetime", ends).unwrap().into(),
                Column::new("symbol".into(), vec![symbol.to_owned(); n]),
                Column::new("open".into(), vec![1.0; n]),
                Column::new("high".into(), vec![2.0; n]),
                Column::new("low".into(), vec![0.5; n]),
                Column::new("close".into(), vec![1.5; n]),
                Column::new("volume".into(), vec![10.0; n]),
            ],
        )
        .unwrap()
    }

    #[test]
    fn a_delete_removes_only_the_names_it_matches() {
        let dir = TempDir::new().unwrap();
        let store = Store::open(dir.path());
        for name in ["kPEPE.PERP", "BTCUSDT", EVM] {
            let meta = BarMeta {
                source: "test".into(),
                market: "crypto".into(),
                interval: "1m".into(),
                suffix: String::new(),
                scale: None,
            };
            store.ingest(&bars(name), &meta).unwrap();
        }
        assert_eq!(store.remove(&by(&[], &["kpepe.perp"])).unwrap(), 0);
        assert_eq!(store.remove(&by(&[], &["kPEPE.PERP"])).unwrap(), 3);
        assert_eq!(store.remove(&by(&["btcusdt"], &[])).unwrap(), 3);
        let left = store.select(&Selection::default()).unwrap();
        let names: Vec<&str> = left
            .column("instrument")
            .unwrap()
            .str()
            .unwrap()
            .iter()
            .flatten()
            .collect();
        assert_eq!(names, [EVM, EVM, EVM]);
    }
}
