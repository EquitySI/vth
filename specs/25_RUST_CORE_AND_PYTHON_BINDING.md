# Spec 25: Rust Core and Python Binding

| | |
|---|---|
| **Status** | Ready. **Authoritative for the language split.** Where another spec describes a Python module that this spec moves to Rust, this spec wins and the other spec's behaviour (rules, numbers, examples) is unchanged. |
| **Milestone** | M0 (workspace, binding, error mapping, frame exchange), then each lane delivers its Rust module in its own milestone |
| **Owner lane** | RS (new), with FND |
| **Code** | `Cargo.toml`, `crates/vt-core/`, `crates/vt-py/`, `vector_trading/_core*` (built), `rust-toolchain.toml`, `deny.toml` |
| **Decisions** | [D-39 to D-45](24_DECISIONS_AND_OPEN_QUESTIONS.md) |
| **Depends on** | [03 Contracts](03_DATA_MODEL_AND_CONTRACTS.md), [02 Architecture](02_ARCHITECTURE.md) |

---

## 1. Decision in one paragraph

**Alphas are written in Python. Everything that simulates, in Rust.** A user (or an AI agent) writes
one Python function per alpha on the pandas-like `Series` API, which runs on Polars. The backtest
ledger, the simulated account, the reconciler, the weight pipeline, risk, metrics, grid search
helpers and the paper trading step are written in Rust (with Polars for table work) and reach Python
through one PyO3 extension module, `vector_trading._core`. The `pbt` CLI, the registry, the check
command, storage and network access stay in Python. Tables cross the boundary zero-copy as Polars
frames. The rules of the project (Specs 04 to 15) do not change; only where they are implemented.

```
                Python (authoring, orchestration, I/O)                         Rust (simulation core)
 ┌───────────────────────────────────────────────────────────────┐   ┌───────────────────────────────────┐
 │ alpha(df, **params) -> Series        pbt CLI, registry, check │   │ vt-core                           │
 │ Series / DataFrame / ta (Polars)     optimize orchestration   │   │  profile, calendar, rules         │
 │ data files, Binance client, feeds    SnapshotStore (SQLite)   │   │  panel normalize + validate       │
 │ progress, signals, JSON/Markdown     paper loop (async feeds) │   │  weight pipeline, reconciler      │
 └───────────────┬───────────────────────────────────────────────┘   │  sim account, fills, risk         │
                 │ vector_trading._core  (PyO3, pyo3-polars)         │  ledger loop, metrics             │
                 └──────────────────────────────────────────────────►│  grid, split, ranking, overfit    │
                       frames: Arrow C interface, zero-copy          │  recursive indicator kernels      │
                                                                     │  paper step (same as the ledger)  │
                                                                     └───────────────────────────────────┘
```

## 2. Why this split

| Reason | Detail |
|---|---|
| Speed where it counts | The ledger is a sequential loop over bars that the Series API cannot vectorize ([Spec 10](10_BACKTEST_ENGINE.md) section 1). In Python it dominates sweeps; in Rust it is one to two orders of magnitude faster, so grids of thousands of combinations are practical. |
| Alphas stay easy | Strategy authors, and AI agents writing strategies, keep Python, Polars semantics and the guard rails of [Spec 04](04_SERIES_AND_DATAFRAME_API.md). Nothing in the alpha contract changes. |
| One implementation of the money logic | Backtest and paper trading call the **same Rust step**, so parity ([Spec 06](06_CAUSALITY_AND_PARITY.md) section 6) holds by construction, not by testing two copies. |
| Correctness | Strong types, no `None` surprises, exhaustive `match` on enums, and property tests in `proptest` suit accounting and rule code. |
| Determinism | Fixed float operation order, no hidden state, and thread-count invariance are easier to guarantee in one small, I/O-free core. |

Costs, accepted: a Rust toolchain for developers; a native wheel per platform; a version coupling
between Rust Polars and Python Polars ([R-12](24_DECISIONS_AND_OPEN_QUESTIONS.md)); two languages to
keep consistent (section 9).

## 3. Who owns what

