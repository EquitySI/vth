# VectorTrading Prototype Audit (Task FND-11 / Q-14)

**Status:** Complete  
**Date:** 2026-11-12  
**Author:** AI Engineering Worker (Task FND-11)  
**Task ID:** `task_41cf03fe4520`  
**Target Spec:** Answers Question Q-14 in `specs/24_DECISIONS_AND_OPEN_QUESTIONS.md`

---

## 1. Prototype Test Run & Execution Results

As part of the audit, the existing prototype test suite was executed against the codebase:

```bash
# Attempt 1: Standard python3 -m venv
python3 -m venv .venv && . .venv/bin/activate && pip install -e . pytest
```
*Result:* Failed with exit code 1.
*Reason:* The system Debian/Ubuntu environment does not have `ensurepip` pre-installed (`apt install python3.12-venv` required).

```bash
# Attempt 2: Using uv to bootstrap the virtual environment
uv venv .venv && . .venv/bin/activate && uv pip install -e . pytest && pytest
```
*Result:* Success (Exit code 0).
*Output summary:*
```text
============================= test session starts ==============================
platform linux -- Python 3.14.7, pytest-9.2.0, pluggy-1.7.0
rootdir: /home/kim/orca/workspaces/vector-trading/fnd-11-prototype-audit
configfile: pyproject.toml
collected 33 items

tests/test_causality.py ....                                             [ 12%]
tests/test_dataframe_series.py ....                                      [ 24%]
tests/test_optimize.py ...                                               [ 33%]
tests/test_profiles.py ..........                                        [ 63%]
tests/test_reconciler_modes.py ...                                       [ 72%]
tests/test_registry.py .                                                 [ 75%]
tests/test_server.py ....                                                [ 87%]
tests/test_ta.py ....                                                    [100%]

=============================== warnings summary ===============================
tests/test_server.py:4
  StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
======================== 33 passed, 1 warning in 1.78s =========================
```
*Assessment:* All 33 prototype tests pass. However, these tests reflect the early prototype design (including the deprecated FastAPI server, monolithic reconciler, unaligned Series, and hardcoded profile constants) rather than the rigorous contracts in `specs/`.

---

## 2. Summary Audit Table

