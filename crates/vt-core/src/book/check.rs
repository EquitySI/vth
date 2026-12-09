//! The refusals of Spec 10, section 13.7: everything the core can see of a book before any
//! computation, every problem listed, nothing guessed.
//!
//! The service adds what it alone knows: unknown profiles, and the `scale` of a dataset's sidecar.
//! [`prepare`] checks and reads the legs in one pass, so the engine runs on exactly what was
//! checked.

use std::collections::{BTreeMap, BTreeSet};

use chrono::{Days, NaiveDate};

use crate::book::config::{is_id, BookConfig, LegInput, MAX_LEG_ID_LEN};
use crate::book::data::{dataset_label, short_number, utc, LegData};
use crate::calendar::TradingCalendar;
use crate::error::Problem;
use crate::panel::format_ns;
use crate::profile::ProfileKind;
use crate::risk::config::RiskConfig;
use crate::types::{DateTimeNs, FillAt};

/// The most legs a book has in this version.
pub const MAX_LEGS: usize = 2;
/// How far from a date the nearest trading day is looked for.
const SEARCH_DAYS: u64 = 400;
/// The weights of the legs add up to 1.0 within this.
const WEIGHT_TOLERANCE: f64 = 1e-9;

/// A day on which every leg has a bar.
#[derive(Debug, Clone, PartialEq)]
pub(crate) struct CommonDay {
    pub date: NaiveDate,
    /// The decision time `T`: the latest bar end among the legs' bars of the day.
    pub time: DateTimeNs,
    /// For each leg, the index of its day.
    pub day_of_leg: Vec<usize>,
}

/// A book that passed every check, with its legs' bars read.
pub(crate) struct Prepared<'a> {
    pub legs: Vec<LegData<'a>>,
    pub common: Vec<CommonDay>,
}

/// The problems of `book` and `legs` that the core can see, as `(field, message)`; empty when the
/// book can run.
pub fn check_book(book: &BookConfig, legs: &[LegInput<'_>]) -> Vec<Problem> {
    prepare(book, legs).err().unwrap_or_default()
}

fn is_hedge(leg: &LegInput<'_>) -> bool {
    leg.hedge.is_some()
}

/// Checks the book and reads the bars of its legs.
pub(crate) fn prepare<'a>(
    book: &BookConfig,
    legs: &'a [LegInput<'a>],
) -> Result<Prepared<'a>, Vec<Problem>> {
    let mut problems = book_problems(book, legs);
    for (index, leg) in legs.iter().enumerate() {
        problems.extend(leg_problems(book, index, leg, legs));
    }
    let mut data = Vec::new();
    for (index, leg) in legs.iter().enumerate() {
        match LegData::read(book, index, leg) {
            Ok(read) => data.push(read),
            Err(found) => problems.extend(found),
        }
    }
    if data.len() == legs.len() && !legs.is_empty() {
        for (index, (leg, read)) in legs.iter().zip(&data).enumerate() {
            problems.extend(data_problems(book, index, leg, read));
        }
    }
    if !problems.is_empty() || data.len() != legs.len() {
        return Err(problems);
    }
    let common = common_days(&data);
    if common.is_empty() && !legs.is_empty() {
        problems.push((
            "legs".to_owned(),
            "The legs have no common open day between the book's start and end.".to_owned(),
        ));
    }
    problems.extend(timing_problems(book, legs, &data, &common));
    if problems.is_empty() {
        Ok(Prepared { legs: data, common })
    } else {
        Err(problems)
    }
}

