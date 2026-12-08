//! Panels: a selection of the store as the frame a backtest reads (Spec 27, section 6a).
//!
//! A panel has ONE bar size and one name per instrument. Picking several instruments of one
//! dataset (`1m` of VN30 and `1m` of VN30F1M) **merges** them into one frame. Instruments stored
//! at other bar sizes are brought to the panel's:
//!
//! * **Resampled** (stored finer than the panel): a bar's period is `[end - size, end)`; the bucket
//!   is the UTC period of the panel's size that holds its start; the new bar has the first open,
//!   highest high, lowest low, last close and summed volume and **ends where its last bar ended**.
//!   A daily bar of a market with a known close ends at that close instead, or where its last bar
//!   ended when that is later. A symbol's newest bucket is kept only once its period is over (a
//!   bar still forming is not data).
//! * **Stamped** (stored coarser, needs a clock): the clock's bars carry the instrument's latest bar
//!   that had already closed (backward as-of, never a later one), with `age_s` the age.

use std::collections::{BTreeMap, BTreeSet};

use chrono::{DateTime, TimeDelta};
use polars::prelude::*;
use vt_core::error::{VtError, VtResult};
use vt_core::panel::datetime_series;
use vt_core::schedule::{local_to_utc, parse_timezone};

use crate::select::Selection;
use crate::store::{stored, Store, BARS};

const NS: i64 = 1_000_000_000;
const DAY_SECONDS: i64 = 86_400;

/// The seconds in a bar size.
pub fn interval_seconds(name: &str) -> VtResult<i64> {
    Ok(match name {
        "1m" => 60,
        "5m" => 300,
        "15m" => 900,
        "30m" => 1_800,
        "60m" => 3_600,
        "120m" => 7_200,
        "240m" => 14_400,
        "1d" => 86_400,
        other => {
            let hint = match other {
                "1h" => " Write 60m instead.",
                "2h" => " Write 120m instead.",
                "4h" => " Write 240m instead.",
                _ => "",
            };
            return Err(VtError::config(format!(
                "bar size '{other}' is unknown. Use one of 1m, 5m, 15m, 30m, 60m, 120m, 240m, 1d.{hint}"
            )));
        }
    })
}

/// What a panel is built from.
#[derive(Debug, Clone, Default)]
pub struct PanelSelection {
    /// Which bars (the `interval` field is ignored: the panel's size is `interval` below).
    pub select: Selection,
    /// The panel's bar size; the one every instrument is stored at when `None`.
    pub interval: Option<String>,
    /// The stored size to read an instrument at.
    pub read_at: BTreeMap<String, String>,
    /// The instrument whose bar ends are the panel's (a clock), if any.
    pub align_to: Option<String>,
    /// How old a stamped bar may be, in hours.
    pub tolerance_hours: Option<f64>,
    /// `(source, market)` to the `(time zone, "HH:MM")` at which its trading day closes.
    pub closes: BTreeMap<(String, String), (String, String)>,
}

/// One instrument of a panel.
#[derive(Debug, Clone)]
pub struct InstrumentSummary {
    /// The panel name.
    pub instrument: String,
    /// The vendor.
    pub source: String,
    /// The market.
    pub market: String,
    /// The stored bar size it is read at.
    pub read_at: String,
    /// Stored bars read.
    pub rows: usize,
    /// First stored bar end, UTC nanoseconds.
    pub first: i64,
    /// Last stored bar end, UTC nanoseconds.
    pub last: i64,
    /// Rows in the panel.
    pub panel_rows: usize,
    /// The clock of the panel.
    pub clock: bool,
    /// Made from finer bars.
    pub resampled: bool,
    /// Stamped on the clock from coarser bars.
    pub stamped: bool,
}

/// A panel: the frame and how it was made.
#[derive(Debug, Clone)]
pub struct Panel {
    /// `datetime, symbol, open..volume` (and `age_s` with a clock), sorted by `(symbol, datetime)`.
    pub frame: DataFrame,
    /// The panel's bar size.
    pub interval: String,
    /// One entry per instrument.
    pub instruments: Vec<InstrumentSummary>,
}

#[derive(Debug, Clone, Copy)]
struct Bar {
    end: i64,
    open: f64,
    high: f64,
    low: f64,
    close: f64,
    volume: f64,
}

/// Rows of one symbol on the clock's bar ends: `(clock time, bar, age in seconds)`.
type Stamped = Vec<(i64, Bar, f64)>;

fn pl_err(what: &str, e: PolarsError) -> VtError {
    VtError::data(format!("panel: cannot {what}: {e}."))
}

/// The stored instrument a caller's `name` means: the one spelled exactly so, else the one in
/// upper case (a ticker typed in any case); `None` when neither is stored.
fn resolve<V>(available: &BTreeMap<String, V>, name: &str) -> Option<String> {
    let name = name.trim();
    [name.to_owned(), name.to_uppercase()]
        .into_iter()
        .find(|spelling| available.contains_key(spelling))
}

