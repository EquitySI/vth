# Spec 14: Data Loading, Validation and Ingestion

| | |
|---|---|
| **Status** | Ready. **Downloading is now Python and multi-market: see [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) (D-58); sections on the Rust Binance fetcher are superseded.** The sidecar of section 8.3 was never written by the code; the one dataset format and its sidecar are [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 10 (planned, [D-117](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| **Milestone** | M1 for loader, validator, sample generator, fingerprint. M2 for the Binance fetcher. |
| **Owner lane** | DAT |
| **Code** | Rust: `crates/vt-core/src/{panel,sample,rng}.rs` (normalize, validate, sample), `crates/vt-io/src/{files,loader,fingerprint,catalog}.rs`, `crates/vt-io/src/binance/` (client, fetch); Python: `vector_trading/cli/commands/data.py` (the `data` commands) |
| **Depends on** | [03 Contracts](03_DATA_MODEL_AND_CONTRACTS.md), [07 Profiles](07_MARKET_PROFILES.md) |
| **Install** | Nothing extra: the fetcher is built into the wheel (cargo feature `binance`, on by default; a build without it makes `data fetch` fail with a `ConfigError` that says so). |

---

> **Language.** All of it is Rust. File and network access is in `vt-io` (Parquet and CSV through the
> Polars crate, the Binance client through a blocking HTTPS client); the rules about what a panel is
> (alias renaming, UTC bar-end conversion, type casts, sorting, interval inference, every validation
> rule of section 4) and the synthetic sample generator are in the pure `vt-core`
> ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md)). Python is not involved in loading data.

## 1. Scope

The user brings a file, or fetches Binance public market data with one command. The platform:

1. loads it and normalizes it to the panel contract,
2. validates it and explains every problem,
3. fingerprints it for reproducibility,
4. ships a synthetic sample so everything works offline from the first minute,
5. fetches Binance public klines and symbol filters (section 8). No other source is built in.
   Other sources are written by users as custom feeds ([Spec 15](15_PAPER_TRADING.md), section 10).

## 2. Accepted input

| Format | Notes |
|---|---|
| Parquet | Preferred. One file with all symbols. |
| CSV | Accepted by `load_data` for convenience; slower. |
| Directory of Parquet files | One file per symbol; the symbol is taken from a `symbol` column if present, otherwise from the file name. |

Column names are matched case-insensitively. These aliases are accepted and renamed:

| Canonical | Aliases |
|---|---|
| `datetime` | `date`, `time`, `timestamp`, `ts` |
| `symbol` | `ticker`, `code` |
| `volume` | `vol` |

Price adjustment columns are not supported ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md), section 1.4):
an `adj_factor` column other than `1.0` is an error, and an `adj_close` column is ignored with a notice.

## 3. `load_data`

```python
def load_data(
    path: str | Path,
    *,
    profile: str | MarketProfile | None = None,   # needed for date-only input and session checks
    symbols: Sequence[str] | None = None,         # keep only these
    start: datetime | str | None = None,
    end: datetime | str | None = None,
    interval: str | None = None,                  # force instead of inferring
    validate: bool = True,
) -> DataFrame: ...
```

Steps:

1. Read the file(s).
2. Rename aliases, select known columns plus extra numeric columns.
3. Convert `datetime`:
   - timezone-aware values are converted to UTC;
   - naive datetimes are assumed UTC, with a notice on stderr;
   - date-only values are stamped at the session close of that day using `profile`
     (a `DataError` if no profile was given). For a 24x7 UTC profile that is the next midnight.
4. Cast price and volume columns to `Float64`, `symbol` to `String`.
5. Filter by `symbols`, `start`, `end`.
6. Sort by `(symbol, datetime)`.
7. Infer the bar interval ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md), section 1.3).
8. Validate (section 4) unless `validate=False`.
9. Return a `DataFrame` carrying `interval`, the source path and the fingerprint.

## 4. Validation (`data/validate.py`)

```python
def validate_panel(frame, *, profile=None, strict=True) -> ValidationReport: ...
```

`ValidationReport` has `valid: bool`, `problems: list[Problem]`, `problem_count`. A `Problem` has
`rule`, `severity` (`error` / `warning`), `symbol`, `datetime`, `message`.

