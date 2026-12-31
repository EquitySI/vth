//! REC-R1 to REC-R4 (Spec 43, section 3.10): the orders of the reconciler are whole lots, an
//! increase stays within the buying power, a held symbol without a usable price is reported, and
//! its bad price changes no order of another symbol.
//!
//! A case is a story: an account that holds something, and up to three decisions with their fills,
//! between which the prices move. Each decision is judged against what the account held before it.
#![allow(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::panic,
    clippy::indexing_slicing,
    reason = "tests may use them"
)]

#[path = "logic_ranges.rs"]
mod logic_ranges;

use std::collections::BTreeMap;

use logic_ranges::{counts, decimals, example, markets, ranges, rule, Dec, Market};
use proptest::prelude::*;
use vt_core::account::{Account, Prices};
use vt_core::reconciler::{reconcile, ReconcileConfig};
use vt_core::rules::SymbolRules;
use vt_core::sim_account::SimAccount;
use vt_core::types::{OrderIntent, RejectCode, Rejection};

const SYMBOLS: [&str; 3] = ["A", "B", "C"];

/// What the alpha wants of one symbol.
#[derive(Debug, Clone, Copy)]
enum Target {
    /// A weight of 0.
    Zero,
    /// No weight at all, which means 0.
    Missing,
    /// The weight of this many lots, in tenths of a lot.
    Tenths(i128),
}

/// One symbol at the start: its price in ticks, and the lots held with a part of a lot beside them.
#[derive(Debug, Clone, Copy)]
struct Start {
    ticks: i128,
    lots: i128,
    part: Dec,
}

/// The prices move by these factors, then the targets are decided and filled.
type Step = Vec<(f64, Target)>;

#[derive(Debug, Clone)]
struct Story {
    market: Market,
    buffer: Dec,
    tolerance: f64,
    /// Equity at the start, as a part of what the first targets need.
    funds: f64,
    starts: Vec<Start>,
    steps: Vec<Step>,
}

/// The rule's tolerance (Spec 08, section 4.3), in lots, of a quantity whose largest operand is
/// `size` lots.
fn tolerance(size: f64) -> f64 {
    (1024.0 * f64::EPSILON * size).clamp(1e-9, 0.5)
}

/// Units of 1e-22 of the decimal that `x` is the nearest f64 to.
fn fine(x: f64) -> i128 {
    let text = format!("{}", x.abs());
    let (whole, part) = text.split_once('.').unwrap_or((&text, ""));
    format!("{whole}{:0<22.22}", part)
        .parse()
        .expect("a quantity")
}

struct Lot {
    size: f64,
    units: i128,
}

impl Lot {
    fn new(size: Dec) -> Lot {
        Lot {
            size: size.f64(),
            units: size.0 * 10i128.pow(10),
        }
    }

    /// Whole lots in `qty`, when it is a whole number of them.
    fn count(&self, qty: f64) -> Option<i128> {
        let units = fine(qty);
        (units % self.units == 0).then_some(units / self.units)
    }

    /// The largest order that closes `held`: its whole lots, where one that is short by no more than
    /// the tolerance counts, and never more than it. The code works out the lots with a few of the
    /// 1,024 float steps that the tolerance is made of, so there are two answers right at its edge.
    fn closing(&self, held: f64) -> [f64; 2] {
        let units = fine(held);
        let (lots, rest) = (units / self.units, units % self.units);
        let part = rest as f64 / self.units as f64;
        [1.0 - 1.0 / 256.0, 1.0 + 1.0 / 256.0].map(|edge| {
            if part + tolerance(lots as f64) * edge >= 1.0 {
                held.abs()
            } else {
                Dec(lots * self.units / 10i128.pow(10)).f64()
            }
        })
    }
}

/// One decision: what it was asked, the account before it, and what it answered.
struct Decision<'a> {
    story: &'a Story,
    number: usize,
    prices: &'a Prices,
    targets: &'a BTreeMap<String, f64>,
    before: &'a SimAccount,
    intents: &'a [OrderIntent],
    rejections: &'a [Rejection],
}

