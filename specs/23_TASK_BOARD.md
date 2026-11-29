# Spec 23: Task Board

| | |
|---|---|
| **Status** | **Superseded by GitHub issues** ([Q-12](24_DECISIONS_AND_OPEN_QUESTIONS.md); status meanings in [Spec 00](00_INDEX.md) section 3). This board is the history of the first plan: its boxes show what was ticked until GitHub issues became the task tracker, and it is not ticked or extended any more. |
| **How to use** | Read it for the first plan's task ids, dependencies, owned files and checks. To work, take a GitHub issue and follow [Spec 21](21_TEAM_WORKFLOW.md) section 5; the pull request closes the issue and leaves this board unchanged. |
| **Related** | [22 Roadmap](22_ROADMAP_AND_MILESTONES.md), [21 Team workflow](21_TEAM_WORKFLOW.md), [19 Coding rules](19_CODING_RULES.md) |

---

## 1. How to read a task row

| Column | Meaning |
|---|---|
| Box | `[ ]` open, `[x]` done, as last ticked before GitHub issues replaced the board. A box left open does not mean the work is missing: the GitHub issues and the code say what is built. |
| ID | Lane code and number. Used in branch names, commit scopes and `TODO(ID)` comments. |
| Task | What to build. The detail is in the spec section named in the lane header or in the row. |
| MS | Milestone (`M0` to `M6`). See [Spec 22](22_ROADMAP_AND_MILESTONES.md). |
| Size | `S` about half a day, `M` one to two days, `L` three to five days, for a developer who has read the spec. |
| Depends on | Tasks that must be done, or available as stubs with fakes, before this one starts. |
| Files | What the task may change. Paths are under `vector_trading/` unless they start with another top-level directory. The matching test file is always included. |
| Done when | The check that closes the task. "Spec NN §k" means the items of that acceptance checklist that concern this task. |

All paths and names follow [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md).

### 1.0 Language split (decisions D-46 to D-51)

Everything is Rust; Python is only the alpha code ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md)). In the
**Files** column, paths starting with `crates/` are Rust; the few Python paths are `vector_trading/`
(launcher and stubs), `alphas/`, `tests/python/` and `scripts/`. Sizes are unchanged from the earlier
Python plan; expect a premium of 20 to 30% until the binding conventions exist (after `RS-02` to
`RS-06`), and the PM re-estimates after M0.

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
| [ ] | FND-03 | Workspace skeleton: every crate and module of Spec 02 §2 with a `//!` doc and signatures that return `VtError::NotImplemented`; the thin Python package | M0 | M | FND-01, RS-01 | `crates/*/src/lib.rs` and module files, `vector_trading/__init__.py` | Spec 02 §8 item 1; `cargo build` works; `import vector_trading` works |
| [x] | FND-04 | Error tree: `VtError` and `ErrorKind` (including `Cancelled`) in Rust | M0 | S | FND-03 | `crates/vt-core/src/error.rs` | Spec 03 §9 tree exists; each kind has a test; `ProfileValidation` carries `problems` |
| [x] | FND-05 | Domain types: Rust enums and structs with `serde`, `approx_equal`, constants (`BPS`) | M0 | M | FND-03 | `crates/vt-core/src/types.rs` | Spec 03 §5 types exist with validation tests |
| [x] | FND-06 | Panel schema constants and the `validate_panel` signature | M0 | S | FND-03 | `crates/vt-core/src/schema.rs` | Column constants exist; a grep test forbids panel column literals elsewhere |
| [ ] | FND-07 | Architecture tests: crate and module layering, forbidden crates and `std::fs`/`std::env`/clock calls in `vt-core` and `vt-frame`, network crates only in the Binance modules, no order endpoint path, no `println!` outside `vt-cli` output, the Python package has no logic and no pandas or numpy | M0 | S | FND-03, RS-01 | `crates/vt-app/tests/architecture.rs`, `tests/python/test_architecture.py` | Each rule fails on a deliberately bad sample and passes on the tree |
| [ ] | FND-08 | Public API names (Spec 03 §8), lazy re-exports and the stored-list test | M0 | S | FND-03 | `vector_trading/__init__.py`, `tests/python/test_public_api.py` | Spec 03 §8 list equals `__all__` and the stub names |
| [ ] | FND-09 | Contract freeze: `Account` trait, `MarketProfile`, `RiskConfig`, `BacktestConfig`, `BacktestResult`, `AlphaSpec`, `CheckReport` as typed definitions without logic, `to_dict` / `from_dict` signatures, and the `_core` function signatures of Spec 25 §6 as Rust stubs. Review meeting with all lane leads, then freeze. | M0 | M | FND-05, RS-03, RS-05 | definitions only, in the modules named by Spec 03 §7 and Spec 25 §6 | All lane leads approve; Spec 03 and Spec 25 §6 marked "Frozen" with the date |
| [ ] | FND-10 | Shared test fixtures and fakes (`vt-testkit`): panel builders, `FakeAccount`, `FnAlpha` (a Rust closure as an alpha), `FixedClock`, test profiles, registry reset, a deliberately leaky alpha (Rust and `tests/fixtures/alphas/leaky.py`) | M0 | M | FND-05, FND-09 | `crates/vt-testkit/**`, `tests/python/conftest.py`, `tests/fixtures/` | Spec 20 §7 fixtures exist with a README |
| [x] | FND-11 | Prototype audit: for each existing module, write "refactor" or "rewrite" and the gaps against its spec, as a comment on the matching tasks | M0 | S | - | `specs/acceptance/prototype_audit.md` | Every prototype module has a verdict; answers Q-14 |
| [x] | FND-12 | Agent instruction file at the repository root pointing to Specs 03, 19, 21 and the brief template | M0 | S | - | repository root instruction file | Spec 21 §12 item 3 |
| [x] | FND-13 | `ProgressEvent`, `ProgressCallback` and `CancelToken` (`check`, `wait`, thread-safe `cancel`) | M0 | S | FND-03, FND-04 | `crates/vt-core/src/progress.rs` | Spec 03 §5.1; `wait()` returns at once when cancelled; `check()` returns `Cancelled` |

## 2A. Lane RS: Rust Workspace and Binding

