# Spec 02: Architecture

| | |
|---|---|
| **Status** | Ready |
| **Milestone** | M0 (structure is frozen at the end of M0) |
| **Owner lane** | FND (Foundation), RS (Rust workspace) |
| **Related** | [03 Contracts](03_DATA_MODEL_AND_CONTRACTS.md), [25 Rust implementation and Python alpha host](25_RUST_CORE_AND_PYTHON_BINDING.md), [19 Coding rules](19_CODING_RULES.md), [21 Team workflow](21_TEAM_WORKFLOW.md) |

---

## 1. Shape of the system

Vector Trading Harness is a Rust workspace shipped as one Python wheel. **The computation is Rust; Python is
the alpha code, the custom functions a user writes and, for now, the application layer around the
core** ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md), decisions D-46 to D-51, amended by
[D-57](24_DECISIONS_AND_OPEN_QUESTIONS.md)). There is no server in the research path: a command starts, does its work
in-process, writes results to SQLite and Parquet, and exits.

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ Clients                                                                      │
│   vth CLI (terminal, scripts, AI agents)      Web UI (M4, calls vth --json)  │
└──────────────────────────────┬───────────────────────────────────────────────┘
                               │ `vth` = the Typer app of vector_trading/cli/main.py
┌──────────────────────────────▼───────────────────────────────────────────────┐
│ PYTHON APPLICATION LAYER  vector_trading/   (D-57)                           │
│ cli/       vth commands (registered in runner.py), text/JSON/NDJSON          │
│            rendering (render.py), signals, schemas                           │
│ services/  backtest, compare, check, optimize runner, books, strategies,     │
│            signal, paper loop, data sources, profiles, run store (SQLite)    │
│ host/      alpha registry, import check, evaluation, combine                 │
└──────────────────────────────┬───────────────────────────────────────────────┘
                               │ vector_trading._core
┌──────────────────────────────▼───────────────────────────────────────────────┐
│ RUST WORKSPACE  crates/                                                      │
│ vt-py    PyO3 module vector_trading._core: Series/DataFrame/ta classes,      │
│          simulator, books, OHLCV store, data cache            (only PyO3)    │
│ vt-io    dataset reads, data cache, file locks, OHLCV store, result export   │
│ vt-frame Series, DataFrame, Rolling, Ewm, ta operators, kernels, guard (pure)│
│ vt-core  types, errors, profile, calendar, rules, panel, account,            │
│          reconciler, risk, simulation, books, metrics, schedule (pure)       │
└──────────────────────────────▲───────────────────────────────────────────────┘
                               │ the alpha host seam (vector_trading/host/, custom ta operators)