| Module Path | Owning Task IDs | Verdict | Gap Size | One-Sentence Reason |
|---|---|---|---|---|
| `vector_trading/__init__.py` | `FND-03`, `FND-08` | `refactor` | S | Clean up re-exports to match the exact 29 canonical public names specified in Spec 03 §8. |
| `vector_trading/core/types.py` | `FND-05`, `FND-09` | `rewrite` | M | Replace integer-quantity, Vietnam-specific types (`ShareLot`, `ATO`/`ATC`) with `StrEnum`s and frozen dataclasses (`OrderIntent`, `PositionView`, `AccountSnapshot`). |
| `vector_trading/core/reconciler.py` | `ACC-03`, `ACC-04`, `ACC-05` | `delete` (move to `portfolio/`) | M | Violates layer rules and mixes weight pipeline logic; must be rewritten into `portfolio/reconciler.py` and deleted here. |
| `vector_trading/core/registry.py` | `REG-01`, `REG-02` | `refactor` | M | Refactor reflection mechanism to return `AlphaSpec` with parameter binding (`.bind()`), strict errors, and AST-based discovery. |
| `vector_trading/core/series.py` | `SER-01`, `SER-02`, `SER-03`, `SER-07` | `rewrite` | L | Must enforce strict parent alignment, split rolling windows out to `core/rolling.py`, trap banned methods, and normalize NaNs. |
| `vector_trading/core/dataframe.py` | `SER-05`, `SER-07` | `refactor` | M | Add copy-on-write column mutation, price column aliases (`raw_close`), interval inference, and blocked methods. |
| `vector_trading/core/profile.py` | `PRF-01`, `PRF-03`, `PRF-07` | `rewrite` | L | Remove Python uppercase constants and obsolete fields (`board_lot`, `settlement_days`); rewrite around package YAML loading (`binance_spot.yaml`). |
| `vector_trading/core/causality.py` | `SER-06` | `refactor` | S | Keep thread-safe `contextvars` mechanism; move `LookaheadBiasError` to `errors.py` and integrate `in_alpha_eval`. |
| `vector_trading/ta/__init__.py` | `TA-01` | `refactor` | S | Replace manual imports with automated collection of `@ta_op` operators from modular sub-packages. |
| `vector_trading/ta/ts.py` | `TA-01`, `TA-03`–`TA-07`, `TA-10` | `rewrite` | L | Split monolithic file into 5 `ts_*.py` modules plus `_kernels.py`; fix faulty approximations (`ts_wma`, `ts_supertrend`). |
| `vector_trading/ta/cs.py` | `TA-08`, `TA-14` | `refactor` | S | Keep Polars `.over("datetime")` expressions; add `@ta_op` metadata, null robustness, and `cs_neutralize`. |
| `vector_trading/ta/tf.py` | `TA-09` | `refactor` | S | Add `@ta_op` decorator; remove full-sample lookahead risk in `tf_scale`; move utilities (`ref`, `if_else`, `ts_latch`) to `ta/util.py`. |
| `vector_trading/ta/cdl.py` | `TA-15` | `refactor` | M | Vectorized pattern logic is sound; add `@ta_op` metadata and expand coverage from 4 to the required 14 patterns. |
| `vector_trading/engine/backtest.py` | `ENG-01`, `ENG-02`, `ENG-03`, `ENG-04`, `ENG-05`, `ENG-13` | `rewrite` | L | Deconstruct inline ledger and metrics to use `SimAccount`, `portfolio/weights.py`, `engine/fills.py`, and `engine/metrics.py`. |
| `vector_trading/engine/risk.py` | `RSK-01` | `delete` (move to `risk/`) | M | Minimal 34-line stub located in wrong layer; delete and rewrite as full `risk/` package (`config.py`, `state.py`, `stops.py`, `breakers.py`). |
| `vector_trading/optimize/__init__.py` | `FND-03`, `OPT-04` | `refactor` | S | Decouple from `SnapshotStore` (which moves to `store/`) and expose clean optimization API. |
| `vector_trading/optimize/grid.py` | `OPT-05`, `OPT-06` | `refactor` | M | Keep grid syntax and expansion; replace unsafe string `eval()` with safe AST evaluator (`optimize/constraint.py`) and add YAML parser. |
| `vector_trading/optimize/snapshots.py` | `OPT-01`, `OPT-02`, `OPT-04`, `OPT-10` | `delete` (move to `store/`) | L | Wrong layer and ad-hoc SQL strings; delete and rewrite under `store/` using versioned SQL migration files and canonical hashing. |
| `vector_trading/optimize/runner.py` | `OPT-07`, `OPT-08`, `OPT-09`, `OPT-11` | `rewrite` | L | Must be rewritten to implement train/test split, overfitting metrics (Spearman rho), `ProgressCallback`/`CancelToken`, and multi-process execution. |
| `vector_trading/server/app.py` | `CLI-10` | `delete` | S | Completely deprecated and removed per Decision D-07 (FastAPI server eliminated). |
| `vector_trading/cli/main.py` | `CLI-01`–`CLI-08`, `CLI-11`, `CLI-14` | `rewrite` | L | Deconstruct 545-line monolith into command discovery and dedicated `cmd_*.py` modules, default Markdown output, and JSON envelope. |
| `web/` | `WEB-01`–`WEB-14` | `rewrite` / create fresh | M | Prototype directory is missing; create fresh Next.js app that invokes `pbt --json` via bridge. |
| `profiles/*.yaml` | `PRF-03`, `PRF-07`, `PRF-08` | `delete` (except 1 example) | M | Delete 12 non-example YAML files; introduce package data `vector_trading/profiles/binance_spot.yaml` and retain one custom example. |
| `alphas/` | `REG-04`–`REG-07` | `refactor` | S | Refactor `sample_momentum.py` into canonical playbook alpha; deprecate Vietnam-specific `vn30f_trend_atr.py`. |
| `skills/vector-trading/SKILL.md` | `DOC-03` | `rewrite` | M | Purge legacy VND/T+2.5 references and rewrite against Spec 18 §3 canonical CLI commands and Python APIs. |
| `setup.sh` | `DOC-01` | `rewrite` | M | Remove writes to `~/.local` and home directories by default; upgrade to Python 3.11+ requirement; add standard CLI flags. |
| `README.md` | `DOC-02` | `rewrite` | M | Eliminate unverified marketing claims; structure content into the required 8-section layout per Spec 18 §5. |
| `tests/` | `QA-01`–`QA-05`, `FND-10` | `refactor` (restructure) | M | Reorganize flat root test directory into standard `tests/unit/`, `tests/integration/`, `tests/golden/`, and `tests/fixtures/`. |
| `pyproject.toml` | `FND-01` | `refactor` | S | Remove FastAPI/uvicorn dependencies, move Binance network libraries to optional extras, pin Polars >= 1.0, Python >= 3.11. |

---

## 3. Concrete Module Gaps Against Specifications

### 3.1 `vector_trading/__init__.py`
* **Owning Tasks:** `FND-03`, `FND-08`
* **Spec References:** Spec 02 §1.1, §2; Spec 03 §8; Spec 19 §3
* **Verdict:** `refactor` (Gap: S)
* **Concrete Gaps:**
  - *Export Surface:* Exports non-canonical and internal symbols banned by Spec 03 §8: `CausalityContext`, `AlphaMetadata`, `VN_STOCK_HSX`, `VN_FUTURES_VN30`, `CRYPTO_PERP`, `US_EQUITY`, `PortfolioReconciler`, `Order`, `OrderSide`, `OrderType`, `OrderStatus`, `Fill`, `Position`, `AccountBalance`, `ShareLot`, `expand_grid`, `parse_grid_spec`, `LookaheadBiasError`.
  - *Missing Public Symbols:* Omits required public functions and types: `discover_alphas`, `combine_alphas`, `load_data`, `RiskConfig`, `BacktestConfig`, `backtest`, `compare`, `check_alpha`, `ComparisonResult`, `CheckReport`, `errors`.
  - *Broken Imports:* Imports `SnapshotStore` from `vector_trading.optimize.snapshots` instead of `vector_trading.store.snapshots`.