impl Decision<'_> {
    fn wrong(&self, id: &str, what: &str) -> String {
        let held: Vec<(&String, f64)> = self
            .before
            .positions()
            .iter()
            .map(|(symbol, p)| (symbol, p.qty))
            .collect();
        let orders: Vec<(&String, f64)> = self
            .intents
            .iter()
            .map(|i| (&i.symbol, i.delta_qty))
            .collect();
        let rows: Vec<(&String, f64, f64, RejectCode)> = self
            .rejections
            .iter()
            .map(|r| (&r.symbol, r.wanted_qty, r.allowed_qty, r.code))
            .collect();
        let m = &self.story.market;
        format!(
            "{id}: decision {}, lot {}, min_qty {}, min_notional {}, fee {} bps, leverage {}, \
             short {}, buffer {}, cash {}, held {held:?}, prices {:?}, weights {:?}, {what}, got \
             orders {orders:?} and rejections {rows:?}",
            self.number,
            m.lot_size.f64(),
            m.min_qty.f64(),
            m.min_notional.f64(),
            m.taker_fee_bps.f64(),
            m.max_leverage.f64(),
            m.allow_short,
            self.story.buffer.f64(),
            self.before.cash(),
            self.prices,
            self.targets,
        )
    }
}

/// Plays a story on the real account and reconciler; `judge` sees every decision before its fills.
fn play(story: &Story, judge: impl Fn(&Decision) -> Result<(), String>) -> Result<(), String> {
    play_seen(story, |_, _| {}, judge)
}

/// [`play`], where `see` changes the prices that the decision of this number is given.
fn play_seen(
    story: &Story,
    see: impl Fn(usize, &mut Prices),
    judge: impl Fn(&Decision) -> Result<(), String>,
) -> Result<(), String> {
    let market = &story.market;
    let profile = market.profile();
    let rules = SymbolRules::from_profile(&profile);
    let config = ReconcileConfig {
        rebalance_tolerance_pct: story.tolerance,
        cash_buffer_pct: story.buffer.f64(),
    };
    let leverage = market.max_leverage.f64();
    let (lot, tick) = (market.lot_size, market.tick_size.f64());
    let mut prices: Prices = SYMBOLS
        .iter()
        .zip(&story.starts)
        .map(|(s, start)| ((*s).to_owned(), start.ticks as f64 * tick))
        .collect();

    let mut held = Vec::new();
    let mut needed = 0.0;
    let mut gross = 0.0;
    for (n, start) in story.starts.iter().enumerate() {
        let units = start.lots.abs() * lot.0 + start.part.0 % lot.0;
        let sign = if start.lots < 0 { -1 } else { 1 };
        let qty = Dec(units * sign).f64();
        let price = prices[SYMBOLS[n]];
        let wanted = match story.steps[0][n].1 {
            Target::Tenths(tenths) => tenths.abs() as f64 / 10.0 * lot.f64(),
            Target::Zero | Target::Missing => 0.0,
        };
        needed += qty.abs().max(wanted) * price;
        gross += qty.abs() * price;
        held.push((SYMBOLS[n], qty, price));
    }
    let mut equity = story.funds * needed / leverage;
    if !market.allow_short && leverage == 1.0 {
        equity = equity.max(gross); // an account without debt
    }
    if equity <= 0.0 {
        equity = 1.0;
    }
    let mut account =
        SimAccount::new(profile, equity, Some(leverage), story.buffer.f64()).expect("an account");
    for (symbol, qty, price) in held {
        if qty != 0.0 {
            account.apply_trade(symbol, qty, price, 0.0);
        }
    }

    for (number, step) in story.steps.iter().enumerate() {
        for (symbol, (factor, _)) in SYMBOLS.iter().zip(step) {
            let price = prices.get_mut(*symbol).expect("a price");
            *price = (*price / tick * factor).round().max(1.0) * tick;
        }
        let equity = account.equity(&prices);
        let mut targets = BTreeMap::new();
        for (symbol, (_, target)) in SYMBOLS.iter().zip(step) {
            let weight = match target {
                Target::Missing => continue,
                Target::Zero => 0.0,
                Target::Tenths(tenths) => {
                    *tenths as f64 / 10.0 * lot.f64() * prices[*symbol] / equity.abs()
                }
            };
            targets.insert((*symbol).to_owned(), weight);
        }
        let mut seen = prices.clone();
        see(number, &mut seen);
        let (intents, rejections) = reconcile(&targets, &seen, &account, &rules, &config, 1);
        judge(&Decision {
            story,
            number,
            prices: &seen,
            targets: &targets,
            before: &account,
            intents: &intents,
            rejections: &rejections,
        })?;
        for intent in &intents {
            fill(&mut account, intent, &prices);
        }
    }
    Ok(())
}

