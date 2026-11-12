# Spec 23: Task Board

| | |
|---|---|
| **Status** | Living document. The project manager owns the list. |
| **How to use** | Pick a task whose dependencies are done, follow [Spec 21](21_TEAM_WORKFLOW.md), tick the box in the pull request that completes it. |
| **Related** | [22 Roadmap](22_ROADMAP_AND_MILESTONES.md), [21 Team workflow](21_TEAM_WORKFLOW.md), [19 Coding rules](19_CODING_RULES.md) |

---

## 1. How to read a task row

| Column | Meaning |
|---|---|
| Box | `[ ]` open, `[x]` done. Ticked only in the pull request that completes the task. |
| ID | Lane code and number. Used in branch names, commit scopes and `TODO(ID)` comments. |
| Task | What to build. The detail is in the spec section named in the lane header or in the row. |
| MS | Milestone (`M0` to `M6`). See [Spec 22](22_ROADMAP_AND_MILESTONES.md). |
| Size | `S` about half a day, `M` one to two days, `L` three to five days, for a developer who has read the spec. |
| Depends on | Tasks that must be done, or available as stubs with fakes, before this one starts. |
| Files | What the task may change. Paths are under `vector_trading/` unless they start with another top-level directory. The matching test file is always included. |
| Done when | The check that closes the task. "Spec NN §k" means the items of that acceptance checklist that concern this task. |

All paths and names follow [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md).

### 1.0 Language split (decision D-39)

Simulation is Rust, alphas and orchestration are Python ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md)).
In the **Files** column, paths starting with `crates/` are Rust and are shown in full; other paths are
Python under `vector_trading/`. A task that touches both lists both. Rust tasks are estimated with
the same sizes; expect a premium of 20 to 30% until the binding conventions exist
(after `RS-02` to `RS-06`), and the PM re-estimates after M0.

### 1.1 Notes on the existing prototype

The repository contains an early prototype of several modules. Task `FND-11` audits it against
these specs and records, per module, whether to refactor or rewrite. Until then, treat prototype
code as a draft: the spec is right where they differ.

### 1.2 Task card template

Copy this into the tracker for each task. It is also the brief for an AI developer
([Spec 21](21_TEAM_WORKFLOW.md), section 9.2).

```text
ID / Title:
Milestone / Size:
Spec:            specs/<file>, section <n>
Owned files:
Depends on:
Done when:
Acceptance items covered:
Out of scope:
Notes / decisions:
```

---

## 2. Lane FND: Foundation

Specs: [02](02_ARCHITECTURE.md), [03](03_DATA_MODEL_AND_CONTRACTS.md), [19](19_CODING_RULES.md).
Everything else waits for this lane (and the Rust workspace of lane RS). Keep it short and finish it first. `FND-01` is done; the switch of the build backend to `maturin` belongs to `RS-02`.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [x] | FND-01 | Repository hygiene: `pyproject.toml` (Python 3.11+, Polars 1.0+, extras `dev`, `reference`, `binance` (httpx, websockets), `tui`, ruff and mypy config), `Makefile` with `make check`, pre-commit, `.gitignore`, CODEOWNERS from Spec 21 §3, pull request template | M0 | S | Q-01, Q-02 | `pyproject.toml`, `Makefile`, `.pre-commit-config.yaml`, `.github/` | `make check` runs format, lint, types, tests; `pip install -e .` installs only core dependencies |
| [ ] | FND-02 | CI pipeline: jobs `lint`, `types`, `test` (3.11, 3.12), `contracts`, coverage gates, nightly job skeleton | M0 | M | FND-01 | `.github/workflows/` | Spec 20 §9 jobs exist and run on a pull request |
| [ ] | FND-03 | Package skeleton: every Python package and module of Spec 02 §2 with a module docstring, `__all__`, signatures and `NotImplementedError` bodies; the Rust modules of Spec 25 §4 as empty files with `//!` docs | M0 | M | FND-01, RS-01 | all `__init__.py`, empty module files, `crates/vt-core/src/**` stubs | Spec 02 §8 item 1; `import vector_trading` works; `cargo build` works |
| [ ] | FND-04 | Exception tree (including `CancelledError`) in Python, and `VtError` / `ErrorKind` in Rust | M0 | S | FND-03 | `errors.py`, `crates/vt-core/src/error.rs` | Spec 03 §9 tree exists; each class has a test; `ProfileValidationError.problems` works; Rust kinds map 1:1 (Spec 25 §8) |
| [ ] | FND-05 | Domain types: Rust enums and structs with `serde`, Python mirrors, `approx_equal`, constants (`BPS`) | M0 | M | FND-03 | `core/types.py`, `crates/vt-core/src/types.rs` | Spec 03 §5 classes exist in both languages with validation tests; enum contract test (after `RS-05`) |
| [ ] | FND-06 | Panel schema constants (Python and Rust) and the `validate_panel` signature | M0 | S | FND-03 | `core/schema.py`, `crates/vt-core/src/schema.rs` | Column constants exist and agree; a grep test forbids panel column literals elsewhere |
| [ ] | FND-07 | Architecture tests: Python layer import rule, pandas and NumPy bans, network libraries only in the two Binance modules, no heavy imports and no `_core` load at package import, no `print` | M0 | S | FND-03 | `tests/test_architecture.py` | Each rule fails on a deliberately bad sample module and passes on the tree (the Rust architecture test is `RS-01`) |
| [ ] | FND-08 | Public API exports and the stored-list test | M0 | S | FND-03 | `__init__.py`, `tests/unit/test_public_api.py` | Spec 03 §8 list equals `__all__` |
| [ ] | FND-09 | Contract freeze: `Account` trait, `MarketProfile`, `RiskConfig`, `BacktestConfig`, `BacktestResult`, `AlphaSpec`, `CheckReport` as typed definitions without logic, `to_dict` / `from_dict` signatures, and the `_core` function signatures of Spec 25 §6 as Rust stubs. Review meeting with all lane leads, then freeze. | M0 | M | FND-05, RS-03, RS-05 | definitions only, in the modules named by Spec 03 §7 and Spec 25 §6 | All lane leads approve; Spec 03 and Spec 25 §6 marked "Frozen" with the date |
| [ ] | FND-10 | Shared test fixtures and fakes: panel builders, `FakeAccount`, `FixedClock`, test profiles, `clean_registries`, a deliberately leaky alpha in `tests/fixtures/alphas/leaky.py` | M0 | M | FND-05, FND-09 | `tests/conftest.py`, `tests/fixtures/` | Spec 20 §7 fixtures exist with a README |
| [x] | FND-11 | Prototype audit: for each existing module, write "refactor" or "rewrite" and the gaps against its spec, as a comment on the matching tasks | M0 | S | - | `specs/acceptance/prototype_audit.md` | Every prototype module has a verdict; answers Q-14 |
| [x] | FND-12 | Agent instruction file at the repository root pointing to Specs 03, 19, 21 and the brief template | M0 | S | - | repository root instruction file | Spec 21 §12 item 3 |
| [ ] | FND-13 | `ProgressEvent`, `ProgressCallback` and `CancelToken` (`check`, `wait`, thread-safe `cancel`) wrapping `_core.CancelFlag` | M0 | S | FND-03, FND-04, RS-06 | `core/progress.py`, `tests/unit/core/test_progress.py` | Spec 03 §5.1; `wait()` returns at once when cancelled; `check()` raises `CancelledError`; Rust sees the flag without the GIL |