Spec: [25](25_RUST_CORE_AND_PYTHON_BINDING.md). This lane makes the workspace buildable, makes the
Python seam (alpha host, launcher, errors, stubs) work, and proves the design with a spike. It runs
in parallel with `FND-03` to `FND-08` and must finish its M0 tasks before the contract freeze. After
that, every lane delivers its own Rust modules.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | RS-01 | Cargo workspace (`vt-core`, `vt-frame`, `vt-io`, `vt-app`, `vt-cli`, `vt-py`), pinned toolchain, `rustfmt` and `clippy` configuration with the denied lints of Spec 25 §5, `deny.toml` with the forbidden crates per crate, CI job `rust` | M0 | S | FND-01 | `Cargo.toml`, `rust-toolchain.toml`, `deny.toml`, `crates/*/Cargo.toml`, `crates/*/src/lib.rs`, `.github/workflows/` (rust job, via FND-02) | `cargo fmt --check`, `clippy -D warnings`, `cargo test`, `cargo deny check` pass; `deny` fails on a network crate added to `vt-core` |
| [ ] | RS-02 | `vt-py` crate, `maturin` build backend (mixed layout, `abi3-py311`, no runtime dependencies), module `vector_trading._core` with `version()` and a `cli_main(argv)` stub, the Python launcher `main()` and the `pbt` console script, CI job `build` | M0 | M | RS-01 | `crates/vt-py/**`, `pyproject.toml` (build backend part), `vector_trading/__init__.py` (launcher, with FND) | Spec 25 §16 items 1, 4; `maturin develop`, then `pbt version` prints the version; `import vector_trading` loads nothing heavy |
| [ ] | RS-03 | **Spike and decision record.** (1) Rust `Series` / `DataFrame` as PyO3 classes over the Polars crate: FFI overhead per call and the cost of a typical 30-operation alpha; (2) the alpha host: a Python alpha called from Rust threads, GIL released inside methods, two threads in parallel; (3) the Polars crate feature set and its compile time; (4) a Python parser crate for the import check versus `ast` through PyO3; (5) optional `pyo3-polars` interop; (6) `abi3` confirmed; write the findings into Spec 25 | M0 | M | RS-02 | `crates/vt-py/src/{series,dataframe,host}.rs` (spike), `docs/rust_binding_notes.md`, `tests/python/test_host_spike.py` | Spec 25 §14 FFI and alpha budgets measured; Q-16 and Q-17 answered with evidence; R-12, R-13, R-17, R-18 updated |
| [ ] | RS-04 | `VtError` to Python exception classes (created in Rust, exposed as `vector_trading.errors`, with `.details` and `.problems`), panic guard to `InternalError` and exit code 2 in the CLI, a test hook that panics | M0 | M | FND-04, RS-02 | `crates/vt-py/src/errors.rs`, `tests/python/test_errors.py` | Spec 25 §16 item 9; every `ErrorKind` has a test; messages keep the three-part form |
| [ ] | RS-05 | Python-visible classes for the types of Spec 03 §5 and §7 (read-only results and snapshots, keyword-constructed configs, `to_dict` / `from_dict`, unknown-key hints), with their stub entries | M0 | M | FND-05, RS-02 | `crates/vt-py/src/types.rs`, `tests/python/test_types.py` | Each class round-trips through `to_dict` / `from_dict`; enum values equal the Rust ones |
| [ ] | RS-06 | `CancelToken` exposed to Python, GIL-discipline helpers (`allow_threads` wrapper) and a test helper that proves GIL release; progress callbacks to Python for library use | M0 | S | RS-02 | `crates/vt-py/src/runtime.rs`, `tests/python/test_runtime.py` | Spec 25 §10; two Python threads run Rust loops concurrently; cancel from Python is seen by Rust without the GIL |
| [ ] | RS-07 | Deterministic helpers: seeded PRNG (`rng.rs`), `libm` wrappers, canonical ordering helpers, the determinism test harness (byte-identical outputs, thread-count invariance) used by later lanes | M1 | S | RS-01 | `crates/vt-core/src/rng.rs`, `crates/vt-core/tests/determinism.rs` | Spec 25 §5 determinism rows; PRNG has fixed expected values on a stored seed |
| [ ] | RS-08 | Packaging and release: `maturin` abi3 wheels for the platforms of Q-16 in CI, sdist, wheel smoke test in a clean environment, `setup.sh` toolchain check hooks, release notes template | M3 | M | RS-03, DOC-01 | `.github/workflows/` (release), `docs/releasing.md` (Rust part) | Spec 25 §12; a clean machine installs the wheel without a Rust toolchain and runs `pbt backtest` |
| [ ] | RS-09 | Type stubs: `__init__.pyi` and `_core.pyi` for the whole public API (generated or maintained), `py.typed`, `mypy.stubtest` in CI, and a typed example alpha that type-checks | M1 | M | RS-02, FND-08 | `vector_trading/__init__.pyi`, `vector_trading/_core.pyi`, `vector_trading/py.typed`, `tests/python/test_stubs.py` | Spec 25 §16 item 8; stubtest passes; the playbook alphas type-check against the stubs |

## 3. Lane SER: Series and DataFrame

Spec: [04](04_SERIES_AND_DATAFRAME_API.md). `SER-01` to `SER-03` share `vt-frame/src/series.rs` and `vt-py/src/series.rs`:
give them to one developer in sequence. `SER-04`, `SER-05`, `SER-06` are separate files and can run in
parallel with them.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [x] | SER-01 | `Series` core in Rust and its Python class: parent alignment, `finish` (NaN and infinity to null), combining rules, arithmetic, comparison and logic operators, type rules | M1 | L | FND-09 | `crates/vt-frame/src/series.rs`, `crates/vt-py/src/series.rs` | Spec 04 §2, §4, §5, §6.1 with two-symbol tests |
| [x] | SER-02 | Element-wise methods | M1 | M | SER-01 | `crates/vt-frame/src/series.rs`, `crates/vt-py/src/series.rs` | Spec 04 §6.2 |
| [x] | SER-03 | Time-axis methods: `shift`, `diff`, `pct_change`, `ffill`, `bfill`, cumulative methods | M1 | M | SER-01, SER-06 | `crates/vt-frame/src/series.rs`, `crates/vt-py/src/series.rs` | Spec 04 §6.3 first table; per-symbol isolation tests |
| [x] | SER-04 | `Rolling` and `Ewm` objects | M1 | M | SER-01 | `crates/vt-frame/src/rolling.rs`, `crates/vt-py/src/rolling.rs` | Spec 04 §6.3 rolling and ewm methods; `min_periods` behaviour |
| [x] | SER-05 | `DataFrame`: column access with price aliases, assignment on a per-call copy, segment indexes, properties, `slice_time`, `last_n_bars` | M1 | M | SER-01 | `crates/vt-frame/src/dataframe.rs`, `crates/vt-py/src/dataframe.rs` | Spec 04 §7; Spec 03 §1.4 price rules |
| [x] | SER-06 | Causality guard with thread-local flags; `target_context`; `in_alpha_eval` | M1 | S | FND-04 | `crates/vt-frame/src/causality.rs` | Spec 04 §9; thread-safety test |
| [x] | SER-07 | Blocked operations with advice messages; `__array__` guard; inspection methods blocked during alpha evaluation | M1 | S | SER-02, SER-05 | `crates/vt-frame/src/series.rs`, `crates/vt-frame/src/dataframe.rs`, `crates/vt-py/src/series.rs`, `crates/vt-py/src/dataframe.rs` | Spec 04 §8 table, every row tested |
| [ ] | SER-08 | Docstring examples for every method, checked as doc-tests and in the stubs | M2 | S | SER-07 | `crates/vt-frame/src/series.rs`, `crates/vt-frame/src/rolling.rs`, `crates/vt-frame/src/dataframe.rs`, `vector_trading/_core.pyi` (docstrings) | Doctests run in CI |

