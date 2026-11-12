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
Everything else waits for this lane. Keep it short and finish it first.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | FND-01 | Repository hygiene: `pyproject.toml` (Python 3.11+, Polars 1.0+, extras `dev`, `live`, `tui`, ruff and mypy config), `Makefile` with `make check`, pre-commit, `.gitignore`, CODEOWNERS from Spec 21 §3, pull request template | M0 | S | Q-01, Q-02 | `pyproject.toml`, `Makefile`, `.pre-commit-config.yaml`, `.github/` | `make check` runs format, lint, types, tests; `pip install -e .` installs only core dependencies |
| [ ] | FND-02 | CI pipeline: jobs `lint`, `types`, `test` (3.11, 3.12), `contracts`, coverage gates, nightly job skeleton | M0 | M | FND-01 | `.github/workflows/` | Spec 20 §9 jobs exist and run on a pull request |
| [ ] | FND-03 | Package skeleton: every package and module of Spec 02 §2 with a module docstring, `__all__`, signatures and `NotImplementedError` bodies | M0 | M | FND-01 | all `__init__.py`, empty module files | Spec 02 §8 item 1; `import vector_trading` works |
| [ ] | FND-04 | Exception tree | M0 | S | FND-03 | `errors.py` | Spec 03 §9 tree exists; each class has a test; `ProfileValidationError.problems` works |
| [ ] | FND-05 | Domain types: enums and dataclasses, `approx_equal`, constants (`BPS`) | M0 | M | FND-03 | `core/types.py` | Spec 03 §5 classes exist with validation tests |
| [ ] | FND-06 | Panel schema constants and the `validate_panel` signature | M0 | S | FND-03 | `core/schema.py` | Column constants exist; a grep test forbids panel column literals elsewhere |
| [ ] | FND-07 | Architecture tests: layer import rule, pandas and NumPy bans, no heavy imports at package import, no `print` | M0 | S | FND-03 | `tests/test_architecture.py` | Each rule fails on a deliberately bad sample module and passes on the tree |
| [ ] | FND-08 | Public API exports and the stored-list test | M0 | S | FND-03 | `__init__.py`, `tests/unit/test_public_api.py` | Spec 03 §8 list equals `__all__` |
| [ ] | FND-09 | Contract freeze: `Account` protocol, `MarketProfile`, `RiskConfig`, `BacktestConfig`, `BacktestResult`, `AlphaSpec`, `CheckReport` as typed definitions without logic, `to_dict` / `from_dict` signatures. Review meeting with all lane leads, then freeze. | M0 | M | FND-05 | definitions only, in the modules named by Spec 03 §7 | All lane leads approve; Spec 03 status line updated to "Frozen" with the date |
| [ ] | FND-10 | Shared test fixtures and fakes: panel builders, `FakeAccount`, `FixedClock`, test profiles, `clean_registries`, a deliberately leaky alpha in `tests/fixtures/alphas/leaky.py` | M0 | M | FND-05, FND-09 | `tests/conftest.py`, `tests/fixtures/` | Spec 20 §7 fixtures exist with a README |
| [ ] | FND-11 | Prototype audit: for each existing module, write "refactor" or "rewrite" and the gaps against its spec, as a comment on the matching tasks | M0 | S | - | `specs/acceptance/prototype_audit.md` | Every prototype module has a verdict; answers Q-14 |
| [ ] | FND-12 | Agent instruction file at the repository root pointing to Specs 03, 19, 21 and the brief template | M0 | S | - | repository root instruction file | Spec 21 §12 item 3 |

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
| [ ] | TA-10 | Loop-kernel infrastructure and recursive operators: `ts_kama`, `ts_supertrend`, `ts_psar`, `tf_heikin_ashi` | M2 | L | TA-03 | `ta/_kernels.py` (plus the public wrappers in their modules, coordinated with TA-11) | Spec 05 §7; each kernel matches its slow reference |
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
| [ ] | PRF-01 | `MarketProfile` with all fields, `validate_profile_dict` collecting every problem, unknown-key hint, stable `to_dict` | M1 | M | FND-09 | `core/profile.py` | Spec 07 §2, §3 |
| [ ] | PRF-02 | `TradingCalendar`: trading days, sessions, bar start, `sellable_from` | M1 | M | PRF-01 | `core/calendar.py` | Spec 07 §4; the five settlement examples as tests |
| [ ] | PRF-03 | Built-in YAML files (seven), loading from package data, `get_profile`, `list_profiles`, user directory override, `extends` | M1 | M | PRF-01 | `profiles/*.yaml`, `core/profile.py` (loader part) | Spec 07 §5, §6 |
| [ ] | PRF-04 | Calendar edge-case tests: holiday inside settlement, year boundary, 24x7 profile, intraday bar start | M1 | S | PRF-02 | `tests/unit/core/test_calendar_edges.py` | Spec 07 §8 items 4 to 6 |
| [ ] | PRF-05 | Instruments table loader and lookups with profile fallback | M2 | S | FND-06 | `core/instruments.py` | Spec 03 §2 |
| [ ] | PRF-06 | CLI group `profiles`: list, show, validate, init, calendar, sellable | M1 | M | PRF-03, CLI-01 | `cli/cmd_profiles.py` | Spec 07 §7; JSON validated against schemas |
| [ ] | PRF-07 | Remove prototype profile constants and the mandate-variant YAML files in the repository `profiles/` directory; keep one custom example | M1 | S | PRF-03, RSK-01 | `core/profile.py`, repository `profiles/` | No `position_mode` in any profile; examples still run |
| [ ] | PRF-08 | **Human task.** Verify every value of every built-in profile against exchange or broker documentation; add holiday lists; note source and date in each YAML | M1 | M | PRF-03, Q-03 | `profiles/*.yaml` | Spec 07 §5.3 table fully checked and signed in `specs/acceptance/` |

