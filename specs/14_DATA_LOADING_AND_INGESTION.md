# Spec 14: Data Loading, Validation and Ingestion

| | |
|---|---|
| **Status** | Loading, validation and sample generation: Ready. Fetchers: Draft (M6). |
| **Milestone** | M1 for loader, validator, sample generator, fingerprint. M6 for fetchers. |
| **Owner lane** | DAT |
| **Code** | `vector_trading/data/`, `cli/cmd_data.py` |
| **Depends on** | [03 Contracts](03_DATA_MODEL_AND_CONTRACTS.md), [07 Profiles](07_MARKET_PROFILES.md) |

---

## 1. Scope

Version 1 does **not** download market data. The user brings a file. The platform:

1. loads it and normalizes it to the panel contract,
2. validates it and explains every problem,
3. fingerprints it for reproducibility,
4. ships a synthetic sample so everything works offline from the first minute.

Downloading from exchanges or brokers is a later, optional feature (section 8).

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
| `adj_factor` | `adjustment_factor`, `factor` |

If the file has `adj_close` but no `adj_factor`, the loader derives `adj_factor = adj_close / close`.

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
     (a `DataError` if no profile was given).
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
| `bad_adj_factor` | error | `adj_factor <= 0` |
| `empty_panel` | error | No rows |
| `mixed_interval` | warning | More than 5% of gaps differ from the inferred interval (after removing weekends, holidays and session breaks when a profile is given) |
| `outside_session` | warning | An intraday bar ends outside the profile's trading sessions |
| `non_trading_day` | warning | A bar on a weekend or listed holiday of the profile |
| `price_jump` | warning | Adjusted close changes by more than 50% in one bar (probably a missing adjustment) |
| `band_violation` | warning | Raw daily close outside the profile's price band relative to the previous close, without an `adj_factor` change |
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
pbt data inspect data/sample_vn30_panel.parquet [--json]
pbt data validate data/my_panel.parquet --profile vn_stock_hsx [--json]
pbt data sample -o data/sample_vn30_panel.parquet [--symbols 30] [--bars 1250] [--seed 7]
pbt data convert input.csv -o data/panel.parquet --profile vn_stock_hsx      # normalize and save
```

`inspect` is fast: it reads Parquet metadata and summary statistics, not every row.

## 7. Synthetic sample generator (`data/sample.py`)

Purpose: tests, tutorials and first-run experience without any download.

| Property | Value |
|---|---|
| Default output | `data/sample_vn30_panel.parquet`, 30 symbols x 1,250 daily bars |
| Symbols | Fictional codes `S01` .. `S30`. Real ticker names are not used, so nobody mistakes the file for market data. |
| Calendar | Trading days of `vn_stock_hsx`, bars stamped at the session close |
| Price process | Geometric Brownian motion with a common market factor plus symbol-specific noise; per-symbol drift and volatility drawn from fixed ranges |
| OHLC | Open gaps from the previous close; high and low drawn so the OHLC rules hold |
| Price limits | Daily change clipped to the profile's price band |
| Volume | Log-normal, correlated with absolute return |
| Corporate actions | Two symbols get a split (ratio 2:1) at fixed dates, with `adj_factor` set accordingly, so the adjustment path is exercised |
| Missing bars | One symbol starts late (listing), one has a five-day halt |
| Determinism | Fully determined by `--seed`. The committed sample uses seed 7. The generator uses its own small pseudo-random routine or Python's `random.Random(seed)`, not NumPy, so the file is identical on every machine. |

A second generator option `--kind futures` writes a one-symbol panel (`F1`) for the margin-account
examples, and `--kind intraday` writes five days of 5-minute bars for session tests.

## 8. Fetchers (M6, Draft)

Not designed in detail yet. Constraints for whoever picks this up:

- Each source is a separate module `data/sources/<name>.py` implementing
  `fetch(symbols, start, end, interval) -> pl.DataFrame` in the panel schema, registered by name.
- Network libraries come from the `live` extra, not the core install.
- A fetcher never writes outside the path the user gave.
- Terms of use of each source must be checked and noted in the module docstring before it is merged.
- Adjustment factors must be point-in-time correct, or the output must be marked unadjusted.
- CLI: `pbt data fetch --source NAME --symbols ... --start ... --end ... -o FILE`.

## 9. Storage layout (recommendation, not enforced)

```
data/
├── sample_vn30_panel.parquet     # committed
├── sample_futures.parquet        # generated on demand
├── vn_stocks_1d.parquet          # user data, ignored by git
└── instruments.csv               # optional symbol metadata
```

Only the sample file is committed. `.gitignore` excludes other files under `data/`.

## 10. Acceptance checklist

- [ ] `load_data` accepts the three input forms and the aliases in section 2.
- [ ] Date-only input without a profile raises `DataError` with the fix in the message.
- [ ] Each validation rule has a test with a minimal failing file and checks the reported symbol and datetime.
- [ ] A valid file with warnings loads and prints one summary line per rule on stderr.
- [ ] `fingerprint_file` is stable across runs and changes when one byte changes.
- [ ] `pbt data sample --seed 7` reproduces the committed sample file byte for byte.
- [ ] The sample contains two splits, one late listing and one halt, and passes `pbt data validate` with zero errors.
- [ ] `pbt data inspect` on a 1 GB file returns in under 2 s.

## 11. Tasks

`DAT-01` to `DAT-08` on the [task board](23_TASK_BOARD.md).
