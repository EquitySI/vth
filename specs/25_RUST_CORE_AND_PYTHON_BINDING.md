# Spec 25: Rust Implementation and Python Alpha Host

| | |
|---|---|
| **Status** | Ready. **Authoritative for the language split.** Where another spec names a Python module, this spec wins; the behaviour (rules, numbers, examples) in the other spec is unchanged. |
| **Milestone** | M0 (workspace, binding, spike, error mapping), then each lane delivers its Rust modules in its own milestone |
| **Owner lane** | RS (new), with FND |
| **Code** | `Cargo.toml`, `crates/`, `vector_trading/` (the thin Python package), `rust-toolchain.toml`, `deny.toml` |
| **Decisions** | [D-46 to D-51](24_DECISIONS_AND_OPEN_QUESTIONS.md) (they replace D-39 to D-41) |
| **Depends on** | [03 Contracts](03_DATA_MODEL_AND_CONTRACTS.md), [02 Architecture](02_ARCHITECTURE.md) |

---

## 1. Decision in one paragraph

**Everything is implemented in Rust. Python is only the alpha code and the custom functions a user
writes.** The `Series` and `DataFrame` that alphas program against, the `ta` operators, the
backtest and simulation, the data loader, the Binance client, the SQLite store, the optimizer,
paper trading and the whole `pbt` CLI are Rust, using the Polars crate for table work. They are
shipped as one Python wheel containing the extension module `vector_trading._core`. A user's
Python code is called by Rust through one narrow seam, the **alpha host**: a registered alpha
function `alpha(df, **params) -> Series`, a custom operator registered with `@register_ta`, and
(later) a custom feed or broker. The `pbt` command is a one-line Python launcher that hands `argv`
to Rust (`vector_trading._core.cli_main`).

```
   Python (user code only)                                 Rust (everything else, one wheel)
 ┌─────────────────────────────────┐        ┌────────────────────────────────────────────────────────┐
 │ alphas/*.py                     │        │ vt-cli   pbt commands, Markdown/JSON/NDJSON, signals   │
 │   @register_alpha               │        │ vt-app   backtest, compare, check, optimize, paper,    │
 │   alpha(df, **params) -> Series │◄──────►│          registry, combine; talks to alphas through     │
 │ custom operators (@register_ta) │ alpha  │          the AlphaProvider trait (no PyO3)             │
 │ custom feeds / brokers (later)  │ host   │ vt-io    files, Binance, SQLite, datasets, YAML        │
 │ vector_trading/__init__.py      │ (PyO3) │ vt-frame Series, DataFrame, ta, kernels, causality guard │
 │   main() -> _core.cli_main      │        │ vt-core  rules, panel, simulation, risk, metrics       │
 └─────────────────────────────────┘        │ vt-py    PyO3 module vector_trading._core (only PyO3)  │
                                            └────────────────────────────────────────────────────────┘
```

