# Spec 20: Testing and Quality

| | |
|---|---|
| **Status** | Ready |
| **Owner lane** | QA (framework), every lane (its own tests) |
| **Related** | [19 Coding rules](19_CODING_RULES.md), [21 Team workflow](21_TEAM_WORKFLOW.md) |

---

## 1. Why testing is strict here

A trading backtest can be wrong in ways that look like success: a look-ahead bug or an accounting
slip makes results better, not worse. Nobody notices by looking at the output. So correctness is
defended by tests of **invariants** and by **hand-checked scenarios**, not by eyeballing equity
curves.

## 2. Test layout

```
tests/
├── conftest.py                    # global fixtures: registry reset, temp dirs, fixed clock
├── fixtures/
│   ├── panels.py                  # panel builders
│   ├── fakes.py                   # FakeAccount, FakeBroker, FixedClock
│   └── profiles.py                # small test profiles
├── unit/
│   ├── core/test_series.py ...    # mirrors the package tree, one test file per module
│   ├── ta/test_ts_trend.py ...
│   ├── engine/ ...
│   └── ...
├── integration/                   # several modules together, CLI end to end
├── golden/                        # stored expected outputs with their explanation
│   ├── ta/                        # reference indicator values
│   ├── backtest_basic/
│   └── ...
├── perf/                          # performance tests (nightly)
├── reference/                     # optional Python oracle of the ledger (not shipped)
└── test_architecture.py           # layering and import bans (Python side)

crates/vt-core/
├── src/**/*.rs                    # Rust unit tests next to the code (#[cfg(test)])
├── tests/                         # Rust integration tests: architecture.rs, golden.rs, properties.rs
└── benches/                       # criterion benchmarks
```

Rule: **one test file per source module**, same relative path. Two developers working on two
modules never edit the same test file. In Rust the unit tests of a module live in that module's
`#[cfg(test)]` block, so the same rule holds by construction.

**Shared golden files.** The expected values of the worked examples and golden scenarios
(`tests/golden/`) are read by both `cargo test` and `pytest`, so the Rust core and the Python API are
checked against the same numbers ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 12).

### 2.1 Markers

| Marker | Meaning | Runs in |
|---|---|---|
| (none) | Fast unit test, under 0.2 s each | Every pull request |
| `integration` | Uses files, the CLI or several layers | Every pull request |
| `golden` | Compares against stored output | Every pull request |
| `slow` | Over 2 s | Nightly and before release |
| `perf` | Checks a time budget | Nightly |
| `reference` | Needs TA-Lib installed (used to regenerate golden values) | Manual |
| `network` | Calls the real Binance public API | Manual only, never in CI |

Rust tests have no markers: `cargo test` runs everything fast; long property runs use the `PROPTEST_CASES`
environment variable (default 256, nightly 5,000).

## 3. What each kind of code must have

| Code | Required tests |
|---|---|
| `Series` / `DataFrame` method | Value test on a hand-written panel; **two-symbol isolation** (result for A unchanged when B is present); null behaviour; type errors |
| `ta` operator | The six rules in [Spec 05](05_TA_OPERATOR_CATALOG.md), section 9: hand case, panel isolation, prefix property, nulls, reference comparison, memory class |
| Loop kernel | Comparison with a slow reference implementation on random input; prefix property |
| Profile field or rule | Valid case, invalid case with the exact problem text, YAML round trip |
| Calendar function | Weekday, weekend, holiday, year boundary, 24x7 profile |
| Rust module (any) | `cargo test` unit tests, `clippy` clean, a doc comment per public item; a binding test in Python for every function exposed through `_core` |
| Simulated account | The shared behaviour suite (a Rust `account_suite` run against `SimAccount` and a fake) plus `SimAccount` cases; property tests in section 5 |
| Reconciler | Worked examples E1 to E10 of [Spec 08](08_SIMULATED_ACCOUNT_AND_RECONCILER.md) as Rust tests and golden files; property tests; determinism |
| Weight pipeline, stops, breakers | Worked examples W1 to W9 of [Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md); property tests; symmetry test for stops |
| Backtest engine (Rust ledger and Python wrapper) | Golden scenarios through `cargo test` and through `backtest()`; invariants in section 4; determinism; thread-count invariance |
| Metric | Hand-computed value on a short equity series; the `None` cases |
| Binding (`vt-py`) | Frame round trip and zero-copy check, dict validation errors, exception mapping, `CancelFlag`, progress cadence, GIL release with two threads, enum and default contract tests ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 9) |
| Binance client and feed | Recorded REST pages and WebSocket messages in `tests/fixtures/binance/`; pagination, closed-bar filter, reconnect with backfill, rate-limit retry; a grep test that no order endpoint appears |
| Snapshot store | Round trip; pagination; atomic write under a simulated crash; migration from an empty file |
| CLI command | Markdown output golden test (stable text, no colour codes, every table row has the same cell count); `--json` validated against the schema; each error path's exit code; for long commands, the progress events and the cancel path (exit code 4, no partial output) |
| Alpha in the playbook | Runs on the sample; passes `check_alpha`; output type and alignment |
| Bug fix | A test that fails before the fix and passes after it |