## 4. Lane TA: Operators

Spec: [05](05_TA_OPERATOR_CATALOG.md). After `TA-01` and `TA-02`, each module file is an independent
task. Up to six developers can work here at once.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | TA-01 | Operator registry: the `ta_op!` metadata macro, `@register_ta` custom Python operators (through the host), automatic collection, `list_operators` | M1 | M | SER-01 | `crates/vt-frame/src/ta/{mod,registry}.rs`, `crates/vt-py/src/ta.rs` | Spec 05 §3, §8; `ta.__all__` built automatically |
| [ ] | TA-02 | Operator test harness: helpers for the six test rules; script that writes reference values using TA-Lib | M1 | M | TA-01, FND-10 | `crates/vt-frame/tests/harness.rs`, `scripts/make_ta_reference.py`, `tests/golden/ta/` | One operator tested end to end with the harness |
| [ ] | TA-03 | Tier 1 trend operators | M1 | M | TA-02, SER-04 | `crates/vt-frame/src/ta/ts_trend.rs` | Spec 05 §4.1, six rules each |
| [ ] | TA-04 | Tier 1 momentum operators | M1 | L | TA-02, SER-04 | `crates/vt-frame/src/ta/ts_momentum.rs` | Spec 05 §4.2 |
| [ ] | TA-05 | Tier 1 volatility operators | M1 | S | TA-02, SER-04 | `crates/vt-frame/src/ta/ts_volatility.rs` | Spec 05 §4.3 |
| [ ] | TA-06 | Tier 1 volume operators | M1 | M | TA-02, SER-04 | `crates/vt-frame/src/ta/ts_volume.rs` | Spec 05 §4.4 |
| [ ] | TA-07 | Tier 1 statistics operators | M1 | M | TA-02, SER-04 | `crates/vt-frame/src/ta/ts_stats.rs` | Spec 05 §4.5 |
| [ ] | TA-08 | Tier 1 cross-sectional operators | M1 | M | TA-02 | `crates/vt-frame/src/ta/cs.rs` | Spec 05 §4.6 including the null rule and deterministic ties |
| [ ] | TA-09 | Tier 1 transforms and utilities: `tf_*`, `ref`, `if_else`, `ts_latch` | M1 | M | TA-02 | `crates/vt-frame/src/ta/{tf,util}.rs` | Spec 05 §4.7, §4.8 |
| [ ] | TA-10 | Loop-kernel infrastructure and recursive operators: `ts_kama`, `ts_supertrend`, `ts_psar`, `tf_heikin_ashi` as kernels run per symbol segment | M2 | L | TA-03, SER-05 | `crates/vt-frame/src/kernels/*.rs` (not `mod.rs`), and the operators in their `ta/*.rs` modules (coordinated with TA-11) | Spec 05 §7; each kernel matches its slow reference in a `proptest` |
| [ ] | TA-11 | Tier 2 trend operators (non-recursive) | M2 | M | TA-03 | `crates/vt-frame/src/ta/ts_trend.rs` | Spec 05 §5 row 1 |
| [ ] | TA-12 | Tier 2 momentum operators | M2 | L | TA-04 | `crates/vt-frame/src/ta/ts_momentum.rs` | Spec 05 §5 row 2 |
| [ ] | TA-13 | Tier 2 volatility and volume operators, `session_start`, anchored VWAP | M2 | M | TA-05, TA-06, PRF-02 | `crates/vt-frame/src/ta/{ts_volatility,ts_volume}.rs` | Spec 05 §5 rows 3 and 4 |
| [ ] | TA-14 | Tier 2 statistics operators and `cs_neutralize` | M2 | M | TA-07, TA-08 | `crates/vt-frame/src/ta/{ts_stats,cs}.rs` | Spec 05 §5 rows 5 and 6 |
| [ ] | TA-15 | Tier 2 candlestick patterns (14) | M2 | M | TA-02, Q-06 | `crates/vt-frame/src/ta/cdl.rs` | Spec 05 §5 last row |
| [ ] | TA-16 | Tier 3 backlog, split into one task per group when requested | M6 | L | TA-10 | `crates/vt-frame/src/ta/` | Spec 05 §6, per group |

## 5. Lane PRF: Profiles and Calendar

Spec: [07](07_MARKET_PROFILES.md).

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [x] | PRF-01 | `MarketProfile` with all fields, validation collecting every problem, unknown-key hint, stable `to_dict` | M1 | M | FND-09 | `crates/vt-core/src/profile.rs` | Spec 07 §2, §3 |
| [ ] | PRF-02 | `TradingCalendar`: trading days, sessions, bar start, daily bar end | M1 | S | PRF-01 | `crates/vt-core/src/calendar.rs` | Spec 07 §4; the worked examples as tests |
| [ ] | PRF-03 | Built-in `binance_spot` YAML (embedded), YAML loading, `get_profile`, `list_profiles`, user directory override, `extends` | M1 | M | PRF-01, RS-02 | `crates/vt-core/profiles/binance_spot.yaml`, `crates/vt-io/src/profile_loader.rs` | Spec 07 §5, §6 |
| [ ] | PRF-04 | Calendar edge-case tests: weekday session profile, holiday, year boundary, 24x7 profile, intraday bar start | M1 | S | PRF-02 | `crates/vt-core/tests/calendar_edges.rs` | Spec 07 §8 calendar items |
| [ ] | PRF-05 | Instruments table loader, `TradingRules` and `SymbolRules` with profile fallback | M1 | S | FND-06, PRF-01 | `crates/vt-core/src/rules.rs`, `crates/vt-io/src/instruments.rs` | Spec 03 §2; Spec 08 §2 |
| [ ] | PRF-06 | CLI group `profiles`: list, show, validate, init, calendar | M1 | M | PRF-03, CLI-01, CLI-13 | `crates/vt-cli/src/commands/profiles.rs` | Spec 07 §7; JSON validated against schemas |
| [ ] | PRF-07 | Remove prototype profile constants and the other-market and mandate-variant YAML files in the repository `profiles/` directory; keep one custom example (`binance_spot_longshort.yaml`) | M1 | S | PRF-03, RSK-01 | `vector_trading/core/profile.py` (delete), repository `profiles/` | No `position_mode` or removed field in any profile; examples still run |
| [ ] | PRF-08 | **Human task.** Verify every value of `binance_spot` against the venue's documentation and record source and date in the YAML | M1 | S | PRF-03, Q-03 | `profiles/binance_spot.yaml` | Spec 07 §5.3 table fully checked and signed in `specs/acceptance/` |

## 6. Lane ACC: Simulated Account and Reconciler

