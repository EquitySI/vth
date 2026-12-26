//! ACC-R1 and ACC-R2 (Spec 43, section 3.10): what a fill books, and what a buy may cost.
#![allow(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::panic,
    clippy::indexing_slicing,
    reason = "tests may use them"
)]

#[path = "logic_ranges.rs"]
mod logic_ranges;

use logic_ranges::{counts, decimals, example, markets, ranges, rule, Dec, Market};
use proptest::prelude::*;
use vt_core::account::{Account, Prices};
use vt_core::reconciler::round_toward_zero;
use vt_core::sim_account::SimAccount;
use vt_core::types::OrderSide;

const SYMBOLS: [&str; 2] = ["A", "B"];

/// The size of a fill, in lots.
#[derive(Debug, Clone, Copy)]
enum Size {
    Lots(i128),
    /// The position, and this many lots more or fewer: 0 closes it, 1 flips it by one lot.
    Close(i128),
    /// Half of the position.
    Half,
}

#[derive(Debug, Clone, Copy)]
struct Trade {
    symbol: usize,
    size: Size,
    /// The fill price and the later mark, as factors of the symbol's price.
    at: f64,
    mark: f64,
}

#[derive(Debug, Clone)]
struct Fills {
    market: Market,
    ticks: [i128; 2],
    /// Starting cash, as a part of the largest order.
    funds: f64,
    trades: Vec<Trade>,
}

fn fills() -> impl Strategy<Value = Fills> {
    let ranges = ranges();
    let ticks = counts(ranges.account["price_ticks"]);
    let size = prop_oneof![
        4 => (counts(ranges.account["order_lots"]), any::<bool>()).prop_map(|(n, buy)| {
            Size::Lots(if buy { n } else { -n })
        }),
        3 => (-1i128..=1).prop_map(Size::Close),
        1 => Just(Size::Half),
    ];
    let factor = || prop_oneof![1 => Just(1.0f64), 3 => 0.2f64..3.0];
    let trade = (0usize..2, size, factor(), factor()).prop_map(|(symbol, size, at, mark)| Trade {
        symbol,
        size,
        at,
        mark,
    });
    (
        markets(),
        [ticks.clone(), ticks],
        0.05f64..20.0,
        prop::collection::vec(trade, 1..=12),
    )
        .prop_map(|(market, ticks, funds, trades)| Fills {
            market,
            ticks,
            funds,
            trades,
        })
}

fn near(a: f64, b: f64, scale: f64) -> bool {
    (a - b).abs() <= 1e-12 * scale
}