| Area | Language | Where | Notes |
|---|---|---|---|
| Alpha code, `@register_alpha`, `@register_ta`, playbook | Python | `alphas/`, `core/registry.py` | The only user code |
| `Series`, `DataFrame`, `Rolling`, `Ewm`, causality guard | Python (Polars) | `core/series.py`, `core/dataframe.py`, ... | [Spec 04](04_SERIES_AND_DATAFRAME_API.md) unchanged |
| `ta` operators | Python (Polars expressions) | `ta/` | Recursive kernels in Rust, see below |
| Recursive indicator kernels (`kama`, `supertrend`, `psar`, `heikin_ashi`, ...) | **Rust** | `crates/vt-core/src/kernels/` | Called from `ta/_kernels.py` as thin wrappers; replaces NumPy ([D-08](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| Strategy import check, registry, discovery | Python | `core/import_check.py` | Needs to import Python files |
| Prefix test, lookback measurement (`pbt check`) | Python | `engine/check.py` | It re-evaluates the Python alpha many times |
| Market profile fields, validation, calendar, symbol rules | **Rust** | `profile.rs`, `calendar.rs`, `rules.rs` | YAML is read in Python (`extends`, directories), validated in Rust |
| Panel normalization and validation, interval inference | **Rust** | `panel.rs` | Files are read and written in Python |
| Synthetic sample generator | **Rust** | `sample.rs`, `rng.rs` | Own PRNG and `libm`, byte-identical output |
| Weight pipeline, reconciler, `SimAccount` | **Rust** | `weights.rs`, `reconciler.rs`, `sim_account.rs` | [Specs 08](08_SIMULATED_ACCOUNT_AND_RECONCILER.md), [09](09_RISK_AND_WEIGHT_PIPELINE.md) |
| Stops, breakers, `RiskState`, `RiskConfig` rules | **Rust** | `risk/` | |
| Fill model, ledger loop, `BacktestConfig` rules, result tables | **Rust** | `sim/` | [Spec 10](10_BACKTEST_ENGINE.md) |
| Metrics and the `METRICS` registry | **Rust** | `metrics.rs` | `pbt metrics list` reads it |
| `compare()` (raw, managed, benchmark) | Python | `engine/compare.py` | Three calls of the Rust ledger |
| `combine_alphas` | Python | `engine/combine.py` | Blends alpha outputs |
| Grid syntax, expansion, constraint evaluator, split, ranking, overfitting indicators | **Rust** | `optimize/` | [Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md) sections 2 to 4 |
| Sweep orchestration (evaluate alpha per combination, call the ledger, collect steps) | Python | `optimize/runner.py` | Threads, GIL released in Rust |
| Snapshot store (SQLite), config hash, migrations | Python | `store/` | Standard library `sqlite3`, `hashlib` |
| Data files, fingerprint, dataset catalog, Binance client and fetcher | Python | `data/` | Network and disk are Python only |
| Paper trading: simulated broker, order checks, restart state, step | **Rust** (`PaperCore`) | `paper/` in `vt-core` | Same step as the ledger |
| Paper trading: feeds, bar buffer, loop, control, state database | Python | `vector_trading/paper/` | Async feeds stay in Python |
| CLI, JSON and Markdown rendering, signals, progress bar | Python | `cli/` | Thin, calls the library |
| Web UI | TypeScript | `web/` | Unchanged: calls `pbt` |

**Rule of thumb.** If it runs the user's alpha, touches the network or disk, or renders output: Python.
If it applies market rules to numbers or loops over bars: Rust.

## 4. Repository layout

```
vector-trading/
├── Cargo.toml                    # workspace
├── rust-toolchain.toml           # pinned stable toolchain
├── deny.toml                     # cargo-deny: allowed crates, licenses
├── crates/
│   ├── vt-core/                  # pure Rust library, no PyO3, no I/O
│   │   └── src/
│   │       ├── lib.rs
│   │       ├── error.rs          # VtError, ErrorKind
│   │       ├── types.rs          # enums, Order, Fill, PositionView, AccountSnapshot (Spec 03 section 5)
│   │       ├── schema.rs         # panel column names
│   │       ├── rng.rs            # SplitMix64 / xoshiro256**, seeded
│   │       ├── profile.rs        # MarketProfile, validation (Spec 07)
│   │       ├── calendar.rs       # TradingCalendar
│   │       ├── rules.rs          # TradingRules, SymbolRules (Spec 08 section 2)
│   │       ├── panel.rs          # normalize, validate, interval inference (Spec 14)
│   │       ├── sample.rs         # synthetic sample generator
│   │       ├── account.rs        # Account trait
│   │       ├── sim_account.rs    # SimAccount
│   │       ├── reconciler.rs     # reconcile, round_toward_zero
│   │       ├── weights.rs        # weight pipeline
│   │       ├── risk/             # config.rs, state.rs, stops.rs, breakers.rs
│   │       ├── sim/              # config.rs, fills.rs, step.rs (Simulator::step), ledger.rs, result.rs
│   │       ├── metrics.rs        # METRICS registry and definitions
│   │       ├── optimize/         # grid.rs, constraint.rs, split.rs, rank.rs, overfit.rs
│   │       ├── kernels/          # recursive indicator kernels
│   │       └── paper/            # core.rs (PaperCore), checks.rs
│   └── vt-py/                    # cdylib: PyO3 module vector_trading._core
│       └── src/                  # lib.rs, frames.rs, errors.rs, one file per bound area
├── vector_trading/               # the Python package (Spec 02 section 2)
└── tests/                        # Python tests; Rust tests live next to the code and in crates/*/tests
```

`pyproject.toml` uses `maturin` as build backend (mixed layout):

```toml
[build-system]
requires = ["maturin>=1.7,<2"]
build-backend = "maturin"

[tool.maturin]
manifest-path = "crates/vt-py/Cargo.toml"
module-name = "vector_trading._core"
python-packages = ["vector_trading"]
```

## 5. Rules for the Rust crates

| Rule | Reason |
|---|---|
| `vt-core` depends on neither PyO3 nor any network, database, process or async-runtime crate. **[CI]** (`cargo deny`, dependency test) | It stays pure and testable with `cargo test` alone ([D-41](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| `vt-core` performs no file, network, environment or clock access. Times and seeds come in as arguments. **[CI]** (lint on `std::fs`, `std::env`, `SystemTime`, `Instant` in non-test code) | No hidden inputs; same rule as Python ([Spec 19](19_CODING_RULES.md) sections 3, 6) |
| `#![forbid(unsafe_code)]` in `vt-core`. `vt-py` may use `unsafe` only through PyO3/pyo3-polars APIs; any own `unsafe` block needs a `// SAFETY:` comment and review by the RS lead. **[CI]** | |
| `clippy::pedantic` subset and `-D warnings`; `unwrap`, `expect`, `panic!`, `todo!`, indexing that can panic are denied outside tests. **[CI]** | A panic must never cross the FFI boundary |
| Every public function returns `Result<_, VtError>` when the user can cause the failure. Messages follow the three-part rule of [Spec 19](19_CODING_RULES.md) section 7 (what, which value, how to fix). | The CLI prints them |
| All transcendental functions (`exp`, `ln`, `pow`, `sin`, `cos`, `tan`) come from the `libm` crate, not from `std`. | Identical results on every platform ([D-12](24_DECISIONS_AND_OPEN_QUESTIONS.md), I7) |
| Output order never depends on hash order: use `BTreeMap`, `IndexMap` with sorted insertion, or sorted `Vec`. Symbols are processed in sorted order. | Determinism ([Spec 19](19_CODING_RULES.md) section 8) |
| Floating-point operations are written in a fixed order. No `fast-math`, no reassociating reductions. Parallelism (Rayon or threads) is allowed only across **independent items** (for example combinations of a sweep), never inside a reduction that produces one number. | Thread-count invariance |
| The ledger loop does not call Polars per bar. Before the loop, columns are extracted into plain `Vec<f64>` / index arrays; the loop works on those. | A Polars call costs far more than an array read ([Spec 19](19_CODING_RULES.md) section 4) |
| Money, prices, quantities, weights are `f64` ([D-12](24_DECISIONS_AND_OPEN_QUESTIONS.md)). Rounding of quantities happens in `reconciler::round_toward_zero` only. | One place for rounding |
| Datetimes are `i64` nanoseconds since the Unix epoch, UTC. Conversions to local time exist only in `calendar.rs`. | Bar times are UTC bar ends ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 1.3) |
| Every module has a `//!` doc comment saying what it owns; public items have doc comments with units. | |
| `cargo fmt` and `cargo clippy` clean; formatting is decided by `rustfmt`. **[CI]** | |

## 6. The Python-visible API (`vector_trading._core`)

This is the contract between the two languages. It is **private**: users import only the names of
[Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 8. Python modules wrap `_core`; nothing outside
`vector_trading/` imports it. Dict arguments are JSON-like (`str`, `int`, `float`, `bool`, `None`,
`list`, `dict`); datetimes in dicts are ISO 8601 strings with `Z`. A function raises the exception
classes of section 8.

### 6.1 Data and rules

| Function or class | Purpose |
|---|---|
| `validate_profile(d: dict) -> dict` | Validate a profile dict ([Spec 07](07_MARKET_PROFILES.md) section 2), return the normalized dict (stable key order), or raise `ProfileValidationError` with every problem |
| `TradingCalendar(profile: dict)` | Methods of [Spec 07](07_MARKET_PROFILES.md) section 4 (`is_trading_day`, `trading_date`, `next_trading_day`, `session_open`, `session_close`, `is_open`, `bar_start`, `daily_bar_end`, `trading_days`) |
| `SymbolRules(profile: dict, instruments: DataFrame \| None)` | `get(symbol) -> dict` with `lot_size`, `min_qty`, `min_notional` |
| `normalize_panel(frame: DataFrame, profile: dict \| None, interval: str \| None) -> (DataFrame, str \| None, list[str])` | Rename aliases, convert to `Datetime("ns","UTC")` bar ends, cast types, sort by `(symbol, datetime)`, infer the interval; returns the panel, the interval and notices ([Spec 14](14_DATA_LOADING_AND_INGESTION.md) section 3) |
| `validate_panel(frame: DataFrame, profile: dict \| None) -> dict` | The `ValidationReport` of [Spec 14](14_DATA_LOADING_AND_INGESTION.md) section 4 (`valid`, `problems`, `problem_count`) |
| `generate_sample(symbols: int, bars: int \| None, interval: str, seed: int) -> (DataFrame, DataFrame)` | Panel and instruments table ([Spec 14](14_DATA_LOADING_AND_INGESTION.md) section 7) |

### 6.2 Simulation

| Function or class | Purpose |
|---|---|
| `validate_backtest_config(d: dict) -> dict`, `validate_risk_config(d: dict, profile: dict, has_sectors: bool) -> dict` | Rules and defaults of `BacktestConfig` and `RiskConfig` ([Specs 10](10_BACKTEST_ENGINE.md) section 3, [09](09_RISK_AND_WEIGHT_PIPELINE.md) section 2); returns the normalized dict |
| `run_backtest(panel, raw_weights, profile, config, risk, instruments, *, start, end, progress, cancel) -> LedgerOutput` | The whole ledger over `[start, end]` with fresh cash ([Spec 10](10_BACKTEST_ENGINE.md) section 4) |
| `run_split(panel, raw_weights, profile, config, risk, instruments, split_at, *, keep_tables, cancel) -> (LedgerOutput, LedgerOutput)` | Train and test ledgers for one sweep combination ([Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md) section 3) |
| `LedgerOutput` | Attributes: `equity: DataFrame`, `trades: DataFrame`, `positions: DataFrame \| None`, `metrics: dict`, `diagnostics: dict`, `events: list[dict]` |
| `compute_metrics(equity: DataFrame, trades: DataFrame, initial_cash: float, days_per_year: float, risk_free_rate: float, interval: str) -> dict` | The metric registry on given tables (used by tests and `signal`) |
| `metrics_registry() -> list[dict]` | `key`, `description` of every metric (for `pbt metrics list`) |
| `apply_weight_pipeline(raw: dict, risk: dict, profile: dict, state: dict, sectors: dict \| None) -> (dict, dict)` | Pure function of [Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md) section 3, for `pbt signal` and tests |
| `reconcile(targets, prices, account_state, rules, config, at) -> (list[dict], list[dict])` | Pure function of [Spec 08](08_SIMULATED_ACCOUNT_AND_RECONCILER.md) section 4 on an account state dict |
| `Simulator(profile, config, risk, instruments, initial_cash)` | The stateful step used by `run_backtest` and by paper trading: `step(bars: DataFrame, raw_weights: dict, at) -> StepOutput`, `state() -> dict`, `from_state(d)` |
| `PaperCore(simulator_state, checks: dict)` | `Simulator` plus order-level checks and idempotent ids ([Spec 15](15_PAPER_TRADING.md) section 7); `on_bar(...)`, `control(...)`, `state() -> dict`, `from_state(d)` |

### 6.3 Optimization helpers

| Function | Purpose |
|---|---|
| `parse_grid_spec(spec: str) -> (str, list)` | One `--grid` value ([Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md) section 2.1) |
| `expand_grid(grid: dict, param_order: list[str], types: dict, constraint: str \| None, max_combos: int) -> list[dict]` | Stable Cartesian product with the constraint applied; `ConfigError` over `max_combos` |
| `split_times(times: list[int], test_frac: float \| None, test_start: str \| None) -> int` | Index of the first test bar |
| `rank_steps(steps: list[dict], objective: str, min_trades: int) -> list[dict]` | Eligibility, ranking on training metrics, ties by index |
| `overfit_stats(ranked: list[dict], objective: str) -> dict` | Spearman rank correlation, percentile, warning text |

### 6.4 Kernels and utilities

| Item | Purpose |
|---|---|
| `kernels.kama`, `kernels.supertrend`, `kernels.psar`, `kernels.heikin_ashi`, ... | Recursive per-symbol indicators over `Series` arguments; signatures follow [Spec 05](05_TA_OPERATOR_CATALOG.md) section 7 |
| `CancelFlag` | Thread-safe flag: `cancel()`, `is_cancelled()`. Python's `CancelToken` ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 5.1) holds one and passes it to Rust, which reads it without taking the GIL |
| `defaults() -> dict` | Defaults of every config object, compared with the Python dataclasses by a contract test |
| `version() -> str` | Version of the compiled core; must equal `vector_trading.__version__` |

## 7. Data exchange

| Rule | Detail |
|---|---|
| Frames | Python `polars.DataFrame` and `Series` are passed as Polars objects through `pyo3-polars` (Arrow C data and stream interfaces). No copy of the column buffers; no pandas, no NumPy. Results come back the same way. |
| Panel contract | A panel passed to Rust satisfies [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 1: sorted by `(symbol, datetime)`, `Datetime("ns","UTC")`, `Float64` prices, no nulls in required columns. Rust re-checks cheaply (sortedness, dtypes) and raises `DataError` instead of trusting the caller. |
| Raw weights | A frame with columns `datetime`, `symbol`, `raw_weight` (`Float64`), **in the same row order as the panel**. Rust verifies key equality and raises `AlphaOutputError` on a mismatch. `null`/`NaN` mean `0.0`; infinity is rejected. |
| Result tables | `equity`: `datetime, cash, positions_value, equity, drawdown, gross_exposure, net_exposure`; `trades`: `datetime, symbol, side, qty, price, value, fee, pnl, reason`; `positions`: the positions frame of [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 4. Column names and dtypes are fixed by `schema.rs`. |
| Dicts | Configs, profiles, states and summaries are plain dicts; Rust parses them with `serde`. Unknown keys are errors (never silently ignored) and the message suggests the closest known key. |
| Enums | Strings equal to the enum member names of [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 5 (`"NEXT_OPEN"`, `"LONG_ONLY"`, `"STOP_LOSS"`). Parsing is case-insensitive; output is upper case. |
| Version coupling | The Rust Polars version is pinned in `Cargo.lock`. The Arrow interface decouples it from the Python Polars version, and CI runs the binding tests against the minimum supported and the latest Python Polars ([R-12](24_DECISIONS_AND_OPEN_QUESTIONS.md)). Task `RS-03` records the exact supported range. |

## 8. Errors

Rust has one error type, `VtError { kind, message, details }`. `vt-py` converts it to the Python
class of [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 9, importing `vector_trading.errors` at
module load, and sets `.details` (a dict) on the exception.

| `ErrorKind` | Python class |
|---|---|
| `Config` | `ConfigError` |
| `ProfileValidation` | `ProfileValidationError` (with `.problems`) |
| `Data` | `DataError` |
| `AlphaOutput` | `AlphaOutputError` |
| `Lookahead` | `LookaheadBiasError` |
| `Cancelled` | `CancelledError` |
| `Paper` | `PaperError` |
| `Internal` | `RuntimeError` subclass `InternalError` (a bug; the CLI prints exit code 2) |

A Rust panic is caught at the boundary (`catch_unwind`) and becomes `InternalError` with the panic
message; clippy denies panics in library code, so this is a safety net only.

## 9. Keeping two languages consistent

| Risk | Control |
|---|---|
| Enum values differ between `types.rs` and `core/types.py` | A contract test (`tests/unit/test_core_contract.py`) builds the Python enums from `_core` listings and compares names and values |
| Default values differ | `_core.defaults()` is compared with the Python dataclass defaults by the same test; **Rust is the source of truth** ([D-43](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| Validation rules written twice | Python config classes call `_core.validate_*` in `__post_init__`; the rule text exists once |
| Column names | `schema.rs` is the source; Python `core/schema.py` constants are checked against `_core` |
| Expected values of worked examples | The examples of Specs 08, 09, 10 live as **shared golden files** `tests/golden/` read by both `cargo test` and `pytest` |
| Spec vs code | A behaviour change updates the spec in the same pull request ([Spec 19](19_CODING_RULES.md) section 10) |

## 10. Concurrency, cancellation, progress

| Topic | Rule |
|---|---|
| GIL | Every `_core` call that can take more than a few milliseconds runs with the GIL released (`py.allow_threads`). Python threads can therefore drive several ledgers at once. |
| Parallel sweeps | `optimize --jobs N` uses **threads** in Python, each evaluating an alpha (Polars releases the GIL) and calling `run_split`. Results are collected by step index, so the output equals `jobs = 1` ([D-44](24_DECISIONS_AND_OPEN_QUESTIONS.md)). No process pool is needed. |
| Cancel | Long functions take `cancel: CancelFlag \| None` and check it at least once per 1,000 bars and between combinations. Cancelling returns `CancelledError` within 2 seconds ([Spec 13](13_CLI.md) section 3.6) and leaves no state behind. |
| Progress | `progress: Callable[[ProgressEvent], None] \| None`. Rust calls it with the GIL re-acquired, at most 100 times per run (about every 1% of bars) and once per finished unit of work. It is never called inside the per-bar inner loop. |
| Signals | Only the CLI installs signal handlers ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 5.1). Rust never touches signals. |

## 11. Build, packaging, toolchain

| Item | Rule |
|---|---|
| Toolchain | Rust stable pinned in `rust-toolchain.toml` (minimum supported version recorded in `Cargo.toml` `rust-version`). No nightly features. |
| Crates | `vt-core`: `polars` (minimal feature set: no SQL, no I/O formats), `serde`, `serde_json`, `thiserror`, `chrono`, `chrono-tz`, `indexmap`, `libm`; dev: `proptest`, `criterion`. `vt-py`: `pyo3`, `pyo3-polars`. Network, database, `tokio`, `reqwest`, `rusqlite` are **forbidden** (`deny.toml`). |
| Python wheel | Built by `maturin`. Whether one `abi3` wheel per platform is possible with `pyo3-polars` is decided in `RS-03`; otherwise one wheel per Python version. Supported platforms for the first release: Linux x86_64 and aarch64, macOS arm64 and x86_64, Windows x86_64 ([Q-16](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| Development | `maturin develop` builds the extension into the active virtual environment; `make check` runs the Rust and the Python checks. A change in `crates/` needs a rebuild before `pytest`. |
| Release profile | `lto = "thin"`, `codegen-units = 1`, `panic = "unwind"` (needed by the boundary guard), debug assertions off. |
| Build time | Compiling Rust Polars is slow. CI caches `target/` (`Swatinem/rust-cache`) and the polars feature set stays minimal ([R-13](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| Import cost | `import vector_trading` does not load `_core`; the first call that needs it does. `pbt version` and `pbt --help` never load it ([Spec 13](13_CLI.md) section 9). |
| Without Rust | There is no pure-Python fallback of the simulation core. A missing extension raises `ConfigError` with the install command. ([D-39](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |

## 12. Testing

| Kind | Where | What |
|---|---|---|
| Rust unit tests | next to the code (`#[cfg(test)]`) | Worked examples E1 to E10 ([Spec 08](08_SIMULATED_ACCOUNT_AND_RECONCILER.md)), W1 to W9 ([Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md)), metric hand cases, calendar cases, grid parsing |
| Property tests | `proptest` in `crates/vt-core` | The properties of [Spec 20](20_TESTING_AND_QUALITY.md) section 5 (round trip rounding, account identity, long-only cash never negative, pipeline limits, grid count) |
| Golden tests | `tests/golden/<name>/` read by `cargo test` (through a test-only helper that loads CSV/JSON) and by `pytest` | [Spec 10](10_BACKTEST_ENGINE.md) section 9 scenarios: the same expected files verify both entry points |
| Binding tests | `tests/unit/` in Python | Frame round trip, dict validation errors, exception mapping, GIL release (two threads run ledgers concurrently), `CancelFlag`, progress cadence, `defaults()` and enum contract test |
| Determinism | Rust and Python | Two runs give byte-identical Parquet output; the output does not depend on the number of threads; results equal on Linux, macOS and Windows within `1e-12` relative for metrics that use `libm` (the ledger tables are exactly equal) |
| Invariants I1 to I10 | `tests/integration/test_invariants.py` | Run through the Python API on the real stack |
| Benchmarks | `criterion` in `crates/vt-core/benches` | Ledger throughput; budgets of section 13 |

Coverage: Rust line coverage by `cargo llvm-cov` at least 90% for `vt-core`; the Python gates of
[Spec 20](20_TESTING_AND_QUALITY.md) section 8 stay for the Python packages.

## 13. Performance targets

These replace the Python-only numbers of [Spec 02](02_ARCHITECTURE.md) section 7. They are
estimates until `RS-03` and `ENG-03` measure them; the tests then record the real baseline.

| Operation | Data | Target (4-core laptop) |
|---|---|---|
| Ledger only (`run_backtest`), tier-1 risk features | 8 symbols x 4,320 hourly bars | under 50 ms |
| Ledger only | 100 symbols x 10,000 hourly bars | under 5 s |
| One `pbt backtest` end to end | the sample | under 1.0 s including the alpha, the pre-check and the store |
| Sweep, 50 combinations, `--jobs 4` | the sample | under 10 s (alpha evaluation dominates) |
| `pbt version` | - | under 0.3 s (does not load `_core`) |
| Frame hand-over Python to Rust | 1 million rows | under 5 ms (zero-copy check) |
| Paper step (steps 3 to 9 of [Spec 15](15_PAPER_TRADING.md) section 6, without the alpha) | 8 symbols | under 5 ms |

## 14. Migration from the prototype

The prototype engine in Python is replaced, not ported line by line. Its tests are replaced by the
worked examples. Order of work (see the task board, lane `RS`): workspace and binding skeleton
(`RS-01`, `RS-02`), frame exchange spike (`RS-03`), error mapping (`RS-04`), types and configs
(`RS-05`), then each lane's Rust module behind the same Python names. A Python reference
implementation of the ledger may be kept under `tests/reference/` as an independent **oracle** for
property tests; it is not shipped.

## 15. Acceptance checklist

- [ ] `maturin develop` builds `vector_trading._core`; `python -c "import vector_trading._core as c; print(c.version())"` prints the package version.
- [ ] `cargo fmt --check`, `cargo clippy -- -D warnings`, `cargo test`, `cargo deny check` pass in CI.
- [ ] `vt-core` has no dependency on PyO3, a network crate or a database crate (test).
- [ ] The contract tests of section 9 pass (enums, defaults, columns).
- [ ] A 1-million-row panel is handed to Rust and back without copying the column buffers (test with a buffer-address check or a timing bound).
- [ ] Two Python threads run `run_backtest` at the same time and both finish in about the time of one (GIL released).
- [ ] A Rust panic injected by a test hook surfaces as `InternalError`, not as a crash.
- [ ] `import vector_trading` and `pbt version` do not load `_core`.
- [ ] Backtest output is byte-identical across two runs and independent of the thread count.
- [ ] Every function of section 6 has a Rust test and a Python binding test.

## 16. Tasks

`RS-01` to `RS-08` on the [task board](23_TASK_BOARD.md), and the Rust parts of `FND`, `PRF`, `ACC`,
`RSK`, `ENG`, `OPT`, `DAT`, `LIV` and `TA-10`.
