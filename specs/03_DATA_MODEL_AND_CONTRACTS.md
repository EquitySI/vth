# Spec 03: Data Model and Contracts

| | |
|---|---|
| **Status** | Ready. **This document is the single source of truth for names.** |
| **Milestone** | M0. Frozen at the end of M0. |
| **Owner lane** | FND (Foundation) |
| **Change process** | Any change after M0 needs a contract change request ([Spec 21, section 6](21_TEAM_WORKFLOW.md)). |
| **Languages** | The core is Rust ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md), D-46); the application layer (services, CLI, server) is Python over `vector_trading._core` (D-57), and so is the alpha code. Where this spec shows Python notation (dataclasses, `Protocol`) for a Rust type, it states the contract; the Rust type has the same name and fields, and Python sees the same names through `vector_trading._core`. The few contracts of the application layer (`OptimizeConfig`, `SnapshotStore` and its records) are Python classes. |

If another spec, the README, a test or the code disagrees with this document, this document is
right and the other one has a bug.

---

## 1. The bar panel

All market data, in research and paper trading, has this shape. It is a long table: one row per
`(symbol, datetime)`.

### 1.1 Columns

| Column | Polars type | Required | Rule |
|---|---|---|---|
| `datetime` | `Datetime("ns", "UTC")` | yes | **End time of the bar**, in UTC. See 1.3. |
| `symbol` | `String` | yes | Non-empty. Case-sensitive. |
| `open` | `Float64` | yes | `> 0` |
| `high` | `Float64` | yes | `>= max(open, close)` |
| `low` | `Float64` | yes | `<= min(open, close)` and `> 0` |
| `close` | `Float64` | yes | `> 0` |
| `volume` | `Float64` | yes | `>= 0` |
| `adj_factor` | `Float64` | no | Reserved. If present it must be `1.0` on every row (see 1.4). |
| `contract` | `String` | no | The contract each bar of a futures dataset belongs to, such as `VN30F2401`. Required, and non-empty on every bar, for a `future` leg of a book ([Spec 10](10_BACKTEST_ENGINE.md) section 13.4); for every other kind it is passed through and ignored. Not numeric, so it is never given to an alpha as a number. |
| any other numeric column | numeric | no | Passed through to the alpha, for example `quote_volume`, `trades`. |

### 1.2 Invariants

1. `(symbol, datetime)` is unique.
2. Rows are sorted by `symbol`, then `datetime`. The loader sorts; code below the loader may rely on it.
3. The panel may be **unbalanced**: a symbol may have no row for a datetime (halt, listing date).
   Cross-sectional operators work on the rows that exist at that datetime.
4. No nulls in the required columns. `validate_panel()` rejects them.
5. All symbols in one panel use the same bar interval and are run with the same market profile.
   Mixing markets in one panel is not supported in version 1 (decision D-11), except as decision
   [D-132](24_DECISIONS_AND_OPEN_QUESTIONS.md) allows (`vector_trading/services/universe.py`): a panel may hold instruments
   of several venues when each instrument records its venue and every venue has the currency and the
   time zone of the one profile that runs it. Venues of two currencies or time zones are traded together
   only in a book (D-112).

### 1.3 Time convention

- `datetime` is the instant the bar **ends**, in UTC.
- A daily bar is stamped with the close of the last trading session of that day, converted from the
  profile time zone to UTC. Example: a `binance_spot` daily bar for 2026-03-02 (UTC, 24x7) is stamped
  `2026-03-03T00:00:00Z`. A 1-hour bar that opens at 12:00 UTC is stamped `13:00:00Z`.
- If the input file has date-only values, the loader converts them using the profile
  (`load_data(path, profile=...)`).
- The **bar interval** is inferred from the most common gap between consecutive rows of a symbol and
  stored on the `DataFrame` as `df.interval` (`"1d"`, `"60m"`, `"5m"`, `"1m"`). Bar sizes are minutes
  and days ([D-67](24_DECISIONS_AND_OPEN_QUESTIONS.md)): an hour is `"60m"`. The hour spellings
  `"1h"`, `"2h"`, `"4h"` and `"12h"` are still accepted and stored as `"60m"`, `"120m"`, `"240m"` and
  `"720m"`. It can be forced with `--interval`.
- The **start time** of an intraday bar is `datetime - interval`. The start time of a daily bar is
  the open of the first session of that trading day.

