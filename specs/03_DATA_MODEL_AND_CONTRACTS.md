# Spec 03: Data Model and Contracts

| | |
|---|---|
| **Status** | Ready. **This document is the single source of truth for names.** |
| **Milestone** | M0. Frozen at the end of M0. |
| **Owner lane** | FND (Foundation) |
| **Change process** | Any change after M0 needs a contract change request ([Spec 21, section 6](21_TEAM_WORKFLOW.md)). |

If another spec, the README, a test or the code disagrees with this document, this document is
right and the other one has a bug.

---

## 1. The bar panel

All market data, in research and live, has this shape. It is a long table: one row per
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
| `adj_factor` | `Float64` | no | `> 0`. Missing column means `1.0` everywhere. See 1.4. |
| any other numeric column | numeric | no | Passed through to the alpha, for example `funding_rate`, `open_interest`. |

### 1.2 Invariants

1. `(symbol, datetime)` is unique.
2. Rows are sorted by `symbol`, then `datetime`. The loader sorts; code below the loader may rely on it.
3. The panel may be **unbalanced**: a symbol may have no row for a datetime (halt, listing date).
   Cross-sectional operators work on the rows that exist at that datetime.
4. No nulls in the required columns. `validate_panel()` rejects them.
5. All symbols in one panel use the same bar interval and the same market profile.
   Mixing markets in one panel is not supported in version 1 (decision D-11).

### 1.3 Time convention

- `datetime` is the instant the bar **ends**, in UTC.
- A daily bar is stamped with the close of the last trading session of that day, converted from the
  profile time zone to UTC. Example: a Vietnam daily bar for 2026-03-02 is stamped
  `2026-03-02T07:45:00Z` (14:45 local).
- If the input file has date-only values, the loader converts them using the profile
  (`load_data(path, profile=...)`).
- The **bar interval** is inferred from the most common gap between consecutive rows of a symbol and
  stored on the `DataFrame` as `df.interval` (`"1d"`, `"1h"`, `"5m"`, `"1m"`). It can be forced with
  `--interval`.
- The **start time** of an intraday bar is `datetime - interval`. The start time of a daily bar is
  the open of the first session of that trading day.

### 1.4 Price adjustment

Corporate actions (splits, stock dividends, cash dividends) make raw prices jump. Signals must not
see those jumps. Orders must use real prices.

- `adj_factor[t]` is the number that makes `raw_price[t] * adj_factor[t]` continuous.
  It is `1.0` on the latest bar and changes only on ex-dates.
- Inside an alpha, `df['open']`, `df['high']`, `df['low']`, `df['close']` return **adjusted** prices.
  `df['raw_close']` (and `raw_open`, `raw_high`, `raw_low`) return unadjusted prices.
- The engine fills orders at **raw** prices.
- On a bar where `adj_factor` changes from `f_prev` to `f_new`, each holding is multiplied by
  `f_new / f_prev` before the open, rounded down to the lot size, and the rounded-off value is
  credited as cash at the raw open. This treats cash dividends as reinvested. It is an
  approximation and is stated in every backtest report when `adj_factor` is present.

If the panel has no `adj_factor` column, adjusted and raw prices are the same and no holding
adjustment happens.

## 2. Instruments table (optional)

Per-symbol facts that are not prices. Needed only for features that use them.

| Column | Type | Meaning | Used by |
|---|---|---|---|
| `symbol` | String | Key | - |
| `sector` | String | Sector or group name | `max_sector_weight`, `ta.cs_neutralize` |
| `lot_size` | Float64 | Overrides the profile lot size | reconciler |
| `tick_size` | Float64 | Overrides the profile tick size | fill model |
| `contract_multiplier` | Float64 | Overrides the profile multiplier | accounts |

Loaded from CSV or Parquet with `--instruments PATH`. If a feature needs a column that is missing,
the engine raises `ConfigError` before the run starts.

## 3. Alpha contract

```python
def alpha(df: DataFrame, **params) -> Series: ...
```

| Rule | Detail |
|---|---|
| Input | `df` is the whole panel given to the engine. In a backtest that is all history. In live mode it is the buffer. |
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
weight = signed_quantity * price * price_scale * contract_multiplier / account_equity
```

`0.25` is 25% of equity long. `-1.5` is 150% of equity short and needs a margin account.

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

## 5. Domain types (`vector_trading/core/types.py`)

All are plain dataclasses or string enums. They contain no logic beyond validation in
`__post_init__`.

```python
class OrderSide(StrEnum):      BUY, SELL
class OrderType(StrEnum):      MARKET, LIMIT
class OrderStatus(StrEnum):    NEW, SUBMITTED, PARTIALLY_FILLED, FILLED, CANCELLED, REJECTED
class AccountModel(StrEnum):   CASH, MARGIN
class PositionMode(StrEnum):   LONG_ONLY, SHORT_ONLY, LONG_SHORT, LONG_SHORT_BALANCED
class FillAt(StrEnum):         NEXT_OPEN, NEXT_CLOSE
class StopExecution(StrEnum):  INTRABAR, NEXT_BAR
class ReasonCode(StrEnum):     # why an order exists or was changed
    REBALANCE, STOP_LOSS, TAKE_PROFIT, TRAILING_STOP, TIME_STOP, BREAKER_FLATTEN,
    MARGIN_LIQUIDATION, CORPORATE_ACTION
