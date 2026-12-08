//! The data cache of one process (Spec 27, section 12): the panels built from dataset files, kept
//! in memory up to a budget and evicted least recently used first.
//!
//! An entry holds every bar of the symbols it was asked for; each run gets its own shallow copy,
//! cut to its period and symbols, so the same request gives the same panel with the cache off,
//! cold, warm or after an eviction. The order of eviction is a counter, never a clock: the clock
//! of the [`CacheHost`] only dates what the status shows.

use std::collections::{BTreeMap, BTreeSet};
use std::fs::{self, Metadata};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Condvar, Mutex, MutexGuard, PoisonError};
use std::time::SystemTime;

use vt_core::error::{ErrorKind, VtError, VtResult};
use vt_core::panel::canonical_interval;
use vt_frame::DataFrame as PanelFrame;

use crate::read::{load_dataset, no_rows, DatasetCut, PYTHON_ONLY};

/// A dataset file above this size has a fingerprint of its size and its ends only (Spec 14,
/// section 5), which cannot say that the middle is unchanged.
const WHOLE_FILE_BYTES: u64 = 256 << 20;

/// What the cache asks of the process that holds it.
pub trait CacheHost: Send + Sync {
    /// The `vt1:` fingerprint of a dataset file. `trust_sidecar` says whether the fingerprint a
    /// sidecar records for this size and modification time may be taken instead of the bytes.
    fn fingerprint(&self, file: &Path, trust_sidecar: bool) -> VtResult<String>;

    /// Now, in UTC nanoseconds. It dates the status only.
    fn now_ns(&self) -> i64;

    /// A panel of `bytes` was used and not kept, because the whole budget is `budget` bytes.
    fn too_large(&self, file: &Path, bytes: u64, budget: u64);

    /// Reads the file. Tests replace it with fake panels.
    fn load(&self, file: &Path, cut: &DatasetCut, interval: Option<&str>) -> VtResult<PanelFrame> {
        load_dataset(file, cut, interval)
    }
}

/// One entry, as the status shows it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EntryStatus {
    /// The dataset file.
    pub file: PathBuf,
    /// The fingerprint of the file the entry was read from.
    pub fingerprint: String,
    /// How many symbols it holds.
    pub symbols: usize,
    /// How many rows it holds.
    pub rows: usize,
    /// Its estimated size in memory, in bytes.
    pub bytes: u64,
    /// The first bar end it holds, UTC nanoseconds.
    pub first_ns: i64,
    /// The last bar end it holds, UTC nanoseconds.
    pub last_ns: i64,
    /// How many requests it served after the load.
    pub hits: u64,
    /// When it was last asked for, UTC nanoseconds. Shown only.
    pub last_used_ns: i64,
}

/// The cache of this process, as the status shows it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CacheStatus {
    /// The budget in bytes.
    pub budget_bytes: u64,
    /// The sum of the entries in bytes.
    pub used_bytes: u64,
    /// Requests served from an entry.
    pub hits: u64,
    /// Requests that read a file.
    pub misses: u64,
    /// Entries removed to make room.
    pub evictions: u64,
    /// Panels that were larger than the whole budget.
    pub too_large: u64,
    /// Total time spent reading on misses, in milliseconds.
    pub load_ms: u64,
    /// The entries, the most recently used first.
    pub entries: Vec<EntryStatus>,
}

/// The file, the symbols (`None`: all) and the bar size asked for (`None`: inferred).
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord)]
struct Key {
    file: PathBuf,
    symbols: Option<Vec<String>>,
    interval: Option<String>,
}

impl Key {
    /// Whether a panel kept under `self` holds everything `wanted` asks for.
    fn covers(&self, wanted: &Key) -> bool {
        if self.file != wanted.file || self.interval != wanted.interval {
            return false;
        }
        match (&self.symbols, &wanted.symbols) {
            (None, _) => true,
            (Some(_), None) => false,
            (Some(held), Some(asked)) => asked.iter().all(|s| held.binary_search(s).is_ok()),
        }
    }
}

/// What tells that a file may have changed. The change time and the file's identity catch a
/// rewrite that restored the size and the modification time.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct Stat {
    size: u64,
    modified: Option<SystemTime>,
    changed: (i64, i64),
    node: (u64, u64),
}

