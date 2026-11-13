//! Human-readable summary and the assumptions block of a backtest (Spec 10, section 6.1).

use crate::panel::format_ns;
use crate::sim::result::BacktestResult;
use crate::types::FillAt;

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

impl BacktestResult {
    /// The assumptions the numbers rest on, one sentence per line.
    pub fn assumptions(&self) -> Vec<String> {
        let fill = match self.config.fill_at {
            FillAt::NextOpen => "next open",
            FillAt::NextClose => "next close",
        };
        let side = if self.profile.allow_short {
            "long/short"
        } else {
            "long-only"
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
            "No taxes, funding, borrow cost, margin calls or price limits are modelled. \
             Shorts (if enabled) are free to hold."
                .to_owned(),
            "Weights are traded as given: position mode, caps, stops and breakers are not \
             applied by this engine version."
                .to_owned(),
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
