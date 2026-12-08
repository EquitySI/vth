//! The OHLCV store: one dataset per bar size, `1m` and `1d` (Spec 27, section 6a).
//!
//! Every bar of every market and source lives in ONE time-major dataset per bar size, sorted by
//! `(datetime, source, market, symbol)` and split into Parquet files by period:
//!
//! ```text
//! <root>/1m/2026-11-17.parquet     one file per UTC day of the bar end
//! <root>/1d/2026.parquet           one file per UTC year of the bar end
//! ```
//!
//! Realtime bars repeat: a bar is re-sent while it forms and again when it is corrected. An append
//! therefore dedupes the **tail** only (last write wins): the new rows are deduped among
//! themselves, a binary search finds where they start in the file, and only the slice from there
//! is compared. The head is reused as it is, and the newest partitions stay in memory, so an
//! append costs about the size of the batch plus one file write, whatever the history.
//!
//! One writer at a time per partition file, across processes (Spec 27, section 11.5): a writer holds
//! `<root>/.lock/<bar size>-<period>.lock` around the read, the merge and the rename. The lock file
//! counts the writes made under it, so a writer never merges into a frame another process has since
//! replaced. Readers take no lock: a file is replaced by a rename, never changed in place.

use std::collections::{BTreeMap, HashMap, VecDeque};
use std::fs::{self, File};
use std::path::{Path, PathBuf};
use std::sync::{Mutex, MutexGuard};

use chrono::{DateTime, Datelike, NaiveDate};
use polars::prelude::*;
use vt_core::error::{VtError, VtResult};
use vt_core::panel::{datetime_series, panel_datetime_dtype};

use crate::lock::{FileLock, LOCK_WAIT};
use crate::select::Selection;

/// The two bar sizes the store keeps.
pub const STORED: [&str; 2] = ["1m", "1d"];
/// Columns of a partition file. The bar size is the folder, so it is not a column on disk.
pub const FILE_COLUMNS: [&str; 11] = [
    "datetime",
    "source",
    "market",
    "symbol",
    "instrument",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "scale",
];
/// Columns of a frame read from the store (the file columns plus `interval`).
pub const READ_COLUMNS: [&str; 12] = [
    "datetime",
    "source",
    "market",
    "symbol",
    "instrument",
    "interval",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "scale",
];
/// The bar columns.
pub const BARS: [&str; 5] = ["open", "high", "low", "close", "volume"];
const PKEY: [&str; 4] = ["source", "market", "symbol", "datetime"];
const ORDER: [&str; 4] = ["datetime", "source", "market", "symbol"];
const NS_DAY: i64 = 86_400_000_000_000;
const CACHE_MAX: usize = 8;

/// Where a batch of bars comes from.
#[derive(Debug, Clone)]
pub struct BarMeta {
    /// The vendor (`dnse`).
    pub source: String,
    /// The market inside the vendor (`hose`).
    pub market: String,
    /// The bar size, `1m` or `1d`.
    pub interval: String,
    /// Added to the symbol to name the instrument (`.PERP`).
    pub suffix: String,
    /// The price multiplier already applied to the bars.
    pub scale: Option<f64>,
}

type Stamp = (u128, u64);

/// A partition in memory.
struct Cached {
    stamp: Stamp,
    /// The write count of the partition's lock when a writer read or wrote the frame. A reader
    /// holds no lock, so its entry has none and the next writer reads the file again.
    writes: Option<u64>,
    frame: DataFrame,
}

#[derive(Default)]
struct Cache {
    frames: HashMap<PathBuf, Cached>,
    order: VecDeque<PathBuf>,
}

/// The store on disk. Cheap to share: reads take a brief lock on the in-memory cache only, one
/// writer at a time in this process and one per partition across processes.
pub struct Store {
    root: PathBuf,
    write: Mutex<()>,
    cache: Mutex<Cache>,
}

fn io_err(path: &Path, what: &str, e: impl std::fmt::Display) -> VtError {
    VtError::data(format!(
        "cannot {what} {}: {e}. Check the data directory and its permissions.",
        path.display()
    ))
}

fn pl_err(what: &str, e: PolarsError) -> VtError {
    VtError::data(format!("store: cannot {what}: {e}."))
}

fn lock<T>(m: &Mutex<T>) -> VtResult<MutexGuard<'_, T>> {
    m.lock()
        .map_err(|_| VtError::internal("a store lock was poisoned by a panic in another thread"))
}

/// The bar size `interval` if the store keeps it.
pub fn stored(interval: &str) -> VtResult<&str> {
    if STORED.contains(&interval) {
        Ok(interval)
    } else {
        Err(VtError::config(format!(
            "the store keeps {} bars only, not '{interval}'. Download 1m or 1d; a bigger minute \
             bar (60m, 120m) is resampled from 1m when a panel is built.",
            STORED.join(" and ")
        )))
    }
}

fn stamp_of(meta: &fs::Metadata) -> Stamp {
    let nanos = meta
        .modified()
        .ok()
        .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
        .map_or(0, |d| d.as_nanos());
    (nanos, meta.len())
}

/// The file stem that holds a bar ending at `ns`: the UTC day (1m) or year (1d).
fn period_name(interval: &str, ns: i64) -> String {
    let secs = ns.div_euclid(1_000_000_000);
    match DateTime::from_timestamp(secs, 0) {
        Some(t) if interval == "1m" => t.format("%Y-%m-%d").to_string(),
        Some(t) => format!("{:04}", t.year()),
        None => "invalid".to_owned(),
    }
}