#[cfg(unix)]
fn identity(meta: &Metadata) -> ((i64, i64), (u64, u64)) {
    use std::os::unix::fs::MetadataExt;
    ((meta.ctime(), meta.ctime_nsec()), (meta.dev(), meta.ino()))
}

#[cfg(not(unix))]
fn identity(meta: &Metadata) -> ((i64, i64), (u64, u64)) {
    let created = meta
        .created()
        .ok()
        .and_then(|t| t.duration_since(SystemTime::UNIX_EPOCH).ok());
    let created = created.map_or((0, 0), |d| (d.as_secs() as i64, d.subsec_nanos().into()));
    (created, (0, 0))
}

fn stat_of(file: &Path) -> Option<Stat> {
    let meta = fs::metadata(file).ok().filter(Metadata::is_file)?;
    let (changed, node) = identity(&meta);
    Some(Stat {
        size: meta.len(),
        modified: meta.modified().ok(),
        changed,
        node,
    })
}

#[derive(Debug)]
struct Entry {
    stat: Stat,
    fingerprint: String,
    panel: PanelFrame,
    bytes: u64,
    /// The counter's value at the last insert or hit; the smallest leaves first.
    order: u64,
    hits: u64,
    last_used_ns: i64,
}

#[derive(Debug, Default)]
struct State {
    budget: u64,
    counter: u64,
    entries: BTreeMap<Key, Entry>,
    loading: BTreeSet<Key>,
    hits: u64,
    misses: u64,
    evictions: u64,
    too_large: u64,
    load_ns: u64,
}

impl State {
    fn used(&self) -> u64 {
        self.entries.values().map(|e| e.bytes).sum()
    }

    /// Removes the least recently used entries until `incoming` more bytes fit the budget.
    fn make_room(&mut self, incoming: u64) {
        while self.used().saturating_add(incoming) > self.budget {
            let oldest = self
                .entries
                .iter()
                .min_by_key(|(_, e)| e.order)
                .map(|(key, _)| key.clone());
            let Some(key) = oldest else { return };
            self.entries.remove(&key);
            self.evictions += 1;
        }
    }

    /// The panel of an entry that holds `wanted` of the file as `stat` describes it.
    fn hit(&mut self, wanted: &Key, stat: Stat, now_ns: i64) -> Option<(PanelFrame, Key)> {
        let fits = |k: &Key, e: &Entry| k.covers(wanted) && e.stat == stat;
        let exact = self.entries.get(wanted).is_some_and(|e| e.stat == stat);
        let key = if exact {
            wanted.clone()
        } else {
            let mut covering = self.entries.iter().filter(|(k, e)| fits(k, e));
            covering.next()?.0.clone()
        };
        self.counter += 1;
        let order = self.counter;
        let entry = self.entries.get_mut(&key)?;
        entry.order = order;
        entry.hits += 1;
        entry.last_used_ns = now_ns;
        let panel = entry.panel.clone();
        self.hits += 1;
        Some((panel, key))
    }
}

enum Found {
    /// A kept panel and the key it is kept under.
    Kept(PanelFrame, Key),
    /// This thread reads the file for the key.
    Load(Stat),
}

/// The data cache: one per process.
pub struct DataCache {
    host: Arc<dyn CacheHost>,
    state: Mutex<State>,
    loaded: Condvar,
}

/// Frees the key this thread was loading, also when the load failed.
struct Claim<'a> {
    cache: &'a DataCache,
    key: &'a Key,
}

impl Drop for Claim<'_> {
    fn drop(&mut self) {
        self.cache.state().loading.remove(self.key);
        self.cache.loaded.notify_all();
    }
}

fn absolute(file: &Path) -> PathBuf {
    std::path::absolute(file).unwrap_or_else(|_| file.to_path_buf())
}

fn key_of(file: PathBuf, cut: &DatasetCut, interval: Option<&str>) -> Key {
    let mut symbols = cut.symbols.clone();
    symbols.sort();
    symbols.dedup();
    Key {
        file,
        symbols: (!symbols.is_empty()).then_some(symbols),
        interval: interval.map(|label| canonical_interval(label).to_owned()),
    }
}

