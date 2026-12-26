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

The Rust crates are tested with `cargo test`; the Python application layer ([D-97](24_DECISIONS_AND_OPEN_QUESTIONS.md)),
the alpha host and the binding are tested with `pytest` ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md)
section 13). This is the layout today:

```
crates/<crate>/                    # vt-core, vt-frame, vt-io, vt-py
├── src/**/*.rs                    # unit tests next to the code (#[cfg(test)]), one block per module
└── tests/                         # integration tests, vt-core and vt-frame only:
                                   #   vt-core: purity.rs, golden.rs, backtest_ledger.rs, metrics.rs,
                                   #     account_properties.rs, calendar_edges.rs
                                   #   vt-frame: purity.rs, properties.rs, ta_operators.rs,
                                   #     ta_reference.rs, ta_memory.rs

tests/                             # pytest (testpaths = ["tests"] in pyproject.toml)
├── conftest.py                    # the golden fixture, loopback TestClient
├── test_*.py                      # repository checks: names, CI workflows, compose files, README
│                                  #   commands, setup script, file size
├── python/                        # Series and DataFrame from Python, alpha host, services, bots,
│                                  #   chat drivers, connectors, execution, schedules; panels.py helpers
├── cli/                           # commands through the Typer app in a temporary home (conftest.py)
├── api/                           # the server's routes through TestClient (conftest.py)
├── services/                      # service tests that need no server or CLI
├── golden/                        # stored expected outputs, each set with its README.md
│   ├── ta/                        # reference indicator values
│   ├── backtest_basic/  backtest_shorts/  backtest_stops/
│   └── connector_valuation/
└── stubtest_allowlist.txt         # allowlist of make check-stubs
```

There is no `tests/fixtures/` directory, no `tests/reference/` oracle, no benchmark directory and no
Rust test-helper crate today: fixtures live in the conftest files and next to the tests that use
them (section 7).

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

They are tested over every playbook alpha, three market settings (spot, a perpetual with shorts and
caps, a stock panel with board lots) and seeded random panels, on the real stack, in
`tests/python/test_invariants.py` (I1 to I8 and I10; I9 waits for the JSON Schema files, section 13 of
[Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md)). Each check is also run on a copy with one deliberate
defect and must fail there. Some are also checked on their own: I1 and I5 by property tests in
`crates/vt-core/tests/account_properties.rs`, the prefix property of I4 for `Series` in
`crates/vt-frame/tests/properties.rs` and for alphas through the check service in
`tests/python/test_prefix_check.py`. A change that breaks one is wrong, whatever else it improves.

| # | Invariant |
|---|---|
| I1 | **Accounting identity.** At every bar, equity equals cash plus the signed value of all positions, and `equity - initial_cash` equals realized PnL plus unrealized PnL minus fees, within `1e-6` relative. |
| I2 | **No future fill.** Every fill's timestamp is later than the decision time of the order that caused it. |
| I3 | **No future data.** Appending arbitrary bars after `end` does not change any output. |
| I4 | **Prefix property.** Every registered `ta` operator and every playbook alpha passes the prefix test on the sample data. The list is enumerated automatically from the registries, so a new operator is covered without anyone remembering. |
| I5 | **Trading rules hold.** Every traded quantity is a multiple of the symbol's quantity step, at least its minimum quantity, and every non-exit order is at least its minimum notional. Without shorts and with leverage 1, cash and positions are never negative. After fills at the decision price, gross exposure is at most the larger of `equity * max_leverage` and the gross exposure before the decision: an account at or under the limit before a decision is at or under it after, while `max_leverage * fee_rate < 1` (Spec 08, sections 3.4 and 4.4). |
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

There is no shared fixture crate or fixture directory. Fixtures live next to the tests that use them:

| Fixture | Where | Content |
|---|---|---|
| `golden` | `tests/conftest.py` | Compares a value with a file under `tests/golden/`; rewrites it only with `--update-golden` or `UPDATE_GOLDEN=1` |
| `loopback_test_client` (autouse) | `tests/conftest.py` | Every `TestClient` calls a loopback base URL |
| `home`, `vth` | `tests/cli/conftest.py` | A temporary home and a runner of the CLI in process <!-- kept name (Spec 36): the test fixture --> |
| `home`, `client`, `sample` | `tests/api/conftest.py` | The server on a temporary home with the sample data |
| `no_leaked_background_jobs` (autouse) | `tests/api/conftest.py` | Fails a test that leaves a background job running |
| `make_panel`, `two_symbols`, `only_a` | `tests/python/panels.py` | Small hand-written panels for the `Series` and `DataFrame` tests |
| A leaky alpha | `tests/python/test_prefix_check.py` | An alpha that normalizes by a whole-sample statistic, to prove that the prefix test fails when it should |
| Rust fake alphas and panels | the test files of `crates/vt-core/tests/` and `crates/vt-frame/tests/` | Built in each file, for example the golden scenarios of `golden.rs` |