## 4. System invariants

These are tested in `tests/integration/test_invariants.py` over several alphas, profiles and random
seeds. A change that breaks one is wrong, whatever else it improves.

| # | Invariant |
|---|---|
| I1 | **Accounting identity.** At every bar, equity equals cash plus the signed value of all positions, and `equity - initial_cash` equals realized PnL plus unrealized PnL minus fees, within `1e-6` relative. |
| I2 | **No future fill.** Every fill's timestamp is later than the decision time of the order that caused it. |
| I3 | **No future data.** Appending arbitrary bars after `end` does not change any output. |
| I4 | **Prefix property.** Every registered `ta` operator and every playbook alpha passes the prefix test on the sample data. The list is enumerated automatically from the registries, so a new operator is covered without anyone remembering. |
| I5 | **Trading rules hold.** Every traded quantity is a multiple of the symbol's quantity step, at least its minimum quantity, and every non-exit order is at least its minimum notional. Without shorts and with leverage 1, cash and positions are never negative. Gross exposure never exceeds `equity * max_leverage`. |
| I6 | **Limits hold.** After the pipeline, enabled caps are satisfied and no weight exceeds its raw absolute value. |
| I7 | **Determinism.** Two identical runs produce byte-identical Parquet outputs. |
| I8 | **Positions frame causality.** `price_time <= datetime` on every row. |
| I9 | **JSON contract.** Every `--json` output validates against its schema file. |
| I10 | **Public API.** The exported names equal the stored list. |

## 5. Property-based tests

Written with `proptest` in Rust (for the core) and `hypothesis` in Python (for the wrappers and the
API). Kept small (default 100 to 256 examples) so they stay fast; a nightly profile runs thousands.

| Target | Property |
|---|---|
| `round_toward_zero` | Result is a multiple of the step, has the sign of the input, and is within one step of it |
| Simulated account + reconciler | For random targets and prices on a long-only profile with leverage 1: I5 holds after applying the intents at the decision prices |
| Simulated account with shorts | For random fill sequences: I1 holds; flipping all signs and mirroring prices mirrors the PnL |
| Weight pipeline | I6; balanced mode gives zero net; output is unchanged when the input is already allowed |
| Grid expansion | The count equals the product of lengths minus the filtered ones; order is stable |
| Fingerprint | Stable for equal bytes; different after a one-byte change |

## 6. Golden tests

A golden test stores an expected output that a person has checked.

| Rule | Detail |
|---|---|
| Location | `tests/golden/<name>/` with input, expected output (CSV or JSON, readable in a diff) and a `README.md` explaining how the numbers were obtained |
| Size | Small enough to verify by hand: a dozen bars, a few symbols |
| Update | `pytest --update-golden` rewrites the files. The pull request must explain **why** the expected output changed. A reviewer from the ENG lane must approve. |
| Never | Regenerate a golden file just to make a failing test pass |

Indicator reference values in `tests/golden/ta/` are produced by
`scripts/make_ta_reference.py`, which needs TA-Lib. The script and its version are recorded in the
golden directory. CI never needs TA-Lib.

## 7. Fixtures