### 1.4 Prices and corporate actions

There is one set of prices. `df['open']`, `df['high']`, `df['low']`, `df['close']` are the traded
prices, and `df['raw_close']` (and `raw_open`, `raw_high`, `raw_low`) are accepted aliases for the
same values, so code written for adjusted-price data keeps working.

**Corporate actions (splits, dividends) are out of scope** ([D-33](24_DECISIONS_AND_OPEN_QUESTIONS.md)):
the simulated account does not adjust positions for them. The `adj_factor` column is therefore
reserved. `validate_panel` rejects a panel in which `adj_factor` is present and not `1.0` on every
row, with the message "adj_factor other than 1.0 is not supported in this version; use already
adjusted prices without the column." Crypto spot data needs none of this.

## 2. Instruments table (optional)

Per-symbol facts that are not prices. Needed only for features that use them.

| Column | Type | Meaning | Used by |
|---|---|---|---|
| `symbol` | String | Key | - |
| `sector` | String | Sector or group name | `max_sector_weight`, `ta.cs_neutralize` |
| `lot_size` | Float64 | Overrides the profile quantity step | reconciler, fill model |
| `min_qty` | Float64 | Overrides the profile minimum quantity | reconciler, fill model |
| `min_notional` | Float64 | Overrides the profile minimum order value | reconciler, fill model |
| `tick_size` | Float64 | Overrides the profile price step | informational in v1 |

Loaded from CSV or Parquet with `--instruments PATH`. `vth data fetch binance` writes one from the
exchange's published symbol filters ([Spec 14](14_DATA_LOADING_AND_INGESTION.md), section 8). If a feature needs a column that is missing,
the engine raises `ConfigError` before the run starts.

## 3. Alpha contract

```python
def alpha(df: DataFrame, **params) -> Series: ...
```

| Rule | Detail |
|---|---|
| Input | `df` is the whole panel given to the engine. In a backtest that is all history. In paper trading it is the buffer. |
| Output | A `Series` created from `df`, with the same rows in the same order. |
| Meaning | The value at row `(symbol, t)` is the **raw target weight** the alpha wants for `symbol` after bar `t` closes, using only bars up to and including `t`. |
| Type | Numeric or boolean. Boolean is read as `1.0` / `0.0`. |
| Null / NaN | Read as `0.0`. |
| Infinite | Raises `AlphaOutputError`. |
| Scale | Any scale. The weight pipeline ([Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md)) clips and scales. An alpha that returns `1.0` for each of 5 selected symbols ends up with 20% in each when the gross limit is 1.0. |
| Parameters | Keyword parameters with type hints and defaults. They are read from the signature. |
| Side effects | None. No file access, no network, no global state, no randomness. |

**Weight definition**

```
weight = signed_quantity * price / account_equity
```

`0.25` is 25% of equity long. `-1.5` is 150% of equity short: it needs a profile with
`allow_short: true` and `max_leverage >= 1.5`.

## 4. Positions frame (export contract)

The standard table that carries decisions out of the alpha layer. It is the result of the weight
pipeline, saved as an artifact and usable by any external execution system.

| Column | Type | Meaning |
|---|---|---|
| `datetime` | `Datetime("ns","UTC")` | Decision time: the end of the bar the decision was computed on. |
| `symbol` | String | |
| `raw_weight` | Float64 | What the alpha returned. |
| `target_weight` | Float64 | After the weight pipeline. |
| `price` | Float64 | Raw close of the decision bar. |
| `price_time` | `Datetime("ns","UTC")` | Time of the bar that `price` comes from. Always `<= datetime`. |
| `rule` | String | `RuleCode` of the last pipeline step that changed the weight (`NONE` when unchanged). See section 5. |

Invariant: `price_time <= datetime` on every row. A test asserts it.

### 4.1 Run weights frame