Tests must not use real market data. Only the committed synthetic sample and fixtures.

## 8. Coverage

| Code | Minimum line coverage | Checked by |
|---|---|---|
| `vt-core`, `vt-frame` | 90% | `make coverage-rust` (`cargo llvm-cov` per crate) |
| `vt-io` | 85% | `make coverage-rust` |
| The package `vector_trading/` as a whole | 85% | `.github/workflows/check_coverage.py` on `pytest --cov` output |
| Its subpackages named in `check_coverage.py` (for example `cli` 75%) | the floor listed there | `.github/workflows/check_coverage.py` |

**[CI]** The `coverage-rust` jobs of `ci.yml` run `make coverage-rust`, one crate each, and the
`coverage` job runs `check_coverage.py`; a pull request fails below these numbers. `make check` runs
neither. Coverage is a floor, not a goal: a module at 100% without the invariants of section 4 is
not well tested.

## 9. CI pipeline

The workflows are in `.github/workflows/`. The checks of the pull request are the gate: before a
push, a developer runs the tests of what changed, not the whole suite. Together the checks cover
`make check-all` except the logic gate ([Spec 43](43_LOGIC_PROOF.md)), which runs locally.

Every workflow of a pull request starts on every pull request. Its `changes` job compares the merge
commit with its base, and a job whose files did not change is skipped, which counts as passed. A
job that runs as a matrix behind such a filter has one more job that sums up its parts (`web-e2e`,
`tui`): that one is the check to require, not the parts.

| Workflow, job | Trigger | Steps |
|---|---|---|
| `ci.yml` `lint` | Pull request | `ruff format --check .`, `ruff check .`, `python scripts/check_names.py` |
| `ci.yml` `types` | Pull request | `mypy vector_trading` |
| `ci.yml` `rust` | Pull request | `cargo fmt --all --check`, `cargo clippy --workspace --all-targets -- -D warnings`, `cargo test --workspace` |
| `ci.yml` `coverage-rust` | Pull request | `make coverage-rust`, one job for each crate |
| `ci.yml` `dependencies` | Pull request | `cargo deny check bans licenses sources` |
| `ci.yml` `advisories` | Pull request that changes a `Cargo.toml`, `Cargo.lock` or `deny.toml` | `cargo deny check advisories` |
| `ci.yml` `test` | Pull request and push to `main`, Python 3.12 | In parts by folder and first letter that run at the same time: `pip install -e '.[dev]'` (builds the extension), `pytest -n 4 -m "not slow and not perf and not reference and not network"` with coverage; one part also runs the tests marked `serial` alone and `make check-stubs` |
| `ci.yml` `coverage` | After every part of `test` | The coverage of all parts combined, `check_coverage.py` |
| `nightly.yml` | Daily and by hand | The parts of `test` on Python 3.11, and on 3.12 with the large `hypothesis` profile; `pytest` with `slow`, with `perf` and with `integration`; `cargo deny check advisories` |
| `web.yml` `web` | Pull request that changes `web/` | `npm ci`, `npm run check` |
| `web.yml` `web-e2e` | Pull request that changes `web/`, the package, a crate or `alphas/` | `make web-e2e`, split by spec file into parts that run at the same time |
| `web.yml` `mobile-e2e` | Pull request that changes `apps/mobile/`, the package, a crate or `alphas/` | `make mobile-e2e` |
| `docs.yml` | Pull request that changes `docs/`, `README.md`, `skills/`, the package or a crate | `vth --help` and an import of the package |
| `apps-tui.yml` `tui` | Pull request that changes `apps/tui/` | On Linux, macOS and Windows: `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`, `cargo test` |
| `apps-desktop.yml` `desktop`, `allowlist` | Pull request that changes `apps/desktop/` or the package | `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`, `cargo test --lib`; the committed command allow-list matches the CLI |
| `release.yml` | A pushed `v*` tag, or by hand (dry run by default) | Build the wheels, the desktop installers and the terminal UI binaries and attach them to a GitHub release |
| `mobile-release.yml` | A published release or a pushed `mobile-v*` tag | Build the phone app and attach it to the release |

`make check` runs the steps of `lint`, `types`, `rust` and `dependencies`, and `pytest` without the
stubs and the coverage gate (Spec 19 section 1). A pull request needs its checks green and one
approving review from the owning lane.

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
- [ ] The fixtures of section 7 exist where that section says.
- [ ] The invariant suite covers I1 to I10: `tests/python/test_invariants.py` covers I1 to I8 and I10; I9 is open.
- [ ] Operators and playbook alphas are enumerated automatically for I4.
- [ ] Coverage gates are enforced.
- [ ] The golden update flag exists for Rust and Python and is documented.

## 14. Tasks

`QA-01` to `QA-05`, `FND-02`, `FND-10`, `TA-02` on the [task board](23_TASK_BOARD.md).