## 6. Lane ACC: Accounts and Reconciler

Spec: [08](08_ACCOUNTS_AND_RECONCILER.md). `ACC-02`, `ACC-04` and `ACC-06` are separate files and can
run in parallel once `ACC-01` is done.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | ACC-01 | `Account` protocol, `AccountSnapshot` construction helper, shared behaviour test suite that any implementation must pass | M1 | M | FND-09 | `portfolio/account.py`, `tests/unit/portfolio/account_suite.py` | Suite runs against `FakeAccount` |
| [ ] | ACC-02 | `CashAccount`: lots, FIFO, settlement lock, fees and tax, realized PnL | M1 | L | ACC-01, PRF-02 | `portfolio/cash_account.py` | Spec 08 §3; passes the shared suite |
| [ ] | ACC-03 | `round_toward_zero` and `ReconcileConfig` | M1 | S | FND-05 | `portfolio/reconciler.py` (top part) | Spec 08 §5.3, §5.4 with property test |
| [ ] | ACC-04 | Reconciler algorithm | M1 | L | ACC-01, ACC-03 | `portfolio/reconciler.py` | Spec 08 §5.2; examples E1 to E3, E6, E7 |
| [ ] | ACC-05 | Remove the prototype reconciler module and its imports; port its useful tests | M1 | S | ACC-04 | `core/reconciler.py` (delete), tests | No import of the old path remains |
| [ ] | ACC-06 | `MarginAccount`: average cost, margin limits, long and short | M2 | L | ACC-01 | `portfolio/margin_account.py` | Spec 08 §4.1 to §4.3; examples E4, E5, E8; passes the shared suite |
| [ ] | ACC-07 | Funding cash flow and liquidation check | M2 | M | ACC-06 | `portfolio/margin_account.py` | Spec 08 §4.4, §4.5 |
| [ ] | ACC-08 | Property tests for both accounts with the reconciler | M2 | M | ACC-02, ACC-04, ACC-06 | `tests/unit/portfolio/test_properties.py` | Spec 08 §7 items 3 to 5 |
| [ ] | ACC-09 | `apply_adjustment` for both accounts | M2 | S | ACC-02, ACC-06 | `portfolio/cash_account.py`, `portfolio/margin_account.py` | Spec 08 §3.2 last row; Spec 03 §1.4 |