## 2A. Lane RS: Rust Workspace and Binding

Spec: [25](25_RUST_CORE_AND_PYTHON_BINDING.md). This lane makes the Rust core buildable, importable
and safe to call from Python. It runs in parallel with `FND-03` to `FND-08` and must finish its M0
tasks before the contract freeze. After that, every lane delivers its own Rust modules.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | RS-01 | Cargo workspace (`vt-core`, `vt-py`), pinned toolchain, `rustfmt` and `clippy` configuration with the denied lints of Spec 25 §5, `deny.toml`, the Rust architecture test (no PyO3, network, database crates in `vt-core`; no `std::fs`, `std::env`, `SystemTime`, `Instant` outside tests; module layering), CI job `rust` | M0 | S | FND-01 | `Cargo.toml`, `rust-toolchain.toml`, `deny.toml`, `crates/vt-core/Cargo.toml`, `crates/vt-core/src/lib.rs`, `crates/vt-core/tests/architecture.rs`, `.github/workflows/` (rust job, via FND-02) | `cargo fmt --check`, `clippy -D warnings`, `cargo test`, `cargo deny check` pass; the architecture test fails on a deliberately bad sample |
| [ ] | RS-02 | `vt-py` crate, `maturin` as build backend (mixed layout), module `vector_trading._core` with `version()`, lazy import from Python, `ConfigError` with an install hint when the extension is missing, CI job `build` | M0 | M | RS-01 | `crates/vt-py/**`, `pyproject.toml` (build backend part), `vector_trading/core/_native.py` | Spec 25 §15 items 1, 8; `maturin develop` then `python -c "import vector_trading._core as c; print(c.version())"` works; `import vector_trading` does not load `_core` |
| [ ] | RS-03 | **Frame exchange spike and decision record.** Round trip a 1-million-row panel through `pyo3-polars`; prove zero copy (buffer address or timing); release the GIL and run two ledger-like calls in two threads; test the minimum and latest Python Polars against the pinned Rust Polars; decide `abi3` or per-version wheels; write the findings into Spec 25 §7 and §11 and `docs/` | M0 | M | RS-02 | `crates/vt-py/src/frames.rs`, `tests/unit/test_core_frames.py`, `docs/rust_binding_notes.md` | Spec 25 §15 items 5, 6; Q-16 and Q-17 answered with evidence; risk R-12 updated |
| [ ] | RS-04 | `VtError` to Python exception mapping (all kinds of Spec 25 §8, `.details`, `.problems`), panic guard to `InternalError`, a test hook that panics | M0 | M | FND-04, RS-02 | `crates/vt-py/src/errors.rs`, `tests/unit/test_core_errors.py` | Spec 25 §15 item 7; every `ErrorKind` has a test; messages keep the three-part form |
| [ ] | RS-05 | Rust enums, structs and config definitions with `serde` (types, `RiskConfig`, `BacktestConfig`, `MarketProfile` shells), `_core.defaults()`, dict parsing with unknown-key hints, and the contract tests that compare enums, defaults and column names with the Python mirrors | M0 | M | FND-05, RS-02 | `crates/vt-core/src/{types,schema}.rs` (with FND), `crates/vt-py/src/types.rs`, `tests/unit/test_core_contract.py` | Spec 25 §9 table; the contract test fails when a value differs in one language |
| [ ] | RS-06 | `CancelFlag` (atomic, read without the GIL), progress callback plumbing with the cadence of Spec 25 §10, `py.allow_threads` conventions and a test helper that proves GIL release | M0 | S | RS-02 | `crates/vt-py/src/runtime.rs`, `tests/unit/test_core_runtime.py` | Spec 25 §10; cancel returns within 2 s in a Rust loop test; progress is called at most 100 times per run |
| [ ] | RS-07 | Deterministic helpers: seeded PRNG (`rng.rs`), `libm` wrappers, canonical ordering helpers, the determinism test harness (byte-identical outputs, thread-count invariance) used by later lanes | M1 | S | RS-01 | `crates/vt-core/src/rng.rs`, `crates/vt-core/tests/determinism.rs` | Spec 25 §5 determinism rows; PRNG has fixed expected values on a stored seed |
| [ ] | RS-08 | Packaging and release: `maturin` wheels for the platforms of Q-16 in CI, sdist, wheel smoke test in a clean environment, `setup.sh` toolchain check hooks, release notes template | M3 | M | RS-03, DOC-01 | `.github/workflows/` (release), `docs/releasing.md` (Rust part) | Spec 25 §11; a clean machine installs the wheel without a Rust toolchain and runs `pbt backtest` |

## 3. Lane SER: Series and DataFrame

Spec: [04](04_SERIES_AND_DATAFRAME_API.md). `SER-01` to `SER-03` share `core/series.py`: give them
to one developer in sequence. `SER-04`, `SER-05`, `SER-06` are separate files and can run in
parallel with them.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | SER-01 | `Series` core: parent alignment, `_eval`, NaN and infinity to null, combining rules, arithmetic, comparison and logic operators, type rules | M1 | L | FND-09 | `core/series.py` | Spec 04 §2, §4, §5, §6.1 with two-symbol tests |
| [ ] | SER-02 | Element-wise methods | M1 | M | SER-01 | `core/series.py` | Spec 04 §6.2 |
| [ ] | SER-03 | Time-axis methods: `shift`, `diff`, `pct_change`, `ffill`, `bfill`, cumulative methods | M1 | M | SER-01, SER-06 | `core/series.py` | Spec 04 §6.3 first table; per-symbol isolation tests |
| [ ] | SER-04 | `Rolling` and `Ewm` objects | M1 | M | SER-01 | `core/rolling.py` | Spec 04 §6.3 rolling and ewm methods; `min_periods` behaviour |
| [ ] | SER-05 | `DataFrame`: column access with adjusted and raw prices, assignment on a per-call copy, properties, `slice_time`, `last_n_bars` | M1 | M | SER-01 | `core/dataframe.py` | Spec 04 §7; Spec 03 §1.4 price rules |
| [ ] | SER-06 | Causality guard with `contextvars`; `target_context`; `in_alpha_eval` | M1 | S | FND-04 | `core/causality.py` | Spec 04 §9; thread-safety test |
| [ ] | SER-07 | Blocked operations with advice messages; `__array__` guard; inspection methods blocked during alpha evaluation | M1 | S | SER-02, SER-05 | `core/series.py`, `core/dataframe.py` | Spec 04 §8 table, every row tested |
| [ ] | SER-08 | Docstring examples for every method, checked as doctests | M2 | S | SER-07 | `core/series.py`, `core/rolling.py`, `core/dataframe.py` | Doctests run in CI |

## 4. Lane TA: Operators