| Fixture | Content |
|---|---|
| `tiny_panel` | 2 symbols x 10 daily bars with round numbers, written out in the fixture file so tests can state expected values |
| `make_panel(symbols, bars, seed, interval)` | Synthetic panel from the sample generator |
| `trend_panel`, `flat_panel`, `gap_panel` | One symbol each with a known shape, for stops and fills |
| `unbalanced_panel` | A late listing and a halt |
| `test_profile`, `test_profile_short` | Minimal profiles with simple numbers (lot 0.01, min notional 5, fee 10 bps); the second allows shorts and leverage 2 |
| `fake_account` | In-memory `Account` with scripted answers, for reconciler tests |
| `fixed_clock` | `Clock` returning a set time |
| `tests/fixtures/alphas/leaky.py` | An alpha that normalizes by a whole-sample statistic through a custom route, used to prove that the prefix test fails when it should |
| `clean_registries` (autouse) | Clears alpha, operator and profile registrations made by a test |
| `store` | `SnapshotStore` on a temp file |

Tests must not use real market data. Only the committed synthetic sample and fixtures.

## 8. Coverage

| Package | Minimum line coverage |
|---|---|
| `crates/vt-core` (Rust, `cargo llvm-cov`) | 90% |
| `core`, `risk`, `engine` (Python) | 90% |
| `ta`, `data`, `optimize`, `store` (Python) | 85% |
| `cli` | 75% |
| `paper` (from M5) | 80% |
| Whole package | 85% |

**[CI]** The build fails below these numbers. Coverage is a floor, not a goal: a module at 100%
without the invariants of section 4 is not well tested.

## 9. CI pipeline

| Job | Trigger | Steps |
|---|---|---|
| `rust` | Every push | `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`, `cargo test`, `cargo deny check`, `cargo llvm-cov` gate |
| `lint` | Every push | `ruff format --check`, `ruff check` |
| `build` | Every push, Linux, macOS, Windows | `maturin build`, install the wheel in a clean virtual environment, import smoke test |
| `types` | Every push | `mypy vector_trading` |
| `test` | Every push, Python 3.11 and 3.12, minimum and latest Python Polars | `maturin develop`, then `pytest -m "not slow and not perf and not reference and not network"` with coverage |
| `contracts` | Every push | Architecture tests (Python and Rust), public API test, enum and default contract tests, JSON schema tests |
| `web` | When `web/` or `cli/schemas/` changes | `npm run check`, unit tests, type generation check |
| `nightly` | Daily | `slow`, `perf`, `criterion` benchmarks with baseline comparison, the large proptest and hypothesis profiles, end-to-end flows |
| `docs` | When `README.md` or `skills/` changes | Runs every documented command |

A pull request needs all push-triggered jobs green and one approving review from the owning lane.

## 10. Performance tests

- Budgets are the tables in [Spec 02](02_ARCHITECTURE.md), section 7 and [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md), section 13. Rust budgets are `criterion` benchmarks.
- Each test runs the operation three times and compares the best time with the budget times a
  machine factor read from an environment variable (default 1.0), so slower CI machines can be
  calibrated once.
- A regression of more than 30% against the stored baseline fails the nightly job and opens a task.

## 11. Manual acceptance at the end of a milestone

For each milestone the QA lane:

1. Walks through the acceptance checklist of every spec in the milestone and marks each item
   pass or fail in `specs/acceptance/M<n>.md` (created at that time).
2. Runs the milestone's demo script from [Spec 22](22_ROADMAP_AND_MILESTONES.md) on a clean checkout.
3. Files a task for every failed item. The milestone closes when the list is empty or the project
   manager accepts the remaining items in writing.

## 12. Flaky tests

A test that fails without a code change is a bug with priority over feature work. It is fixed or
deleted within two working days. It is never marked "retry".

## 13. Acceptance checklist

- [ ] The directory layout of section 2 exists and CI runs the jobs of section 9.
- [ ] The fixtures of section 7 exist and are documented in `tests/fixtures/README.md`.
- [ ] `tests/integration/test_invariants.py` covers I1 to I10.
- [ ] Operators and playbook alphas are enumerated automatically for I4.
- [ ] Coverage gates are enforced.
- [ ] `pytest --update-golden` exists and is documented.

## 14. Tasks

`QA-01` to `QA-05`, `FND-02`, `FND-10`, `TA-02` on the [task board](23_TASK_BOARD.md).