### 3.2 `vector_trading/core/types.py`
* **Owning Tasks:** `FND-05`, `FND-09`
* **Spec References:** Spec 03 §5
* **Verdict:** `rewrite` (Gap: M)
* **Concrete Gaps:**
  - *Enums:* Uses standard `Enum` instead of Python 3.11 `StrEnum`. Missing 6 required enums: `PositionMode`, `FillAt`, `StopExecution`, `ReasonCode`, `RejectCode`, `RuleCode`. Contains non-standard values in `OrderType` (`ATO`, `ATC`, `LIMIT_PASSIVE`) and `OrderStatus` (`PENDING`).
  - *Order & Fill Types:* `Order.qty` and `Fill.qty` are typed as `int` rather than `float` (prohibiting fractional crypto/forex assets). `Order` uses `price` instead of `limit_price` and lacks `reason: ReasonCode`. `Fill` lacks `reason: ReasonCode` and includes an obsolete `tax` field.
  - *Mutable Dataclasses:* `Position` and `AccountBalance` are mutable classes containing obsolete concepts (e.g. `settled_cash`, `margin_used`, `quantity: int`). They must be replaced with frozen dataclasses `PositionView` (with signed `qty: float`, `market_value`) and `AccountSnapshot` (with running `realized_pnl`, `fees_paid`, `gross_exposure`, `net_exposure`).
  - *Obsolete Types:* Defines `ShareLot` for Vietnam T+2.5 settlement tracking, which is discarded in v1.
  - *Missing Domain Types:* Omits `OrderIntent(symbol, delta_qty, reason)` and `Rejection(datetime, symbol, wanted_qty, allowed_qty, code)`. Omits `BPS = 1e-4` and `approx_equal`.

### 3.3 `vector_trading/core/reconciler.py`
* **Owning Tasks:** `ACC-03`, `ACC-04`, `ACC-05`
* **Spec References:** Spec 02 §1.1, §2.1; Spec 03 §5; Spec 08 §4
* **Verdict:** `delete` (Rewrite into `portfolio/reconciler.py`) (Gap: M)
* **Concrete Gaps:**
  - *Layer Architecture:* Placed in `core/` (L1), breaking the layer rule since reconciliation operates on portfolio/account entities. Target location is `portfolio/reconciler.py` (L3).
  - *Responsibility Smear:* Implements weight filtering, position mode clipping, and leverage scaling inside `reconcile()`. Spec 09 specifies that all weight transformations belong in the upstream weight pipeline (`portfolio/weights.py`).
  - *Signatures & Returns:* `reconcile()` returns `List[Order]` instead of `tuple[OrderIntent, ...]`. Reconciler must output intent deltas; order generation occurs at execution.
  - *Rounding & Rules:* Uses integer floor division (`// lot_size * lot_size`) on `int` quantities instead of `round_toward_zero(qty, step)` on `float` quantities. Lacks support for per-symbol overrides via `SymbolRules` (Spec 03 §2, Spec 08 §4).

### 3.4 `vector_trading/core/registry.py`
* **Owning Tasks:** `REG-01`, `REG-02`
* **Spec References:** Spec 03 §8, §8.1; Spec 11 §2, §3
* **Verdict:** `refactor` (Gap: M)
* **Concrete Gaps:**
  - *Type Naming:* Uses `AlphaMetadata` instead of `AlphaSpec` and `ParamSpec`.
  - *Parameter Binding:* `get_alpha(name)` returns metadata without a `.bind(**kwargs)` method. Spec 03 §8.1 and Spec 11 §2 mandate `get_alpha("name").bind(lookback=25)` returning an executable bound callable with type validation.
  - *Exception Types:* Raises standard `KeyError` instead of `AlphaNotFoundError`. Silent overwrite on duplicate registration instead of raising `DuplicateAlphaError`.
  - *Return Contracts:* `list_alphas()` returns a list of dictionaries instead of `list[AlphaSpec]`.
  - *Missing Discovery:* Missing AST-based file validator (`core/import_check.py`) and directory discovery `discover_alphas(path)`.

### 3.5 `vector_trading/core/series.py`
* **Owning Tasks:** `SER-01`, `SER-02`, `SER-03`, `SER-04`, `SER-07`
* **Spec References:** Spec 02 §2; Spec 03 §8.1; Spec 04 §2, §4, §6, §8
* **Verdict:** `rewrite` (Gap: L)
* **Concrete Gaps:**
  - *Module Decomposition:* Embeds `RollingWindow` and `EWMWindow` directly in `series.py`. Spec 02 §2 requires `core/rolling.py` containing `Rolling` and `Ewm` objects.
  - *Parent Alignment & Symbol Isolation:* Does not verify parent alignment or length/symbol matching during binary operations (`s1 + s2`). Relies on an ad-hoc check `self._parent._df["symbol"].n_unique() > 1`, which fails when a panel contains only a single symbol.
  - *Banned Methods Rule:* Directly exposes methods strictly banned by Spec 04 §8: `.values` (returning numpy), `.to_numpy()`, `.to_list()`. Lacks `BannedMethodError` wrappers with guidance messages for `iloc`, `loc`, `apply`, `itertuples`, etc.
  - *NaN / Infinity Normalization:* Does not normalize IEEE NaN and infinity to null in arithmetic per Spec 04 §4.

