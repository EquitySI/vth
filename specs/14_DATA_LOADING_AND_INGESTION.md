# Spec 14: Data Loading, Validation and Ingestion

| | |
|---|---|
| **Status** | Ready |
| **Milestone** | M1 for loader, validator, sample generator, fingerprint. M2 for the Binance fetcher. |
| **Owner lane** | DAT |
| **Code** | `vector_trading/data/`, `cli/cmd_data.py` |
| **Depends on** | [03 Contracts](03_DATA_MODEL_AND_CONTRACTS.md), [07 Profiles](07_MARKET_PROFILES.md) |
| **Install** | The fetcher needs `pip install -e ".[binance]"`. Everything else is in the core install. |

---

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
- `pbt data validate FILE --json` returns the full report.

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
pbt data inspect data/sample_crypto_panel.parquet [--json]
pbt data validate data/my_panel.parquet --profile binance_spot [--json]
pbt data sample -o data/sample_crypto_panel.parquet [--symbols 8] [--bars 4320] [--interval 1h] [--seed 7]
pbt data convert input.csv -o data/panel.parquet --profile binance_spot      # normalize and save
pbt data fetch binance --symbols BTCUSDT,ETHUSDT --interval 1h --from 2025-01-01 --to 2025-07-01 \
        -o data/binance_1h.parquet [--instruments-out data/binance_instruments.parquet] [--append]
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
| Determinism | Fully determined by `--seed`. The committed sample uses seed 7. The generator uses its own small pseudo-random routine or Python's `random.Random(seed)`, not NumPy, so the file is identical on every machine. |

`--interval 1d` writes daily bars (default 720 bars), `--interval 5m` writes five-minute bars.

## 8. Binance public data fetcher (`data/sources/binance.py`)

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

## 9. Storage layout (recommendation, not enforced)

```
data/
├── sample_crypto_panel.parquet   # committed
├── sample_instruments.csv        # committed
├── binance_1h.parquet            # user data, ignored by git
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
- [ ] `pbt data sample --seed 7` reproduces the committed sample file byte for byte.
- [ ] The sample contains one late listing and one gap, and passes `pbt data validate` with zero errors.
- [ ] `pbt data inspect` on a 1 GB file returns in under 2 s.
- [ ] The Binance client, driven by recorded responses, paginates correctly, drops the unfinished bar, stamps bars with their end time, converts filters to an instruments table, and retries after a rate-limit response.
- [ ] `pbt data fetch binance --append` adds only newer bars and produces the same file as a single full fetch.
- [ ] No module under `vector_trading/` contains a Binance order or account endpoint path (a grep test).

## 11. Tasks

`DAT-01` to `DAT-05`, `DAT-07`, `DAT-08`, `DAT-09` on the [task board](23_TASK_BOARD.md). (`DAT-06` was removed with the scope change.)