/// The `[first, last]` bar ends a partition named `name` can hold, in nanoseconds.
fn period_span(interval: &str, name: &str) -> Option<(i64, i64)> {
    if interval == "1m" {
        let day = NaiveDate::parse_from_str(name, "%Y-%m-%d").ok()?;
        let first = day.and_hms_opt(0, 0, 0)?.and_utc().timestamp() * 1_000_000_000;
        return Some((first, first + NS_DAY - 1));
    }
    let year: i32 = name.parse().ok()?;
    let first = NaiveDate::from_ymd_opt(year, 1, 1)?
        .and_hms_opt(0, 0, 0)?
        .and_utc()
        .timestamp()
        * 1_000_000_000;
    let next = NaiveDate::from_ymd_opt(year + 1, 1, 1)?
        .and_hms_opt(0, 0, 0)?
        .and_utc()
        .timestamp()
        * 1_000_000_000;
    Some((first, next - 1))
}

pub(crate) fn datetimes(frame: &DataFrame) -> VtResult<Vec<i64>> {
    column_times(frame, "datetime")
}

/// UTC nanoseconds of a datetime column.
pub(crate) fn column_times(frame: &DataFrame, name: &str) -> VtResult<Vec<i64>> {
    let column = frame
        .column(name)
        .map_err(|e| pl_err(&format!("read the {name} column"), e))?;
    let dt = column
        .datetime()
        .map_err(|e| pl_err(&format!("read the {name} column"), e))?;
    Ok(dt.phys.iter().map(|v| v.unwrap_or(0)).collect())
}

/// The columns of a partition in their types: UTC nanosecond datetime, text keys, `f64` numbers.
fn normalize(frame: &DataFrame) -> VtResult<DataFrame> {
    let frame = frame
        .select(FILE_COLUMNS)
        .map_err(|e| pl_err("select the store columns", e))?;
    let mut columns: Vec<Column> = Vec::with_capacity(FILE_COLUMNS.len());
    for name in FILE_COLUMNS {
        let column = frame.column(name).map_err(|e| pl_err("read a column", e))?;
        let want = match name {
            "datetime" => panel_datetime_dtype(),
            "source" | "market" | "symbol" | "instrument" => DataType::String,
            _ => DataType::Float64,
        };
        let cast = if column.dtype() == &want {
            column.clone()
        } else if name == "datetime" {
            // another unit or zone: go through the physical value of the stored unit
            column
                .cast(&DataType::Datetime(TimeUnit::Nanoseconds, None))
                .and_then(|c| c.cast(&want))
                .map_err(|e| pl_err("cast the datetime column", e))?
        } else {
            column
                .cast(&want)
                .map_err(|e| pl_err(&format!("cast column '{name}'"), e))?
        };
        columns.push(cast);
    }
    DataFrame::new(frame.height(), columns).map_err(|e| pl_err("build the frame", e))
}

fn sort_order(frame: &DataFrame) -> VtResult<DataFrame> {
    frame
        .sort(
            ORDER,
            SortMultipleOptions::default().with_maintain_order(true),
        )
        .map_err(|e| pl_err("sort the bars", e))
}

/// `old` with `new` upserted (last write wins) and the number of new rows that were absent or
/// different. Only the slice of `old` from the first new bar is compared; the head is reused.
/// `old` must be sorted by `(datetime, source, market, symbol)`; so is the result.
pub fn merge_tail(old: Option<&DataFrame>, new: &DataFrame) -> VtResult<(DataFrame, usize)> {
    let subset: Vec<String> = PKEY.iter().map(|s| (*s).to_owned()).collect();
    let new = new
        .unique_stable(Some(&subset), UniqueKeepStrategy::Last, None)
        .map_err(|e| pl_err("dedupe the new bars", e))?;
    let new = sort_order(&new)?;
    let Some(old) = old.filter(|o| o.height() > 0) else {
        let n = new.height();
        return Ok((new, n));
    };
    let first = datetimes(&new)?.first().copied().unwrap_or(0);
    let times = datetimes(old)?;
    let cut = times.partition_point(|t| *t < first);
    let tail = old.slice(cut as i64, old.height().saturating_sub(cut));
    let same = new
        .join(
            &tail,
            FILE_COLUMNS,
            FILE_COLUMNS,
            JoinArgs::new(JoinType::Anti),
            None,
        )
        .map_err(|e| pl_err("compare with the stored tail", e))?;
    let changed = same.height();
    if changed == 0 {
        return Ok((old.clone(), 0));
    }
    let kept = tail
        .join(&new, PKEY, PKEY, JoinArgs::new(JoinType::Anti), None)
        .map_err(|e| pl_err("drop the replaced bars", e))?;
    let fresh = sort_order(
        &kept
            .vstack(&new)
            .map_err(|e| pl_err("join the tail and the new bars", e))?,
    )?;
    let head = old.slice(0, cut);
    let merged = head
        .vstack(&fresh)
        .map_err(|e| pl_err("join the head and the tail", e))?;
    Ok((merged, changed))
}

