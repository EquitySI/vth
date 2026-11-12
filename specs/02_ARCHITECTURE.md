# Spec 02: Architecture

| | |
|---|---|
| **Status** | Ready |
| **Milestone** | M0 (structure is frozen at the end of M0) |
| **Owner lane** | FND (Foundation), RS (Rust workspace) |
| **Related** | [03 Contracts](03_DATA_MODEL_AND_CONTRACTS.md), [25 Rust core and Python binding](25_RUST_CORE_AND_PYTHON_BINDING.md), [19 Coding rules](19_CODING_RULES.md), [21 Team workflow](21_TEAM_WORKFLOW.md) |

---

## 1. Shape of the system

VectorTrading is one Python package, `vector_trading`, with a Rust simulation core compiled into it
as the extension module `vector_trading._core` ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md),
decisions D-39 to D-45). **Alphas, orchestration and I/O are Python. Simulation and market rules are
Rust.** There is no server in the research path: a command starts, does its work in-process, writes
results to SQLite and Parquet, and exits.

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ Clients                                                                      │
│   pbt CLI (terminal, scripts, AI agents)      Web UI (M4, calls pbt --json)  │
└──────────────────────────────┬───────────────────────────────────────────────┘
                               │ in-process Python calls
┌──────────────────────────────▼───────────────────────────────────────────────┐
│ PYTHON  vector_trading                                                       │
│ L6  cli/            command modules, JSON and Markdown rendering             │
│     paper/ (M5)     feeds, bar buffer, paper loop, state database            │
├──────────────────────────────────────────────────────────────────────────────┤
│ L5  optimize/       sweep orchestration, experiment files                    │
│     store/          SnapshotStore (SQLite), config hash                      │
├──────────────────────────────────────────────────────────────────────────────┤
│ L4  engine/         backtest wrapper, compare, combine, check (prefix test)  │
├──────────────────────────────────────────────────────────────────────────────┤
│ L3  risk/           RiskConfig (validated by the Rust core)                  │
├──────────────────────────────────────────────────────────────────────────────┤
│ L2  ta/             indicator library (Polars)                               │
│     data/           files, loader, fingerprint, catalog, Binance client      │
├──────────────────────────────────────────────────────────────────────────────┤
│ L1  core/           Series, DataFrame, causality, registry, profile loader   │
├──────────────────────────────────────────────────────────────────────────────┤
│ L0  errors.py, core/types.py     exceptions, enums, plain dataclasses        │
└──────────────────────────────┬───────────────────────────────────────────────┘
                               │ vector_trading._core   (PyO3 + pyo3-polars, zero-copy frames)