### 3.6 `vector_trading/core/dataframe.py`
* **Owning Tasks:** `SER-05`, `SER-07`
* **Spec References:** Spec 03 §1.3, §1.4; Spec 04 §7, §8; Spec 19 §4
* **Verdict:** `refactor` (Gap: M)
* **Concrete Gaps:**
  - *In-Place Mutation:* `__setitem__` mutates `self._df = self._df.with_columns(...)` directly. Spec 04 §7 and Spec 19 §4 strictly dictate copy-on-write / per-call copy semantics to prevent side-effects across alphas.
  - *Price Column Aliases:* Fails to resolve price aliases (`raw_close`, `raw_open`, `raw_high`, `raw_low` for `close`, `open`, `high`, `low`) mandated by Spec 03 §1.4.
  - *Missing Properties:* Missing `df.interval` (`"1d"`, `"1h"`, etc.), `df.symbols`, `df.datetimes`, `df.start_time`, `df.end_time`, `df.slice_time()`, and `df.last_n_bars()`.
  - *Banned Methods:* Does not trap pandas iteration methods (`iterrows`, `itertuples`, `apply`) with `BannedMethodError`.

### 3.7 `vector_trading/core/profile.py`
* **Owning Tasks:** `PRF-01`, `PRF-03`, `PRF-07`
* **Spec References:** Spec 02 §2.1, §6; Spec 03 §7, §8.1; Spec 07 §2, §4
* **Verdict:** `rewrite` (Gap: L)
* **Concrete Gaps:**
  - *Hardcoded Python Constants:* Hardcodes profiles as Python objects (`VN_STOCK_HSX`, `VN_FUTURES_VN30`, etc.) in source code. Spec 02 §2.1 and Spec 07 require built-in profiles to be package YAML files (`vector_trading/profiles/binance_spot.yaml`).
  - *Schema Incompatibilities:* Uses legacy/out-of-scope fields: `board_lot` (Spec 03 §8.1 explicitly forbids this; canonical is `quantity_step`), `tax_on_sell_bps` (dropped), `settlement_days` (dropped). Missing Spec 07 fields: `currency`, `quantity_step`, `min_order_qty`, `min_order_value`, `borrow_rate_annual_bps`, `time_zone`, `annualization_factor`.
  - *Error Types & Discovery:* `ProfileValidationError` inherits from `ValueError` instead of `ConfigError` and lacks structured `.problems: list[str]`. Searches `~/.vector-trading/profiles`, which violates Spec 02 §6 (no writes/reads in home directory). Missing `extends` YAML inheritance.

### 3.8 `vector_trading/core/causality.py`
* **Owning Tasks:** `SER-06`
* **Spec References:** Spec 03 §9; Spec 04 §9; Spec 06 §2
* **Verdict:** `refactor` (Gap: S)
* **Concrete Gaps:**
  - *Error Hierarchy:* Defines `LookaheadBiasError` as inheriting from `RuntimeError`. Spec 03 §9 places `LookaheadBiasError` in `vector_trading/errors.py` inheriting from `VectorTradingError`.
  - *Context Scope:* Prototype defaults to `SIGNAL` phase at all times. Spec 04 §9 requires an `in_alpha_eval()` context guard so that inspection methods and forward operations are allowed during exploratory scripting and only restricted inside strategy evaluation.

### 3.9 `vector_trading/ta/__init__.py`
* **Owning Tasks:** `TA-01`
* **Spec References:** Spec 02 §2, §4; Spec 05 §2
* **Verdict:** `refactor` (Gap: S)
* **Concrete Gaps:**
  - *Manual Aggregation:* Manually imports every individual operator from four prototype files. Spec 05 §2 and Spec 02 §4 dictate that `ta/__init__.py` must automatically collect all operators decorated with `@ta_op` across sub-modules.
  - *Registration Hook:* Exposes `CUSTOM_TA` dictionary; must align with `@register_ta` prefix collision rules in Spec 05 §4.

### 3.10 `vector_trading/ta/ts.py`
* **Owning Tasks:** `TA-01`, `TA-03`, `TA-04`, `TA-05`, `TA-06`, `TA-07`, `TA-10`
* **Spec References:** Spec 02 §2, §2.1; Spec 05 §3, §4, §9
* **Verdict:** `rewrite` (Gap: L)
* **Concrete Gaps:**
  - *Monolithic Structure:* Consolidates trend, momentum, volatility, statistics, and recursive indicators into a single 191-line file. Spec 02 §2 and `TA-01` mandate splitting into five discrete modules: `ts_trend.py`, `ts_momentum.py`, `ts_volatility.py`, `ts_volume.py`, `ts_stats.py`.
  - *Flawed Algorithms:* 
    - `ts_wma`: Implemented as an approximation using EMA (`span = (window + 1) / 2`). WMA must be an exact linear weighted moving average.
    - `ts_supertrend`: Implemented using non-recursive element-wise logic (`(direction >= 0) * lower_basic + ...`), which fails to hold bands when price trades within channel. Supertrend is inherently recursive and requires loop kernels (`ta/_kernels.py`, Task `TA-10`).
  - *Missing Operator Metadata:* No functions have `@ta_op` decorators specifying category, tier, lookback formula, inputs, and outputs.

