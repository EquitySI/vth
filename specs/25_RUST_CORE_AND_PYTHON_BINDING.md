# Spec 25: Rust Implementation and Python Alpha Host

| | |
|---|---|
| **Status** | Ready. **Authoritative for the language split.** Where another spec names a Python module, this spec wins; the behaviour (rules, numbers, examples) in the other spec is unchanged. |
| **Milestone** | M0 (workspace, binding, spike, error mapping), then each lane delivers its Rust modules in its own milestone |
| **Owner lane** | RS (new), with FND |
| **Code** | `Cargo.toml`, `crates/`, `vector_trading/` (the Python package: alpha host, services, CLI, server), `rust-toolchain.toml` |
| **Decisions** | [D-46 to D-51](24_DECISIONS_AND_OPEN_QUESTIONS.md) (they replace D-39 to D-41), amended by [D-57](24_DECISIONS_AND_OPEN_QUESTIONS.md) (the application layer stays Python for now), [D-94](24_DECISIONS_AND_OPEN_QUESTIONS.md) (the wheel's Python runtime dependencies) and [D-97](24_DECISIONS_AND_OPEN_QUESTIONS.md) (the Python application layer and the four crates), [D-119](24_DECISIONS_AND_OPEN_QUESTIONS.md) and [D-120](24_DECISIONS_AND_OPEN_QUESTIONS.md) (section 5.3) |
| **Depends on** | [03 Contracts](03_DATA_MODEL_AND_CONTRACTS.md), [02 Architecture](02_ARCHITECTURE.md) |

---

## 1. Decision in one paragraph

**The computation is Rust. Python is the alpha code, the custom functions a user writes and, for
now, the application layer around the core.** The `Series` and `DataFrame` that alphas program against, the `ta` operators, the
simulated account, the ledger, the risk pipeline, the metrics and the OHLCV store are Rust, using
the Polars crate for table work. They are shipped as one Python wheel containing the extension
module `vector_trading._core`, built from `crates/vt-py`. For now the application around them is
Python over `_core` ([D-57](24_DECISIONS_AND_OPEN_QUESTIONS.md)): downloads, backtest
orchestration, optimization, the run store and paper trading are `vector_trading.services`, the alpha
registry is `vector_trading/host/`, the HTTP server is `vector_trading/server/`, and the `vth` command is a
Typer app in `vector_trading/cli/` that calls the services ([Spec 13](13_CLI.md)). A user's alphas
are reached through one narrow seam, the **alpha host** (`vector_trading/host/`): a registered
alpha function `alpha(df, **params) -> Series` and (later) a custom feed or broker. A custom
operator registered with `@register_ta` is kept in `vector_trading/ta/`, and connectors load
through `vector_trading/connectors/` ([Spec 33](33_LIVE_CONNECTORS.md)).

```
   Python                                          Rust (one wheel: vector_trading._core)
 ┌───────────────────────────────────────┐        ┌─────────────────────────────────────────────┐
 │ alphas/*.py                           │        │ vt-py    PyO3 module vector_trading._core   │
 │   @register_alpha                     │        │          (the only PyO3 crate)              │
 │   alpha(df, **params) -> Series       │        │ vt-io    OHLCV store: Parquet datasets per  │
 │ custom operators (@register_ta)       │        │          bar size, panels, resample, as-of  │
 │ vector_trading/host/   alpha registry │◄──────►│ vt-frame Series, DataFrame, ta, kernels,    │
 │ vector_trading/services/ data, runs,  │ _core  │          causality guard                    │
 │   backtest, optimize, paper, store    │        │ vt-core  rules, panel, simulation, risk,    │
 │ vector_trading/cli/    vth (Typer)    │        │          metrics, schedule                  │
 │ vector_trading/server/ FastAPI        │        └─────────────────────────────────────────────┘
 └───────────────────────────────────────┘
```

**Why not `pyo3-polars`?** `pyo3-polars` exists to pass **Python Polars** objects (the official
`polars` wheels) to Rust. It was needed when alphas ran on Python Polars. Here `Series` and
`DataFrame` are Rust types exposed to Python directly, so an alpha does not need the Python `polars`
package. The application layer still uses that package, and `pyproject.toml` lists it: a dataset
file is read in Rust (`_core.load_dataset`, section 5.3); the data services use Python Polars for
their other table work, and read a dataset with it only when it has a column type this build does
not hold (`services/data_read.py`, `data_load.py`). No crate depends on `pyo3-polars`, and the workspace has no cargo
feature ([D-97](24_DECISIONS_AND_OPEN_QUESTIONS.md)): the optional interop feature of
[D-47](24_DECISIONS_AND_OPEN_QUESTIONS.md) is not built. `DataFrame.to_polars()` and
`Series.to_polars()` exist and raise `ConfigError` in every build (section 8).

## 2. Why this split

| Reason | Detail |
|---|---|
| One implementation, everywhere | Series semantics, indicators, the ledger and the OHLCV store are written once, in a typed, compiled language. There is no Python re-implementation to keep in sync ([D-43](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| Speed where it counts | The ledger and the indicators run at native speed; a sweep is limited by the Python bytecode of the alpha, not by the engine. |
| Parity by construction | Backtest and paper trading call the same `Simulator::step` ([D-42](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| Easy install | One wheel, and `abi3` so one wheel serves Python 3.11 and later on a platform ([D-51](24_DECISIONS_AND_OPEN_QUESTIONS.md)). D-51 also asks for no Python runtime dependency; today `pyproject.toml` lists several for the application layer. |
| Testable without Python | The aim ([D-49](24_DECISIONS_AND_OPEN_QUESTIONS.md)) is all logic behind the `AlphaProvider` trait, so that `cargo test` runs the whole system with Rust-written test alphas. Today the trait does not exist: `cargo test` covers the Rust crates, and the application layer is tested from Python ([D-57](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| Authors stay in Python | The one thing users write keeps Python, with the same `Series` API and guard rails ([Spec 04](04_SERIES_AND_DATAFRAME_API.md)). |

Costs, accepted: a Rust toolchain for developers; a native wheel per platform; every Series
operation an alpha performs crosses the FFI boundary (microseconds per call, on whole columns, so
negligible; see the budget in section 14); the Python alpha code itself holds the GIL, which limits
how far a parallel sweep scales ([R-18](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

## 3. Who owns what

| Area | Language | Where |
|---|---|---|
| Alpha code, playbook alphas | **Python** | `alphas/*.py` (user and repository files) |
| Custom operators (`@register_ta`) written by a user | **Python** | the strategy file; they compose the Rust `Series` API (no loops over rows, [Spec 04](04_SERIES_AND_DATAFRAME_API.md) section 8) |
| Custom feed / custom broker (M6) | **Python** (optional) | user module registered through the host seam |
| The `vth` command, package `__init__`, type stubs | Python (Typer for the command, plus `.pyi` files) | `vector_trading/cli/`, `vector_trading/__init__.py`, `vector_trading/_core.pyi` |
| `Series`, `DataFrame`, `Rolling`, `Ewm`, causality guard | Rust | `vt-frame` |
| `ta` operators and recursive kernels | Rust | `vt-frame` |
| Registry, discovery, import check, `register_alpha` / `register_ta` | Python ([D-57](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | `vector_trading/host/`, `vector_trading/ta/` |
| Market profile rules, calendar, symbol rules, panel normalize/validate | Rust | `vt-core` |
| Weight pipeline, reconciler, `SimAccount`, risk, fills, ledger, metrics | Rust | `vt-core` |
| Grid, constraint, split, ranking, overfit | Python ([D-57](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | `vector_trading/services/optimize.py` |
| The OHLCV store: one time-major Parquet dataset per bar size, panels, resample, as-of alignment | Rust ([D-66](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | `vt-io` |
| Downloads, the sample panel generator, dataset catalog, YAML, the run store (SQLite), paper state | Python ([D-57](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-58](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | `vector_trading/services/` |
| Backtest, compare, check (prefix test, lookback), optimize runner, signal, paper loop, books, strategies; `combine_alphas` | Python over `_core` ([D-57](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | `vector_trading/services/`; `vector_trading/host/combine.py` |
| CLI commands, text and JSON rendering, NDJSON, progress bar, signals | Python (Typer) | `vector_trading/cli/` ([Spec 13](13_CLI.md)) |
| Web UI | TypeScript | `web/` (runs `vth` commands through the gateway, [Spec 28](28_CLI_CORE_AND_CLIENTS.md)) |

**Rule of thumb.** If a user writes it, it is Python. The computation is Rust; the application
layer around it stays Python until D-57 moves it.

## 4. Repository layout

```
vth/
├── Cargo.toml                    # workspace: vt-core, vt-frame, vt-io, vt-py
├── rust-toolchain.toml           # pinned stable toolchain
├── crates/
│   ├── vt-core/                  # pure: types, schema, error, profile, rules, panel, account, positions,
│   │   └── src/                  #   reconciler, sim_account, risk/, sim/, metrics, progress, schedule
│   ├── vt-frame/                 # pure: Series, DataFrame, Rolling, causality, ta/, kernels/, indicators/
│   ├── vt-io/                    # impure: the OHLCV store (Parquet datasets per bar size, panels, selection)
│   └── vt-py/                    # cdylib, the only PyO3 crate: module vector_trading._core
├── vector_trading/               # the Python package: __init__.py, errors, _core.pyi stubs, host/ (alpha
│                                 #   registry), ta/ (custom operators), services/, cli/ (vth), server/, connectors/
├── alphas/                       # user and example alpha files (Python, one alpha per file)
├── profiles/                     # user-defined market profile YAML files
├── experiments/                  # optimization config YAML files
├── data/                         # Parquet panels (only the sample is committed)
├── docs/  specs/  skills/  web/  apps/
└── tests/
    ├── python/                   # binding, Series, bot, chat and connector tests (section 13)
    ├── cli/                      # commands through the Typer app (Spec 13 section 8)
    ├── api/  services/           # the server's routes; services without the server
    └── golden/                   # stored expected outputs: backtest_*, connector_valuation, ta
```

`pyproject.toml` uses `maturin` (mixed layout, `abi3`) and defines two console scripts: `vth`,
and the alias `pbt` until 0.3.0 ([Spec 36](36_PRODUCT_NAMES.md) section 3), which runs <!-- legacy name until 0.3.0 -->
`legacy_main`. The block below shows the scripts and leaves out other keys, the runtime
dependencies among them.

```toml
[build-system]
requires = ["maturin>=1.7,<2"]
build-backend = "maturin"

[project]
name = "vector-trading"
requires-python = ">=3.11"

[project.scripts]
vth = "vector_trading.cli.main:main"
pbt = "vector_trading.cli.main:legacy_main"  # legacy name until 0.3.0

[tool.maturin]
manifest-path = "crates/vt-py/Cargo.toml"
module-name = "vector_trading._core"
python-packages = ["vector_trading"]
features = ["pyo3/abi3-py311"]
```

## 5. Rules for the Rust crates

### 5.1 Purity of each crate ([D-48](24_DECISIONS_AND_OPEN_QUESTIONS.md))

| Crate | May do | Must not |
|---|---|---|
| `vt-core`, `vt-frame` | Computation on in-memory data | Disk, network, database, process, environment, clock, PyO3, threads other than Rayon-free pure code |
| `vt-io` | Disk, network, SQLite, YAML, environment-independent configuration | Depend on PyO3; place an order or call any exchange endpoint that is not public market data |
| `vt-py` | Everything PyO3: the Python classes, the configuration objects, the error classes, the guard contexts | Contain business logic, or any `unsafe` without a `// SAFETY:` comment reviewed by the RS lead |
| Python (`vector_trading/`) | The application layer of D-57: call `_core`, read the environment and settings; write stdout from `vector_trading/cli/` (also today: `services/bots/guard.py` writes the envelope of a bot command it refuses); install the command's signal handlers in `vector_trading/cli/main.py` (also today: the scheduler loop in `cli/commands/schedule_runs.py` installs its own stop handlers) | Re-implement a rule that `_core` holds |

Crate dependencies point one way: `vt-core` and `vt-frame` (independent of each other except that
`vt-frame` may use `vt-core::types`/`error`) <- `vt-io` <- `vt-py`. Cargo refuses a dependency cycle,
and `crates/vt-core/tests/purity.rs` and `crates/vt-frame/tests/purity.rs` keep disk, network,
process, environment, clock, printing and PyO3 code out of the two pure crates, and their manifests
free of `vt-io` and `vt-py`. `cargo deny check bans licenses sources` (`deny.toml`) runs in
`make check`.

### 5.2 General rules

| Rule | Reason |
|---|---|
| `#![forbid(unsafe_code)]` in every crate except `vt-py`. **[CI]** | Memory safety is the point |
| `clippy` with `-D warnings`; `unwrap`, `expect`, `panic!`, `todo!` and panicking indexing are denied outside tests. **[CI]** | A panic must never cross the FFI boundary |
| User-caused failures return `VtError` with a three-part message (what, which value, how to fix). | The CLI prints them |
| Transcendental functions (`exp`, `ln`, `pow`, `sin`, `cos`) come from `libm`, not `std`. | Identical results on every platform |
| Output order never depends on hash order: `BTreeMap`, `IndexMap` with sorted insertion, or sorted `Vec`; symbols in sorted order. | Determinism |
| Floating-point operations have a fixed order; no fast-math; parallelism only across **independent items** (sweep combinations), never inside a reduction that produces one number. | Thread-count invariance |
| The ledger loop does not call Polars per bar; it works on flat arrays extracted once. | A Polars call costs far more than an array read |
| Money, prices, quantities, weights are `f64` ([D-12](24_DECISIONS_AND_OPEN_QUESTIONS.md)); times are `i64` nanoseconds UTC; units in names (`slippage_bps`, `stop_loss_pct`). Rounding of quantities only in `reconciler::round_toward_zero`, of numbers for display in the CLI's renderer (`vector_trading/cli/render.py`); today the progress bar (`cli/runner.py`) and some log and error messages format numbers themselves. | One place each |
| The Rust crates never read environment variables. In Python the settings and the CLI read them and pass explicit arguments; today the server, `connectors/registry.py` and `connectors/fake.py`, `services/bots/authority.py`, `guard.py` and `schedule_runner.py`, the chat drivers and `services/chat/modelcache.py` read them too. | No hidden inputs |
| The Rust crates never print (`print_stdout` and `print_stderr` are denied). In Python the CLI runner prints a command's result; [Spec 13](13_CLI.md) section 7 names the other writers of stdout. **[CI]** | stdout belongs to the result |
| No crate of the workspace depends on a network crate directly (Polars brings `reqwest` into the build): downloads ([D-58](24_DECISIONS_AND_OPEN_QUESTIONS.md)) and venue connections ([Spec 34](34_SANDBOX_LIVE_SPLIT.md)) are Python. No Rust crate holds an order or account endpoint path; no test checks that today. | [D-34](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-26](24_DECISIONS_AND_OPEN_QUESTIONS.md) |
| `cargo fmt`; every module starts with `//!`; public items have doc comments with units. **[CI]** | |

### 5.3 Dataset reads, the data cache and write locks (issue #583)

> Built ([D-119](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-120](24_DECISIONS_AND_OPEN_QUESTIONS.md);
> `crates/vt-io/src/read.rs`, `cache.rs`, `lock.rs`, `vector_trading/services/data_cache.py`).
> The behaviour is [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) sections 11 and 12.

| Crate | Holds |
|---|---|
| `vt-frame` | `DataFrame::estimated_bytes()`, the panel's size in memory with a shared buffer counted once, and `DataFrame::restrict_symbols()`; pure, as 5.1 asks |
| `vt-io` | the dataset reader: a Parquet or CSV dataset file into a panel, with the symbol and time filters pushed into the scan; the data cache, one per process, holding panels up to a budget, least recently used first by a counter (no clock), one load per key; `FileLock` over `std::fs::File::lock` for the writers of the store and of datasets |
| `vt-py` | `_core.load_dataset(...)`, the cache's status, budget, clear and forget calls, and `_core.FileLock`; each releases the GIL while it reads or waits |
| Python | `services/data_cache.py` calls them (`services/data.py` keeps the name `_PANELS` for the cache); `services/data_settings.py` reads the settings (`data/settings.json`, the environment) and passes them as arguments, since the crates read no environment (5.2) |

DuckDB, the engine of the SQL box (Spec 27 section 13), is a Python package of the application layer,
listed in `pyproject.toml` like the others of [D-94](24_DECISIONS_AND_OPEN_QUESTIONS.md). No crate of
the workspace depends on it: it would add a C++ build to the workspace
([R-13](24_DECISIONS_AND_OPEN_QUESTIONS.md)) and a second engine beside Polars.

## 6. The Python-visible API (`vector_trading._core`)

Users import only the names of [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 8 from
`vector_trading`. When it is imported, the package takes the Rust names from `_core` and the
registry names from `vector_trading/host/` and `vector_trading/ta/`. `_core` itself is private.

| Python name | Rust implementation | Notes |
|---|---|---|
| `Series`, `DataFrame` (and the internal `Rolling`, `Ewm`) | `vt-frame` types wrapped as `#[pyclass]` in `vt-py` | Operators, methods, guards of [Spec 04](04_SERIES_AND_DATAFRAME_API.md); every heavy method runs with the GIL released |
| `ta` | the `vt-frame::ta` operators exposed as a module of functions | `ta.ts_ema(...)`, `ta.cs_rank(...)`; metadata via `ta.list_operators()` |
| `register_alpha`, `register_ta` | Python decorators: `register_alpha` in `vector_trading/host/` keeps each alpha in the host's registry, `register_ta` in `vector_trading/ta/` keeps each custom operator there ([D-57](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | Section 7 |
| `get_alpha`, `list_alphas`, `discover_alphas`, `load_file`, `evaluate` | `vector_trading/host/` (Python, [D-57](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | `AlphaSpec` is a Python dataclass |
| `target_context` | `vt-frame` causality guard | A context manager |
| `load_data`, `get_profile`, `list_profiles`, `load_profile_file` | `vector_trading/api.py` over the services: `vt-io` reads the dataset, `vt-core` validates the panel and the profile | Return `DataFrame` / `MarketProfile` |
| `MarketProfile`, `RiskConfig`, `BacktestConfig` | `vt-core` structs exposed as classes with `to_dict` / `from_dict` | Validation and defaults live only in Rust |
| `simulate`, `BacktestResult` | `vt-core` simulation through `vt-py` | Runs the ledger on target weights; backtest, compare and optimize in `vector_trading.services` call it, and `check` runs the alpha without it ([D-57](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| `SnapshotStore`, `RunRecord`, `StepRecord`, `Page` | `vector_trading/api.py` over `vector_trading/services/snapshot_api.py` (Python, [D-57](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | The run store is Python (`vector_trading/services/store.py`); [Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md) section 5.4 |
| `errors` | exception classes created in Rust (`create_exception!`) | [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 9 tree |
| `__version__` | compiled in | Equals the wheel version |
| Console scripts (not in the public list) | `vector_trading.cli.main:main` (`vth`) and `vector_trading.cli.main:legacy_main` (the alias until 0.3.0, [Spec 36](36_PRODUCT_NAMES.md)) | A Typer app ([Spec 13](13_CLI.md)), section 4 |

Type stubs: `_core.pyi` describes the extension for IDEs and `mypy`; there is no
`vector_trading/__init__.pyi`. The `test` job of CI checks the stubs against the built extension
with `make check-stubs` (`mypy.stubtest`, allowlist `tests/stubtest_allowlist.txt`), so that they
cannot drift (task `RS-09`).

The contract between the core and the user's Python is the alpha host of section 7, not a list of
functions.

## 7. The alpha host (the Python seam)

While the application layer is Python ([D-57](24_DECISIONS_AND_OPEN_QUESTIONS.md)), the alpha host
is `vector_trading/host/`: `registry.py` registers, discovers and import-checks alphas, and
`evaluate.py` runs one with the guard and checks its output. The traits below do not exist yet; they
are the seam a Rust orchestration layer calls when D-57 moves it, and only `vt-py` implements them
with Python. The table below is the plan for that seam, not a description of today's host. Today
registration, discovery and the import check are Python, with no part in `vt-py` (`registry.py` keeps
the alphas in a Python dictionary, checks imports with the `ast` module and runs the file with
`exec`). `register_alpha` takes the arguments of [Spec 11](11_ALPHA_REGISTRY_AND_PLAYBOOK.md)
section 2, `lookback` and `tags` among them. `evaluate` checks the parameters and that the result is
a numeric or boolean `Series` with the rows of `df` (same length, same parent), and it turns an
exception raised by alpha code into `AlphaError` with the traceback in `details["traceback"]`, as
the "Python errors" row below says. Custom operators are kept in `vector_trading/ta/`.

```rust
pub trait AlphaProvider: Send + Sync {
    fn spec(&self) -> &AlphaSpec;                       // name, params, lookback, tags, source file, source sha
    fn evaluate(&self, df: &DataFrame, params: &Params) -> Result<Series, VtError>;
}
pub trait AlphaCatalog: Send + Sync {                   // implemented by the Python host and by test fakes
    fn discover(&self, dir: &Path, unsafe_imports: bool) -> DiscoveryResult;
    fn load_file(&self, file: &Path, unsafe_imports: bool) -> Result<Vec<Arc<dyn AlphaProvider>>, VtError>;
    fn lint(&self, file: &Path) -> Vec<ImportProblem>;  // no import, no GIL
}
```

| Topic | Rule |
|---|---|
| Registration | `@register_alpha("name", description=..., lookback=..., tags=...)` inspects the function signature in Python (names, annotations, defaults) and stores a `PyAlpha` in the Rust registry. Rules of [Spec 11](11_ALPHA_REGISTRY_AND_PLAYBOOK.md) section 2 are enforced in Rust. The decorator returns the original function. |
| Discovery and import | `vt-py` imports strategy files with `importlib` under the GIL. The import check ([Spec 11](11_ALPHA_REGISTRY_AND_PLAYBOOK.md) section 4) parses the file in Rust (a Python parser crate, chosen in `RS-03`; fallback: the `ast` module through PyO3) **before** importing it. |
| Evaluation | `evaluate` clones the `DataFrame` handle (columns are `Arc`-shared, nothing is copied), sets the `in_alpha_eval` guard for the thread, takes the GIL, calls the Python function with the handle and the parameters, and validates the returned `Series` (same parent, same length, numeric or boolean, no infinity) per [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 3. |
| Parent identity | Every `DataFrame` copy has a unique id; a `Series` carries it; combining Series of two ids is `AlphaError("Series come from different DataFrames")`. |
| GIL | Python bytecode runs under the GIL; every `Series` method does its work **after releasing the GIL**, so several alphas evaluated on several threads overlap in the Rust parts. |
| Python errors | An exception raised by alpha code becomes `AlphaError("alpha 'x' raised ValueError: ...")` with the Python traceback in `details["traceback"]`; library errors (`LookaheadBiasError`, `BannedMethodError`, ...) pass through unchanged. |
| Custom operators | `@register_ta("ts_iqr")` registers a Python function `fn(series, **params) -> Series` in the operator registry so that `ta.ts_iqr(...)` works in other strategies. It may only use the `Series` API; loops over rows are blocked by the guard. Name and collision rules of [Spec 05](05_TA_OPERATOR_CATALOG.md) section 8. |
| Custom feed / broker (M6) | Python classes implementing the `BarFeed` / `Broker` protocols of [Spec 15](15_PAPER_TRADING.md) are adapted to the Rust traits by `vt-py`; they are the only other Python code the core ever calls. |
| Connectors | Venue adapters are Python classes implementing the `Connector` protocol of [Spec 33](33_LIVE_CONNECTORS.md) (`vector_trading/connectors/`); the sandbox halves ship in core under `connectors/venues/` and the live halves in an external package ([Spec 34](34_SANDBOX_LIVE_SPLIT.md)). They are reached only through the connector service, own no risk rule, and order limits stay in the Rust `Simulator`. |
| Execution | `vector_trading/services/execution/` schedules a parent order and submits child orders through the connector service ([Spec 35](35_EXECUTION_MODEL.md)); it holds no market, risk or accounting rule, and every child passes the service guard. |
| Test fakes | With the traits, Rust tests use closures as alphas (`FnAlpha`), so no Python is needed to test the orchestration. Until then the Python tests use small alpha files. |

## 8. `Series` and `DataFrame` in Rust

The behaviour is exactly [Spec 04](04_SERIES_AND_DATAFRAME_API.md); this section fixes how it is
built.

| Topic | Rule |
|---|---|
| Storage | A `DataFrame` owns a Polars-crate `DataFrame` sorted by `(symbol, datetime)` plus two **indexes computed once**: symbol segment offsets, and datetime groups. A `Series` owns an `Arc` Polars `Series` and the parent id. |
| Time-axis operations | Run per symbol segment on the slices of the column (Polars chunked-array operations or the kernels in `kernels/`), writing one aligned output. No `over()` and no lazy engine are needed. |
| Cross-sectional operations | Run per datetime group through the group index. |
| Missing values | One kind: null. NaN and infinity produced by an operation become null in one place (`Series::finish`). |
| Eager | Every operation returns a new `Series`; nothing is lazy, so `head()` of any intermediate works. |
| Guard | `forward_allowed` and `in_alpha_eval` are thread-local flags set by `target_context()` and by the alpha host, so two threads evaluating alphas never see each other's state ([Spec 04](04_SERIES_AND_DATAFRAME_API.md) section 9). |
| Python operators | `__add__`, `__radd__`, `__gt__`, `__and__`, `__invert__`, ... implemented on the `#[pyclass]`; `__array__` and `__iter__` raise `BannedMethodError`. |
| Polars feature set | Only what the operators need (rolling windows, rank, ewm, cumulative, moments, parquet and csv for `vt-io`). A feature is added only with a decision note on compile time ([R-13](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| Optional interop | Not built: there is no cargo feature and no `interop` extra ([D-97](24_DECISIONS_AND_OPEN_QUESTIONS.md)). `DataFrame.to_polars()` and `Series.to_polars()` raise `ConfigError` in every build; `from_polars` does not exist. |

## 9. Errors

One Rust error type, `VtError { kind, message, details }`, in `vt-core`. `vt-py` converts it to the
exception classes of [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 9 (created in Rust and
re-exported as `vector_trading.errors`), with `.details` (a dict) and, for profile errors,
`.problems`. The CLI maps the exception classes to exit codes and JSON error codes (`ERROR_CODES`
in `vector_trading/cli/runner.py`, [Spec 13](13_CLI.md) section 3.4).

| `ErrorKind` | Exception | CLI `error.code` |
|---|---|---|
| `Config` | `ConfigError` | `CONFIG_ERROR` |
| `ProfileValidation` | `ProfileValidationError` | `PROFILE_INVALID` |
| `Data` | `DataError` | `DATA_ERROR` |
| `AlphaNotFound`, `AlphaDuplicate`, `AlphaImport`, `AlphaOutput`, `BannedMethod`, `Alpha` | `AlphaNotFoundError`, `DuplicateAlphaError`, `AlphaImportError`, `AlphaOutputError`, `BannedMethodError`, `AlphaError` | `ALPHA_NOT_FOUND`, `ALPHA_DUPLICATE`, `ALPHA_IMPORT`, `ALPHA_OUTPUT`, `BANNED_METHOD`, `ALPHA_ERROR` |
| `Lookahead` | `LookaheadBiasError` | `LOOKAHEAD` |
| `Store` | `StoreError` | `STORE_ERROR` |
| `Cancelled` | `CancelledError` | `CANCELLED` |
| `Paper` | `PaperError` | `PAPER_ERROR` |
| `Internal` | `InternalError` (outside the tree) | `INTERNAL` |

A Rust panic is caught at the `vt-py` boundary: PyO3 turns it into `PanicException`, which derives
from `BaseException`, not `Exception`. In library use it reaches the caller as that class, not as
`InternalError`; the process does not crash. The CLI runner catches that exact class (the module
exposes it as the hidden `_core._PanicException`) next to `Exception`, so a panic ends the command
as `INTERNAL` with exit code 2: the error envelope with `--json` and from the gateway, the `error`
event with `--ndjson`, `Error [INTERNAL]: <message>` on stderr otherwise. As for any other internal
error, the message is the exception text (here the panic message) and `details` holds only `type`,
plus `traceback` when `VT_DEBUG` is set. `SystemExit`, `GeneratorExit`, `KeyboardInterrupt` and
Typer's exits behave as before. The hidden `_core._test_panic()`, outside `__all__` and the stubs,
panics on purpose for the tests (`tests/cli/test_failure_paths.py`). Clippy denies panics in library
code, so none is expected.

## 10. Concurrency, signals, cancellation, progress

| Topic | Rule |
|---|---|
| Threads | Sweeps run in `vector_trading/services/optimize.py`. With `jobs > 1` (capped at `settings.max_jobs`) independent combinations run on a pool of threads (`vt-sweep`), each evaluating its alpha (GIL held for the Python code, released inside every `Series` method) and running the ledger without the GIL; results are collected by step index, so that output equals one worker ([D-44](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| Cancel | `CancelToken` is an `Arc<AtomicBool>` from `vt-core`; long functions check it at least once per 1,000 bars, between combinations and between pages of a download. Cancelling completes within 2 seconds and leaves no partial output ([Spec 13](13_CLI.md) section 3.6). The Python `CancelToken` (library use from a notebook) wraps the same type. |
| Signals | `vector_trading/cli/main.py` installs `SIGINT` and `SIGTERM` handlers that cancel the running command's token; the second `Ctrl-C` exits at once ([Spec 13](13_CLI.md) section 3.6). Library functions install no signal handlers; the chat drivers send signals to the processes they start. |
| Progress | Callbacks `progress(stage, percent, label)` ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 5.1); the CLI runner turns them into the stderr bar (terminal only) or NDJSON events ([Spec 13](13_CLI.md) section 3.5). The runner sends every call it gets: it has no rate limit. Never called in the per-bar inner loop. |

## 11. Determinism

The rules of [Spec 19](19_CODING_RULES.md) section 8 apply, plus the Rust rules of section 5.2. In
addition: the result of any run is independent of the number of threads; the ledger tables are
byte-identical on every platform (`libm`); metrics that use `ln`/`pow` agree across platforms
within `1e-12` relative; the Python alpha is the only source of nondeterminism and is checked by
the prefix test. The invariants suite runs every playbook alpha twice in fresh processes, and once
with `POLARS_MAX_THREADS=1`, and compares the Parquet files and `result.json` byte for byte (I7,
`tests/python/test_invariants.py`, section 13). The fields of `vth backtest --json` that measure wall
time (`run_id`, `duration_ms`, `diagnostics.alpha_ms`) are not part of that comparison.

## 12. Build, packaging, toolchain

| Item | Rule |
|---|---|
| Toolchain | Rust stable pinned in `rust-toolchain.toml` (`rust-version` in `Cargo.toml`). No nightly features. |
| Crates | `polars` (minimal features), `serde`, `serde_json`, `thiserror`, `chrono`, `chrono-tz`, `libm`, `pyo3` (abi3) in `vt-py` only; dev: `proptest`, `tempfile`. A new crate is added to the workspace dependencies with its reason. No crate of the workspace depends on `tokio` directly (Polars brings it into the build). |
| Wheel | `maturin`, `abi3-py311`: one wheel per platform and architecture serves every Python 3.11+. Platforms for the first release: Linux x86_64 and aarch64, macOS arm64 and x86_64, Windows x86_64 ([Q-16](24_DECISIONS_AND_OPEN_QUESTIONS.md)). [D-51](24_DECISIONS_AND_OPEN_QUESTIONS.md) asks for no Python runtime dependency; today `pyproject.toml` lists several for the application layer. |
| Development | `maturin develop` builds the extension into the active environment; `cargo test` needs no Python for everything except `vt-py`. `make check` runs both. |
| Release profile | `lto = "thin"`, `codegen-units = 1`, `panic = "unwind"` (the boundary guard needs it). |
| Embedded data | Nothing is embedded with `include_str!`: the built-in profiles are YAML files in `vector_trading/profiles/`, and the run store's schema is the SQL files of `vector_trading/services/migrations/`. |
| Build time | Compiling the Polars crate is slow. CI caches `target/` (`Swatinem/rust-cache`) and the feature set stays minimal ([R-13](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| Start-up | `vth` starts the Python interpreter. `import vector_trading` loads only the version: every public name is imported on first use. `main()` finds the command word after the root options (`--json`, `--ndjson`, `--home`, `--quiet`) and imports only the command modules that the generated `vector_trading/cli/command_index.py` names for it; `vth --help` renders the root help from that index. Under `VT_BOT_ID` it registers every command and loads the bot guard (`services/bots/guard.py`). The gateway, the worker and dispatch build the whole tree (`root_command()`). Polars, httpx, yaml and the services load when a command uses them. `vth version` and `vth --help` never import the alphas or load Polars data; target in section 14. |
| Without Rust | There is no pure-Python fallback. A source install without a toolchain fails at build time with the `rustup` hint. |

## 13. Testing

| Kind | Where | What |
|---|---|---|
| Rust unit tests | next to the code (`#[cfg(test)]`) | Worked examples E1 to E10 ([Spec 08](08_SIMULATED_ACCOUNT_AND_RECONCILER.md)), W1 to W9 ([Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md)), `Series` semantics ([Spec 04](04_SERIES_AND_DATAFRAME_API.md) section 11, two-symbol isolation), indicators against reference values, metrics, calendar, store |
| Property tests | `proptest` | The properties of [Spec 20](20_TESTING_AND_QUALITY.md) section 5, plus the prefix property of every operator and every kernel against a slow reference |
| Golden tests | `tests/golden/` | The backtest scenarios `backtest_basic`, `backtest_shorts` and `backtest_stops` ([Spec 10](10_BACKTEST_ENGINE.md) section 9), read by `crates/vt-core/tests/golden.rs` and `tests/python/test_golden_parity.py`; the indicator reference values in `ta/`; the connector valuation day in `connector_valuation/`. Stored snapshots of the CLI's text and JSON output are not written yet |
| CLI tests | `tests/cli/` | The command groups, all but `update` (tested in `tests/services/test_updater.py`), through the Typer app in process on a temporary home: text output, `--json` envelopes, the error codes and exit codes (`SCHEDULE_LIMIT` is checked in `tests/python/test_bots_authority.py` instead), NDJSON events, the cancel path ([Spec 13](13_CLI.md) section 8). Not every command is run, and no test runs each `--json` command |
| Alpha host and Python tests | `tests/python/` | `Series` and `DataFrame` from Python (two-thread isolation of the guard), GIL release and the rules of `register_ta`. Some playbook alphas are evaluated in `tests/api/`, and `tests/cli/` runs `check` on `sample_momentum`. Not set up: a test that runs every playbook alpha through `check`. The stubs are checked by `make check-stubs` (section 6). End-to-end runs of the command in a subprocess are in `tests/cli/`, as `python -m vector_trading.cli.main`; a test of the installed console script, and one where SIGTERM gives exit code 4, are not written yet |
| Determinism | Rust and Python | Byte-identical outputs, thread-count invariance, platform agreement |
| Invariants I1 to I8 and I10 | `tests/python/test_invariants.py` | [Spec 20](20_TESTING_AND_QUALITY.md) section 4 on the real stack with the playbook alphas and every `ta` operator, read from their registries; the exported names against `tests/python/public_api.txt`. I9 still needs the JSON Schema files, which do not exist ([Spec 13](13_CLI.md) section 5) |
| Benchmarks | not written yet | Budgets of section 14 |

Coverage: `cargo llvm-cov` must report at least 90% for `vt-core` and `vt-frame` and 85% for
`vt-io`; the `rust` job of CI runs `make coverage-rust`, which fails below them. Python line
coverage has a gate: the `test` job of CI runs
`.github/workflows/check_coverage.py`, which asks for at least 85% of the whole package and a
minimum for each package it names (75% for `cli`).

## 14. Performance targets

Estimates until `RS-03` and `ENG-03` measure them; the tests then record the real baseline.

| Operation | Data | Target (4-core laptop) |
|---|---|---|
| Ledger only | 8 symbols x 4,320 hourly bars | under 50 ms |
| Ledger only | 100 symbols x 10,000 hourly bars | under 5 s |
| One `Series` method call from Python (FFI overhead, excluding the work) | any | under 20 microseconds |
| Evaluation of a typical alpha (about 30 operations) | the sample | under 100 ms |
| One `vth backtest` end to end | the sample | under 1.0 s including pre-check and store |
| Sweep of 50 combinations, `--jobs 4` | the sample | under 10 s |
| `vth version` | - | under 0.2 s |
| Paper step without the alpha | 8 symbols | under 5 ms |

## 15. Migration from the prototype

The prototype is Python and is replaced, not ported line by line; its tests are replaced by the
worked examples. Order (task board, lane `RS`): workspace and binding skeleton (`RS-01`, `RS-02`),
the spike (`RS-03`), errors and types (`RS-04`, `RS-05`), cancel and signals (`RS-06`), then each lane
delivers its Rust modules. The Python prototype of the ledger may be kept under `tests/reference/`
as an independent oracle for property tests; it is not shipped.

## 16. Acceptance checklist

- [ ] `maturin develop` builds `vector_trading._core`; `vth version` prints the version without importing any user alpha.
- [ ] `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`, `cargo test`, `cargo deny check` pass in CI.
- [ ] The crate purity rules of section 5.1 are enforced by tests (a forbidden dependency or a `std::fs` call in `vt-core` fails the build).
- [ ] The wheel's Python runtime dependencies are exactly the packages under `dependencies` in `pyproject.toml` ([D-94](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-97](24_DECISIONS_AND_OPEN_QUESTIONS.md)); `pip install` of the wheel in a clean environment runs `vth backtest -a sample_momentum`.
- [ ] A playbook alpha written in Python runs through `backtest`, `check` and `optimize --jobs 4` with identical results for `jobs=1` and `jobs=4`.
- [ ] A Rust fake alpha runs the same flows without Python in `cargo test`.
- [ ] A custom operator registered with `@register_ta` works in another strategy; a Python alpha that loops over rows or calls `to_list()` is stopped with `BannedMethodError`.
- [ ] The stubs pass `mypy.stubtest`; a strategy file type-checks against them.
- [x] A Rust panic injected by a test hook surfaces as PyO3's `PanicException` (library), which is not a crash, or as `INTERNAL` with exit code 2 (CLI and gateway).
- [ ] Backtest output is byte-identical across runs and independent of the thread count.

## 17. Tasks

`RS-01` to `RS-09` on the [task board](23_TASK_BOARD.md), and the Rust parts of every other lane.
