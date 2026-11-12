# 08. Implementation Guide

For the agent or developer who **builds** the CLI. Read [01_conventions.md](01_conventions.md), the
command document for your task, and [07_json_schemas.md](07_json_schemas.md) first. The authority is
[Spec 13](../../specs/13_CLI.md); coding rules are in [Spec 19](../../specs/19_CODING_RULES.md), tests in
[Spec 20](../../specs/20_TESTING_AND_QUALITY.md), the workflow in [Spec 21](../../specs/21_TEAM_WORKFLOW.md).
Code below is a **sketch** that shows the shape; it is not tested code. The contract is the behaviour
described in the other documents.

## 1. Ground rules

| Rule | Source |
|---|---|
| `cli/` is the top layer (L6). It may import from every lower layer; **nothing imports `cli`**. | [Spec 02](../../specs/02_ARCHITECTURE.md) §1.1 |
| The CLI never imports `vector_trading._core` itself. It calls the Python library (`backtest()`, `check_alpha()`, `optimize()`, `SnapshotStore`, ...), which calls the Rust core ([Spec 25](../../specs/25_RUST_CORE_AND_PYTHON_BINDING.md)). `pbt version`, `pbt --help` and import of `cmd_*.py` modules never load the extension. | Fast start-up; one place per concern |
| A command function does at most: **parse, call one library function, render**. If a command needs logic that the library lacks, add it to the library first (as a separate task or card). | [Spec 13](../../specs/13_CLI.md) §1, §7 |
| All rendering goes through `cli/output.py` (`emit`, `fail`) and `cli/markdown.py`. | Spec 13 §7 |
| No `print()` (ruff `T20` fails CI). stdout is written only through `output.py`. Library code logs with `logging.getLogger(__name__)`; the CLI attaches handlers to **stderr**. | Spec 19 §9 |
| Heavy imports (`polars`, the engine, `yaml`) happen **inside the command function**, so `pbt --help` and `pbt version` stay fast. | Spec 13 §7 |
| Environment variables are read **only** in `cli/`. Library functions take explicit arguments. | Spec 19 §3 |
| A command never prompts unless stdin is a terminal and `--yes` was not given. | Spec 13 §7 |
| Never use pandas; Polars 1.x only. Datetimes are timezone-aware UTC bar ends. | Spec 19 §3, §6 |
| `ruff format` (line length 100), `ruff check`, `mypy --disallow-untyped-defs` clean. | Spec 19 §1 |
| Rounding for display happens only in `cli/output.py` (number formatting). | Spec 19 §5 |
| Edit only the files your task card owns, plus matching tests. Never change the frozen contracts in Spec 03 without a contract change request. | Spec 21 §3, §6 |

## 2. Module map and ownership

| Module | Owner task | Content |
|---|---|---|
| `cli/main.py` | CLI-01 | Creates the Typer `app`, discovers and mounts `cmd_*.py`. **Under 60 lines, no command logic.** |
| `cli/output.py` | CLI-01, CLI-05, CLI-14 (progress part) | Global options, `CliContext`, `emit`, `fail`, error classification, JSON writer, NDJSON writer, progress sink, number formatting |
| `cli/markdown.py` | CLI-13 | Pure render functions, one per schema (`RENDERERS`), table helpers |
| `cli/common.py` | CLI-02 | Shared run flags and resolution (alpha, data, profile, instruments, params, period) |
| `cli/signals.py` | CLI-14 | `SIGINT`/`SIGTERM` handlers, `CancelToken` wiring |
| `cli/cmd_misc.py` | CLI-01, CLI-08 | `version`, `ta list`, `metrics list` |
| `cli/cmd_backtest.py` | CLI-03, CLI-12 | `backtest` (alias `simulate`), compare, risk flags, combine |
| `cli/cmd_check.py` | CLI-04 | `check` |
| `cli/cmd_optimize.py` | CLI-06 | `optimize` |
| `cli/cmd_runs.py` | CLI-07 | `runs list/show/export/delete` |
| `cli/cmd_alphas.py` | REG-04 | `alphas list/show/new/lint` |
| `cli/cmd_profiles.py` | PRF-06 | `profiles list/show/validate/init/calendar` |
| `cli/cmd_data.py` | DAT-07, then DAT-09, DAT-12, DAT-11 (**one owner, in that order**) | `data inspect/validate/sample/convert`, then `fetch`, `list/show/preview/refresh` |
| `cli/cmd_signal.py` | LIV-09 | `signal` |
| `cli/cmd_paper.py` | LIV (M5) | `paper` |
| `cli/cmd_ui.py` | WEB (M4) | `ui` (the only Python place that starts a process) |
| `cli/schemas/*.json` | CLI-09 | One JSON Schema file per `vt.*.v1` |
| `tests/unit/cli/test_<module>.py` | each task | One test file per module (Core Review Rule 8) |
| `tests/integration/test_json_schemas.py`, `test_cli_errors.py`, `test_e2e_cli.py` | CLI-09, CLI-11, QA-01 | Cross-command tests |

