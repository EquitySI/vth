//! The input rules of `load_data` (Spec 14, sections 2 and 3): a file or a folder a person brings,
//! read into a panel with the notices the person should see.
//!
//! - Column names match case-insensitively; `date`, `time`, `timestamp` and `ts` name `datetime`,
//!   `ticker` and `code` name `symbol`, `vol` names `volume`. A column with the exact name wins.
//! - `adj_close` is left out, with a notice: prices are taken as they are (Spec 03, section 1.4).
//! - A folder is read as its `.parquet` files, in name order. A file without a `symbol` column
//!   takes its file name as the symbol. Only regular files directly inside the folder are read; a
//!   link or a subfolder is not followed.
//! - Times without a zone are UTC, with a notice. Dates without a time of day are stamped at the
//!   session close of that day under the profile, and refused without a profile.

use std::collections::HashMap;
use std::fs;
use std::panic::{self, AssertUnwindSafe};
use std::path::{Path, PathBuf};

use chrono::NaiveDate;
use polars::prelude::*;
use vt_core::calendar::TradingCalendar;
use vt_core::error::{VtError, VtResult};
use vt_core::profile::MarketProfile;
use vt_frame::DataFrame as PanelFrame;

use super::{cut_rows, read_csv, scan_parquet, DatasetCut, Named};

/// Each panel column a file may name another way, with its other names.
const NAMES: [(&str, &[&str]); 8] = [
    ("datetime", &["date", "time", "timestamp", "ts"]),
    ("symbol", &["ticker", "code"]),
    ("open", &[]),
    ("high", &[]),
    ("low", &[]),
    ("close", &[]),
    ("volume", &["vol"]),
    ("adj_factor", &[]),
];

/// The column that is left out of every panel.
const ADJ_CLOSE: &str = "adj_close";

/// The notice of times without a zone.
pub const NAIVE_TIMES: &str =
    "column 'datetime' has times without a time zone; they are read as UTC.";

/// A panel read from a file or folder, and the notices of the read in the order they arose.
#[derive(Debug)]
pub struct PanelRead {
    /// The panel.
    pub panel: PanelFrame,
    /// What the person should know of the read: a column left out, times read as UTC.
    pub notices: Vec<String>,
}

#[derive(Default)]
struct Notices(Vec<String>);

impl Notices {
    fn add(&mut self, text: String) {
        if !self.0.contains(&text) {
            self.0.push(text);
        }
    }
}

/// The file or folder `path` as a panel, cut by symbols and time, with its bar interval forced
/// when `interval` is given. `profile` stamps dates without a time of day at its session close.
pub fn read_panel_file(
    path: &Path,
    cut: &DatasetCut,
    interval: Option<&str>,
    profile: Option<&MarketProfile>,
) -> VtResult<PanelRead> {
    let calendar = profile.map(TradingCalendar::new).transpose()?;
    let named = Named { path };
    let mut notices = Notices::default();
    // the decoders of a damaged file may panic instead of returning an error
    let rows = panic::catch_unwind(AssertUnwindSafe(|| {
        let scan = if path.is_dir() {
            read_folder(&named, &mut notices)?
        } else {
            let scan = read_one(&named)?;
            canonical(&named, scan, None, &mut notices)?
        };
        let scan = stamp_times(&named, scan, calendar.as_ref(), &mut notices)?;
        cut_rows(&named, scan, cut)
    }))
    .map_err(|_| named.unreadable("it is damaged"))??;
    Ok(PanelRead {
        panel: PanelFrame::normalize(&rows, interval)?,
        notices: notices.0,
    })
}

fn read_one(named: &Named<'_>) -> VtResult<LazyFrame> {
    if named.path.extension().is_some_and(|x| x == "parquet") {
        scan_parquet(named)
    } else {
        Ok(read_csv(named)?.lazy())
    }
}

/// The `.parquet` files directly inside `folder`, in name order. Links and subfolders are left
/// out, so the read never leaves the folder.
pub fn folder_files(folder: &Path) -> VtResult<Vec<PathBuf>> {
    let named = Named { path: folder };
    let mut files = Vec::new();
    for entry in fs::read_dir(folder).map_err(|e| named.unreadable(e))? {
        let entry = entry.map_err(|e| named.unreadable(e))?;
        let kind = entry.file_type().map_err(|e| named.unreadable(e))?;
        let path = entry.path();
        if kind.is_file() && path.extension().is_some_and(|x| x == "parquet") {
            files.push(path);
        }
    }
    files.sort();
    Ok(files)
}