┌──────────────────────────────▼───────────────────────────────────────────────┐
│ RUST  crates/vt-core  (pure: no I/O, no network, no clock)                   │
│ R4  paper/ (PaperCore, order checks)   optimize/ (grid, split, rank)         │
│ R3  sim/ (Simulator::step, ledger, fills, result)   metrics                  │
│ R2  weights   reconciler   sim_account   risk/ (stops, breakers, state)      │
│ R1  profile   calendar   rules   panel (normalize, validate)   sample        │
│ R0  error   types   schema   rng   kernels                                   │
└──────────────────────────────────────────────────────────────────────────────┘
```

### 1.1 The import rules

**Python.** A module may import only from its own package or from a **lower** layer.

- `core` never imports `ta`, `engine`, `cli`, or anything above it.
- `ta` never imports `engine`.
- `engine` never imports `cli`, `optimize`, `store` or `paper`.
- `optimize` may import `store` (same layer, declared exception).
- `paper` may import `engine`, `risk`, `data`, `store`.
- Network libraries (`httpx`, `websockets`) may be imported only in `data/sources/binance.py` and `paper/feeds/binance.py`.
- `vector_trading._core` is imported only by modules of `core/`, `ta/`, `data/`, `engine/`, `risk/`, `optimize/`, `paper/` and `cli/cmd_misc.py`, and always lazily (inside the function that needs it).
- Nothing imports `cli`.

**Rust.** Within `vt-core` a module may use only modules of its own or a lower layer (R0 to R4
above). `vt-core` never depends on `vt-py`, PyO3, or any network, database or async crate.

Both rules are enforced by tests: `tests/test_architecture.py` (Python) and
`crates/vt-core/tests/architecture.rs` plus `cargo deny` (Rust), task `FND-07` and `RS-01`.

### 1.2 Why layers matter for the team

Each layer talks to the next one through a small, frozen contract ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md)
and the `_core` API of [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 6). Once the contracts
are frozen at the end of M0, each lane can build against fakes of the layer below and does not wait
for it. The Rust and Python halves can be built in parallel because the `_core` signatures are the
boundary.

## 2. Repository layout

```
vector-trading/
├── pyproject.toml                # maturin build backend, Python dependencies
├── Cargo.toml                    # Rust workspace
├── rust-toolchain.toml
├── deny.toml
├── README.md
├── setup.sh
├── specs/                        # this directory
├── docs/                         # CLI documentation and database notes
├── alphas/                       # user and example alpha files (one alpha per file, Python)
├── profiles/                     # user-defined market profile YAML files
├── experiments/                  # optimization config YAML files
├── data/                         # Parquet panels (only the sample is committed)
├── skills/vector-trading/        # agent skill
├── web/                          # Next.js app (M4)
├── crates/
│   ├── vt-core/                  # Rust simulation core (layout in Spec 25 section 4)
│   └── vt-py/                    # PyO3 module vector_trading._core
├── tests/
│   ├── unit/<package>/test_<module>.py
│   ├── integration/
│   ├── golden/                   # stored expected outputs, shared with cargo test
│   ├── fixtures/                 # small data files and builders
│   ├── reference/                # optional Python oracle of the ledger (not shipped)
│   └── test_architecture.py
└── vector_trading/               # the Python package
    ├── __init__.py               # public API re-exports only, lazy (PEP 562), no logic
    ├── errors.py                 # every exception class
    ├── version.py
    ├── _core.*                   # built extension module (not in git)
    ├── core/
    │   ├── types.py              # Python mirrors of the Rust enums and dataclasses
    │   ├── schema.py             # panel schema constants (checked against _core)
    │   ├── progress.py           # ProgressEvent, CancelToken (wraps _core.CancelFlag)
    │   ├── series.py             # Series
    │   ├── rolling.py            # Rolling and Ewm objects
    │   ├── dataframe.py          # DataFrame
    │   ├── causality.py          # phase guard, target_context()
    │   ├── registry.py           # register_alpha, get_alpha, discovery
    │   ├── import_check.py       # ast-based check of strategy files
    │   ├── profile.py            # MarketProfile, YAML loading, extends, directories (rules in Rust)
    │   ├── calendar.py           # thin wrapper of _core.TradingCalendar
    │   └── instruments.py        # instruments table loader, SymbolRules wrapper
    ├── profiles/                 # built-in profile YAML files (package data)
    │   └── binance_spot.yaml
    ├── ta/
    │   ├── __init__.py           # collects operators from the modules below
    │   ├── _registry.py          # @ta_op, @register_ta, operator metadata
    │   ├── _kernels.py           # thin wrappers of _core.kernels (recursive indicators)
    │   ├── ts_trend.py
    │   ├── ts_momentum.py
    │   ├── ts_volatility.py
    │   ├── ts_volume.py
    │   ├── ts_stats.py
    │   ├── cs.py
    │   ├── tf.py
    │   ├── cdl.py
    │   └── util.py               # ref, if_else, ts_latch
    ├── data/
    │   ├── loader.py             # load_data(): read files, then _core.normalize_panel
    │   ├── validate.py           # wrapper of _core.validate_panel
    │   ├── sample.py             # wrapper of _core.generate_sample, writes files
    │   ├── fingerprint.py        # data fingerprint for reproducibility
    │   ├── catalog.py            # dataset catalog and .meta.json sidecars
    │   └── sources/
    │       └── binance.py        # BinanceClient: public klines and symbol filters (M2)
    ├── risk/
    │   └── config.py             # RiskConfig dataclass (validation in the Rust core)
    ├── engine/
    │   ├── config.py             # BacktestConfig dataclass (validation in the Rust core)
    │   ├── backtest.py           # BacktestEngine, backtest(): evaluates the alpha, calls _core.run_backtest
    │   ├── metrics.py            # metrics_registry wrapper
    │   ├── result.py             # BacktestResult
    │   ├── compare.py            # raw vs managed vs benchmark
    │   ├── combine.py            # combine_alphas
    │   └── check.py              # prefix test, lookback measurement
    ├── optimize/
    │   ├── grid.py               # experiment files, wrappers of the Rust grid functions
    │   └── runner.py             # sweep orchestration with threads
    ├── store/
    │   ├── snapshots.py          # SnapshotStore
    │   ├── hashing.py            # canonical JSON and config_hash
    │   └── migrations/           # 0001_init.sql, 0002_....sql
    ├── cli/
    │   ├── main.py               # builds the Typer app from the command modules
    │   ├── output.py             # JSON envelope, tables, exit codes
    │   ├── common.py             # shared run flags and their resolution
    │   ├── markdown.py           # Markdown rendering helpers (tables, key-values)
    │   ├── signals.py            # SIGINT/SIGTERM -> CancelToken
    │   ├── schemas/              # JSON Schema files, one per output schema
    │   ├── cmd_backtest.py
    │   ├── cmd_check.py
    │   ├── cmd_optimize.py
    │   ├── cmd_runs.py
    │   ├── cmd_alphas.py
    │   ├── cmd_profiles.py
    │   ├── cmd_data.py
    │   ├── cmd_misc.py           # version, ta list, metrics list
    │   ├── cmd_ui.py             # M4
    │   ├── cmd_signal.py         # M5
    │   ├── cmd_paper.py          # M5
    │   └── cmd_tui.py            # M6
    ├── paper/                    # M5 (Python half; the simulated broker is Rust)
    │   ├── buffer.py
    │   ├── feed.py               # BarFeed protocol, ReplayFeed
    │   ├── feeds/
    │   │   └── binance.py        # BinanceFeed (public market data)
    │   ├── broker.py             # Broker protocol (for custom brokers) and the PaperBroker adapter over _core.PaperCore
    │   ├── engine.py             # PaperEngine loop
    │   ├── state.py              # SQLite state store
    │   └── brokers/              # later: custom brokers, one module each
    └── tui/                      # M6, optional