Spec: [05](05_TA_OPERATOR_CATALOG.md). After `TA-01` and `TA-02`, each module file is an independent
task. Up to six developers can work here at once.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | TA-01 | Operator registry: `@ta_op` metadata, `@register_ta` with prefix and collision rules, automatic collection in `ta/__init__.py`; split the prototype's single file into the module files | M1 | M | SER-01 | `ta/_registry.py`, `ta/__init__.py` | Spec 05 §3, §8; `ta.__all__` built automatically |
| [ ] | TA-02 | Operator test harness: helpers for the six test rules; script that writes reference values using TA-Lib | M1 | M | TA-01, FND-10 | `tests/unit/ta/harness.py`, `scripts/make_ta_reference.py`, `tests/golden/ta/` | One operator tested end to end with the harness |
| [ ] | TA-03 | Tier 1 trend operators | M1 | M | TA-02, SER-04 | `ta/ts_trend.py` | Spec 05 §4.1, six rules each |
| [ ] | TA-04 | Tier 1 momentum operators | M1 | L | TA-02, SER-04 | `ta/ts_momentum.py` | Spec 05 §4.2 |
| [ ] | TA-05 | Tier 1 volatility operators | M1 | S | TA-02, SER-04 | `ta/ts_volatility.py` | Spec 05 §4.3 |
| [ ] | TA-06 | Tier 1 volume operators | M1 | M | TA-02, SER-04 | `ta/ts_volume.py` | Spec 05 §4.4 |
| [ ] | TA-07 | Tier 1 statistics operators | M1 | M | TA-02, SER-04 | `ta/ts_stats.py` | Spec 05 §4.5 |
| [ ] | TA-08 | Tier 1 cross-sectional operators | M1 | M | TA-02 | `ta/cs.py` | Spec 05 §4.6 including the null rule and deterministic ties |
| [ ] | TA-09 | Tier 1 transforms and utilities: `tf_*`, `ref`, `if_else`, `ts_latch` | M1 | M | TA-02 | `ta/tf.py`, `ta/util.py` | Spec 05 §4.7, §4.8 |
| [ ] | TA-10 | Rust loop-kernel infrastructure and recursive operators: `kama`, `supertrend`, `psar`, `heikin_ashi` kernels in `vt-core`, bound through `_core.kernels`, with the Python wrappers | M2 | L | TA-03, RS-03 | `crates/vt-core/src/kernels/*.rs` (not `mod.rs`), `crates/vt-py/src/kernels.rs` (with RS), `ta/_kernels.py`, wrappers in their `ta/*.py` modules (coordinated with TA-11) | Spec 05 §7; each kernel matches its slow reference in a `proptest`; no NumPy anywhere |
| [ ] | TA-11 | Tier 2 trend operators (non-recursive) | M2 | M | TA-03 | `ta/ts_trend.py` | Spec 05 §5 row 1 |
| [ ] | TA-12 | Tier 2 momentum operators | M2 | L | TA-04 | `ta/ts_momentum.py` | Spec 05 §5 row 2 |
| [ ] | TA-13 | Tier 2 volatility and volume operators, `session_start`, anchored VWAP | M2 | M | TA-05, TA-06, PRF-02 | `ta/ts_volatility.py`, `ta/ts_volume.py` | Spec 05 §5 rows 3 and 4 |
| [ ] | TA-14 | Tier 2 statistics operators and `cs_neutralize` | M2 | M | TA-07, TA-08 | `ta/ts_stats.py`, `ta/cs.py` | Spec 05 §5 rows 5 and 6 |
| [ ] | TA-15 | Tier 2 candlestick patterns (14) | M2 | M | TA-02, Q-06 | `ta/cdl.py` | Spec 05 §5 last row |
| [ ] | TA-16 | Tier 3 backlog, split into one task per group when requested | M6 | L | TA-10 | `ta/` | Spec 05 §6, per group |

## 5. Lane PRF: Profiles and Calendar

Spec: [07](07_MARKET_PROFILES.md).

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | PRF-01 | `MarketProfile` (Rust struct, Python dataclass) with all fields, validation collecting every problem, unknown-key hint, stable `to_dict`, `_core.validate_profile` | M1 | M | FND-09 | `crates/vt-core/src/profile.rs`, `core/profile.py` | Spec 07 §2, §3 |
| [ ] | PRF-02 | `TradingCalendar` in Rust: trading days, sessions, bar start, daily bar end; the Python wrapper | M1 | S | PRF-01 | `crates/vt-core/src/calendar.rs`, `core/calendar.py` | Spec 07 §4; the worked examples as tests |
| [ ] | PRF-03 | Built-in `binance_spot` YAML, loading from package data in Python, `get_profile`, `list_profiles`, user directory override, `extends` (the merged dict is validated by Rust) | M1 | M | PRF-01 | `profiles/binance_spot.yaml`, `core/profile.py` (loader part) | Spec 07 §5, §6 |
| [ ] | PRF-04 | Calendar edge-case tests: weekday session profile, holiday, year boundary, 24x7 profile, intraday bar start | M1 | S | PRF-02 | `crates/vt-core/tests/calendar_edges.rs`, `tests/unit/core/test_calendar_edges.py` | Spec 07 §8 calendar items |
| [ ] | PRF-05 | Instruments table loader (Python), `TradingRules` and `SymbolRules` with profile fallback (Rust) | M1 | S | FND-06, PRF-01 | `crates/vt-core/src/rules.rs`, `core/instruments.py` | Spec 03 §2; Spec 08 §2 |
| [ ] | PRF-06 | CLI group `profiles`: list, show, validate, init, calendar | M1 | M | PRF-03, CLI-01, CLI-13 | `cli/cmd_profiles.py` | Spec 07 §7; JSON validated against schemas |
| [ ] | PRF-07 | Remove prototype profile constants and the other-market and mandate-variant YAML files in the repository `profiles/` directory; keep one custom example (`binance_spot_longshort.yaml`) | M1 | S | PRF-03, RSK-01 | `core/profile.py`, repository `profiles/` | No `position_mode` or removed field in any profile; examples still run |
| [ ] | PRF-08 | **Human task.** Verify every value of `binance_spot` against the venue's documentation and record source and date in the YAML | M1 | S | PRF-03, Q-03 | `profiles/binance_spot.yaml` | Spec 07 §5.3 table fully checked and signed in `specs/acceptance/` |

## 6. Lane ACC: Simulated Account and Reconciler

Spec: [08](08_SIMULATED_ACCOUNT_AND_RECONCILER.md). `ACC-02` and `ACC-04` are separate files and can
run in parallel once `ACC-01` is done.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | ACC-01 | `Account` trait, `AccountSnapshot` construction helper, shared behaviour test suite that any implementation must pass | M1 | M | FND-09 | `crates/vt-core/src/account.rs`, `crates/vt-core/tests/account_suite.rs` | Suite runs against a fake account |
| [ ] | ACC-02 | `SimAccount`: cash, signed positions at average cost, fees, realized PnL, buying power (`max_open_qty`), snapshot | M1 | M | ACC-01, PRF-05 | `crates/vt-core/src/sim_account.rs` | Spec 08 §3; example E10; passes the shared suite |
| [ ] | ACC-03 | `round_toward_zero` and `ReconcileConfig` | M1 | S | FND-05 | `crates/vt-core/src/reconciler.rs` (top part) | Spec 08 §4.3 with property test |
| [ ] | ACC-04 | Reconciler algorithm with `SymbolRules`, and `_core.reconcile` | M1 | M | ACC-01, ACC-03, PRF-05 | `crates/vt-core/src/reconciler.rs`, `crates/vt-py/src/reconcile.rs` (with RS) | Spec 08 §4; examples E1 to E9 |
| [ ] | ACC-05 | Remove the prototype Python reconciler module and its imports; port its useful tests to the worked examples | M1 | S | ACC-04 | `core/reconciler.py` (delete), tests | No import of the old path remains |
| [ ] | ACC-10 | Property tests for `SimAccount` with the reconciler (`proptest`) | M2 | M | ACC-02, ACC-04 | `crates/vt-core/tests/properties_account.rs` | Spec 08 §6 property and mirror items |