### 3.11 `vector_trading/ta/cs.py`
* **Owning Tasks:** `TA-08`, `TA-14`
* **Spec References:** Spec 05 §6, §9
* **Verdict:** `refactor` (Gap: S)
* **Concrete Gaps:**
  - *Missing Operator Metadata:* Lacks `@ta_op` decorators.
  - *Null Handling:* `cs_rank` computes `pl.col().count().over("datetime")` which includes null entries, causing ranking distortion when panels are unbalanced.
  - *Missing Operators:* Lacks Tier 2 `cs_neutralize(s, groups)` operator (Task `TA-14`).

### 3.12 `vector_trading/ta/tf.py`
* **Owning Tasks:** `TA-09`
* **Spec References:** Spec 02 §2; Spec 05 §7
* **Verdict:** `refactor` (Gap: S)
* **Concrete Gaps:**
  - *Look-Ahead Bias in Scaling:* `tf_scale` computes `s._s.min()` and `s._s.max()` across the entire historical series. Using future extrema in an alpha evaluation causes severe look-ahead bias; scaling must be rolling or cross-sectional.
  - *Missing Utilities:* Lacks fundamental transforms specified in `TA-09`: `ref`, `if_else`, `ts_latch` (to be located in `ta/util.py`). Lacks `@ta_op` metadata.

### 3.13 `vector_trading/ta/cdl.py`
* **Owning Tasks:** `TA-15`
* **Spec References:** Spec 05 §8; Spec 24 Q-06
* **Verdict:** `refactor` (Gap: M)
* **Concrete Gaps:**
  - *Incomplete Coverage:* Implements only 4 patterns (`cdl_doji`, `cdl_hammer`, `cdl_shooting_star`, `cdl_engulfing`). Task `TA-15` specifies 14 standard candlestick patterns.
  - *Missing Operator Metadata:* Lacks `@ta_op` decorators.

### 3.14 `vector_trading/engine/backtest.py`
* **Owning Tasks:** `ENG-01`, `ENG-02`, `ENG-03`, `ENG-04`, `ENG-05`, `ENG-08`, `ENG-11`, `ENG-13`
* **Spec References:** Spec 02 §3; Spec 03 §4, §5, §7; Spec 08; Spec 09; Spec 10; Spec 19 §5
* **Verdict:** `rewrite` (Gap: L)
* **Concrete Gaps:**
  - *Inline Execution & State Smear:* Inlines trade execution, fee calculation, FIFO lot matching, cash accounting, and metrics calculation in one loop. Must delegate to `SimAccount` (`portfolio/sim_account.py`), `engine/fills.py`, and `engine/metrics.py`.
  - *Missing Pipeline Stages:* Omits weight pipeline sanitization (`portfolio/weights.py`), intrabar stop checks (`risk/stops.py`), circuit breakers (`risk/breakers.py`), and positions frame export (`price_time <= datetime`).
  - *Look-Ahead & Pre-Check:* Omits pre-run prefix check (`engine/check.py`, `ENG-11`).
  - *Prohibited Magic Numbers:* Hardcodes `252.0` annualization days directly in loop math, in violation of Spec 19 §5. Defaults `initial_cash` to `1_000_000_000.0` (VND) instead of profile currency default (`10,000`).

### 3.15 `vector_trading/engine/risk.py`
* **Owning Tasks:** `RSK-01`
* **Spec References:** Spec 02 §2.1; Spec 03 §7; Spec 09 §2, §3
* **Verdict:** `delete` (Rewrite into `risk/` package) (Gap: M)
* **Concrete Gaps:**
  - *Layer Violation:* Placed in `engine/` (L4) instead of dedicated `risk/` package (L3).
  - *Incomplete Logic:* Contains a minimal 34-line stub (`RiskFilter`) that only checks peak equity. Missing `RiskState` serialization, multi-level stops (trailing, stop loss, take profit, time stop), circuit breakers (drawdown, consecutive losses), and re-entry cooldown tracking.
  - *Scheduled Action:* Migration table in Spec 02 §2.1 and Task `RSK-01` require deleting this file.

### 3.16 `vector_trading/optimize/__init__.py`
* **Owning Tasks:** `FND-03`, `OPT-04`
* **Spec References:** Spec 02 §2; Spec 12
* **Verdict:** `refactor` (Gap: S)
* **Concrete Gaps:**
  - *Coupling:* Re-exports storage internals (`SnapshotStore`, `DEFAULT_DB_PATH`) from `optimize.snapshots`. Storage belongs in `store/`.

