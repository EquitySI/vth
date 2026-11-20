# Appending realtime OHLCV bars to a Polars dataset: one frame for all symbols vs one per symbol

Date: 2026-11-17. Script: `scripts/bench_dataset_append.py`. Raw results (JSON lines): `docs/benchmarks/dataset-append-results/`.

## 1. Question

Two ways to store 1-minute (or 1-day) bars:

* **A** - one dataset per bar size for all symbols (`ohlcv_1m`, `ohlcv_1d`).
* **B** - one dataset per symbol (`vn30f1m_ohlcv_1m`, ...).

Realtime bars arrive in a Python list (the consumer's buffer). On use the list becomes a Polars frame and is
appended. A bar is re-sent while its minute forms, so **duplicates only exist in the newest minute**: dedupe
the tail (last write wins), not the whole dataset. Three workloads were measured:

1. append one record or many records,
2. append and get from several threads,
3. append, get, then resample (1m to 5m / 1h).

## 2. Method

* **Data (simulated).** `n_symbols x bars` of 1m bars, 7 columns (`datetime` UTC bar end, `symbol`, `open..volume`).
  Sizes: 30 x 20k (0.6M rows), 100 x 50k (5M), 400 x 50k (20M). 50k minutes is about 35 days of crypto bars.
* **A tick** is what the buffer holds after one minute, per symbol: the previous minute re-sent (changed),
  the new minute, the new minute updated again (3 rows, 2 of them duplicates of a key).
  Shapes: 1 record (1 symbol), 10 symbols, full tick (all symbols), catch-up (30 minutes in one buffer).
* **Correctness first.** `verify` replays 42 batches (including a catch-up batch) into every layout and compares
  with a brute-force reference (`concat` + `unique(keep="last")` + `sort`). All 7 layouts are equal to it.
* **Timing.** `time.perf_counter`, median (p50) of 12-25 appends in steady state (state grows, as in production),
  with warm-up. The list-to-DataFrame conversion is included in every append number.
* **Machine.** 12 cores, 31 GB, NVMe, Python 3.14, Polars 2.1.0 (12 threads). Absolute numbers are
  machine-specific; the ratios are the result. No numpy/pandas (repository rule).
* **Not measured.** A Rust-side implementation. The project's core is Rust; Python call overhead (about 1.6 ms
  per symbol for B, section 4.2) would be far smaller there, so B's full-tick numbers are pessimistic for Rust.

### Layouts compared

| Name | What it does on append |
|---|---|
| **A-current** | The way `services/ohlcv.py::ingest` works: concat, `unique(KEY, keep="last")` over the whole frame, `sort(symbol, datetime)`. |
| **A anti-join** | A symbol-major, dedupe the batch only, anti-join old rows on the batch keys, concat, sort. |
| **A time-major** | A sorted by `(datetime, symbol)`. The newest minutes are the physical tail: binary search (`search_sorted`) finds the cut, only the slice from the batch's first minute is deduped, the head is reused. `rechunk=True` copies the frame each time. |
| **A time-major, chunked** | Same, `rechunk=False` (a new chunk instead of a copy), full `rechunk()` every 100 appends. |
| **B** | `dict[symbol] -> DataFrame`, same tail logic per symbol (rechunk each append, or chunked/100). |
| **A hot/cold** | A time-major cold frame that appends never touch plus a small hot frame holding the newest bars; an append dedupes inside hot; hot folds into cold when it passes a size limit (20 ticks). |

## 3. Results

### 3.1 List to DataFrame (the buffer step)

| Rows | tuples `orient="row"` | dict of column lists | list of dicts |
|---|---|---|---|
| 1 | 0.03 ms | 0.18 ms | 0.02 ms |
| 100 | 0.21 | 0.30 | 0.18 |
| 1 500 | 2.7 | 2.1 | 2.4 |
| 15 000 | 26.4 | 19.2 | 24.0 |