```

There is no `portfolio/` Python package any more: the account, the reconciler and the weight
pipeline exist only in Rust (`crates/vt-core/src/{sim_account,reconciler,weights}.rs`).

### 2.1 Notes on the current prototype

An early Python-only prototype exists in the repository. It differs from this layout. The task board
contains explicit migration tasks; nobody should "fix" these in passing.

| Prototype | Target | Task |
|---|---|---|
| `core/reconciler.py` | Rust `reconciler.rs` | `ACC-05` |
| `engine/risk.py` | Rust `risk/` module | `RSK-01` |
| `engine/backtest.py` (Python ledger) | Rust `sim/` plus the Python wrapper | `ENG-03` |
| `optimize/snapshots.py` | `store/snapshots.py` (Python) | `OPT-04` |
| `ta/ts.py` (one file) | five `ts_*.py` files | `TA-01` |
| `cli/main.py` (one file, 545 lines) | one module per command group | `CLI-01` |
| `server/app.py` (FastAPI) | removed from the core, see decision D-07 | `CLI-10` |
| Profile constants in `core/profile.py` | YAML files in `vector_trading/profiles/` | `PRF-03` |

## 3. Data flow of one backtest

```
 1. cli/cmd_backtest.py      (Py)  parse flags, build BacktestConfig and RiskConfig
 2. data/loader.py           (Py)  read Parquet; (Rust) normalize and validate -> DataFrame
 3. core/registry.py         (Py)  find the alpha, bind parameters
 4. engine/check.py          (Py)  prefix test on a sample of bars (skipped with --no-check)
 5. alpha(df, **params)      (Py)  one vectorized Polars evaluation over the full panel -> raw weights
 6. _core.run_backtest       (Rust) panel + raw weights + profile + config -> loop over bar times:
        a. fills                 execute orders decided on the previous bar
        b. stops                 intrabar stop checks
        c. account               mark to market at the close, record equity
        d. breakers              circuit breaker checks
        e. weight pipeline       on this bar's raw weights
        f. reconciler            target quantities -> order intents for the next bar
 7. metrics                  (Rust) from the equity curve and the trade list
 8. store/snapshots.py       (Py)  save the run record and artifacts (Parquet blobs from the result frames)
 9. cli/output.py            (Py)  print Markdown, or one JSON document with --json
