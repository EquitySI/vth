# Spec 19: Coding Rules

| | |
|---|---|
| **Status** | Ready. Binding for every pull request, human or AI. |
| **Owner lane** | FND |
| **Related** | [02 Architecture](02_ARCHITECTURE.md), [20 Testing](20_TESTING_AND_QUALITY.md), [21 Team workflow](21_TEAM_WORKFLOW.md) |

Each rule has a short reason. Rules marked **[CI]** are checked automatically. The others are
checked in review.

---

## 1. Tooling

| Tool | Use | Command |
|---|---|---|
| `ruff format` | Formatting. Line length 100. Never argue about style; the formatter decides. | `ruff format .` |
| `ruff check` | Lint. Rule sets: `E`, `F`, `I`, `B`, `UP`, `SIM`, `RUF`, `DTZ`, `T20`, `PT`, `S` (selected) | `ruff check .` |
| `mypy` | Type checking of `vector_trading/` with `disallow_untyped_defs = true` | `mypy vector_trading` |
| `pytest` | Python tests | `pytest` |
| `cargo fmt`, `cargo clippy` | Rust formatting and lint (`-D warnings`) | `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings` |
| `cargo test`, `cargo deny` | Rust tests and dependency policy | `cargo test`, `cargo deny check` |
| `maturin` | Builds the Rust core into `vector_trading._core` | `maturin develop` |
| `pre-commit` | Runs format, lint and a fast test subset before each commit | `pre-commit install` |

One command runs everything CI runs: `make check` (Rust and Python: format check, lint, types, build of the extension, tests). Rust rules are in section 17 and in [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 5.

**[CI]** A pull request that fails any of these cannot be merged.

## 2. Language and style

| Rule | Reason |
|---|---|
| Python 3.11+. Use `X | None`, `StrEnum`, `match` where it reads better, `dataclass(slots=True)` where useful. | One target version, modern syntax |
| Every function and method has type hints for all parameters and the return value. **[CI]** | Types are the cheapest documentation and catch contract drift |
| No `Any` in a public signature, except for JSON-like dictionaries (`dict[str, Any]`). | `Any` hides contract errors |
| Names: `snake_case` functions and modules, `PascalCase` classes, `UPPER_CASE` constants, a leading `_` for private names. | Convention |
| Units go in the name: `slippage_bps`, `stop_loss_pct`, `min_notional`, `timeout_seconds`. | Most money bugs are unit bugs |
| Percent-named fields hold fractions: `stop_loss_pct = 0.05` means 5%. `_bps` fields hold basis points: `15.0` means 0.15%. | One convention everywhere |
| Every module starts with a one-paragraph docstring saying what it owns. | A new developer finds the right file |
| Every module defines `__all__`. | Makes the public surface explicit |
| Guidelines: functions under 60 lines, files under 400 lines. A file over 600 lines must be split in the same pull request. | Small files mean fewer merge conflicts |
| No commented-out code. No `TODO` without a task id: `# TODO(ENG-12): add a second benchmark`. | Dead code and anonymous TODOs rot |

## 3. Architecture rules

| Rule | Reason |
|---|---|
| Import only from the same package or a lower layer ([Spec 02](02_ARCHITECTURE.md), section 1.1). **[CI]** | Keeps lanes independent |
| `vector_trading/__init__.py` contains re-exports only. **[CI]** | Importing the package must be cheap and free of side effects |
| `import vector_trading` must not import `typer`, `rich`, `httpx`, `websockets`, `textual`, and must not load `vector_trading._core`. Modules import `_core` lazily, inside the function that needs it. **[CI]** | Core stays light, `pbt version` stays fast |
| No `pandas` and no `numpy` anywhere in `vector_trading/`. `httpx` and `websockets` only in `data/sources/binance.py` and `paper/feeds/binance.py`. **[CI]** | Decisions D-08, D-34, D-39 |
| Market rules, accounting, risk, the ledger and metrics are implemented in Rust only. A Python module must not re-implement them, even "for convenience". **[CI]** (review) | One implementation of the money logic (D-39, D-43) |
| Disk and network access only in `data/`, `store/`, `cli/`, `paper/`, plus `BacktestResult.to_parquet` and profile loading. | Everything else is pure computation and trivially testable |
| Environment variables are read only in `cli/`. Library functions take explicit arguments. | No hidden inputs |
| Public names, fields and JSON keys come from [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md). Changing one needs a contract change request. | Other lanes depend on them |

## 4. Data and Polars

| Rule | Reason |
|---|---|
| Use the Polars 1.x API. No deprecated calls. | One API across the code base |
| Column names come from `core/schema.py` constants (`COL_DATETIME`, `COL_SYMBOL`, ...). No string literals for panel columns outside that module. **[CI]** (grep test) | Renames stay possible |
| Never rely on row order unless the frame was sorted in the same function, or it is a panel below the loader (guaranteed sorted). | Silent misalignment is the worst bug class here |
| Vectorized expressions only in `core/` and `ta/`. No `map_elements`, no Python loops over rows. Recursive indicators are Rust kernels called through `ta/_kernels.py`. | Speed, and loops hide look-ahead |
| The ledger loop lives in Rust (`crates/vt-core/src/sim/`). Before the loop it extracts what it needs into flat arrays and does not call Polars per bar. Python never loops over bars. | A Polars call costs far more than an array read |
| Frames cross into Rust only as sorted, validated panels ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 7). Do not convert a frame to Python lists to pass it on. | Zero-copy hand-over |
| Eager frames at module boundaries. A function may use lazy frames internally but returns eager. | Predictable behaviour and errors at the right place |
| Never mutate a frame or Series received as an argument. | Callers share them |

