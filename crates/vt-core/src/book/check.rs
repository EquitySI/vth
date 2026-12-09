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
    if legs[..index].iter().any(|other| other.id == leg.id) {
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
    if let Some(pair) = data
        .days
        .windows(2)
        .find(|pair| pair[0].date == pair[1].date)
    {
        add(format!(
            "{label} has several bar times on {}; books take one daily bar per symbol.",
            pair[0].date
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