/// The stored bar size to read each instrument at, for a panel of `target` bars, and the
/// instruments that are *stamped* (read at a size coarser than the panel's).
///
/// The caller's `read_at` wins; else `target` itself; else the coarsest finer size that divides it
/// (resampled up); else, when the panel has a clock, the finest coarser size, which is stamped onto
/// the clock's bars with its latest closed bar (a daily index beside minute futures).
fn read_sizes(
    available: &BTreeMap<String, Vec<String>>,
    target: &str,
    read_at: &BTreeMap<String, String>,
    clock: Option<&str>,
) -> VtResult<(BTreeMap<String, String>, BTreeSet<String>)> {
    let want = interval_seconds(target)?;
    let mut chosen = BTreeMap::new();
    let mut stamped = BTreeSet::new();
    for (name, sizes) in available {
        let listed = sizes.join(", ");
        let pick = if let Some(named) = read_at.get(name) {
            if !sizes.contains(named) {
                return Err(VtError::config(format!(
                    "{name} is not stored at {named} (it has {listed}). Download it or read it at \
                     one of those."
                )));
            }
            let s = interval_seconds(named)?;
            if s <= want && want % s != 0 {
                return Err(VtError::config(format!(
                    "{name}: {named} bars cannot make a {target} panel. Read it at {target}, a \
                     size that divides it, or a coarser size to stamp on the clock."
                )));
            }
            named.clone()
        } else if sizes.iter().any(|s| s == target) {
            target.to_owned()
        } else {
            let mut finer: Vec<(i64, &String)> = Vec::new();
            let mut coarser: Vec<(i64, &String)> = Vec::new();
            for s in sizes {
                let secs = interval_seconds(s)?;
                if secs < want && want % secs == 0 {
                    finer.push((secs, s));
                } else if secs > want {
                    coarser.push((secs, s));
                }
            }
            finer.sort();
            coarser.sort();
            if let Some((_, s)) = finer.last() {
                (*s).clone() // the coarsest: the fewest bars for the same result
            } else if let (Some((_, s)), Some(_)) = (coarser.first(), clock) {
                (*s).clone()
            } else if !coarser.is_empty() {
                return Err(VtError::config(format!(
                    "{name} is stored at {listed} only, coarser than the {target} panel. Choose a \
                     clock (align_to) so it can be stamped on the clock's bars, or a coarser panel."
                )));
            } else {
                return Err(VtError::config(format!(
                    "{name} is stored at {listed} only; a {target} panel needs {target} or a \
                     finer size that divides it, or a clock to stamp a coarser size on."
                )));
            }
        };
        if interval_seconds(&pick)? > want {
            let Some(clock) = clock else {
                return Err(VtError::config(format!(
                    "{name} read at {pick} is coarser than the {target} panel: choose a clock \
                     (align_to) to stamp it on."
                )));
            };
            if name == clock {
                return Err(VtError::config(format!(
                    "the clock {name} must be at the panel's size or finer, not {pick}."
                )));
            }
            stamped.insert(name.clone());
        }
        chosen.insert(name.clone(), pick);
    }
    Ok((chosen, stamped))
}

/// For a market that closes at `close` (`HH:MM` in `zone`; `24:00` ends the day): the end of the
/// daily bar of the day that starts at the given UTC nanoseconds.
fn daily_end(zone: &str, close: &str) -> VtResult<impl Fn(i64) -> i64> {
    let zone = parse_timezone(zone)?;
    let minutes = close
        .split_once(':')
        .and_then(|(h, m)| Some((h.parse::<u32>().ok()?, m.parse::<u32>().ok()?)))
        // the hour is bounded first: a huge one would overflow the sum
        .filter(|(h, m)| *h <= 24 && *m < 60 && h * 60 + m <= 24 * 60)
        .map(|(h, m)| i64::from(h * 60 + m))
        .ok_or_else(|| {
            VtError::config(format!(
                "'{close}' is not a market close. Write HH:MM, up to 24:00."
            ))
        })?;
    Ok(move |day: i64| {
        let local = DateTime::from_timestamp_nanos(day).naive_utc() + TimeDelta::minutes(minutes);
        local_to_utc(local, zone)
            .timestamp_nanos_opt()
            .unwrap_or(day)
    })
}

/// Finer bars as bars of the coarser `dst` size (see the module docs). With `end_of`, a bar ends
/// at `end_of(its bucket)` unless its last bar ended later.
fn resample(bars: &[Bar], src: i64, dst: i64, end_of: Option<impl Fn(i64) -> i64>) -> Vec<Bar> {
    let (src_ns, dst_ns) = (src * NS, dst * NS);
    let mut out: Vec<(i64, Bar)> = Vec::new();
    for bar in bars {
        let bucket = (bar.end - src_ns).div_euclid(dst_ns) * dst_ns;
        match out.last_mut() {
            Some((b, agg)) if *b == bucket => {
                agg.end = bar.end;
                agg.high = agg.high.max(bar.high);
                agg.low = agg.low.min(bar.low);
                agg.close = bar.close;
                agg.volume += bar.volume;
            }
            _ => out.push((bucket, *bar)),
        }
    }
    let newest_end = bars.last().map_or(0, |b| b.end);
    if let Some((bucket, _)) = out.last() {
        if bucket + dst_ns > newest_end {
            out.pop(); // the period is not over: the bar is still forming
        }
    }
    out.into_iter()
        .map(|(bucket, mut bar)| {
            if let Some(end_of) = &end_of {
                bar.end = bar.end.max(end_of(bucket));
            }
            bar
        })
        .collect()
}