## 7. Lane RSK: Risk and Weight Pipeline

Spec: [09](09_RISK_AND_WEIGHT_PIPELINE.md).

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | RSK-01 | `RiskConfig` with validation and YAML loading; remove the prototype risk module | M1 | M | FND-09, PRF-01 | `risk/config.py`, `engine/risk.py` (delete) | Spec 09 §2 |
| [ ] | RSK-02 | Weight pipeline steps 0, 3, 4, 7 (sanitize, position mode, asset cap, gross limit) with rule codes | M1 | M | RSK-01 | `portfolio/weights.py` | Spec 09 §3; examples W1 to W3 |
| [ ] | RSK-03 | Pipeline steps 5 and 6 (sector cap, balance) | M2 | S | RSK-02, PRF-05 | `portfolio/weights.py` | Examples W4, W5 |
| [ ] | RSK-04 | `RiskState` with serialization | M1 | S | FND-05 | `risk/state.py` | Spec 09 §6; round trip test |
| [ ] | RSK-05 | Stops: reference prices, levels, triggers, both execution models, time stop | M2 | L | RSK-04 | `risk/stops.py` | Spec 09 §4.1 to §4.3; examples W6, W7; symmetry test |
| [ ] | RSK-06 | Re-entry block and pipeline step 1 | M2 | M | RSK-05, RSK-02 | `risk/stops.py`, `portfolio/weights.py` | Spec 09 §4.5; example W8 |
| [ ] | RSK-07 | Circuit breakers and pipeline step 2 | M2 | M | RSK-04, RSK-02 | `risk/breakers.py`, `portfolio/weights.py` | Spec 09 §5; example W9 |
| [ ] | RSK-08 | Stops with settlement lock and price band (deferred stops) | M2 | M | RSK-05, ENG-06, ACC-02 | `risk/stops.py` | Spec 09 §4.4 |
| [ ] | RSK-09 | Property tests for the pipeline | M2 | S | RSK-03 | `tests/unit/portfolio/test_weights_properties.py` | Spec 09 §10 items 3 to 5 |

`RSK-03`, `RSK-06` and `RSK-07` all touch `portfolio/weights.py`: schedule them in sequence or
give them to one developer.

## 8. Lane ENG: Backtest Engine and Checker