## 7. Lane RSK: Risk and Weight Pipeline

Spec: [09](09_RISK_AND_WEIGHT_PIPELINE.md).

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | RSK-01 | `RiskConfig` (Rust struct with validation, Python dataclass mirror, YAML loading in Python); remove the prototype risk module | M1 | M | FND-09, PRF-01 | `crates/vt-core/src/risk/config.rs`, `risk/config.py`, `engine/risk.py` (delete) | Spec 09 §2 |
| [ ] | RSK-02 | Weight pipeline steps 0, 3, 4, 7 (sanitize, position mode, asset cap, gross limit) with rule codes, and `_core.apply_weight_pipeline` | M1 | M | RSK-01 | `crates/vt-core/src/weights.rs` | Spec 09 §3; examples W1 to W3 |
| [ ] | RSK-03 | Pipeline steps 5 and 6 (sector cap, balance) | M2 | S | RSK-02, PRF-05 | `crates/vt-core/src/weights.rs` | Examples W4, W5 |
| [ ] | RSK-04 | `RiskState` with serialization (`serde`) | M1 | S | FND-05 | `crates/vt-core/src/risk/state.rs` | Spec 09 §6; round trip test |
| [ ] | RSK-05 | Stops: reference prices, levels, triggers, both execution models, time stop | M2 | L | RSK-04 | `crates/vt-core/src/risk/stops.rs` | Spec 09 §4.1 to §4.3; examples W6, W7; symmetry test |
| [ ] | RSK-06 | Re-entry block and pipeline step 1 | M2 | M | RSK-05, RSK-02 | `crates/vt-core/src/risk/stops.rs`, `crates/vt-core/src/weights.rs` | Spec 09 §4.5; example W8 |
| [ ] | RSK-07 | Circuit breakers and pipeline step 2 | M2 | M | RSK-04, RSK-02 | `crates/vt-core/src/risk/breakers.rs`, `crates/vt-core/src/weights.rs` | Spec 09 §5; example W9 |
| [ ] | RSK-09 | Property tests for the pipeline (`proptest`) | M2 | S | RSK-03 | `crates/vt-core/tests/properties_weights.rs` | Spec 09 §10 items 3 to 5 |

`RSK-03`, `RSK-06` and `RSK-07` all touch `crates/vt-core/src/weights.rs`: schedule them in sequence or
give them to one developer.

## 8. Lane ENG: Backtest Engine and Checker

Specs: [10](10_BACKTEST_ENGINE.md), [06](06_CAUSALITY_AND_PARITY.md). `ENG-02`, `ENG-04`, `ENG-05`
and `ENG-09` are independent files and can start as soon as the contracts are frozen.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | ENG-01 | `BacktestConfig` (Rust validation and defaults, Python dataclass mirror) | M1 | S | FND-09 | `crates/vt-core/src/sim/config.rs`, `engine/config.py` | Spec 10 §3 |
| [ ] | ENG-02 | Fill model: reference price, slippage, fee, volume cap, size floors, affordability, missing bar | M1 | M | PRF-05, ACC-01 | `crates/vt-core/src/sim/fills.rs` | Spec 10 §4.3 |
| [ ] | ENG-03 | Rust `Simulator::step` and the ledger loop with `SimAccount`: preparation into flat arrays, open and close fills, mark to market, decide; `_core.run_backtest` and `LedgerOutput`; the Python wrapper (alpha evaluation, output validation, frame hand-over) | M1 | L | ENG-01, ENG-02, ACC-04, RSK-02, REG-01, SER-05, RS-03, RS-06 | `crates/vt-core/src/sim/{step,ledger}.rs`, `crates/vt-py/src/backtest.rs` (with RS), `engine/backtest.py` | Spec 10 §4.1, §4.2 steps 1, 3, 4, 6; §10 items 1 to 4; Spec 25 §15 items 6, 9 |
| [ ] | ENG-04 | Metrics and the `METRICS` registry (Rust), `_core.compute_metrics` and `metrics_registry` | M1 | M | FND-05 | `crates/vt-core/src/metrics.rs`, `engine/metrics.py` | Spec 10 §5 on a hand-computed fixture, including `None` cases |
| [ ] | ENG-05 | Rust result tables and diagnostics; Python `BacktestResult` with summary and the assumptions block, `to_dict`, `to_parquet` | M1 | M | FND-09 | `crates/vt-core/src/sim/result.rs`, `engine/result.py` | Spec 10 §6 |
| [ ] | ENG-08 | Loop integration of stops and breakers | M2 | M | ENG-03, RSK-05, RSK-07 | `crates/vt-core/src/sim/step.rs` | Spec 10 §4.2 steps 2, 5 |
| [ ] | ENG-09 | Prefix test: sampling, comparison, mismatch report | M1 | M | SER-05, REG-01 | `engine/check.py` | Spec 06 §3 |
| [ ] | ENG-10 | Lookback measurement and `CheckReport` | M2 | M | ENG-09 | `engine/check.py` | Spec 06 §4, §7 |
| [ ] | ENG-11 | Pre-check inside `backtest` and `optimize` (Python); `checked` flag in results | M1 | S | ENG-03, ENG-09 | `engine/backtest.py` | Spec 06 §10 items 6, 7 |
| [ ] | ENG-12 | `compare()` and `ComparisonResult` with benchmarks | M2 | M | ENG-03, RSK-01 | `engine/compare.py` | Spec 09 §7 |
| [ ] | ENG-13 | Positions frame recording and its invariant test | M2 | S | ENG-03 | `crates/vt-core/src/sim/result.rs`, `engine/result.py` | Spec 03 §4 |
| [ ] | ENG-14 | **Human-checked.** Golden scenarios with written arithmetic: basic (M1), shorts, stops (M2); determinism test; read by `cargo test` and `pytest` | M1 | L | ENG-03, RS-07 | `tests/golden/backtest_*/`, `crates/vt-core/tests/golden.rs`, `tests/integration/test_golden_backtest.py` | Spec 10 §9; a second person verified the arithmetic; both suites pass on the same files |
| [ ] | ENG-15 | `combine_alphas` | M2 | S | REG-01, TA-08 | `engine/combine.py` | Spec 10 §7 |

`ENG-03`, `ENG-08`, `ENG-13` share `crates/vt-core/src/sim/` and `ENG-03`, `ENG-11` share `engine/backtest.py`: one owner per file, in sequence.

## 9. Lane REG: Registry and Alphas