/// Splits a frame into one frame per partition name.
fn split_periods(frame: &DataFrame, interval: &str) -> VtResult<BTreeMap<String, DataFrame>> {
    let mut groups: BTreeMap<String, Vec<IdxSize>> = BTreeMap::new();
    for (i, ns) in datetimes(frame)?.into_iter().enumerate() {
        groups
            .entry(period_name(interval, ns))
            .or_default()
            .push(i as IdxSize);
    }
    let mut out = BTreeMap::new();
    for (name, rows) in groups {
        let idx = IdxCa::from_vec("idx".into(), rows);
        out.insert(
            name,
            frame
                .take(&idx)
                .map_err(|e| pl_err("split the bars by period", e))?,
        );
    }
    Ok(out)
}

impl Store {
    /// A store rooted at `root` (usually `<data dir>/store`). Nothing is created until a write.
    pub fn open(root: impl Into<PathBuf>) -> Store {
        Store {
            root: root.into(),
            write: Mutex::new(()),
            cache: Mutex::new(Cache::default()),
        }
    }

    /// The store folder.
    pub fn root(&self) -> &Path {
        &self.root
    }

    fn folder(&self, interval: &str) -> PathBuf {
        self.root.join(interval)
    }

    fn lock_path(&self, name: &str) -> PathBuf {
        self.root.join(".lock").join(format!("{name}.lock"))
    }

    /// The cross-process write lock of the partition `period` of one bar size.
    fn period_lock(&self, interval: &str, period: &str) -> VtResult<FileLock> {
        let path = self.lock_path(&format!("{interval}-{period}"));
        FileLock::acquire(path, LOCK_WAIT)
    }

    fn remember(&self, path: &Path, entry: Cached) -> VtResult<()> {
        let mut cache = lock(&self.cache)?;
        cache.order.retain(|p| p != path);
        cache.order.push_back(path.to_path_buf());
        cache.frames.insert(path.to_path_buf(), entry);
        while cache.order.len() > CACHE_MAX {
            if let Some(oldest) = cache.order.pop_front() {
                cache.frames.remove(&oldest);
            }
        }
        Ok(())
    }

    /// A partition, from memory when the file has not changed since it was cached. A writer passes
    /// the write count of the lock it holds, and takes a cached frame only if it has that count.
    fn read_part(&self, path: &Path, writes: Option<u64>) -> VtResult<Option<DataFrame>> {
        let Ok(meta) = fs::metadata(path) else {
            lock(&self.cache)?.frames.remove(path);
            return Ok(None);
        };
        let stamp = stamp_of(&meta);
        if let Some(cached) = lock(&self.cache)?.frames.get(path) {
            let current = writes.is_none() || cached.writes == writes;
            if cached.stamp == stamp && current {
                return Ok(Some(cached.frame.clone()));
            }
        }
        let file = File::open(path).map_err(|e| io_err(path, "open", e))?;
        let raw = ParquetReader::new(file)
            .finish()
            .map_err(|e| io_err(path, "read", e))?;
        let frame = normalize(&raw)?;
        let entry = Cached {
            stamp,
            writes,
            frame: frame.clone(),
        };
        self.remember(path, entry)?;
        Ok(Some(frame))
    }