fn bars_by_symbol(frame: &DataFrame, key: &str) -> VtResult<BTreeMap<String, Vec<Bar>>> {
    let times = crate::store::datetimes(frame)?;
    let names = frame
        .column(key)
        .and_then(|c| c.cast(&DataType::String))
        .map_err(|e| pl_err("read the instrument column", e))?;
    let names = names
        .str()
        .map_err(|e| pl_err("read the instrument column", e))?;
    let mut floats: Vec<Vec<f64>> = Vec::new();
    for name in BARS {
        let column = frame
            .column(name)
            .and_then(|c| c.cast(&DataType::Float64))
            .map_err(|e| pl_err(&format!("read the {name} column"), e))?;
        let values = column
            .f64()
            .map_err(|e| pl_err(&format!("read the {name} column"), e))?;
        floats.push(values.iter().map(|v| v.unwrap_or(f64::NAN)).collect());
    }
    let mut cols = floats.iter().map(|v| v.iter());
    let (Some(o), Some(h), Some(l), Some(c), Some(v)) = (
        cols.next(),
        cols.next(),
        cols.next(),
        cols.next(),
        cols.next(),
    ) else {
        return Err(VtError::internal("the bar columns are missing"));
    };
    let mut out: BTreeMap<String, Vec<Bar>> = BTreeMap::new();
    for ((((((end, name), open), high), low), close), volume) in times
        .iter()
        .zip(names.iter())
        .zip(o)
        .zip(h)
        .zip(l)
        .zip(c)
        .zip(v)
    {
        out.entry(name.unwrap_or("").to_owned())
            .or_default()
            .push(Bar {
                end: *end,
                open: *open,
                high: *high,
                low: *low,
                close: *close,
                volume: *volume,
            });
    }
    Ok(out)
}