### 3.17 `vector_trading/optimize/grid.py`
* **Owning Tasks:** `OPT-05`, `OPT-06`
* **Spec References:** Spec 12 §3, §4
* **Verdict:** `refactor` (Gap: M)
* **Concrete Gaps:**
  - *Security Vulnerability:* Uses Python `eval(constraint, {"__builtins__": {}}, c)` to filter combinations. Spec 12 §3 and task `OPT-06` mandate a secure AST-based expression evaluator (`optimize/constraint.py`) to prevent arbitrary code execution.
  - *Missing Experiment Loader:* Does not parse multi-parameter YAML experiment files (`OPT-05`).

### 3.18 `vector_trading/optimize/snapshots.py`
* **Owning Tasks:** `OPT-01`, `OPT-02`, `OPT-04`, `OPT-10`
* **Spec References:** Spec 02 §2.1; Spec 12 §2, §5
* **Verdict:** `delete` (Rewrite into `store/snapshots.py`) (Gap: L)
* **Concrete Gaps:**
  - *Layer & Package Separation:* Located in `optimize/` instead of `store/`. Task `OPT-04` explicitly orders deleting this module.
  - *Schema Architecture:* Hardcodes DDL table definitions in Python strings. Spec 12 §5 requires numbered SQL migration scripts in `store/migrations/` (e.g. `0001_init.sql`).
  - *Hashing Invariants:* Hashing function uses `json.dumps(..., sort_keys=True)` without fixed separators (`separators=(",", ":")`), producing non-canonical hashes.
  - *Incomplete Run Types:* Only supports grid search sweeps; does not store standalone backtests or comparisons, nor parquet artifact references.

### 3.19 `vector_trading/optimize/runner.py`
* **Owning Tasks:** `OPT-07`, `OPT-08`, `OPT-09`, `OPT-11`
* **Spec References:** Spec 03 §5.1, §7; Spec 12 §6, §7, §8
* **Verdict:** `rewrite` (Gap: L)
* **Concrete Gaps:**
  - *Missing Train/Test Split:* Evaluates parameters across the entire panel. Spec 12 §6 and Spec 24 R-05 strictly require train/test splitting (e.g. 70/30) to compute out-of-sample performance.
  - *Missing Overfitting Metrics:* Does not compute Spearman rank correlation between train and test results (`OPT-09`).
  - *No Cancellation or Progress:* Lacks `ProgressCallback` and `CancelToken` hooks (`ProgressEvent`), preventing graceful cancellation and progress reporting in UI/CLI.
  - *Sequential Execution:* Runs single-threaded; needs process pool parallelization (`jobs` parameter, `OPT-11`).

### 3.20 `vector_trading/server/app.py`
* **Owning Tasks:** `CLI-10`
* **Spec References:** Spec 02 §2.1; Spec 24 Decision D-07
* **Verdict:** `delete` (Gap: S)
* **Concrete Gaps:**
  - *Architectural Deprecation:* Decision D-07 permanently removes the FastAPI HTTP server. Web UI (M4) executes the CLI directly via `pbt --json`. Task `CLI-10` deletes this directory and its dependencies.

### 3.21 `vector_trading/cli/main.py`
* **Owning Tasks:** `CLI-01`, `CLI-02`, `CLI-03`, `CLI-04`, `CLI-05`, `CLI-06`, `CLI-07`, `CLI-08`, `CLI-10`, `CLI-11`, `CLI-14`
* **Spec References:** Spec 02 §2, §2.1; Spec 13 §2, §3, §4, §5
* **Verdict:** `rewrite` (Gap: L)
* **Concrete Gaps:**
  - *Monolithic Design:* 545 lines containing all CLI commands in a single module. Spec 02 §2.1 and `CLI-01` mandate modular command groups in `cli/cmd_*.py` discovered by `main.py`.
  - *Output Formats:* Uses Rich console tables exclusively. Spec 13 §2 requires clean Markdown by default and structured `--json` envelopes conforming to JSON schemas (`cli/schemas/`).
  - *Exit Codes:* Does not implement platform exit codes (0=success, 1=user error, 2=data error, 3=alpha error, 4=cancelled, 5=internal error).
  - *Banned Commands & Aliases:* Exposes deprecated `serve` command and obsolete `history` alias. Missing required commands (`check`, `data fetch`, `data preview`, `data refresh`, `ta list`, `metrics list`).
  - *Signal Handling:* No SIGINT/SIGTERM handling (`cli/signals.py`, `CancelToken`).

---

## 4. Audit of Non-Code Prototype Components

### 4.1 `web/`
* **Owning Tasks:** `WEB-01` to `WEB-14` (Milestone M4)
* **Spec Reference:** Spec 16
* **Verdict:** `rewrite` / create fresh (Gap: M)
* **Findings:** Directory does not exist in the repository (prototype referenced a placeholder `web/dist`). Must be scaffolded in M4 as a Next.js App Router project communicating with `pbt --json` via `web/src/lib/pbt.ts`.