About 1.3-1.8 microseconds per row whatever the shape; pass an explicit `schema` (avoids inference). With a
column-wise buffer (one list per column) it is about 25% faster at volume. It is a small part of every append
below except for the cheapest layouts.

### 3.2 Append (p50 ms, includes the conversion)

100 symbols x 50k bars = **5M rows**:

| Batch | A-current | A anti-join | A time-major (rechunk) | A time-major chunked | B | B chunked | A hot/cold |
|---|---|---|---|---|---|---|---|
| 1 record | 1 269 | 555 | 58 | **1.4** | 1.6 | 1.3 | 1.3 |
| 10 symbols | 1 814 | 1 065 | 48 | **1.5** | 15.6 | 8.9 | 1.4 |
| full tick | 1 956 | 1 244 | 52 | **2.3** | 162 | 85 | 2.3 |
| catch-up 30 min | 1 921 | 1 236 | 98 | 19.5 | 170 | 102 | 87 |

400 symbols x 50k bars = **20M rows**:

| Batch | A-current | A anti-join | A time-major (rechunk) | A time-major chunked | B | B chunked | A hot/cold |
|---|---|---|---|---|---|---|---|
| 1 record | 5 707 | 2 158 | 206 | 2.0 | 2.4 | 1.4 | 1.4 |
| full tick | 8 726 | 5 111 | 338 | **4.5** | 657 | 329 | 4.5 |
| catch-up 30 min | 8 546 | 4 978 | 308 | 74 | 790 | 388 | 407 |

30 symbols x 20k bars (0.6M rows), full tick: 198 / 129 / 10.2 / 1.8 / 34 / 27 / 1.7.

Reading it:

1. **The current approach costs O(total rows) per append** and grows linearly: 0.2 s at 0.6M rows, 2 s at 5M,
   8.7 s at 20M, for a 1-record append. Deduping only the batch (anti-join) halves it but is still O(N).
2. **Sorting by `(datetime, symbol)` removes the O(N) work.** The tail dedupe touches about one minute of data.
   Layout A is only fast when the frame is time-major; symbol-major forces a mid-frame insert.
3. **`rechunk=True` still copies the whole frame** (50 ms at 5M, 340 ms at 20M). Chunked appends make it a few ms, and the
   rechunk every 100 appends adds about 0.5 ms (5M) or 3.4 ms (20M) amortized. The chunked p50 above
   does not contain that periodic spike (see 3.3).
4. **B is cheap for a few symbols and does not scale with symbols per tick**: its cost is per-symbol call
   overhead (`partition_by`, search, concat, sort per symbol), about 1.6 ms x symbols touched, independent of
   history length (162 ms at 100 symbols, 657 ms at 400). A full tick every minute is fine; per-second is not.
5. **Hot/cold** matches chunked A on p50 and has bounded memory growth; the cost is the fold: mean 5.9 ms and max
   86 ms at 5M rows (one O(N) concat per fold). A catch-up burst bigger than the hot limit forces folds (87 ms / 407 ms).
6. **Catch-up** (30 minutes at once) costs mostly the batch work itself (dedupe + sort of 90k-360k rows), so every
   approach is slower than a normal tick; A time-major (rechunk each append) remains 12-28x faster than A-current.

### 3.3 Chunk fragmentation of `rechunk=False`

100 symbols x 50k bars, never rechunking:

| Appends | Chunks | Append p50 | `last(symbol, 500)` | `history(symbol)` |
|---|---|---|---|---|
| 0 | 12 | - | 8.6 ms | 8.5 ms |
| 100 | 112 | 2.1 ms | 11.0 | 11.7 |
| 1 000 | 1 012 | 3.4 | 20.6 | 21.3 |
| 2 000 | 2 012 | 5.0 | 28.3 | 30.4 |

One `rechunk()` of the whole frame costs 91 ms and brings reads back to 9.7 ms. Policy: rechunk every
100 to 200 appends (or when the chunk count passes about 100), or fold a hot tail.

### 3.4 Threads (100 symbols x 50k = 5M rows; 3-5 s runs)