class RejectCode(StrEnum):     # why a wanted trade was reduced or dropped
    SETTLEMENT_LOCK, NO_SHORT, NO_CASH, MARGIN, PRICE_BAND, VOLUME_CAP, BELOW_TOLERANCE,
    BELOW_MIN_QTY, NO_PRICE
class RuleCode(StrEnum):       # why the weight pipeline changed a weight
    NONE, STOPPED, HALTED, MODE_CLIP, ASSET_CAP, SECTOR_CAP, BALANCE, GROSS_SCALE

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
    tax: float
    timestamp: datetime        # timezone-aware UTC
    reason: ReasonCode

@dataclass(frozen=True)
class Lot:                     # cash account only
    symbol: str
    qty: float
    price: float
    acquired_at: datetime
    sellable_from: datetime

@dataclass(frozen=True)
class PositionView:
    symbol: str
    qty: float                 # signed
    avg_price: float
    market_price: float
    market_value: float        # signed notional in account currency
    unrealized_pnl: float
    sellable_qty: float        # equals abs(qty) when nothing is locked

@dataclass(frozen=True)
class AccountSnapshot:
    datetime: datetime
    equity: float
    cash: float
    positions_value: float
    margin_used: float
    gross_exposure: float      # fraction of equity
    net_exposure: float
    positions: tuple[PositionView, ...]
```

Quantities are `float` everywhere so that fractional markets work. Rounding to the lot size happens
in exactly one place: the reconciler.

## 6. Account protocol (`vector_trading/portfolio/account.py`)

Both account models implement this. The backtest engine, the reconciler and the live engine only
use this protocol.

```python
class Account(Protocol):
    profile: MarketProfile

    def equity(self, prices: Mapping[str, float]) -> float: ...
    def position_qty(self, symbol: str) -> float: ...
    def sellable_qty(self, symbol: str, at: datetime) -> float: ...
    def max_buy_qty(self, symbol: str, price: float, prices: Mapping[str, float]) -> float: ...
    def max_short_qty(self, symbol: str, price: float, prices: Mapping[str, float]) -> float: ...
    def apply_fill(self, fill: Fill) -> float: ...          # returns realized PnL of this fill
    def apply_adjustment(self, symbol: str, ratio: float, raw_open: float) -> None: ...
    def apply_cash_flow(self, amount: float, note: str) -> None: ...   # funding, deposits
    def snapshot(self, prices: Mapping[str, float], at: datetime) -> AccountSnapshot: ...
```

Details are in [Spec 08](08_ACCOUNTS_AND_RECONCILER.md).

## 7. Configuration objects

All are frozen dataclasses with `to_dict()` and `from_dict()`. `to_dict()` output is JSON-safe and
has a stable key order, because it is hashed.

| Class | Module | Spec |
|---|---|---|
| `MarketProfile` | `core/profile.py` | [07](07_MARKET_PROFILES.md) |
| `RiskConfig` | `risk/config.py` | [09](09_RISK_AND_WEIGHT_PIPELINE.md) |
| `BacktestConfig` | `engine/config.py` | [10](10_BACKTEST_ENGINE.md) |
| `OptimizeConfig` | `optimize/runner.py` | [12](12_OPTIMIZATION_AND_SNAPSHOTS.md) |

## 8. Public Python API

This is the complete list of names exported from `vector_trading/__init__.py`. Nothing else is
public. One concept has one name.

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
| `BacktestEngine`, `BacktestResult`, `ComparisonResult`, `CheckReport`, `OptimizationResult` | classes | Engine and results |
| `SnapshotStore` | class | Run storage |
| `errors` | module | Exception classes |
| `__version__` | str | Package version |

### 8.1 Canonical names (use these, never the alternatives)

| Concept | Canonical | Do not use |
|---|---|---|
| Fetch a registered alpha | `get_alpha("name")` | `get_registered_alpha` |
| Bind parameters | `get_alpha("name").bind(lookback=25)` | passing overrides to `get_alpha` |
| Load a panel | `load_data(path)` | `DataFrame.read_parquet` in user-facing docs |
| Run a backtest | `backtest(...)` or `BacktestEngine(...).run(...)` | any other entry point |
| Profile id | lowercase snake case: `"vn_stock_hsx"` | upper-case ids, Python constants such as `VN_STOCK_PROFILE` |
| Lot size field | `lot_size` | `board_lot` |
| Run storage class | `SnapshotStore` | `DatabaseBackend`, `SQLiteStorage` |
| Database file | `alpha.sqlite3` in the working directory | files under the home directory |
| CLI alpha selector | `--alpha NAME` (and `--strategy PATH` for a file) | other spellings |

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
└── LiveError                   broker and feed problems (M5)
```

Rules:

- Library code raises only these classes (or lets programming errors such as `TypeError` surface).
- Every error message says what was wrong **and** what to do about it.
- The CLI maps error classes to exit codes and JSON error codes ([Spec 13](13_CLI.md), section 3).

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

- [ ] `core/schema.py` defines the column names as constants; no other module spells them as string literals.
- [ ] `validate_panel()` rejects each violation in sections 1.1 and 1.2 with a `DataError` naming the column and the first bad row.
- [ ] `vector_trading/__init__.py` exports exactly the names in section 8 (`tests/unit/test_public_api.py` compares against a stored list).
- [ ] Every class in section 5 exists with the fields shown.
- [ ] `errors.py` contains the tree in section 9.
- [ ] Every configuration object round-trips: `from_dict(x.to_dict()) == x`.
- [ ] The positions frame invariant `price_time <= datetime` has a test.