Spec: [08](08_SIMULATED_ACCOUNT_AND_RECONCILER.md). `ACC-02` and `ACC-04` are separate files and can
run in parallel once `ACC-01` is done.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | ACC-01 | `Account` trait, `AccountSnapshot` construction helper, shared behaviour test suite that any implementation must pass | M1 | M | FND-09 | `crates/vt-core/src/account.rs`, `crates/vt-core/tests/account_suite.rs` | Suite runs against a fake account |
| [x] | ACC-02 | `SimAccount`: cash, signed positions at average cost, fees, realized PnL, buying power (`max_open_qty`), snapshot | M1 | M | ACC-01, PRF-05 | `crates/vt-core/src/sim_account.rs` | Spec 08 §3; example E10; passes the shared suite |
| [x] | ACC-03 | `round_toward_zero` and `ReconcileConfig` | M1 | S | FND-05 | `crates/vt-core/src/reconciler.rs` (top part) | Spec 08 §4.3 with property test |
| [x] | ACC-04 | Reconciler algorithm with `SymbolRules` | M1 | M | ACC-01, ACC-03, PRF-05 | `crates/vt-core/src/reconciler.rs`, `crates/vt-py/src/reconcile.rs` (with RS) | Spec 08 §4; examples E1 to E9 |
| [ ] | ACC-05 | Remove the prototype Python reconciler module and its imports; port its useful tests to the worked examples | M1 | S | ACC-04 | `core/reconciler.py` (delete), tests | No import of the old path remains |
| [ ] | ACC-10 | Property tests for `SimAccount` with the reconciler (`proptest`) | M2 | M | ACC-02, ACC-04 | `crates/vt-core/tests/properties_account.rs` | Spec 08 §6 property and mirror items |

## 7. Lane RSK: Risk and Weight Pipeline

Spec: [09](09_RISK_AND_WEIGHT_PIPELINE.md).

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | RSK-01 | `RiskConfig` with validation and YAML loading; remove the prototype risk module | M1 | M | FND-09, PRF-01 | `crates/vt-core/src/risk/config.rs`, `vector_trading/engine/risk.py` (delete) | Spec 09 §2 |
| [ ] | RSK-02 | Weight pipeline steps 0, 3, 4, 7 (sanitize, position mode, asset cap, gross limit) with rule codes | M1 | M | RSK-01 | `crates/vt-core/src/weights.rs` | Spec 09 §3; examples W1 to W3 |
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
| [x] | ENG-01 | `BacktestConfig` with validation | M1 | S | FND-09 | `crates/vt-core/src/sim/config.rs` | Spec 10 §3 |
| [x] | ENG-02 | Fill model: reference price, slippage, fee, volume cap, size floors, affordability, missing bar | M1 | M | PRF-05, ACC-01 | `crates/vt-core/src/sim/fills.rs` | Spec 10 §4.3 |
| [ ] | ENG-03 | `Simulator::step` and the ledger loop with `SimAccount`: preparation into flat arrays, open and close fills, mark to market, decide; the `vt-app` backtest orchestration (alpha evaluation through `AlphaProvider`, output validation) | M1 | L | ENG-01, ENG-02, ACC-04, RSK-02, REG-01, SER-05, RS-03 | `crates/vt-core/src/sim/{step,ledger}.rs`, `crates/vt-app/src/engine/backtest.rs` | Spec 10 §4.1, §4.2 steps 1, 3, 4, 6; §10 items 1 to 4; Spec 25 §16 item 10 |
| [x] | ENG-04 | Metrics and the `METRICS` registry | M1 | M | FND-05 | `crates/vt-core/src/metrics.rs` | Spec 10 §5 on a hand-computed fixture, including `None` cases |
| [ ] | ENG-05 | Result tables and diagnostics, `BacktestResult` with summary and the assumptions block, `to_dict`, `to_parquet` | M1 | M | FND-09 | `crates/vt-core/src/sim/result.rs`, `crates/vt-app/src/engine/result.rs` | Spec 10 §6 |
| [ ] | ENG-08 | Loop integration of stops and breakers | M2 | M | ENG-03, RSK-05, RSK-07 | `crates/vt-core/src/sim/step.rs` | Spec 10 §4.2 steps 2, 5 |
| [ ] | ENG-09 | Prefix test: sampling, comparison, mismatch report | M1 | M | SER-05, REG-01 | `crates/vt-app/src/engine/check.rs` | Spec 06 §3 |
| [ ] | ENG-10 | Lookback measurement and `CheckReport` | M2 | M | ENG-09 | `crates/vt-app/src/engine/check.rs` | Spec 06 §4, §7 |
| [ ] | ENG-11 | Pre-check inside `backtest` and `optimize`; `checked` flag in results | M1 | S | ENG-03, ENG-09 | `crates/vt-app/src/engine/backtest.rs` | Spec 06 §10 items 6, 7 |
| [ ] | ENG-12 | `compare()` and `ComparisonResult` with benchmarks | M2 | M | ENG-03, RSK-01 | `crates/vt-app/src/engine/compare.rs` | Spec 09 §7 |
| [ ] | ENG-13 | Positions frame recording and its invariant test | M2 | S | ENG-03 | `crates/vt-core/src/sim/result.rs`, `crates/vt-app/src/engine/result.rs` | Spec 03 §4 |
| [ ] | ENG-14 | **Human-checked.** Golden scenarios with written arithmetic: basic (M1), shorts, stops (M2); determinism test; read by `cargo test` and `pytest` | M1 | L | ENG-03, RS-07 | `tests/golden/backtest_*/`, `crates/vt-app/tests/golden.rs`, `tests/python/test_golden_backtest.py` | Spec 10 §9; a second person verified the arithmetic; both suites pass on the same files |
| [ ] | ENG-15 | `combine_alphas` | M2 | S | REG-01, TA-08 | `crates/vt-app/src/engine/combine.rs` | Spec 10 §7 |

`ENG-03`, `ENG-08`, `ENG-13` share `crates/vt-core/src/sim/` and `ENG-03`, `ENG-11` share `crates/vt-app/src/engine/backtest.rs`: one owner per file, in sequence.

## 9. Lane REG: Registry and Alphas

Spec: [11](11_ALPHA_REGISTRY_AND_PLAYBOOK.md).

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | REG-01 | `register_alpha`, `AlphaSpec`, `ParamSpec`, `bind` with type coercion, `get_alpha`, `list_alphas`, error cases (Rust registry, Python decorator through the host) | M1 | M | FND-09, RS-03 | `crates/vt-app/src/{alpha,registry}.rs`, `crates/vt-py/src/host.rs` | Spec 11 §2 |
| [ ] | REG-02 | Discovery: `discover_alphas`, `load_strategy_file`, sibling discovery, source hash, broken-file handling | M1 | M | REG-01 | `crates/vt-app/src/registry.rs`, `crates/vt-py/src/host.rs` | Spec 11 §3 |
| [ ] | REG-03 | Import check with a Python parser crate (no import); `--unsafe-imports` path | M1 | M | REG-02 | `crates/vt-app/src/import_check.rs` | Spec 11 §4 |
| [ ] | REG-04 | CLI group `alphas`: list, show, new (template), lint | M1 | M | REG-02, CLI-01, CLI-13 | `crates/vt-cli/src/commands/alphas.rs` | Spec 11 §6 |
| [ ] | REG-05 | Playbook batch 1: `sample_momentum`, `trend_atr`, `cs_momentum`, each with a test | M1 | M | TA-03, TA-05, TA-08, TA-09 | `alphas/` (three files) | Each runs in a backtest and passes the prefix test |
| [ ] | REG-06 | Playbook batch 2: `quantile_reversion`, `liquidity_reversal`, `relative_strength`, `iqr_breakout`, `blend_momentum_reversal` | M2 | M | REG-05, TA-06, ENG-10 | `alphas/` (five files) | Spec 11 §7 item 6 |
| [ ] | REG-07 | Migrate or remove prototype alpha files so that file name equals alpha name | M1 | S | REG-02 | `alphas/` | One alpha per file, names match |
| [ ] | REG-08 | Alpha authoring guide for people (short) | M2 | S | REG-06 | `docs/writing_alphas.md` | Covers Spec 11 §1 and Spec 06 §5 with runnable examples |

