# Spec 02: Architecture

| | |
|---|---|
| **Status** | Ready |
| **Milestone** | M0 (structure is frozen at the end of M0) |
| **Owner lane** | FND (Foundation) |
| **Related** | [03 Contracts](03_DATA_MODEL_AND_CONTRACTS.md), [19 Coding rules](19_CODING_RULES.md), [21 Team workflow](21_TEAM_WORKFLOW.md) |

---

## 1. Shape of the system

VectorTrading is one Python package with a layered structure. There is no server in the research
path. A command starts, does its work in-process, writes results to SQLite and Parquet, and exits.

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ Clients                                                                      │
│   pbt CLI (terminal, scripts, AI agents)      Web UI (M4, calls pbt --json)  │
└──────────────────────────────┬───────────────────────────────────────────────┘
                               │ in-process Python calls
┌──────────────────────────────▼───────────────────────────────────────────────┐
│ L6  cli/            command modules, JSON and table rendering                │
│     paper/ (M5)     bar buffer, paper loop, feeds, simulated broker          │
├──────────────────────────────────────────────────────────────────────────────┤
│ L5  optimize/       grid expansion, sweep runner, train/test split           │
│     store/          SnapshotStore (SQLite)                                   │
├──────────────────────────────────────────────────────────────────────────────┤
│ L4  engine/         backtest loop, fill model, metrics, comparison, check    │
├──────────────────────────────────────────────────────────────────────────────┤
│ L3  portfolio/      simulated account, reconciler, weight pipeline           │
│     risk/           RiskConfig, stops, circuit breakers                      │
├──────────────────────────────────────────────────────────────────────────────┤
│ L2  ta/             indicator and operator library                           │
│     data/           loader, validator, sample generator, fingerprint         │
├──────────────────────────────────────────────────────────────────────────────┤
│ L1  core/           Series, DataFrame, causality, registry, profile,         │
│                     calendar, instruments, schema                            │
├──────────────────────────────────────────────────────────────────────────────┤
│ L0  errors.py, core/types.py     exceptions, enums, plain dataclasses        │
└──────────────────────────────────────────────────────────────────────────────┘
```

### 1.1 The import rule

> A module may import only from its own package or from a **lower** layer.

- `core` never imports `ta`, `engine`, `cli`, or anything above it.
- `ta` never imports `portfolio` or `engine`.
- `engine` never imports `cli`, `optimize`, `store` or `paper`.
- `optimize` may import `store` (same layer, declared exception).
- `paper` may import `engine`, `portfolio`, `risk`, `data`, `store`.
- Network libraries (`httpx`, `websockets`) may be imported only in `data/sources/binance.py` and `paper/feeds/binance.py`.
- Nothing imports `cli`.

This rule is enforced by a test (`tests/test_architecture.py`, task `FND-07`). A pull request that
breaks it fails CI.

### 1.2 Why layers matter for the team

Each layer talks to the next one through a small, frozen contract ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md)).
Once the contracts are frozen at the end of M0, each lane can build against fakes of the layers
below it and does not wait for other lanes.

## 2. Repository layout

```
vector-trading/
├── pyproject.toml
├── README.md
├── setup.sh
├── specs/                        # this directory
├── alphas/                       # user and example alpha files (one alpha per file)
├── profiles/                     # user-defined market profile YAML files
├── experiments/                  # optimization config YAML files
├── data/                         # Parquet panels (only the sample is committed)
├── skills/vector-trading/        # agent skill
├── web/                          # Next.js app (M4)
├── tests/
│   ├── unit/<package>/test_<module>.py
│   ├── integration/
│   ├── golden/                   # stored expected outputs
│   ├── fixtures/                 # small data files and builders
│   └── test_architecture.py
└── vector_trading/
    ├── __init__.py               # public API re-exports only, no logic
    ├── errors.py                 # every exception class
    ├── version.py
    ├── core/
    │   ├── types.py              # enums and plain dataclasses
    │   ├── schema.py             # panel schema constants and validate_panel()
    │   ├── series.py             # Series
    │   ├── rolling.py            # Rolling and Ewm objects
    │   ├── dataframe.py          # DataFrame
    │   ├── causality.py          # phase guard, target_context()
    │   ├── progress.py           # ProgressEvent, CancelToken
    │   ├── registry.py           # register_alpha, get_alpha, discovery
    │   ├── import_check.py       # ast-based check of strategy files
    │   ├── profile.py            # MarketProfile, validation, loading
    │   ├── calendar.py           # trading days, sessions, bar times
    │   └── instruments.py        # per-symbol metadata, SymbolRules
    ├── profiles/                 # built-in profile YAML files (package data)
    │   └── binance_spot.yaml
    ├── ta/
    │   ├── __init__.py           # collects operators from the modules below
    │   ├── _registry.py          # @ta_op, @register_ta, operator metadata
    │   ├── _kernels.py           # loop kernels for recursive indicators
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
    │   ├── loader.py             # load_data()
    │   ├── validate.py           # validate and report
    │   ├── sample.py             # synthetic panel generator
    │   ├── fingerprint.py        # data fingerprint for reproducibility
    │   ├── catalog.py            # dataset catalog and .meta.json sidecars
    │   └── sources/
    │       └── binance.py        # BinanceClient: public klines and symbol filters (M2)
    ├── portfolio/
    │   ├── account.py            # Account protocol, AccountSnapshot
    │   ├── sim_account.py        # SimAccount, the only implementation in v1
    │   ├── weights.py            # weight pipeline
    │   └── reconciler.py
    ├── risk/
    │   ├── config.py             # RiskConfig
    │   ├── state.py              # RiskState
    │   ├── stops.py
    │   └── breakers.py
    ├── engine/
    │   ├── config.py             # BacktestConfig
    │   ├── backtest.py           # BacktestEngine, backtest()
    │   ├── fills.py              # fill price, fee, volume cap, size floors
    │   ├── metrics.py
    │   ├── result.py             # BacktestResult
    │   ├── compare.py            # raw vs managed vs benchmark
    │   ├── combine.py            # combine_alphas
    │   └── check.py              # prefix test, lookback measurement
    ├── optimize/
    │   ├── grid.py               # grid syntax, expansion, experiment files
    │   ├── constraint.py         # safe expression evaluator
    │   ├── split.py              # train/test split
    │   ├── overfit.py            # overfitting indicators
    │   └── runner.py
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
    ├── paper/                    # M5
    │   ├── buffer.py
    │   ├── feed.py               # BarFeed protocol, ReplayFeed
    │   ├── feeds/
    │   │   └── binance.py        # BinanceFeed (public market data)
    │   ├── broker.py             # Broker protocol
    │   ├── paper_broker.py       # simulated broker on SimAccount and engine.fills
    │   ├── checks.py             # order-level checks
    │   ├── engine.py             # PaperEngine
    │   ├── state.py
    │   └── brokers/              # later: custom brokers, one module each
    └── tui/                      # M6, optional
