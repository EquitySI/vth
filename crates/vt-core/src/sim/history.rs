//! What the metrics of a stepped simulator need (Spec 10, section 5): the last bar of each trading
//! date, the sums behind the per-bar means and the fills.
//!
//! One bar is kept per date, not one per step, so that the cost of [`History::input`] does not grow
//! with the number of bars: paper trading reads the metrics after every bar.

use chrono_tz::Tz;

use crate::metrics::{local_day, BarStat, MetricsInput, TradeStat};
use crate::profile::MarketProfile;
use crate::sim::config::BacktestConfig;
use crate::sim::result::{EquityRow, TradeRow};

impl From<&EquityRow> for BarStat {
    fn from(row: &EquityRow) -> BarStat {
        BarStat {
            datetime: row.datetime,
            equity: row.equity,
            gross_exposure: row.gross_exposure,
            net_exposure: row.net_exposure,
        }
    }
}

impl From<&TradeRow> for TradeStat {
    fn from(row: &TradeRow) -> TradeStat {
        TradeStat {
            value: row.fill.value(),
            pnl: row.pnl,
        }
    }
}

/// The steps so far, as the metrics read them.
pub(crate) struct History {
    /// The profile time zone, which decides the trading date of a bar.
    tz: Option<Tz>,
    /// The last bar of each trading date, oldest first.
    days: Vec<BarStat>,
    /// Number of bars, and the sums over them in bar order.
    bars: usize,
    equity: f64,
    gross: f64,
    net: f64,
    trades: Vec<TradeStat>,
}

impl History {
    pub(crate) fn new(profile: &MarketProfile) -> History {
        History {
            tz: profile.timezone.parse().ok(),
            days: Vec::new(),
            bars: 0,
            equity: 0.0,
            gross: 0.0,
            net: 0.0,
            trades: Vec::new(),
        }
    }

    /// Adds one bar: its equity row and its fills.
    pub(crate) fn record(&mut self, row: &EquityRow, trades: &[TradeRow]) {
        let bar = BarStat::from(row);
        match self.days.last_mut() {
            Some(last) if local_day(last.datetime, self.tz) == local_day(bar.datetime, self.tz) => {
                *last = bar;
            }
            _ => self.days.push(bar),
        }
        self.bars += 1;
        self.equity += bar.equity;
        self.gross += bar.gross_exposure;
        self.net += bar.net_exposure;
        self.trades.extend(trades.iter().map(TradeStat::from));
    }

    /// The [`MetricsInput`] that all the recorded bars and fills give.
    pub(crate) fn input(
        &self,
        config: &BacktestConfig,
        profile: &MarketProfile,
        fees_paid: f64,
    ) -> MetricsInput {
        let mut input = MetricsInput::new(
            config.initial_cash,
            config.risk_free_rate,
            profile.trading_days_per_year,
            &profile.timezone,
            &self.days,
            &self.trades,
            fees_paid,
        );
        // `new` saw one bar per date; the means are over every bar.
        if self.bars > 0 {
            let bars = self.bars as f64;
            input.mean_equity = self.equity / bars;
            input.mean_gross = self.gross / bars;
            input.mean_net = self.net / bars;
        }
        input
    }
}