┌──────────────────────────────┴───────────────────────────────────────────────┐
│ PYTHON (user code)        alphas/*.py   @register_alpha   @register_ta       │
│                           custom feeds and brokers (M6)                      │
└──────────────────────────────────────────────────────────────────────────────┘
```

### 1.1 The import rules

**Crates.** Dependencies point one way: `vt-core` and `vt-frame` <- `vt-io` <- `vt-py`. `vt-core`
and `vt-frame` are pure (no disk, network, database, process, environment, clock, PyO3); `vt-io` is
the only crate with disk, network and SQLite access; `vt-io` and below never depend on PyO3; no
crate reads environment variables or prints: the Python application layer does, and only
`vector_trading/cli/` writes stdout ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 5.1);
`vt-py` is the only crate with PyO3 and the only one that may contain `unsafe` (reviewed).

**Modules inside a crate.** A module may use only modules of its own or a lower layer:

```
vt-core :  error, types, schema, dict, progress, schedule           (layer 0)
           profile, calendar, rules, panel, metrics, blend          (layer 1)
           account, positions, sim_account, reconciler, risk/       (layer 2)
           sim/                                                     (layer 3)
           book/                                                    (layer 4)
vt-frame:  series, rolling, dataframe, index, causality, blocked,
           kernels/, indicators/                                    (layer 1)
           ta/                                                      (layer 2)
```

No crate depends on `vt-py`; the Python package reaches it only as `vector_trading._core`. Enforced
by `cargo deny`, by `crates/vt-core/tests/purity.rs` and `crates/vt-frame/tests/purity.rs` (crate
rules, forbidden `std` calls) and by the Python architecture test for the package (`FND-07`,
`RS-01`).

### 1.2 Why layers matter for the team

Each layer talks to the next through a small, frozen contract ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md)
and the traits of [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 7). Once the contracts are
frozen at the end of M0, each lane can build against fakes of the layer below and does not wait for
it. The aim ([D-49](24_DECISIONS_AND_OPEN_QUESTIONS.md)) is that the application talks to alphas only
through a trait, so that every lane can test its work with Rust fake alphas, without Python. Today
the application layer is Python, reaches alphas through `vector_trading/host/` and is tested from
Python ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 2).

## 2. Repository layout

```
vector-trading/
├── pyproject.toml                # maturin backend, abi3, the Python dependencies, console scripts
├── Cargo.toml                    # workspace
├── rust-toolchain.toml
├── deny.toml
├── README.md   setup.sh   Makefile
├── specs/  docs/  skills/  web/
├── alphas/                       # user and example alpha files (Python, one alpha per file)
├── profiles/                     # user-defined market profile YAML files
├── experiments/                  # optimization config YAML files
├── data/                         # Parquet panels (only the sample is committed)
├── vector_trading/               # the thin Python package
│   ├── __init__.py               # lazy re-exports (each name imported on first use)
│   ├── _core.pyi                 # type stubs of the extension (checked by mypy.stubtest)
│   ├── py.typed
│   ├── cli/                      # the vth command (Typer): main.py, runner.py (command registry),
│   │   │                         #   command_index.py (generated), render.py (text, JSON, NDJSON),
│   │   │                         #   schemas/ (one JSON Schema per output)
│   │   └── commands/             # one module per command group: backtests.py (backtest, check,
│   │                             #   optimize), runs.py, alphas.py, profiles.py, data.py, paper.py (signal, paper)
│   ├── services/                 # backtest.py, compare.py, check.py, optimize.py, book.py, paper.py,
│   │                             #   profiles.py, store.py, migrations/, strategies/, sources/, ...
│   ├── profiles/                 # the built-in market profiles (YAML)
│   └── host/                     # registry.py, import_check.py, evaluate.py, combine.py
├── crates/
│   ├── vt-core/src/
│   │   ├── lib.rs  error.rs  types.rs  schema.rs  dict.rs  progress.rs
│   │   ├── profile.rs  calendar.rs  rules.rs  panel.rs  schedule.rs
│   │   ├── account.rs  positions.rs  sim_account.rs  reconciler.rs
│   │   ├── risk/        config.rs  state.rs  weights.rs  stops.rs  breakers.rs  engine.rs  book.rs
│   │   ├── sim/         config.rs  fills.rs  step.rs  ledger.rs  result.rs  summary.rs  ...
│   │   ├── metrics.rs  blend.rs
│   │   └── book/        config.rs  check.rs  data.rs  engine.rs  hedge.rs  result.rs
│   ├── vt-frame/src/
│   │   ├── lib.rs  series.rs  rolling.rs  dataframe.rs  index.rs  causality.rs  blocked.rs
│   │   ├── ta/              mod.rs  registry.rs  dispatch.rs  ts_trend.rs  ts_momentum.rs
│   │   │                    ts_volatility.rs  ts_volume.rs  ts_stats.rs  cs.rs  tf.rs  cdl.rs  util.rs
│   │   ├── indicators/      one module per family (Polars expressions)
│   │   └── kernels/         one module per family (loops over slices)
│   ├── vt-io/
│   │   ├── migrations/      0001_init.sql (read by no store code, Spec 12 section 5.1)
│   │   └── src/             lib.rs  read.rs  read/  cache.rs  lock.rs  panel.rs  select.rs  store.rs  export.rs
│   └── vt-py/src/           lib.rs  series.rs  dataframe.rs  ta.rs  errors.rs  backtest.rs  book.rs
│                            simulator.rs  store.rs  panel_bytes.rs  ...
└── tests/
    ├── python/              playbook alphas, host and stub tests, console-script end to end
    ├── golden/              expected outputs, read by cargo test and pytest
    ├── fixtures/
    └── reference/           optional Python oracle of the ledger (not shipped)
```

Each command is a function registered with `cmd` from `vector_trading/cli/runner.py`; a new command
group is a new `vector_trading/cli/commands/<name>.py` plus its import line in
`vector_trading/cli/main.py`. The `vector_trading/cli/commands` directory mirrors the command tree of
[Spec 13](13_CLI.md).

### 2.1 Notes on the current prototype

An early Python-only prototype exists in the repository. It differs from this layout. The task
board contains explicit migration tasks; nobody should "fix" these in passing.

| Prototype | Target | Task |
|---|---|---|
| `core/reconciler.py` | `vt-core/src/reconciler.rs` | `ACC-05` |
| `engine/risk.py` | `vt-core/src/risk/` | `RSK-01` |
| `engine/backtest.py` (Python ledger) | `vt-core/src/sim/` and `vector_trading/services/backtest.py` | `ENG-03` |
| `core/series.py`, `core/dataframe.py`, `ta/*.py` | `vt-frame` | `SER-01`, `TA-01` |
| `optimize/snapshots.py` | `vector_trading/services/store.py` ([D-57](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | `OPT-04` |
| `cli/main.py` (Python, Typer) | `vector_trading/cli/` (Python, Typer, [D-57](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | `CLI-01` |
| `server/app.py` (FastAPI) | removed from the core, see decision D-07 | `CLI-10` |
| Profile constants in `core/profile.py` | YAML files in `vector_trading/profiles/` | `PRF-03` |

## 3. Data flow of one backtest

```
 1. cli     commands/backtests.py    parse flags, build BacktestConfig and RiskConfig
 2. vt-io   read.rs, cache.rs        read the dataset (through the data cache); vt-core panel.rs
                                     normalize and validate -> DataFrame
 3. host    registry.py              find the alpha, bind parameters
 4. service check.py                 prefix test on a sample of bars (skipped with --no-check)
 5. alpha(df, **params)   [Python]   the user's function: Series operations (Rust, GIL released) -> raw weights
 6. vt-core sim/ledger.rs            loop over bar times, each one Simulator::step:
        a. fills.rs                      execute orders decided on the previous bar
        b. risk/stops.rs                 intrabar stop checks
        c. sim_account.rs                mark to market at the close, record equity
        d. risk/breakers.rs              circuit breaker checks
        e. risk/weights.rs               weight pipeline on this bar's raw weights
        f. reconciler.rs                 target quantities -> order intents for the next bar
 7. vt-core metrics.rs               metrics from the equity curve and the trade list
 8. service store.py                 save the run record, its series and artifacts (SQLite)
 9. cli     render.py                print text, or one JSON document with --json
```

Step 5 is the only Python. Step 6 is a sequential loop because buying power and stops depend on
what happened on earlier bars. This is deliberate. Do not try to vectorize the ledger. Paper trading
calls the same `Simulator::step`.

## 4. Extension points

New functionality is added through these points. Each one is designed so that a contributor creates
**a new file** instead of editing a shared file.

| To add | Do this | Shared file touched |
|---|---|---|
| An alpha | New Python file in `alphas/` with `@register_alpha` | none |
| A custom operator in a strategy | `@register_ta` in the strategy file (Python, composed from `Series` methods) | none |
| A built-in indicator | Function in the right `vt-frame/src/ta/*.rs`, with its row in the two operator tables ([Spec 05](05_TA_OPERATOR_CATALOG.md) section 3) | `ta/registry.rs`, `ta/dispatch.rs` (TA lane) |
| A recursive indicator kernel | New file in `vt-frame/src/kernels/` | `kernels/mod.rs` (TA lane) |
| A market or venue rules | New YAML in `vector_trading/profiles/` (built-in) or `<VT_HOME>/profiles/` | none |
| A CLI command group | New `vector_trading/cli/commands/<name>.py`, its commands registered with `cmd` | `vector_trading/cli/main.py` (one import line) |
| A metric | New definition in `vt-core/src/metrics.rs` registered in `METRICS` | `metrics.rs` (ENG lane only) |
| A data feed or custom broker (later) | A feed or broker in `vector_trading/services/paper.py`, or a Python class registered through the alpha host | none |
| A database migration | New numbered file in `vector_trading/services/migrations/` ([Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md) section 5.5) | none |

## 5. Dependencies

### 5.1 Runtime

The wheel contains the Rust crates as `vector_trading._core`. The Python application layer needs
the packages under `dependencies` in `pyproject.toml` (Polars, PyYAML, FastAPI, uvicorn, httpx,
Typer, DuckDB and the others, [D-94](24_DECISIONS_AND_OPEN_QUESTIONS.md)); the run store uses the
standard library's `sqlite3`. There is no optional extra and no cargo feature
([D-97](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

### 5.2 Build and development

| Item | Version | Used for |
|---|---|---|
| Rust (stable, pinned in `rust-toolchain.toml`) | see `Cargo.toml` `rust-version` | Everything |
| `maturin` | 1.7 | Build backend and `maturin develop` |
| `cargo-deny`, `cargo-llvm-cov` | latest | Dependency policy, coverage |
| `pytest`, `ruff`, `mypy` | latest | The Python alpha tests and the stubs |
| `pre-commit` | latest | Hooks |

Rust crates are listed in [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 12. The web UI has its
own `package.json` under `web/`.

### 5.3 Rules

- `pandas` and `numpy` are not dependencies, and the Python package imports neither.
- No crate of the workspace depends on a network crate: downloads and venue connections are Python
  ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 5.2); no order or account endpoint in Rust.
- Adding a runtime dependency, Rust or Python, needs a decision record in [Spec 24](24_DECISIONS_AND_OPEN_QUESTIONS.md).
- DuckDB (a Python package; [D-119](24_DECISIONS_AND_OPEN_QUESTIONS.md)) runs only the SQL box
  over one dataset ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 13), in memory. No crate
  depends on it, and no store is a DuckDB file.

## 6. Configuration and file locations

| Item | Default | Override |
|---|---|---|
| Home | the current directory | env `VT_HOME`, or `--home DIR`, which also ignores the four variables below |
| Data directory (datasets) | `<VT_HOME>/data` | env `VT_DATA_DIR`; a run names its dataset with `--dataset ID` |
| Run store database | `<VT_HOME>/data/vt.sqlite` | env `VT_DB_PATH` ([Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md) section 5.1) |
| Alpha directory | `<VT_HOME>/alphas` | env `VT_ALPHAS_DIR` |
| User profiles directory | `<VT_HOME>/profiles` | env `VT_PROFILES_DIR` |
| Paper trading state database | `<data directory>/paper.sqlite3` | `--state PATH` |
| Data settings ([D-120](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | `<VT_HOME>/data/settings.json` | env `VT_DATA_CACHE_MB`, `VT_SQL_MEMORY_MB`, `VT_SQL_TIMEOUT_S` ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 12.7) |
| Data cache status, one file per live process | `<VT_HOME>/data/.cache/<pid>.json` | - |
| Write locks ([D-119](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | `<VT_HOME>/data/.lock/<id>.lock`, `<VT_HOME>/data/store/.lock/<bar size>-<period>.lock` | - |

There is exactly one snapshot database location per invocation. Nothing is written to the home
directory by the core package.

## 7. Performance targets

These are the numbers that tests check. They replace any marketing-style claim. The full list is in
[Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 14; the values are estimates until the first
measurement and are then replaced by the recorded baseline.

| Operation | Data size | Target on a 4-core laptop | Test |
|---|---|---|---|
| `vth version` | - | under 0.2 s | `tests/python/test_perf.py` |
| One backtest, end to end | the sample: 8 symbols x 4,320 hourly bars | under 1.0 s | same |
| Ledger only | the sample | under 50 ms | `crates/vt-core/benches` |
| Alpha evaluation only (about 30 operations) | the sample | under 100 ms | `tests/python/test_perf.py` |
| Grid sweep | 50 combinations, same panel, `--jobs 4` | under 10 s | same |
| Paper step (M5) | 8 symbols x lookback 500, including the alpha | under 50 ms | same |
| `vth runs list --json` | 1,000 stored runs | under 0.5 s | `tests/python/test_perf.py` |

Python-side tests are marked `@pytest.mark.perf`; Rust budgets are `criterion` benchmarks. Both run
nightly, not on every pull request.

## 8. Acceptance checklist

- [ ] The directory layout in section 2 exists, with crate roots, module docstrings (`//!`) and the thin Python package.
- [ ] The architecture test fails when a crate or module depends on a higher one or on a forbidden crate, and when `vt-core` or `vt-frame` call `std::fs`, `std::env` or a clock.
- [ ] `pip install` of the wheel installs only the Python dependencies listed in `pyproject.toml`, which the Python application layer needs while [D-57](24_DECISIONS_AND_OPEN_QUESTIONS.md) holds ([D-94](24_DECISIONS_AND_OPEN_QUESTIONS.md)); `pip install -e ".[dev]"` builds the extension through maturin.
- [ ] `vth version` and `vth --help` do not import user alpha code.
- [ ] Every extension point in section 4 has one worked example in the repository.