Spec: [11](11_ALPHA_REGISTRY_AND_PLAYBOOK.md).

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | REG-01 | `register_alpha`, `AlphaSpec`, `ParamSpec`, `bind` with type coercion, `get_alpha`, `list_alphas`, error cases | M1 | M | FND-09 | `core/registry.py` | Spec 11 §2 |
| [ ] | REG-02 | Discovery: `discover_alphas`, `load_strategy_file`, sibling discovery, source hash, broken-file handling | M1 | M | REG-01 | `core/registry.py` | Spec 11 §3 |
| [ ] | REG-03 | Import check with `ast`; `--unsafe-imports` path | M1 | M | REG-02 | `core/import_check.py` | Spec 11 §4 |
| [ ] | REG-04 | CLI group `alphas`: list, show, new (template), lint | M1 | M | REG-02, CLI-01, CLI-13 | `cli/cmd_alphas.py` | Spec 11 §6 |
| [ ] | REG-05 | Playbook batch 1: `sample_momentum`, `trend_atr`, `cs_momentum`, each with a test | M1 | M | TA-03, TA-05, TA-08, TA-09 | `alphas/` (three files) | Each runs in a backtest and passes the prefix test |
| [ ] | REG-06 | Playbook batch 2: `quantile_reversion`, `liquidity_reversal`, `relative_strength`, `iqr_breakout`, `blend_momentum_reversal` | M2 | M | REG-05, TA-06, ENG-10 | `alphas/` (five files) | Spec 11 §7 item 6 |
| [ ] | REG-07 | Migrate or remove prototype alpha files so that file name equals alpha name | M1 | S | REG-02 | `alphas/` | One alpha per file, names match |
| [ ] | REG-08 | Alpha authoring guide for people (short) | M2 | S | REG-06 | `docs/writing_alphas.md` | Covers Spec 11 §1 and Spec 06 §5 with runnable examples |

## 10. Lane OPT: Optimization and Snapshot Store

Spec: [12](12_OPTIMIZATION_AND_SNAPSHOTS.md). The store tasks (`OPT-01` to `OPT-04`) are needed in
M1 so single backtests can be saved.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | OPT-01 | Store foundation: migration runner, `0001_init.sql`, WAL mode, detection of a prototype-format database | M1 | M | FND-04 | `store/snapshots.py`, `store/migrations/` | Spec 12 §5.1, §5.3, §5.5 |
| [ ] | OPT-02 | `save_backtest`, `get_run` with prefix lookup, `list_runs`, artifacts as compressed Parquet | M1 | M | OPT-01, ENG-05 | `store/snapshots.py` | Spec 12 §5.4 for single runs |
| [ ] | OPT-03 | `config_hash` canonical form and reuse lookup | M1 | S | OPT-02, DAT-04 | `store/hashing.py` | Spec 12 §5.2; one-byte data change alters the hash |
| [ ] | OPT-04 | Remove the prototype snapshot module and update imports | M1 | S | OPT-02 | `optimize/snapshots.py` (delete) | No import of the old path remains |
| [ ] | OPT-05 | Grid parsing, expansion, `max_combos` (Rust); experiment file loader (Python) | M3 | M | REG-01, RS-02 | `crates/vt-core/src/optimize/grid.rs`, `optimize/grid.py` | Spec 12 §2.1, §2.3, §2.4 |
| [ ] | OPT-06 | Constraint evaluator (hand-written parser in Rust) | M3 | S | RS-02 | `crates/vt-core/src/optimize/constraint.rs` | Spec 12 §2.2 |
| [ ] | OPT-07 | Train/test split (Rust) and `_core.run_split` | M3 | S | ENG-03 | `crates/vt-core/src/optimize/split.rs` | Spec 12 §3 |
| [ ] | OPT-08 | Sweep runner: Python orchestration (alpha evaluation, ledger calls, error capture, progress callback, top-k artifacts) and Rust ranking with eligibility | M3 | L | OPT-05, OPT-06, OPT-07, ENG-11 | `optimize/runner.py`, `crates/vt-core/src/optimize/rank.rs` | Spec 12 §4 |
| [ ] | OPT-09 | Overfitting indicators (Rust) | M3 | S | OPT-08 | `crates/vt-core/src/optimize/overfit.rs` | Spec 12 §3.1 |
| [ ] | OPT-10 | `save_optimization`, `save_comparison`, `list_steps`, `delete_run`; atomicity test | M3 | M | OPT-02, OPT-08 | `store/snapshots.py` | Spec 12 §5.4; §7 item 9 |
| [ ] | OPT-11 | Parallel execution with `jobs` on threads (GIL released) | M3 | M | OPT-08, RS-06 | `optimize/runner.py` | Same result object for `jobs=1` and `jobs=4`; two threads run ledgers concurrently |
| [ ] | OPT-12 | Backlog: walk-forward analysis, deflated Sharpe ratio | M6 | L | OPT-09 | `optimize/` | Design note first |

## 11. Lane CLI: Command Line

Spec: [13](13_CLI.md). Every command task includes its Markdown output (the default) and its `--json` schema ([Spec 13](13_CLI.md), section 6). The command groups for profiles, alphas and data are owned by their feature
lanes (`PRF-06`, `REG-04`, `DAT-07`); this lane provides the framework and the run commands.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | CLI-01 | CLI framework: discovery of `cmd_*.py` in `main.py`; `output.py` with Markdown-by-default `emit`, the JSON envelope, `fail`, exit codes (including 4), consoles; global options; `version` | M1 | M | FND-04 | `cli/main.py`, `cli/output.py`, `cli/cmd_misc.py` | Spec 13 §3.1 to §3.4, §7 |
| [ ] | CLI-02 | Shared run-flag resolution: alpha or strategy, data, profile, `--set`, period | M1 | M | CLI-01, REG-02, PRF-03, DAT-01 | `cli/common.py` | Spec 13 §4.1 |
| [ ] | CLI-03 | `backtest` command with human and JSON output, save and reuse | M1 | M | CLI-02, ENG-03, ENG-05, OPT-02, CLI-13 | `cli/cmd_backtest.py` | Spec 13 §4.2 without compare flags |
| [ ] | CLI-04 | `check` command | M2 | S | CLI-02, ENG-10 | `cli/cmd_check.py` | Spec 06 §8 |
| [ ] | CLI-05 | NDJSON event stream in `output.py`; progress for `backtest` and `optimize` | M3 | S | CLI-01 | `cli/output.py` | Spec 13 §3.5 |
| [ ] | CLI-06 | `optimize` command | M3 | M | CLI-02, OPT-08, OPT-10 | `cli/cmd_optimize.py` | Spec 13 §4.4 |
| [ ] | CLI-07 | `runs` group: list, show, export, delete | M3 | M | CLI-01, OPT-10 | `cli/cmd_runs.py` | Spec 13 §4.5 |
| [ ] | CLI-08 | `ta list` and `metrics list` | M2 | S | CLI-01, TA-01, ENG-04 | `cli/cmd_misc.py` | Spec 13 §2 |
| [ ] | CLI-09 | JSON Schema files for every `v1` schema and the validation test harness | M3 | M | CLI-03 | `cli/schemas/`, `tests/integration/test_json_schemas.py` | Spec 13 §5; every command's output validates |
| [ ] | CLI-10 | Remove the prototype `serve` command, the server package, the `history` alias and their dependencies and tests | M1 | S | CLI-01 | `server/` (delete), `tests/test_server.py` (delete), `pyproject.toml` via FND | Spec 13 §9 item 7 |
| [ ] | CLI-11 | Error-path tests: one per error class, checking exit code and `error.code` | M2 | S | CLI-03 | `tests/integration/test_cli_errors.py` | Spec 13 §3.4 table covered |
| [ ] | CLI-12 | `backtest --compare`, `--benchmark`, risk override flags, `--combine` | M2 | S | CLI-03, ENG-12, ENG-15 | `cli/cmd_backtest.py` | Spec 13 §4.2 complete |
| [ ] | CLI-13 | Markdown rendering helpers: headings, tables (alignment, `|` escaping, equal cell counts), record tables, warning blocks, code blocks, number and datetime formatting | M1 | S | FND-04 | `cli/markdown.py`, `tests/unit/cli/test_markdown.py` | Spec 13 §6; golden tests; no colour codes in output |
| [ ] | CLI-14 | Signal handling: SIGINT and SIGTERM set a `CancelToken`, second Ctrl-C exits at once, `cancelled` NDJSON event, exit code 4 and `CANCELLED` error code, stderr progress bar (terminal only) | M2 | S | CLI-01, FND-13 | `cli/signals.py`, `cli/output.py` (progress part), `tests/unit/cli/test_signals.py` | Spec 13 §3.4, §3.5, §3.6; a subprocess test sends SIGTERM and sees exit code 4 within 2 s |