## 5. Numbers

| Rule | Reason |
|---|---|
| Money, prices, quantities and weights are `float`. | Decision D-12. Simple, fast, good enough at this scale. |
| Never compare floats with `==` in logic, except against an exact `0.0` that was assigned, not computed. Use `approx_equal(a, b)` from `core/types.py` or an explicit epsilon. | Floating-point noise |
| Rounding happens in exactly two places: quantity rounding in `reconciler::round_toward_zero` (Rust), and number formatting in `cli/output.py`. Nowhere else. | Hidden rounding breaks accounting identities |
| No magic numbers. Named constants for `BPS = 1e-4`, tolerances and defaults. Annualization always comes from the profile. | The number 252 must not appear in the engine |
| A metric that cannot be computed is `None`, not `0.0`, `nan` or `inf`. | Zero is a real value |

## 6. Time

| Rule | Reason |
|---|---|
| Every `datetime` inside the library is timezone-aware UTC. **[CI]** (`DTZ` lint rules) | Naive datetimes cause off-by-hours bar-time bugs |
| Conversion to or from local time happens only in `calendar.rs` (Rust, exposed through `core/calendar.py`) and in the panel normalization of `panel.rs`. | One place to get it right |
| Library code never calls `datetime.now()`, and Rust code has no clock at all. The paper trading engine receives a `Clock` object; tests pass a fake clock. | Determinism and testability |
| Dates of trading days are `datetime.date` in the profile's time zone and are called `trading_date` in code. | Avoids confusion with UTC dates |

## 7. Errors

| Rule | Reason |
|---|---|
| Raise only classes from `vector_trading/errors.py` for conditions a user can cause. | The CLI maps them to exit codes |
| An error message has three parts: what is wrong, the offending value, how to fix it. Example: `lot_size must be > 0, got 0. Set lot_size in profiles/my_exchange.yaml.` | The reader is often an AI agent or a new user |
| Validate inputs at the boundary (CLI, `load_data`, config constructors). Inner functions may assume valid input. | No repeated checks, no half-validated objects |
| `assert` is for internal invariants only, never for user input. | Asserts can be disabled |
| No bare `except:`. Catch the narrowest class. Never swallow an exception without recording it. | Silent failures cost days |
| One sweep step or one alpha file failing must not stop the rest; record the error on that item. Everything else fails fast. | See [Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md) and [Spec 11](11_ALPHA_REGISTRY_AND_PLAYBOOK.md) |

## 8. State and determinism

| Rule | Reason |
|---|---|
| Functions are pure by default. | Easy to test and to run in parallel |
| Allowed global state: the alpha registry, the operator registry, the metric registry, the profile cache. Each has a `clear()` or a context manager for tests. Nothing else. | Hidden state breaks parallel test runs |
| Value objects are frozen dataclasses. The mutable objects are the accounts and `RiskState`; they are owned by the engine and never shared. | Clear ownership |
| No randomness in the library. The sample generator takes a seed and uses the Rust core's own PRNG. | Reproducible runs |
| Iterate over symbols in sorted order. Never iterate over a `set` when order affects output. | Byte-identical results |
| Ids inside a run are counters, not UUIDs or timestamps. | Same |

## 9. Output and logging

| Rule | Reason |
|---|---|
| No `print()` in `vector_trading/`. **[CI]** (`T20`) | stdout belongs to the result |
| Library code logs through `logging.getLogger(__name__)`. The CLI configures handlers to stderr. | Standard, quiet by default |
| `INFO` for milestones of a command, `WARNING` for things the user should read, `DEBUG` for detail. Never log inside the per-bar loop at `INFO`. | Logs stay readable and loops stay fast |
| Never log credentials or full account numbers. | Safety |

## 10. Documentation in code

| Item | Required content |
|---|---|
| Public function | Summary line. `Args` only for non-obvious ones. `Raises` for library errors. |
| `ta` operator | Formula, parameter meanings, output range, memory class, and the name of the classic definition it follows |
| Config field | A comment with unit and meaning next to the field |
| Non-obvious code | A comment that explains **why**, not what |
| Behaviour change | The spec is updated in the same pull request |

## 11. Security basics