    fn write_part(&self, path: &Path, frame: &DataFrame, held: &mut FileLock) -> VtResult<()> {
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent).map_err(|e| io_err(parent, "create", e))?;
        }
        let mut flat = frame.clone();
        flat.rechunk_mut();
        let tmp = path.with_extension("tmp");
        let mut file = File::create(&tmp).map_err(|e| io_err(&tmp, "create", e))?;
        ParquetWriter::new(&mut file)
            .with_compression(ParquetCompression::Zstd(None))
            .with_row_group_size(Some(100_000))
            .finish(&mut flat)
            .map_err(|e| io_err(&tmp, "write", e))?;
        drop(file);
        // counted before the rename: a writer that dies in between only costs the others a re-read
        let writes = held.count_write()?;
        // a reader sees the old file or the new one, never half of one
        fs::rename(&tmp, path).map_err(|e| io_err(path, "replace", e))?;
        let meta = fs::metadata(path).map_err(|e| io_err(path, "stat", e))?;
        let entry = Cached {
            stamp: stamp_of(&meta),
            writes: Some(writes),
            frame: frame.clone(),
        };
        self.remember(path, entry)
    }

    /// The files of one bar size that can hold bars in `[start, end]`, oldest first. Names say
    /// the period, so a narrow selection never opens the others.
    pub fn part_files(
        &self,
        interval: &str,
        start: Option<i64>,
        end: Option<i64>,
    ) -> VtResult<Vec<PathBuf>> {
        let folder = self.folder(interval);
        let Ok(entries) = fs::read_dir(&folder) else {
            return Ok(Vec::new());
        };
        let mut files: Vec<PathBuf> = entries
            .filter_map(Result::ok)
            .map(|e| e.path())
            .filter(|p| p.extension().is_some_and(|x| x == "parquet"))
            .filter(|p| {
                let Some((first, last)) = p
                    .file_stem()
                    .and_then(|s| s.to_str())
                    .and_then(|name| period_span(interval, name))
                else {
                    return false;
                };
                start.is_none_or(|s| last >= s) && end.is_none_or(|e| first <= e)
            })
            .collect();
        files.sort();
        Ok(files)
    }

    /// Changes whenever any file of the store changes (modification time and size of every file).
    pub fn stamp(&self) -> VtResult<String> {
        let mut hash: u64 = 0xcbf2_9ce4_8422_2325;
        let mut any = false;
        for interval in STORED {
            for path in self.part_files(interval, None, None)? {
                let meta = fs::metadata(&path).map_err(|e| io_err(&path, "stat", e))?;
                let (m, size) = stamp_of(&meta);
                let line = format!("{interval}/{}:{m}:{size}|", path.display());
                for byte in line.bytes() {
                    hash ^= u64::from(byte);
                    hash = hash.wrapping_mul(0x0100_0000_01b3);
                }
                any = true;
            }
        }
        Ok(if any {
            format!("{hash:016x}")
        } else {
            "empty".to_owned()
        })
    }

    // ---- writing ----------------------------------------------------------------------------

    /// Upserts the bars of a download or a live feed (`datetime, symbol, open..volume`) into the
    /// dataset of their bar size. Returns the number of rows that are new or changed; a repeat is
    /// a no-op and rewrites nothing.
    pub fn ingest(&self, bars: &DataFrame, meta: &BarMeta) -> VtResult<usize> {
        stored(&meta.interval)?;
        if bars.height() == 0 {
            return Ok(0);
        }
        let new = self.prepare(bars, meta)?;
        let _write = lock(&self.write)?;
        self.migrate()?;
        let folder = self.folder(&meta.interval);
        let mut total = 0usize;
        for (name, part) in split_periods(&new, &meta.interval)? {
            let path = folder.join(format!("{name}.parquet"));
            let mut held = self.period_lock(&meta.interval, &name)?;
            let old = self.read_part(&path, Some(held.writes()?))?;
            let (merged, changed) = merge_tail(old.as_ref(), &part)?;
            if changed > 0 {
                self.write_part(&path, &merged, &mut held)?;
                total += changed;
            }
        }
        Ok(total)
    }

    /// The batch as file columns: the constant columns added, the types fixed.
    fn prepare(&self, bars: &DataFrame, meta: &BarMeta) -> VtResult<DataFrame> {
        let n = bars.height();
        let text = |name: &str, value: &str| Column::new(name.into(), vec![value.to_owned(); n]);
        let symbols = bars
            .column("symbol")
            .and_then(|c| c.cast(&DataType::String))
            .map_err(|e| pl_err("read the symbol column", e))?;
        let instrument: Vec<String> = symbols
            .str()
            .map_err(|e| pl_err("read the symbol column", e))?
            .iter()
            .map(|s| format!("{}{}", s.unwrap_or(""), meta.suffix))
            .collect();
        let mut columns = vec![
            bars.column("datetime")
                .map_err(|e| pl_err("read the datetime column", e))?
                .clone(),
            text("source", &meta.source),
            text("market", &meta.market),
            symbols,
            Column::new("instrument".into(), instrument),
        ];
        for name in BARS {
            columns.push(
                bars.column(name)
                    .map_err(|e| {
                        VtError::data(format!(
                            "the bars have no '{name}' column: {e}. Pass datetime, symbol, open, \
                             high, low, close and volume."
                        ))
                    })?
                    .clone(),
            );
        }
        columns.push(Column::new(
            "scale".into(),
            vec![meta.scale.unwrap_or(1.0); n],
        ));
        let frame =
            DataFrame::new(n, columns).map_err(|e| pl_err("assemble the batch of bars", e))?;
        normalize(&frame)
    }

    /// Deletes the rows a selection matches and returns how many. An empty selection is refused:
    /// it would wipe everything.
    pub fn remove(&self, selection: &Selection) -> VtResult<usize> {
        if selection.is_unrestricted() {
            return Err(VtError::config(
                "refusing to delete everything. Choose symbols, markets, sources or an interval.",
            ));
        }
        let _write = lock(&self.write)?;
        self.migrate()?;
        let sizes = self.sizes(selection)?;
        let mut removed = 0usize;
        for interval in sizes {
            for path in self.part_files(&interval, selection.start, selection.end)? {
                let Some(period) = path.file_stem().and_then(|s| s.to_str()) else {
                    continue;
                };
                let mut held = self.period_lock(&interval, period)?;
                let Some(frame) = self.read_part(&path, Some(held.writes()?))? else {
                    continue;
                };
                let tagged = tag(&frame, &interval)?;
                let predicate = selection.predicate(tagged.schema())?;
                let Some(predicate) = predicate else {
                    continue;
                };
                let doomed = tagged
                    .clone()
                    .lazy()
                    .filter(predicate.clone())
                    .collect()
                    .map_err(|e| pl_err("find the bars to delete", e))?
                    .height();
                if doomed == 0 {
                    continue;
                }
                let keep = tagged
                    .lazy()
                    .filter(predicate.not())
                    .select(FILE_COLUMNS.map(col))
                    .collect()
                    .map_err(|e| pl_err("keep the other bars", e))?;
                if keep.height() > 0 {
                    self.write_part(&path, &keep, &mut held)?;
                } else {
                    held.count_write()?;
                    fs::remove_file(&path).map_err(|e| io_err(&path, "delete", e))?;
                    lock(&self.cache)?.frames.remove(&path);
                }
                removed += doomed;
            }
        }
        Ok(removed)
    }

    // ---- reading ----------------------------------------------------------------------------

    fn sizes(&self, selection: &Selection) -> VtResult<Vec<String>> {
        match &selection.interval {
            Some(interval) => Ok(vec![stored(interval)?.to_owned()]),
            None => Ok(STORED.iter().map(|s| (*s).to_owned()).collect()),
        }
    }

    /// The bars a selection matches, as one frame with the columns of [`READ_COLUMNS`], sorted by
    /// `(interval, datetime, source, market, symbol)`.
    pub fn select(&self, selection: &Selection) -> VtResult<DataFrame> {
        self.migrate_if_needed()?;
        let mut parts: Vec<DataFrame> = Vec::new();
        for interval in self.sizes(selection)? {
            for path in self.part_files(&interval, selection.start, selection.end)? {
                let Some(frame) = self.read_part(&path, None)? else {
                    continue;
                };
                let tagged = tag(&frame, &interval)?;
                let predicate = selection.predicate(tagged.schema())?;
                let part = match predicate {
                    Some(p) => tagged
                        .lazy()
                        .filter(p)
                        .collect()
                        .map_err(|e| pl_err("filter the bars", e))?,
                    None => tagged,
                };
                if part.height() > 0 {
                    parts.push(part);
                }
            }
        }
        let mut iter = parts.into_iter();
        let Some(mut all) = iter.next() else {
            return empty_read_frame();
        };
        for part in iter {
            all.vstack_mut(&part)
                .map_err(|e| pl_err("join the partitions", e))?;
        }
        Ok(all)
    }

    /// One row per series (source, market, instrument, symbol, bar size): the number of bars, the
    /// first and last bar end, the last close and the scale.
    pub fn catalog(&self) -> VtResult<DataFrame> {
        self.migrate_if_needed()?;
        let keys = ["source", "market", "instrument", "symbol", "interval"];
        let mut partials: Vec<DataFrame> = Vec::new();
        for interval in STORED {
            for path in self.part_files(interval, None, None)? {
                let Some(frame) = self.read_part(&path, None)? else {
                    continue;
                };
                let part = tag(&frame, interval)?
                    .lazy()
                    .group_by_stable([
                        col("source"),
                        col("market"),
                        col("instrument"),
                        col("symbol"),
                        col("interval"),
                    ])
                    .agg([
                        len().alias("rows"),
                        col("datetime").min().alias("first"),
                        col("datetime").max().alias("last"),
                        col("close").last().alias("last_close"),
                        col("scale").last().alias("scale"),
                    ])
                    .collect()
                    .map_err(|e| pl_err("summarise a partition", e))?;
                partials.push(part);
            }
        }
        let mut iter = partials.into_iter();
        let Some(mut all) = iter.next() else {
            return DataFrame::new(0, Vec::new()).map_err(|e| pl_err("build the catalog", e));
        };
        for part in iter {
            all.vstack_mut(&part)
                .map_err(|e| pl_err("join the summaries", e))?;
        }
        all.lazy()
            .group_by_stable(keys.map(col))
            .agg([
                col("rows").sum().cast(DataType::Int64),
                col("first").min(),
                col("last").max(),
                col("last_close").last(),
                col("scale").last(),
            ])
            .sort(
                ["market", "instrument", "interval"],
                SortMultipleOptions::default(),
            )
            .collect()
            .map_err(|e| pl_err("summarise the store", e))
    }

    // ---- the single-file store of earlier versions ------------------------------------------

    fn legacy(&self) -> PathBuf {
        self.root.join("ohlcv.parquet")
    }

    fn migrate_if_needed(&self) -> VtResult<()> {
        if self.legacy().is_file() {
            let _write = lock(&self.write)?;
            self.migrate()?;
        }
        Ok(())
    }

    /// Moves the single-file store of earlier versions into the two datasets, once. Bars of any
    /// other size are kept aside in `legacy/` (the store holds 1m and 1d only).
    fn migrate(&self) -> VtResult<()> {
        let old = self.legacy();
        if !old.is_file() {
            return Ok(());
        }
        let _legacy = FileLock::acquire(self.lock_path("ohlcv"), LOCK_WAIT)?;
        if !old.is_file() {
            return Ok(()); // another process moved it while this one waited
        }
        let file = File::open(&old).map_err(|e| io_err(&old, "open", e))?;
        let frame = ParquetReader::new(file)
            .finish()
            .map_err(|e| io_err(&old, "read", e))?;
        let aside = self.root.join("legacy");
        fs::create_dir_all(&aside).map_err(|e| io_err(&aside, "create", e))?;
        let sizes = frame
            .column("interval")
            .and_then(|c| c.cast(&DataType::String))
            .map_err(|e| pl_err("read the interval column", e))?;
        let names: Vec<String> = sizes
            .str()
            .map_err(|e| pl_err("read the interval column", e))?
            .iter()
            .flatten()
            .map(str::to_owned)
            .collect::<std::collections::BTreeSet<_>>()
            .into_iter()
            .collect();
        for interval in names {
            let mask = sizes
                .str()
                .map_err(|e| pl_err("read the interval column", e))?
                .equal(interval.as_str());
            let part = frame
                .filter(&mask)
                .map_err(|e| pl_err("split the old store by bar size", e))?;
            if !STORED.contains(&interval.as_str()) {
                let mut keep = part;
                let path = aside.join(format!("ohlcv_{interval}.parquet"));
                let mut out = File::create(&path).map_err(|e| io_err(&path, "create", e))?;
                ParquetWriter::new(&mut out)
                    .finish(&mut keep)
                    .map_err(|e| io_err(&path, "write", e))?;
                continue;
            }
            let part = normalize(&part)?;
            let folder = self.folder(&interval);
            for (name, chunk) in split_periods(&part, &interval)? {
                let path = folder.join(format!("{name}.parquet"));
                let mut held = self.period_lock(&interval, &name)?;
                let existing = self.read_part(&path, Some(held.writes()?))?;
                let (merged, _) = merge_tail(existing.as_ref(), &chunk)?;
                self.write_part(&path, &merged, &mut held)?;
            }
        }
        let target = aside.join("ohlcv_single_file.parquet");
        fs::rename(&old, &target).map_err(|e| io_err(&old, "move aside", e))?;
        Ok(())
    }
}