fn read_folder(named: &Named<'_>, notices: &mut Notices) -> VtResult<LazyFrame> {
    let files = folder_files(named.path)?;
    if files.is_empty() {
        return Err(VtError::data(format!(
            "folder {} has no .parquet file. Put one Parquet file per symbol in it, or give a \
             file.",
            named.file()
        )));
    }
    let mut scans = Vec::with_capacity(files.len());
    for file in &files {
        let one = Named { path: file };
        let scan = scan_parquet(&one)?;
        scans.push(canonical(&one, scan, Some(one.id()), notices)?);
    }
    concat_lf_diagonal(scans, UnionArgs::default()).map_err(|e| named.unreadable(e))
}

/// The scan with its columns under their panel names and `adj_close` left out. `symbol` is the
/// symbol of a file that has no `symbol` column.
fn canonical(
    named: &Named<'_>,
    mut scan: LazyFrame,
    symbol: Option<String>,
    notices: &mut Notices,
) -> VtResult<LazyFrame> {
    let schema = scan.collect_schema().map_err(|e| named.unreadable(e))?;
    let names: Vec<String> = schema.iter_names().map(|n| n.to_string()).collect();
    let exact = |name: &str| NAMES.iter().any(|(panel, _)| *panel == name);
    let mut used: Vec<&str> = Vec::new();
    let mut old: Vec<String> = Vec::new();
    let mut new: Vec<String> = Vec::new();
    for (panel, aliases) in NAMES {
        if names.iter().any(|n| n == panel) {
            continue;
        }
        let free = |n: &&String| !exact(n) && !used.contains(&n.as_str());
        let lower = |n: &&String| n.to_lowercase();
        let found = names
            .iter()
            .filter(free)
            .find(|n| lower(n) == panel)
            .or_else(|| {
                names
                    .iter()
                    .filter(free)
                    .find(|n| aliases.contains(&lower(n).as_str()))
            });
        if let Some(name) = found {
            used.push(name);
            old.push(name.clone());
            new.push(panel.to_owned());
        }
    }
    let dropped: Vec<&String> = names
        .iter()
        .filter(|n| n.to_lowercase() == ADJ_CLOSE && !used.contains(&n.as_str()))
        .collect();
    for name in &dropped {
        notices.add(format!(
            "column '{name}' is ignored: prices are used as they are, not adjusted."
        ));
    }
    if !dropped.is_empty() {
        scan = scan.drop(cols(dropped.iter().map(|n| n.as_str())));
    }
    let has_symbol = names.iter().chain(&new).any(|n| n == "symbol");
    if !old.is_empty() {
        scan = scan.rename(old, new, true);
    }
    match symbol {
        Some(symbol) if !has_symbol => Ok(scan.with_column(lit(symbol).alias("symbol"))),
        _ => Ok(scan),
    }
}

/// The day `days` after 1970-01-01.
fn epoch_day(days: i32) -> Option<NaiveDate> {
    NaiveDate::from_ymd_opt(1970, 1, 1)?.checked_add_signed(chrono::TimeDelta::days(days.into()))
}

/// The UTC nanoseconds of the daily bar of each day, from the session close under `calendar`.
fn stamp_days(
    named: &Named<'_>,
    days: impl Iterator<Item = Option<NaiveDate>>,
    calendar: Option<&TradingCalendar>,
) -> VtResult<Vec<Option<i64>>> {
    let calendar = calendar.ok_or_else(|| {
        VtError::data(
            "column 'datetime' holds dates without a time of day. Give a profile, so that each \
             day is stamped at its session close.",
        )
    })?;
    let mut closes: HashMap<NaiveDate, i64> = HashMap::new();
    let mut out = Vec::new();
    for day in days {
        let Some(day) = day else {
            out.push(None);
            continue;
        };
        let stamp = match closes.get(&day) {
            Some(stamp) => *stamp,
            None => {
                let stamp = calendar
                    .daily_bar_end(day)?
                    .timestamp_nanos_opt()
                    .ok_or_else(|| named.unreadable("a date is outside the years 1678 to 2261"))?;
                closes.insert(day, stamp);
                stamp
            }
        };
        out.push(Some(stamp));
    }
    Ok(out)
}

/// Text that is a date and nothing else: `YYYY-MM-DD`.
fn text_day(text: &str) -> Option<NaiveDate> {
    let text = text.trim();
    if text.len() != 10 {
        return None;
    }
    NaiveDate::parse_from_str(text, "%Y-%m-%d").ok()
}