```

Step 5 is vectorized Polars. Step 6 is a sequential Rust loop because buying power and stops depend
on what happened on earlier bars. This is deliberate. Do not try to vectorize the ledger. Paper
trading calls the same `Simulator::step` that step 6 loops over.

## 4. Extension points

New functionality is added through these points. Each one is designed so that a contributor creates
**a new file** instead of editing a shared file.

| To add | Do this | Shared file touched |
|---|---|---|
| An alpha | New Python file in `alphas/` with `@register_alpha` | none |
| A custom indicator in a strategy | `@register_ta` in the strategy file | none |
| A built-in indicator | Function with `@ta_op` in the right `ta/*.py` module | none (`ta/__init__.py` collects automatically) |
| A recursive indicator kernel | New file in `crates/vt-core/src/kernels/` plus a wrapper in `ta/_kernels.py` | `kernels/mod.rs` (RS lane) |
| A market or venue rules | New YAML in `vector_trading/profiles/` or `./profiles/` | none |
| A CLI command group | New `cli/cmd_<name>.py` exposing `app` | none (`cli/main.py` discovers `cmd_*.py`) |
| A metric | New definition in `crates/vt-core/src/metrics.rs` registered in `METRICS` | `metrics.rs` (ENG lane only) |
| A data feed (later) | New class implementing `BarFeed` in `paper/feeds/<name>.py` | none |
| A custom broker (later) | New class implementing the Python `Broker` protocol in `paper/brokers/<name>.py`, or a Rust `Account` implementation behind a new `PaperCore` variant | none (Python) |
| A database migration | New numbered file in `store/migrations/` | none |

## 5. Dependencies

### 5.1 Runtime (core install)

| Package | Minimum | Used for |
|---|---|---|
| `python` | 3.11 | Language |
| `polars` | 1.0 | All table computation in Python (alpha evaluation, files) |
| `typer` | 0.12 | CLI |
| `rich` | 13.0 | Progress bar on stderr |
| `pyyaml` | 6.0 | Profiles and experiment files |

The standard-library modules `sqlite3`, `zoneinfo`, `hashlib`, `contextvars`, `inspect`, `ast`,
`threading` cover the rest. The compiled extension `vector_trading._core` ships inside the wheel.

### 5.2 Build and development

| Item | Version | Used for |
|---|---|---|
| Rust (stable, pinned in `rust-toolchain.toml`) | see `Cargo.toml` `rust-version` | Building `vt-core` and `vt-py` |
| `maturin` | 1.7 | Build backend and `maturin develop` |
| `cargo-deny`, `cargo-llvm-cov` | latest | Dependency policy, Rust coverage |

Rust crates are listed in [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 11.

### 5.3 Optional extras

| Extra | Packages | Needed for |
|---|---|---|
| `dev` | `pytest`, `pytest-cov`, `hypothesis`, `jsonschema`, `ruff`, `mypy`, `pre-commit`, `maturin` | Development |
| `reference` | `ta-lib` | Only to regenerate stored indicator reference values |
| `binance` | `httpx`, `websockets` | Binance data fetcher (M2) and live paper feed (M5) |
| `tui` | `textual` | Terminal UI (M6) |

The web UI has its own `package.json` under `web/` and is not a Python dependency.

### 5.4 Rules

- `pandas` is not a dependency and must not be imported anywhere in `vector_trading/`.
- `numpy` must not be imported anywhere in `vector_trading/` (recursive kernels are Rust, [D-08](24_DECISIONS_AND_OPEN_QUESTIONS.md)). It may appear in tests only through a library that requires it.
- Adding a runtime dependency, Python or Rust, needs a decision record in [Spec 24](24_DECISIONS_AND_OPEN_QUESTIONS.md).

## 6. Configuration and file locations

| Item | Default | Override |
|---|---|---|
| Snapshot database | `./alpha.sqlite3` | `--database PATH` or env `VT_DATABASE` |
| Alpha directory | `./alphas` | `--alphas-dir PATH` or env `VT_ALPHAS_DIR` |
| User profiles directory | `./profiles` | `--profiles-dir PATH` or env `VT_PROFILES_DIR` |
| Default data panel | `./data/sample_crypto_panel.parquet` | `--data PATH` |
| Paper trading state database (M5) | `./paper.sqlite3` | `--state PATH` |

There is exactly one snapshot database location per invocation. Nothing is written to the home
directory by the core package.

## 7. Performance targets

These are the numbers that tests check. They replace any marketing-style claim. The Rust-specific
budgets are in [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 13; they are estimates until the
first measurement and are then replaced by the recorded baseline.

| Operation | Data size | Target on a 4-core laptop | Test |
|---|---|---|---|
| `import vector_trading` | - | under 0.5 s cold (does not load `_core`) | `tests/integration/test_perf.py` |
| `pbt version` | - | under 0.3 s | same |
| One backtest, end to end | the sample: 8 symbols x 4,320 hourly bars | under 1.0 s | same |
| Ledger only (`_core.run_backtest`) | the sample | under 50 ms | `crates/vt-core/benches` |
| Alpha evaluation only (tier-1 indicators) | the sample | under 100 ms | `tests/integration/test_perf.py` |
| Grid sweep | 50 combinations, same panel, `--jobs 4` | under 10 s | same |
| Paper recompute per bar (M5) | 8 symbols x lookback 500 | under 50 ms including the alpha | same |
| `pbt runs list --json` | 1,000 stored runs | under 1.0 s including interpreter start | same |

Performance tests are marked `@pytest.mark.perf` (Python) or are `criterion` benchmarks (Rust) and
run nightly, not on every pull request.

## 8. Acceptance checklist

- [ ] The directory layout in section 2 exists, with `__init__.py` files, module docstrings and the Rust workspace.
- [ ] `tests/test_architecture.py` fails when a Python module imports from a higher layer; the Rust architecture test fails when `vt-core` uses a higher module or a forbidden crate.
- [ ] `pip install -e .` (through maturin) installs only the core dependencies; `pip install -e ".[dev]"` adds the tools.
- [ ] `import vector_trading` does not import `typer`, `rich`, `httpx`, `websockets`, `textual` or load `_core`.
- [ ] Every extension point in section 4 has one worked example in the repository.