fn fill(account: &mut SimAccount, intent: &OrderIntent, prices: &Prices) {
    let price = prices[&intent.symbol];
    let fee = account.profile().taker_fee(intent.delta_qty.abs() * price);
    account.apply_trade(&intent.symbol, intent.delta_qty, price, fee);
}

fn opposite(a: f64, b: f64) -> bool {
    a != 0.0 && b != 0.0 && (a > 0.0) != (b > 0.0)
}

fn stories() -> impl Strategy<Value = Story> {
    let ranges = ranges();
    let account = |name: &str| ranges.account[name];
    let lots = counts(account("order_lots"));
    let sign = prop::sample::select(vec![1i128, 1, -1]);
    let start = (
        counts(account("price_ticks")),
        prop_oneof![1 => Just(0i128), 4 => lots.clone()],
        sign.clone(),
        prop_oneof![2 => Just(0i128), 1 => 0i128..100_000_000_000_000],
    );
    let target = prop_oneof![
        2 => Just(None),
        1 => Just(Some(None)),
        6 => (lots, sign, -10i128..=10, any::<bool>()).prop_map(Some).prop_map(Some),
    ];
    let factor = prop_oneof![2 => Just(1.0f64), 1 => 0.2f64..3.0];
    let step = prop::collection::vec((factor, target, 0u32..4), 3);
    (
        (
            markets(),
            decimals(account("cash_buffer_pct"), ranges.decimal_places),
            any::<bool>(),
            prop_oneof![1 => Just(1.0f64), 3 => 0.01f64..3.0],
        ),
        prop::collection::vec(start, 1..=3),
        prop::collection::vec(step, 1..=3),
    )
        .prop_map(|((market, buffer, band, funds), starts, steps)| {
            let most = |lots: i128| market.lot_size.most_lots(lots);
            let starts: Vec<Start> = starts
                .into_iter()
                .map(|(ticks, lots, sign, part)| Start {
                    ticks,
                    lots: if lots == 0 { 0 } else { most(lots) }
                        * if market.allow_short { sign } else { 1 },
                    part: Dec(part),
                })
                .collect();
            let steps = steps
                .into_iter()
                .map(|step| {
                    let targets = step.into_iter().take(starts.len()).enumerate();
                    targets
                        .map(|(n, (factor, target, near))| {
                            let target = match target {
                                None => Target::Zero,
                                Some(None) => Target::Missing,
                                // Half of the targets lie within a lot of what was held at first.
                                Some(Some((lots, sign, tenths, close))) => {
                                    let base = if close && near > 0 {
                                        starts[n].lots
                                    } else {
                                        most(lots) * sign
                                    };
                                    Target::Tenths(base * 10 + tenths)
                                }
                            };
                            (factor, target)
                        })
                        .collect()
                })
                .collect();
            Story {
                market,
                buffer,
                tolerance: if band { 0.0025 } else { 0.0 },
                funds,
                starts,
                steps,
            }
        })
}

/// One decision without a price move on an account of 10,000, at the settings of Spec 08.
fn simple(market: Market, funds: f64, starts: &[(f64, Dec)], targets: &[Target]) -> Story {
    let step: Step = targets.iter().map(|t| (1.0, *t)).collect();
    Story {
        market,
        buffer: Dec::of(0.002),
        tolerance: 0.0025,
        funds,
        starts: starts
            .iter()
            .map(|(price, held)| Start {
                ticks: (price / market.tick_size.f64()).round() as i128,
                lots: held.0 / market.lot_size.0,
                part: Dec(held.0 % market.lot_size.0),
            })
            .collect(),
        steps: vec![step.clone(), step],
    }
}