impl Store {
    /// The selection as a panel; see the module docs.
    pub fn panel(&self, request: &PanelSelection) -> VtResult<Panel> {
        if let Some(interval) = &request.interval {
            interval_seconds(interval)?; // an unknown size is the first thing to report
        }
        let selection = Selection {
            interval: None,
            ..request.select.clone()
        };
        let everything = self.select(&selection)?;
        if everything.height() == 0 {
            return Err(VtError::data(
                "the selection matches no bars. Open the catalog to see what is stored, or \
                 download the data first.",
            ));
        }
        // which sizes each instrument is stored at
        let sizes = everything
            .clone()
            .lazy()
            .group_by_stable([col("instrument"), col("interval")])
            .agg([len().alias("n")])
            .collect()
            .map_err(|e| pl_err("list the stored sizes", e))?;
        let mut available: BTreeMap<String, Vec<String>> = BTreeMap::new();
        for (name, size) in text(&sizes, "instrument")?
            .into_iter()
            .zip(text(&sizes, "interval")?)
        {
            available.entry(name).or_default().push(size);
        }
        for list in available.values_mut() {
            list.sort_by_key(|s| interval_seconds(s).unwrap_or(i64::MAX));
        }
        let missing: Vec<&str> = request
            .select
            .instruments
            .iter()
            .map(|n| n.trim())
            .filter(|n| resolve(&available, n).is_none())
            .collect();
        if !missing.is_empty() {
            return Err(VtError::data(format!(
                "{} {} not in the store for this selection. Download the data or check the period.",
                missing.join(", "),
                if missing.len() == 1 { "is" } else { "are" }
            )));
        }
        let interval = match &request.interval {
            Some(i) => i.clone(),
            None => {
                let mut every: Vec<String> = available
                    .values()
                    .flatten()
                    .cloned()
                    .collect::<BTreeSet<_>>()
                    .into_iter()
                    .collect();
                every.sort_by_key(|s| interval_seconds(s).unwrap_or(i64::MAX));
                match every.as_slice() {
                    [one] => one.clone(),
                    [] => String::new(),
                    many => {
                        return Err(VtError::config(format!(
                            "the selection is stored at several bar sizes ({}). Choose the panel's \
                             bar size with 'interval'; finer data is resampled up to it.",
                            many.join(", ")
                        )))
                    }
                }
            }
        };
        let read_at: BTreeMap<String, String> = request
            .read_at
            .iter()
            .map(|(k, v)| {
                let name = resolve(&available, k).unwrap_or_else(|| k.trim().to_owned());
                (name, v.clone())
            })
            .collect();
        let clock = request
            .align_to
            .as_ref()
            .map(|c| resolve(&available, c).unwrap_or_else(|| c.trim().to_owned()))
            .filter(|c| !c.is_empty());
        let (chosen, held) = read_sizes(&available, &interval, &read_at, clock.as_deref())?;
        // keep only the (instrument, size) pairs chosen
        let pairs = DataFrame::new(
            chosen.len(),
            vec![
                Column::new(
                    "instrument".into(),
                    chosen.keys().cloned().collect::<Vec<_>>(),
                ),
                Column::new(
                    "interval".into(),
                    chosen.values().cloned().collect::<Vec<_>>(),
                ),
            ],
        )
        .map_err(|e| pl_err("list the chosen sizes", e))?;
        let found = everything
            .join(
                &pairs,
                ["instrument", "interval"],
                ["instrument", "interval"],
                JoinArgs::new(JoinType::Semi),
                None,
            )
            .map_err(|e| pl_err("keep the chosen sizes", e))?;
        // an instrument name must belong to one market of one source
        let mut owners: BTreeMap<String, BTreeSet<(String, String)>> = BTreeMap::new();
        let (names, sources, markets) = (
            text(&found, "instrument")?,
            text(&found, "source")?,
            text(&found, "market")?,
        );
        for ((n, s), m) in names.into_iter().zip(sources).zip(markets) {
            owners.entry(n).or_default().insert((s, m));
        }
        if let Some((name, set)) = owners.iter().find(|(_, set)| set.len() > 1) {
            let markets: BTreeSet<&str> = set.iter().map(|(_, m)| m.as_str()).collect();
            return Err(VtError::config(format!(
                "{name} exists in several markets ({}). Narrow the selection with 'markets' or \
                 'sources'.",
                markets.into_iter().collect::<Vec<_>>().join(", ")
            )));
        }
        // bars of every instrument at the panel's size
        let want = interval_seconds(&interval)?;
        let mut panel_bars: BTreeMap<String, Vec<Bar>> = BTreeMap::new();
        let distinct: BTreeSet<&String> = chosen.values().collect();
        for size in distinct {
            let part = found
                .clone()
                .lazy()
                .filter(col("interval").eq(lit(size.clone())))
                .collect()
                .map_err(|e| pl_err("split the bars by size", e))?;
            let secs = interval_seconds(size)?;
            for (name, bars) in bars_by_symbol(&part, "instrument")? {
                let bars = if secs < want {
                    // one name has one owner (checked above)
                    let close = owners
                        .get(&name)
                        .and_then(|set| set.first())
                        .filter(|_| want == DAY_SECONDS)
                        .and_then(|owner| request.closes.get(owner));
                    let end_of = close.map(|(zone, at)| daily_end(zone, at)).transpose()?;
                    resample(&bars, secs, want, end_of)
                } else {
                    bars
                };
                panel_bars.insert(name, bars);
            }
        }
        panel_bars.retain(|_, bars| !bars.is_empty());
        if panel_bars.is_empty() {
            return Err(VtError::data(format!(
                "resampling to {interval} left no complete bar. Widen the period or pick a finer \
                 panel."
            )));
        }
        let aligned = match &clock {
            Some(name) => Some(stamp_on_clock(
                &panel_bars,
                name,
                self.tolerance_ns(&interval, request.tolerance_hours)?,
            )?),
            None => None,
        };
        let (frame, panel_rows) = build_frame(&panel_bars, aligned.as_ref())?;
        // one summary row per instrument
        let info = found
            .lazy()
            .group_by_stable([
                col("instrument"),
                col("source"),
                col("market"),
                col("interval"),
            ])
            .agg([
                len().alias("rows"),
                col("datetime").min().alias("first"),
                col("datetime").max().alias("last"),
            ])
            .sort(["instrument"], SortMultipleOptions::default())
            .collect()
            .map_err(|e| pl_err("summarise the instruments", e))?;
        let mut instruments = Vec::new();
        let rows = info
            .column("rows")
            .and_then(|c| c.cast(&DataType::Int64))
            .map_err(|e| pl_err("read the row counts", e))?;
        let rows: Vec<i64> = rows
            .i64()
            .map_err(|e| pl_err("read the row counts", e))?
            .iter()
            .map(|v| v.unwrap_or(0))
            .collect();
        let firsts = crate::store::column_times(&info, "first")?;
        let lasts = crate::store::column_times(&info, "last")?;
        let (names, sources, markets, reads) = (
            text(&info, "instrument")?,
            text(&info, "source")?,
            text(&info, "market")?,
            text(&info, "interval")?,
        );
        for (i, name) in names.iter().enumerate() {
            let read = reads.get(i).cloned().unwrap_or_default();
            instruments.push(InstrumentSummary {
                instrument: name.clone(),
                source: sources.get(i).cloned().unwrap_or_default(),
                market: markets.get(i).cloned().unwrap_or_default(),
                rows: rows.get(i).copied().unwrap_or(0).max(0) as usize,
                first: firsts.get(i).copied().unwrap_or(0),
                last: lasts.get(i).copied().unwrap_or(0),
                panel_rows: panel_rows.get(name).copied().unwrap_or(0),
                clock: clock.as_deref() == Some(name.as_str()),
                resampled: interval_seconds(&read).is_ok_and(|s| s < want),
                stamped: held.contains(name),
                read_at: read,
            });
        }
        Ok(Panel {
            frame,
            interval,
            instruments,
        })
    }

    fn tolerance_ns(&self, interval: &str, hours: Option<f64>) -> VtResult<i64> {
        if let Some(h) = hours {
            if h <= 0.0 {
                return Err(VtError::config("tolerance_hours must be positive."));
            }
            return Ok((h * 3600.0 * NS as f64) as i64);
        }
        let four = 4 * interval_seconds(interval)?;
        Ok(four.max(5 * 86_400) * NS)
    }

    /// Whether a bar size is one the store keeps (for callers that validate early).
    pub fn is_stored(interval: &str) -> bool {
        stored(interval).is_ok()
    }
}

fn text(frame: &DataFrame, name: &str) -> VtResult<Vec<String>> {
    let column = frame
        .column(name)
        .and_then(|c| c.cast(&DataType::String))
        .map_err(|e| pl_err(&format!("read the {name} column"), e))?;
    Ok(column
        .str()
        .map_err(|e| pl_err(&format!("read the {name} column"), e))?
        .iter()
        .map(|s| s.unwrap_or("").to_owned())
        .collect())
}

