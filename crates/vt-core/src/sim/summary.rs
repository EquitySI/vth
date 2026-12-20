//! Human-readable summary and the assumptions block of a backtest (Spec 10, section 6.1).

use crate::panel::format_ns;
use crate::profile::{AtExpiry, ProfileKind};
use crate::risk::config::RiskConfig;
use crate::sim::result::BacktestResult;
use crate::types::{FillAt, PositionMode, StopExecution};

/// How one metric is printed.
enum Style {
    Percent,
    Ratio,
    Count,
    Money,
}

fn style(key: &str) -> Style {
    match key {
        "total_return" | "cagr" | "annual_volatility" | "max_drawdown" | "var_95" | "win_rate"
        | "avg_gross_exposure" | "avg_net_exposure" | "fee_rate" | "turnover" => Style::Percent,
        "trades" | "round_trips" | "max_drawdown_days" => Style::Count,
        "fees_paid" => Style::Money,
        _ => Style::Ratio,
    }
}

fn format_metric(key: &str, value: Option<f64>) -> String {
    let Some(v) = value else {
        return "n/a".to_owned();
    };
    match style(key) {
        Style::Percent => format!("{:.2}%", v * 100.0),
        Style::Ratio => format!("{v:.3}"),
        Style::Count => format!("{v:.0}"),
        Style::Money => format!("{v:.2}"),
    }
}

/// A number with at most four decimals and no trailing zeros (`12.5000` is `12.5`).
fn trimmed(x: f64) -> String {
    let text = format!("{x:.4}");
    let text = text.trim_end_matches('0');
    text.trim_end_matches('.').to_owned()
}

/// A fraction as a percent (`0.125` is `12.5%`).
fn percent(fraction: f64) -> String {
    format!("{}%", trimmed(fraction * 100.0))
}

/// The items of a list, or `none`.
fn listed(items: Vec<String>) -> String {
    if items.is_empty() {
        return "none".to_owned();
    }
    items.join(", ")
}

fn caps(risk: &RiskConfig) -> String {
    let mut items = Vec::new();
    if let Some(cap) = risk.max_asset_weight {
        items.push(format!("asset {}", percent(cap)));
    }
    if let Some(cap) = risk.max_sector_weight {
        items.push(format!("sector {}", percent(cap)));
    }
    listed(items)
}

/// Price stops with their execution and cooldown, then the time stop. Only price stops
/// block the symbol and follow `stop_execution` (`risk/engine.rs`).
fn stops(risk: &RiskConfig) -> String {
    let mut price = Vec::new();
    if let Some(pct) = risk.stop_loss_pct {
        price.push(format!("stop loss {}", percent(pct)));
    }
    if let Some(pct) = risk.take_profit_pct {
        price.push(format!("take profit {}", percent(pct)));
    }
    if let Some(pct) = risk.trailing_stop_pct {
        price.push(format!("trailing stop {}", percent(pct)));
    }
    if let Some(mult) = risk.atr_stop_mult {
        price.push(format!(
            "ATR stop {} x ATR({})",
            trimmed(mult),
            risk.atr_stop_period
        ));
    }
    let mut items = Vec::new();
    if !price.is_empty() {
        let mut how = match risk.stop_execution {
            StopExecution::Intrabar => "intrabar".to_owned(),
            StopExecution::NextBar => "next bar".to_owned(),
        };
        if risk.stop_cooldown_bars > 0 {
            how = format!("{how}, cooldown {} bars", risk.stop_cooldown_bars);
        }
        items.push(format!("{} ({how})", price.join(", ")));
    }
    if let Some(bars) = risk.max_holding_bars {
        items.push(format!("time stop {bars} bars"));
    }
    listed(items)
}

fn breakers(risk: &RiskConfig) -> String {
    let mut items = Vec::new();
    if let Some(pct) = risk.max_portfolio_dd_pct {
        items.push(format!("max drawdown {} (flatten and halt)", percent(pct)));
    }
    if let Some(pct) = risk.daily_loss_limit_pct {
        items.push(format!(
            "daily loss {} (flatten and pause for the day)",
            percent(pct)
        ));
    }
    listed(items)
}

impl BacktestResult {
    /// The risk rules the run applied. Every backtest runs the risk engine (`run_backtest`), so
    /// the position mode and the gross limit always apply; caps, stops and breakers apply when
    /// they are set.
    fn risk_rules(&self) -> String {
        let mode = self.risk.resolved_position_mode(&self.profile);
        format!(
            "Risk rules applied: position mode {mode} and the leverage limit on the weights; \
             caps: {}; stops: {}; breakers: {}.",
            caps(&self.risk),
            stops(&self.risk),
            breakers(&self.risk)
        )
    }