Added by contract change request BACK-41 (#990, decided 2026-12-20). The change is additive:
section 4 and the export contract stay as they are, and the files `to_parquet` writes do not
change.

The weight each symbol really has in the account after a bar's fills. `vt-core` records it in the
backtest loop (`crates/vt-core/src/sim/weights.rs`) from the same account state that makes that
bar's equity row, on every bar including the last; nothing recomputes it outside the core. A bar
with no held symbol adds no row. A backtest stores it as the run series `weights`; a book leg and
paper trading record none.

| Column | Type | Meaning |
|---|---|---|
| `datetime` | `Datetime("ns","UTC")` | Bar time: the end of the bar whose fills and close the row reflects. |
| `symbol` | String | A symbol held after the bar's fills. Rows of one bar are sorted by symbol. |
| `quantity` | Float64 | Signed held quantity; negative is short. |
| `market_value` | Float64 | Signed `quantity * price` at the bar's close (the last close for a symbol without a bar), as the account values it: a `future` price is the value of one contract. |
| `weight` | Float64 | `market_value / equity` of the bar's equity row, signed; `0.0` when that equity is not positive, as the equity row's exposures are. |

Invariant: on every bar, the sum of `weight` is the equity row's `net_exposure` and the sum of
`|weight|` its `gross_exposure`, within floating-point rounding. A test asserts it.

Python reads it as `BacktestResult.weights` (`{column: [values]}`, `None` when the run recorded
none), and the CLI as `runs series RUN --what weights` ([Spec 28](28_CLI_CORE_AND_CLIENTS.md)
section 4.2).

## 5. Domain types (`crates/vt-core/src/types.rs`)

All are plain Rust structs and enums (with `serde`). They contain no logic beyond validation. Those
that users see (results, snapshots, enums) are exposed to Python read-only through `_core`, with the
same names; the stubs ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 6) describe them. Enum
values are the upper-case member names shown below.

```python
class OrderSide(StrEnum):      BUY, SELL
class OrderType(StrEnum):      MARKET, LIMIT
class OrderStatus(StrEnum):    NEW, SUBMITTED, PARTIALLY_FILLED, FILLED, CANCELLED, REJECTED
class PositionMode(StrEnum):   LONG_ONLY, SHORT_ONLY, LONG_SHORT, LONG_SHORT_BALANCED
class FillAt(StrEnum):         NEXT_OPEN, NEXT_CLOSE
class StopExecution(StrEnum):  INTRABAR, NEXT_BAR
class ReasonCode(StrEnum):     # why an order exists or was changed
    REBALANCE, STOP_LOSS, TAKE_PROFIT, TRAILING_STOP, TIME_STOP, BREAKER_FLATTEN
class RejectCode(StrEnum):     # why a wanted trade was reduced or dropped
    NO_SHORT, NO_CASH, VOLUME_CAP, BELOW_TOLERANCE, BELOW_MIN_QTY, BELOW_MIN_NOTIONAL, NO_PRICE
    UNSETTLED, NO_MARGIN
    # NO_CASH means "not enough buying power": cash, or the leverage limit
    # UNSETTLED: a sell of shares that have not settled yet (a `stock` leg, Spec 10 section 13.4)
    # NO_MARGIN: an opening fill without the initial margin in cash (a `future` leg)
class RuleCode(StrEnum):       # why the weight pipeline changed a weight
    NONE, STOPPED, HALTED, MODE_CLIP, ASSET_CAP, SECTOR_CAP, BALANCE, GROSS_SCALE, BOOK_SCALE
    # BOOK_SCALE: the book check scaled the weight (Spec 09 section 12.3)

@dataclass(frozen=True)
class OrderIntent:             # output of the reconciler
    symbol: str
    delta_qty: float           # signed; positive buys
    reason: ReasonCode

@dataclass(frozen=True)
class Rejection:               # recorded in diagnostics
    datetime: datetime
    symbol: str
    wanted_qty: float
    allowed_qty: float
    code: RejectCode

@dataclass(frozen=True)
class Order:
    client_id: str             # unique, idempotency key
    symbol: str
    side: OrderSide
    qty: float                 # always positive
    order_type: OrderType
    limit_price: float | None
    created_at: datetime       # timezone-aware UTC
    reason: ReasonCode

@dataclass(frozen=True)
class Fill:
    fill_id: str
    client_id: str
    symbol: str
    side: OrderSide
    qty: float
    price: float               # raw price after slippage
    fee: float
    timestamp: datetime        # timezone-aware UTC
    reason: ReasonCode

@dataclass(frozen=True)
class PositionView:
    symbol: str
    qty: float                 # signed
    avg_price: float
    market_price: float
    market_value: float        # signed notional in account currency
    unrealized_pnl: float

@dataclass(frozen=True)
class AccountSnapshot:
    datetime: datetime
    equity: float
    cash: float
    positions_value: float     # signed sum of market values
    realized_pnl: float        # running total since the start
    fees_paid: float           # running total since the start
    gross_exposure: float      # fraction of equity
    net_exposure: float
    positions: tuple[PositionView, ...]
```

