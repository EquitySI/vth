//! `Simulator`: the ledger one bar at a time, for paper trading (Spec 15).
//!
//! It wraps `vt_core::sim::step::Simulator`, the same step that the backtest repeats, so a paper
//! session and a backtest of the same bars give the same fills (decision D-42). The class is
//! `unsendable`: use one instance from one thread.

use std::collections::BTreeMap;
use std::sync::Arc;

use pyo3::prelude::*;
use serde_json::{json, Value};
use vt_core::error::VtError;
use vt_core::panel::format_ns;
use vt_core::risk::engine::RiskEngine;
use vt_core::rules::{Instruments, SymbolRules};
use vt_core::schema::{COL_DATETIME, COL_SYMBOL};
use vt_core::sim::fills::Bar;
use vt_core::sim::step::{OrderLimits, PassThrough, Simulator, StepInput, StepOutput};
use vt_core::types::Fill;

use crate::backtest::{config_from, instruments_from_dict, profile_from, risk_from};
use crate::convert::{datetime_to_ns, json_to_py};
use crate::errors::{PyVt, VtPyResult};

/// One bar per symbol: `(open, high, low, close, volume)`.
type BarTuple = (f64, f64, f64, f64, f64);

/// The ledger of one account, stepped one bar time per call.
#[pyclass(unsendable, name = "Simulator", module = "vector_trading")]
pub struct PySimulator {
    inner: Simulator,
    last_prices: BTreeMap<String, f64>,
}

fn fill_json(fill: &Fill, pnl: Option<f64>) -> Value {
    json!({
        (COL_DATETIME): format_ns(fill.timestamp),
        (COL_SYMBOL): fill.symbol,
        "side": fill.side.as_str(),
        "qty": fill.qty,
        "price": fill.price,
        "fee": fill.fee,
        "pnl": pnl,
        "reason": fill.reason.as_str(),
        "fill_id": fill.fill_id,
        "client_id": fill.client_id,
    })
}

fn output_json(out: &StepOutput, events: Vec<Value>) -> Value {
    let equity = &out.equity;
    json!({
        "equity": {
            (COL_DATETIME): format_ns(equity.datetime),
            "cash": equity.cash,
            "positions_value": equity.positions_value,
            "equity": equity.equity,
            "drawdown": equity.drawdown,
            "gross_exposure": equity.gross_exposure,
            "net_exposure": equity.net_exposure,
        },
        "trades": out.trades.iter().map(|t| fill_json(&t.fill, t.pnl)).collect::<Vec<_>>(),
        "rejections": out.rejections.iter().map(|r| json!({
            (COL_DATETIME): format_ns(r.datetime),
            (COL_SYMBOL): r.symbol,
            "wanted_qty": r.wanted_qty,
            "allowed_qty": r.allowed_qty,
            "code": r.code.as_str(),
        })).collect::<Vec<_>>(),
        "positions": out.positions.iter().map(|p| json!({
            (COL_SYMBOL): p.symbol,
            "raw_weight": p.raw_weight,
            "target_weight": p.target_weight,
            "price": p.price,
            "rule": p.rule.as_str(),
        })).collect::<Vec<_>>(),
        "events": events,
    })
}