```

### 2.1 Notes on the current prototype

An early prototype exists in the repository. It differs from this layout in a few places. The task
board contains explicit migration tasks; nobody should "fix" these in passing.

| Prototype | Target | Task |
|---|---|---|
| `core/reconciler.py` | `portfolio/reconciler.py` | `ACC-05` |
| `engine/risk.py` | `risk/` package | `RSK-01` |
| `optimize/snapshots.py` | `store/snapshots.py` | `OPT-04` |
| `ta/ts.py` (one file) | five `ts_*.py` files | `TA-01` |
| `cli/main.py` (one file, 545 lines) | one module per command group | `CLI-01` |
| `server/app.py` (FastAPI) | removed from the core, see decision D-07 | `CLI-10` |
| Profile constants in `core/profile.py` | YAML files in `vector_trading/profiles/` | `PRF-03` |

## 3. Data flow of one backtest

```
 1. cli/cmd_backtest.py      parse flags, build BacktestConfig and RiskConfig
 2. data/loader.py           read Parquet, validate, sort, wrap as DataFrame
 3. core/registry.py         find the alpha, bind parameters
 4. engine/check.py          prefix test on a sample of bars (skipped with --no-check)
 5. alpha(df, **params)      one vectorized evaluation over the full panel  ─► raw weights
 6. engine/backtest.py       loop over bar times:
        a. fills.py              execute orders decided on the previous bar
        b. risk/stops.py         intrabar stop checks
        c. account               mark to market at the close, record equity
        d. risk/breakers.py      circuit breaker checks
        e. portfolio/weights.py  weight pipeline on this bar's raw weights
        f. portfolio/reconciler  target quantities ─► order intents for the next bar
 7. engine/metrics.py        metrics from the equity curve and the trade list
 8. store/snapshots.py       save the run record and artifacts
 9. cli/output.py            print a table, or one JSON document with --json