## 10. Lane OPT: Optimization and Snapshot Store

Spec: [12](12_OPTIMIZATION_AND_SNAPSHOTS.md). The store tasks (`OPT-01` to `OPT-04`) are needed in
M1 so single backtests can be saved.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | OPT-01 | Store foundation: migration runner, `0001_init.sql`, WAL mode, detection of a prototype-format database | M1 | M | FND-04 | `crates/vt-io/src/store/mod.rs`, `crates/vt-io/migrations/` | Spec 12 §5.1, §5.3, §5.5 |
| [ ] | OPT-02 | `save_backtest`, `get_run` with prefix lookup, `list_runs`, artifacts as compressed Parquet | M1 | M | OPT-01, ENG-05 | `crates/vt-io/src/store/snapshots.rs` | Spec 12 §5.4 for single runs |
| [ ] | OPT-03 | `config_hash` canonical form and reuse lookup | M1 | S | OPT-02, DAT-04 | `crates/vt-io/src/store/hashing.rs` | Spec 12 §5.2; one-byte data change alters the hash |
| [ ] | OPT-04 | Remove the prototype snapshot module and update imports | M1 | S | OPT-02 | `vector_trading/optimize/snapshots.py` (delete) | No import of the old path remains |
| [ ] | OPT-05 | Grid parsing, expansion, `max_combos`; experiment file loader | M3 | M | REG-01, RS-02 | `crates/vt-core/src/optimize/grid.rs`, `crates/vt-app/src/optimize/experiment.rs` | Spec 12 §2.1, §2.3, §2.4 |
| [ ] | OPT-06 | Constraint evaluator (hand-written parser) | M3 | S | RS-02 | `crates/vt-core/src/optimize/constraint.rs` | Spec 12 §2.2 |
| [ ] | OPT-07 | Train/test split | M3 | S | ENG-03 | `crates/vt-core/src/optimize/split.rs` | Spec 12 §3 |
| [ ] | OPT-08 | Sweep runner: evaluation through `AlphaProvider`, ledger calls, eligibility, ranking, error capture, progress callback, top-k artifacts | M3 | L | OPT-05, OPT-06, OPT-07, ENG-11 | `crates/vt-app/src/optimize/runner.rs`, `crates/vt-core/src/optimize/rank.rs` | Spec 12 §4 |
| [ ] | OPT-09 | Overfitting indicators (Rust) | M3 | S | OPT-08 | `crates/vt-core/src/optimize/overfit.rs` | Spec 12 §3.1 |
| [ ] | OPT-10 | `save_optimization`, `save_comparison`, `list_steps`, `delete_run`; atomicity test | M3 | M | OPT-02, OPT-08 | `crates/vt-io/src/store/snapshots.rs` | Spec 12 §5.4; §7 item 9 |
| [ ] | OPT-11 | Parallel execution with `jobs` on threads | M3 | M | OPT-08 | `crates/vt-app/src/optimize/runner.rs` | Same result object for `jobs=1` and `jobs=4`; two Python alphas evaluate concurrently |
| [ ] | OPT-12 | Backlog: walk-forward analysis, deflated Sharpe ratio | M6 | L | OPT-09 | `crates/vt-core/src/optimize/` | Design note first |

## 11. Lane CLI: Command Line

Spec: [13](13_CLI.md). Every command task includes its Markdown output (the default) and its `--json` schema ([Spec 13](13_CLI.md), section 6). The command groups for profiles, alphas and data are owned by their feature
lanes (`PRF-06`, `REG-04`, `DAT-07`); this lane provides the framework and the run commands.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | CLI-01 | CLI framework: `clap` command tree built from self-registering `commands/*.rs`; `output.rs` with Markdown-by-default `emit`, the JSON envelope, `fail`, exit codes (including 4), global options; `version`; `cli_main` entry | M1 | M | FND-04, RS-02 | `crates/vt-cli/src/{lib,output}.rs`, `crates/vt-cli/src/commands/misc.rs` | Spec 13 §3.1 to §3.4, §7 |
| [ ] | CLI-02 | Shared run-flag resolution: alpha or strategy, data, profile, `--set`, period | M1 | M | CLI-01, REG-02, PRF-03, DAT-01 | `crates/vt-cli/src/common.rs` | Spec 13 §4.1 |
| [ ] | CLI-03 | `backtest` command with human and JSON output, save and reuse | M1 | M | CLI-02, ENG-03, ENG-05, OPT-02, CLI-13 | `crates/vt-cli/src/commands/backtest.rs` | Spec 13 §4.2 without compare flags |
| [ ] | CLI-04 | `check` command | M2 | S | CLI-02, ENG-10 | `crates/vt-cli/src/commands/check.rs` | Spec 06 §8 |
| [ ] | CLI-05 | NDJSON event stream in `output.py`; progress for `backtest` and `optimize` | M3 | S | CLI-01 | `crates/vt-cli/src/output.rs` | Spec 13 §3.5 |
| [ ] | CLI-06 | `optimize` command | M3 | M | CLI-02, OPT-08, OPT-10 | `crates/vt-cli/src/commands/optimize.rs` | Spec 13 §4.4 |
| [ ] | CLI-07 | `runs` group: list, show, export, delete | M3 | M | CLI-01, OPT-10 | `crates/vt-cli/src/commands/runs.rs` | Spec 13 §4.5 |
| [ ] | CLI-08 | `ta list` and `metrics list` | M2 | S | CLI-01, TA-01, ENG-04 | `crates/vt-cli/src/commands/misc.rs` | Spec 13 §2 |
| [ ] | CLI-09 | JSON Schema files for every `v1` schema and the validation test harness | M3 | M | CLI-03 | `crates/vt-cli/schemas/`, `crates/vt-cli/tests/json_schemas.rs` | Spec 13 §5; every command's output validates |
| [ ] | CLI-10 | Remove the prototype Python CLI (`cli/`), the `serve` command, the server package, the `history` alias and their dependencies and tests | M1 | S | CLI-01 | `vector_trading/cli/` (delete), `vector_trading/server/` (delete), `tests/test_server.py` (delete), `pyproject.toml` via FND | Spec 13 §9 item 7 |
| [ ] | CLI-11 | Error-path tests: one per error class, checking exit code and `error.code` | M2 | S | CLI-03 | `crates/vt-cli/tests/cli_errors.rs` | Spec 13 §3.4 table covered |
| [ ] | CLI-12 | `backtest --compare`, `--benchmark`, risk override flags, `--combine` | M2 | S | CLI-03, ENG-12, ENG-15 | `crates/vt-cli/src/commands/backtest.rs` | Spec 13 §4.2 complete |
| [ ] | CLI-13 | Markdown rendering helpers: headings, tables (alignment, `|` escaping, equal cell counts), record tables, warning blocks, code blocks, number and datetime formatting | M1 | S | FND-04 | `crates/vt-cli/src/markdown.rs`, tests in the same file and golden files | Spec 13 §6; golden tests; no colour codes in output |
| [ ] | CLI-14 | Signal handling (`signal-hook`): SIGINT and SIGTERM set a `CancelToken`, second Ctrl-C exits at once, `cancelled` NDJSON event, exit code 4 and `CANCELLED` error code, stderr progress bar (`indicatif`, terminal only) | M2 | S | CLI-01, FND-13 | `crates/vt-cli/src/signals.rs`, `crates/vt-cli/src/output.rs` (progress part) | Spec 13 §3.4, §3.5, §3.6; a subprocess test sends SIGTERM and sees exit code 4 within 2 s |