| Rule id | Severity | Check |
|---|---|---|
| `missing_column` | error | A required column is absent |
| `wrong_type` | error | A column cannot be cast to its type |
| `null_value` | error | Null in a required column |
| `duplicate_key` | error | `(symbol, datetime)` appears twice |
| `non_positive_price` | error | `open`, `high`, `low` or `close` `<= 0` |
| `high_low_order` | error | `high < max(open, close)` or `low > min(open, close)` |
| `negative_volume` | error | `volume < 0` |
| `unsupported_adj_factor` | error | `adj_factor` present and not `1.0` on every row |
| `empty_panel` | error | No rows |
| `mixed_interval` | warning | More than 5% of gaps differ from the inferred interval (after removing non-trading days and session breaks when a profile is given) |
| `outside_session` | warning | An intraday bar ends outside the profile's trading sessions |
| `non_trading_day` | warning | A bar on a weekday excluded by the profile's weekmask or on a listed holiday |
| `price_jump` | warning | Close changes by more than 50% in one bar (probably bad data) |
| `stale_symbol` | warning | A symbol whose last bar is more than 20 bars before the panel end |
| `short_history` | warning | A symbol with fewer than 60 bars |

- `load_data` raises `DataError` when any `error` problem exists. The message shows the first five
  problems and the total count.
- Warnings are printed on stderr once, as a summary by rule.
- `vth data validate FILE --json` returns the full report.

## 5. Fingerprint (`data/fingerprint.py`)

```python
def fingerprint_file(path) -> str:   # "vt1:<sha256 hex>"
```

- Files up to 256 MB: sha256 of the whole content.
- Larger files: sha256 of `size || first 64 MB || last 64 MB`.
- A directory: sha256 of the sorted list of `(relative path, file fingerprint)`.

The fingerprint is stored with every run ([Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md), section 5.2).
It identifies the **file**, so the same bars saved with a different compression give a different
fingerprint. That is accepted: the goal is to detect change, and a false alarm is harmless.

## 6. CLI

```bash
vth data inspect data/sample_crypto_panel.parquet [--json]
vth data validate data/my_panel.parquet --profile binance_spot [--json]
vth data sample -o data/sample_crypto_panel.parquet [--symbols 8] [--bars 4320] [--interval 1h] [--seed 7]
vth data convert input.csv -o data/panel.parquet --profile binance_spot      # normalize and save
vth data fetch binance --symbols BTCUSDT,ETHUSDT --interval 1h --from 2025-01-01 --to 2025-07-01 \
        -o data/binance_1h.parquet [--instruments-out data/binance_instruments.parquet] [--append] [--ndjson]
vth data list [--data-dir data] [--json]
vth data show binance_1h [--json]
vth data preview binance_1h [--limit 20] [--offset 0] [--symbol BTCUSDT] [--json]
vth data refresh binance_1h [--append] [--json | --ndjson]
```

`inspect` is fast: it reads Parquet metadata and summary statistics, not every row.

## 7. Synthetic sample generator (`data/sample.py`)

Purpose: tests, tutorials and first-run experience without any download.

| Property | Value |
|---|---|
| Default output | `data/sample_crypto_panel.parquet` (8 symbols x 4,320 hourly bars, 180 days) and `data/sample_instruments.csv` |
| Symbols | Fictional codes `SYM01USDT` .. `SYM08USDT`. Real ticker names are not used, so nobody mistakes the file for market data. |
| Calendar | 24x7, UTC. Bars stamped at their end. |
| Price process | Geometric Brownian motion with a common market factor plus symbol-specific noise; per-symbol drift and volatility drawn from fixed ranges |
| OHLC | Open gaps slightly from the previous close; high and low drawn so the OHLC rules hold |
| Volume | Log-normal, correlated with absolute return; `quote_volume` and `trades` columns are also written |
| Instruments | Per-symbol `lot_size`, `min_qty`, `min_notional`, `tick_size` of varied magnitudes, so rounding paths are exercised |
| Missing bars | One symbol starts late (listing), one has a 12-bar gap (maintenance) |
| Determinism | Fully determined by `--seed`. The committed sample uses seed 7. The generator uses its own seeded PRNG (`rng.rs`, xoshiro256**) and `libm` for `exp`/`ln`, so the table is identical on every machine; the Parquet bytes also depend on the Polars writer version, so tests compare the table, and the committed file is regenerated only deliberately. |

`--interval 1d` writes daily bars (default 720 bars), `--interval 5m` writes five-minute bars.

## 8. Binance public data fetcher (`data/sources/binance.py`)