**Why not `pyo3-polars`?** `pyo3-polars` exists to pass **Python Polars** objects (the official
`polars` wheels) to Rust. It was needed when alphas ran on Python Polars. Here `Series` and
`DataFrame` are Rust types exposed to Python directly, so the Python `polars` package is **not a
dependency** and no frame crosses a language boundary during a run. `pyo3-polars` stays available
only for an **optional interop feature** (`DataFrame.from_polars` / `to_polars`, extra
`interop`) that lets a user move a table between this library and Python Polars outside alpha
evaluation ([D-47](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

## 2. Why this split

| Reason | Detail |
|---|---|
| One implementation, everywhere | Series semantics, indicators, the ledger, the CLI and the store are written once, in a typed, compiled language. There is no Python re-implementation to keep in sync ([D-43](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| Speed where it counts | The ledger and the indicators run at native speed; a sweep is limited by the Python bytecode of the alpha, not by the engine. |
| Parity by construction | Backtest and paper trading call the same `Simulator::step` ([D-42](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| Easy install | One wheel, no Python runtime dependencies, `abi3` so one wheel serves Python 3.11 and later on a platform ([D-51](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| Testable without Python | All logic sits behind the `AlphaProvider` trait, so `cargo test` runs the whole system with Rust-written test alphas ([D-49](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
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
| `pbt` launcher, package `__init__`, type stubs | Python (a few lines, plus `.pyi` files) | `vector_trading/` |
| `Series`, `DataFrame`, `Rolling`, `Ewm`, causality guard | Rust | `vt-frame` |
| `ta` operators and recursive kernels | Rust | `vt-frame` |
| Registry, discovery, import check, `register_alpha` / `register_ta` | Rust (with PyO3 for importing files) | `vt-app` (registry data), `vt-py` (Python host) |
| Market profile rules, calendar, symbol rules, panel normalize/validate, sample generator | Rust | `vt-core` |
| Weight pipeline, reconciler, `SimAccount`, risk, fills, ledger, metrics | Rust | `vt-core` |
| Grid, constraint, split, ranking, overfit | Rust | `vt-core` |
| Files (Parquet, CSV), YAML, fingerprint, dataset catalog, Binance client and fetcher, SQLite store, paper state | Rust | `vt-io` |
| Backtest, compare, combine, check (prefix test, lookback), optimize runner, signal, paper loop | Rust | `vt-app` |
| CLI commands, Markdown and JSON rendering, NDJSON, progress bar, signals, JSON Schemas | Rust | `vt-cli` |
| Web UI | TypeScript | `web/` (calls `pbt`, unchanged) |

**Rule of thumb.** If a user writes it, it is Python. Everything else is Rust.

## 4. Repository layout

```
vector-trading/
├── Cargo.toml                    # workspace
├── rust-toolchain.toml           # pinned stable toolchain
├── deny.toml                     # cargo-deny: allowed crates, licenses
├── crates/
│   ├── vt-core/                  # pure: types, schema, error, rng, profile, calendar, rules, panel,
│   │   └── src/                  #   sample, account, reconciler, weights, risk/, sim/, metrics,
│   │                             #   optimize/ (grid, constraint, split, rank, overfit), paper/ (core, checks)
│   ├── vt-frame/                 # pure: Series, DataFrame, Rolling, Ewm, causality, ta/, kernels/
│   ├── vt-io/                    # impure: parquet/csv, yaml, fingerprint, catalog, binance (REST, stream),
│   │   └── migrations/           #   sqlite store, paper state, profile and strategy file loading
│   ├── vt-app/                   # orchestration, no PyO3: registry, AlphaProvider, backtest, compare, combine,
│   │                             #   check, optimize runner, signal, paper engine, feeds
│   ├── vt-cli/                   # pbt: clap commands, rendering, NDJSON, signals, schemas/
│   └── vt-py/                    # cdylib, the only PyO3 crate: module vector_trading._core
├── vector_trading/               # the Python package: __init__.py, errors re-export, _core.pyi stubs, main()
├── alphas/                       # user and example alpha files (Python, one alpha per file)
├── profiles/                     # user-defined market profile YAML files
├── experiments/                  # optimization config YAML files
├── data/                         # Parquet panels (only the sample is committed)
├── docs/  specs/  skills/  web/
└── tests/
    ├── python/                   # playbook alphas, binding and stub tests, CLI end to end (subprocess)
    ├── golden/                   # stored expected outputs, read by cargo test and by pytest
    └── fixtures/
```

`pyproject.toml` uses `maturin` (mixed layout, `abi3`), declares **no runtime dependencies**, and
defines the console script `pbt = vector_trading:main`:

```toml
[build-system]
requires = ["maturin>=1.7,<2"]
build-backend = "maturin"

[project]
name = "vector-trading"
requires-python = ">=3.11"
dependencies = []
scripts = { pbt = "vector_trading:main" }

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
| `vt-io` | Disk, network, SQLite, YAML, environment-independent configuration | Depend on PyO3 or on `vt-app` / `vt-cli`; place an order or call any exchange endpoint that is not public market data |
| `vt-app` | Orchestrate the crates above, spawn threads, call an `AlphaProvider` | Depend on PyO3; read environment variables; print |
| `vt-cli` | Read environment variables and `argv`, print, install signal handlers | Contain business logic (it parses, calls `vt-app`, renders) |
| `vt-py` | Everything PyO3: the Python classes, the alpha host, `cli_main` | Contain business logic, or any `unsafe` without a `// SAFETY:` comment reviewed by the RS lead |

Crate dependencies point one way: `vt-core` and `vt-frame` (independent of each other except that
`vt-frame` may use `vt-core::types`/`error`) <- `vt-io` <- `vt-app` <- `vt-cli` <- `vt-py`.
**[CI]** (`cargo deny` and the architecture test `crates/vt-app/tests/architecture.rs`).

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
| Money, prices, quantities, weights are `f64` ([D-12](24_DECISIONS_AND_OPEN_QUESTIONS.md)); times are `i64` nanoseconds UTC; units in names (`slippage_bps`, `stop_loss_pct`). Rounding of quantities only in `reconciler::round_toward_zero`, of numbers for display only in `vt-cli`. | One place each |
| Environment variables are read only in `vt-cli`; library functions take explicit arguments. | No hidden inputs |
| Library code logs through the `tracing` facade; `vt-cli` installs the subscriber on stderr. No `println!` outside `vt-cli`'s output module. **[CI]** | stdout belongs to the result |
| Network crates (`reqwest`, `tungstenite`) only in `vt-io`'s Binance modules; no order or account endpoint path anywhere (grep test). **[CI]** | [D-34](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-26](24_DECISIONS_AND_OPEN_QUESTIONS.md) |
| `cargo fmt`; every module starts with `//!`; public items have doc comments with units. **[CI]** | |

## 6. The Python-visible API (`vector_trading._core`)

Users import only the names of [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 8 from
`vector_trading`; the package re-exports them from `_core` (lazily, so `import vector_trading` stays
cheap). `_core` itself is private.

| Python name | Rust implementation | Notes |
|---|---|---|
| `Series`, `DataFrame` (and the internal `Rolling`, `Ewm`) | `vt-frame` types wrapped as `#[pyclass]` in `vt-py` | Operators, methods, guards of [Spec 04](04_SERIES_AND_DATAFRAME_API.md); every heavy method runs with the GIL released |
| `ta` | the `vt-frame::ta` operators exposed as a module of functions | `ta.ts_ema(...)`, `ta.cs_rank(...)`; metadata via `ta.list_operators()` |
| `register_alpha`, `register_ta` | decorators implemented in `vt-py`, storing Python callables in the Rust registry | Section 7 |
| `get_alpha`, `list_alphas`, `discover_alphas`, `combine_alphas` | `vt-app` registry and combine | `AlphaSpec` is a Rust struct exposed read-only |
| `target_context` | `vt-frame` causality guard | A context manager |
| `load_data`, `get_profile`, `list_profiles`, `load_profile_file` | `vt-io` and `vt-core` | Return `DataFrame` / `MarketProfile` |
| `MarketProfile`, `RiskConfig`, `BacktestConfig` | `vt-core` structs exposed as classes with `to_dict` / `from_dict` | Validation and defaults live only in Rust |
| `backtest`, `compare`, `check_alpha`, `optimize` | `vt-app` | Return `BacktestResult`, `ComparisonResult`, `CheckReport`, `OptimizationResult` (Rust structs exposed read-only, with `to_dict`, `summary`, `to_parquet` where [Spec 10](10_BACKTEST_ENGINE.md) says so) |
| `SnapshotStore` | `vt-io` store | [Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md) section 5.4 |
| `errors` | exception classes created in Rust (`create_exception!`) | [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 9 tree |
| `__version__` | compiled in | Equals the wheel version |
| `main()` (not in the public list) | `vector_trading/__init__.py`: `def main(): sys.exit(_core.cli_main(sys.argv[1:]))` | The `pbt` console script |

Type stubs: `vector_trading/__init__.pyi` and `_core.pyi` describe every public name for IDEs and
`mypy`. They are generated or checked in CI with `mypy.stubtest` so they cannot drift (task `RS-09`).

The Rust-side contract between `vt-app` and Python is the `AlphaProvider` family of traits
(section 7), not a list of functions.

## 7. The alpha host (the Python seam)

All logic lives behind these traits in `vt-app`; only `vt-py` implements them with Python.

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
| Test fakes | `vt-app` tests use Rust closures as alphas (`FnAlpha`), so no Python is needed to test backtest, check, optimize or the CLI. |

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
| Optional interop | With the cargo feature `interop` (extra `interop` pulls the `polars` wheel), `DataFrame.from_polars(pl_df)` and `DataFrame.to_polars()` convert through `pyo3-polars`. Both are `BannedMethodError` during alpha evaluation. The feature is off in the default wheel. |

## 9. Errors

One Rust error type, `VtError { kind, message, details }`, in `vt-core`. `vt-py` converts it to the
exception classes of [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 9 (created in Rust and
re-exported as `vector_trading.errors`), with `.details` (a dict) and, for profile errors,
`.problems`. `vt-cli` maps kinds to exit codes and JSON error codes directly, without Python
([Spec 13](13_CLI.md) section 3.4).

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

A Rust panic is caught at the boundary (`catch_unwind` in `vt-py` and at the top of `vt-cli`) and
becomes `InternalError`; clippy denies panics in library code, so this is a safety net only.

## 10. Concurrency, signals, cancellation, progress

| Topic | Rule |
|---|---|
| Threads | `vt-app` runs sweeps on a thread pool (`jobs` threads). Each thread evaluates its alpha (GIL held for the Python code, released inside every `Series` method) and runs the ledger without the GIL. Results are collected by step index, so output equals `jobs = 1` ([D-44](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| Cancel | `CancelToken` is an `Arc<AtomicBool>` from `vt-core`; long functions check it at least once per 1,000 bars, between combinations and between pages of a download. Cancelling completes within 2 seconds and leaves no partial output ([Spec 13](13_CLI.md) section 3.6). The Python `CancelToken` (library use from a notebook) wraps the same type. |
| Signals | `vt-cli` installs `SIGINT` and `SIGTERM` handlers (`signal-hook`) that set the token; the second `Ctrl-C` exits at once. Inside `cli_main`, Rust owns the handlers, so Python's `KeyboardInterrupt` machinery is not involved. Library functions never touch signals. |
| Progress | `ProgressEvent` callbacks are plain Rust closures; `vt-cli` turns them into the stderr bar (`indicatif`, terminal only) or NDJSON events. Throttled to 10 per second, at least once per unit of work. Never called in the per-bar inner loop. |

## 11. Determinism

The rules of [Spec 19](19_CODING_RULES.md) section 8 apply, plus the Rust rules of section 5.2. In
addition: the result of any run is independent of the number of threads; the ledger tables are
byte-identical on every platform (`libm`); metrics that use `ln`/`pow` agree across platforms
within `1e-12` relative; the Python alpha is the only source of nondeterminism and is checked by
the prefix test and by running twice in the invariants suite.

## 12. Build, packaging, toolchain

| Item | Rule |
|---|---|
| Toolchain | Rust stable pinned in `rust-toolchain.toml` (`rust-version` in `Cargo.toml`). No nightly features. |
| Crates | `polars` (minimal features), `serde`, `serde_json`, `serde_yaml`, `thiserror`, `chrono`, `chrono-tz`, `indexmap`, `libm`, `sha2`, `rusqlite` (bundled SQLite), `reqwest` (blocking, rustls) and `tungstenite` in `vt-io` only, `clap`, `indicatif`, `signal-hook`, `tracing` in `vt-cli`, `rayon` or `std::thread` in `vt-app`, `pyo3` (abi3) in `vt-py` only; dev: `proptest`, `criterion`, `insta` (snapshots), `jsonschema`. `tokio` is not used (blocking I/O and threads). |
| Wheel | `maturin`, `abi3-py311`: one wheel per platform and architecture serves every Python 3.11+. Platforms for the first release: Linux x86_64 and aarch64, macOS arm64 and x86_64, Windows x86_64 ([Q-16](24_DECISIONS_AND_OPEN_QUESTIONS.md)). Runtime dependencies: none. |
| Development | `maturin develop` builds the extension into the active environment; `cargo test` needs no Python for everything except `vt-py`. `make check` runs both. |
| Release profile | `lto = "thin"`, `codegen-units = 1`, `panic = "unwind"` (the boundary guard needs it). |
| Embedded data | The built-in `binance_spot.yaml` and the SQL migrations are embedded in the binary (`include_str!`). |
| Build time | Compiling the Polars crate is slow. CI caches `target/` (`Swatinem/rust-cache`) and the feature set stays minimal ([R-13](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| Start-up | `pbt` starts the Python interpreter, imports `vector_trading`, and calls Rust. `pbt version` and `pbt --help` never import the alphas or load Polars data; target in section 14. |
| Without Rust | There is no pure-Python fallback. A source install without a toolchain fails at build time with the `rustup` hint. |

## 13. Testing

| Kind | Where | What |
|---|---|---|
| Rust unit tests | next to the code (`#[cfg(test)]`) | Worked examples E1 to E10 ([Spec 08](08_SIMULATED_ACCOUNT_AND_RECONCILER.md)), W1 to W9 ([Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md)), `Series` semantics ([Spec 04](04_SERIES_AND_DATAFRAME_API.md) section 11, two-symbol isolation), indicators against reference values, metrics, calendar, grid, store, CLI output |
| Property tests | `proptest` | The properties of [Spec 20](20_TESTING_AND_QUALITY.md) section 5, plus the prefix property of every operator and every kernel against a slow reference |
| Golden tests | `tests/golden/` read by `cargo test` and `pytest` | [Spec 10](10_BACKTEST_ENGINE.md) section 9 scenarios, CLI Markdown and JSON snapshots (`insta`) |
| CLI tests | `crates/vt-cli/tests/` | `run(argv, stdout, stderr) -> exit_code` with Rust fake alphas: Markdown golden, JSON against the schema files, every error code and exit code, NDJSON grammar, cancel path |
| Alpha host and Python tests | `tests/python/` | The playbook alphas run through the Python host and pass `check`; decorator rules and error cases; `Series` operators from Python (two-thread isolation of the guard); GIL release; stubs (`mypy.stubtest`); the `pbt` console script end to end in a subprocess (SIGTERM gives exit code 4) |
| Determinism | Rust and Python | Byte-identical outputs, thread-count invariance, platform agreement |
| Invariants I1 to I10 | `crates/vt-app/tests/invariants.rs` and `tests/python/test_invariants.py` | On the real stack, with Rust fake alphas and with the playbook alphas |
| Benchmarks | `criterion` | Budgets of section 14 |

Coverage: `cargo llvm-cov` at least 90% for `vt-core`, `vt-frame` and `vt-app`, 85% for `vt-io`, 75%
for `vt-cli`; no Python coverage gate except the playbook alphas running.

## 14. Performance targets

Estimates until `RS-03` and `ENG-03` measure them; the tests then record the real baseline.

| Operation | Data | Target (4-core laptop) |
|---|---|---|
| Ledger only | 8 symbols x 4,320 hourly bars | under 50 ms |
| Ledger only | 100 symbols x 10,000 hourly bars | under 5 s |
| One `Series` method call from Python (FFI overhead, excluding the work) | any | under 20 microseconds |
| Evaluation of a typical alpha (about 30 operations) | the sample | under 100 ms |
| One `pbt backtest` end to end | the sample | under 1.0 s including pre-check and store |
| Sweep of 50 combinations, `--jobs 4` | the sample | under 10 s |
| `pbt version` | - | under 0.2 s |
| Paper step without the alpha | 8 symbols | under 5 ms |

## 15. Migration from the prototype

The prototype is Python and is replaced, not ported line by line; its tests are replaced by the
worked examples. Order (task board, lane `RS`): workspace and binding skeleton (`RS-01`, `RS-02`),
the spike (`RS-03`), errors and types (`RS-04`, `RS-05`), cancel and signals (`RS-06`), then each lane
delivers its Rust modules. The Python prototype of the ledger may be kept under `tests/reference/`
as an independent oracle for property tests; it is not shipped.

## 16. Acceptance checklist

- [ ] `maturin develop` builds `vector_trading._core`; `pbt version` prints the version without importing any user alpha.
- [ ] `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`, `cargo test`, `cargo deny check` pass in CI.
- [ ] The crate purity rules of section 5.1 are enforced by tests (a forbidden dependency or a `std::fs` call in `vt-core` fails the build).
- [ ] The wheel has no Python runtime dependency; `pip install` of the wheel in a clean environment runs `pbt backtest -a sample_momentum`.
- [ ] A playbook alpha written in Python runs through `backtest`, `check` and `optimize --jobs 4` with identical results for `jobs=1` and `jobs=4`.
- [ ] A Rust fake alpha runs the same flows without Python in `cargo test`.
- [ ] A custom operator registered with `@register_ta` works in another strategy; a Python alpha that loops over rows or calls `to_list()` is stopped with `BannedMethodError`.
- [ ] The stubs pass `mypy.stubtest`; a strategy file type-checks against them.
- [ ] A Rust panic injected by a test hook surfaces as `InternalError` (library) or exit code 2 (CLI), not as a crash.
- [ ] Backtest output is byte-identical across runs and independent of the thread count.

## 17. Tasks

`RS-01` to `RS-09` on the [task board](23_TASK_BOARD.md), and the Rust parts of every other lane.