```

Step 5 is vectorized. Step 6 is a sequential loop because buying power and stops depend on
what happened on earlier bars. This is deliberate. Do not try to vectorize the ledger.

## 4. Extension points

New functionality is added through these points. Each one is designed so that a contributor creates
**a new file** instead of editing a shared file.

| To add | Do this | Shared file touched |
|---|---|---|
| An alpha | New file in `alphas/` with `@register_alpha` | none |
| A custom indicator in a strategy | `@register_ta` in the strategy file | none |
| A built-in indicator | Function with `@ta_op` in the right `ta/*.py` module | none (`ta/__init__.py` collects automatically) |
| A market or venue rules | New YAML in `vector_trading/profiles/` or `./profiles/` | none |
| A CLI command group | New `cli/cmd_<name>.py` exposing `app` | none (`cli/main.py` discovers `cmd_*.py`) |
| A metric | New function in `engine/metrics.py` registered in `METRICS` | `engine/metrics.py` (ENG lane only) |
| A data feed (later) | New class implementing `BarFeed` in `paper/feeds/<name>.py` | none |
| A custom broker (later) | New class implementing the `Broker` protocol in `paper/brokers/<name>.py` | none |
| A database migration | New numbered file in `store/migrations/` | none |

## 5. Dependencies

### 5.1 Runtime (core install)

| Package | Minimum | Used for |
|---|---|---|
| `python` | 3.11 | Language |
| `polars` | 1.0 | All table computation |
| `typer` | 0.12 | CLI |
| `rich` | 13.0 | Terminal tables |
| `pyyaml` | 6.0 | Profiles and experiment files |
| `numpy` | 1.26 | **Only** inside `ta/_kernels.py` for recursive indicators (decision D-08) |

The standard-library modules `sqlite3`, `zoneinfo`, `hashlib`, `contextvars`, `inspect`, `ast` cover
the rest.

### 5.2 Optional extras

| Extra | Packages | Needed for |
|---|---|---|
| `dev` | `pytest`, `pytest-cov`, `hypothesis`, `jsonschema`, `ruff`, `mypy`, `pre-commit` | Development |
| `reference` | `ta-lib` | Only to regenerate stored indicator reference values |
| `binance` | `httpx`, `websockets` | Binance data fetcher (M2) and live paper feed (M5) |
| `tui` | `textual` | Terminal UI (M6) |

The web UI has its own `package.json` under `web/` and is not a Python dependency.

### 5.3 Rules

- `pandas` is not a dependency and must not be imported anywhere in `vector_trading/`.
- `numpy` must not be imported outside `ta/_kernels.py` and tests.
- Adding a runtime dependency needs a decision record in [Spec 24](24_DECISIONS_AND_OPEN_QUESTIONS.md).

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

These are the numbers that tests check. They replace any marketing-style claim.

| Operation | Data size | Target on a 4-core laptop | Test |
|---|---|---|---|
| `import vector_trading` | - | under 1.5 s cold | `tests/integration/test_perf.py` |
| One backtest | the sample: 8 symbols x 4,320 hourly bars | under 1.5 s | same |
| Alpha evaluation only (tier-1 indicators) | the sample | under 100 ms | same |
| Grid sweep | 50 combinations, same panel | under 60 s single process | same |
| Paper recompute per bar (M5) | 8 symbols x lookback 500 | under 50 ms | same |
| `pbt runs list --json` | 1,000 stored runs | under 1.0 s including interpreter start | same |

Performance tests are marked `@pytest.mark.perf` and run nightly, not on every pull request.

## 8. Acceptance checklist

- [ ] The directory layout in section 2 exists, with `__init__.py` files and module docstrings.
- [ ] `tests/test_architecture.py` fails when a module imports from a higher layer.
- [ ] `pip install -e .` installs only the core dependencies; `pip install -e ".[dev]"` adds the tools.
- [ ] `import vector_trading` does not import `typer`, `rich`, `httpx`, `websockets` or `textual`.
- [ ] Every extension point in section 4 has one worked example in the repository.
