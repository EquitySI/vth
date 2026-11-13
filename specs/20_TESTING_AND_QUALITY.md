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

Almost all tests are Rust ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 13). Python tests exist
only for what is Python: the playbook alphas, the alpha host seam, the stubs and the `pbt` launcher.

```
crates/<crate>/
├── src/**/*.rs                    # unit tests next to the code (#[cfg(test)]), one block per module
├── tests/                         # integration tests: architecture.rs, golden.rs, properties.rs,
│                                  #   invariants.rs (vt-app), json_schemas.rs and cli_*.rs (vt-cli)
├── fixtures/                      # panel builders, fake accounts, fake alphas (FnAlpha), fixed clock
└── benches/                       # criterion benchmarks

tests/
├── python/                        # pytest: playbook alphas, host and decorator rules, stubs,
│   │                              #   console script end to end (subprocess), perf
│   ├── conftest.py                # registry reset, temp dirs
│   └── test_*.py                  # one file per concern
├── golden/                        # stored expected outputs with their explanation, read by both suites
│   ├── ta/                        # reference indicator values
│   ├── backtest_basic/
│   └── ...
├── fixtures/                      # small data files; tests/fixtures/alphas/leaky.py
└── reference/                     # optional Python oracle of the ledger (not shipped)
```

Rule: **one test block or file per source module**, same relative path. Two developers working on two
modules never edit the same test file; in Rust the unit tests of a module live in that module's
`#[cfg(test)]` block, so the rule holds by construction.

**Shared golden files.** The expected values of the worked examples and golden scenarios
(`tests/golden/`) are read by both `cargo test` and `pytest`, so the Rust engine and the Python API
are checked against the same numbers.

### 2.1 Markers and profiles

| Marker (Python) / mechanism (Rust) | Meaning | Runs in |
|---|---|---|
| (none) | Fast unit test, under 0.2 s each | Every pull request |
| `integration` / files under `crates/*/tests/` | Uses files, the CLI or several layers | Every pull request |
| `golden` | Compares against stored output | Every pull request |
| `slow` / `#[ignore]` run with `--ignored` | Over 2 s | Nightly and before release |
| `perf` / `criterion` | Checks a time budget | Nightly |
| `reference` | Needs TA-Lib installed (used to regenerate golden values) | Manual |
| `network` / `#[ignore]` with the `network` feature | Calls the real Binance public API | Manual only, never in CI |

Property tests use the `PROPTEST_CASES` environment variable (default 256, nightly 5,000).

## 3. What each kind of code must have

| Code | Required tests |
|---|---|
| `Series` / `DataFrame` method | Value test on a hand-written panel; **two-symbol isolation** (result for A unchanged when B is present); null behaviour; type errors; the same method called from Python through the host |
| `ta` operator | The six rules in [Spec 05](05_TA_OPERATOR_CATALOG.md), section 9: hand case, panel isolation, prefix property, nulls, reference comparison, memory class |
| Loop kernel | Comparison with a slow reference implementation on random input (`proptest`); prefix property |
| Profile field or rule | Valid case, invalid case with the exact problem text, YAML round trip |
| Calendar function | Weekday, weekend, holiday, year boundary, 24x7 profile |
| Simulated account | The shared behaviour suite (run against `SimAccount` and a fake) plus `SimAccount` cases; property tests in section 5 |
| Reconciler | Worked examples E1 to E10 of [Spec 08](08_SIMULATED_ACCOUNT_AND_RECONCILER.md) as tests and golden files; property tests; determinism |
| Weight pipeline, stops, breakers | Worked examples W1 to W9 of [Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md); property tests; symmetry test for stops |
| Backtest engine | Golden scenarios through `cargo test` (Rust fake alphas) and through the Python `backtest()` (Python alphas); invariants in section 4; determinism; thread-count invariance |
| Metric | Hand-computed value on a short equity series; the `None` cases |
| Alpha host (`vt-py`) | Decorator rules and errors, parameter coercion, Python exceptions mapped to `AlphaError`, GIL release with two threads, guard flags isolated per thread, `@register_ta` custom operator, banned methods raised from Python, stubs checked with `mypy.stubtest` |
| Binance client and feed | Recorded REST pages and stream messages in `tests/fixtures/binance/`; pagination, closed-bar filter, reconnect with backfill, rate-limit retry; a grep test that no order endpoint appears |
| Snapshot store | Round trip; pagination; atomic write under a simulated crash; migration from an empty file |
| CLI command | Markdown output golden test (stable text, no colour codes, every table row has the same cell count); `--json` validated against the schema; each error path's exit code; for long commands, the progress events and the cancel path (exit code 4, no partial output) |
| Alpha in the playbook | Runs on the sample through the Python host; passes `check_alpha`; output type and alignment |
| Bug fix | A test that fails before the fix and passes after it |

## 4. System invariants

These are tested in `crates/vt-app/tests/invariants.rs` (Rust fake alphas) and `tests/python/test_invariants.py` (playbook alphas) over several alphas, profiles and random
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

Written with `proptest`. Kept small (default 256 examples) so they stay fast; a nightly profile runs
thousands.