/// A kept or fresh panel of `held` as the request `wanted` sees it: its own copy, cut to the
/// symbols and the period, with the bar size of those rows when none was asked for.
fn cut_to(panel: &PanelFrame, held: &Key, wanted: &Key, cut: &DatasetCut) -> VtResult<PanelFrame> {
    let empty = |error: VtError| match error.kind {
        ErrorKind::Data => no_rows(&wanted.file),
        _ => error,
    };
    let mut out = panel.shallow_copy();
    let mut narrowed = false;
    if let (true, Some(symbols)) = (held.symbols != wanted.symbols, &wanted.symbols) {
        out = out.restrict_symbols(symbols).map_err(empty)?;
        narrowed = true;
    }
    if cut.start.is_some() || cut.end.is_some() {
        let rows = out.n_rows();
        out = out.restrict_time(cut.start, cut.end).map_err(empty)?;
        narrowed = narrowed || out.n_rows() != rows;
    }
    if narrowed && wanted.interval.is_none() {
        out = out.with_inferred_interval();
    }
    Ok(out)
}

impl DataCache {
    /// An empty cache that keeps up to `budget_bytes`; 0 turns it off.
    pub fn new(budget_bytes: u64, host: Arc<dyn CacheHost>) -> DataCache {
        DataCache {
            host,
            state: Mutex::new(State {
                budget: budget_bytes,
                ..State::default()
            }),
            loaded: Condvar::new(),
        }
    }