    /// What the profile's kind does and does not model (Spec 10, section 13.4).
    fn kind_rules(&self) -> String {
        let profile = &self.profile;
        match profile.kind {
            ProfileKind::Spot => {
                "No taxes, funding, borrow cost, margin calls or price limits are \
                                  modelled. Shorts (if enabled) are free to hold."
                    .to_owned()
            }
            ProfileKind::Stock => format!(
                "Settlement T+{}, sell tax {} bps; no borrow cost, funding, margin calls or price \
                 limits are modelled.",
                profile.settlement_days.unwrap_or(0),
                trimmed(profile.sell_tax_bps.unwrap_or(0.0))
            ),
            ProfileKind::Future => format!(
                "Daily settlement, margin {} to open and {} to keep, {}; no forced liquidation, \
                 funding or price limits are modelled.",
                percent(profile.initial_margin_pct.unwrap_or(0.0)),
                percent(profile.maintenance_margin_pct.unwrap_or(0.0)),
                match profile.at_expiry {
                    Some(AtExpiry::Roll) => "rolled at expiry",
                    _ => "closed at expiry",
                }
            ),
        }
    }

    /// The assumptions the numbers rest on, one sentence per line.
    pub fn assumptions(&self) -> Vec<String> {
        let fill = match self.config.fill_at {
            FillAt::NextOpen => "next open",
            FillAt::NextClose => "next close",
        };
        let side = match self.risk.resolved_position_mode(&self.profile) {
            PositionMode::LongOnly => "long-only",
            PositionMode::ShortOnly => "short-only",
            PositionMode::LongShort | PositionMode::LongShortBalanced => "long/short",
        };
        let leverage = self.profile.max_leverage.min(self.risk.max_gross_leverage);
        let check = if self.diagnostics.checked {
            format!(
                "Look-ahead pre-check: PASS on {} bars.",
                self.diagnostics.check_bars
            )
        } else {
            "Look-ahead pre-check: not run.".to_owned()
        };
        vec![
            format!(
                "Assumptions: profile {}, fills at {fill}, slippage {:.1} bps, fee {:.1} bps, \
                 {side}, leverage {leverage}, min order value {} {}.",
                self.profile.market_id,
                self.config.slippage_bps,
                self.profile.taker_fee_bps,
                self.profile.min_notional,
                self.profile.currency
            ),
            self.kind_rules(),
            self.risk_rules(),
            check,
        ]
    }

    /// A short text report: period, equity, metrics and the assumptions.
    pub fn summary(&self) -> String {
        let mut lines = Vec::new();
        lines.push("Backtest summary".to_owned());
        if let (Some(first), Some(last)) = (self.equity.first(), self.equity.last()) {
            lines.push(format!(
                "Period: {} to {} ({} bars, {} symbols, interval {})",
                format_ns(first.datetime),
                format_ns(last.datetime),
                self.diagnostics.bars,
                self.diagnostics.symbols,
                self.diagnostics.interval
            ));
            lines.push(format!(
                "Equity: {:.2} -> {:.2} {}",
                self.config.initial_cash, last.equity, self.profile.currency
            ));
        }
        lines.push(String::new());
        lines.push("Metrics".to_owned());
        for (key, value) in self.metrics.iter() {
            lines.push(format!("  {key:<20} {}", format_metric(key, value)));
        }
        if self.diagnostics.too_short {
            lines.push(
                "  Too short: ratio metrics (sharpe, sortino, calmar) need at least 20 daily \
                 returns."
                    .to_owned(),
            );
        }
        let rejected: u64 = self.diagnostics.rejection_counts.values().sum();
        if rejected > 0 {
            lines.push(String::new());
            lines.push(format!("Rejections: {rejected}"));
            for (code, count) in &self.diagnostics.rejection_counts {
                lines.push(format!("  {code:<20} {count}"));
            }
        }
        lines.push(String::new());
        lines.extend(self.assumptions());
        lines.join("\n")
    }
}

#[cfg(test)]
mod tests {
    use std::collections::BTreeMap;

    use serde_json::json;

    use super::*;
    use crate::metrics::{Metrics, MetricsInput};
    use crate::profile::MarketProfile;
    use crate::sim::config::BacktestConfig;
    use crate::sim::result::Diagnostics;

    fn profile(allow_short: bool) -> MarketProfile {
        MarketProfile::from_dict(&json!({
            "market_id": "test", "currency": "USDT", "timezone": "UTC",
            "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
            "allow_short": allow_short, "max_leverage": 2.0, "lot_size": 0.01,
            "min_notional": 5.0, "taker_fee_bps": 10.0
        }))
        .unwrap()
    }

    fn result(allow_short: bool, risk: RiskConfig) -> BacktestResult {
        let metrics = MetricsInput::new(10_000.0, 0.0, 365, "UTC", &[], &[], 0.0);
        BacktestResult {
            equity: Vec::new(),
            trades: Vec::new(),
            positions: None,
            weights: None,
            rejections: Vec::new(),
            metrics: Metrics::compute(&metrics),
            diagnostics: Diagnostics {
                checked: false,
                check_bars: 0,
                rule_counts: BTreeMap::new(),
                rejection_counts: BTreeMap::new(),
                bars: 0,
                symbols: 0,
                interval: "1d".to_owned(),
                fill_at: FillAt::NextOpen,
                too_short: true,
            },
            events: Vec::new(),
            config: BacktestConfig::default(),
            risk,
            profile: profile(allow_short),
            alpha_name: None,
            params: json!({}),
            data_fingerprint: None,
            engine_version: String::new(),
        }
    }