fn rec_r1(d: &Decision) -> Result<(), String> {
    let lot = Lot::new(d.story.market.lot_size);
    let wrong = |what: String| Err(d.wrong("REC-R1", &what));
    for symbol in d.prices.keys() {
        let held = d.before.position_qty(symbol);
        let orders: Vec<f64> = d
            .intents
            .iter()
            .filter(|i| i.symbol == *symbol)
            .map(|i| i.delta_qty)
            .collect();
        let closing = lot.closing(held);
        for (n, &order) in orders.iter().enumerate() {
            // Under one lot held, a reversal has no reduction: its first order opens (E13).
            let reduces = n == 0 && opposite(held, order) && closing[0] > 0.0;
            if reduces && order.abs() > held.abs() {
                return wrong(format!("expected {symbol} reduced by at most {held}"));
            }
            let all = reduces && order.abs() == held.abs() && closing.contains(&held.abs());
            if lot.count(order).is_none_or(|lots| lots == 0) && !all {
                return wrong(format!("expected whole lots of {symbol}"));
            }
        }
        if d.targets.get(symbol).is_some_and(|w| *w != 0.0) || held == 0.0 {
            continue;
        }
        let rows: Vec<(f64, f64, RejectCode)> = d
            .rejections
            .iter()
            .filter(|r| r.symbol == *symbol)
            .map(|r| (r.wanted_qty, r.allowed_qty, r.code))
            .collect();
        let expected = closing.map(|closing| {
            if closing > 0.0 {
                (vec![-closing.copysign(held)], vec![])
            } else {
                (vec![], vec![(-held, 0.0, RejectCode::BelowMinQty)])
            }
        });
        if !expected.contains(&(orders, rows)) {
            let [expected, _] = expected;
            return wrong(format!("expected {symbol} orders and rows {expected:?}"));
        }
    }
    Ok(())
}

/// The example market with another lot.
fn with_lot(lot: f64) -> Market {
    Market {
        lot_size: Dec::of(lot),
        min_qty: Dec::of(lot),
        ..example(1.0, false)
    }
}

#[test]
fn rec_r1_orders_are_whole_lots_and_an_exit_closes_every_one() {
    let e8 = Market {
        lot_size: Dec::of(0.1),
        min_qty: Dec::of(0.1),
        min_notional: Dec::of(5.0),
        ..example(1.0, false)
    };
    let board = with_lot(100.0);
    let fixed = [
        // E8: value 3 of an equity of 100,000. E12: 100 of 150 are sold, then 50 are recorded.
        simple(e8, 33_334.0, &[(10.0, Dec::of(0.3))], &[Target::Zero]),
        simple(board, 2.0, &[(10.0, Dec::of(150.0))], &[Target::Zero]),
        // Lots that once counted as 0 and as 17.
        simple(
            with_lot(1e-9),
            25.0,
            &[(100.0, Dec::of(0.4))],
            &[Target::Zero],
        ),
        simple(
            with_lot(1e-12),
            25.0,
            &[(100.0, Dec::of(0.4))],
            &[Target::Zero],
        ),
        simple(
            with_lot(17.000_000_01),
            5.0,
            &[(100.0, Dec::of(17.000_000_01))],
            &[Target::Zero],
        ),
    ];
    rule(&fixed, &stories(), |story| play(story, rec_r1));
}

/// What the buying power of Spec 08, section 3.4, is made of, worked out from the account's cash and
/// positions alone.
struct Power {
    room: f64,
    /// The float error of the sums behind `room`.
    noise: f64,
}

impl Power {
    fn of(account: &SimAccount, prices: &Prices, leverage: f64, buffer: f64) -> Power {
        let mut value = 0.0;
        let mut gross = 0.0;
        for (symbol, position) in account.positions() {
            value += position.qty * prices[symbol];
            gross += (position.qty * prices[symbol]).abs();
        }
        Power {
            room: ((account.cash() + value) * leverage * (1.0 - buffer) - gross).max(0.0),
            noise: 1e-14 * leverage * (account.cash().abs() + gross),
        }
    }
}