Specs: [10](10_BACKTEST_ENGINE.md), [06](06_CAUSALITY_AND_PARITY.md). `ENG-02`, `ENG-04`, `ENG-05`
and `ENG-09` are independent files and can start as soon as the contracts are frozen.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | ENG-01 | `BacktestConfig` with validation | M1 | S | FND-09 | `engine/config.py` | Spec 10 §3 |
| [ ] | ENG-02 | Fill model: reference price, slippage, fees and tax, affordability, volume cap, missing bar | M1 | M | PRF-01, ACC-01 | `engine/fills.py` | Spec 10 §4.3 except the price band |
| [ ] | ENG-03 | Backtest loop with the cash account: preparation, open and close fills, mark to market, decide; alpha output validation | M1 | L | ENG-01, ENG-02, ACC-04, RSK-02, REG-01, SER-05 | `engine/backtest.py` | Spec 10 §4.1, §4.2 steps 2, 5, 6, 8; §10 items 1 to 4 |
| [ ] | ENG-04 | Metrics and the `METRICS` registry | M1 | M | FND-05 | `engine/metrics.py` | Spec 10 §5 on a hand-computed fixture, including `None` cases |
| [ ] | ENG-05 | `BacktestResult`: tables, diagnostics, summary with the assumptions block, `to_dict`, `to_parquet` | M1 | M | FND-09 | `engine/result.py` | Spec 10 §6 |
| [ ] | ENG-06 | Price band in the fill model | M2 | S | ENG-02, PRF-02 | `engine/fills.py` | Spec 10 §4.4 |
| [ ] | ENG-07 | Corporate-action adjustment step in the loop | M2 | M | ENG-03, ACC-09 | `engine/backtest.py` | Spec 10 §4.2 step 1; golden `backtest_adjustment` |
| [ ] | ENG-08 | Loop integration of stops, funding, liquidation and breakers | M2 | M | ENG-03, RSK-05, RSK-07, ACC-07 | `engine/backtest.py` | Spec 10 §4.2 steps 3, 4, 7 |
| [ ] | ENG-09 | Prefix test: sampling, comparison, mismatch report | M1 | M | SER-05, REG-01 | `engine/check.py` | Spec 06 §3 |
| [ ] | ENG-10 | Lookback measurement and `CheckReport` | M2 | M | ENG-09 | `engine/check.py` | Spec 06 §4, §7 |
| [ ] | ENG-11 | Pre-check inside `backtest` and `optimize`; `checked` flag in results | M1 | S | ENG-03, ENG-09 | `engine/backtest.py` | Spec 06 §10 items 6, 7 |
| [ ] | ENG-12 | `compare()` and `ComparisonResult` with benchmarks | M2 | M | ENG-03, RSK-01 | `engine/compare.py` | Spec 09 §7 |
| [ ] | ENG-13 | Positions frame recording and its invariant test | M2 | S | ENG-03 | `engine/backtest.py`, `engine/result.py` | Spec 03 §4 |
| [ ] | ENG-14 | **Human-checked.** Golden scenarios with written arithmetic: basic (M1), futures, stops, adjustment (M2); determinism test | M1 | L | ENG-03 | `tests/golden/backtest_*/` | Spec 10 §9; a second person verified the arithmetic |
| [ ] | ENG-15 | `combine_alphas` | M2 | S | REG-01, TA-08 | `engine/combine.py` | Spec 10 §7 |

`ENG-03`, `ENG-07`, `ENG-08`, `ENG-11`, `ENG-13` share `engine/backtest.py`: one owner, in sequence.

## 9. Lane REG: Registry and Alphas

Spec: [11](11_ALPHA_REGISTRY_AND_PLAYBOOK.md).

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | REG-01 | `register_alpha`, `AlphaSpec`, `ParamSpec`, `bind` with type coercion, `get_alpha`, `list_alphas`, error cases | M1 | M | FND-09 | `core/registry.py` | Spec 11 §2 |
| [ ] | REG-02 | Discovery: `discover_alphas`, `load_strategy_file`, sibling discovery, source hash, broken-file handling | M1 | M | REG-01 | `core/registry.py` | Spec 11 §3 |
| [ ] | REG-03 | Import check with `ast`; `--unsafe-imports` path | M1 | M | REG-02 | `core/import_check.py` | Spec 11 §4 |
| [ ] | REG-04 | CLI group `alphas`: list, show, new (template), lint | M1 | M | REG-02, CLI-01 | `cli/cmd_alphas.py` | Spec 11 §6 |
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
| [ ] | OPT-05 | Grid parsing, expansion, `max_combos`, experiment file loader | M3 | M | REG-01 | `optimize/grid.py` | Spec 12 §2.1, §2.3, §2.4 |
| [ ] | OPT-06 | Constraint evaluator on `ast` | M3 | S | - | `optimize/constraint.py` | Spec 12 §2.2 |
| [ ] | OPT-07 | Train/test split | M3 | S | ENG-03 | `optimize/split.py` | Spec 12 §3 |
| [ ] | OPT-08 | Sweep runner: evaluation, eligibility, ranking, error capture, progress callback, top-k artifacts | M3 | L | OPT-05, OPT-06, OPT-07, ENG-11 | `optimize/runner.py` | Spec 12 §4 |
| [ ] | OPT-09 | Overfitting indicators | M3 | S | OPT-08 | `optimize/overfit.py` | Spec 12 §3.1 |
| [ ] | OPT-10 | `save_optimization`, `save_comparison`, `list_steps`, `delete_run`; atomicity test | M3 | M | OPT-02, OPT-08 | `store/snapshots.py` | Spec 12 §5.4; §7 item 9 |
| [ ] | OPT-11 | Parallel execution with `jobs` | M3 | M | OPT-08 | `optimize/runner.py` | Same result object for `jobs=1` and `jobs=4` |
| [ ] | OPT-12 | Backlog: walk-forward analysis, deflated Sharpe ratio | M6 | L | OPT-09 | `optimize/` | Design note first |