/// Whether a text time names its zone: `Z` or an offset after the date.
fn text_has_zone(text: &str) -> bool {
    let text = text.trim();
    text.get(10..)
        .is_some_and(|time| time.contains(['Z', 'z', '+', '-']))
}

/// `datetime` as UTC nanoseconds when its values are dates; a notice when its times have no zone.
fn stamp_times(
    named: &Named<'_>,
    mut scan: LazyFrame,
    calendar: Option<&TradingCalendar>,
    notices: &mut Notices,
) -> VtResult<LazyFrame> {
    let schema = scan.collect_schema().map_err(|e| named.unreadable(e))?;
    let days: Vec<Option<NaiveDate>>;
    let mut frame = match schema.get("datetime") {
        Some(DataType::Datetime(_, None)) => {
            notices.add(NAIVE_TIMES.to_owned());
            return Ok(scan);
        }
        Some(DataType::Date) => {
            let frame = scan.collect().map_err(|e| named.unreadable(e))?;
            let column = frame.column("datetime").map_err(|e| named.unreadable(e))?;
            let physical = column.to_physical_repr();
            let numbers = physical.i32().map_err(|e| named.unreadable(e))?;
            days = numbers.iter().map(|d| d.and_then(epoch_day)).collect();
            frame
        }
        Some(DataType::String) => {
            let frame = scan.collect().map_err(|e| named.unreadable(e))?;
            let column = frame.column("datetime").map_err(|e| named.unreadable(e))?;
            let texts = column.str().map_err(|e| named.unreadable(e))?;
            let given: Vec<&str> = texts.iter().flatten().collect();
            let all_days = !given.is_empty() && given.iter().all(|t| text_day(t).is_some());
            if !all_days {
                if given.iter().any(|t| !text_has_zone(t)) {
                    notices.add(NAIVE_TIMES.to_owned());
                }
                return Ok(frame.lazy());
            }
            days = texts.iter().map(|t| t.and_then(text_day)).collect();
            frame
        }
        _ => return Ok(scan),
    };
    let stamps = stamp_days(named, days.into_iter(), calendar)?;
    let column = Column::new("datetime".into(), stamps);
    frame.with_column(column).map_err(|e| named.unreadable(e))?;
    Ok(frame.lazy())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs::File;
    use tempfile::TempDir;

    const DAY: i64 = 86_400_000_000_000;
    // 2024-01-02 00:00:00 UTC in nanoseconds
    const JAN2: i64 = 1_704_153_600_000_000_000;

    fn profile(timezone: &str, session: &str) -> MarketProfile {
        MarketProfile::from_dict(&serde_json::json!({
            "market_id": "test", "currency": "USD", "timezone": timezone,
            "trading_sessions": [session], "trading_days_per_year": 365,
            "allow_short": false, "lot_size": 1.0, "taker_fee_bps": 1.0
        }))
        .unwrap()
    }

    fn csv(dir: &TempDir, text: &str) -> PathBuf {
        let path = dir.path().join("mine.csv");
        fs::write(&path, text).unwrap();
        path
    }

    fn parquet(path: &Path, mut frame: DataFrame) {
        ParquetWriter::new(File::create(path).unwrap())
            .finish(&mut frame)
            .unwrap();
    }

    fn load(path: &Path, profile: Option<&MarketProfile>) -> VtResult<PanelRead> {
        read_panel_file(path, &DatasetCut::default(), None, profile)
    }

    fn times(panel: &PanelFrame) -> Vec<i64> {
        let column = panel
            .polars()
            .column("datetime")
            .unwrap()
            .to_physical_repr();
        column.i64().unwrap().iter().map(|t| t.unwrap()).collect()
    }

    fn texts(panel: &PanelFrame, name: &str) -> Vec<String> {
        let column = panel.polars().column(name).unwrap().clone();
        let column = column.cast(&DataType::String).unwrap();
        let column = column.str().unwrap().clone();
        column.iter().map(|s| s.unwrap().to_owned()).collect()
    }

    fn ohlcv(n: usize) -> Vec<Column> {
        ["open", "high", "low", "close", "volume"]
            .iter()
            .map(|name| Column::new((*name).into(), vec![1.0_f64; n]))
            .collect()
    }

    #[test]
    fn names_match_without_case_and_aliases_are_renamed() {
        let dir = TempDir::new().unwrap();
        let path = csv(
            &dir,
            "Date,TICKER,Open,HIGH,low,Close,Vol\n\
             2024-01-02T00:00:00Z,AAA,1,2,1,2,10\n\
             2024-01-03T00:00:00Z,AAA,2,3,2,3,10\n",
        );
        let read = load(&path, None).unwrap();
        assert_eq!(
            read.panel.columns(),
            ["datetime", "symbol", "open", "high", "low", "close", "volume"]
        );
        assert!(read.notices.is_empty(), "{:?}", read.notices);
        for alias in ["date", "time", "timestamp", "ts", "Ts"] {
            let text = format!(
                "{alias},code,open,high,low,close,vol\n2024-01-02T00:00:00Z,BBB,1,1,1,1,1\n"
            );
            let path = csv(&dir, &text);
            let read = load(&path, None).unwrap();
            assert_eq!(texts(&read.panel, "symbol"), ["BBB"], "{alias}");
            assert_eq!(times(&read.panel), [JAN2], "{alias}");
        }
    }

    #[test]
    fn the_exact_name_wins_over_an_alias() {
        let dir = TempDir::new().unwrap();
        let path = csv(
            &dir,
            "ts,datetime,symbol,open,high,low,close,volume,vol\n\
             7,2024-01-02T00:00:00Z,AAA,1,1,1,1,10,99\n",
        );
        let read = load(&path, None).unwrap();
        assert_eq!(times(&read.panel), [JAN2]);
        let volume = read
            .panel
            .polars()
            .column("volume")
            .unwrap()
            .f64()
            .unwrap()
            .get(0);
        assert_eq!(volume, Some(10.0));
        assert!(read.panel.columns().contains(&"vol".to_owned()));
    }

    #[test]
    fn adj_close_is_left_out_with_a_notice() {
        let dir = TempDir::new().unwrap();
        let path = csv(
            &dir,
            "datetime,symbol,open,high,low,close,volume,Adj_Close\n\
             2024-01-02T00:00:00Z,AAA,1,1,1,1,10,0.5\n",
        );
        let read = load(&path, None).unwrap();
        assert!(!read
            .panel
            .columns()
            .iter()
            .any(|c| c.to_lowercase() == "adj_close"));
        assert_eq!(
            read.notices,
            ["column 'Adj_Close' is ignored: prices are used as they are, not adjusted."]
        );
    }

    #[test]
    fn times_without_a_zone_are_utc_with_a_notice() {
        let dir = TempDir::new().unwrap();
        let path = csv(
            &dir,
            "datetime,symbol,open,high,low,close,volume\n2024-01-02 00:00:00,AAA,1,1,1,1,1\n",
        );
        let read = load(&path, None).unwrap();
        assert_eq!(times(&read.panel), [JAN2]);
        assert_eq!(read.notices, [NAIVE_TIMES]);

        let zoned = csv(
            &dir,
            "datetime,symbol,open,high,low,close,volume\n2024-01-02T07:00:00+07:00,AAA,1,1,1,1,1\n",
        );
        let read = load(&zoned, None).unwrap();
        assert_eq!(times(&read.panel), [JAN2]);
        assert!(read.notices.is_empty());

        for (dtype, naive) in [
            (DataType::Datetime(TimeUnit::Milliseconds, None), true),
            (
                DataType::Datetime(TimeUnit::Milliseconds, Some(TimeZone::UTC)),
                false,
            ),
        ] {
            let stamp = Column::new("datetime".into(), [JAN2 / 1_000_000])
                .cast(&dtype)
                .unwrap();
            let mut columns = vec![stamp, Column::new("symbol".into(), ["AAA"])];
            columns.extend(ohlcv(1));
            let path = dir.path().join("times.parquet");
            parquet(&path, DataFrame::new(1, columns).unwrap());
            let read = load(&path, None).unwrap();
            assert_eq!(times(&read.panel), [JAN2]);
            assert_eq!(read.notices.len(), usize::from(naive), "{dtype:?}");
        }
    }

    #[test]
    fn dates_are_stamped_at_the_session_close_of_the_profile() {
        let dir = TempDir::new().unwrap();
        let path = csv(
            &dir,
            "date,symbol,open,high,low,close,volume\n\
             2024-01-02,AAA,1,1,1,1,1\n2024-01-03,AAA,1,1,1,1,1\n",
        );
        let message = load(&path, None).unwrap_err().message;
        assert!(message.contains("dates without a time of day"), "{message}");
        assert!(message.contains("Give a profile"), "{message}");

        let crypto = profile("UTC", "00:00-24:00");
        let read_utc = load(&path, Some(&crypto)).unwrap();
        // a 24x7 UTC day ends at the next midnight
        assert_eq!(times(&read_utc.panel), [JAN2 + DAY, JAN2 + 2 * DAY]);
        assert!(read_utc.notices.is_empty());

        let hanoi = profile("Asia/Ho_Chi_Minh", "09:00-14:45");
        let read_local = load(&path, Some(&hanoi)).unwrap();
        let close = 7 * 3_600_000_000_000 + 45 * 60_000_000_000; // 14:45 at UTC+7 is 07:45 UTC
        assert_eq!(times(&read_local.panel), [JAN2 + close, JAN2 + DAY + close]);

        // a date column of a Parquet file, cut after the stamp
        let days = Column::new("Date".into(), [19_724_i32, 19_725])
            .cast(&DataType::Date)
            .unwrap();
        let mut columns = vec![days, Column::new("symbol".into(), ["AAA", "AAA"])];
        columns.extend(ohlcv(2));
        let file = dir.path().join("days.parquet");
        parquet(&file, DataFrame::new(2, columns).unwrap());
        let late = DatasetCut {
            start: Some(JAN2 + DAY + 1),
            ..DatasetCut::default()
        };
        let cut = read_panel_file(&file, &late, None, Some(&crypto)).unwrap();
        assert_eq!(times(&cut.panel), [JAN2 + 2 * DAY]);
    }

    #[test]
    fn a_folder_is_its_parquet_files_with_the_file_name_as_symbol() {
        let dir = TempDir::new().unwrap();
        for (name, close) in [("BBB", 2.0), ("AAA", 1.0)] {
            let stamps = Column::new("ts".into(), [JAN2, JAN2 + DAY]);
            let mut columns = vec![stamps];
            for name in ["open", "high", "low", "close"] {
                columns.push(Column::new(name.into(), [close, close]));
            }
            columns.push(Column::new("volume".into(), [1.0, 1.0]));
            parquet(
                &dir.path().join(format!("{name}.parquet")),
                DataFrame::new(2, columns).unwrap(),
            );
        }
        // a file with its own symbol column keeps it
        let mut columns = vec![
            Column::new("datetime".into(), [JAN2]),
            Column::new("ticker".into(), ["ZZZ"]),
        ];
        columns.extend(ohlcv(1));
        parquet(
            &dir.path().join("other.parquet"),
            DataFrame::new(1, columns).unwrap(),
        );
        fs::write(dir.path().join("notes.csv"), "not read").unwrap();
        fs::create_dir(dir.path().join("inner.parquet")).unwrap();
        #[cfg(unix)]
        std::os::unix::fs::symlink(
            dir.path().join("AAA.parquet"),
            dir.path().join("CCC.parquet"),
        )
        .unwrap();

        let names: Vec<String> = folder_files(dir.path())
            .unwrap()
            .iter()
            .map(|p| p.file_name().unwrap().to_string_lossy().into_owned())
            .collect();
        assert_eq!(names, ["AAA.parquet", "BBB.parquet", "other.parquet"]);
        let read = load(dir.path(), None).unwrap();
        assert_eq!(
            texts(&read.panel, "symbol"),
            ["AAA", "AAA", "BBB", "BBB", "ZZZ"]
        );
        let only = DatasetCut {
            symbols: vec!["BBB".to_owned()],
            ..DatasetCut::default()
        };
        let cut = read_panel_file(dir.path(), &only, Some("1d"), None).unwrap();
        assert_eq!(texts(&cut.panel, "symbol"), ["BBB", "BBB"]);
        assert_eq!(cut.panel.interval(), "1d");

        let empty = TempDir::new().unwrap();
        let message = load(empty.path(), None).unwrap_err().message;
        assert!(message.contains("has no .parquet file"), "{message}");
    }

    #[test]
    fn a_forced_interval_is_kept() {
        let dir = TempDir::new().unwrap();
        let path = csv(
            &dir,
            "datetime,symbol,open,high,low,close,volume\n\
             2024-01-02T00:00:00Z,AAA,1,1,1,1,1\n2024-01-02T01:00:00Z,AAA,1,1,1,1,1\n",
        );
        let inferred = load(&path, None).unwrap();
        assert_eq!(inferred.panel.interval(), "60m");
        let forced = read_panel_file(&path, &DatasetCut::default(), Some("4h"), None).unwrap();
        assert_eq!(forced.panel.interval(), "240m");
    }
}