fn acc_r1(case: &Fills) -> Result<(), String> {
    let (lot, tick) = (case.market.lot_size, case.market.tick_size.f64());
    let price =
        |symbol: usize, factor: f64| (case.ticks[symbol] as f64 * factor).round().max(1.0) * tick;
    // At most a twelfth each, so that a position of all fills is still an exact decimal.
    let most = |lots: i128| lot.most_lots(12 * lots.abs()) / 12 * lots.signum();
    let largest = case.trades.iter().fold(tick * lot.f64(), |most_value, t| {
        let lots = if let Size::Lots(n) = t.size {
            most(n)
        } else {
            0
        };
        most_value.max(lots.abs() as f64 * lot.f64() * price(t.symbol, t.at))
    });
    let cash = case.funds * largest;
    let mut account = SimAccount::new(case.market.profile(), cash, None, 0.002).unwrap();
    let mut marks: Prices = Prices::new();
    let mut held = [0i128; 2];
    for (n, trade) in case.trades.iter().enumerate() {
        let (symbol, at) = (SYMBOLS[trade.symbol], price(trade.symbol, trade.at));
        let lots = match trade.size {
            Size::Lots(lots) => most(lots),
            Size::Close(more) => -held[trade.symbol] - more * held[trade.symbol].signum(),
            Size::Half => -held[trade.symbol] / 2,
        };
        if lots == 0 {
            continue;
        }
        let dq = Dec(lots * lot.0).f64();
        let before = account.positions().get(symbol).copied();
        let (q0, a0) = before.map_or((0.0, 0.0), |p| (p.qty, p.avg_price));
        let fee = account.profile().taker_fee(dq.abs() * at);
        let effect = account.apply_trade(symbol, dq, at, fee);
        let after = account.positions().get(symbol).copied();
        held[trade.symbol] = if after.is_some() {
            held[trade.symbol] + lots
        } else {
            0
        };
        let wrong = |what: String| {
            Err(format!(
                "ACC-R1: fill {n}, held {q0} at {a0}, fill {dq} at {at}, fee {fee}, cash before the \
                 first fill {cash}, {what}, got {effect:?} and {after:?}"
            ))
        };

        let reducing = q0 != 0.0 && (q0 > 0.0) != (dq > 0.0);
        let flips = reducing && dq.abs() > q0.abs();
        let closed = if flips { q0 } else { -dq };
        let realized = if reducing { closed * (at - a0) } else { 0.0 };
        if !near(effect.realized, realized, closed.abs() * (at + a0)) {
            return wrong(format!("expected realized {realized}"));
        }
        let average = if flips {
            at
        } else if reducing {
            a0
        } else {
            (q0 * a0 + dq * at) / (q0 + dq)
        };
        if after.is_some_and(|p| !near(p.avg_price, average, at + a0)) {
            return wrong(format!("expected the average {average}"));
        }

        marks.insert(symbol.to_owned(), price(trade.symbol, trade.mark));
        let equity = account.equity(&marks);
        let sum = account.realized_pnl() + account.unrealized_pnl(&marks) - account.fees_paid();
        if (equity - cash - sum).abs() > 1e-6 * equity.abs().max(cash) {
            let gain = equity - cash;
            return wrong(format!("expected a gain of {sum} at {marks:?}: {gain}"));
        }
    }
    Ok(())
}

#[test]
fn acc_r1_the_profit_is_what_the_fills_booked() {
    let lots = |n: i128, at: f64| Trade {
        symbol: 0,
        size: Size::Lots(n),
        at,
        mark: 1.0,
    };
    // +10 at 100, then a flip to -5 at 110.
    let flip = Fills {
        market: example(1.0, true),
        ticks: [10_000, 10_000],
        funds: 10.0,
        trades: vec![lots(1_000, 1.0), lots(-1_500, 1.1)],
    };
    rule(&[flip], &fills(), acc_r1);
}

#[test]
fn a_flip_from_10_to_minus_5_realizes_100() {
    let mut account = SimAccount::new(example(1.0, true).profile(), 10_000.0, None, 0.002).unwrap();
    account.apply_trade("A", 10.0, 100.0, 0.0);
    let flip = account.apply_trade("A", -15.0, 110.0, 0.0);
    let position = account.positions()["A"];
    assert_eq!(
        (flip.realized, position.qty, position.avg_price),
        (100.0, -5.0, 110.0)
    );
}

/// An account that holds something and buys as many lots as it may.
#[derive(Debug, Clone)]
struct Buy {
    market: Market,
    buffer: Dec,
    /// Ticks and lots of the symbol that is bought and of another one.
    ticks: [i128; 2],
    held: [i128; 2],
    /// The lots that the money is for, and how much of it is there.
    lots: i128,
    funds: f64,
}

fn buys() -> impl Strategy<Value = Buy> {
    let ranges = ranges();
    let ticks = counts(ranges.account["price_ticks"]);
    let lots = counts(ranges.account["order_lots"]);
    let held = (
        prop_oneof![Just(0i128), lots.clone()],
        prop_oneof![Just(0i128), lots.clone()],
        any::<bool>(),
    );
    (
        markets(),
        decimals(ranges.account["cash_buffer_pct"], ranges.decimal_places),
        [ticks.clone(), ticks],
        held,
        lots,
        prop_oneof![2 => Just(1.0f64), 3 => 0.5f64..1.5],
    )
        .prop_map(
            |(market, buffer, ticks, (own, other, short), lots, funds)| {
                let most = |lots: i128| market.lot_size.most_lots(2 * lots) / 2;
                let sign = if short && market.allow_short { -1 } else { 1 };
                Buy {
                    market,
                    buffer,
                    ticks,
                    held: [
                        most(own.max(1)) * own.min(1),
                        most(other.max(1)) * other.min(1) * sign,
                    ],
                    lots: most(lots).max(1),
                    funds,
                }
            },
        )
}