## 11. Lane CLI: Command Line

Spec: [13](13_CLI.md). The command groups for profiles, alphas and data are owned by their feature
lanes (`PRF-06`, `REG-04`, `DAT-07`); this lane provides the framework and the run commands.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | CLI-01 | CLI framework: discovery of `cmd_*.py` in `main.py`; `output.py` with the JSON envelope, `emit`, `fail`, exit codes, consoles; global options; `version` | M1 | M | FND-04 | `cli/main.py`, `cli/output.py`, `cli/cmd_misc.py` | Spec 13 §3.1 to §3.4, §7 |
| [ ] | CLI-02 | Shared run-flag resolution: alpha or strategy, data, profile, `--set`, period | M1 | M | CLI-01, REG-02, PRF-03, DAT-01 | `cli/common.py` | Spec 13 §4.1 |
| [ ] | CLI-03 | `backtest` command with human and JSON output, save and reuse | M1 | M | CLI-02, ENG-03, ENG-05, OPT-02 | `cli/cmd_backtest.py` | Spec 13 §4.2 without compare flags |
| [ ] | CLI-04 | `check` command | M2 | S | CLI-02, ENG-10 | `cli/cmd_check.py` | Spec 06 §8 |
| [ ] | CLI-05 | NDJSON event stream in `output.py`; progress for `backtest` and `optimize` | M3 | S | CLI-01 | `cli/output.py` | Spec 13 §3.5 |
| [ ] | CLI-06 | `optimize` command | M3 | M | CLI-02, OPT-08, OPT-10 | `cli/cmd_optimize.py` | Spec 13 §4.4 |
| [ ] | CLI-07 | `runs` group: list, show, export, delete | M3 | M | CLI-01, OPT-10 | `cli/cmd_runs.py` | Spec 13 §4.5 |
| [ ] | CLI-08 | `ta list` and `metrics list` | M2 | S | CLI-01, TA-01, ENG-04 | `cli/cmd_misc.py` | Spec 13 §2 |
| [ ] | CLI-09 | JSON Schema files for every `v1` schema and the validation test harness | M3 | M | CLI-03 | `cli/schemas/`, `tests/integration/test_json_schemas.py` | Spec 13 §5; every command's output validates |
| [ ] | CLI-10 | Remove the prototype `serve` command, the server package, the `history` alias and their dependencies and tests | M1 | S | CLI-01 | `server/` (delete), `tests/test_server.py` (delete), `pyproject.toml` via FND | Spec 13 §9 item 7 |
| [ ] | CLI-11 | Error-path tests: one per error class, checking exit code and `error.code` | M2 | S | CLI-03 | `tests/integration/test_cli_errors.py` | Spec 13 §3.4 table covered |
| [ ] | CLI-12 | `backtest --compare`, `--benchmark`, risk override flags, `--combine` | M2 | S | CLI-03, ENG-12, ENG-15 | `cli/cmd_backtest.py` | Spec 13 §4.2 complete |

## 12. Lane DAT: Data