Task details and "done when" checks are on the [task board](../../specs/23_TASK_BOARD.md); a task brief
follows [Spec 21](../../specs/21_TEAM_WORKFLOW.md) §9.2.

## 3. How a command is built

```
argv ──► Typer parses ──► CliContext (global options) ──► resolve inputs (common.py)
      ──► ONE library call (backtest(), check_alpha(), optimize(), store.list_runs(), ...)
      ──► data dict (the library's to_dict(), plus run_id/reused/paging)
      ──► emit(ctx, "vt.<name>.v1", data)   # Markdown | JSON envelope | NDJSON result
```

Errors take a second path: any exception inside the command reaches `fail(ctx, exc)`, which classifies
it ([01 §5](01_conventions.md#5-exit-codes-and-error-codes)), renders it for the active mode and exits.

### 3.1 Global options on every command

Every command accepts the global options after its name ([01 §2](01_conventions.md#2-global-options)).
Typer only supports group-level options before the subcommand, so define them **once** as reusable
`Annotated` aliases in `output.py` and add them to each command signature:

```python
JsonOpt = Annotated[bool, typer.Option("--json", help="Print one JSON document on stdout.")]
NdjsonOpt = Annotated[bool, typer.Option("--ndjson", help="Print one JSON event per line.")]
QuietOpt = Annotated[bool, typer.Option("--quiet", help="No progress output on stderr.")]
NoColorOpt = Annotated[bool, typer.Option("--no-color", envvar="NO_COLOR")]
DebugOpt = Annotated[bool, typer.Option("--debug")]
DatabaseOpt = Annotated[Path | None, typer.Option("--database", envvar="VT_DATABASE")]
AlphasDirOpt = Annotated[Path | None, typer.Option("--alphas-dir", envvar="VT_ALPHAS_DIR")]
ProfilesDirOpt = Annotated[Path | None, typer.Option("--profiles-dir", envvar="VT_PROFILES_DIR")]


@dataclass(frozen=True)
class CliContext:
    json: bool
    ndjson: bool
    quiet: bool
    no_color: bool
    debug: bool
    database: Path
    alphas_dir: Path
    profiles_dir: Path
```

`make_context(json_, ndjson, ...)` applies defaults (`./alpha.sqlite3`, `./alphas`, `./profiles`) and
rejects `--json` together with `--ndjson`. Accepting the same options before the command name as well
is optional.

### 3.2 A thin command

```python
@app.command("check")
def check(
    alpha: Annotated[str | None, typer.Option("--alpha", "-a")] = None,
    strategy: Annotated[Path | None, typer.Option("--strategy", "-s")] = None,
    data: Annotated[Path, typer.Option("--data", "-d")] = DEFAULT_DATA,
    # ... the other shared run flags, --samples, --full, --max-lookback, --no-lookback, --atol, --rtol
    json_: JsonOpt = False,
    ndjson: NdjsonOpt = False,
    # ... the other global options
) -> None:
    ctx = make_context(json_=json_, ndjson=ndjson, ...)
    with guarded(ctx, command="check"):                  # catches exceptions -> fail()
        from vector_trading import check_alpha            # heavy import inside
        inputs = resolve_run_inputs(ctx, alpha=alpha, strategy=strategy, data=data, ...)
        report = check_alpha(inputs.data, inputs.alpha, params=inputs.params, samples=samples, ...)
        emit(ctx, "vt.check.v1", report_to_data(report))
```

- `guarded` is a context manager in `output.py`: on exception it calls `fail`; on a failing *report*
  the command calls `fail_report(ctx, ...)` ([01 §7](01_conventions.md#7-report-commands-check-validate-lint-proposed)).
- `report_to_data(report)` is the library's `to_dict()` plus the `ok` field; the CLI does not
  re-implement any of its content.
- Where a result is a library object, use its `to_dict()` (it is JSON-safe with a stable key order).
  The CLI only **adds** transport fields (`run_id`, `reused`, paging) and downsamples the equity curve.

### 3.3 `main.py` (under 60 lines)

```python
"""pbt entry point. Discovers cli/cmd_*.py modules and mounts them; contains no command logic."""

from __future__ import annotations

import importlib
import pkgutil

import typer

import vector_trading.cli as cli_package

app = typer.Typer(name="pbt", help="VectorTrading research CLI.", no_args_is_help=True,
                  add_completion=False)


def _mount_commands() -> None:
    for info in sorted(pkgutil.iter_modules(cli_package.__path__), key=lambda m: m.name):
        if not info.name.startswith("cmd_"):
            continue
        module = importlib.import_module(f"{cli_package.__name__}.{info.name}")
        sub = getattr(module, "app", None)
        if sub is None:
            continue
        mount = getattr(module, "MOUNT", info.name.removeprefix("cmd_"))
        if mount is None:                       # cmd_misc: merge version/ta/metrics into the root
            app.add_typer(sub)
        else:
            app.add_typer(sub, name=mount)


_mount_commands()
```

Convention **[proposed]**: every `cmd_<group>.py` exposes `app` (a `typer.Typer`) and optionally `MOUNT`
(`None` merges into the root, a string overrides the name). Adding a command group never touches
`main.py`. Importing a `cmd_*` module must be cheap: no `polars`, no engine.

Typer gotchas:

- A `Typer` with a **single command and no callback** collapses: `pbt ta list` would treat `list` as an
  argument. For groups that have one command (`ta`, `metrics`) add an `@app.callback()` so the group
  stays a group.
- A single-command app mounted as `backtest`/`check`/`optimize` **does** collapse, which is what you
  want (`pbt backtest --alpha x`).
- `simulate` is a hidden alias of `backtest`: register a second command with `hidden=True` calling the
  same function.
- `data fetch binance` is a group `fetch` with the command `binance`: use a nested `Typer`.

### 3.4 Error mapping and `fail`

```python
_ERRORS: dict[type[BaseException], tuple[str, int]] = {
    ProfileValidationError: ("PROFILE_INVALID", 1),
    ConfigError: ("CONFIG_ERROR", 1),
    DataError: ("DATA_ERROR", 1),
    AlphaNotFoundError: ("ALPHA_NOT_FOUND", 1),
    DuplicateAlphaError: ("ALPHA_DUPLICATE", 1),
    AlphaImportError: ("ALPHA_IMPORT", 1),
    AlphaOutputError: ("ALPHA_OUTPUT", 1),
    BannedMethodError: ("BANNED_METHOD", 1),
    AlphaError: ("ALPHA_ERROR", 1),          # proposed
    StoreError: ("STORE_ERROR", 1),
    PaperError: ("PAPER_ERROR", 1),          # proposed
    LookaheadBiasError: ("LOOKAHEAD", 3),
    CancelledError: ("CANCELLED", 4),
}


def classify(exc: BaseException) -> tuple[str, int]:
    for cls in type(exc).__mro__:            # most specific class first
        if cls in _ERRORS:
            return _ERRORS[cls]
    return ("INTERNAL", 2)
```

`fail(ctx, exc)`:

1. `code, exit_code = classify(exc)`; build `details` (`problems` for a `ProfileValidationError`,
   `traceback` only for `INTERNAL` with `--json --debug`).
2. Markdown mode: write `Error [CODE]: message`, optional detail lines, and `Fix: ...` to **stderr**;
   `CANCELLED` writes only `Cancelled.`. For `INTERNAL` write the traceback to stderr.
3. JSON mode: write the error envelope to **stdout**. NDJSON mode: write the `cancelled` event first for
   `CANCELLED`, then the `error` event.
4. Exit with `typer.Exit(exit_code)`.

### 3.5 Writing stdout

```python
def write_stdout(text: str) -> None:
    try:
        sys.stdout.write(text if text.endswith("\n") else text + "\n")
        sys.stdout.flush()
    except BrokenPipeError:        # `pbt ... | head`: not an error
        raise typer.Exit(0)
```

`sys.stdout.write` is not `print` (ruff `T20` does not flag it). `rich.Console` objects are created with
`stderr=True` and `no_color` honoured; **never** write rich output to stdout.

JSON text: `json.dumps(sanitize(doc), indent=2, ensure_ascii=False, allow_nan=False)`. `sanitize` turns
`NaN`/`inf` into `None`, `datetime` into ISO 8601 `Z` strings, `Path` into `str`, enums into values,
tuples into lists. NDJSON uses `separators=(",", ":")` and one line per event, flushed.

### 3.6 NDJSON writer and progress sink

```python
class EventWriter:
    """Emits NDJSON events and enforces the grammar of 01 section 8."""
    def start(self, command: str, total: int | None) -> None: ...
    def progress(self, *, done: float, total: float | None, percent: float, **extra: Any) -> None: ...
    def notice(self, message: str) -> None: ...
    def result(self, schema: str, data: Mapping[str, Any]) -> None: ...     # terminal
    def cancelled(self, message: str) -> None: ...
    def error(self, error: Mapping[str, Any]) -> None: ...                  # terminal
```

Enforce in the writer (and test it): `percent` never decreases and is clamped below 100 until `result`;
exactly one terminal event; no event after it; throttle `progress` to 10 per second (but never drop the
last event of a unit of work).

`ProgressSink` adapts a library `ProgressEvent` (or the optimize callback `(done, total, step_summary)`)
to: an NDJSON `progress` event when `--ndjson`; the stderr bar when stderr is a terminal, not `--quiet`;
nothing otherwise. Throttling uses a monotonic clock that tests can inject.

### 3.7 Signals

`cli/signals.py` installs `SIGINT` and `SIGTERM` handlers that call `token.cancel()` on the command's
`CancelToken` and return; a second `SIGINT` calls `os._exit(4)`-style immediate exit. The command passes
`cancel=token` and `progress=sink` to the library. When the library raises `CancelledError`, `fail`
prints `Cancelled.` (Markdown) or `cancelled` + `error` events (NDJSON) and exits 4. A subprocess test
sends `SIGTERM` and asserts exit 4 within 2 seconds and no partial files.

## 4. `markdown.py`

Pure functions: data in, `str` out. No I/O, no colour, no box-drawing, no HTML. One renderer per schema:

```python
RENDERERS: dict[str, Callable[[Mapping[str, Any]], str]] = {
    "vt.backtest.v1": render_backtest,
    "vt.compare.v1": render_compare,
    # ... one entry per schema in 07_json_schemas.md
}

def render(schema: str, data: Mapping[str, Any]) -> str: ...
```

Helpers (all golden-tested): `heading(text, level=2)`, `table(headers, rows, align=None)`,
`record_table(pairs)`, `code_block(text, lang="text")`, `warning(text)`, `page_footer(page, page_size,
total, next_command)`, and the formatters `fmt_pct(x, signed)`, `fmt_ratio`, `fmt_money`, `fmt_dt`,
`fmt_int`, `fmt_num`, `fmt_params`, `fmt_null` ([01 §10.2](01_conventions.md#102-number-and-value-formats)).

Rules the helpers must enforce (tests): every row of a table has the same number of cells; `|` inside a
cell is escaped as `\|`; newlines inside a cell become a space; the output ends with exactly one newline;
`"\x1b"` never appears; a table with no rows is replaced by a sentence, never a header with no body.

`emit` calls `markdown.render(schema, data)`, so a command never builds Markdown itself.

## 5. `common.py`: run inputs

`resolve_run_inputs(ctx, ...)` implements [02 §1.1](02_run_commands.md#11-resolution-steps-the-same-order-in-all-three-commands)
and returns a frozen `RunInputs` **[proposed name]** with: the bound alpha callable and its `AlphaSpec`,
the params dict, the loaded `DataFrame`, the resolved `MarketProfile`, the optional instruments table,
the data path, and the start/end values. It prints stderr notices (profile override, validation warning
summary). Other helpers: `parse_set_args(list[str])`, `parse_combine(str)`, `build_risk_config(...)`,
`build_backtest_config(...)`, `downsample_curve(points, n)`.

## 6. Start-up time

`pbt version` must run in under 0.3 s and `pbt --help` must stay fast
([Spec 13](../../specs/13_CLI.md) §9). Rules:

- `cmd_*.py` modules import only `typer`, `output`, `markdown` at module level.
- `version` reads versions with `importlib.metadata` and `platform`; it never imports `polars` or the
  engine.
- **Caveat.** `pbt` is `vector_trading.cli.main:app`, so Python imports the parent package
  `vector_trading/__init__.py` first. If that file re-exports the public API eagerly (the prototype does,
  pulling in `polars` and the engine), the budget is lost before any CLI code runs. The re-exports must
  be lazy (a module-level `__getattr__`, PEP 562) so `import vector_trading` stays light and never loads
  the native module `vector_trading._core` ([Spec 25](../../specs/25_RUST_CORE_AND_PYTHON_BINDING.md)
  section 11; it must not import `typer`, `rich`, `httpx`, `websockets` or `textual` either, Spec 19 §3).
  `vector_trading/__init__.py` belongs to the FND lane: raise it as an "unowned file requiring changes"
  in your report ([10_open_points.md](10_open_points.md)).
- Measure with a test that spawns `pbt version` and asserts the wall time with a generous CI margin
  (for example 1 s), and report the local number in your evidence.

## 7. Build order

Follow the dependency order of the [task board](../../specs/23_TASK_BOARD.md). Until a lower layer
exists, build against a **fake** of its frozen contract (Spec 03) rather than waiting.

| Step | Tasks | Deliverable | Check |
|---|---|---|---|
| 1 | CLI-13 | `markdown.py` helpers and golden tests | `pytest tests/unit/cli/test_markdown.py` |
| 2 | CLI-01 | `main.py`, `output.py` (`emit`, `fail`, exit codes, global options), `cmd_misc.py` with `version` | `pbt --help`, `pbt version`, `pbt version --json` |
| 3 | CLI-10 | Remove the prototype `serve` command, `server/` package, `history` alias and their tests | `grep -r "serve\|history" vector_trading/cli` finds nothing |
| 4 | CLI-02 | `common.py` | unit tests with fake alpha/data/profile |
| 5 | CLI-03 | `backtest` (Markdown and JSON, save and reuse) | `pbt backtest -a sample_momentum` and `--json` |
| 6 | DAT-07, REG-04, PRF-06 | `data inspect/validate/sample/convert`, `alphas`, `profiles` | each command's Markdown and JSON tests |
| 7 | CLI-14, CLI-05 | Signals, progress bar, NDJSON events | SIGTERM test exits 4; `--ndjson` grammar test |
| 8 | CLI-04, CLI-08, CLI-12 | `check`, `ta list`, `metrics list`, `backtest --compare` and risk flags | |
| 9 | DAT-09, DAT-12, DAT-11 | `data fetch binance`, then dataset commands | recorded-response tests |
| 10 | CLI-06, CLI-07 | `optimize`, `runs` | `--ndjson` emits `start`, `progress`, `result` |
| 11 | CLI-09, CLI-11 | JSON Schema files and validation test; one error test per error class | contract tests |
| 12 | LIV-09, LIV (paper), WEB (`ui`) | `signal`, `paper`, `ui` in their milestones | |

## 8. Tests

Per [Spec 13](../../specs/13_CLI.md) §8 and [Spec 20](../../specs/20_TESTING_AND_QUALITY.md) §3:

| Test | Where |
|---|---|
| Every command: a Markdown smoke test with Typer's `CliRunner` and a **golden** file (stable text, no colour codes, equal cell counts per table row) | `tests/unit/cli/test_cmd_<group>.py`, goldens in `tests/golden/cli/` |
| Every command: a `--json` test validated against its schema file | same file; `tests/integration/test_json_schemas.py` runs all |
| Every `--json` command: stdout parses as **one** JSON document and stderr contains **no JSON** | `tests/integration/test_json_schemas.py` |
| Every error class: exit code and `error.code` (table in [01 §5](01_conventions.md#5-exit-codes-and-error-codes)) | `tests/integration/test_cli_errors.py` (CLI-11) |
| Usage error (`pbt backtest --nope`) is `CONFIG_ERROR`, exit 1 | same |
| Long commands: progress events and the cancel path (exit 4, no partial output, within 2 s) | `tests/unit/cli/test_signals.py`, `test_cmd_data.py`, `test_cmd_optimize.py` |
| `--ndjson` on `optimize` emits `start`, at least one `progress`, a final `result` | `test_cmd_optimize.py` |
| stdout never contains `\x1b`; stdout is empty when the command fails in Markdown mode (except for report commands) | `test_output.py` |
| `pbt version` runs in under the time budget | `tests/integration/test_startup.py` |
| `cli/main.py` has under 60 lines and no command logic | `tests/unit/cli/test_main.py` |
| End to end: sample data, `check`, `backtest`, `optimize`, `runs` on a clean checkout | `tests/integration/test_e2e_cli.py` (QA-01) |

CLI coverage target: 75% ([Spec 20](../../specs/20_TESTING_AND_QUALITY.md) §7). Use `tmp_path` for databases and
outputs; never write into the working tree. Goldens are updated with `pytest --update-golden`, and the
pull request explains **why** the text changed.

## 9. Definition of done for a command

- [ ] Flags, defaults, errors and examples match the command's document and Spec 13.
- [ ] Markdown golden test, `--json` schema test, error tests, and (long commands) NDJSON and cancel tests pass.
- [ ] The schema file exists and validates the real output.
- [ ] Nothing but the result is written to stdout; no `print`; no heavy import at module level.
- [ ] `make check` passes (format, lint, types, tests); `import vector_trading` still imports no CLI libraries.
- [ ] If behaviour deviates from or extends the specs, the spec and `docs/cli/` are updated in the same
      pull request, and the deviation appears in the final report ([AGENTS.md](../../AGENTS.md): branch
      and last commit SHA, modified files, exact commands with the output tail and pass/fail counts, anything
      unfinished or contradictory, unowned files that need changes).

## 10. Common mistakes (each has been a review failure)

| Mistake | Fix |
|---|---|
| `print(...)` or `typer.echo` of results | `emit(...)`; stderr output via the stderr console only |
| Building a Markdown table inside a command | Add a renderer in `markdown.py` |
| Computing a metric or default in the command | Call the library; defaults live in `BacktestConfig`/`RiskConfig`/`AlphaSpec` |
| Reading `os.environ` outside `cli/` | Pass the value as an argument |
| Heavy import at the top of a `cmd_*.py` | Move it into the command function |
| Importing `cli` from a lower layer | Never; move the shared code down a layer |
| Usage errors exiting with code 2 | Convert to `CONFIG_ERROR`, exit 1 |
| JSON output with `NaN` | `sanitize` then `allow_nan=False` |
| Progress percent going backwards (several symbols) | Clamp in `EventWriter` |
| A test that touches `./alpha.sqlite3` or the network | Use `tmp_path` and recorded fixtures |