> Superseded (D-58). The Rust fetcher, `vth data fetch` and `vth data convert` are gone from the code:
> downloads are `vth data download` and `refresh`, and files come in with `vth data import`
> ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md)). No source writes `quote_volume` or `trades`; the
> columns every dataset has are [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 10.2.

Fetches **public market data only**: no API key, no account endpoint, nothing signed. The same
client is used by the paper trading feed ([Spec 15](15_PAPER_TRADING.md), section 5), which also
lists the endpoint design, intervals and rate-limit behaviour. The values are verified by a person
(task `DAT-08`) before release.

```python
class BinanceClient:
    def __init__(self, base_url: str = "https://api.binance.com", *, transport=None): ...
    def exchange_info(self, symbols: Sequence[str] | None = None) -> pl.DataFrame: ...   # instruments table
    def klines(self, symbol: str, interval: str, start: datetime, end: datetime) -> pl.DataFrame: ...
```

| Rule | Detail |
|---|---|
| Output | Panel schema ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md), section 1): `datetime` is the bar **end** (open time plus the interval), UTC; `open high low close volume`, plus `quote_volume` and `trades` |
| Closed bars only | A bar whose end is later than the current time is dropped, so a file never contains an unfinished bar |
| Pagination | At most 1,000 rows per request; advance the start time past the last row until the end is reached. Duplicates at page borders are removed. |
| Symbols | Checked against the exchange's symbol list first; an unknown or non-trading symbol is a `DataError` naming it and suggesting the closest match |
| Resume | `--append` reads the last bar of the existing output and fetches only newer closed bars. Without it an existing output file is refused unless `--overwrite` is given. |
| Instruments | `--instruments-out` writes the instruments table (`symbol, lot_size, min_qty, min_notional, tick_size`) from the exchange's filters |
| After the fetch | The file is validated ([section 4](#4-validation-datavalidatepy)) and the summary is printed; gaps are reported, not filled |
| Failures | Rate limiting waits and retries with back-off; a network failure after the retry budget raises `DataError` with the last HTTP status. A partial output is never left behind: write to a temporary file, then rename. |
| Writes | Only to the paths the user gave |
| Terms of use | The docstring links the public data terms of use and the date they were read |
| Tests | Recorded responses in `tests/fixtures/binance/`; no network in CI. A test with the marker `network` may call the real service and is run by hand. |
| Adjustment | None. Data is as traded. |

### 8.1 Progress

`fetch` and `refresh` report `ProgressEvent`s ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md), section 5.1).

- The expected number of bars of each symbol is `ceil((end - start) / interval)`, with `end`
  clamped to the latest closed bar. If a symbol's first page shows that it started trading later,
  its total is reduced; `percent` is clamped so it never decreases.
- Weights of the overall `percent`: instruments `0 to 2`, downloading bars `2 to 95` (in proportion
  to bars received), writing the file `95 to 99`, validating and writing the sidecar `99 to 100`.
  `100.0` is reported only with the final result.
- Events are emitted at most 10 times per second and at least once per received page.

### 8.2 Cancellation

- The token is checked before each page request and while waiting (rate limits, retries). A request
  in flight is abandoned when the token is cancelled; cancelling completes within 2 seconds.
- All output goes to a temporary file in the target directory and is renamed only on success. After
  a cancel or a failure the temporary file is deleted and **an existing dataset is exactly as it
  was**. A cancelled `--append` adds nothing.
- The result of a cancelled command is `CancelledError` (exit code 4, [Spec 13](13_CLI.md),
  section 3.4).

### 8.3 Datasets and the sidecar file

> Replaced. No code writes the `vt.dataset.v1` shape below, `data sample` and `data import` write no
> sidecar today, and a stored bar size is spelled in minutes (`60m`, not `1h`; D-67). The one sidecar,
> written by every writer, is `vt.dataset.v2` ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section
> 10.5, planned, [D-117](24_DECISIONS_AND_OPEN_QUESTIONS.md)), and a dataset id follows `data.ID_RE`
> (`^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$`). The rules on atomic writes and on a fingerprint that no longer
> matches still hold.

A **dataset** is a Parquet panel in the data directory (default `data/`) with an optional sidecar
`<name>.meta.json` next to it. `<name>` is the file name without `.parquet`, matching
`^[a-z0-9_]{1,64}$` for datasets created by the tool.

```json
{"schema": "vt.dataset.v1", "name": "binance_1h", "source": "binance",
 "created_at": "2026-03-01T10:00:00Z", "updated_at": "2026-03-05T08:30:00Z",
 "recipe": {"command": "fetch", "symbols": ["BTCUSDT", "ETHUSDT"], "interval": "1h",
            "start": "2025-01-01T00:00:00Z", "end": null, "base_url": "https://api.binance.com"},
 "rows": 17280, "symbols": 2, "interval": "1h",
 "first_datetime": "2025-01-01T01:00:00Z", "last_datetime": "2026-03-05T08:00:00Z",
 "fingerprint": "vt1:...", "size_bytes": 912345}
```

