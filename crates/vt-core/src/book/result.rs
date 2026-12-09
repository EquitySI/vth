//! The result of a book run (Spec 10, section 13.6).
//!
//! A [`BookResult`] holds the book's rows, its metrics and events, and one
//! [`BacktestResult`] per leg, built exactly as a backtest of that leg alone builds it. The
//! `summary_dict` is the shape of the section 13.6 interface `BookResult`.

use serde_json::{json, Map, Value};

use crate::book::check::CommonDay;
use crate::book::config::{BookConfig, HedgeRule};
use crate::book::engine::{book_metrics, days_per_year};
use crate::metrics::Metrics;
use crate::panel::format_ns;
use crate::profile::{AtExpiry, ProfileKind};
use crate::schema::{COL_DATETIME, COL_SYMBOL};
use crate::sim::result::{equity_columns_of, number, BacktestResult, Columns, EquityRow};
use crate::types::FillAt;

use crate::book::hedge::RatioStats;

/// One leg of a finished book.
#[derive(Debug, Clone, PartialEq)]
pub struct LegResult {
    /// The leg id.
    pub id: String,
    /// The kind of the leg's profile.
    pub kind: ProfileKind,
    /// The leg's share of the book's cash.
    pub weight: f64,
    /// The dataset id, when the caller named it.
    pub dataset: Option<String>,
    /// The hedge rule of a hedge leg.
    pub hedge: Option<HedgeRule>,
    /// The realized hedge ratios of a hedge leg.
    pub hedge_ratio: Option<RatioStats>,
    /// Trading days the leg ran (its own days between the book's dates).
    pub days: usize,
    /// Fills of the leg, rolls included.
    pub fills: usize,
    /// The leg as a backtest of its own: tables, metrics, diagnostics, events.
    pub result: BacktestResult,
}

/// A finished book.
#[derive(Debug, Clone, PartialEq)]
pub struct BookResult {
    /// The settings that produced the run.
    pub config: BookConfig,
    /// One row per common open day: the sum of the legs at their marks of that day.
    pub equity: Vec<EquityRow>,
    /// The legs, in the order of the book.
    pub legs: Vec<LegResult>,
    /// Spec 10, section 5 on the book rows.
    pub metrics: Metrics,
    /// The book's own events: the book check and the book breaker.
    pub events: Vec<Value>,
    /// Common open days the book decided on.
    pub common_days: usize,
    /// Common open days per year, measured over the run.
    pub days_per_year: u32,
}

impl BookResult {
    pub(crate) fn new(
        config: &BookConfig,
        common: &[CommonDay],
        equity: Vec<EquityRow>,
        legs: Vec<LegResult>,
        events: Vec<Value>,
    ) -> BookResult {
        let per_year = days_per_year(common);
        BookResult {
            metrics: book_metrics(config, &equity, &legs, per_year),
            config: config.clone(),
            equity,
            legs,
            events,
            common_days: common.len(),
            days_per_year: per_year,
        }
    }

    /// The leg with `id`.
    pub fn leg(&self, id: &str) -> Option<&LegResult> {
        self.legs.iter().find(|leg| leg.id == id)
    }

    /// The book rows as columns in table order.
    pub fn equity_columns(&self) -> Columns {
        equity_columns_of(&self.equity)
    }

    /// The assumptions the numbers rest on, one sentence per line.
    pub fn assumptions(&self) -> Vec<String> {
        let fill = match self.config.settings.fill_at {
            FillAt::NextOpen => "next open",
            FillAt::NextClose => "next close",
        };
        let mut lines = vec![format!(
            "book of {} leg{} in {}; decisions on {} common open days; fills at each leg's {fill}",
            self.legs.len(),
            if self.legs.len() == 1 { "" } else { "s" },
            self.config.currency,
            self.common_days
        )];
        lines.extend(self.legs.iter().map(leg_assumption));
        let risk = &self.config.risk;
        let limits: Vec<String> = [
            ("max net exposure", risk.max_net_exposure),
            ("max gross leverage", risk.max_gross_leverage),
            ("max drawdown", risk.max_drawdown_pct),
        ]
        .into_iter()
        .filter_map(|(name, value)| value.map(|v| format!("{name} {v}")))
        .collect();
        if !limits.is_empty() {
            lines.push(format!("book risk: {}", limits.join(", ")));
        }
        lines.push(
            "no currency conversion, no cash between legs, no benchmark, no funding or financing"
                .to_owned(),
        );
        lines
    }

    /// The book as the `BookResult` interface of Spec 10, section 13.6.
    pub fn summary_dict(&self) -> Value {
        json!({
            "currency": self.config.currency,
            "common_days": self.common_days,
            "days_per_year": self.days_per_year,
            "metrics": self.metrics.to_dict(),
            "events": events_dict(&self.events),
            "legs": self.legs.iter().map(leg_dict).collect::<Vec<Value>>(),
            "assumptions": self.assumptions(),
        })
    }