fn book_problems(book: &BookConfig, legs: &[LegInput<'_>]) -> Vec<Problem> {
    let mut problems = Vec::new();
    if legs.is_empty() || legs.len() > MAX_LEGS {
        problems.push((
            "legs".to_owned(),
            "A book has one or two legs in this version.".to_owned(),
        ));
    }
    if book.interval != "1d" {
        problems.push((
            "interval".to_owned(),
            "Books take daily bars (1d) in this version.".to_owned(),
        ));
    }
    let total: f64 = legs.iter().map(|leg| leg.weight).sum();
    if !legs.is_empty() && (total - 1.0).abs() > WEIGHT_TOLERANCE {
        problems.push((
            "legs".to_owned(),
            format!(
                "Leg weights add up to {}; they must add up to 1.0.",
                short_number(total)
            ),
        ));
    }
    problems
}

/// The rules of one leg that need no bars.
fn leg_problems(
    book: &BookConfig,
    index: usize,
    leg: &LegInput<'_>,
    legs: &[LegInput<'_>],
) -> Vec<Problem> {
    let mut problems = Vec::new();
    let mut add = |field: &str, message: String| {
        problems.push((format!("legs[{index}]{field}"), message));
    };
    if !is_id(&leg.id, MAX_LEG_ID_LEN) {
        add(".id", "A leg id matches ^[a-z0-9_]{1,32}$.".to_owned());
    }
    if legs.iter().take(index).any(|other| other.id == leg.id) {
        add(".id", format!("Leg id '{}' is used twice.", leg.id));
    }
    if !(leg.weight.is_finite() && leg.weight > 0.0) {
        add(".weight", format!("must be > 0, got {}.", leg.weight));
    }
    if leg.profile.currency != book.currency {
        add(
            ".currency",
            format!(
                "Leg '{}' trades in {}; this book is in {}. Every leg uses the book currency in \
                 this version.",
                leg.id, leg.profile.currency, book.currency
            ),
        );
    }
    match (&leg.hedge, leg.weights) {
        (Some(_), Some(_)) => add(
            ".hedge",
            "A leg has an alpha or a hedge rule, not both.".to_owned(),
        ),
        (None, None) => add(".alpha", "A leg needs an alpha or a hedge rule.".to_owned()),
        _ => {}
    }
    if let Err(err) = leg.risk.validate(leg.profile, !leg.sectors.is_empty()) {
        for (field, message) in err.problems {
            add(&format!(".risk.{field}"), message);
        }
        if err.message.is_empty() {
            add(".risk", "is invalid.".to_owned());
        }
    }
    for message in risk_scope_problems(leg) {
        add(".risk", message);
    }
    if let Some(hedge) = &leg.hedge {
        hedge_problems(index, leg, hedge, legs, &mut problems);
    }
    problems
}

/// The risk fields a kind or a hedge leg does not model in this version.
fn risk_scope_problems(leg: &LegInput<'_>) -> Vec<String> {
    let risk = leg.risk;
    let mut found = Vec::new();
    if is_hedge(leg) {
        let allowed = RiskConfig {
            max_portfolio_dd_pct: risk.max_portfolio_dd_pct,
            daily_loss_limit_pct: risk.daily_loss_limit_pct,
            ..RiskConfig::default()
        };
        if *risk != allowed {
            found.push(
                "A hedge leg takes only max_portfolio_dd_pct and daily_loss_limit_pct in this \
                 version."
                    .to_owned(),
            );
        }
    } else if leg.profile.kind == ProfileKind::Future {
        let stops = [
            risk.stop_loss_pct,
            risk.take_profit_pct,
            risk.trailing_stop_pct,
            risk.atr_stop_mult,
        ];
        if stops.iter().any(Option::is_some) {
            found.push(
                "Price stops on a futures leg are not modelled across contract rolls in this \
                 version."
                    .to_owned(),
            );
        }
    }
    found
}

fn hedge_problems(
    index: usize,
    leg: &LegInput<'_>,
    hedge: &crate::book::config::HedgeRule,
    legs: &[LegInput<'_>],
    problems: &mut Vec<Problem>,
) {
    let mut add = |field: &str, message: String| {
        problems.push((format!("legs[{index}].hedge{field}"), message));
    };
    let base = legs
        .iter()
        .find(|other| other.id == hedge.leg && other.id != leg.id);
    if !base.is_some_and(|b| b.hedge.is_none() && b.weights.is_some()) {
        add(
            ".leg",
            format!(
                "Leg '{}' hedges '{}', which is not an alpha leg of this book.",
                leg.id, hedge.leg
            ),
        );
    }
    if !(hedge.ratio.is_finite() && hedge.ratio > 0.0) {
        add(".ratio", format!("must be > 0, got {}.", hedge.ratio));
    }
    if !leg.profile.allow_short {
        add(
            ".symbol",
            format!(
                "Leg '{}' hedges with a short position; profile {} does not allow short positions.",
                leg.id, leg.profile.market_id
            ),
        );
    }
}

/// The rules of one leg that need its bars.
fn data_problems(
    book: &BookConfig,
    index: usize,
    leg: &LegInput<'_>,
    data: &LegData<'_>,
) -> Vec<Problem> {
    let field = format!("legs[{index}].dataset");
    let label = dataset_label(leg);
    let mut problems = Vec::new();
    let mut add = |message: String| problems.push((field.clone(), message));
    if data.interval != "1d" {
        add(format!(
            "{label} has bars of {}; books take daily bars (1d) in this version.",
            data.interval
        ));
    }
    if data.days.is_empty() {
        add(format!(
            "{label} has no bars between the book's start {} and end {}.",
            book.start, book.end
        ));
    }
    let repeated = data.days.windows(2).find_map(|pair| match pair {
        [a, b] if a.date == b.date => Some(a.date),
        _ => None,
    });
    if let Some(date) = repeated {
        add(format!(
            "{label} has several bar times on {date}; books take one daily bar per symbol."
        ));
    }
    if let Some((first, last)) = data.span() {
        if let Some(needed) = first_trading_day(&data.calendar, book.start, true) {
            if first > needed {
                add(format!(
                    "{label} starts on {first}, after the book's start {}.",
                    book.start
                ));
            }
        }
        if let Some(needed) = first_trading_day(&data.calendar, book.end, false) {
            if last < needed {
                add(format!(
                    "{label} ends on {last}, before the book's end {}.",
                    book.end
                ));
            }
        }
    }
    if let Some(hedge) = &leg.hedge {
        if !data.names.contains(&hedge.symbol.as_str()) {
            problems.push((
                format!("legs[{index}].hedge.symbol"),
                format!(
                    "Symbol '{}' is not in {}.",
                    hedge.symbol,
                    leg.dataset.map_or_else(
                        || format!("the dataset of leg '{}'", leg.id),
                        |name| format!("dataset '{name}'")
                    )
                ),
            ));
        }
    }
    problems
}

/// The trading day on or after (`forward`) or on or before `date`, within [`SEARCH_DAYS`].
fn first_trading_day(
    calendar: &TradingCalendar,
    date: NaiveDate,
    forward: bool,
) -> Option<NaiveDate> {
    let mut day = date;
    for _ in 0..=SEARCH_DAYS {
        if calendar.is_trading_day(day) {
            return Some(day);
        }
        day = if forward {
            day.checked_add_days(Days::new(1))?
        } else {
            day.checked_sub_days(Days::new(1))?
        };
    }
    None
}

/// The days on which every leg has a bar, with their decision time.
fn common_days(data: &[LegData<'_>]) -> Vec<CommonDay> {
    let mut by_date: BTreeMap<NaiveDate, Vec<Option<usize>>> = BTreeMap::new();
    for (leg, read) in data.iter().enumerate() {
        for (position, day) in read.days.iter().enumerate() {
            let slots = by_date
                .entry(day.date)
                .or_insert_with(|| vec![None; data.len()]);
            if let Some(slot) = slots.get_mut(leg) {
                *slot = Some(position);
            }
        }
    }
    let mut common = Vec::new();
    for (date, slots) in by_date {
        let Some(day_of_leg) = slots.into_iter().collect::<Option<Vec<usize>>>() else {
            continue;
        };
        let time = day_of_leg
            .iter()
            .zip(data)
            .filter_map(|(day, read)| read.days.get(*day).map(|d| d.time))
            .max();
        if let Some(time) = time {
            common.push(CommonDay {
                date,
                time,
                day_of_leg,
            });
        }
    }
    common
}

/// The instant a leg fills an order on its bar that ends at `end`: the session start for
/// `NEXT_OPEN`, the bar end for `NEXT_CLOSE`.
pub(crate) fn fill_instant(
    calendar: &TradingCalendar,
    fill_at: FillAt,
    end: DateTimeNs,
) -> Option<DateTimeNs> {
    match fill_at {
        FillAt::NextClose => Some(end),
        FillAt::NextOpen => calendar
            .bar_start(utc(end), "1d")
            .ok()
            .and_then(|start| start.timestamp_nanos_opt()),
    }
}

/// A leg that would fill an order before the book decided it is refused: the decision of the next
/// day would then be taken before that fill, and the order of events would not be the real one.
fn timing_problems(
    book: &BookConfig,
    legs: &[LegInput<'_>],
    data: &[LegData<'_>],
    common: &[CommonDay],
) -> Vec<Problem> {
    let mut problems = Vec::new();
    let mut reported: BTreeSet<usize> = BTreeSet::new();
    for day in common {
        for (index, (leg, read)) in legs.iter().zip(data).enumerate() {
            let Some(next) = day
                .day_of_leg
                .get(index)
                .and_then(|position| read.days.get(position + 1))
            else {
                continue;
            };
            let at = fill_instant(&read.calendar, book.settings.fill_at, next.time);
            let in_time = at.is_some_and(|at| at >= day.time);
            if in_time || !reported.insert(index) {
                continue;
            }
            let fills = at.map_or_else(|| "?".to_owned(), format_ns);
            problems.push((
                format!("legs[{index}].dataset"),
                format!(
                    "Leg '{}' would fill its next session at {fills}, before the book decides on \
                     {} at {}. Every leg's next session must start at or after the decision \
                     time in this version.",
                    leg.id,
                    day.date,
                    format_ns(day.time)
                ),
            ));
        }
    }
    problems
}

#[cfg(test)]
mod tests {
    use polars::prelude::{Column, NamedFrom, Series};
    use serde_json::json;

    use super::*;
    use crate::book::fixtures::{book, flat, frame, future, problems, spot, TestLeg};
    use crate::schema::COL_ADJ_FACTOR;

    const END: &str = "15:00:00";

    fn base() -> Vec<TestLeg> {
        vec![
            TestLeg::alpha(
                "s",
                spot(json!({})),
                frame("A", END, &flat(100.0, 4), None),
                &[1.0; 4],
                0.8,
            ),
            TestLeg::hedge(
                "h",
                future(json!({})),
                frame("F", END, &flat(97.0, 4), Some(&["F1"; 4])),
                ("s", 1.0, "F"),
                0.2,
            ),
        ]
    }

    fn found(problems: &[Problem], field: &str, needle: &str) -> bool {
        problems
            .iter()
            .any(|(f, m)| f == field && m.contains(needle))
    }

    #[test]
    fn a_complete_book_has_no_problem() {
        assert_eq!(
            problems(&book(4, json!({})), &base()),
            Vec::<Problem>::new()
        );
    }

    #[test]
    fn a_book_has_one_or_two_legs() {
        let mut legs = base();
        legs.push(TestLeg::alpha(
            "x",
            spot(json!({})),
            frame("B", END, &flat(10.0, 4), None),
            &[0.0; 4],
            0.0,
        ));
        let found_problems = problems(&book(4, json!({})), &legs);
        assert!(
            found(&found_problems, "legs", "one or two legs"),
            "{found_problems:?}"
        );
        assert!(problems(&book(4, json!({})), &[])
            .iter()
            .any(|(f, _)| f == "legs"));
    }

    #[test]
    fn the_weights_of_the_legs_add_up_to_one() {
        let mut legs = base();
        legs[0].weight = 0.7;
        let found_problems = problems(&book(4, json!({})), &legs);
        assert!(
            found(
                &found_problems,
                "legs",
                "Leg weights add up to 0.9; they must add up to 1.0."
            ),
            "{found_problems:?}"
        );
    }

    #[test]
    fn every_leg_trades_in_the_book_currency() {
        let mut legs = base();
        legs[1].profile = future(json!({"currency": "EUR"}));
        let found_problems = problems(&book(4, json!({})), &legs);
        assert!(
            found(
                &found_problems,
                "legs[1].currency",
                "Leg 'h' trades in EUR; this book is in USD. Every leg uses the book currency in \
                 this version."
            ),
            "{found_problems:?}"
        );
    }

    #[test]
    fn a_hedge_names_an_alpha_leg_and_a_symbol_of_its_own_dataset() {
        let mut legs = base();
        legs[1].hedge.as_mut().unwrap().leg = "stock".to_owned();
        legs[1].hedge.as_mut().unwrap().symbol = "G".to_owned();
        let found_problems = problems(&book(4, json!({})), &legs);
        assert!(
            found(
                &found_problems,
                "legs[1].hedge.leg",
                "Leg 'h' hedges 'stock', which is not an alpha leg of this book."
            ),
            "{found_problems:?}"
        );
        assert!(
            found(
                &found_problems,
                "legs[1].hedge.symbol",
                "Symbol 'G' is not in the dataset of leg 'h'."
            ),
            "{found_problems:?}"
        );
        let mut legs = base();
        legs[1].hedge.as_mut().unwrap().leg = "h".to_owned();
        assert!(found(
            &problems(&book(4, json!({})), &legs),
            "legs[1].hedge.leg",
            "not an alpha leg"
        ));
    }

    #[test]
    fn a_hedge_needs_a_ratio_and_a_profile_that_may_go_short() {
        let mut legs = base();
        legs[1].hedge.as_mut().unwrap().ratio = 0.0;
        legs[1].profile = future(json!({"allow_short": false}));
        let found_problems = problems(&book(4, json!({})), &legs);
        assert!(found(&found_problems, "legs[1].hedge.ratio", "must be > 0"));
        assert!(found(
            &found_problems,
            "legs[1].hedge.symbol",
            "does not allow short positions"
        ));
    }

    #[test]
    fn a_leg_has_an_alpha_or_a_hedge_rule_and_a_valid_id() {
        let mut legs = base();
        legs[0].weights = None;
        legs[1].weights = Some(vec![Some(0.0); 4]);
        legs[1].id = "s".to_owned();
        let found_problems = problems(&book(4, json!({})), &legs);
        assert!(found(
            &found_problems,
            "legs[0].alpha",
            "needs an alpha or a hedge rule"
        ));
        assert!(found(
            &found_problems,
            "legs[1].hedge",
            "an alpha or a hedge rule, not both"
        ));
        assert!(found(&found_problems, "legs[1].id", "used twice"));
        let mut legs = base();
        legs[0].id = "Stocks!".to_owned();
        assert!(found(
            &problems(&book(4, json!({})), &legs),
            "legs[0].id",
            "^[a-z0-9_]{1,32}$"
        ));
    }

    #[test]
    fn books_take_daily_bars() {
        let found_problems = problems(&book(4, json!({"interval": "1h"})), &base());
        assert!(
            found(
                &found_problems,
                "interval",
                "Books take daily bars (1d) in this version."
            ),
            "{found_problems:?}"
        );
    }

    #[test]
    fn a_dataset_must_cover_the_start_and_the_end() {
        let mut legs = base();
        legs[0].panel = frame("A", END, &flat(100.0, 4)[1..], None);
        legs[0].weights = Some(vec![Some(1.0); 3]);
        let found_problems = problems(&book(4, json!({})), &legs);
        assert!(
            found(
                &found_problems,
                "legs[0].dataset",
                "The dataset of leg 's' starts on 2026-01-06, after the book's start 2026-01-05."
            ),
            "{found_problems:?}"
        );
        let mut legs = base();
        legs[0].panel = frame("A", END, &flat(100.0, 3), None);
        legs[0].weights = Some(vec![Some(1.0); 3]);
        assert!(found(
            &problems(&book(4, json!({})), &legs),
            "legs[0].dataset",
            "ends on 2026-01-07, before the book's end 2026-01-08."
        ));
    }

    #[test]
    fn a_futures_leg_needs_a_contract_on_every_bar() {
        let mut legs = base();
        legs[1].panel = frame("F", END, &flat(97.0, 4), None);
        assert!(found(
            &problems(&book(4, json!({})), &legs),
            "legs[1].dataset",
            "has no contract column; a futures leg needs one."
        ));
    }

    #[test]
    fn books_use_raw_prices() {
        let mut legs = base();
        legs[0]
            .panel
            .with_column(Column::from(Series::new(
                COL_ADJ_FACTOR.into(),
                [1.0, 1.0, 0.5, 0.5],
            )))
            .unwrap();
        assert!(found(
            &problems(&book(4, json!({})), &legs),
            "legs[0].dataset",
            "has adj_factor values other than 1.0; books use raw prices."
        ));
    }

    #[test]
    fn the_legs_need_a_common_open_day() {
        // Both cover the book's days 4 to 7, but one trades on days 4 and 6 and the other on 5
        // and 7: no date has a bar of both.
        let a = [(4, 100.0, 100.0), (6, 100.0, 100.0), (9, 100.0, 100.0)];
        let b = [(0, 97.0, 97.0), (5, 97.0, 97.0), (7, 97.0, 97.0)];
        let legs = [
            TestLeg::alpha(
                "s",
                spot(json!({})),
                frame("A", END, &a, None),
                &[1.0; 3],
                0.8,
            ),
            TestLeg::hedge(
                "h",
                future(json!({})),
                frame("F", END, &b, Some(&["F1"; 3])),
                ("s", 1.0, "F"),
                0.2,
            ),
        ];
        let book = book(8, json!({"start": crate::book::fixtures::date(4)}));
        let found_problems = problems(&book, &legs);
        assert!(
            found(
                &found_problems,
                "legs",
                "The legs have no common open day between the book's start and end."
            ),
            "{found_problems:?}"
        );
    }

    #[test]
    fn a_dataset_has_one_bar_time_per_date() {
        let mut legs = base();
        let second = frame("B", "14:00:00", &flat(10.0, 4), None);
        legs[0].panel = legs[0].panel.vstack(&second).unwrap();
        legs[0].weights = Some(vec![Some(0.0); 8]);
        assert!(found(
            &problems(&book(4, json!({})), &legs),
            "legs[0].dataset",
            "has several bar times on 2026-01-05"
        ));
    }

    #[test]
    fn the_risk_a_leg_takes_is_limited_by_its_kind() {
        let legs = base();
        let legs = [
            legs.into_iter().next().unwrap(),
            TestLeg::hedge(
                "h",
                future(json!({})),
                frame("F", END, &flat(97.0, 4), Some(&["F1"; 4])),
                ("s", 1.0, "F"),
                0.2,
            )
            .risk(&json!({"stop_loss_pct": 0.05})),
        ];
        assert!(found(
            &problems(&book(4, json!({})), &legs),
            "legs[1].risk",
            "A hedge leg takes only max_portfolio_dd_pct and daily_loss_limit_pct"
        ));
        let alpha_future = TestLeg::alpha(
            "f",
            future(json!({})),
            frame("F", END, &flat(97.0, 4), Some(&["F1"; 4])),
            &[0.1; 4],
            1.0,
        )
        .risk(&json!({"trailing_stop_pct": 0.05}));
        assert!(found(
            &problems(&book(4, json!({})), &[alpha_future]),
            "legs[0].risk",
            "Price stops on a futures leg are not modelled"
        ));
    }

    /// A leg that would fill its next session before the book decides is refused: the decision
    /// would then be taken after that fill, in an order that never happened.
    #[test]
    fn a_leg_that_fills_before_the_book_decides_is_refused() {
        // Kiritimati (UTC+14) closes at 01:00 UTC and opens its next session at 19:00 UTC of the
        // same date; New York closes at 21:00 UTC. The book decides at 21:00.
        let early = spot(json!({"timezone": "Pacific/Kiritimati"}));
        let new_york =
            spot(json!({"timezone": "America/New_York", "trading_sessions": ["09:30-16:00"]}));
        let legs = [
            TestLeg::alpha(
                "k",
                early,
                frame("A", "01:00:00", &flat(100.0, 4), None),
                &[1.0; 4],
                0.5,
            ),
            TestLeg::alpha(
                "n",
                new_york,
                frame("B", "21:00:00", &flat(100.0, 4), None),
                &[1.0; 4],
                0.5,
            ),
        ];
        let found_problems = problems(&book(4, json!({})), &legs);
        assert!(
            found(
                &found_problems,
                "legs[0].dataset",
                "before the book decides on 2026-01-05"
            ),
            "{found_problems:?}"
        );
        assert!(!found_problems.iter().any(|(f, _)| f == "legs[1].dataset"));
    }
}