## 12. Lane DAT: Data

Spec: [14](14_DATA_LOADING_AND_INGESTION.md). `DAT-07`, `DAT-09`, `DAT-12` and `DAT-11` all edit `cli/cmd_data.py`: run them in that order with one owner. The download, progress, cancel and dataset tasks (`DAT-08` to `DAT-12`, `CLI-14`, `WEB-13`, `WEB-14`) deliver the feature "download data from the CLI or the UI, with percent progress, cancel, and a dataset list".

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | DAT-01 | `load_data`: read formats in Python, then aliases, datetime normalization, sorting, interval inference in Rust (`normalize_panel`) | M1 | M | FND-06, PRF-02, SER-05 | `crates/vt-core/src/panel.rs` (normalize part), `data/loader.py` | Spec 14 §2, §3 |
| [ ] | DAT-02 | `validate_panel` error rules (including `unsupported_adj_factor`) and `ValidationReport` (Rust) with the Python wrapper | M1 | M | FND-06 | `crates/vt-core/src/panel.rs` (validate part), `data/validate.py` | Spec 14 §4 error rules, one failing fixture each |
| [ ] | DAT-03 | Sample generator in Rust (hourly crypto-like panel and instruments table, also daily and 5-minute), deterministic; Python writer; regenerate the committed sample | M1 | M | PRF-02, RS-07 | `crates/vt-core/src/sample.rs`, `data/sample.py`, repository `data/sample_crypto_panel.parquet`, `data/sample_instruments.csv`, `.gitignore` | Spec 14 §7; identical table for the same seed on every platform |
| [ ] | DAT-04 | File and directory fingerprint | M1 | S | - | `data/fingerprint.py` | Spec 14 §5 |
| [ ] | DAT-05 | Validation warning rules that need the calendar | M2 | S | DAT-02, PRF-02 | `crates/vt-core/src/panel.rs` (warnings part) | Spec 14 §4 warning rules |
| [ ] | DAT-07 | CLI group `data`: inspect, validate, sample, convert | M1 | M | DAT-01, DAT-02, DAT-03, CLI-01, CLI-13 | `cli/cmd_data.py` | Spec 14 §6 (without `fetch` and the dataset commands) |
| [ ] | DAT-08 | `BinanceClient`: exchange filters to instruments table, klines with pagination, closed bars only, rate-limit retry, recorded-response tests. **A person verifies endpoints and limits against current public docs.** | M2 | M | DAT-01, DAT-02, FND-04 | `data/sources/binance.py`, `tests/fixtures/binance/rest/` | Spec 14 §8 and its acceptance items |
| [ ] | DAT-09 | `pbt data fetch binance` with `--append`, `--instruments-out`, atomic write and post-fetch validation | M2 | S | DAT-08, DAT-07 | `cli/cmd_data.py` | Spec 14 §6, §8; append equals full fetch |
| [ ] | DAT-10 | Dataset catalog: `list_datasets`, `get_dataset`, `preview`, `write_sidecar`, `.meta.json` schema, name safety, sidecar written for `fetch`, `sample`, `convert` | M2 | M | DAT-01, DAT-03 | `data/catalog.py`, `tests/unit/data/test_catalog.py` | Spec 14 §8.3 and its acceptance items on listing, sidecars and names |
| [ ] | DAT-12 | Progress and cancellation in `BinanceClient` and `pbt data fetch`: expected totals, percent weights, throttled events, token checks between pages and during waits, temp file and atomic rename, cleanup on cancel | M2 | M | DAT-08, DAT-09, FND-13, CLI-14 | `data/sources/binance.py`, `cli/cmd_data.py` (fetch part), `tests/unit/data/test_fetch_progress.py` | Spec 14 §8.1, §8.2 and their acceptance items; percent never decreases; cancel within 2 s |
| [ ] | DAT-11 | CLI commands `data list`, `data show`, `data preview`, `data refresh` (full re-download and `--append`), Markdown and `--json`, progress and cancel for `refresh` | M2 | M | DAT-10, DAT-12 | `cli/cmd_data.py` (dataset part), `cli/schemas/` entries for `vt.data.list/show/preview.v1` | Spec 14 §6, §8.4; Spec 13 §5 |

## 13. Lane LIV: Paper Trading and Feeds

Spec: [15](15_PAPER_TRADING.md). Starts after M2 is accepted; it does not need M3. `DAT-08` is needed
by `LIV-12` only.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | LIV-01 | `BarBuffer` | M5 | M | SER-05 | `paper/buffer.py` | Spec 15 §4.2 |
| [ ] | LIV-02 | `BarFeed` protocol and `ReplayFeed` | M5 | M | DAT-01 | `paper/feed.py` | Spec 15 §4.1; replay at maximum and real-time speed |
| [ ] | LIV-03 | Python `Broker` protocol (for custom brokers) and broker contract test suite | M5 | S | ACC-01 | `paper/broker.py`, `tests/integration/broker_contract.py` | Spec 15 §4.3 |
| [ ] | LIV-04 | `PaperCore` in Rust (simulated broker on `Simulator::step`, `NEXT_OPEN` only, JSON state) and the Python `PaperBroker` adapter | M5 | M | LIV-03, ENG-03, ACC-02 | `crates/vt-core/src/paper/core.rs`, `crates/vt-py/src/paper.rs` (with RS), `paper/broker.py` (adapter) | Passes the broker contract suite |
| [ ] | LIV-05 | `StateStore` with the control and account tables | M5 | M | - | `paper/state.py` | Spec 15 §8 |
| [ ] | LIV-06 | `PaperEngine` loop (Python, injected clock) over `PaperCore` | M5 | L | LIV-01 to LIV-05, RSK-07, ENG-03 | `paper/engine.py` | Spec 15 §6 |
| [ ] | LIV-07 | Order-level checks and idempotent order ids (Rust) | M5 | M | LIV-06 | `crates/vt-core/src/paper/checks.rs` | Spec 15 §7 |
| [ ] | LIV-08 | Replay parity test against the backtest | M5 | M | LIV-06 | `tests/integration/test_replay_parity.py` | Spec 06 §6; Spec 15 §12 item 3 |
| [ ] | LIV-09 | `pbt signal` | M5 | M | ENG-13, CLI-02 | `cli/cmd_signal.py` | Spec 15 §2, §9; §12 item 2 |
| [ ] | LIV-10 | `pbt paper start / status / pause / resume / stop` and the `STOP` file | M5 | M | LIV-06, LIV-07 | `cli/cmd_paper.py` | Spec 15 §8, §9 |
| [ ] | LIV-11 | Restart recovery and drill tests | M5 | M | LIV-10 | `paper/engine.py`, `tests/integration/test_paper_restart.py` | Spec 15 §8.1; §12 item 4 |
| [ ] | LIV-12 | `BinanceFeed`: history through `BinanceClient`, closed-bar WebSocket stream, reconnect with backfill, recorded-message tests, grep test for order endpoints. **A person verifies the stream design against current public docs.** | M5 | L | LIV-02, DAT-08 | `paper/feeds/binance.py`, `tests/fixtures/binance/ws/` | Spec 15 §5; §12 item 8 |
| [ ] | LIV-13 | Backlog: custom feed and broker registry, one worked example, design note | M6 | M | LIV-11 | `paper/feeds/`, `paper/brokers/` | Spec 15 §10 |