fn rec_r2(d: &Decision) -> Result<(), String> {
    let market = &d.story.market;
    let lot = Lot::new(market.lot_size);
    let (leverage, buffer) = (market.max_leverage.f64(), d.story.buffer.f64());
    let fee = market.taker_fee_bps.f64() / 10_000.0;
    let wrong = |what: String| Err(d.wrong("REC-R2", &what));
    let unlevered = !market.allow_short && leverage == 1.0 && d.before.cash() >= 0.0;
    let mut account = d.before.clone();

    // The cut of each symbol is judged when its turn comes: reductions first, then by symbol.
    let mut cuts = d
        .rejections
        .iter()
        .filter(|r| r.code == RejectCode::NoCash)
        .peekable();
    let judge_cut = |row: &Rejection, account: &SimAccount| -> Result<(), String> {
        let (Some(wanted), Some(allowed)) = (lot.count(row.wanted_qty), lot.count(row.allowed_qty))
        else {
            return wrong(format!("expected whole lots in NO_CASH of {}", row.symbol));
        };
        if allowed >= wanted || opposite(row.wanted_qty, row.allowed_qty) {
            return wrong(format!("expected NO_CASH of {} to cut a lot", row.symbol));
        }
        let price = d.prices[&row.symbol];
        let power = Power::of(account, d.prices, leverage, buffer);
        let more = (allowed + 1) as f64 * lot.size * price * (1.0 + leverage.max(1.0) * fee);
        if more <= (power.room - power.noise) * (1.0 - 1e-12) {
            let room = power.room;
            return wrong(format!(
                "expected a lot more of {}: room {room}",
                row.symbol
            ));
        }
        Ok(())
    };
    for intent in d.intents {
        let (symbol, order) = (&intent.symbol, intent.delta_qty);
        let held = account.position_qty(symbol);
        let price = d.prices[symbol];
        let mut slack = 0.0;
        if !(opposite(held, order) && order.abs() <= held.abs()) {
            while let Some(row) = cuts.next_if(|r| r.symbol <= *symbol) {
                judge_cut(row, &account)?;
                if row.symbol == *symbol && row.allowed_qty != order {
                    return wrong(format!("expected the allowed {symbol} to be ordered"));
                }
            }
            let power = Power::of(&account, d.prices, leverage, buffer);
            let unit = price * (1.0 + leverage.max(1.0) * fee);
            let cost = order.abs() * unit;
            slack = tolerance(order.abs() / lot.size) * lot.size * unit + power.noise;
            if cost > power.room + slack {
                let room = power.room;
                return wrong(format!("expected {symbol} cut to {room}, costs {cost}"));
            }
        }
        fill(&mut account, intent, d.prices);
        if !market.allow_short && account.position_qty(symbol) < 0.0 {
            return wrong(format!("expected no short of {symbol}"));
        }
        // A buffer pays for the tolerance of the rounding; without one it can cost that much.
        let least = if buffer > 1e-6 { 0.0 } else { -slack };
        if unlevered && account.cash() < least {
            let cash = account.cash();
            return wrong(format!("expected cash of 0 or more after {symbol}: {cash}"));
        }
    }
    for row in cuts {
        judge_cut(row, &account)?;
    }
    Ok(())
}

#[test]
fn rec_r2_an_increase_is_cut_to_the_buying_power() {
    let fixed = [
        // E2: 100 of A fund 199.20 of the 200 of B. E3: nothing is sold short.
        simple(
            example(1.0, false),
            0.5,
            &[(100.0, Dec::of(100.0)), (50.0, Dec(0))],
            &[Target::Zero, Target::Tenths(200_000)],
        ),
        simple(
            example(1.0, false),
            2.0,
            &[(100.0, Dec(0))],
            &[Target::Tenths(-50_000)],
        ),
        simple(
            example(1.0, false),
            2.0,
            &[(100.0, Dec::of(0.5))],
            &[Target::Tenths(-1_000)],
        ),
        // Half of the money: nothing is cut, so nothing is recorded.
        simple(
            example(1.0, false),
            2.0,
            &[(100.0, Dec(0))],
            &[Target::Tenths(50_000)],
        ),
        // Cash 60 at price 100 once bought 1.0.
        simple(
            with_lot(1e-9),
            1.0,
            &[(100.0, Dec(0))],
            &[Target::Tenths(6_000_000_000)],
        ),
    ];
    rule(&fixed, &stories(), |story| play(story, rec_r2));
}