    /// A short text report: the book line, one line per leg, then the assumptions.
    pub fn summary(&self) -> String {
        let mut lines = vec!["Book summary".to_owned()];
        if let (Some(first), Some(last)) = (self.equity.first(), self.equity.last()) {
            lines.push(format!(
                "Period: {} to {} ({} common open days)",
                format_ns(first.datetime),
                format_ns(last.datetime),
                self.common_days
            ));
            lines.push(format!(
                "Equity: {:.2} -> {:.2} {}",
                self.config.initial_cash, last.equity, self.config.currency
            ));
        }
        for (key, value) in self.metrics.iter() {
            let shown = value.map_or("n/a".to_owned(), |v| format!("{v:.4}"));
            lines.push(format!("  {key:<20} {shown}"));
        }
        lines.push(String::new());
        for leg in &self.legs {
            let end = leg.result.equity.last().map_or(0.0, |row| row.equity);
            lines.push(format!(
                "Leg {} ({}, {}): {} days, {} fills, equity {:.2} -> {:.2}",
                leg.id,
                kind_name(leg.kind),
                leg.result.profile.market_id,
                leg.days,
                leg.fills,
                leg.result.config.initial_cash,
                end
            ));
        }
        lines.push(String::new());
        lines.extend(self.assumptions());
        lines.join("\n")
    }
}

/// The kind as the profile files and the interface spell it.
pub fn kind_name(kind: ProfileKind) -> &'static str {
    match kind {
        ProfileKind::Spot => "spot",
        ProfileKind::Stock => "stock",
        ProfileKind::Future => "future",
    }
}

fn side(leg: &LegResult) -> &'static str {
    if leg.result.profile.allow_short {
        "long/short"
    } else {
        "long only"
    }
}

fn leg_assumption(leg: &LegResult) -> String {
    let profile = &leg.result.profile;
    match profile.kind {
        ProfileKind::Spot => format!(
            "{}: instant settlement, no margin, {}, raw prices",
            leg.id,
            side(leg)
        ),
        ProfileKind::Stock => format!(
            "{}: settlement T+{}, sell tax {:.1} bps, {}, raw prices",
            leg.id,
            profile.settlement_days.unwrap_or(0),
            profile.sell_tax_bps.unwrap_or(0.0),
            side(leg)
        ),
        ProfileKind::Future => {
            let expiry = match profile.at_expiry {
                Some(AtExpiry::Roll) => "rolled at expiry",
                _ => "closed at expiry",
            };
            format!(
                "{}: daily settlement, margin {:.1} % to open and {:.1} % to keep, {expiry}; \
                 no forced liquidation",
                leg.id,
                profile.initial_margin_pct.unwrap_or(0.0) * 100.0,
                profile.maintenance_margin_pct.unwrap_or(0.0) * 100.0
            )
        }
    }
}

/// An event of a run, `{type, datetime, ...}`, as `{t, kind, detail}`.
pub fn event_dict(event: &Value) -> Value {
    let mut detail = Map::new();
    let mut time = Value::Null;
    let mut kind = Value::Null;
    if let Some(map) = event.as_object() {
        for (key, value) in map {
            match key.as_str() {
                COL_DATETIME => time = value.clone(),
                "type" => kind = value.clone(),
                _ => {
                    detail.insert(key.clone(), value.clone());
                }
            }
        }
    }
    json!({"t": time, "kind": kind, "detail": detail})
}

fn events_dict(events: &[Value]) -> Vec<Value> {
    events.iter().map(event_dict).collect()
}

fn leg_dict(leg: &LegResult) -> Value {
    let result = &leg.result;
    let hedge = leg
        .hedge
        .as_ref()
        .map(|h| json!({"leg": h.leg, "ratio": number(h.ratio), (COL_SYMBOL): h.symbol}));
    let hedge_ratio = leg.hedge_ratio.as_ref().and_then(|stats| {
        let (mean, min, max) = stats.summary()?;
        Some(json!({
            "target": number(stats.target),
            "mean": number(mean),
            "min": number(min),
            "max": number(max),
        }))
    });
    let is_hedge = leg.hedge.is_some();
    json!({
        "id": leg.id,
        "profile": result.profile.market_id,
        "profile_hash": result.profile.profile_hash(),
        "kind": kind_name(leg.kind),
        "currency": result.profile.currency,
        "dataset": leg.dataset,
        "dataset_fingerprint": result.data_fingerprint,
        "alpha": if is_hedge { Value::Null } else { json!(result.alpha_name) },
        "params": if is_hedge { Value::Null } else { result.params.clone() },
        "hedge": hedge,
        "weight": number(leg.weight),
        "days": leg.days,
        "fills": leg.fills,
        "metrics": result.metrics.to_dict(),
        "rejections": result.diagnostics.rejection_counts,
        "events": events_dict(&result.events),
        "hedge_ratio": hedge_ratio,
    })
}