Spec: [14](14_DATA_LOADING_AND_INGESTION.md).

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | DAT-01 | `load_data`: formats, aliases, datetime normalization, sorting, interval inference | M1 | M | FND-06, PRF-02, SER-05 | `data/loader.py` | Spec 14 §2, §3 |
| [ ] | DAT-02 | `validate_panel` error rules and `ValidationReport` | M1 | M | FND-06 | `data/validate.py` | Spec 14 §4 error rules, one failing fixture each |
| [ ] | DAT-03 | Sample generator (stocks, futures, intraday), deterministic; regenerate the committed sample | M1 | M | PRF-02 | `data/sample.py`, repository `data/sample_vn30_panel.parquet` | Spec 14 §7; byte-identical for the same seed |
| [ ] | DAT-04 | File and directory fingerprint | M1 | S | - | `data/fingerprint.py` | Spec 14 §5 |
| [ ] | DAT-05 | Validation warning rules that need the calendar | M2 | S | DAT-02, PRF-02 | `data/validate.py` | Spec 14 §4 warning rules |
| [ ] | DAT-06 | `adj_factor` derivation from `adj_close`; tests of adjusted and raw columns together with `DataFrame` | M2 | S | DAT-01, SER-05 | `data/loader.py` | Spec 14 §2 last paragraph; Spec 03 §1.4 |
| [ ] | DAT-07 | CLI group `data`: inspect, validate, sample, convert | M1 | M | DAT-01, DAT-02, DAT-03, CLI-01 | `cli/cmd_data.py` | Spec 14 §6 |
| [ ] | DAT-08 | Fetchers: design note, then the first source | M6 | L | D-27 review | `data/sources/` | Spec 14 §8 constraints met |

## 13. Lane LIV: Paper and Live Trading

Spec: [15](15_LIVE_AND_PAPER_TRADING.md). Starts after M3 is accepted.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | LIV-01 | `BarBuffer` | M5 | M | SER-05 | `live/buffer.py` | Spec 15 §4.2 |
| [ ] | LIV-02 | `BarFeed` protocol and `ReplayFeed` | M5 | M | DAT-01 | `live/feed.py` | Spec 15 §4.1; replay at maximum and real-time speed |
| [ ] | LIV-03 | `Broker` protocol, `BrokerAccountView`, broker contract test suite | M5 | M | ACC-01 | `live/broker.py`, `tests/integration/broker_contract.py` | Spec 15 §4.3 |
| [ ] | LIV-04 | `MockBroker` on the backtest accounts and fill model | M5 | M | LIV-03, ENG-06, ACC-06 | `live/mock_broker.py` | Passes the broker contract suite |
| [ ] | LIV-05 | `StateStore` with the control table | M5 | M | - | `live/state.py` | Spec 15 §7 |
| [ ] | LIV-06 | `LiveEngine` loop with injected clock | M5 | L | LIV-01 to LIV-05, RSK-07 | `live/engine.py` | Spec 15 §5 |
| [ ] | LIV-07 | Order-level checks and idempotent order ids | M5 | M | LIV-06 | `live/checks.py` | Spec 15 §6 |
| [ ] | LIV-08 | Replay parity test against the backtest | M5 | M | LIV-06 | `tests/integration/test_replay_parity.py` | Spec 06 §6; Spec 15 §11 item 3 |
| [ ] | LIV-09 | `pbt signal` | M5 | M | ENG-13, CLI-02 | `cli/cmd_signal.py` | Spec 15 §2, §8; §11 item 2 |
| [ ] | LIV-10 | `pbt paper`, `pbt live status / pause / resume / kill`, the `KILL` file | M5 | M | LIV-06, LIV-07 | `cli/cmd_paper.py`, `cli/cmd_live.py` | Spec 15 §7, §8 |
| [ ] | LIV-11 | Restart recovery and drill tests | M5 | M | LIV-10 | `live/engine.py`, `tests/integration/test_live_restart.py` | Spec 15 §7.1; §11 item 4 |
| [ ] | LIV-12 | **Design review, then a human-led task.** First real broker adapter and feed | M6 | L | LIV-11, Q-10 | `live/brokers/` | Spec 15 §9, §10 |

## 14. Lane WEB: Web UI

Spec: [16](16_WEB_UI.md). Starts after `CLI-09` (schemas frozen). After `WEB-01` to `WEB-07`, the
four page tasks run in parallel.