Quantities are `float` (`f64` in Rust) everywhere so that fractional markets work. Rounding to the lot
size happens in exactly one place: the reconciler (`reconciler::round_toward_zero`).

### 5.1 Progress and cancellation (`crates/vt-core/src/progress.rs`)

Long operations (a data download, a backtest, a sweep) report progress and can be cancelled. The
types live in `vt-core` and reach Python through `_core`, so the services can use them without
importing the CLI.

The services and the Python API (`backtest_book`, `optimize`; the backtest, compare, book and
optimize services) report progress by calling `progress(stage, percent, label)`: the stage name,
the overall completion from 0.0 to 100.0, never decreasing, and what is being worked on (`""` when
nothing in particular). A data download (`vector_trading/services/downloads.py`) calls
`progress(percent, label, info)`. The CLI turns either into its progress bar or NDJSON events
([Spec 13](13_CLI.md)). `ProgressEvent` below is the Rust type with the full fields; `_core`
exposes it, and the services do not pass it.

```python
@dataclass(frozen=True)
class ProgressEvent:
    stage: str                 # "instruments", "download", "write", "validate"
    done: float                # units completed in this stage (for example bars)
    total: float | None        # units expected in this stage, None if unknown
    percent: float             # overall completion, 0.0 to 100.0, one decimal, never decreasing
    label: str | None          # what is being worked on, for example a symbol
    message: str | None

ProgressCallback = Callable[[ProgressEvent], None]

class CancelToken:
    def cancel(self) -> None: ...
    @property
    def cancelled(self) -> bool: ...
    def check(self) -> None: ...                       # raises CancelledError if cancelled
    def wait(self, seconds: float) -> bool: ...        # sleeps; returns True at once if cancelled
```

`CancelToken` is an `Arc<AtomicBool>` in `vt-core/src/progress.rs`; it is exposed to Python (library
use) as the same object, so Rust code reads the flag without the GIL.

Rules: a function that can run longer than a few seconds takes optional `progress` and `cancel`
arguments. It calls `cancel.check()` between units of work (never in the middle of a file write),
uses `cancel.wait()` instead of `time.sleep()`, and leaves no partial output behind when cancelled.
Only the CLI installs signal handlers ([Spec 13](13_CLI.md), section 3.6).

## 6. Account contract (`crates/vt-core/src/account.rs`)

The backtest engine, the reconciler and the paper trading core only use this trait. Version 1 ships
one implementation, `SimAccount`; a different one can be added later without touching them. The
account exists only in Rust; Python sees account state as snapshots and dicts.

```rust
pub trait Account {
    fn profile(&self) -> &MarketProfile;
    fn equity(&self, prices: &Prices) -> f64;
    fn position_qty(&self, symbol: &str) -> f64;                                   // signed
    fn max_open_qty(&self, symbol: &str, side: OrderSide, price: f64,
                    prices: &Prices) -> f64;                                       // largest increase of |position|
    fn apply_fill(&mut self, fill: &Fill) -> f64;                                  // realized PnL of this fill, net of fee
    fn snapshot(&self, prices: &Prices, at: DateTimeNs) -> AccountSnapshot;
}
```

Test fakes implement the same trait in Rust (`crates/vt-core/tests/`). Python never sees an
account, only snapshots. Details are in [Spec 08](08_SIMULATED_ACCOUNT_AND_RECONCILER.md).

## 7. Configuration objects

All are frozen dataclasses with `to_dict()` and `from_dict()`. `to_dict()` output is JSON-safe and
has a stable key order, because it is hashed.

| Class | Module | Spec |
|---|---|---|
| `MarketProfile` | `vt-core/src/profile.rs` | [07](07_MARKET_PROFILES.md) |
| `RiskConfig` | `vt-core/src/risk/config.rs` | [09](09_RISK_AND_WEIGHT_PIPELINE.md) |
| `BacktestConfig` | `vt-core/src/sim/config.rs` | [10](10_BACKTEST_ENGINE.md) |
| `OptimizeConfig` | `vector_trading/services/optimize_config.py` | [12](12_OPTIMIZATION_AND_SNAPSHOTS.md) |
| `BookConfig` | `vt-core/src/book/config.rs` | [10](10_BACKTEST_ENGINE.md) section 13.2 |
| `BookRisk` | `vt-core/src/risk/book.rs` | [09](09_RISK_AND_WEIGHT_PIPELINE.md) section 12.2 |