- `source` is `binance`, `sample` or `import` (made by `data convert`). A Parquet file without a
  sidecar is still listed: `source` is `unknown` and the statistics come from the Parquet metadata.
- The sidecar is written atomically **after** the Parquet file. If they disagree (the fingerprint
  differs), the list marks the dataset `modified` and recomputes the statistics.
- `recipe.end: null` means "up to the latest closed bar at download time".
- `data/catalog.py` offers `list_datasets(dir)`, `get_dataset(dir, name)`, `preview(dir, name,
  limit, offset, symbol)` and `write_sidecar(...)`. It reads only the top level of the directory.
  Names are resolved inside the data directory; a path, `..` or a separator in a name is a
  `DataError`.

### 8.4 Dataset commands

| Command | Behaviour |
|---|---|
| `data list` | Markdown table: name, source, symbols, interval, first and last bar, rows, size, updated. `--json`: `vt.data.list.v1`. |
| `data show NAME` | Metadata, columns, the recipe (the exact `data fetch` command that would recreate it), symbol list |
| `data preview NAME` | The first `--limit` rows (default 20, maximum 1,000) from `--offset`, optionally one `--symbol`; Markdown table or `vt.data.preview.v1` |
| `data refresh NAME` | **Downloads the snapshot again** with the stored recipe (end `null` means the new latest bar) and replaces the dataset atomically on success. `--append` fetches only newer bars instead. A dataset without a recipe (`sample`, `import`, `unknown`) is refused with a `DataError` that says how to create one with `data fetch`. Progress and cancel as in 8.1 and 8.2. |

`data fetch` writes a sidecar for its output; `data sample` and `data convert` write one with
`source: sample` / `import`.

## 9. Storage layout (recommendation, not enforced)

```
data/
├── sample_crypto_panel.parquet   # committed
├── sample_instruments.csv        # committed
├── binance_1h.parquet            # user data, ignored by git
├── binance_1h.meta.json          # sidecar, ignored by git
├── binance_instruments.parquet   # user data, ignored by git
└── instruments.csv               # optional symbol metadata
```

Only the sample files are committed. `.gitignore` excludes other files under `data/`.

## 10. Acceptance checklist

- [ ] `load_data` accepts the three input forms and the aliases in section 2.
- [ ] Date-only input without a profile raises `DataError` with the fix in the message.
- [ ] Each validation rule has a test with a minimal failing file and checks the reported symbol and datetime.
- [ ] A valid file with warnings loads and prints one summary line per rule on stderr.
- [ ] A panel with an `adj_factor` column that is not all `1.0` fails with `unsupported_adj_factor`.
- [ ] `fingerprint_file` is stable across runs and changes when one byte changes.
- [ ] `vth data sample --seed 7` reproduces the committed sample file byte for byte.
- [ ] The sample contains one late listing and one gap, and passes `vth data validate` with zero errors.
- [ ] `vth data inspect` on a 1 GB file returns in under 2 s.
- [ ] The Binance client, driven by recorded responses, paginates correctly, drops the unfinished bar, stamps bars with their end time, converts filters to an instruments table, and retries after a rate-limit response.
- [ ] `vth data fetch binance --append` adds only newer bars and produces the same file as a single full fetch.
- [ ] No module under `vector_trading/` contains a Binance order or account endpoint path (a grep test).
- [ ] `fetch` and `refresh` emit progress events whose `percent` never decreases, stays below 100 until the result, and is reported at least once per page.
- [ ] Cancelling a fetch (token set between pages and during a rate-limit wait) completes within 2 seconds, leaves no temporary file, and leaves an existing dataset byte for byte unchanged.
- [ ] `data list` shows every Parquet file in the directory, with or without a sidecar, and marks a dataset whose fingerprint no longer matches its sidecar.
- [ ] `data refresh` re-downloads with the stored recipe and replaces the file atomically; on a dataset without a recipe it fails with a message naming `data fetch`.
- [ ] A dataset name containing a path separator or `..` is rejected.
- [ ] `data list`, `show` and `preview` print Markdown by default and validate against `vt.data.*.v1` with `--json`.

## 11. Tasks

`DAT-01` to `DAT-05`, `DAT-07` to `DAT-12` on the [task board](23_TASK_BOARD.md). (`DAT-06` was removed with the scope change.)