    fn risk_line(result: &BacktestResult) -> String {
        let lines = result.assumptions();
        assert!(
            lines.iter().all(|l| !l.contains("not applied")),
            "{lines:?}"
        );
        lines
            .into_iter()
            .find(|l| l.starts_with("Risk rules applied:"))
            .unwrap()
    }

    #[test]
    fn default_risk_names_the_mode_and_says_nothing_else_is_set() {
        let spot = result(false, RiskConfig::default());
        assert_eq!(
            risk_line(&spot),
            "Risk rules applied: position mode LONG_ONLY and the leverage limit on the weights; \
             caps: none; stops: none; breakers: none."
        );
        let shorting = result(true, RiskConfig::default());
        assert!(risk_line(&shorting).contains("position mode LONG_SHORT and"));
    }

    #[test]
    fn the_issue_flags_are_named_as_applied() {
        let risk = RiskConfig {
            stop_loss_pct: Some(0.02),
            max_portfolio_dd_pct: Some(0.1),
            max_asset_weight: Some(0.1),
            ..RiskConfig::default()
        };
        assert_eq!(
            risk_line(&result(false, risk)),
            "Risk rules applied: position mode LONG_ONLY and the leverage limit on the weights; \
             caps: asset 10%; stops: stop loss 2% (intrabar); \
             breakers: max drawdown 10% (flatten and halt)."
        );
    }

    #[test]
    fn every_rule_is_named_with_its_setting() {
        let risk = RiskConfig {
            position_mode: Some(PositionMode::LongShortBalanced),
            max_sector_weight: Some(0.3),
            max_asset_weight: Some(0.125),
            take_profit_pct: Some(0.15),
            trailing_stop_pct: Some(0.04),
            atr_stop_mult: Some(2.5),
            atr_stop_period: 20,
            max_holding_bars: Some(30),
            stop_cooldown_bars: 3,
            stop_execution: StopExecution::NextBar,
            daily_loss_limit_pct: Some(0.05),
            ..RiskConfig::default()
        };
        assert_eq!(
            risk_line(&result(true, risk)),
            "Risk rules applied: position mode LONG_SHORT_BALANCED and the leverage limit on the \
             weights; caps: asset 12.5%, sector 30%; stops: take profit 15%, trailing stop 4%, \
             ATR stop 2.5 x ATR(20) (next bar, cooldown 3 bars), time stop 30 bars; \
             breakers: daily loss 5% (flatten and pause for the day)."
        );
    }

    #[test]
    fn a_time_stop_alone_has_no_execution_note() {
        let risk = RiskConfig {
            max_holding_bars: Some(5),
            stop_cooldown_bars: 2,
            position_mode: Some(PositionMode::ShortOnly),
            ..RiskConfig::default()
        };
        let line = risk_line(&result(true, risk));
        assert!(line.contains("position mode SHORT_ONLY and"), "{line}");
        assert!(line.contains("; stops: time stop 5 bars; "), "{line}");
    }

    fn side(result: &BacktestResult) -> String {
        let first = result.assumptions().remove(0);
        let clauses: Vec<&str> = first.split(", ").collect();
        clauses[4].to_owned()
    }

    #[test]
    fn line_one_names_the_side_of_the_resolved_position_mode() {
        let mode = |position_mode| RiskConfig {
            position_mode,
            ..RiskConfig::default()
        };
        let cases = [
            (false, None, "long-only"),
            (true, None, "long/short"),
            (true, Some(PositionMode::LongOnly), "long-only"),
            (true, Some(PositionMode::ShortOnly), "short-only"),
            (true, Some(PositionMode::LongShort), "long/short"),
            (true, Some(PositionMode::LongShortBalanced), "long/short"),
        ];
        for (allow_short, position_mode, expected) in cases {
            let run = result(allow_short, mode(position_mode));
            assert_eq!(side(&run), expected, "{allow_short} {position_mode:?}");
        }
    }

    #[test]
    fn long_only_on_a_shorting_profile_keeps_the_rest_of_line_one() {
        let risk = RiskConfig {
            position_mode: Some(PositionMode::LongOnly),
            ..RiskConfig::default()
        };
        assert_eq!(
            result(true, risk).assumptions()[0],
            "Assumptions: profile test, fills at next open, slippage 5.0 bps, fee 10.0 bps, \
             long-only, leverage 1, min order value 5 USDT."
        );
    }

    #[test]
    fn percents_have_no_float_noise() {
        assert_eq!(percent(0.07), "7%");
        assert_eq!(percent(0.125), "12.5%");
        assert_eq!(percent(1.0), "100%");
        assert_eq!(percent(0.00015), "0.015%");
    }
}