fn acc_r2(case: &Buy) -> Result<(), String> {
    let (lot, tick) = (case.market.lot_size, case.market.tick_size.f64());
    let (leverage, buffer) = (case.market.max_leverage.f64(), case.buffer.f64());
    let fee = case.market.taker_fee_bps.f64() / 10_000.0;
    let size = lot.f64();
    let prices: Prices = SYMBOLS
        .iter()
        .zip(case.ticks)
        .map(|(s, ticks)| ((*s).to_owned(), ticks as f64 * tick))
        .collect();
    let price = prices["A"];
    let held = case.held.map(|lots| Dec(lots * lot.0).f64());
    let gross = held[0] * price + held[1].abs() * prices["B"];
    let unit = price * (1.0 + leverage.max(1.0) * fee);
    let cost = case.lots as f64 * size * unit;
    let cash = case.funds * (gross + cost) / (leverage * (1.0 - buffer));
    let mut account = SimAccount::new(case.market.profile(), cash, Some(leverage), buffer).unwrap();
    for (symbol, qty) in SYMBOLS.iter().zip(held) {
        if qty != 0.0 {
            account.apply_trade(symbol, qty, prices[*symbol], 0.0);
        }
    }

    let equity = account.equity(&prices);
    let room = equity * leverage * (1.0 - buffer) - gross;
    let noise = 1e-13 * leverage * (cash + gross);
    let most = account.max_open_qty("A", OrderSide::Buy, price, &prices);
    let bought = round_toward_zero(most, size);
    account.apply_trade(
        "A",
        bought,
        price,
        account.profile().taker_fee(bought * price),
    );
    let limit = account.equity(&prices) * leverage;
    let after = account.gross(&prices);
    let wrong = |what: String| {
        Err(format!(
            "ACC-R2: held {held:?}, prices {prices:?}, cash {cash}, leverage {leverage}, fee {} bps, \
             buffer {buffer}, lot {size}, {what}, got {bought}",
            case.market.taker_fee_bps.f64()
        ))
    };
    // The tolerance of the rounding to lots (Spec 08, section 4.3).
    let lots = bought / size;
    let slack = (1024.0 * f64::EPSILON * lots).clamp(1e-9, 0.5) * size * unit + noise;
    if bought > 0.0 && after > limit + slack {
        return wrong(format!(
            "expected a gross value of at most {limit}: {after}"
        ));
    }
    if bought < 0.0 || bought * unit > room.max(0.0) + slack {
        return wrong(format!(
            "expected a cost of at most {room} at {unit} a unit"
        ));
    }
    if (lots.round() + 1.0) * size * unit <= room - slack {
        return wrong(format!("expected a lot more: room {room} at {unit} a unit"));
    }
    Ok(())
}

/// Leverage 5, 10 bps, cash 10,000, price 100.
fn example_buy() -> Buy {
    let buffer = Dec::of(0.002);
    Buy {
        market: example(5.0, false),
        buffer,
        ticks: [10_000, 10_000],
        held: [0, 0],
        lots: 49_651,
        funds: 10_000.0 * 5.0 * 0.998 / (49_651.0 * 0.01 * 100.5),
    }
}

#[test]
fn acc_r2_a_buy_leaves_the_gross_value_within_the_leverage() {
    rule(&[example_buy()], &buys(), acc_r2);
}

#[test]
fn leverage_5_buys_496_51() {
    let account =
        SimAccount::new(example(5.0, false).profile(), 10_000.0, Some(5.0), 0.002).unwrap();
    let prices = Prices::from([("A".to_owned(), 100.0)]);
    let most = account.max_open_qty("A", OrderSide::Buy, 100.0, &prices);
    assert_eq!(round_toward_zero(most, 0.01), 496.51);
}