## 12. Lane DAT: Data

Spec: [14](14_DATA_LOADING_AND_INGESTION.md). `DAT-07`, `DAT-09`, `DAT-12` and `DAT-11` all edit `crates/vt-cli/src/commands/data.rs`: run them in that order with one owner. The download, progress, cancel and dataset tasks (`DAT-08` to `DAT-12`, `CLI-14`, `WEB-13`, `WEB-14`) deliver the feature "download data from the CLI or the UI, with percent progress, cancel, and a dataset list".

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | DAT-01 | `load_data`: read formats, aliases, datetime normalization, sorting, interval inference | M1 | M | FND-06, PRF-02, SER-05 | `crates/vt-core/src/panel.rs` (normalize part), `crates/vt-io/src/{files,loader}.rs` | Spec 14 §2, §3 |
| [ ] | DAT-02 | `validate_panel` error rules (including `unsupported_adj_factor`) and `ValidationReport` | M1 | M | FND-06 | `crates/vt-core/src/panel.rs` (validate part) | Spec 14 §4 error rules, one failing fixture each |
| [ ] | DAT-03 | Sample generator (hourly crypto-like panel and instruments table, also daily and 5-minute), deterministic; file writer; regenerate the committed sample | M1 | M | PRF-02, RS-07 | `crates/vt-core/src/sample.rs`, `crates/vt-io/src/files.rs` (writer part), repository `data/sample_crypto_panel.parquet`, `data/sample_instruments.csv`, `.gitignore` | Spec 14 §7; identical table for the same seed on every platform |
| [ ] | DAT-04 | File and directory fingerprint | M1 | S | - | `crates/vt-io/src/fingerprint.rs` | Spec 14 §5 |
| [ ] | DAT-05 | Validation warning rules that need the calendar | M2 | S | DAT-02, PRF-02 | `crates/vt-core/src/panel.rs` (warnings part) | Spec 14 §4 warning rules |
| [ ] | DAT-07 | CLI group `data`: inspect, validate, sample, convert | M1 | M | DAT-01, DAT-02, DAT-03, CLI-01, CLI-13 | `crates/vt-cli/src/commands/data.rs` | Spec 14 §6 (without `fetch` and the dataset commands) |
| [ ] | DAT-08 | `BinanceClient`: exchange filters to instruments table, klines with pagination, closed bars only, rate-limit retry, recorded-response tests. **A person verifies endpoints and limits against current public docs.** | M2 | M | DAT-01, DAT-02, FND-04 | `crates/vt-io/src/binance/client.rs`, `tests/fixtures/binance/rest/` | Spec 14 §8 and its acceptance items |
| [ ] | DAT-09 | `pbt data fetch binance` with `--append`, `--instruments-out`, atomic write and post-fetch validation | M2 | S | DAT-08, DAT-07 | `crates/vt-cli/src/commands/data.rs` | Spec 14 §6, §8; append equals full fetch |
| [ ] | DAT-10 | Dataset catalog: `list_datasets`, `get_dataset`, `preview`, `write_sidecar`, `.meta.json` schema, name safety, sidecar written for `fetch`, `sample`, `convert` | M2 | M | DAT-01, DAT-03 | `crates/vt-io/src/catalog.rs` | Spec 14 §8.3 and its acceptance items on listing, sidecars and names |
| [ ] | DAT-12 | Progress and cancellation in `BinanceClient` and `pbt data fetch`: expected totals, percent weights, throttled events, token checks between pages and during waits, temp file and atomic rename, cleanup on cancel | M2 | M | DAT-08, DAT-09, FND-13, CLI-14 | `crates/vt-io/src/binance/fetch.rs`, `crates/vt-cli/src/commands/data.rs` (fetch part) | Spec 14 §8.1, §8.2 and their acceptance items; percent never decreases; cancel within 2 s |
| [ ] | DAT-11 | CLI commands `data list`, `data show`, `data preview`, `data refresh` (full re-download and `--append`), Markdown and `--json`, progress and cancel for `refresh` | M2 | M | DAT-10, DAT-12 | `crates/vt-cli/src/commands/data.rs` (dataset part), `crates/vt-cli/schemas/` entries for `vt.data.list/show/preview.v1` | Spec 14 §6, §8.4; Spec 13 §5 |

## 13. Lane LIV: Paper Trading and Feeds