    // The lock is never held while the host is called or a file is read.
    fn state(&self) -> MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(PoisonError::into_inner)
    }

    /// The dataset file as a panel, cut by symbols and time: from an entry when one holds it,
    /// else read once and kept when it fits the budget.
    pub fn load(
        &self,
        path: &Path,
        cut: &DatasetCut,
        interval: Option<&str>,
    ) -> VtResult<PanelFrame> {
        if self.state().budget == 0 {
            return self.host.load(path, cut, interval);
        }
        let wanted = key_of(absolute(path), cut, interval);
        loop {
            let Some(stat) = stat_of(&wanted.file) else {
                // a file that is gone: the read says so, as it does without a cache
                self.forget(&wanted.file);
                return self.host.load(path, cut, interval);
            };
            self.revalidate(&wanted.file, stat);
            let now = self.host.now_ns();
            let found = {
                let mut state = self.state();
                if let Some((panel, held)) = state.hit(&wanted, stat, now) {
                    Some(Found::Kept(panel, held))
                } else if state.loading.contains(&wanted) {
                    drop(
                        self.loaded
                            .wait(state)
                            .unwrap_or_else(PoisonError::into_inner),
                    );
                    None
                } else {
                    state.loading.insert(wanted.clone());
                    Some(Found::Load(stat))
                }
            };
            match found {
                Some(Found::Kept(panel, held)) => return cut_to(&panel, &held, &wanted, cut),
                Some(Found::Load(stat)) => return self.read(&wanted, stat, cut, interval),
                None => {}
            }
        }
    }

    /// Reads a file this thread claimed, keeps the panel when it fits, and cuts it for the run.
    fn read(
        &self,
        wanted: &Key,
        stat: Stat,
        cut: &DatasetCut,
        interval: Option<&str>,
    ) -> VtResult<PanelFrame> {
        let _claim = Claim {
            cache: self,
            key: wanted,
        };
        let started = self.host.now_ns();
        // taken before the read, so the panel is never older than its fingerprint
        let fingerprint = self.host.fingerprint(&wanted.file, true);
        let whole = DatasetCut {
            symbols: cut.symbols.clone(),
            ..DatasetCut::default()
        };
        let panel = match self.host.load(&wanted.file, &whole, interval) {
            Ok(panel) => panel,
            Err(error) => {
                let periodless = cut.start.is_none() && cut.end.is_none();
                if periodless || error.details.contains_key(PYTHON_ONLY) {
                    return Err(error);
                }
                // a bad row outside the period must not fail a run that never reads it
                return self.host.load(&wanted.file, cut, interval);
            }
        };
        let now = self.host.now_ns();
        let unchanged = stat_of(&wanted.file) == Some(stat);
        let bytes = u64::try_from(panel.estimated_bytes()).unwrap_or(u64::MAX);
        let mut over = None;
        {
            let mut state = self.state();
            state.misses += 1;
            let spent = u64::try_from(now.saturating_sub(started)).unwrap_or(0);
            state.load_ns = state.load_ns.saturating_add(spent);
            if let (true, Ok(fingerprint)) = (unchanged, fingerprint) {
                if bytes > state.budget {
                    state.too_large += u64::from(state.budget > 0);
                    over = (state.budget > 0).then_some(state.budget);
                } else {
                    state.entries.remove(wanted);
                    state.make_room(bytes);
                    state.counter += 1;
                    let entry = Entry {
                        stat,
                        fingerprint,
                        panel: panel.clone(),
                        bytes,
                        order: state.counter,
                        hits: 0,
                        last_used_ns: now,
                    };
                    state.entries.insert(wanted.clone(), entry);
                }
            }
        }
        if let Some(budget) = over {
            self.host.too_large(&wanted.file, bytes, budget);
        }
        cut_to(&panel, wanted, wanted, cut)
    }

    /// Drops the entries of a file whose content changed; the same bytes written again keep them.
    fn revalidate(&self, file: &Path, stat: Stat) {
        let stale: Vec<(Key, Stat)> = self
            .state()
            .entries
            .iter()
            .filter(|(key, entry)| key.file == file && entry.stat != stat)
            .map(|(key, entry)| (key.clone(), entry.stat))
            .collect();
        if stale.is_empty() {
            return;
        }
        let fingerprint = if stat.size > WHOLE_FILE_BYTES {
            None
        } else {
            // a sidecar vouches for a size and time: it says nothing when neither changed
            let trust = stale
                .iter()
                .all(|(_, old)| (old.size, old.modified) != (stat.size, stat.modified));
            self.host.fingerprint(file, trust).ok()
        };
        let mut state = self.state();
        for (key, old) in stale {
            let Some(entry) = state.entries.get_mut(&key) else {
                continue;
            };
            if entry.stat != old {
                continue;
            }
            if fingerprint.as_ref() == Some(&entry.fingerprint) {
                entry.stat = stat;
            } else {
                state.entries.remove(&key);
            }
        }
    }

    /// Changes the budget and evicts at once until the entries fit it.
    pub fn set_budget(&self, budget_bytes: u64) {
        let mut state = self.state();
        state.budget = budget_bytes;
        state.make_room(0);
    }

    /// Drops every entry of a dataset file: a writer of this process calls it.
    pub fn forget(&self, path: &Path) {
        let file = absolute(path);
        self.state().entries.retain(|key, _| key.file != file);
    }

    /// Empties the cache. The counts stay.
    pub fn clear(&self) {
        self.state().entries.clear();
    }

    /// What the cache holds now.
    pub fn status(&self) -> CacheStatus {
        let state = self.state();
        let mut held: Vec<(&Key, &Entry)> = state.entries.iter().collect();
        held.sort_by_key(|(_, entry)| std::cmp::Reverse(entry.order));
        let entries = held
            .into_iter()
            .map(|(key, entry)| EntryStatus {
                file: key.file.clone(),
                fingerprint: entry.fingerprint.clone(),
                symbols: entry.panel.symbols().len(),
                rows: entry.panel.n_rows(),
                bytes: entry.bytes,
                first_ns: entry.panel.start().unwrap_or(0),
                last_ns: entry.panel.end().unwrap_or(0),
                hits: entry.hits,
                last_used_ns: entry.last_used_ns,
            })
            .collect();
        CacheStatus {
            budget_bytes: state.budget,
            used_bytes: state.used(),
            hits: state.hits,
            misses: state.misses,
            evictions: state.evictions,
            too_large: state.too_large,
            load_ms: state.load_ns / 1_000_000,
            entries,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::sync::Barrier;
    use std::time::Duration;

    use polars::prelude::{Column, DataFrame};
    use tempfile::TempDir;
    use vt_core::panel::datetime_series;

    const HOUR: i64 = 3_600_000_000_000;

    /// A panel of `AAA` and `BBB` with `bars` hourly bars each, priced from `price`.
    fn fake(bars: i64, price: f64, symbols: &[String]) -> PanelFrame {
        let mut times = Vec::new();
        let mut names = Vec::new();
        let mut close = Vec::new();
        for symbol in ["AAA", "BBB"] {
            if !symbols.is_empty() && !symbols.iter().any(|s| s == symbol) {
                continue;
            }
            for bar in 1..=bars {
                times.push(bar * HOUR);
                names.push(symbol);
                close.push(price);
            }
        }
        let rows = times.len();
        let frame = DataFrame::new(
            rows,
            vec![
                datetime_series("datetime", times).unwrap().into(),
                Column::new("symbol".into(), names),
                Column::new("open".into(), close.clone()),
                Column::new("high".into(), close.clone()),
                Column::new("low".into(), close.clone()),
                Column::new("close".into(), close),
                Column::new("volume".into(), vec![1.0; rows]),
            ],
        )
        .unwrap();
        PanelFrame::new(frame, None).unwrap()
    }

    /// Fake panels: the file holds the price, and its bytes are its fingerprint.
    #[derive(Default)]
    struct Host {
        loads: AtomicUsize,
        fingerprints: AtomicUsize,
        clock: AtomicUsize,
        refused: Mutex<Vec<(u64, u64)>>,
        slow: bool,
        broken_outside_a_period: bool,
    }

    impl CacheHost for Host {
        fn fingerprint(&self, file: &Path, _trust_sidecar: bool) -> VtResult<String> {
            self.fingerprints.fetch_add(1, Ordering::SeqCst);
            fs::read_to_string(file).map_err(|e| VtError::data(e.to_string()))
        }

        fn now_ns(&self) -> i64 {
            // a clock that runs backwards: nothing may be ordered by it
            -(self.clock.fetch_add(1, Ordering::SeqCst) as i64)
        }

        fn too_large(&self, _file: &Path, bytes: u64, budget: u64) {
            self.refused.lock().unwrap().push((bytes, budget));
        }

        fn load(
            &self,
            file: &Path,
            cut: &DatasetCut,
            _interval: Option<&str>,
        ) -> VtResult<PanelFrame> {
            self.loads.fetch_add(1, Ordering::SeqCst);
            if self.slow {
                std::thread::sleep(Duration::from_millis(100));
            }
            if self.broken_outside_a_period && cut.end.is_none() {
                return Err(VtError::data("a bad row"));
            }
            let text = fs::read_to_string(file).map_err(|e| VtError::data(e.to_string()))?;
            let panel = fake(10, text.trim().parse().unwrap(), &cut.symbols);
            match cut.end {
                Some(end) => panel.restrict_time(None, Some(end)),
                None => Ok(panel),
            }
        }
    }

    fn file(dir: &TempDir, name: &str) -> PathBuf {
        let path = dir.path().join(format!("{name}.parquet"));
        fs::write(&path, "10").unwrap();
        path
    }

    fn all() -> DatasetCut {
        DatasetCut::default()
    }

    fn some(symbols: &[&str]) -> DatasetCut {
        DatasetCut {
            symbols: symbols.iter().map(|s| (*s).to_owned()).collect(),
            ..DatasetCut::default()
        }
    }

    fn one_panel() -> u64 {
        fake(10, 10.0, &[]).estimated_bytes() as u64
    }

    fn cache(budget: u64, host: Host) -> (Arc<Host>, DataCache) {
        let host = Arc::new(host);
        (Arc::clone(&host), DataCache::new(budget, host))
    }

    fn held(cache: &DataCache) -> Vec<String> {
        let entries = cache.status().entries;
        let name = |e: &EntryStatus| e.file.file_stem().unwrap().to_string_lossy().into_owned();
        entries.iter().map(name).collect()
    }

    fn loads(host: &Host) -> usize {
        host.loads.load(Ordering::SeqCst)
    }

    #[test]
    fn the_least_recently_used_entry_leaves_first() {
        let dir = TempDir::new().unwrap();
        let (a, b, c) = (file(&dir, "a"), file(&dir, "b"), file(&dir, "c"));
        let (host, cache) = cache(2 * one_panel() + 10, Host::default());
        cache.load(&a, &all(), None).unwrap();
        cache.load(&b, &all(), None).unwrap();
        cache.load(&a, &all(), None).unwrap();
        cache.load(&c, &all(), None).unwrap();
        assert_eq!(held(&cache), ["c", "a"]);
        let status = cache.status();
        assert_eq!((status.hits, status.misses, status.evictions), (1, 3, 1));
        assert!(status.used_bytes <= status.budget_bytes);
        assert_eq!(loads(&host), 3);
    }

    #[test]
    fn an_insert_evicts_until_it_fits() {
        let dir = TempDir::new().unwrap();
        let files: Vec<PathBuf> = ["a", "b", "c"].iter().map(|n| file(&dir, n)).collect();
        let (_, cache) = cache(3 * one_panel(), Host::default());
        for path in &files {
            cache.load(path, &some(&["AAA"]), None).unwrap();
        }
        assert_eq!(held(&cache).len(), 3);
        cache.load(&file(&dir, "big"), &all(), None).unwrap();
        let status = cache.status();
        assert!(status.used_bytes <= status.budget_bytes, "{status:?}");
        assert_eq!(held(&cache)[0], "big");
        cache.set_budget(one_panel());
        assert_eq!(held(&cache), ["big"]);
    }

    #[test]
    fn a_panel_larger_than_the_budget_is_used_and_not_kept() {
        let dir = TempDir::new().unwrap();
        let (a, big) = (file(&dir, "a"), file(&dir, "big"));
        let budget = one_panel() - 1;
        let (host, cache) = cache(budget, Host::default());
        cache.load(&a, &some(&["AAA"]), None).unwrap();
        let panel = cache.load(&big, &all(), None).unwrap();
        assert_eq!(panel.n_rows(), 20);
        assert_eq!(held(&cache), ["a"], "nothing is evicted for it");
        let status = cache.status();
        assert_eq!((status.too_large, status.evictions), (1, 0));
        assert_eq!(*host.refused.lock().unwrap(), [(one_panel(), budget)]);
    }

    #[test]
    fn a_budget_of_zero_keeps_nothing() {
        let dir = TempDir::new().unwrap();
        let a = file(&dir, "a");
        let (host, off) = cache(0, Host::default());
        off.load(&a, &all(), None).unwrap();
        off.load(&a, &all(), None).unwrap();
        assert_eq!(loads(&host), 2);
        assert!(host.refused.lock().unwrap().is_empty());
        let status = off.status();
        assert_eq!((status.used_bytes, status.entries.len()), (0, 0));
        let (_, on) = cache(10 * one_panel(), Host::default());
        on.load(&a, &all(), None).unwrap();
        on.set_budget(0);
        assert_eq!(on.status().used_bytes, 0);
    }

    #[test]
    fn two_threads_that_miss_one_key_load_it_once() {
        let dir = TempDir::new().unwrap();
        let a = file(&dir, "a");
        let (host, cache) = cache(
            10 * one_panel(),
            Host {
                slow: true,
                ..Host::default()
            },
        );
        let start = Barrier::new(4);
        std::thread::scope(|scope| {
            for _ in 0..4 {
                scope.spawn(|| {
                    start.wait();
                    assert_eq!(cache.load(&a, &all(), None).unwrap().n_rows(), 20);
                });
            }
        });
        assert_eq!(loads(&host), 1);
        let status = cache.status();
        assert_eq!((status.hits, status.misses), (3, 1));
    }

    #[test]
    fn forget_drops_every_entry_of_a_file() {
        let dir = TempDir::new().unwrap();
        let (a, b) = (file(&dir, "a"), file(&dir, "b"));
        let (_, cache) = cache(10 * one_panel(), Host::default());
        cache.load(&a, &some(&["AAA"]), None).unwrap();
        cache.load(&a, &some(&["BBB"]), None).unwrap();
        cache.load(&b, &all(), None).unwrap();
        cache.forget(&a);
        assert_eq!(held(&cache), ["b"]);
        cache.clear();
        assert!(held(&cache).is_empty());
    }

    #[test]
    fn the_same_bytes_written_again_keep_the_entry() {
        let dir = TempDir::new().unwrap();
        let a = file(&dir, "a");
        let (host, cache) = cache(10 * one_panel(), Host::default());
        cache.load(&a, &all(), None).unwrap();
        cache.load(&a, &all(), None).unwrap();
        assert_eq!(
            host.fingerprints.load(Ordering::SeqCst),
            1,
            "no hashing on a hit"
        );
        let replaced = dir.path().join("new");
        fs::write(&replaced, "10").unwrap();
        fs::rename(&replaced, &a).unwrap();
        cache.load(&a, &all(), None).unwrap();
        cache.load(&a, &all(), None).unwrap();
        assert_eq!(loads(&host), 1);
        assert_eq!(host.fingerprints.load(Ordering::SeqCst), 2);
    }

    #[test]
    fn a_rewrite_in_place_with_the_same_size_and_time_is_read_again() {
        let dir = TempDir::new().unwrap();
        let a = file(&dir, "a");
        let (host, cache) = cache(10 * one_panel(), Host::default());
        cache.load(&a, &all(), None).unwrap();
        let before = fs::metadata(&a).unwrap().modified().unwrap();
        fs::write(&a, "11").unwrap();
        let handle = fs::File::options().write(true).open(&a).unwrap();
        handle.set_modified(before).unwrap();
        drop(handle);
        assert_eq!(fs::metadata(&a).unwrap().modified().unwrap(), before);
        let panel = cache.load(&a, &all(), None).unwrap();
        let close = panel
            .polars()
            .column("close")
            .unwrap()
            .f64()
            .unwrap()
            .get(0);
        assert_eq!(close, Some(11.0));
        assert_eq!(loads(&host), 2);
    }

    #[test]
    fn a_file_that_is_gone_drops_its_entries_and_fails_as_without_a_cache() {
        let dir = TempDir::new().unwrap();
        let a = file(&dir, "a");
        let (_, cache) = cache(10 * one_panel(), Host::default());
        cache.load(&a, &all(), None).unwrap();
        fs::remove_file(&a).unwrap();
        assert!(cache.load(&a, &all(), None).is_err());
        assert!(held(&cache).is_empty());
    }

    #[test]
    fn periods_and_subsets_are_cut_from_one_entry() {
        let dir = TempDir::new().unwrap();
        let a = file(&dir, "a");
        let (host, cache) = cache(10 * one_panel(), Host::default());
        let early = DatasetCut {
            end: Some(3 * HOUR),
            ..all()
        };
        assert_eq!(cache.load(&a, &early, None).unwrap().n_rows(), 6);
        assert_eq!(cache.load(&a, &all(), None).unwrap().n_rows(), 20);
        let one = cache.load(&a, &some(&["BBB", "ZZZ"]), None).unwrap();
        assert_eq!(one.symbols(), ["BBB"]);
        assert_eq!(loads(&host), 1);
        assert_eq!(
            cache.status().entries.len(),
            1,
            "a subset is not kept again"
        );
        let none = DatasetCut {
            start: Some(100 * HOUR),
            ..all()
        };
        let message = cache.load(&a, &none, None).unwrap_err().message;
        assert!(message.starts_with("dataset 'a' has no rows"), "{message}");
        let message = cache.load(&a, &some(&["ZZZ"]), None).unwrap_err().message;
        assert!(message.starts_with("dataset 'a' has no rows"), "{message}");
    }

    #[test]
    fn a_bad_row_outside_the_period_is_read_without_the_cache() {
        let dir = TempDir::new().unwrap();
        let a = file(&dir, "a");
        let (_, cache) = cache(
            10 * one_panel(),
            Host {
                broken_outside_a_period: true,
                ..Host::default()
            },
        );
        let early = DatasetCut {
            end: Some(3 * HOUR),
            ..all()
        };
        assert_eq!(cache.load(&a, &early, None).unwrap().n_rows(), 6);
        assert!(held(&cache).is_empty());
        assert!(cache.load(&a, &all(), None).is_err());
        // the failed load freed its key
        assert!(cache.load(&a, &all(), None).is_err());
    }

    #[test]
    fn the_real_reader_serves_a_parquet_file() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join("majors.parquet");
        let mut frame = fake(5, 10.0, &[]).polars().clone();
        let out = fs::File::create(&path).unwrap();
        polars::prelude::ParquetWriter::new(out)
            .finish(&mut frame)
            .unwrap();
        struct Real;
        impl CacheHost for Real {
            fn fingerprint(&self, _file: &Path, _trust_sidecar: bool) -> VtResult<String> {
                Ok("vt1:x".to_owned())
            }
            fn now_ns(&self) -> i64 {
                0
            }
            fn too_large(&self, _file: &Path, _bytes: u64, _budget: u64) {}
        }
        let cache = DataCache::new(1_000_000, Arc::new(Real));
        let cold = cache.load(&path, &all(), None).unwrap();
        let warm = cache.load(&path, &all(), None).unwrap();
        let direct = load_dataset(&path, &all(), None).unwrap();
        assert!(cold.polars().equals(direct.polars()));
        assert!(warm.polars().equals(direct.polars()));
        assert!(!warm.parent().same_as(cold.parent()));
        assert_eq!(cache.status().hits, 1);
    }
}