/// What a decision is given as the price of a symbol.
#[derive(Debug, Clone, Copy)]
enum Quote {
    /// The price of the story.
    Usable,
    /// No price: the symbol has no bar.
    Missing,
    /// A price that no order can be sized with.
    Bad(f64),
}

/// The quote of each symbol, for each decision of a story.
type Quotes = Vec<Vec<Quote>>;

fn quotes() -> impl Strategy<Value = Quotes> {
    let bad = prop_oneof![
        prop::sample::select(vec![
            f64::NAN,
            f64::INFINITY,
            f64::NEG_INFINITY,
            0.0,
            -0.0,
            -f64::MIN_POSITIVE,
        ]),
        (1e-12f64..1e12).prop_map(|price| -price),
    ];
    let quote = prop_oneof![
        2 => Just(Quote::Usable),
        1 => Just(Quote::Missing),
        3 => bad.prop_map(Quote::Bad),
    ];
    prop::collection::vec(prop::collection::vec(quote, 3), 3)
}

/// A story whose decisions see `quotes` instead of its prices.
fn play_quoted(
    story: &Story,
    quotes: &Quotes,
    judge: impl Fn(&Decision) -> Result<(), String>,
) -> Result<(), String> {
    let see = |number: usize, prices: &mut Prices| {
        for (symbol, quote) in SYMBOLS.iter().zip(&quotes[number]) {
            match (quote, prices.get_mut(*symbol)) {
                (Quote::Bad(bad), Some(price)) => *price = *bad,
                (Quote::Missing, Some(_)) => drop(prices.remove(*symbol)),
                (Quote::Usable, _) | (_, None) => {}
            }
        }
    };
    play_seen(story, see, judge)
}

fn rec_r3(d: &Decision) -> Result<(), String> {
    for symbol in SYMBOLS {
        let usable = matches!(d.prices.get(symbol), Some(p) if *p > 0.0 && *p < f64::INFINITY);
        let held = d.before.position_qty(symbol);
        let rows: Vec<(f64, f64, RejectCode)> = d
            .rejections
            .iter()
            .filter(|r| r.symbol == symbol && (!usable || r.code == RejectCode::NoPrice))
            .map(|r| (r.wanted_qty, r.allowed_qty, r.code))
            .collect();
        let expected = if usable || held == 0.0 {
            vec![]
        } else {
            vec![(-held, 0.0, RejectCode::NoPrice)]
        };
        if rows != expected {
            return Err(d.wrong("REC-R3", &format!("expected {symbol} rows {expected:?}")));
        }
        if !usable && d.intents.iter().any(|i| i.symbol == symbol) {
            return Err(d.wrong("REC-R3", &format!("expected no order of {symbol}")));
        }
    }
    Ok(())
}

/// The unusable prices, by name.
const BAD: [(&str, f64); 6] = [
    ("NaN", f64::NAN),
    ("infinity", f64::INFINITY),
    ("minus infinity", f64::NEG_INFINITY),
    ("zero", 0.0),
    ("minus zero", -0.0),
    ("a negative price", -100.0),
];

/// Every bad price for a symbol that holds `held`, at a target of 0, of more and of nothing said:
/// what differs from the orders and rows that `expected` names.
fn wrong_at_bad_prices(held: f64, expected: &[(f64, f64, RejectCode)]) -> Vec<String> {
    let profile = example(1.0, false).profile();
    let rules = SymbolRules::from_profile(&profile);
    let mut account = SimAccount::new(profile, 10_000.0, Some(1.0), 0.002).expect("an account");
    if held != 0.0 {
        account.apply_trade("A", held, 100.0, 0.0);
    }
    let mut wrong = Vec::new();
    for (name, price) in BAD {
        for weight in [Some(0.0), Some(0.5), None] {
            let targets = weight.map(|w| ("A".to_owned(), w)).into_iter().collect();
            let prices = Prices::from([("A".to_owned(), price)]);
            let config = ReconcileConfig::default();
            let (intents, rejections) = reconcile(&targets, &prices, &account, &rules, &config, 7);
            let rows: Vec<(f64, f64, RejectCode)> = rejections
                .iter()
                .map(|r| (r.wanted_qty, r.allowed_qty, r.code))
                .collect();
            let named = rejections
                .iter()
                .all(|r| r.symbol == "A" && r.datetime == 7);
            if !intents.is_empty() || rows != expected || !named {
                wrong.push(format!(
                    "{name}, held {held}, weight {weight:?}: expected no order and rows \
                     {expected:?}, got orders {intents:?} and rows {rejections:?}"
                ));
            }
        }
    }
    wrong
}