They are Rust structs with `serde`, except `OptimizeConfig`, a frozen Python dataclass of the
application layer; defaults and validation exist once, in the module named. Python users get the
Rust classes through `_core` (constructed from keyword arguments or `from_dict`).

### 7.1 Books (`crates/vt-core/src/book/`)

A book is one backtest with one currency and one or two legs ([Spec 10](10_BACKTEST_ENGINE.md)
section 13, decisions D-112 and D-113). The core takes the book and its legs already read: the
service loads the profiles, the datasets and the alphas.

`BookConfig` is the book mapping of Spec 10 section 13.2 without its legs: `name` (optional,
`^[a-z0-9_]{1,64}$`), `currency`, `initial_cash` (`> 0`), `interval` (`1d`), `start` and `end`
(dates, `start < end`), the settings of Spec 10 section 3 that every leg shares (`fill_at`,
`slippage_bps`, `max_volume_pct`, `rebalance_tolerance_pct`, `cash_buffer_pct`, `risk_free_rate`,
`check`, `check_samples`) and `risk` (a `BookRisk`: `max_net_exposure`, `max_gross_leverage`,
`max_drawdown_pct`, each off when absent). A key it does not know is a problem. A leg is passed as
a mapping with the keys `id`, `profile`, `data`, `weights` (a `Series` of `data` for an alpha leg,
`None` for a hedge leg), `hedge` (`{leg, ratio, symbol}` or `None`), `weight`, `risk`,
`instruments`, `alpha_name`, `params`, `data_fingerprint`, and optionally `dataset` and `sectors`.

`BookResult` is the section 13.6 shape of Spec 10: `summary` is the dictionary of that section
(`currency`, `common_days`, `days_per_year`, `metrics`, `events`, `legs`, `assumptions`),
`equity` the book rows (one per common open day, with the columns of the backtest equity table) and
`leg(leg_id)` a `BacktestResult` built exactly as a backtest of that leg alone. Python entry points
of `_core`: `simulate_book(book, legs, cancel=None) -> BookResult` and
`check_book(book, legs) -> list[{"field", "message"}]`; both refuse an incomplete book before any
computation, with every problem listed (Spec 10 section 13.7).

## 8. Public Python API

This is the complete list of names exported from `vector_trading/__init__.py` (lazily, from the Rust
extension). Nothing else is public, and `vector_trading._core` is private. One concept has one name.

| Name | Kind | Purpose |
|---|---|---|
| `DataFrame`, `Series` | classes | Alpha-facing data containers |
| `ta` | module | Operator library |
| `register_alpha`, `register_ta` | decorators | Registration |
| `get_alpha(name)` | function | Returns an `AlphaSpec` |
| `list_alphas()` | function | Returns `list[AlphaSpec]` |
| `discover_alphas(directory)` | function | Imports every strategy file in a directory |
| `combine_alphas(weights, normalize=True)` | function | Returns a blended alpha callable |
| `target_context()` | context manager | Allows forward-looking operations for label building |
| `load_data(path, profile=None)` | function | Returns a validated `DataFrame` |
| `get_profile(market_id)` | function | Returns a `MarketProfile` |
| `list_profiles()` | function | Returns all known profiles |
| `load_profile_file(path)` | function | Loads and validates one YAML profile |
| `MarketProfile`, `RiskConfig`, `BacktestConfig` | classes | Configuration |
| `backtest(data, alpha, ...)` | function | Runs one backtest, returns `BacktestResult` |
| `compare(data, alpha, ...)` | function | Runs raw, risk-managed and benchmark, returns `ComparisonResult` |
| `check_alpha(data, alpha, ...)` | function | Prefix test and lookback measurement, returns `CheckReport` |
| `optimize(data, alpha, grid, ...)` | function | Runs a sweep, returns `OptimizationResult` |
| `backtest_book(config, progress=None)` | function | Runs a book ([Spec 10](10_BACKTEST_ENGINE.md) section 13), returns a `BookResult`; stores nothing |
| `BacktestEngine`, `BacktestResult`, `ComparisonResult`, `CheckReport`, `OptimizationResult` | classes | Engine and results |
| `SnapshotStore`, `RunRecord`, `StepRecord`, `Page` | classes | Run storage and its records ([Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md) section 5.4) |
| `errors` | module | Exception classes |
| `__version__` | str | Package version |