| | ID | Task | MS | Size | Depends on | Files | Done when |
|---|---|---|---|---|---|---|---|
| [ ] | WEB-01 | Scaffold: Next.js project, lint, formatting, test runners, theme tokens, root layout and navigation | M4 | M | - | `web/` base files | `npm run check` passes; empty pages render |
| [ ] | WEB-02 | Bridge `pbt.ts` with `PbtError`; tests against a fake `pbt` script | M4 | M | WEB-01 | `web/src/lib/pbt.ts` | Spec 16 §5 |
| [ ] | WEB-03 | Type generation from the JSON schemas and the CI check | M4 | S | WEB-01, CLI-09 | `web/src/lib/types.gen.ts`, script | Spec 16 §9 item 2 |
| [ ] | WEB-04 | Argument builders and server-side input validation | M4 | M | WEB-02, WEB-03 | `web/src/lib/args.ts` | Spec 16 §5.1, every rule tested |
| [ ] | WEB-05 | Job registry, jobs API, server-sent events, cancel | M4 | M | WEB-02 | `web/src/lib/jobs.ts`, `web/src/app/api/jobs/` | Spec 16 §6 |
| [ ] | WEB-06 | Query API routes: alphas, profiles, data, runs, export | M4 | S | WEB-04 | `web/src/app/api/` (query routes) | Routes return CLI data unchanged |
| [ ] | WEB-07 | Shared components: equity and drawdown charts, tables, parameter and risk forms | M4 | L | WEB-03 | `web/src/components/` | Storybook-style examples or component tests for each |
| [ ] | WEB-08 | Backtest page | M4 | M | WEB-05, WEB-06, WEB-07 | `web/src/app/backtest/` | Spec 16 §7.1 |
| [ ] | WEB-09 | Optimize page with grid builder and heatmap | M4 | L | WEB-05, WEB-06, WEB-07 | `web/src/app/optimize/` | Spec 16 §7.2; §9 item 7 |
| [ ] | WEB-10 | Runs list and run detail pages | M4 | M | WEB-06, WEB-07 | `web/src/app/runs/` | Spec 16 §7.3 |
| [ ] | WEB-11 | Alphas and profiles pages with the YAML validator | M4 | M | WEB-06, WEB-07 | `web/src/app/alphas/`, `web/src/app/profiles/` | Spec 16 §7.4 |
| [ ] | WEB-12 | `pbt ui` command and the three end-to-end tests | M4 | M | WEB-08, WEB-09, WEB-10 | `cli/cmd_ui.py`, `web/tests/` | Spec 16 §8; §9 item 8 |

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
| [ ] | DOC-01 | Rewrite `setup.sh`: steps, flags, no writes outside the repository by default, idempotent | M0 | M | FND-01 | `setup.sh` | Spec 18 §2; smoke test step enabled once `CLI-03` lands |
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
| [ ] | QA-03 | Performance tests and the nightly job with baselines | M2 | M | ENG-03 | `tests/perf/` | Spec 20 §10; budgets of Spec 02 §7 |
| [ ] | QA-04 | **Human task, once per milestone.** Acceptance walk-through of every spec checklist in the milestone and the demo script | M1 | M | milestone tasks done | `specs/acceptance/M<n>.md` | Spec 20 §11 |
| [ ] | QA-05 | Golden update flag, hypothesis profiles, coverage gates per package | M1 | S | FND-02 | `tests/conftest.py`, CI config | Spec 20 §5, §6, §8 |

---

## 18. What can start when

This is the order that keeps people unblocked. Tasks on one line can run in parallel.

### Milestone M0 (foundation)

| Wave | Tasks |
|---|---|
| 1 | `FND-01`, `FND-11`, `FND-12` |
| 2 | `FND-02`, `FND-03`, `DOC-01` |
| 3 | `FND-04`, `FND-05`, `FND-06`, `FND-07`, `FND-08` |
| 4 | `FND-09` (freeze), then `FND-10` |

### Milestone M1 (research core)

