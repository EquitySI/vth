# Vector Trading Harness Developer Guide

Vector Trading Harness is a bar-based quantitative strategy research and backtesting framework with a Rust core (Polars crate), shipped as one Python wheel. The `Series`/`DataFrame` API, technical analysis operators, the simulated broker, risk pipeline, backtest ledger, metrics, panels and store are Rust (`crates/`). The CLI (`vth`, in `vector_trading/cli/`), the server (`vector_trading/server/`) and the services (`vector_trading/services/`: the optimizer, paper trading, the data sources and the rest) are Python and call the Rust core through `vector_trading._core`; so are the user's alpha code and custom Python functions.

specs and files must stand alone: never mention other repositories or products.

## Reading Order
Before modifying code, read in this exact order:
1. `specs/03_DATA_MODEL_AND_CONTRACTS.md` — Authoritative data models, types, schemas, and contracts.
2. `specs/19_CODING_RULES.md` — Code style, architectural boundaries, and conventions.
3. `specs/25_RUST_CORE_AND_PYTHON_BINDING.md` — Everything is Rust except the user's alpha code; crate purity rules, the alpha host seam, determinism and build rules.
4. `specs/20_TESTING_AND_QUALITY.md` — Test layout, system invariants, and quality gates.
5. `specs/21_TEAM_WORKFLOW.md` — Team workflow, review checklist (§8), and task brief template (§9.2).
6. The specific spec for your assigned task (see `specs/00_INDEX.md` and `specs/23_TASK_BOARD.md`).

## Setup and Commands
- Needs a Rust toolchain (`rustup`, version pinned in `rust-toolchain.toml`) and `maturin`.
- rustup installs to `$HOME/.cargo/bin`, which need not be on `PATH`: the `Makefile` resolves `cargo` there, so `make check` needs no `PATH` export.
- Set up venv: `python3 -m venv .venv && source .venv/bin/activate && pip install -e ".[dev]"` (builds the Rust workspace through maturin and installs `vth`), or `setup.sh`. After changing `vt-py` or a crate it uses, run `maturin develop` before `pytest`.
- `web/` and `apps/mobile/` need their packages once: `npm ci` in each. `make web-e2e`, and so `make check-all`, also needs the browsers (`cd web && npx playwright install chromium firefox`).
- **The gate:** Before a push: the tests of what you changed. The checks of the pull request are the gate: the jobs of `ci.yml`, `web.yml`, `docs.yml`, `apps-tui.yml` and `apps-desktop.yml` in `.github/workflows/` (`specs/20_TESTING_AND_QUALITY.md` §9), all green on its head before it is merged. They cover `make check-all` except the logic gate. A job that is skipped because none of its files changed counts as passed.
- **The logic gate** (`specs/43_LOGIC_PROOF.md`) is the last step of `make check` (`make logic`), and in full of `make check-all`. It is not in the checks of the pull request, so run it locally. It has two manifests, `logic.json` for the Python code and `crates/vt-core/logic.json` for the money rules of the simulator, and runs each one only when the branch changed a proved file of it: the manifest, a file that its `covered` names, `proofs/` or `tests/logic/` for the first, `crates/vt-core/tests/logic_*.rs` or `vector_trading/extensions/logic/ranges.json` for the second. Then `LOGIC_GATE` must name `logic_gate.py`; the failure text says where to get it. Never weaken a rule, a generator or a time limit to pass. A rule the code breaks is fixed, or marked `known_broken` with the link of an open issue. Paste each `## Logic proof` section of `make logic-full` into the PR.
- Run the Rust and Python checks alone: `make check` (Rust: `cargo fmt --all --check`, `cargo clippy --workspace --all-targets -- -D warnings`, `cargo test --workspace`, `cargo deny check bans licenses sources`; Python: `ruff format --check .`, `ruff check .`, `mypy vector_trading`, `pytest -n 4` and a serial pass). It does not build the extension: `pytest` uses the installed one, so run `maturin develop` first after a Rust change. The stubs are checked by `make check-stubs`.
- Run Rust tests: `cargo test` (all crates) or `cargo test -p vt-core`. They need no Python except `vt-py`.
- Run the Python alpha tests: `pytest tests/python`.

## Build speed
Several developers share one build machine. Memory and disk run out before CPU does.
- While coding, run only what your change touches: `cargo test -p <crate> <filter>`, `pytest <test file>`.
- The checks of the pull request run the full suite, so do not repeat it here. `make check-all` stays for a full local run when a task asks for one.
- Run heavy builds, and test runs of more than a minute, with `SWE_BUILD_SLOT_MAX=2 SWE_BUILD_SLOT_JOBS=3 swe-build-slot --there <command>`. It takes another build computer when one has a free place, else the shared slot of this one, with 2 slots and 3 jobs. What belongs together goes into one call: `--there sh -c 'npm ci && npm run check'`. A `CARGO_BUILD_JOBS` you set yourself overrides the job count, so leave it unset.
- `make check` and `make check-all` take the build slot themselves for the clippy and `cargo test` steps when `swe-build-slot` is installed, and run the Python and web steps outside it, so run them unwrapped: `SWE_BUILD_SLOT_MAX=2 SWE_BUILD_SLOT_JOBS=3 make check-all`. Wrapping all of it in `swe-build-slot` still works (the inner calls reuse your slot) but holds the slot through the Python tests. `BUILD_SLOT=` runs the Rust steps without a slot; CI has none.
- `pytest` in `make check` and `make test` runs in 4 pytest-xdist workers, then runs the tests marked `serial` (they time threads against the whole machine) in one process. Set the count with `PYTEST_WORKERS=<n>`; `PYTEST_WORKERS=1` (or `0`, `serial`) runs every test in one process. Plain `pytest` stays serial. Mark a test `serial` only when sibling workers make it fail, and never to hide a race.
- Take a slot for one command at a time. Do not hold it across a script of unrelated steps.
- Run `make coverage-rust` only when your task asks for it: it builds a second copy of the workspace.
- Dev builds keep line tables only (`Cargo.toml`). For a debugger session, set `CARGO_PROFILE_DEV_DEBUG=full` for that run.
- After your pull request is merged or closed, run `cargo clean` in your own worktree.