#[pymethods]
impl PySimulator {
    /// Creates a simulator. `profile`, `config` and `risk` are objects or dicts as in
    /// `simulate`; `sectors` maps symbols to sectors; the two limits are the order-level checks
    /// of paper trading.
    #[new]
    #[pyo3(signature = (profile, config=None, risk=None, instruments=None, sectors=None, max_order_value=None, max_orders_per_bar=None))]
    #[allow(
        clippy::too_many_arguments,
        reason = "the Python constructor lists every optional input"
    )]
    fn new(
        profile: &Bound<'_, PyAny>,
        config: Option<&Bound<'_, PyAny>>,
        risk: Option<&Bound<'_, PyAny>>,
        instruments: Option<&Bound<'_, PyAny>>,
        sectors: Option<BTreeMap<String, String>>,
        max_order_value: Option<f64>,
        max_orders_per_bar: Option<usize>,
    ) -> VtPyResult<PySimulator> {
        let profile = profile_from(profile)?;
        let config = config_from(config)?;
        let risk = risk_from(risk)?;
        let table = match instruments {
            Some(obj) if !obj.is_none() => instruments_from_dict(obj)?,
            _ => Instruments::new(),
        };
        let sectors = sectors.unwrap_or_default();
        config.validate()?;
        risk.validate(&profile, !sectors.is_empty())?;
        let max_leverage = profile.max_leverage.min(risk.max_gross_leverage);
        let rules = SymbolRules::new(&profile, &table)?;
        let engine = RiskEngine::new(risk, &profile, config.initial_cash, sectors);
        let inner = Simulator::new(
            Arc::new(profile),
            &config,
            max_leverage,
            rules,
            Box::new(PassThrough),
        )?
        .with_risk(engine)
        .with_order_limits(OrderLimits {
            max_order_value,
            max_orders_per_bar,
        });
        Ok(PySimulator {
            inner,
            last_prices: BTreeMap::new(),
        })
    }

    /// Runs one bar time. `time` is the bar end (a UTC datetime, ISO text or ns); `bars` maps
    /// each symbol that has a bar to `(open, high, low, close, volume)`; `weights` maps symbols
    /// to the alpha's raw weights at this time. With `last=True` pending orders are dropped and
    /// nothing is decided. Returns a dict with `equity`, `trades`, `rejections`, `positions`
    /// and `events`.
    #[pyo3(signature = (time, bars, weights, last=false))]
    fn step<'py>(
        &mut self,
        py: Python<'py>,
        time: &Bound<'py, PyAny>,
        bars: BTreeMap<String, BarTuple>,
        weights: BTreeMap<String, f64>,
        last: bool,
    ) -> VtPyResult<Bound<'py, PyAny>> {
        let time = datetime_to_ns(time)?;
        let mut sanitized = BTreeMap::new();
        for (symbol, weight) in &weights {
            if weight.is_infinite() {
                return Err(PyVt::Vt(VtError::alpha_output(format!(
                    "the alpha returned an infinite weight for {symbol}. Guard divisions so \
                     that the output is finite."
                ))));
            }
            sanitized.insert(
                symbol.clone(),
                if weight.is_finite() { *weight } else { 0.0 },
            );
        }
        let bar_map: BTreeMap<String, Bar> = bars
            .iter()
            .map(|(symbol, (open, high, low, close, volume))| {
                let bar = Bar {
                    open: *open,
                    high: *high,
                    low: *low,
                    close: *close,
                    volume: *volume,
                };
                (symbol.clone(), bar)
            })
            .collect();
        let out = self.inner.step(&StepInput {
            time,
            bars: &bar_map,
            raw_weights: &sanitized,
            last,
        });
        for (symbol, bar) in &bar_map {
            self.last_prices.insert(symbol.clone(), bar.close);
        }
        let events = self.inner.take_risk_events();
        let value = output_json(&out, events);
        Ok(json_to_py(py, &value)?)
    }

    /// Opens positions held before the first bar: `{symbol: (signed qty, average price)}`.
    /// The cost is taken from cash, so create the simulator with `initial_cash` plus the cost.
    fn seed_positions(&mut self, holdings: BTreeMap<String, (f64, f64)>) {
        let rows: Vec<(String, f64, f64)> = holdings
            .into_iter()
            .map(|(symbol, (qty, price))| (symbol, qty, price))
            .collect();
        self.inner.seed_positions(&rows);
        for (symbol, qty, price) in rows {
            let _ = qty;
            self.last_prices.insert(symbol, price);
        }
    }

    /// The account: cash, equity at the last closes, fees and the open positions.
    fn account<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        use vt_core::account::Account;
        let account = self.inner.account();
        let positions: Value = account
            .positions()
            .iter()
            .map(|(symbol, p)| {
                (
                    symbol.clone(),
                    json!({"qty": p.qty, "avg_price": p.avg_price}),
                )
            })
            .collect::<serde_json::Map<String, Value>>()
            .into();
        let prices = &self.last_prices;
        let value = json!({
            "cash": account.cash(),
            "equity": account.equity(prices),
            "positions_value": account.positions_value(prices),
            "fees_paid": account.fees_paid(),
            "realized_pnl": account.realized_pnl(),
            "positions": positions,
            "last_prices": prices,
        });
        json_to_py(py, &value)
    }

    /// The metrics of the bars stepped so far (Spec 10 section 5), by the keys of a backtest's
    /// `metrics`; `None` where one cannot be computed.
    fn metrics<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        json_to_py(py, &self.inner.metrics().to_dict())
    }

    /// Orders decided on the previous bar and not filled yet.
    fn pending<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        let rows: Vec<Value> = self
            .inner
            .pending()
            .iter()
            .map(|o| {
                json!({
                    "client_id": o.client_id,
                    (COL_SYMBOL): o.symbol,
                    "delta_qty": o.delta_qty,
                    "reason": o.reason.as_str(),
                })
            })
            .collect();
        json_to_py(py, &Value::Array(rows))
    }

    /// The risk state (`RiskState.to_dict`).
    fn risk_state<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        let value = self
            .inner
            .risk()
            .map_or(Value::Null, |engine| engine.state().to_dict());
        json_to_py(py, &value)
    }

    /// Clears a drawdown halt after an operator decision.
    fn clear_halt(&mut self) {
        if let Some(engine) = self.inner.risk_mut() {
            engine.clear_halt();
        }
    }
}