### 4.2 `profiles/`
* **Owning Tasks:** `PRF-03`, `PRF-07`, `PRF-08`
* **Spec Reference:** Spec 07
* **Verdict:** `delete` (12 files) / `rewrite` (1 file) (Gap: M)
* **Findings:** Contains 13 legacy YAML profiles based on prototype schema (`board_lot`, `settlement_days`, `tax_on_sell_bps`). Task `PRF-07` specifies deleting 12 of them and keeping one custom example (`binance_spot_longshort.yaml`), while built-in profiles move to package data `vector_trading/profiles/binance_spot.yaml`.

### 4.3 `alphas/`
* **Owning Tasks:** `REG-04` to `REG-07`
* **Spec Reference:** Spec 11 §4
* **Verdict:** `refactor` (Gap: S)
* **Findings:** `sample_momentum.py` is clean and adheres to the `(df: DataFrame, **params) -> Series` contract; it should be refactored into the canonical playbook alpha (`cross_sectional_momentum.py`). `vn30f_trend_atr.py` is Vietnam-derivatives specific and can be deprecated.

### 4.4 `skills/vector-trading/SKILL.md`
* **Owning Tasks:** `DOC-03`
* **Spec Reference:** Spec 18 §3
* **Verdict:** `rewrite` (Gap: M)
* **Findings:** Contains legacy concepts (Vietnam T+2.5, VN30, VND currency, obsolete `get_registered_alpha` and `VN_STOCK_PROFILE` imports). Must be rewritten to reflect Spec 03 canonical names (`get_alpha().bind()`, `load_data()`, `binance_spot`).

### 4.5 `setup.sh`
* **Owning Tasks:** `DOC-01`
* **Spec Reference:** Spec 18 §2
* **Verdict:** `rewrite` (Gap: M)
* **Findings:** Modifies user environment outside the repository (`mkdir ~/.local/bin ~/.vector-trading`, symlinks into `~/.gemini/...`), targets Python 3.10 instead of 3.11+, and generates outdated VN30 data. Must be rewritten to be idempotent, self-contained, and support standard flags (`--clean`, `--dev`, `--no-data`).

### 4.6 `README.md`
* **Owning Tasks:** `DOC-02`
* **Spec Reference:** Spec 18 §5
* **Verdict:** `rewrite` (Gap: M)
* **Findings:** Contains unverified performance claims ("under 50 microseconds"), references out-of-scope markets (Vietnam T+2.5), and diverges from the mandated 8-section sequence. Must be rewritten.

### 4.7 `tests/`
* **Owning Tasks:** `QA-01` to `QA-05`, `FND-10`
* **Spec Reference:** Spec 20 §2
* **Verdict:** `refactor` (restructure) (Gap: M)
* **Findings:** All 8 test files reside in a flat root folder (`tests/`). They must be migrated to `tests/unit/<package>/`, `tests/integration/`, `tests/fixtures/`, and `tests/golden/`. Deprecated tests (`test_server.py`) must be deleted (`CLI-10`).

### 4.8 `pyproject.toml`
* **Owning Tasks:** `FND-01`
* **Spec Reference:** Spec 02 §5; Spec 19 §1
* **Verdict:** `refactor` (Gap: S)
* **Concrete Gaps:** Includes `fastapi` and `uvicorn` as core dependencies; packages `httpx` and `websockets` in core instead of optional `binance` extra; requires Python `>=3.10` instead of `>=3.11`; specifies `polars>=0.20.0` instead of `polars>=1.0`; lacks `dev` tool configurations (`ruff`, `mypy`).

---

## 5. Recommendation for Q-14

**Question Q-14:** *Existing prototype code: refactor it task by task, or rewrite modules from the spec?*

### Decision & Recommendation:
We recommend a **targeted hybrid approach** that rewrites core domain models, execution, and storage while refactoring data containers, mathematical operators, and registration:

1. **Modules to REWRITE (10 modules / assets):**
   - `core/types.py`: Fundamental domain models changed completely (integer vs float quantities, dropping Vietnam T+2.5 `ShareLot` and ATO/ATC orders, adding 6 missing enums and dataclasses like `OrderIntent`, `Rejection`, `PositionView`, `AccountSnapshot`).
   - `core/reconciler.py`: Violates layer rules (lives in `core`, should be `portfolio/reconciler.py`). Responsibilities misplaced (weight pipeline, leverage, and settlement mixed into reconciler). Must be rewritten into `portfolio/reconciler.py` returning `OrderIntent`, using `SymbolRules` and `round_toward_zero`. Prototype module to be deleted (`ACC-05`).
   - `core/series.py`: Architectural and semantic divergence: combines series without parent alignment, rolling/ewm logic must be split into `core/rolling.py`, exposes forbidden `.values` / `.to_numpy()` violating banned methods rule, misses NaN/inf normalization.
   - `core/profile.py`: Hardcoded Python uppercase constants must be replaced by package YAML (`binance_spot.yaml`). Schema changed completely (removes `board_lot`, `settlement_days`, `tax_on_sell_bps`; adds `quantity_step`, `currency`, `time_zone`, `borrow_rate_annual_bps`).
   - `ta/ts.py`: Monolithic 191-line file containing inaccurate implementations (e.g. `ts_wma` approximated as EMA, `ts_supertrend` non-recursive and broken). Must be rewritten and decomposed into five distinct `ts_*.py` files, plus `ta/_kernels.py` and `ta/_registry.py`.
   - `engine/backtest.py`: Monolithic simulation with inline fills, inline metrics, inline settlement lots, hardcoded `252.0` annualization days, and `1B VND` initial cash. Must be rewritten to use `SimAccount`, `portfolio/weights.py`, `engine/fills.py`, `engine/metrics.py`, prefix pre-check, and positions frame output.
   - `engine/risk.py`: Lives in `engine` instead of L3 `risk/`. A 34-line stub that only tracks peak equity. Must be deleted (`RSK-01`) and rewritten as the `risk/` package (`config.py`, `state.py`, `stops.py`, `breakers.py`).
   - `optimize/snapshots.py`: Lives in `optimize` instead of L5 `store/`. Hardcoded DDL strings instead of migration files, non-canonical JSON hashing, missing artifact tracking and backtest storage. Must be deleted (`OPT-04`) and rewritten as `store/snapshots.py` with `store/migrations/`.
   - `optimize/runner.py`: Missing fundamental requirements: train/test split, overfitting detection, `ProgressCallback`/`CancelToken`, and multi-process execution. Must be rewritten.
   - `cli/main.py`: Monolithic 545-line file containing all commands. Must be rewritten as a modular CLI (`main.py` discoverer, `output.py`, `common.py`, and separate `cmd_*.py` modules), default Markdown output, `--json` envelope, and structured exit codes.
   - External tools `setup.sh`, `README.md`, and `skills/vector-trading/SKILL.md` must be rewritten to purge legacy concepts and reflect frozen contracts.

2. **Modules to REFACTOR / KEEP (8 modules / assets):**
   - `core/causality.py`: The `contextvars` mechanism with token management in `target_context()` is clean and thread-safe. Keep and refactor to move `LookaheadBiasError` to `errors.py` and integrate `in_alpha_eval`.
   - `core/registry.py`: The `inspect.signature` mechanism in `register_alpha` is a clean foundation. Refactor to introduce `AlphaSpec`, `ParamSpec`, `.bind()`, and proper exception classes.
   - `core/dataframe.py`: Polars wrapper structure is solid. Refactor to add copy-on-write semantics on column assignment, properties (`symbols`, `datetimes`, `interval`), price aliases, and banned method guards.
   - `ta/cs.py`: Polars `.over("datetime")` expressions for cross-sectional ranking and z-score are vector-native. Refactor to add `@ta_op` metadata and null handling.
   - `ta/tf.py`: Element-wise mathematical transformations are straightforward. Refactor to fix `tf_scale` look-ahead risk, add `@ta_op`, and move utility functions (`ref`, `if_else`, `ts_latch`) to `ta/util.py`.
   - `ta/cdl.py`: Candlestick logic is vectorized. Refactor to add `@ta_op` and expand from 4 to 14 patterns.
   - `optimize/grid.py`: `parse_grid_spec` and `expand_grid` are effective and close to target. Refactor `eval()` to use safe AST constraint parsing in `optimize/constraint.py` and add experiment file parsing.
   - `alphas/sample_momentum.py`: Good prototype alpha cleanly adhering to `(df: DataFrame, **params) -> Series`. Refactor as `alphas/cross_sectional_momentum.py` or playbook example.

3. **Modules to DELETE (3 modules / packages):**
   - `server/app.py` & `tests/test_server.py`: Deprecated per Decision D-07 (FastAPI server removed).
   - `core/reconciler.py`: Moved to `portfolio/reconciler.py`.
   - `engine/risk.py`: Moved to `risk/`.
   - `optimize/snapshots.py`: Moved to `store/snapshots.py`.
   - `profiles/*.yaml` (12 non-example files): Replaced by package data `vector_trading/profiles/binance_spot.yaml` and one custom example `profiles/binance_spot_longshort.yaml`.

### Impact on Task Board Sizing:
Because the task board (`specs/23_TASK_BOARD.md`) was prudently sized assuming significant implementation work for `core`, `engine`, `store`, and `cli`, most task sizes remain unchanged. However, reusing the prototype's existing algorithms permits **downsizing 2 tasks**:
- **`TA-08` (Tier 1 Cross-sectional operators):** Downsized from **M to S**. `ta/cs.py` already implements vectorized `cs_rank`, `cs_zscore`, `cs_demean`, and `cs_scale` using Polars `.over("datetime")`. The task only needs `@ta_op` metadata decoration and null-handling checks.
- **`OPT-05` (Grid parsing and expansion):** Downsized from **M to S**. `optimize/grid.py` already implements `parse_grid_spec` (range `start..stop:step` and list `[1,2,3]`) and `expand_grid` with Cartesian product. The remaining work is simply adding the YAML experiment file wrapper.

All other task sizes on the board (`FND-05` M, `SER-01` L, `PRF-01` M, `ACC-04` M, `RSK-01` M, `ENG-03` L, `OPT-08` L, `CLI-01` M) are verified as accurate because the prototype code must be rewritten to satisfy the architecture, layer, and correctness invariants.
