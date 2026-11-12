# VectorTrading Developer Guide

VectorTrading is a bar-based quantitative strategy research and backtesting framework featuring a vectorized Series/DataFrame API, technical analysis operators, simulated broker execution, risk management pipeline, parameter optimization, and CLI (`pbt`).

specs and files must stand alone: never mention other repositories or products.

## Reading Order
Before modifying code, read in this exact order:
1. `specs/03_DATA_MODEL_AND_CONTRACTS.md` — Authoritative data models, types, schemas, and contracts.
2. `specs/19_CODING_RULES.md` — Code style, architectural boundaries, and conventions.
3. `specs/20_TESTING_AND_QUALITY.md` — Test layout, system invariants, and quality gates.
4. `specs/21_TEAM_WORKFLOW.md` — Team workflow, review checklist (§8), and task brief template (§9.2).
5. The specific spec for your assigned task (see `specs/00_INDEX.md` and `specs/23_TASK_BOARD.md`).

## Setup and Commands
- Set up venv: `python3 -m venv .venv && source .venv/bin/activate && pip install -e ".[dev]"` (or `setup.sh`).
- Run all CI checks: `make check` (runs formatter, linter, type checker, and tests).
- Run one test file: `pytest tests/test_<module>.py` (e.g. `pytest tests/test_dataframe_series.py`).
- Run fast unit tests: `pytest -m "not integration and not slow"`.

## Ten Core Review Rules
Review failures most commonly stem from violating these rules:
1. **Layer import rule**: Import only from the same package or lower layers (`specs/02_ARCHITECTURE.md` §1.1). Never import higher layers.
2. **No pandas**: Use Polars 1.x. Never import pandas anywhere (`specs/19_CODING_RULES.md` §3).
3. **Datetime = bar end in UTC**: Every datetime is timezone-aware UTC representing bar close (`specs/03_DATA_MODEL_AND_CONTRACTS.md` §2.1, `specs/19_CODING_RULES.md` §6).
4. **Series align with parent panel**: Series methods maintain 1:1 row alignment with the parent panel index (`specs/04_SERIES_AND_DATAFRAME_API.md`).
5. **No whole-column statistics in alphas**: Compute per-symbol over rolling windows or cross-sectionally per bar. Whole-column calculations leak future data (`specs/06_CAUSALITY_AND_PARITY.md` §5).
6. **No `print`**: Use `logging.getLogger(__name__)` in library code; stdout belongs to result data (`specs/19_CODING_RULES.md` §9).
7. **Determinism**: Pure functions, no unseeded randomness or hidden clocks (`Clock` injection), deterministic symbol iterations (`specs/19_CODING_RULES.md` §8).
8. **One test file per module**: Mirror source structure in `tests/` (`test_<module>.py`); do not share test files across tasks (`specs/20_TESTING_AND_QUALITY.md` §2).
9. **Never edit files outside owned list**: Modify only files explicitly assigned to your task card plus matching tests (`specs/21_TEAM_WORKFLOW.md` §3, §9).
10. **Never edit frozen contracts without CCR**: Do not alter `specs/03_DATA_MODEL_AND_CONTRACTS.md` schemas or public APIs without an approved Contract Change Request (`specs/21_TEAM_WORKFLOW.md` §6).
- **CLI Output**: CLI output is Markdown by default and JSON only with `--json` (`specs/13_CLI.md` §2).

## Task Brief Template
Every task brief follows `specs/21_TEAM_WORKFLOW.md` §9.2:
- Task ID, title, and referenced spec sections.
- Explicit list of owned files you may modify.
- Concrete "Done when" conditions, test requirements from `specs/20_TESTING_AND_QUALITY.md`, and passing `make check`.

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