Spec: [15](15_PAPER_TRADING.md). Starts after M2 is accepted; it does not need M3. `DAT-08` is needed
by `LIV-12` only.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | LIV-01 | `BarBuffer` | M5 | M | SER-05 | `crates/vt-app/src/paper/buffer.rs` | Spec 15 §4.2 |
| [ ] | LIV-02 | `BarFeed` protocol and `ReplayFeed` | M5 | M | DAT-01 | `crates/vt-app/src/paper/feed.rs` | Spec 15 §4.1; replay at maximum and real-time speed |
| [ ] | LIV-03 | `Broker` trait and broker contract test suite | M5 | S | ACC-01 | `crates/vt-app/src/paper/broker.rs` (trait), `crates/vt-app/tests/broker_contract.rs` | Spec 15 §4.3 |
| [ ] | LIV-04 | `PaperCore` (simulated broker on `Simulator::step`, `NEXT_OPEN` only, JSON state) and the `PaperBroker` adapter | M5 | M | LIV-03, ENG-03, ACC-02 | `crates/vt-core/src/paper/core.rs`, `crates/vt-app/src/paper/broker.rs` (adapter) | Passes the broker contract suite |
| [ ] | LIV-05 | `StateStore` with the control and account tables | M5 | M | - | `crates/vt-io/src/paper_state.rs` | Spec 15 §8 |
| [ ] | LIV-06 | `PaperEngine` loop (injected clock) over `PaperCore` | M5 | L | LIV-01 to LIV-05, RSK-07, ENG-03 | `crates/vt-app/src/paper/engine.rs` | Spec 15 §6 |
| [ ] | LIV-07 | Order-level checks and idempotent order ids | M5 | M | LIV-06 | `crates/vt-core/src/paper/checks.rs` | Spec 15 §7 |
| [ ] | LIV-08 | Replay parity test against the backtest | M5 | M | LIV-06 | `crates/vt-app/tests/replay_parity.rs` | Spec 06 §6; Spec 15 §12 item 3 |
| [ ] | LIV-09 | `pbt signal` | M5 | M | ENG-13, CLI-02 | `crates/vt-cli/src/commands/signal.rs`, `crates/vt-app/src/signal.rs` | Spec 15 §2, §9; §12 item 2 |
| [ ] | LIV-10 | `pbt paper start / status / pause / resume / stop` and the `STOP` file | M5 | M | LIV-06, LIV-07 | `crates/vt-cli/src/commands/paper.rs` | Spec 15 §8, §9 |
| [ ] | LIV-11 | Restart recovery and drill tests | M5 | M | LIV-10 | `crates/vt-app/src/paper/engine.rs`, `crates/vt-app/tests/paper_restart.rs` | Spec 15 §8.1; §12 item 4 |
| [ ] | LIV-12 | `BinanceFeed`: history through `BinanceClient`, closed-bar WebSocket stream, reconnect with backfill, recorded-message tests, grep test for order endpoints. **A person verifies the stream design against current public docs.** | M5 | L | LIV-02, DAT-08 | `crates/vt-io/src/binance/stream.rs`, `tests/fixtures/binance/ws/` | Spec 15 §5; §12 item 8 |
| [ ] | LIV-13 | Backlog: custom feed and broker registry (Rust traits and Python classes through the host), one worked example, design note | M6 | M | LIV-11 | `crates/vt-app/src/paper/`, `crates/vt-py/src/host.rs` | Spec 15 §10 |

### Lane CON: Live connectors

Specs: [33](33_LIVE_CONNECTORS.md), [34](34_SANDBOX_LIVE_SPLIT.md). Wave order in Spec 33 section 11
and Spec 34 section 9; the CNX cards are the sandbox/live split.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [x] | CON-01 | Connector contract, Spec 33 and the `fake` connectors | M6 | M | - | `vector_trading/connectors/`, `tests/python/test_connector_contract.py` | Spec 33 section 13 |
| [ ] | CON-02 | Credentials, auth machine and connector service | M6 | L | CON-01 | `vector_trading/connectors/{credentials,auth,service}.py` | `fake` authenticates through the service |
| [ ] | CON-03 | `pbt connectors` commands | M6 | L | CON-02 | `vector_trading/cli/commands/connectors.py` | Spec 33 section 10 |
| [ ] | CON-04 | HTTP API and remote scopes | M6 | M | CON-01 | `vector_trading/server/routes/connectors.py` | Spec 33 section 6 status map |
| [ ] | CON-05 | Web connectors page | M6 | M | CON-03 | `web/src/pages/Connectors.tsx` | Wizard renders descriptors |
| [ ] | CON-06 | Terminal UI connectors screen | M6 | M | CON-03 | `apps/tui/src/` | Screen reads the CLI JSON |
| [ ] | CON-07 | Mobile read-only connectors | M6 | M | CON-03, CON-04 | `apps/mobile/src/features/connectors/` | Submit refused in remote mode |
| [ ] | CON-08 | One-shot `pbt live run` | M6 | L | CON-02, CON-03 | `vector_trading/services/live.py` | Re-run shows `duplicate: true` |
| [ ] | CNX-01 | Spec 34: the half model (D13), the sealed wire rule, the `(id, environment)` key, the template and the migration | M6 | S | CON-01 | `specs/34_SANDBOX_LIVE_SPLIT.md`, `specs/33_LIVE_CONNECTORS.md`, `specs/00_INDEX.md` | Spec 34 section 11; doc-only |
| [ ] | CNX-02a | Registry keyed `(id, environment)`, `CONNECTOR_ENVIRONMENT_UNAVAILABLE`, `contract_revision`, behaviours 27 and 28, `venues/__init__.py` — no venue yet | M6 | L | CNX-01 | `vector_trading/connectors/{registry,errors,base,contract}.py`, `vector_trading/connectors/venues/__init__.py`, `tests/python/test_connector_registry.py`, `tests/python/test_connector_contract.py`, the three callers | Spec 34 sections 4, 5, 8, 10; `describe_all()` is still the three fakes |
| [ ] | CNX-02b | Core sandbox halves: Binance testnet, OKX demo, DNSE UAT, each with `wire.py`, `base.py`, `sandbox.py`, fixtures and its `ContractCase` | M6 | L | CNX-02a | `vector_trading/connectors/venues/**`, `tests/python/test_venue_halves.py`, `tests/python/test_connector_contract.py`, `specs/33_LIVE_CONNECTORS.md` section 13 | Spec 34 section 9; each half passes the suite; `grep -rn "def sign" vector_trading/connectors/venues/` finds one per venue |
| [ ] | CNX-03 | One venue template with `sandbox`, `live` and `both` modes, the renderer and the mutation test | M6 | M | CNX-02a | `docs/venue-template/**`, `scripts/render_venue_template.py`, `docs/ADD_A_CONNECTOR.md`, `tests/python/test_venue_template.py` | Spec 34 section 7; a deleted requirement turns its named behaviour red |
| [ ] | CNX-04 | External package: live halves for Binance, OKX and DNSE; delete the sandbox copies; declare `contract_revision = 2` | M6 | L | CNX-02b, CNX-03 | external package: `binance/live.py`, `okx/live.py`, `dnse/live.py`, its core pin and contract tests | Spec 34 section 9; both halves green at one core head; the `testnet`, UAT and marker grep is empty |

## 13A. Lane EXE: Execution algorithms