| Rule |
|---|
| No `eval`, `exec`, `pickle`, `yaml.load` without `SafeLoader`. **[CI]** |
| SQL uses parameters. Column names used in `ORDER BY` are checked against a fixed list. |
| Processes are started only by `cli/cmd_ui.py` (Python side) and `web/src/lib/pbt.ts`, always with an argument list. |
| The code uses no credentials in version 1. If a custom broker needs any, they come from environment variables, in `paper/brokers/` only. |
| Files are written only where the user asked. |

## 12. Tests

Every pull request that changes behaviour adds or changes tests. Rules are in
[Spec 20](20_TESTING_AND_QUALITY.md). Short version:

- A bug fix starts with a failing test.
- A new operator, account method, pipeline step or CLI command comes with the test kinds listed for
  it in Spec 20, section 3.
- Tests do not depend on each other, on the network, on the current date, or on files outside
  `tests/` and the committed sample.

## 13. Git hygiene

| Rule | Reason |
|---|---|
| One task, one branch, one pull request. | Small reviews, easy reverts |
| Touch only the files your task owns ([Spec 21](21_TEAM_WORKFLOW.md), section 3). If another file must change, say so in the pull request and get that lane's review. | This is the main defence against merge conflicts |
| No drive-by refactoring, renaming or reformatting of code outside the task. Open a separate task. | Unrelated diffs cause conflicts for everyone else |
| Commit messages follow `type(scope): summary`, for example `feat(ta): add ts_keltner`. Rust changes use the same form with the lane code, for example `feat(acc): reconciler in vt-core`. Types: `feat`, `fix`, `refactor`, `test`, `docs`, `chore`. The scope is the lane code in lower case. | Searchable history, generated changelog |
| Rebase on `main` before asking for review. | The reviewer sees the real diff |

## 14. TypeScript (web/)

| Rule |
|---|
| `strict` TypeScript. No `any`. |
| ESLint and Prettier with the repository config; `npm run check` must pass. |
| No trading formulas. No direct database access. No `child_process` outside `lib/pbt.ts`. |
| API types are imported from `types.gen.ts`, never re-declared. |
| One component per file; page-specific components live next to the page. |

## 15. Examples

**Units in names**

```python
# Bad
def fee(value, rate): ...

# Good
def fee_amount(value: float, fee_bps: float) -> float:
    """Fee in account currency for a traded value."""
    return value * fee_bps * BPS
```

**Error messages**

```python
# Bad
raise ValueError("invalid window")

# Good
raise ConfigError(f"window must be >= 1, got {window}. Pass a positive integer to ts_sma(window=...).")
```

**Loop preparation in the engine**

```python
# Bad: one Polars filter per bar
for t in times:
    bars = panel.filter(pl.col(COL_DATETIME) == t)

# Good: partition once, then plain lookups
bars_by_time = {t: frame for (t,), frame in panel.partition_by(COL_DATETIME, as_dict=True).items()}
```

**No hidden clock**

```python
# Bad
created_at = datetime.now()

# Good
created_at = clock.now()          # clock is injected; tests use FixedClock
```

## 16. Definition of done

A task is done when all of these are true:

- [ ] The behaviour described in the task card and the referenced spec section is implemented.
- [ ] The acceptance items of the spec that the task card lists are covered by tests, and the tests pass.
- [ ] `make check` passes locally and in CI.
- [ ] Only files owned by the task were changed, or the exceptions are listed in the pull request.
- [ ] Public names match [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md).
- [ ] Docstrings exist for new public functions.
- [ ] The spec was updated if behaviour differs from what it said.
- [ ] The task board entry is ticked in the same pull request.

## 17. Rust (`crates/`)

The full rule list is [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 5. The short version, which
reviewers check first:

| Rule | Reason |
|---|---|
| `vt-core` is pure: no I/O, no network, no database, no clock, no PyO3. **[CI]** | Decision D-41 |
| No `unsafe` in `vt-core`; `unsafe` in `vt-py` only with a `// SAFETY:` comment. **[CI]** | Memory safety is the point of using Rust |
| No `unwrap`, `expect`, `panic!`, `todo!` or panicking indexing outside tests. User-caused failures are `VtError` with a three-part message. **[CI]** (clippy) | A panic must never cross the FFI boundary |
| Transcendental functions from `libm`; fixed operation order; no output order from hash maps; parallelism only across independent items. | Determinism on every platform and thread count |
| Quantities, prices, money and weights are `f64`; times are `i64` UTC nanoseconds; units in names (`slippage_bps`, `stop_loss_pct`). | Same conventions as Python (section 2) |
| Public items have doc comments with units; every module starts with `//!`. | Same as Python docstrings |
| A new function exposed to Python needs its Rust test, its binding test and its entry in [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 6. | The `_core` API is a contract |
| Rust formatting is decided by `rustfmt`; no `#[allow(...)]` without a comment naming the reason. | No style debates |