### 8.1 Canonical names (use these, never the alternatives)

| Concept | Canonical | Do not use |
|---|---|---|
| Fetch a registered alpha | `get_alpha("name")` | `get_registered_alpha` |
| Bind parameters | `get_alpha("name").bind(lookback=25)` | passing overrides to `get_alpha` |
| Load a panel | `load_data(path)` | `DataFrame.read_parquet` in user-facing docs |
| Run a backtest | `backtest(...)` or `BacktestEngine(...).run(...)` | any other entry point |
| Profile id | lowercase snake case: `"binance_spot"` | upper-case ids, Python constants such as `BINANCE_SPOT_PROFILE` |
| Lot size field | `lot_size` | `board_lot` |
| Run storage class | `SnapshotStore` | `DatabaseBackend`, `SQLiteStorage` |
| Database file | `<VT_HOME>/data/vt.sqlite` (`VT_DB_PATH` names another file; [Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md) section 5.1) | other names or places |
| CLI alpha selector | `--alpha NAME` (and `--source PATH` for a file; `--strategy NAME@V` names a saved strategy version, [Spec 40](40_STRATEGIES.md)) | other spellings |

## 9. Error model (`vector_trading/errors.py`)

```
VectorTradingError
├── ConfigError                 bad flag, bad config file, incompatible options
│   └── ProfileValidationError  carries a list of field problems
├── DataError                   file missing, schema violation, empty panel
├── AlphaError
│   ├── AlphaNotFoundError
│   ├── DuplicateAlphaError
│   ├── AlphaImportError        strategy file failed the import check or failed to import
│   ├── AlphaOutputError        wrong length, wrong parent, infinite values
│   └── BannedMethodError       a blocked DataFrame / Series method was called
├── LookaheadBiasError          guard tripped, or the prefix test failed
├── StoreError                  database problems, unknown run id
├── CancelledError              the user cancelled a long operation (Ctrl-C, SIGTERM, a UI cancel button)
└── PaperError                  paper trading, feed and broker problems (M5)
```

Rules:

- Library code raises only these classes (or lets programming errors such as `TypeError` surface).
- Every error message says what was wrong **and** what to do about it.
- The CLI maps error classes to exit codes and JSON error codes ([Spec 13](13_CLI.md), section 3).
- The tree is `VtError` / `ErrorKind` in Rust; Python sees these classes, created in Rust
  ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 9). A Rust bug surfaces as `InternalError`,
  outside this tree, which the CLI reports as `INTERNAL` (exit code 2).

## 10. JSON conventions (CLI output and stored config)

| Item | Rule |
|---|---|
| Keys | `snake_case` |
| Datetimes | ISO-8601 with `Z`: `"2026-03-02T07:45:00Z"` |
| Dates | `"2026-03-02"` |
| Fractions | Plain numbers, not percent strings: `0.153` means 15.3% |
| Drawdown | Negative fraction: `-0.12` |
| NaN / infinity | Written as `null` |
| Money | Number in the profile currency. The currency code is given once per document. |
| Hashes | Lower-case hex |

Each CLI document has a `schema` field such as `"vt.backtest.v1"`. Field lists per schema are in
[Spec 13](13_CLI.md), section 5.

## 11. Acceptance checklist

- [ ] `vt-core/src/schema.rs` defines the column names as constants; no other module spells them as string literals (grep test).
- [ ] `validate_panel()` rejects each violation in sections 1.1 and 1.2 with a `DataError` naming the column and the first bad row.
- [ ] `vector_trading/__init__.py` exports exactly the names in section 8 (`tests/python/test_public_api.py` compares against a stored list).
- [ ] Every class in section 5 exists in Rust with the fields shown and is described in the Python stubs.
- [ ] `errors.py` contains the tree in section 9.
- [ ] Every configuration object round-trips: `from_dict(x.to_dict()) == x`.
- [ ] The positions frame invariant `price_time <= datetime` has a test.