| Wave | Tasks |
|---|---|
| 1 | `SER-01`, `SER-06`, `PRF-01`, `ACC-01`, `ACC-03`, `RSK-04`, `REG-01`, `ENG-01`, `ENG-04`, `ENG-05`, `OPT-01`, `CLI-01`, `DAT-02`, `DAT-04`, `QA-05`, `DOC-06` |
| 2 | `SER-02`, `SER-04`, `SER-05`, `TA-01`, `PRF-02`, `PRF-03`, `ACC-04`, `RSK-01`, `REG-02`, `ENG-02`, `CLI-10` |
| 3 | `SER-03`, `TA-02`, `PRF-04`, `PRF-06`, `PRF-08`, `ACC-02`, `RSK-02`, `REG-03`, `REG-04`, `REG-07`, `ENG-09`, `DAT-01`, `DAT-03`, `OPT-02` |
| 4 | `SER-07`, `TA-03` to `TA-09`, `ACC-05`, `PRF-07`, `CLI-02`, `DAT-07`, `OPT-03`, `OPT-04` |
| 5 | `ENG-03`, then `ENG-11`, `ENG-14` (basic scenario), `REG-05`, `CLI-03`, `DOC-02` |
| 6 | `QA-04` (M1 acceptance) |

### Milestone M2 (trust)

| Wave | Tasks |
|---|---|
| 1 | `ACC-06`, `RSK-05`, `ENG-06`, `ENG-10`, `ENG-13`, `ENG-15`, `TA-10` to `TA-15`, `PRF-05`, `DAT-05`, `DAT-06`, `QA-02`, `QA-03`, `CLI-08`, `CLI-11`, `SER-08` |
| 2 | `ACC-07`, `ACC-09`, `RSK-03`, `RSK-06`, `RSK-07`, `ENG-12`, `CLI-04`, `REG-06` |
| 3 | `ACC-08`, `RSK-08`, `RSK-09`, `ENG-07`, `ENG-08`, `CLI-12`, `REG-08`, `ENG-14` (remaining scenarios) |
| 4 | `QA-04` (M2 acceptance) |

### Milestone M3 (research workflow)

| Wave | Tasks |
|---|---|
| 1 | `OPT-05`, `OPT-06`, `OPT-07`, `CLI-05` |
| 2 | `OPT-08` |
| 3 | `OPT-09`, `OPT-10`, `OPT-11` |
| 4 | `CLI-06`, `CLI-07`, `CLI-09` |
| 5 | `DOC-03`, `DOC-04`, `DOC-05`, `QA-01`, then `QA-04` (M3 acceptance) |

### Milestones M4, M5, M6

| Milestone | Order |
|---|---|
| M4 | `WEB-01` -> `WEB-02`, `WEB-03` -> `WEB-04`, `WEB-05`, `WEB-07` -> `WEB-06` -> `WEB-08`, `WEB-09`, `WEB-10`, `WEB-11` in parallel -> `WEB-12` |
| M5 | `LIV-01`, `LIV-02`, `LIV-03`, `LIV-05`, `LIV-09` in parallel -> `LIV-04` -> `LIV-06` -> `LIV-07`, `LIV-08` -> `LIV-10` -> `LIV-11` |
| M6 | `LIV-12` (after the design review), `TUI-01` to `TUI-03`, `TA-16`, `OPT-12`, `DAT-08`, each independent |

M4 and M5 do not depend on each other. With enough people they run at the same time.

## 19. Critical path

The shortest chain from an empty repository to the first trustworthy backtest:

```
FND-03 -> FND-05 -> FND-09 -> SER-01 -> SER-05 -> ENG-03 -> ENG-11 -> ENG-14 -> CLI-03 -> QA-04 (M1)
                         \-> ACC-01 -> ACC-04 ----^
                         \-> RSK-01 -> RSK-02 ----^
                         \-> REG-01 --------------^
```

`ENG-03` is the meeting point of four lanes. Protect it: its inputs (`ACC-04`, `RSK-02`, `REG-01`,
`SER-05`, `ENG-02`) should be the first M1 tasks assigned, and their fakes from `FND-10` let
`ENG-03` start before they are finished.