#[test]
fn rec_r3_a_position_at_an_unusable_price_is_reported_and_not_traded() {
    let wrong = wrong_at_bad_prices(10.0, &[(-10.0, 0.0, RejectCode::NoPrice)]);
    assert!(wrong.is_empty(), "{}", wrong.join("\n"));
}

#[test]
fn rec_r3_an_unusable_price_without_a_position_gets_no_record() {
    let wrong = wrong_at_bad_prices(0.0, &[]);
    assert!(wrong.is_empty(), "{}", wrong.join("\n"));
}

#[test]
fn rec_r3_a_held_symbol_without_a_usable_price_gets_one_record() {
    let held = |sign: f64| {
        simple(
            example(1.0, true),
            2.0,
            &[(100.0, Dec::of(10.0 * sign)), (50.0, Dec(0))],
            &[Target::Zero, Target::Tenths(1_000)],
        )
    };
    let quotes_of = |a: Quote, b: Quote| vec![vec![a, b, Quote::Usable]; 3];
    let fixed = [
        (held(1.0), quotes_of(Quote::Bad(f64::NAN), Quote::Usable)),
        (held(-1.0), quotes_of(Quote::Bad(0.0), Quote::Bad(0.0))),
        (held(1.0), quotes_of(Quote::Missing, Quote::Missing)),
    ];
    rule(&fixed, &(stories(), quotes()), |(story, quotes)| {
        play_quoted(story, quotes, rec_r3)
    });
}

/// The first example of REC-R4, with numbers: 40 of A and 40 of B are held at 100, equity 10,000,
/// and only the price of A is bad. Whatever it is, B is traded as on a bar without A.
#[test]
fn rec_r4_a_bad_price_of_one_held_symbol_leaves_the_orders_of_the_other() {
    let profile = example(1.0, false).profile();
    let rules = SymbolRules::from_profile(&profile);
    let config = ReconcileConfig::default();
    let mut account = SimAccount::new(profile, 10_000.0, Some(1.0), 0.002).expect("an account");
    account.apply_trade("A", 40.0, 100.0, 0.0);
    account.apply_trade("B", 40.0, 100.0, 0.0);
    let decide = |a: Option<f64>, weight_of_b: f64| {
        let targets = BTreeMap::from([("A".to_owned(), 0.4), ("B".to_owned(), weight_of_b)]);
        let mut prices = Prices::from([("B".to_owned(), 100.0)]);
        prices.extend(a.map(|price| ("A".to_owned(), price)));
        let (intents, rejections) = reconcile(&targets, &prices, &account, &rules, &config, 1);
        let orders: Vec<(String, f64)> = intents
            .into_iter()
            .map(|i| (i.symbol, i.delta_qty))
            .collect();
        let rows: Vec<(String, f64, RejectCode)> = rejections
            .into_iter()
            .map(|r| (r.symbol, r.wanted_qty, r.code))
            .collect();
        (orders, rows)
    };
    let no_price = vec![("A".to_owned(), -40.0, RejectCode::NoPrice)];
    let mut wrong = Vec::new();
    for (weight, order) in [(0.4, None), (0.5, Some(10.0)), (0.2, Some(-20.0))] {
        let orders: Vec<(String, f64)> =
            order.map(|qty| ("B".to_owned(), qty)).into_iter().collect();
        let expected = (orders, no_price.clone());
        assert_eq!(decide(None, weight), expected, "a bar without A");
        for (name, price) in BAD {
            let got = decide(Some(price), weight);
            if got != expected {
                wrong.push(format!(
                    "REC-R4: A at {name}, B wanted at {weight}: expected {expected:?}, got {got:?}"
                ));
            }
        }
    }
    assert!(wrong.is_empty(), "{}", wrong.join("\n"));
}