Writers append ticks as fast as they can; 4 reader threads loop on `last(symbol, 500)` and (every 4th op)
`history(symbol)` with no pause (a worst case: real readers are not that hot). "min/s" = full-universe minutes
appended per second (a writer's tick is its share of the symbols).

| Strategy | Writers alone | Readers alone (last500 p50) | Both: writer | Both: reader |
|---|---|---|---|---|
| A time-major, one RLock for all | 299 min/s | 35 ms, 83 ops/s | 21.9 min/s, p50 43 ms | p50 43 ms, p95 50 ms |
| A time-major, copy-on-write | 299 min/s | 34 ms, 87 ops/s | 17.4 min/s, p50 41 ms, p95 135 | p50 34 ms |
| A time-major, COW, 4 writers (serialized) | 94 min/s | 34 ms | 2.4 min/s, p50 409 ms | p50 34 ms |
| A hot/cold, COW | 179 min/s | 34 ms | 16.9 min/s, p50 38 ms | p50 35 ms |
| B, one RLock for all | 10.6 min/s | 0.009 ms, 74 k ops/s | 10.5 min/s, p50 93 ms | **p95 90 ms** (waits for the lock) |
| B, COW, 1 writer | 10.7 min/s | 0.008 ms, 104 k ops/s | 5.6 min/s, p50 161 ms | p50 0.025 ms |
| B, per-symbol shards, 4 writers | 16.9 min/s | 0.007 ms | 11.1 min/s, p50 85 ms | p50 0.20 ms, 17 k ops/s |
| B, per-symbol shards, 8 writers | 16.5 min/s | 0.007 ms | 13.2 min/s, p50 72 ms | p50 0.39 ms, 9 k ops/s |

Reading it:

1. **Reading one symbol is a filter scan in A** (34 ms at 5M rows; the cost grows with the whole dataset) but
   a dict lookup returning the same frame in B (0.008 ms, **about 4 000x faster**, no copy).
2. **Writing is the mirror image**: A appends a minute 17-28x faster than B (299 vs 10.7 min/s).
3. **Do not read under the write lock.** B with one RLock: reader p95 jumps from 0.02 to 90 ms because a reader
   waits behind a 90 ms append. Polars frames are immutable, so a writer can build the new frame and swap the
   reference; a reader that grabbed the old reference keeps a consistent snapshot (copy-on-write). That removed
   the wait in B (reader p50 0.025 ms).
4. **Under a heavy read load A's writer stalls** (2 ms alone, 41-409 ms with 4 spinning readers): the readers' full-column
   filters use all Polars threads. It is a CPU competition, not a lock; B's lock-free single-symbol reads
   do not hurt the writer that way (the writer slows only through the GIL: 91 to 161 ms in the 1-writer COW row).
5. **Writers on B scale only up to a point**: shards x4 give 1.6x (10.7 to 16.9 min/s), x8 nothing more (the GIL
   serializes the Python part). More A writers than one do nothing; appends must be serialized there.

### 3.5 Append, get, resample

Resampling is the project's `ohlcv.resample()` (sort + `group_by` + newest-bucket rule). "Get" is the
layout's read. All numbers are p50 ms; the layout is the part that changes, the resample cost is the
same for the same input rows.

100 symbols x 50k (5M rows):

| Query | Layout | Append | Get | Resample | Total |
|---|---|---|---|---|---|
| 1 symbol, last 2 days to 5m (2 880 rows) | A-current | 1 915 | 5.6 | 1.4 | **1 922** |
| | A time-major | 50 | 9.6 | 1.4 | 61 |
| | A time-major, categorical symbol | 36 | 5.4 | 1.4 | 43 |
| | B | 148 | 0.03 | 1.4 | 149 |
| | A hot/cold | 2.0 | 9.4 | 1.5 | **13** |
| All symbols, last 2 days to 5m (290k rows) | A-current | 1 931 | 7.6 | 33 | 1 972 |
| | A time-major | 52 | 0.3 | 47 | 98 |
| | A time-major, categorical | 36 | 6.3 | 45 | 88 |
| | B | 158 | 25 | 40 | 223 |
| | A hot/cold | 2.0 | 0.4 | 47 | **50** |
| All symbols, full history to 1h (5M rows) | A-current | 2 006 | 0.2 | 503 | 2 509 |
| | A time-major | 83 | 0.04 | 1 273 | 1 356 |
| | B | 170 | 0.9 | 439 | 610 |
| | A hot/cold | 2.0 | 0.2 | 1 333 | 1 335 |

400 symbols x 50k (20M rows), 1 symbol last 2 days to 5m: A-current 8 792 total; A time-major 374; A categorical
195; B 664; hot/cold **32**. All symbols last 2 days: A-current 8 959; A time-major 533; B 925; hot/cold 215.

Reading it:

1. **Resample cost depends on rows resampled, not on the layout** (1.4 ms for 2 880 rows, 40-47 ms for 290k rows,
   0.4-1.3 s for 5M rows). Resample the window that changed (the last buckets), not the history.
2. **The layout decides append and get.** Single symbol from A is a full-column filter (5-10 ms at 5M, 12-27 ms at 20M);
   a `Categorical` symbol column halves it. "All symbols since time t" is a free slice in time-major A
   (0.3 ms), a 25-100 ms concat in B.
3. **`resample()` sorts by `(symbol, datetime)`.** On a time-major frame that is a full 5M-row sort (1 273 ms vs 503 ms on
   symbol-major). For whole-history all-symbol resamples use `group_by_dynamic(group_by="symbol")`: 441 ms vs 528 ms
   (100 x 50k) and 1 556 vs 2 142 ms (400 x 50k) on the same input, or keep the frame sorted accordingly for that job.
4. For small, frequent queries (the realtime case) hot/cold wins every row because the append is about 2 ms.

### 3.6 Persisted store (Parquet on NVMe)

100 symbols, store at 1M / 5M / 20M rows, p50 ms to append (D1 uses the real `ohlcv.ingest`, 12 columns):

| Impl | 1 record: 1M | 5M | 20M | Full tick: 1M | 5M | 20M |
|---|---|---|---|---|---|---|
| **D1** one file, read all + `unique` + sort + rewrite (current) | 433 | 2 273 | **10 111** | 834 | 4 398 | **19 785** |
| **D2** file per symbol (read + rewrite touched files, 8 threads) | 4.5 | 11.6 | 19.3 | 133 | 331 | 1 002 |
| **D5** file per UTC day, all symbols (rewrite today's file only) | 21.5 | 20.5 | 23.4 | 22 | 19 | 21 |
| **D3** append-only tiny segment file per batch | 1.0 | 1.0 | 0.9 | 1.6 | 1.4 | 1.6 |

Read last 500 bars of one symbol (ms): D1 4.9 / 7.2 / 12.6; D2 1.6 / 4.3 / 3.5; D5 4.7 / 5.8 / 4.9.
Store size: D1 8 / 43 / 202 MB; D2 12 / 52 / 207 MB (100 files); D5 11 / 56 / 224 MB (7 / 35 / 139 files).

Segments (D3): reading the last 500 bars of one symbol after n segments of one live day: 1 segment 12.5 ms,
60 -> 14.5, 240 -> 22.6, 720 -> 48, 1 440 -> 81 ms (about +0.05 ms per segment). Compacting 1 440 segments plus the
base into one file takes 440 ms. So segments need a compaction (hourly or on a segment count).

Reading it:

1. **D1, the current store, is O(whole store) per append**: 10-20 s at 20M rows, and `_LOCK` is held for all of it.
2. **File per day (D5) is constant**: it rewrites at most one day of all symbols (about 144k rows), 20 ms whatever
   the history (and whatever the batch). It keeps a time-major, single-dataset view for A.
3. **File per symbol (D2) is quick for a single symbol but a full tick rewrites 100 files** (1 s at 20M),
   linear in symbols and in history per symbol.
4. **Segments** are the cheapest append (about 1 ms) and a good fit for a live feed, at the price of read-side dedupe and compaction.

## 4. Review of the project's store

Observations from `vector_trading/services/ohlcv.py` and `downloads.py`, combined with the numbers above:

1. `ingest()` reads the whole `data/store/ohlcv.parquet`, concatenates, runs `unique(5-column key)`, sorts by
   `(source, market, symbol, interval, datetime)`, compares with the old frame (`merged.equals(old)`) and rewrites the
   file. That is three O(N) passes and a full write per call. **Each live poll of each live dataset calls it**, serialised
   by `_LOCK`. Today's store has 134 501 rows (2.5 MB): the cost is tens of ms (extrapolated from D1 at 1M rows =
   433 ms, not measured). At 5M rows each call blocks every other ingest for 2-4 s; at 20M, 10-20 s.
2. The store is **one frame for all intervals** and sorted symbol-major; this is the worst combination for realtime
   appends (section 3.2: A-current) and makes a "newest minute" not a tail.
3. `ingest()` returns `merged.height - old.height or 1`, so overwriting an existing bar reports 1 and a mix of new
   and overwritten bars reports only the new ones. Minor, but live code compares counts.
4. `resample()` sorts the input by `(symbol, datetime)` each call, which is a whole sort for a time-major input.
5. The duplicate-tail requirement is already respected in meaning (last write wins) but is implemented as a global
   dedupe. A tail dedupe gives the same result: verified against the reference on 42 batches for all layouts.

## 5. Recommendation

For **bars read together across symbols** (panels, backtests, cross-sectional alphas, `panel_frame`, resample of all
symbols), which is this project's main use:

1. **Use layout A (one dataset per bar size)**, sorted by **`(datetime, symbol)`**, not symbol-major.
   A is 17-28x faster to append (299 vs 10.7 full-universe minutes/s) and "all symbols since t" is a free slice.
2. **Dedupe the tail only.** Dedupe the batch (`unique(keep="last")`), find the cut with `search_sorted` on the
   batch's first `datetime`, drop old rows with the same keys in the slice from the cut, concat head + slice.
   Never call `unique` on the whole dataset in the realtime path.
3. **Keep a hot tail in memory.** Append only to a small hot frame (the last day or two); fold into cold when it grows,
   or use `concat(rechunk=False)` with a `rechunk()` every 100-200 appends. Per-append cost: 1.4-4.5 ms for
   5M-20M rows.
4. **Copy-on-write, single writer.** Build the new frame, swap the reference; readers take no lock and keep a
   snapshot. Never read under the write lock (reader p95 90 ms in the test).
5. **Persist by day or by segment, not as one file.** A file per UTC day for all symbols (D5, about 20 ms per append
   at any history length) or append-only segments compacted hourly (D3, about 1 ms per append). Keep the
   existing single `ohlcv.parquet` only as an export.
6. **Make `symbol` a `Categorical`/`Enum` in memory** if single-symbol reads from A are frequent: it halves the filter
   (12 vs 27 ms at 20M rows).
7. **Resample the changed window only** (the last buckets of each symbol), not the history; for a whole-history
   all-symbol resample use `group_by_dynamic(group_by="symbol")` or a symbol-major copy.

Choose **layout B** only if the dominant access is **many concurrent reads of one symbol** (charts, per-symbol
alphas with a lot of readers): the read is a zero-copy dict lookup (0.008 ms vs 34 ms) and readers do not slow
the writer. Its costs are per-symbol overhead on every full tick (about 1.6 ms per symbol in Python: 162 ms
for 100 symbols, 657 ms for 400), a concat to build any all-symbol view (25-100 ms) and one file per symbol on disk.

A hybrid is possible: A as the source of truth and a lazily built per-symbol tail cache for hot UI reads. It was not benchmarked.

## 6. Caveats

* Simulated bars: no gaps, no halts, one timezone, 1-minute only; real data has uneven symbol arrival and thin symbols,
  which reduces batch sizes (favouring B and the 1-record rows).
* The chunked p50 excludes the periodic rechunk (every 100th append) and the hot/cold p50 excludes folds; means and
  maxima are listed where they matter (3.2, 3.3).
* Readers in 3.4 spin without pause; real reader load is lower. The Polars thread pool is shared by all threads.
* Python timings include interpreter overhead (batch building, per-symbol loops). A Rust implementation would
  shrink B's per-symbol overhead and the 1-3 ms conversion, not A's O(N) behaviours.
* Disk numbers are NVMe with a warm page cache; D1 at 20M rows was measured with 3-5 repeats only.
* Memory was not profiled: `rechunk=True` appends transiently hold two copies of the frame.

## 7. Reproduce

```
.venv/bin/python scripts/bench_dataset_append.py verify      # correctness of every layout (seconds)
.venv/bin/python scripts/bench_dataset_append.py convert
.venv/bin/python scripts/bench_dataset_append.py append      # --quick for the smaller sizes
.venv/bin/python scripts/bench_dataset_append.py frag
.venv/bin/python scripts/bench_dataset_append.py threads
.venv/bin/python scripts/bench_dataset_append.py resample
.venv/bin/python scripts/bench_dataset_append.py disk
.venv/bin/python scripts/bench_dataset_append.py segments
```

The full run takes about 15 minutes and uses every core; run the sections one at a time.

## 8. What was built and how it measures (Rust store, 2026-11-17)

The recommendation of section 5 was implemented as the crate `vt-io` (Rust, Polars) and exposed to
Python as `_core.Store` (Spec 27 section 6a, decision D-66). One time-major dataset per bar size
(`1m`, `1d`), Parquet files by UTC day (1m) and year (1d), tail-only dedupe, newest partitions in memory,
panels (merge, resample, clock alignment) built in Rust and returned as `DataFrame`. Release build, same
machine, 100 symbols of 1m bars, `python scripts/bench_dataset_append.py rust`.

Append, median ms (a tick = every symbol: the previous minute re-sent, the new minute, the new minute
updated; the call includes turning the column lists into a frame):

| Store size | Old Python store, one file, full tick | **Rust store, full tick** | **Rust store, 1 record** |
|---|---|---|---|
| 1M rows | 834 | **20.0** | 19.6 |
| 5M rows | 4 398 | **16.4** | 15.6 |
| 20M rows | 19 785 | **19.9** | 17.4 |

The append no longer depends on the history: 270 times faster at 5M rows and 1 000 times at 20M. The 16-20 ms
that remain are the write of one day's Zstd file (about 144k rows); append-only segments (section 3.6, D3,
about 1 ms) would remove them and are the next step if a feed needs sub-second flushes.

Reads and panels, median ms:

| What | 1M | 5M | 20M |
|---|---|---|---|
| last day of 1 symbol (selection) | 12.5 | 12.2 | 13.1 |
| whole history of 1 symbol (selection) | 60 | 293 | 1 255 |
| panel: 1 symbol, whole history, 60m | 33 | 158 | 589 |
| panel: 30 instruments merged, last day, 1m | 64 | 43 | 44 |
| panel: 30 instruments, last day, 5m | 58 | 32 | 32 |

Reading a bounded period costs the same whatever the history, because a selection opens only the files of
its period. A whole-history read of one symbol scans every file (no per-symbol index), which is the cost
section 3.4 predicted for layout A; a per-symbol cache or sorted row groups are the follow-up if that read
becomes hot. `catalog()` also reads every file today.

Live check against the real DNSE service: 3 stocks, `VN30F1M` and the `VN30` index, 1m and 1d, downloaded
in under a second each; `VN30` + `VN30F1M` merged into one `DataFrame` (748 rows, 1m) and a 60m panel
aligned to the future; the web feed delivered quotes and the closed bars of the minute, and the store grew
by exactly those bars.