## 14. Lane WEB: Web UI

Spec: [16](16_WEB_UI.md). Starts after `CLI-09` (schemas frozen). After `WEB-01` to `WEB-07`, the
four page tasks run in parallel.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | WEB-01 | Scaffold: Next.js project, lint, formatting, test runners, theme tokens, root layout and navigation | M4 | M | - | `web/` base files | `npm run check` passes; empty pages render |
| [ ] | WEB-02 | Bridge `pbt.ts` with `PbtError`; tests against a fake `pbt` script | M4 | M | WEB-01 | `web/src/lib/pbt.ts` | Spec 16 §5 |
| [ ] | WEB-03 | Type generation from the JSON schemas and the CI check | M4 | S | WEB-01, CLI-09 | `web/src/lib/types.gen.ts`, script | Spec 16 §9 item 2 |
| [ ] | WEB-04 | Argument builders and server-side input validation | M4 | M | WEB-02, WEB-03 | `web/src/lib/args.ts` | Spec 16 §5.1, every rule tested |
| [ ] | WEB-05 | Job registry (kinds `backtest`, `optimize`, `check`, `data_fetch`, `data_refresh`), jobs API, server-sent events with `percent`, cancel (SIGTERM then SIGKILL after 5 s) | M4 | M | WEB-02 | `web/src/lib/jobs.ts`, `web/src/app/api/jobs/` | Spec 16 §6 |
| [ ] | WEB-06 | Query API routes: alphas, profiles, data, runs, export | M4 | S | WEB-04 | `web/src/app/api/` (query routes) | Routes return CLI data unchanged |
| [ ] | WEB-07 | Shared components: equity and drawdown charts, tables, parameter and risk forms | M4 | L | WEB-03 | `web/src/components/` | Storybook-style examples or component tests for each |
| [ ] | WEB-08 | Backtest page | M4 | M | WEB-05, WEB-06, WEB-07 | `web/src/app/backtest/` | Spec 16 §7.1 |
| [ ] | WEB-09 | Optimize page with grid builder and heatmap | M4 | L | WEB-05, WEB-06, WEB-07 | `web/src/app/optimize/` | Spec 16 §7.2; §9 item 7 |
| [ ] | WEB-10 | Runs list and run detail pages | M4 | M | WEB-06, WEB-07 | `web/src/app/runs/` | Spec 16 §7.3 |
| [ ] | WEB-11 | Alphas and profiles pages with the YAML validator | M4 | M | WEB-06, WEB-07 | `web/src/app/alphas/`, `web/src/app/profiles/` | Spec 16 §7.4 |
| [ ] | WEB-12 | `pbt ui` command and the three end-to-end tests | M4 | M | WEB-08, WEB-09, WEB-10 | `cli/cmd_ui.py`, `web/tests/` | Spec 16 §8; §9 item 8 |
| [ ] | WEB-13 | Datasets pages: list table, details, paged row preview, API routes for list, show and preview | M4 | M | WEB-06, WEB-07, DAT-11 | `web/src/app/datasets/`, `web/src/app/api/datasets/`, `web/src/components/tables/` (dataset tables) | Spec 16 §7.5 list and details; shows the same rows as `pbt data preview` |
| [ ] | WEB-14 | Download and refresh UI: download form with input validation, Refresh button, progress bar with percent and symbol, Cancel button, result and error messages | M4 | M | WEB-05, WEB-13, DAT-12, CLI-14 | `web/src/app/datasets/` (forms), `web/src/components/progress/`, `web/src/lib/args.ts` (data part) | Spec 16 §7.5, §9 download items; a cancelled download leaves the dataset unchanged |

## 15. Lane TUI: Terminal UI (optional)

Spec: [17](17_TERMINAL_UI.md). Do not start before Q-09 is answered.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | TUI-01 | App scaffold, `pbt tui`, runs screen | M6 | M | OPT-10, Q-09 | `tui/`, `cli/cmd_tui.py` | Spec 17 §2.1 |
| [ ] | TUI-02 | Session monitor screen with pause, resume, kill | M6 | M | TUI-01, LIV-10 | `tui/` | Spec 17 §2.2 |
| [ ] | TUI-03 | Snapshot tests for both screens | M6 | S | TUI-02 | `tests/unit/tui/` | Spec 17 §5 item 4 |

## 16. Lane DOC: Documentation and Setup

Spec: [18](18_AGENT_SKILL_AND_SETUP.md).

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | DOC-01 | Rewrite `setup.sh`: steps (Rust toolchain and `maturin` check, `maturin develop`), flags, no writes outside the repository by default, idempotent | M0 | M | FND-01, RS-02 | `setup.sh` | Spec 18 §2; smoke test step enabled once `CLI-03` lands |
| [ ] | DOC-02 | Rewrite the README in the required order | M1 | S | CLI-03, Q-01 | `README.md` | Spec 18 §5 |
| [ ] | DOC-03 | Rewrite the agent skill | M3 | M | CLI-06, CLI-07 | `skills/vector-trading/SKILL.md` | Spec 18 §3 |
| [ ] | DOC-04 | Test that runs every command and strategy snippet found in the skill and the README | M3 | S | DOC-03 | `tests/integration/test_skill.py` | Spec 18 §3.4 |
| [ ] | DOC-05 | User guide: reading a backtest report, the assumptions block, train and test columns | M3 | M | CLI-07 | `docs/reading_results.md` | Reviewed by someone who did not build the engine |
| [ ] | DOC-06 | Changelog generation and the release checklist | M1 | S | FND-02 | `CHANGELOG.md`, `docs/releasing.md` | Spec 21 §11 |

## 17. Lane QA: Quality