Spec: [35](35_EXECUTION_MODEL.md). Cards from the accepted plan of EXE-00; wave order in Spec 35
section 13.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | EXE-01 | Spec 35: the protocol, models, algorithms, runtime, journal, failure semantics and the CLI surface | M6 | S | CON-02 | `specs/35_EXECUTION_MODEL.md`, `specs/00_INDEX.md` | Spec 35 section 14; doc-only |
| [ ] | EXE-02 | Core executors: the runtime plus `market`, `limit`, `best-bid-ask`, `twap`, `vwap`; C20/C21 and the fake's touch so best-bid-ask is provable; the plan journal | M6 | L | EXE-01 | `vector_trading/services/execution/**`, `vector_trading/connectors/{models,base,service,fake}.py`, `tests/python/test_execution_*.py`, `tests/python/test_connector_contract.py` | Spec 35 sections 4 to 11; no float; a halt leaves zero writes; the truncated plan row test is green |
| [ ] | EXE-03 | `pbt exec run`: flags, dry-run default, `vt.exec.run.v1`, docs and the schema row | M6 | M | EXE-02 | `vector_trading/cli/commands/exec.py`, `docs/cli/{01,07,13}`, `apps/desktop/src-tauri/allowlist.json`, `tests/cli/test_exec.py` | Spec 35 section 13; dry run and live share the slice list; no new exit code |
| [ ] | EXE-04 | External algorithm seam and one reference algorithm | M6 | M | EXE-01, EXE-02 | external algorithm package: entry point `vector_trading.execution`, one reference algorithm, its tests | Spec 35 section 12; core has no import of it; a broken package is `EXEC_PLUGIN` |
| [ ] | EXE-05 | `quote` on the core venues, `supports_quote` honestly per venue, behaviour 29 for each | M6 | M | CNX-02b, EXE-02 | each core venue's `wire.py` and `base.py`, `tests/python/test_connector_contract.py` | Spec 35 section 9; a venue with no touch keeps `supports_quote = False` and refuses best-bid-ask |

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
| [ ] | WEB-12 | `pbt ui` command and the three end-to-end tests | M4 | M | WEB-08, WEB-09, WEB-10 | `crates/vt-cli/src/commands/ui.rs`, `web/tests/` | Spec 16 §8; §9 item 8 |
| [ ] | WEB-13 | Datasets pages: list table, details, paged row preview, API routes for list, show and preview | M4 | M | WEB-06, WEB-07, DAT-11 | `web/src/app/datasets/`, `web/src/app/api/datasets/`, `web/src/components/tables/` (dataset tables) | Spec 16 §7.5 list and details; shows the same rows as `pbt data preview` |
| [ ] | WEB-14 | Download and refresh UI: download form with input validation, Refresh button, progress bar with percent and symbol, Cancel button, result and error messages | M4 | M | WEB-05, WEB-13, DAT-12, CLI-14 | `web/src/app/datasets/` (forms), `web/src/components/progress/`, `web/src/lib/args.ts` (data part) | Spec 16 §7.5, §9 download items; a cancelled download leaves the dataset unchanged |

## 15. Lane TUI: Terminal UI (optional)

Spec: [17](17_TERMINAL_UI.md). Do not start before Q-09 is answered.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | TUI-01 | App scaffold, `pbt tui`, runs screen | M6 | M | OPT-10, Q-09 | `crates/vt-cli/src/tui/`, `crates/vt-cli/src/commands/tui.rs` | Spec 17 §2.1 |
| [ ] | TUI-02 | Session monitor screen with pause, resume, kill | M6 | M | TUI-01, LIV-10 | `crates/vt-cli/src/tui/` | Spec 17 §2.2 |
| [ ] | TUI-03 | Snapshot tests for both screens | M6 | S | TUI-02 | `crates/vt-cli/tests/tui.rs` | Spec 17 §5 item 4 |

## 16. Lane DOC: Documentation and Setup

Spec: [18](18_AGENT_SKILL_AND_SETUP.md).

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | DOC-01 | Rewrite `setup.sh`: steps (Rust toolchain and `maturin` check, `maturin develop`), flags, no writes outside the repository by default, idempotent | M0 | M | FND-01, RS-02 | `setup.sh` | Spec 18 §2; smoke test step enabled once `CLI-03` lands |
| [ ] | DOC-02 | Rewrite the README in the required order | M1 | S | CLI-03, Q-01 | `README.md` | Spec 18 §5 |
| [ ] | DOC-03 | Rewrite the agent skill | M3 | M | CLI-06, CLI-07 | `skills/vector-trading/SKILL.md` | Spec 18 §3 |
| [ ] | DOC-04 | Test that runs every command and strategy snippet found in the skill and the README | M3 | S | DOC-03 | `tests/python/test_skill.py` | Spec 18 §3.4 |
| [ ] | DOC-05 | User guide: reading a backtest report, the assumptions block, train and test columns | M3 | M | CLI-07 | `docs/reading_results.md` | Reviewed by someone who did not build the engine |
| [ ] | DOC-06 | Changelog generation and the release checklist | M1 | S | FND-02 | `CHANGELOG.md`, `docs/releasing.md` | Spec 21 §11 |

## 17. Lane QA: Quality

Spec: [20](20_TESTING_AND_QUALITY.md).

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | QA-01 | End-to-end CLI flow test: sample data, check, backtest, optimize, runs | M3 | M | CLI-07 | `crates/vt-cli/tests/e2e.rs`, `tests/python/test_e2e_cli.py` | Runs on a clean checkout in CI |
| [ ] | QA-02 | Invariant suite I1 to I10 with automatic enumeration of operators and playbook alphas | M2 | M | ENG-03, TA-01 | `crates/vt-app/tests/invariants.rs`, `tests/python/test_invariants.py` | Spec 20 §4 |
| [ ] | QA-03 | Performance tests (Python) and `criterion` benchmarks (Rust), nightly job with baselines | M2 | M | ENG-03 | `tests/python/test_perf.py`, `crates/*/benches/` | Spec 20 §10; budgets of Spec 02 §7 and Spec 25 §14 |
| [ ] | QA-04 | **Human task, once per milestone.** Acceptance walk-through of every spec checklist in the milestone and the demo script | M1 | M | milestone tasks done | `specs/acceptance/M<n>.md` | Spec 20 §11 |
| [ ] | QA-05 | Golden update flag (Rust and Python), proptest and hypothesis profiles, coverage gates per crate (`cargo llvm-cov`) | M1 | S | FND-02, RS-01 | `tests/python/conftest.py`, CI config, golden helpers | Spec 20 §5, §6, §8 |

---

## 18. What can start when

This is the order that keeps people unblocked. Tasks on one line can run in parallel.

### Milestone M0 (foundation)

| Wave | Tasks |
|---|---|
| 1 | `FND-01`, `FND-11`, `FND-12`, `RS-01` |
| 2 | `FND-02`, `FND-03`, `RS-02`, `DOC-01` |
| 3 | `FND-04`, `FND-05`, `FND-06`, `FND-07`, `FND-08`, `RS-03` (the spike) |
| 4 | `RS-04`, `RS-05`, `RS-06`, `FND-13` |
| 5 | `FND-09` (freeze: Spec 03 and the `_core` API), then `FND-10` |

### Milestone M1 (research core)

| Wave | Tasks |
|---|---|
| 1 | `SER-01`, `SER-06`, `PRF-01`, `ACC-01`, `ACC-03`, `PRF-05`, `RSK-04`, `REG-01`, `ENG-01`, `ENG-04`, `ENG-05`, `OPT-01`, `CLI-01`, `DAT-02`, `DAT-04`, `QA-05`, `DOC-06`, `CLI-13`, `RS-07`, `RS-09` |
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
| M6 | `LIV-13`, `TUI-01` to `TUI-03`, `TA-16`, `OPT-12`, each independent. Chain 1: `CNX-01` -> `CNX-02a` -> `CNX-02b` -> `CNX-04`, with `CNX-03` between `CNX-02a` and `CNX-04`. Chain 2: `EXE-01` -> `EXE-02` -> `EXE-03` and `EXE-04`; `EXE-05` after `CNX-02b` and `EXE-02`. |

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