/// A partition with the `interval` column added back, in the read column order.
fn tag(frame: &DataFrame, interval: &str) -> VtResult<DataFrame> {
    frame
        .clone()
        .lazy()
        .with_column(lit(interval.to_owned()).alias("interval"))
        .select(READ_COLUMNS.map(col))
        .collect()
        .map_err(|e| pl_err("tag the bar size", e))
}

fn empty_read_frame() -> VtResult<DataFrame> {
    let mut columns: Vec<Column> = Vec::new();
    for name in READ_COLUMNS {
        let series = match name {
            "datetime" => datetime_series(name, Vec::new())?,
            "source" | "market" | "symbol" | "instrument" | "interval" => {
                Series::new_empty(name.into(), &DataType::String)
            }
            _ => Series::new_empty(name.into(), &DataType::Float64),
        };
        columns.push(series.into());
    }
    DataFrame::new(0, columns).map_err(|e| pl_err("build an empty frame", e))
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::TempDir;

    const MIN: i64 = 60_000_000_000;
    // 2026-11-16 02:00:00 UTC in nanoseconds
    const T0: i64 = 1_794_794_400_000_000_000;

    fn bars(symbol: &str, first_end: i64, count: usize, open: f64, step: i64) -> DataFrame {
        let ends: Vec<i64> = (0..count as i64)
            .map(|i| first_end + step * (i + 1))
            .collect();
        let n = ends.len();
        DataFrame::new(
            n,
            vec![
                datetime_series("datetime", ends).unwrap().into(),
                Column::new("symbol".into(), vec![symbol.to_owned(); n]),
                Column::new("open".into(), vec![open; n]),
                Column::new("high".into(), vec![open + 1.0; n]),
                Column::new("low".into(), vec![open - 1.0; n]),
                Column::new(
                    "close".into(),
                    (0..n).map(|i| open + i as f64 * 0.01).collect::<Vec<f64>>(),
                ),
                Column::new("volume".into(), vec![100.0; n]),
            ],
        )
        .unwrap()
    }

    fn meta(interval: &str) -> BarMeta {
        BarMeta {
            source: "dnse".into(),
            market: "hose".into(),
            interval: interval.into(),
            suffix: String::new(),
            scale: None,
        }
    }

    fn files(store: &Store, interval: &str) -> Vec<String> {
        store
            .part_files(interval, None, None)
            .unwrap()
            .iter()
            .filter_map(|p| p.file_name().and_then(|n| n.to_str()).map(str::to_owned))
            .collect()
    }

    fn all(store: &Store) -> DataFrame {
        store.select(&Selection::default()).unwrap()
    }

    #[test]
    fn one_dataset_per_bar_size_split_by_period() {
        let dir = TempDir::new().unwrap();
        let store = Store::open(dir.path());
        store
            .ingest(&bars("AAA", T0 - MIN, 3 * 1440, 100.0, MIN), &meta("1m"))
            .unwrap();
        let year_end = 1_767_052_800_000_000_000; // 2025-12-30: the first daily bar ends on 12-31
        store
            .ingest(
                &bars("AAA", year_end, 5, 10.0, 86_400_000_000_000),
                &meta("1d"),
            )
            .unwrap();
        assert_eq!(
            files(&store, "1m"),
            [
                "2026-11-16.parquet",
                "2026-11-17.parquet",
                "2026-11-18.parquet",
                "2026-11-19.parquet"
            ]
        );
        assert_eq!(files(&store, "1d"), ["2025.parquet", "2026.parquet"]);
        assert_eq!(all(&store).height(), 3 * 1440 + 5);
    }

    #[test]
    fn the_store_refuses_other_bar_sizes() {
        let dir = TempDir::new().unwrap();
        let store = Store::open(dir.path());
        let err = store
            .ingest(&bars("AAA", T0, 3, 1.0, MIN), &meta("60m"))
            .unwrap_err();
        assert!(err.to_string().contains("1m and 1d bars only"), "{err}");
    }

    #[test]
    fn a_resent_forming_bar_replaces_the_stored_one() {
        let dir = TempDir::new().unwrap();
        let store = Store::open(dir.path());
        store
            .ingest(&bars("AAA", T0, 200, 100.0, MIN), &meta("1m"))
            .unwrap();
        store
            .ingest(&bars("BBB", T0, 200, 50.0, MIN), &meta("1m"))
            .unwrap();
        let last_end = T0 + 200 * MIN;
        let resent = bars("AAA", last_end - MIN, 1, 123.0, MIN)
            .vstack(&bars("AAA", last_end - MIN, 1, 124.0, MIN))
            .unwrap()
            .vstack(&bars("AAA", last_end, 1, 125.0, MIN))
            .unwrap();
        // the stored last minute twice (last write wins) and the next minute
        assert_eq!(store.ingest(&resent, &meta("1m")).unwrap(), 2);
        let rows = store
            .select(&Selection {
                instruments: vec!["AAA".into()],
                ..Selection::default()
            })
            .unwrap();
        assert_eq!(rows.height(), 201);
        let times = datetimes(&rows).unwrap();
        let open_at = |t: i64| {
            let i = times.iter().position(|x| *x == t).unwrap();
            rows.column("open").unwrap().f64().unwrap().get(i).unwrap()
        };
        assert_eq!(open_at(last_end), 124.0);
        assert_eq!(open_at(last_end + MIN), 125.0);
        let bbb = store
            .select(&Selection {
                instruments: vec!["BBB".into()],
                ..Selection::default()
            })
            .unwrap();
        assert_eq!(bbb.height(), 200);
    }

    #[test]
    fn an_identical_append_changes_nothing() {
        let dir = TempDir::new().unwrap();
        let store = Store::open(dir.path());
        let frame = bars("AAA", T0, 50, 100.0, MIN);
        assert_eq!(store.ingest(&frame, &meta("1m")).unwrap(), 50);
        let stamp = store.stamp().unwrap();
        assert_eq!(store.ingest(&frame, &meta("1m")).unwrap(), 0);
        assert_eq!(store.stamp().unwrap(), stamp);
    }

    #[test]
    fn a_backfill_into_an_old_day_leaves_the_other_days_alone() {
        let dir = TempDir::new().unwrap();
        let store = Store::open(dir.path());
        store
            .ingest(&bars("AAA", T0, 2 * 1440, 100.0, MIN), &meta("1m"))
            .unwrap();
        let newest = dir.path().join("1m").join("2026-11-17.parquet");
        let before = fs::metadata(&newest).unwrap().modified().unwrap();
        store
            .ingest(&bars("BBB", T0, 30, 20.0, MIN), &meta("1m"))
            .unwrap();
        assert_eq!(fs::metadata(&newest).unwrap().modified().unwrap(), before);
        let both = store
            .select(&Selection {
                end: Some(T0 + 60 * MIN),
                ..Selection::default()
            })
            .unwrap();
        let names = both
            .column("instrument")
            .unwrap()
            .str()
            .unwrap()
            .iter()
            .flatten()
            .collect::<std::collections::BTreeSet<_>>();
        assert_eq!(names.into_iter().collect::<Vec<_>>(), ["AAA", "BBB"]);
    }

    #[test]
    fn files_are_sorted_by_time_then_symbol_and_hold_no_interval_column() {
        let dir = TempDir::new().unwrap();
        let store = Store::open(dir.path());
        let batch = bars("ZZZ", T0, 5, 1.0, MIN)
            .vstack(&bars("AAA", T0, 5, 1.0, MIN))
            .unwrap();
        store.ingest(&batch, &meta("1m")).unwrap();
        let path = dir.path().join("1m").join("2026-11-16.parquet");
        let raw = ParquetReader::new(File::open(path).unwrap())
            .finish()
            .unwrap();
        assert!(raw.column("interval").is_err());
        let times = datetimes(&raw).unwrap();
        assert!(times.windows(2).all(|w| w[0] <= w[1]));
        let first_two = raw
            .column("symbol")
            .unwrap()
            .str()
            .unwrap()
            .iter()
            .flatten()
            .take(2)
            .collect::<Vec<_>>();
        assert_eq!(first_two, ["AAA", "ZZZ"]);
    }

    #[test]
    fn remove_drops_rows_and_deletes_an_emptied_file() {
        let dir = TempDir::new().unwrap();
        let store = Store::open(dir.path());
        store
            .ingest(&bars("AAA", T0, 10, 1.0, MIN), &meta("1m"))
            .unwrap();
        store
            .ingest(&bars("BBB", T0, 10, 1.0, MIN), &meta("1m"))
            .unwrap();
        let only = |name: &str| Selection {
            instruments: vec![name.into()],
            ..Selection::default()
        };
        assert!(store.remove(&Selection::default()).is_err());
        assert_eq!(store.remove(&only("AAA")).unwrap(), 10);
        assert_eq!(all(&store).height(), 10);
        assert_eq!(store.remove(&only("BBB")).unwrap(), 10);
        assert!(files(&store, "1m").is_empty());
    }

    #[test]
    fn the_single_file_store_of_earlier_versions_is_moved_once() {
        let dir = TempDir::new().unwrap();
        let store = Store::open(dir.path());
        let mut parts: Vec<DataFrame> = Vec::new();
        for (size, step) in [
            ("1m", MIN),
            ("1d", 86_400_000_000_000),
            ("1h", 3_600_000_000_000),
        ] {
            let frame = bars("AAA", T0, 4, 5.0, step);
            let n = frame.height();
            let mut columns = vec![
                frame.column("datetime").unwrap().clone(),
                Column::new("source".into(), vec!["vietnam"; n]),
                Column::new("market".into(), vec!["hose"; n]),
                frame.column("symbol").unwrap().clone(),
                Column::new("instrument".into(), vec!["AAA"; n]),
                Column::new("interval".into(), vec![size; n]),
            ];
            for name in BARS {
                columns.push(frame.column(name).unwrap().clone());
            }
            columns.push(Column::new("scale".into(), vec![1.0; n]));
            parts.push(DataFrame::new(n, columns).unwrap());
        }
        let mut old = parts.remove(0);
        for p in parts {
            old.vstack_mut(&p).unwrap();
        }
        fs::create_dir_all(dir.path()).unwrap();
        let path = dir.path().join("ohlcv.parquet");
        ParquetWriter::new(File::create(&path).unwrap())
            .finish(&mut old)
            .unwrap();
        let catalog = store.catalog().unwrap();
        assert_eq!(catalog.height(), 2); // 1m and 1d series; the 1h bars were set aside
        assert!(!path.exists());
        assert!(dir.path().join("legacy").join("ohlcv_1h.parquet").is_file());
        assert!(dir
            .path()
            .join("legacy")
            .join("ohlcv_single_file.parquet")
            .is_file());
        assert_eq!(all(&store).height(), 8);
    }

    #[test]
    fn a_selection_opens_only_the_files_of_its_period() {
        let dir = TempDir::new().unwrap();
        let store = Store::open(dir.path());
        store
            .ingest(&bars("AAA", T0, 5 * 1440, 1.0, MIN), &meta("1m"))
            .unwrap();
        let day = 86_400_000_000_000;
        let files = store
            .part_files(
                "1m",
                Some(T0 + day + 3_600_000_000_000),
                Some(T0 + day + 7_200_000_000_000),
            )
            .unwrap();
        assert_eq!(files.len(), 1);
        assert!(files.first().unwrap().ends_with("2026-11-17.parquet"));
    }

    #[test]
    fn two_stores_on_one_folder_keep_the_bars_of_both() {
        let dir = TempDir::new().unwrap();
        // two stores share nothing in memory, as two processes do
        std::thread::scope(|scope| {
            for symbol in ["AAA", "BBB", "CCC", "DDD"] {
                let root = dir.path();
                scope.spawn(move || {
                    let store = Store::open(root);
                    for i in 0..12 {
                        let batch = bars(symbol, T0 + i * MIN, 1, 1.0, MIN);
                        store.ingest(&batch, &meta("1m")).unwrap();
                    }
                });
            }
        });
        assert_eq!(all(&Store::open(dir.path())).height(), 4 * 12);
    }

    #[test]
    fn a_writer_re_reads_a_partition_another_writer_replaced() {
        let dir = TempDir::new().unwrap();
        let first = Store::open(dir.path());
        let second = Store::open(dir.path());
        let part = dir.path().join("1m").join("2026-11-16.parquet");
        first
            .ingest(&bars("AAA", T0, 3, 1.0, MIN), &meta("1m"))
            .unwrap();
        let seen = fs::metadata(&part).unwrap().modified().unwrap();
        second
            .ingest(&bars("AAA", T0, 3, 2.0, MIN), &meta("1m"))
            .unwrap();
        // the same size and the same modification time as the file the first store cached
        File::options()
            .write(true)
            .open(&part)
            .unwrap()
            .set_modified(seen)
            .unwrap();
        first
            .ingest(&bars("BBB", T0, 1, 5.0, MIN), &meta("1m"))
            .unwrap();
        let kept = Store::open(dir.path())
            .select(&Selection {
                instruments: vec!["AAA".into()],
                ..Selection::default()
            })
            .unwrap();
        let opens = kept.column("open").unwrap().f64().unwrap();
        assert!(opens.iter().all(|v| v == Some(2.0)), "{opens:?}");
    }

    #[test]
    fn every_written_file_has_its_lock_and_the_locks_are_not_bars() {
        let dir = TempDir::new().unwrap();
        let store = Store::open(dir.path());
        store
            .ingest(&bars("AAA", T0, 3, 1.0, MIN), &meta("1m"))
            .unwrap();
        assert!(dir
            .path()
            .join(".lock")
            .join("1m-2026-11-16.lock")
            .is_file());
        assert_eq!(files(&store, "1m"), ["2026-11-16.parquet"]);
        assert_eq!(all(&store).height(), 3);
    }

    #[test]
    fn filters_apply_on_any_column() {
        let dir = TempDir::new().unwrap();
        let store = Store::open(dir.path());
        store
            .ingest(&bars("AAA", T0, 100, 10.0, MIN), &meta("1m"))
            .unwrap();
        let sel = Selection {
            filters: vec![crate::select::Filter {
                column: "close".into(),
                op: crate::select::Op::Gt,
                value: crate::select::Value::Num(10.5),
            }],
            ..Selection::default()
        };
        assert_eq!(store.select(&sel).unwrap().height(), 49);
        let bad = Selection {
            filters: vec![crate::select::Filter {
                column: "nope".into(),
                op: crate::select::Op::Eq,
                value: crate::select::Value::Num(1.0),
            }],
            ..Selection::default()
        };
        assert!(store
            .select(&bad)
            .unwrap_err()
            .to_string()
            .contains("does not exist"));
    }
}