## Ten Core Review Rules
Review failures most commonly stem from violating these rules:
1. **Layer rule**: crate dependencies and module imports point only to lower layers (`specs/02_ARCHITECTURE.md` §1.1). `vt-core` and `vt-frame` are pure; only `vt-io` touches disk, network and SQLite; only `vt-py` uses PyO3.
2. **No pandas, no NumPy**: tables are the Polars crate. Never import pandas or numpy in any Python file of the repository (`specs/19_CODING_RULES.md` §3).
3. **Datetime = bar end in UTC**: Every datetime is timezone-aware UTC representing bar close (`specs/03_DATA_MODEL_AND_CONTRACTS.md` §2.1, `specs/19_CODING_RULES.md` §6).
4. **Series align with parent panel**: Series methods maintain 1:1 row alignment with the parent panel index (`specs/04_SERIES_AND_DATAFRAME_API.md`).
5. **No whole-column statistics in alphas**: Compute per-symbol over rolling windows or cross-sectionally per bar. Whole-column calculations leak future data (`specs/06_CAUSALITY_AND_PARITY.md` §5).
6. **No printing in libraries**: use `tracing` in Rust crates; the CLI's runner (`vector_trading/cli/runner.py`) writes results to stdout, formatted by `vector_trading/cli/render.py`; stdout belongs to result data (`specs/19_CODING_RULES.md` §9).
7. **Determinism**: Pure functions, no unseeded randomness or hidden clocks (`Clock` injection), deterministic symbol iterations (`specs/19_CODING_RULES.md` §8).
8. **One test block or file per module**: Rust unit tests sit in the module's `#[cfg(test)]` block; Python tests are one file per concern in `tests/python/`; do not share test files across tasks (`specs/20_TESTING_AND_QUALITY.md` §2).
9. **Never edit files outside owned list**: Modify only files explicitly assigned to your task card plus matching tests (`specs/21_TEAM_WORKFLOW.md` §3, §9).
10. **Never edit frozen contracts without CCR**: Do not alter `specs/03_DATA_MODEL_AND_CONTRACTS.md` schemas or public APIs without an approved Contract Change Request (`specs/21_TEAM_WORKFLOW.md` §6).
- **CLI Output**: CLI output is plain text by default (aligned tables and `key  value` blocks, no Markdown) and JSON only with `--json` or `--ndjson` (`specs/28_CLI_CORE_AND_CLIENTS.md` §2).

## Language Rule (`specs/25_RUST_CORE_AND_PYTHON_BINDING.md`)
- **The core is Rust.** `Series`, `DataFrame`, `ta`, panels, the store, the simulation, risk and metrics. The CLI, the server and the services (the optimizer, paper trading, the data sources) are Python over `vector_trading._core`.
- **Python is** the alpha files (`@register_alpha`), custom operators (`@register_ta`), the CLI, the server, the services and the connectors (`vector_trading/connectors/`), plus the files that launch and type them (`vector_trading/__init__.py`, stubs, `tests/`, `scripts/`).
- The Python alpha is reached only through the `AlphaProvider` trait; write and test all logic against Rust fake alphas (`FnAlpha`), not Python.
- No `unsafe` outside `vt-py`; no `unwrap`/`expect`/`panic!`; `libm` for transcendental functions; deterministic ordering; no I/O, clock or environment in `vt-core`/`vt-frame`.
- Never re-implement a rule in Python. `pyo3-polars` is used only by the optional `interop` feature.

## Task Brief Template
Every task brief follows `specs/21_TEAM_WORKFLOW.md` §9.2:
- Task ID, title, and referenced spec sections.
- Explicit list of owned files you may modify.
- Concrete "Done when" conditions, test requirements from `specs/20_TESTING_AND_QUALITY.md`, and green checks of the pull request.

## Branch and Commit Conventions
- Branch naming: `<task-id>/<slug>` (e.g., `fnd-12/agent-file`).
- Commit messages: Conventional Commits scoped by task ID: `<type>(<task-id>): <summary>` (e.g., `feat(fnd-12): add agent instruction files`). Types: `feat`, `fix`, `refactor`, `test`, `docs`, `chore`.
- Keep commits small and ensure git working tree is clean.

## Final Report Requirements
When submitting task completion (`worker_done`), provide:
1. Branch name and last commit SHA.
2. List of modified files.
3. Evidence: Exact commands run for the "Done when" check and output tail with pass/fail counts.
4. Anything unfinished, spec contradictions/questions found, and any unowned files requiring changes.