/// The bars of every symbol on the clock's bar ends: each other symbol carries its latest bar that
/// had already closed (never a later one), no older than `tolerance`. Returns the rows per symbol
/// as `(clock time, bar, age in seconds)`.
fn stamp_on_clock(
    bars: &BTreeMap<String, Vec<Bar>>,
    clock: &str,
    tolerance: i64,
) -> VtResult<BTreeMap<String, Stamped>> {
    let Some(clock_bars) = bars.get(clock) else {
        let names: Vec<&str> = bars.keys().map(String::as_str).collect();
        return Err(VtError::config(format!(
            "align_to '{clock}' is not in the selection. Choose one of: {}.",
            names.join(", ")
        )));
    };
    let mut out: BTreeMap<String, Stamped> = BTreeMap::new();
    for (name, own) in bars {
        let rows = out.entry(name.clone()).or_default();
        if name == clock {
            rows.extend(own.iter().map(|b| (b.end, *b, 0.0)));
            continue;
        }
        let mut at = 0usize;
        for tick in clock_bars {
            while own.get(at).is_some_and(|b| b.end <= tick.end) {
                at += 1;
            }
            let Some(prev) = at.checked_sub(1).and_then(|i| own.get(i)) else {
                continue;
            };
            let age = tick.end - prev.end;
            if age <= tolerance {
                rows.push((tick.end, *prev, age as f64 / NS as f64));
            }
        }
    }
    Ok(out)
}