Spec: [20](20_TESTING_AND_QUALITY.md).

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | QA-01 | End-to-end CLI flow test: sample data, check, backtest, optimize, runs | M3 | M | CLI-07 | `tests/integration/test_e2e_cli.py` | Runs on a clean checkout in CI |
| [ ] | QA-02 | Invariant suite I1 to I10 with automatic enumeration of operators and playbook alphas | M2 | M | ENG-03, TA-01 | `tests/integration/test_invariants.py` | Spec 20 §4 |
| [ ] | QA-03 | Performance tests (Python) and `criterion` benchmarks (Rust), nightly job with baselines | M2 | M | ENG-03 | `tests/perf/`, `crates/vt-core/benches/` | Spec 20 §10; budgets of Spec 02 §7 and Spec 25 §13 |
| [ ] | QA-04 | **Human task, once per milestone.** Acceptance walk-through of every spec checklist in the milestone and the demo script | M1 | M | milestone tasks done | `specs/acceptance/M<n>.md` | Spec 20 §11 |
| [ ] | QA-05 | Golden update flag (Python and Rust), hypothesis and proptest profiles, coverage gates per package (including `cargo llvm-cov`) | M1 | S | FND-02, RS-01 | `tests/conftest.py`, CI config, `crates/vt-core/tests/golden.rs` (update flag) | Spec 20 §5, §6, §8 |

---

## 18. What can start when

This is the order that keeps people unblocked. Tasks on one line can run in parallel.

### Milestone M0 (foundation)

| Wave | Tasks |
|---|---|
| 1 | `FND-01`, `FND-11`, `FND-12`, `RS-01` |
| 2 | `FND-02`, `FND-03`, `RS-02`, `DOC-01` |
| 3 | `FND-04`, `FND-05`, `FND-06`, `FND-07`, `FND-08`, `RS-03`, `RS-06` |
| 4 | `RS-04`, `RS-05`, `FND-13` |
| 5 | `FND-09` (freeze: Spec 03 and the `_core` API), then `FND-10` |

### Milestone M1 (research core)

| Wave | Tasks |
|---|---|
| 1 | `SER-01`, `SER-06`, `PRF-01`, `ACC-01`, `ACC-03`, `PRF-05`, `RSK-04`, `REG-01`, `ENG-01`, `ENG-04`, `ENG-05`, `OPT-01`, `CLI-01`, `DAT-02`, `DAT-04`, `QA-05`, `DOC-06`, `CLI-13`, `RS-07` |
| 2 | `SER-02`, `SER-04`, `SER-05`, `TA-01`, `PRF-02`, `PRF-03`, `ACC-04`, `RSK-01`, `REG-02`, `ENG-02`, `CLI-10` |
| 3 | `SER-03`, `TA-02`, `PRF-04`, `PRF-06`, `PRF-08`, `ACC-02`, `RSK-02`, `REG-03`, `REG-04`, `REG-07`, `ENG-09`, `DAT-01`, `DAT-03`, `OPT-02` |
| 4 | `SER-07`, `TA-03` to `TA-09`, `ACC-05`, `PRF-07`, `CLI-02`, `DAT-07`, `OPT-03`, `OPT-04` |
| 5 | `ENG-03`, then `ENG-11`, `ENG-14` (basic scenario), `REG-05`, `CLI-03`, `DOC-02` |
| 6 | `QA-04` (M1 acceptance) |

### Milestone M2 (trust)

| Wave | Tasks |
|---|---|
| 1 | `ACC-10`, `RSK-05`, `ENG-10`, `ENG-13`, `ENG-15`, `TA-10` to `TA-15`, `DAT-05`, `DAT-08`, `DAT-10`, `CLI-14`, `QA-02`, `QA-03`, `CLI-08`, `CLI-11`, `SER-08` |
| 2 | `RSK-03`, `RSK-06`, `RSK-07`, `ENG-12`, `CLI-04`, `REG-06`, `DAT-09` |
| 3 | `RSK-09`, `ENG-08`, `CLI-12`, `REG-08`, `ENG-14` (remaining scenarios), `DAT-12` |
| 4 | `DAT-11` |
| 5 | `QA-04` (M2 acceptance) |

### Milestone M3 (research workflow)

| Wave | Tasks |
|---|---|
| 1 | `OPT-05`, `OPT-06`, `OPT-07`, `CLI-05`, `RS-08` |
| 2 | `OPT-08` |
| 3 | `OPT-09`, `OPT-10`, `OPT-11` |
| 4 | `CLI-06`, `CLI-07`, `CLI-09` |
| 5 | `DOC-03`, `DOC-04`, `DOC-05`, `QA-01`, then `QA-04` (M3 acceptance) |

### Milestones M4, M5, M6

| Milestone | Order |
|---|---|
| M4 | `WEB-01` -> `WEB-02`, `WEB-03` -> `WEB-04`, `WEB-05`, `WEB-07` -> `WEB-06` -> `WEB-08`, `WEB-09`, `WEB-10`, `WEB-11`, `WEB-13` in parallel -> `WEB-14` -> `WEB-12` |
| M5 | `LIV-01`, `LIV-02`, `LIV-03`, `LIV-05`, `LIV-09` in parallel -> `LIV-04`, and `LIV-12` (after `LIV-02`, `DAT-08`) -> `LIV-06` -> `LIV-07`, `LIV-08` -> `LIV-10` -> `LIV-11` |
| M6 | `LIV-13`, `TUI-01` to `TUI-03`, `TA-16`, `OPT-12`, each independent |

M4 and M5 do not depend on each other, and **M5 (paper trading) needs only M2**, not M3. With enough people M3, M4 and M5 run at the same time. Paper trading is the priority after M2 ([D-31](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

## 19. Critical path

The shortest chain from an empty repository to the first trustworthy backtest:

```
RS-01 -> RS-02 -> RS-03 -> FND-09 -> SER-01 -> SER-05 -> ENG-03 -> ENG-11 -> ENG-14 -> CLI-03 -> QA-04 (M1)
FND-03 -> FND-05 -> RS-05 -^   \-> ACC-01 -> ACC-04 ----^
                               \-> RSK-01 -> RSK-02 ----^
                               \-> REG-01 --------------^
```

`ENG-03` is the meeting point of five lanes (it also needs the binding, `RS-03` and `RS-06`). Protect it: its inputs (`ACC-04`, `RSK-02`, `REG-01`,
`SER-05`, `ENG-02`, `PRF-05`) should be the first M1 tasks assigned, and their fakes from `FND-10` let
`ENG-03` start before they are finished.

## 20. Removed tasks (scope change D-31, D-33)

These IDs no longer exist. Do not reuse them. Each row says where the idea went.

| ID | Was | Why removed |
|---|---|---|
| `ACC-06` | `MarginAccount` | No margin account (D-31). Its slot's property-test idea became `ACC-10`. |
| `ACC-07` | Funding cash flow and liquidation check | No funding, margin calls or liquidation (D-31) |
| `ACC-08` | Property tests for both accounts | Replaced by `ACC-10` for `SimAccount` |
| `ACC-09` | `apply_adjustment` (corporate actions) | Corporate actions out of scope (D-33) |
| `RSK-08` | Stops with settlement lock and price band | No settlement or price limits (D-31) |
| `ENG-06` | Price band in the fill model | No price limits (D-31) |
| `ENG-07` | Corporate-action adjustment step in the loop | Corporate actions out of scope (D-33) |
| `DAT-06` | `adj_factor` derivation | `adj_factor` reserved, must be 1.0 (D-33) |

Changed meaning, same ID: `ACC-02` (`SimAccount` instead of `CashAccount`), `PRF-03` (one built-in
profile), `DAT-08` (Binance client instead of "first fetcher"), `LIV-04` (`PaperBroker`), `LIV-12`
(`BinanceFeed` instead of a real broker). New: `ACC-10`, `DAT-09`, `LIV-13`. `PRF-05` moved from M2 to M1.