/// What a decision answers, with every quantity as its bits.
fn bits(
    intents: &[OrderIntent],
    rejections: &[Rejection],
) -> Vec<(String, u64, u64, Option<RejectCode>)> {
    let orders = intents
        .iter()
        .map(|i| (i.symbol.clone(), i.delta_qty.to_bits(), 0, None));
    let rows = rejections.iter().map(|r| {
        let (wanted, allowed) = (r.wanted_qty.to_bits(), r.allowed_qty.to_bits());
        (r.symbol.clone(), wanted, allowed, Some(r.code))
    });
    orders.chain(rows).collect()
}

/// The decision is made once more without its bad prices: every order and record is the same.
fn rec_r4(d: &Decision) -> Result<(), String> {
    let mut without = d.prices.clone();
    without.retain(|_, price| *price > 0.0 && *price < f64::INFINITY);
    let rules = SymbolRules::from_profile(d.before.profile());
    let config = ReconcileConfig {
        rebalance_tolerance_pct: d.story.tolerance,
        cash_buffer_pct: d.story.buffer.f64(),
    };
    let (intents, rejections) = reconcile(d.targets, &without, d.before, &rules, &config, 1);
    if bits(d.intents, d.rejections) != bits(&intents, &rejections) {
        let orders: Vec<(&String, f64)> =
            intents.iter().map(|i| (&i.symbol, i.delta_qty)).collect();
        return Err(d.wrong(
            "REC-R4",
            &format!("expected the orders {orders:?} of a bar without the bad prices"),
        ));
    }
    Ok(())
}

#[test]
fn rec_r4_a_bad_price_is_no_price() {
    let pair = |sign: f64, second: Target| {
        simple(
            example(1.0, true),
            2.0,
            &[(100.0, Dec::of(40.0 * sign)), (100.0, Dec::of(40.0))],
            &[Target::Tenths(40_000), second],
        )
    };
    let bad_a = |price: f64| vec![vec![Quote::Bad(price), Quote::Usable, Quote::Usable]; 3];
    let fixed = [
        (pair(1.0, Target::Tenths(40_000)), bad_a(f64::NAN)),
        (pair(-1.0, Target::Tenths(50_000)), bad_a(0.0)),
        (pair(1.0, Target::Tenths(60_000)), bad_a(f64::INFINITY)),
        (pair(1.0, Target::Tenths(50_000)), bad_a(-100.0)),
    ];
    rule(&fixed, &(stories(), quotes()), |(story, quotes)| {
        play_quoted(story, quotes, rec_r4)
    });
}

/// The numbers of E2 and E8, as `logic.json` states them: the drawn stories only judge.
#[test]
fn the_examples_of_the_rules_have_their_numbers() {
    let orders = |story: &Story| {
        let found = std::cell::RefCell::new(Vec::new());
        play(story, |d| {
            let orders: Vec<f64> = d.intents.iter().map(|i| i.delta_qty).collect();
            let rows: Vec<(f64, f64, RejectCode)> = d
                .rejections
                .iter()
                .map(|r| (r.wanted_qty, r.allowed_qty, r.code))
                .collect();
            found.borrow_mut().push((orders, rows));
            Ok(())
        })
        .unwrap();
        found.into_inner()
    };
    let e2 = simple(
        example(1.0, false),
        0.5,
        &[(100.0, Dec::of(100.0)), (50.0, Dec(0))],
        &[Target::Zero, Target::Tenths(200_000)],
    );
    let no_cash = (200.0, 199.2, RejectCode::NoCash);
    assert_eq!(orders(&e2)[0], (vec![-100.0, 199.2], vec![no_cash]));
    let board = with_lot(100.0);
    let e12 = simple(board, 2.0, &[(10.0, Dec::of(150.0))], &[Target::Zero]);
    let left = (-50.0, 0.0, RejectCode::BelowMinQty);
    assert_eq!(orders(&e12), [(vec![-100.0], vec![]), (vec![], vec![left])]);
}