/// The panel frame, sorted by `(symbol, datetime)`, and the rows per symbol.
fn build_frame(
    bars: &BTreeMap<String, Vec<Bar>>,
    aligned: Option<&BTreeMap<String, Stamped>>,
) -> VtResult<(DataFrame, BTreeMap<String, usize>)> {
    let mut times: Vec<i64> = Vec::new();
    let mut symbols: Vec<String> = Vec::new();
    let mut open: Vec<f64> = Vec::new();
    let mut high: Vec<f64> = Vec::new();
    let mut low: Vec<f64> = Vec::new();
    let mut close: Vec<f64> = Vec::new();
    let mut volume: Vec<f64> = Vec::new();
    let mut age: Vec<f64> = Vec::new();
    let mut counts: BTreeMap<String, usize> = BTreeMap::new();
    let mut push = |name: &str, t: i64, b: &Bar, a: f64| {
        times.push(t);
        symbols.push(name.to_owned());
        open.push(b.open);
        high.push(b.high);
        low.push(b.low);
        close.push(b.close);
        volume.push(b.volume);
        age.push(a);
        *counts.entry(name.to_owned()).or_default() += 1;
    };
    match aligned {
        Some(rows) => {
            for (name, list) in rows {
                for (t, b, a) in list {
                    push(name, *t, b, *a);
                }
            }
        }
        None => {
            for (name, list) in bars {
                for b in list {
                    push(name, b.end, b, 0.0);
                }
            }
        }
    }
    let n = times.len();
    let mut columns: Vec<Column> = vec![
        datetime_series("datetime", times)?.into(),
        Column::new("symbol".into(), symbols),
        Column::new("open".into(), open),
        Column::new("high".into(), high),
        Column::new("low".into(), low),
        Column::new("close".into(), close),
        Column::new("volume".into(), volume),
    ];
    if aligned.is_some() {
        columns.push(Column::new("age_s".into(), age));
    }
    let frame = DataFrame::new(n, columns).map_err(|e| pl_err("assemble the panel", e))?;
    Ok((frame, counts))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::store::{BarMeta, Store};
    use tempfile::TempDir;

    const MIN: i64 = 60 * NS;
    const DAY: i64 = 86_400 * NS;
    const T0: i64 = 1_794_787_200 * NS; // 2026-11-16 00:00 UTC

    fn frame(symbol: &str, ends: &[i64], base: f64) -> DataFrame {
        let n = ends.len();
        let close: Vec<f64> = (0..n).map(|i| base + i as f64).collect();
        DataFrame::new(
            n,
            vec![
                datetime_series("datetime", ends.to_vec()).unwrap().into(),
                Column::new("symbol".into(), vec![symbol.to_owned(); n]),
                Column::new(
                    "open".into(),
                    close.iter().map(|c| c - 0.5).collect::<Vec<f64>>(),
                ),
                Column::new(
                    "high".into(),
                    close.iter().map(|c| c + 1.0).collect::<Vec<f64>>(),
                ),
                Column::new(
                    "low".into(),
                    close.iter().map(|c| c - 1.0).collect::<Vec<f64>>(),
                ),
                Column::new("close".into(), close),
                Column::new("volume".into(), vec![10.0; n]),
            ],
        )
        .unwrap()
    }

    fn put(store: &Store, name: &str, market: &str, interval: &str, ends: &[i64], base: f64) {
        let meta = BarMeta {
            source: "dnse".into(),
            market: market.into(),
            interval: interval.into(),
            suffix: String::new(),
            scale: None,
        };
        store.ingest(&frame(name, ends, base), &meta).unwrap();
    }

    fn select(names: &[&str]) -> Selection {
        Selection {
            instruments: names.iter().map(|s| (*s).to_owned()).collect(),
            ..Selection::default()
        }
    }

    #[test]
    fn minute_bars_of_two_instruments_merge_into_one_frame() {
        let dir = TempDir::new().unwrap();
        let store = Store::open(dir.path());
        // the index starts at 09:15, the future at 09:00: two grids in one dataset
        let idx: Vec<i64> = (1..=30)
            .map(|i| T0 + 2 * 3600 * NS + 15 * MIN + i * MIN)
            .collect();
        let fut: Vec<i64> = (1..=45).map(|i| T0 + 2 * 3600 * NS + i * MIN).collect();
        put(&store, "VN30", "index", "1m", &idx, 1800.0);
        put(&store, "VN30F1M", "futures", "1m", &fut, 1850.0);
        let panel = store
            .panel(&PanelSelection {
                select: select(&["VN30", "VN30F1M"]),
                interval: Some("1m".into()),
                ..PanelSelection::default()
            })
            .unwrap();
        assert_eq!(panel.frame.height(), 75);
        assert!(panel.frame.column("age_s").is_err());
        assert_eq!(panel.instruments.len(), 2);
    }

    #[test]
    fn a_clock_stamps_the_other_instrument_with_its_latest_closed_bar() {
        let dir = TempDir::new().unwrap();
        let store = Store::open(dir.path());
        let idx: Vec<i64> = (1..=10).map(|i| T0 + i * 2 * MIN).collect(); // every 2 minutes
        let fut: Vec<i64> = (1..=20).map(|i| T0 + i * MIN).collect();
        put(&store, "VN30", "index", "1m", &idx, 1800.0);
        put(&store, "VN30F1M", "futures", "1m", &fut, 1850.0);
        let panel = store
            .panel(&PanelSelection {
                select: select(&["VN30", "VN30F1M"]),
                interval: Some("1m".into()),
                align_to: Some("vn30f1m".into()),
                ..PanelSelection::default()
            })
            .unwrap();
        // the index has no bar before 00:02, so the clock bar at 00:01 has no index row
        let rows = panel.frame.height();
        assert_eq!(rows, 20 + 19);
        let ages: Vec<f64> = panel
            .frame
            .column("age_s")
            .unwrap()
            .f64()
            .unwrap()
            .iter()
            .flatten()
            .collect();
        assert!(ages.iter().all(|a| *a == 0.0 || *a == 60.0), "{ages:?}");
    }

    #[test]
    fn minutes_resample_to_60m_and_the_forming_hour_is_dropped() {
        let dir = TempDir::new().unwrap();
        let store = Store::open(dir.path());
        let ends: Vec<i64> = (1..=150).map(|i| T0 + i * MIN).collect(); // 00:01 .. 02:30
        put(&store, "X", "hose", "1m", &ends, 100.0);
        let panel = store
            .panel(&PanelSelection {
                select: select(&["X"]),
                interval: Some("60m".into()),
                ..PanelSelection::default()
            })
            .unwrap();
        assert_eq!(panel.frame.height(), 2); // the 02:00-03:00 bucket is still forming
        assert!(panel
            .instruments
            .iter()
            .all(|i| i.resampled && i.read_at == "1m"));
        let close: Vec<f64> = panel
            .frame
            .column("close")
            .unwrap()
            .f64()
            .unwrap()
            .iter()
            .flatten()
            .collect();
        assert_eq!(close, [159.0, 219.0]); // the last close of each full hour
        let volume = panel.frame.column("volume").unwrap().f64().unwrap().get(0);
        assert_eq!(volume, Some(600.0));
    }

    #[test]
    fn daily_bars_stamp_on_minute_bars_and_a_missing_clock_is_refused() {
        let dir = TempDir::new().unwrap();
        let store = Store::open(dir.path());
        let mins: Vec<i64> = (1..=300).map(|i| T0 + 2 * 3600 * NS + i * MIN).collect();
        put(&store, "FUT", "futures", "1m", &mins, 1000.0);
        let days: Vec<i64> = (1..=3)
            .map(|i| T0 - 3 * DAY + i * DAY + 8 * 3600 * NS)
            .collect();
        put(&store, "IDX", "index", "1d", &days, 1500.0);
        let request = |clock: Option<&str>| PanelSelection {
            select: select(&["FUT", "IDX"]),
            interval: Some("60m".into()),
            align_to: clock.map(str::to_owned),
            read_at: BTreeMap::from([("FUT".to_owned(), "1m".to_owned())]),
            ..PanelSelection::default()
        };
        let err = store.panel(&request(None)).unwrap_err().to_string();
        assert!(err.contains("coarser than the 60m panel"), "{err}");
        let panel = store.panel(&request(Some("FUT"))).unwrap();
        let idx = panel
            .instruments
            .iter()
            .find(|i| i.instrument == "IDX")
            .unwrap();
        assert!(idx.stamped && !idx.resampled);
        let err = store
            .panel(&PanelSelection {
                select: select(&["FUT", "IDX"]),
                interval: Some("1d".into()),
                align_to: Some("NOPE".into()),
                ..PanelSelection::default()
            })
            .unwrap_err()
            .to_string();
        assert!(err.contains("not in the selection"), "{err}");
    }

    const POOL: &str = "solana:Czfq3xZZDmsdGdUyrNLtRhGc47cXcZtLG4crryfu44zE";
    const EVM: &str = "eth:0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640";

    /// Minute bars of a mixed-case perp, a base58 pool, an all-lowercase EVM pool, a ticker
    /// stored in capitals and an upper-case alias; daily bars of the ticker too.
    fn case_store() -> (TempDir, Store) {
        let dir = TempDir::new().unwrap();
        let store = Store::open(dir.path());
        let ends: Vec<i64> = (1..=5).map(|i| T0 + i * MIN).collect();
        put(&store, "kPEPE.PERP", "perp", "1m", &ends, 1.0);
        put(&store, POOL, "dex", "1m", &ends, 2.0);
        put(&store, EVM, "dex", "1m", &ends, 3.0);
        put(&store, "BTCUSDT", "spot", "1m", &ends, 4.0);
        put(&store, "BTCUSDT", "spot", "1d", &[T0], 4.0);
        put(&store, "KPEPE_HL", "perp", "1m", &ends, 5.0);
        (dir, store)
    }

    fn names(panel: &Panel) -> Vec<&str> {
        panel
            .instruments
            .iter()
            .map(|i| i.instrument.as_str())
            .collect()
    }

    fn clocks(panel: &Panel) -> Vec<&str> {
        panel
            .instruments
            .iter()
            .filter(|i| i.clock)
            .map(|i| i.instrument.as_str())
            .collect()
    }

    #[test]
    fn instruments_are_selected_as_written_and_tickers_in_any_case() {
        let (_dir, store) = case_store();
        let panel = store
            .panel(&PanelSelection {
                select: select(&["kPEPE.PERP", POOL, EVM, "btcusdt", "KPEPE_HL"]),
                interval: Some("1m".into()),
                ..PanelSelection::default()
            })
            .unwrap();
        assert_eq!(
            names(&panel),
            ["BTCUSDT", "KPEPE_HL", EVM, "kPEPE.PERP", POOL]
        );
        let symbols: BTreeSet<&str> = panel
            .frame
            .column("symbol")
            .unwrap()
            .str()
            .unwrap()
            .iter()
            .flatten()
            .collect();
        assert_eq!(symbols.len(), 5);
        assert!(
            symbols.contains("kPEPE.PERP") && symbols.contains(POOL),
            "{symbols:?}"
        );
    }

    #[test]
    fn a_missing_name_is_reported_as_the_caller_wrote_it() {
        let (_dir, store) = case_store();
        let err = |names: &[&str]| {
            store
                .panel(&PanelSelection {
                    select: select(names),
                    interval: Some("1m".into()),
                    ..PanelSelection::default()
                })
                .unwrap_err()
                .to_string()
        };
        let e = err(&["kPEPE.PERP", "kpepe.perp"]);
        assert!(e.contains("kpepe.perp is not in the store"), "{e}");
        let e = err(&["kPEPE.PERP", "KPEPE.PERP", &POOL.to_lowercase()]);
        assert!(e.contains("KPEPE.PERP, solana:czfq"), "{e}");
        assert!(e.contains("are not in the store"), "{e}");
        let e = err(&["KPEPE.PERP"]);
        assert!(e.contains("matches no bars"), "{e}");
    }

    #[test]
    fn read_at_keys_resolve_like_the_instruments() {
        let (_dir, store) = case_store();
        let read = |key: &str, size: &str| {
            store.panel(&PanelSelection {
                select: select(&["kPEPE.PERP", "btcusdt"]),
                interval: Some("1m".into()),
                align_to: Some("kPEPE.PERP".into()),
                read_at: BTreeMap::from([(key.to_owned(), size.to_owned())]),
                ..PanelSelection::default()
            })
        };
        let btc_read_at = |panel: &Panel| {
            let btc = panel
                .instruments
                .iter()
                .find(|i| i.instrument == "BTCUSDT")
                .unwrap();
            (btc.read_at.clone(), btc.stamped)
        };
        // BTCUSDT is stored at 1m and 1d: without read_at the panel's size is read
        assert_eq!(btc_read_at(&read("x", "1m").unwrap()), ("1m".into(), false));
        assert_eq!(
            btc_read_at(&read("btcusdt", "1d").unwrap()),
            ("1d".into(), true)
        );
        assert_eq!(
            btc_read_at(&read("BTCUSDT", "1d").unwrap()),
            ("1d".into(), true)
        );
        let e = read("btcusdt", "60m").unwrap_err().to_string();
        assert!(e.contains("BTCUSDT is not stored at 60m"), "{e}");
        // a mixed-case key is matched as written; in another case it names no instrument
        let e = read("kPEPE.PERP", "1d").unwrap_err().to_string();
        assert!(e.contains("kPEPE.PERP is not stored at 1d"), "{e}");
        assert!(read("KPEPE.PERP", "1d").is_ok());
    }

    #[test]
    fn align_to_resolves_like_the_instruments() {
        let (_dir, store) = case_store();
        let clock = |name: &str| {
            store.panel(&PanelSelection {
                select: select(&["kPEPE.PERP", POOL, "btcusdt"]),
                interval: Some("1m".into()),
                align_to: Some(name.into()),
                read_at: BTreeMap::from([("btcusdt".to_owned(), "1m".to_owned())]),
                ..PanelSelection::default()
            })
        };
        assert_eq!(clocks(&clock("kPEPE.PERP").unwrap()), ["kPEPE.PERP"]);
        assert_eq!(clocks(&clock(&format!(" {POOL} ")).unwrap()), [POOL]);
        assert_eq!(clocks(&clock("btcusdt").unwrap()), ["BTCUSDT"]);
        for wrong in ["kpepe.perp", "KPEPE.PERP", "NOPE"] {
            let e = clock(wrong).unwrap_err().to_string();
            assert!(
                e.contains(&format!("align_to '{wrong}' is not in the selection")),
                "{e}"
            );
        }
    }

    #[test]
    fn with_both_spellings_stored_each_resolves_to_its_own_bars() {
        let dir = TempDir::new().unwrap();
        let store = Store::open(dir.path());
        let ends: Vec<i64> = (1..=5).map(|i| T0 + i * MIN).collect();
        put(&store, "kPEPE.PERP", "perp", "1m", &ends, 1.0);
        put(&store, "KPEPE.PERP", "perp", "1m", &ends, 100.0);
        let panel = |names: &[&str], clock: &str| {
            store
                .panel(&PanelSelection {
                    select: select(names),
                    interval: Some("1m".into()),
                    align_to: Some(clock.into()),
                    ..PanelSelection::default()
                })
                .unwrap()
        };
        let upper = panel(&["KPEPE.PERP"], "KPEPE.PERP");
        assert_eq!(names(&upper), ["KPEPE.PERP"]);
        // the mixed spelling also selects the capitals (the old rule), the clock is its own
        let mixed = panel(&["kPEPE.PERP"], "kPEPE.PERP");
        assert_eq!(names(&mixed), ["KPEPE.PERP", "kPEPE.PERP"]);
        assert_eq!(clocks(&mixed), ["kPEPE.PERP"]);
        let mixed = panel(&["kPEPE.PERP"], "KPEPE.PERP");
        assert_eq!(clocks(&mixed), ["KPEPE.PERP"]);
    }

    #[test]
    fn a_mixed_case_name_in_two_markets_is_refused() {
        let dir = TempDir::new().unwrap();
        let store = Store::open(dir.path());
        let ends: Vec<i64> = (1..=5).map(|i| T0 + i * MIN).collect();
        put(&store, "kPEPE.PERP", "perp", "1m", &ends, 1.0);
        put(&store, "kPEPE.PERP", "perp-usdc", "1m", &ends, 2.0);
        let e = store
            .panel(&PanelSelection {
                select: select(&["kPEPE.PERP"]),
                interval: Some("1m".into()),
                ..PanelSelection::default()
            })
            .unwrap_err()
            .to_string();
        assert!(
            e.contains("kPEPE.PERP exists in several markets (perp, perp-usdc)"),
            "{e}"
        );
    }

    #[test]
    fn unknown_sizes_and_missing_instruments_say_how_to_fix_it() {
        let dir = TempDir::new().unwrap();
        let store = Store::open(dir.path());
        let err = store
            .panel(&PanelSelection {
                select: select(&["A"]),
                interval: Some("1h".into()),
                ..PanelSelection::default()
            })
            .unwrap_err()
            .to_string();
        assert!(err.contains("Write 60m instead"), "{err}");
        let err = store
            .panel(&PanelSelection::default())
            .unwrap_err()
            .to_string();
        assert!(err.contains("matches no bars"), "{err}");
        put(&store, "A", "hose", "1m", &[T0 + MIN], 1.0);
        let err = store
            .panel(&PanelSelection {
                select: select(&["A", "B"]),
                ..PanelSelection::default()
            })
            .unwrap_err()
            .to_string();
        assert!(err.contains("B is not in the store"), "{err}");
    }

    /// The ends, in minutes after `T0`, of the daily panel of one `hose` stock.
    fn daily_ends(minutes: &[i64], close: Option<(&str, &str)>) -> VtResult<Vec<i64>> {
        let dir = TempDir::new().unwrap();
        let store = Store::open(dir.path());
        let ends: Vec<i64> = minutes.iter().map(|m| T0 + m * MIN).collect();
        put(&store, "FPT", "hose", "1m", &ends, 100.0);
        let closes = close
            .map(|(zone, at)| {
                let owner = ("dnse".to_owned(), "hose".to_owned());
                BTreeMap::from([(owner, (zone.to_owned(), at.to_owned()))])
            })
            .unwrap_or_default();
        let panel = store.panel(&PanelSelection {
            select: select(&["FPT"]),
            interval: Some("1d".into()),
            closes,
            ..PanelSelection::default()
        })?;
        Ok(crate::store::datetimes(&panel.frame)?
            .iter()
            .map(|t| (t - T0) / MIN)
            .collect())
    }

    #[test]
    fn a_resampled_daily_bar_ends_at_the_close_and_never_before_its_last_minute() {
        const VN: Option<(&str, &str)> = Some(("Asia/Ho_Chi_Minh", "14:45"));
        const CLOSE: i64 = 7 * 60 + 45; // 14:45 +07:00 as minutes of the UTC day
        let next = 24 * 60 + 136; // a later day, so the first one is over
                                  // the last trade at 10:12 local time (03:13 UTC as a bar end)
        let early = [136, 193, next, 2 * 24 * 60];
        assert_eq!(daily_ends(&early, VN).unwrap()[0], CLOSE);
        // the closing auction's minute ends after 14:45
        let late = [136, CLOSE + 1, next, 2 * 24 * 60];
        assert_eq!(daily_ends(&late, VN).unwrap()[0], CLOSE + 1);
        // without a known close the bar ends where its last bar ended
        assert_eq!(daily_ends(&early, None).unwrap()[0], 193);
        // 24:00 is the midnight that ends the day
        let all_day = daily_ends(&early, Some(("UTC", "24:00"))).unwrap();
        assert_eq!(all_day[0], 24 * 60);
    }

    #[test]
    fn a_close_that_cannot_be_read_is_refused() {
        for bad in [
            ("Asia/Ho_Chi_Minh", "25:00"),
            ("Asia/Ho_Chi_Minh", "1445"),
            ("Asia/Ho_Chi_Minh", "4294967295:00"),
            ("Mars/Olympus", "14:45"),
        ] {
            let bars = [136, 24 * 60 + 136];
            assert!(daily_ends(&bars, Some(bad)).is_err(), "{bad:?}");
        }
    }
}