| Target | Property |
|---|---|
| `round_toward_zero` | Result is a multiple of the step, has the sign of the input, and is within one step of it |
| Simulated account + reconciler | For random targets and prices on a long-only profile with leverage 1: I5 holds after applying the intents at the decision prices |
| Simulated account with shorts | For random fill sequences: I1 holds; flipping all signs and mirroring prices mirrors the PnL |
| Weight pipeline | I6; balanced mode gives zero net; output is unchanged when the input is already allowed |
| Grid expansion | The count equals the product of lengths minus the filtered ones; order is stable |
| Fingerprint | Stable for equal bytes; different after a one-byte change |

## 6. Golden tests

A golden test stores an expected output that a person has checked. `cargo insta` snapshots are used for
CLI Markdown and JSON output; they are golden files in the same sense.

| Rule | Detail |
|---|---|
| Location | `tests/golden/<name>/` with input, expected output (CSV or JSON, readable in a diff) and a `README.md` explaining how the numbers were obtained |
| Size | Small enough to verify by hand: a dozen bars, a few symbols |
| Update | `cargo test` with `UPDATE_GOLDEN=1` (and `pytest --update-golden`) rewrite the files. The pull request must explain **why** the expected output changed. A reviewer from the ENG lane must approve. |
| Never | Regenerate a golden file just to make a failing test pass |

Indicator reference values in `tests/golden/ta/` are produced by
`scripts/make_ta_reference.py`, which needs TA-Lib. The script and its version are recorded in the
golden directory. CI never needs TA-Lib.

## 7. Fixtures

Rust fixtures live in the `vt-testkit` dev-only crate. Python tests use small helpers in
`tests/python/` only where a Python test needs them.

| Fixture | Content |
|---|---|
| `tiny_panel` | 2 symbols x 10 daily bars with round numbers, written out in the fixture file so tests can state expected values |
| `make_panel(symbols, bars, seed, interval)` | Synthetic panel from the sample generator |
| `trend_panel`, `flat_panel`, `gap_panel` | One symbol each with a known shape, for stops and fills |
| `unbalanced_panel` | A late listing and a halt |
| `test_profile`, `test_profile_short` | Minimal profiles with simple numbers (lot 0.01, min notional 5, fee 10 bps); the second allows shorts and leverage 2 |
| `FakeAccount` | In-memory `Account` with scripted answers, for reconciler tests |
| `FnAlpha` | A Rust closure used as an alpha (`AlphaProvider`), so backtest, check, optimize and the CLI are tested without Python |
| `FixedClock` | A clock returning a set time |
| `tests/fixtures/alphas/leaky.py` and a Rust `LeakyAlpha` | An alpha that normalizes by a whole-sample statistic, used to prove that the prefix test fails when it should |
| `clean_registries` (autouse, Python) / registry reset helper (Rust) | Clears alpha, operator and profile registrations made by a test |
| `store` | `SnapshotStore` on a temp file |

Tests must not use real market data. Only the committed synthetic sample and fixtures.

## 8. Coverage

| Crate | Minimum line coverage (`cargo llvm-cov`) |
|---|---|
| `vt-core`, `vt-frame`, `vt-app` | 90% |
| `vt-io` | 85% |
| `vt-cli` | 75% |
| Paper trading code (from M5) | 80% |

**[CI]** The build fails below these numbers. Coverage is a floor, not a goal: a module at 100%
without the invariants of section 4 is not well tested. Python files have no coverage gate; the
playbook alphas must run.

## 9. CI pipeline

| Job | Trigger | Steps |
|---|---|---|
| `rust` | Every push | `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`, `cargo test`, `cargo deny check`, `cargo llvm-cov` gate |
| `build` | Every push, Linux, macOS, Windows | `maturin build` (abi3), install the wheel in a clean virtual environment with no other packages, `pbt version`, `pbt backtest -a sample_momentum` |
| `python` | Every push, Python 3.11 and 3.12 | `maturin develop`, `ruff format --check`, `ruff check`, `mypy`, `mypy.stubtest`, `pytest -m "not slow and not perf and not reference and not network"` |
| `contracts` | Every push | Architecture tests (crate and module rules, forbidden `std` calls and crates), public API and stubs test, JSON schema tests, no order endpoint in the tree |
| `web` | When `web/` or `vt-cli/schemas/` changes | `npm run check`, unit tests, type generation check |
| `nightly` | Daily | `slow`, `perf`, `criterion` benchmarks with baseline comparison, the large proptest profile, end-to-end flows |
| `docs` | When `README.md` or `skills/` changes | Runs every documented command |

A pull request needs all push-triggered jobs green and one approving review from the owning lane.

## 10. Performance tests

- Budgets are the tables in [Spec 02](02_ARCHITECTURE.md), section 7 and [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md), section 14, measured by `criterion` benchmarks and a few Python end-to-end timings.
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

- [ ] The layout of section 2 exists and CI runs the jobs of section 9.
- [ ] The fixtures of section 7 exist and are documented in `tests/fixtures/README.md`.
- [ ] The invariant suites cover I1 to I10.
- [ ] Operators and playbook alphas are enumerated automatically for I4.
- [ ] Coverage gates are enforced.
- [ ] The golden update flag exists for Rust and Python and is documented.

## 14. Tasks

`QA-01` to `QA-05`, `FND-02`, `FND-10`, `TA-02` on the [task board](23_TASK_BOARD.md).
