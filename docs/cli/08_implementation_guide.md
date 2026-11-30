# 08. Implementation Guide

**History.** This is the original plan for a Rust CLI crate, kept as history. No such crate was
built: the CLI is Python, in `vector_trading/cli/`, and
[Spec 28](../../specs/28_CLI_CORE_AND_CLIENTS.md) describes it. The old names below are the plan's.

For the agent or developer who **builds** the CLI. Read [01_conventions.md](01_conventions.md), the
command document for your task, and [07_json_schemas.md](07_json_schemas.md) first. The authority is
[Spec 13](../../specs/13_CLI.md); the language split is [Spec 25](../../specs/25_RUST_CORE_AND_PYTHON_BINDING.md);
coding rules are in [Spec 19](../../specs/19_CODING_RULES.md), tests in
[Spec 20](../../specs/20_TESTING_AND_QUALITY.md), the workflow in [Spec 21](../../specs/21_TEAM_WORKFLOW.md).
Code below is a **sketch** that shows the shape; it is not tested code. The contract is the behaviour
described in the other documents.

The CLI is Rust (crate `vt-cli`). The `pbt` command is a few lines of Python that call
`vector_trading._core.cli_main(argv)`; nothing else in the CLI is Python.

## 1. Ground rules

| Rule | Source |
|---|---|
| `vt-cli` is the top crate before `vt-py`. It may depend on `vt-app`, `vt-io`, `vt-core`; **nothing but `vt-py` depends on it**. It is the only crate that reads environment variables and prints. | [Spec 02](../../specs/02_ARCHITECTURE.md) §1.1 |
| A command module does at most: **parse, call one `vt-app` function, render**. If a command needs logic that the library lacks, add it to `vt-app`/`vt-core` first (a separate task). | [Spec 13](../../specs/13_CLI.md) §1, §7 |
| All rendering goes through `output.rs` (`emit`, `fail`) and `markdown.rs`. | Spec 13 §7 |
| No `println!`/`eprintln!` outside `output.rs`. Library crates log with `tracing`; `vt-cli` installs a subscriber that writes to **stderr**. | [Spec 19](../../specs/19_CODING_RULES.md) §9 |
| The CLI never imports or calls Python itself. Python alphas are reached through the `AlphaCatalog` and `AlphaProvider` traits that `vt-app` defines and `vt-py` implements; in `vt-cli` tests the traits are implemented by Rust fakes. | [Spec 25](../../specs/25_RUST_CORE_AND_PYTHON_BINDING.md) §7 |
| Nothing heavy runs at start-up: `--help` and `version` do not read data, discover alphas or import user code. | Spec 13 §7 |
| A command never prompts unless stdin is a terminal and `--yes` was not given. | Spec 13 §7 |
| `cargo fmt`, `cargo clippy -D warnings`; no `unwrap`/`expect`/`panic!` outside tests. Display rounding only in `output.rs`. | Spec 19 §1, §5, §17 |
| Edit only the files your task card owns, plus matching tests. Never change the frozen contracts in Spec 03 without a contract change request. | Spec 21 §3, §6 |

## 2. Module map and ownership

| File (under `crates/vt-cli/`) | Owner task | Content |
|---|---|---|
| `src/lib.rs` | CLI-01 | `pub fn run(argv, io) -> i32`: builds the `clap` tree from the registered commands, dispatches, maps errors. **No command logic.** |
| `src/output.rs` | CLI-01, CLI-05, CLI-14 (progress part) | Global options, `CliContext`, `emit`, `fail`, error classification, JSON writer, NDJSON writer, progress sink, number formatting |
| `src/markdown.rs` | CLI-13 | Pure render functions, one per schema (`render(schema, &Value) -> String`), table helpers |
| `src/common.rs` | CLI-02 | Shared run flags and their resolution (alpha, data, profile, instruments, params, period) |
| `src/signals.rs` | CLI-14 | `SIGINT`/`SIGTERM` handlers (`signal-hook`) setting the `CancelToken` |
| `src/commands/misc.rs` | CLI-01, CLI-08 | `version`, `ta list`, `metrics list` |
| `src/commands/backtest.rs` | CLI-03, CLI-12 | `backtest` (alias `simulate`), compare, risk flags, combine |
| `src/commands/check.rs` | CLI-04 | `check` |
| `src/commands/optimize.rs` | CLI-06 | `optimize` |
| `src/commands/runs.rs` | CLI-07 | `runs list/show/export/delete` |
| `src/commands/alphas.rs` | REG-04 | `alphas list/show/new/lint` |
| `src/commands/profiles.rs` | PRF-06 | `profiles list/show/validate/init/calendar` |
| `src/commands/data.rs` | DAT-07, then DAT-09, DAT-12, DAT-11 (**one owner, in that order**) | `data inspect/validate/sample/convert`, then `fetch`, `list/show/preview/refresh` |
| `src/commands/signal.rs`, `paper.rs` | LIV-09, LIV-10 | `signal`, `paper` |
| `src/commands/ui.rs` | WEB-12 | `ui` (the only place that starts a process) |
| `schemas/*.json` | CLI-09 | One JSON Schema file per `vt.*.v1` |
| `tests/*.rs` | each task | `json_schemas.rs` (CLI-09), `cli_errors.rs` (CLI-11), `e2e.rs` (QA-01), one `cmd_<group>.rs` per command module |

Task details and "done when" checks are on the [task board](../../specs/23_TASK_BOARD.md); a task brief
follows [Spec 21](../../specs/21_TEAM_WORKFLOW.md) §9.2.

## 3. How a command is built

```
argv ──► clap parses ──► CliContext (global options) ──► resolve inputs (common.rs)
      ──► ONE vt-app call (backtest(), check_alpha(), optimize(), store.list_runs(), ...)
      ──► a serde value of the result (the library's to_json())
      ──► emit(ctx, "vt.<name>.v1", value)      # Markdown | JSON envelope | NDJSON result
```

Errors take a second path: a `VtError` returned by any step reaches `fail(ctx, err)`, which classifies
it ([01 §5](01_conventions.md#5-exit-codes-and-error-codes)), renders it for the active mode and returns
the exit code.

### 3.1 Self-registering commands

```rust
/// One command group. Registered with `inventory`, so adding a file does not touch lib.rs.
pub trait CommandGroup: Sync {
    fn name(&self) -> &'static str;                         // "backtest", "runs", ...
    fn command(&self) -> clap::Command;                     // flags, help, subcommands
    fn run(&self, ctx: &CliContext, matches: &clap::ArgMatches) -> Result<Outcome, VtError>;
}
inventory::collect!(&'static dyn CommandGroup);

// in commands/check.rs
struct Check;
impl CommandGroup for Check { /* ... */ }
inventory::submit!(&Check as &dyn CommandGroup);
```

`Outcome` holds the schema name, the data value and an exit code hint (0, or 3 for a failed `check`
report); `emit` does the rest. Global options (`--json`, `--ndjson`, `--quiet`, `--no-color`, `--debug`,
`--database`, `--alphas-dir`, `--profiles-dir`) are declared once in `output.rs` as a `clap` argument
group that `lib.rs` adds to **every** command, so they are accepted after the command name
([01 §2](01_conventions.md#2-global-options)). `simulate` is a hidden alias of `backtest`
(`Command::visible_alias` is not used; add an alias that `--help` hides).

### 3.2 A thin command

```rust
fn run(&self, ctx: &CliContext, m: &ArgMatches) -> Result<Outcome, VtError> {
    let inputs = common::resolve_run_inputs(ctx, m)?;                  // alpha, params, data, profile, period
    let report = vt_app::engine::check_alpha(&inputs.data, &*inputs.alpha, &CheckOptions::from(m)?, ctx.cancel(), ctx.progress())?;
    Ok(Outcome::report("vt.check.v1", report.to_json(), report.ok()))  // a failing report is a Report outcome
}
```

- `common::resolve_run_inputs` implements [02 §1.1](02_run_commands.md#11-resolution-steps-the-same-order-in-all-three-commands):
  it asks `ctx.alphas()` (an `Arc<dyn AlphaCatalog>`, supplied by `vt-py` at runtime and by a fake in
  tests) to discover or load alphas.
- Where a result is a library type, use its `to_json()` (stable key order). The CLI only **adds**
  transport fields (`run_id`, `reused`, paging) and downsamples the equity curve.
- A failing report ([01 §7](01_conventions.md#7-report-commands-check-validate-lint-proposed)) is
  `Outcome::report(..., ok = false)`: `emit` prints the report, then `fail` prints the error line.

### 3.3 Error mapping and `fail`

```rust
pub fn classify(kind: ErrorKind) -> (&'static str, i32) {
    match kind {
        ErrorKind::ProfileValidation => ("PROFILE_INVALID", 1),
        ErrorKind::Config => ("CONFIG_ERROR", 1),
        ErrorKind::Data => ("DATA_ERROR", 1),
        ErrorKind::AlphaNotFound => ("ALPHA_NOT_FOUND", 1),
        ErrorKind::AlphaDuplicate => ("ALPHA_DUPLICATE", 1),
        ErrorKind::AlphaImport => ("ALPHA_IMPORT", 1),
        ErrorKind::AlphaOutput => ("ALPHA_OUTPUT", 1),
        ErrorKind::BannedMethod => ("BANNED_METHOD", 1),
        ErrorKind::Alpha => ("ALPHA_ERROR", 1),          // proposed
        ErrorKind::Store => ("STORE_ERROR", 1),
        ErrorKind::Paper => ("PAPER_ERROR", 1),          // proposed
        ErrorKind::Lookahead => ("LOOKAHEAD", 3),
        ErrorKind::Cancelled => ("CANCELLED", 4),
        ErrorKind::Internal => ("INTERNAL", 2),
    }
}
```

The match is exhaustive, so adding an `ErrorKind` without a code does not compile. `clap` usage
errors are converted to `CONFIG_ERROR`, exit 1 (use `Command::try_get_matches_from` and map the
`clap::Error`; clap's own exit code 2 would collide with `INTERNAL`).

`fail(ctx, err)`:

1. `(code, exit) = classify(err.kind)`; build `details` (`problems` for a profile error; `traceback`
   only for `Internal` with `--json --debug`).
2. Markdown mode: write `Error [CODE]: message`, optional detail lines and `Fix: ...` to **stderr**;
   `CANCELLED` writes only `Cancelled.`.
3. JSON mode: the error envelope on **stdout**. NDJSON mode: a `cancelled` event first for
   `CANCELLED`, then the `error` event.
4. Return the exit code. `run` returns it to `cli_main`, which returns it to the launcher
   (`sys.exit`). A panic is caught at the top of `run` (`catch_unwind`) and becomes `INTERNAL`, exit 2.

### 3.4 Writing stdout

All writes go through a small `Io` struct holding `stdout` and `stderr` writers, so tests capture them.
A broken pipe (`pbt ... | head`) is not an error: stop quietly with exit 0. JSON text is
`serde_json::to_string_pretty` after `sanitize` (NaN and infinity to `null`, datetimes to ISO 8601
`Z`). NDJSON uses compact one-line values, flushed after every line.

### 3.5 NDJSON writer and progress sink

```rust
pub struct EventWriter { /* enforces the grammar of 01 section 8 */ }
impl EventWriter {
    pub fn start(&mut self, command: &str, total: Option<u64>);
    pub fn progress(&mut self, ev: &ProgressEvent);       // clamps percent: never decreases, < 100 until result
    pub fn notice(&mut self, message: &str);
    pub fn result(&mut self, schema: &str, data: &Value);  // terminal
    pub fn cancelled(&mut self, message: &str);
    pub fn error(&mut self, error: &Value);                // terminal
}
```

The writer enforces (and tests prove): non-decreasing `percent`, exactly one terminal event, nothing
after it, at most 10 `progress` events per second without dropping the last event of a unit of work.
The progress sink turns library `ProgressEvent`s into NDJSON events (`--ndjson`) or an `indicatif` bar
on stderr (terminal, not `--quiet`), or nothing. The clock used for throttling is injectable.

### 3.6 Signals

`signals.rs` installs `SIGINT` and `SIGTERM` handlers (`signal-hook`) that call `token.cancel()` on the
command's `CancelToken` (an `Arc<AtomicBool>`); a second `SIGINT` exits the process at once (code 4).
The command passes `cancel` and `progress` to the `vt-app` call. A `Cancelled` error goes through
`fail`: `Cancelled.` on stderr (Markdown) or `cancelled` + `error` events (NDJSON), exit 4. Inside
`cli_main` Rust owns these handlers, so Python's `KeyboardInterrupt` is not used. A subprocess test
sends `SIGTERM` and asserts exit 4 within 2 seconds and no partial files.

## 4. `markdown.rs`

Pure functions: `serde_json::Value` in, `String` out. No I/O, no colour, no box-drawing, no HTML. One
renderer per schema:

```rust
pub fn render(schema: &str, data: &Value) -> Result<String, VtError>;   // dispatches on the schema id
```

Helpers (all golden-tested with `insta`): `heading`, `table(headers, rows, align)`, `record_table`,
`code_block`, `warning`, `page_footer`, and the formatters `fmt_pct(x, signed)`, `fmt_ratio`,
`fmt_money`, `fmt_dt`, `fmt_int`, `fmt_num`, `fmt_params`, `fmt_null`
([01 §10.2](01_conventions.md#102-number-and-value-formats)).

Rules the helpers enforce (tests): every row of a table has the same number of cells; `|` inside a cell
is escaped as `\|`; newlines inside a cell become a space; the output ends with exactly one newline;
`"\x1b"` never appears; a table with no rows is replaced by a sentence, never a header with no body.

`emit` calls `markdown::render`, so a command never builds Markdown itself.

## 5. `common.rs`: run inputs

`resolve_run_inputs(ctx, matches)` implements
[02 §1.1](02_run_commands.md#11-resolution-steps-the-same-order-in-all-three-commands) and returns a
`RunInputs` struct: the `Arc<dyn AlphaProvider>` and its `AlphaSpec`, the params map, the loaded
`DataFrame`, the resolved `MarketProfile`, the optional instruments table, the data path, and the
start/end values. It prints stderr notices (profile override, validation warning summary). Other
helpers: `parse_set_args`, `parse_combine`, `build_risk_config`, `build_backtest_config`,
`downsample_curve`.

## 6. Start-up time

`pbt version` must run in under 0.2 s and `pbt --help` must stay fast
([Spec 13](../../specs/13_CLI.md) §9, [Spec 25](../../specs/25_RUST_CORE_AND_PYTHON_BINDING.md) §14):

- The launcher imports `vector_trading` (whose `__init__` re-exports lazily) and calls `_core.cli_main`.
  Nothing in `vector_trading` imports user alphas at import time.
- `version` prints compile-time constants (`env!("CARGO_PKG_VERSION")`, the Polars crate version, and
  the interpreter version that `cli_main` receives from the launcher). It reads no files.
- `--help` is generated by `clap` without touching the disk.
- Measure with a test that spawns `pbt version` and asserts the wall time with a generous CI margin
  (for example 1 s), and report the local number in your evidence.

## 7. Build order

Follow the dependency order of the [task board](../../specs/23_TASK_BOARD.md). Until a lower layer
exists, build against a **fake** of its trait (`FnAlpha`, `FakeAccount`) from `vt-testkit`.

| Step | Tasks | Deliverable | Check |
|---|---|---|---|
| 1 | CLI-13 | `markdown.rs` helpers and golden tests | `cargo test -p vt-cli markdown` |
| 2 | CLI-01 | `lib.rs` (`run`), `output.rs` (`emit`, `fail`, exit codes, global options), `commands/misc.rs` with `version` | `pbt --help`, `pbt version`, `pbt version --json` |
| 3 | CLI-10 | Remove the prototype Python CLI, `serve` command, server package and `history` alias | `git grep -n "serve\|history" vector_trading` finds nothing |
| 4 | CLI-02 | `common.rs` | tests with fake alpha, data and profile |
| 5 | CLI-03 | `backtest` (Markdown and JSON, save and reuse) | `pbt backtest -a sample_momentum` and `--json` |
| 6 | DAT-07, REG-04, PRF-06 | `data inspect/validate/sample/convert`, `alphas`, `profiles` | each command's Markdown and JSON tests |
| 7 | CLI-14, CLI-05 | Signals, progress bar, NDJSON events | SIGTERM test exits 4; `--ndjson` grammar test |
| 8 | CLI-04, CLI-08, CLI-12 | `check`, `ta list`, `metrics list`, `backtest --compare` and risk flags | |
| 9 | DAT-09, DAT-12, DAT-11 | `data fetch binance`, then dataset commands | recorded-response tests |
| 10 | CLI-06, CLI-07 | `optimize`, `runs` | `--ndjson` emits `start`, `progress`, `result` |
| 11 | CLI-09, CLI-11 | JSON Schema files and validation test; one error test per `ErrorKind` | contract tests |
| 12 | LIV-09, LIV-10, WEB-12 | `signal`, `paper`, `ui` in their milestones | |

## 8. Tests

Per [Spec 13](../../specs/13_CLI.md) §8 and [Spec 20](../../specs/20_TESTING_AND_QUALITY.md) §3. All of
these call `vt_cli::run(argv, &mut io)` in process with Rust fake alphas unless noted:

| Test | Where |
|---|---|
| Every command: a Markdown **golden** (`insta` snapshot: stable text, no colour codes, equal cell counts per table row) | `tests/cmd_<group>.rs` |
| Every command: a `--json` test validated against its schema file | same; `tests/json_schemas.rs` runs all |
| Every `--json` command: stdout parses as **one** JSON document and stderr contains **no JSON** | `tests/json_schemas.rs` |
| Every `ErrorKind`: exit code and `error.code` (table in [01 §5](01_conventions.md#5-exit-codes-and-error-codes)) | `tests/cli_errors.rs` (CLI-11) |
| A usage error (`pbt backtest --nope`) is `CONFIG_ERROR`, exit 1 | same |
| Long commands: progress events and the cancel path (exit 4, no partial output, within 2 s) | `tests/cmd_data.rs`, `cmd_optimize.rs` (cancel via the token), subprocess test for signals |
| `--ndjson` on `optimize` emits `start`, at least one `progress`, a final `result` | `tests/cmd_optimize.rs` |
| stdout never contains `\x1b`; stdout is empty when a command fails in Markdown mode (except report commands) | `tests/cli_errors.rs` |
| `pbt version` runs under the time budget; the console script works with a real Python alpha | `tests/python/test_e2e_cli.py` (subprocess) |
| `lib.rs` contains no command logic | review, plus a line-count test |
| End to end: sample data, `check`, `backtest`, `optimize`, `runs` on a clean checkout | `tests/e2e.rs` (QA-01) |

Coverage target for `vt-cli`: 75% ([Spec 20](../../specs/20_TESTING_AND_QUALITY.md) §8). Use `tempfile`
for databases and outputs; never write into the working tree. Update goldens with
`cargo insta review` (or `UPDATE_GOLDEN=1`), and the pull request explains **why** the text changed.

## 9. Definition of done for a command

- [ ] Flags, defaults, errors and examples match the command's document and Spec 13.
- [ ] Markdown golden test, `--json` schema test, error tests, and (long commands) NDJSON and cancel tests pass.
- [ ] The schema file exists and validates the real output.
- [ ] Nothing but the result is written to stdout; no `println!` outside `output.rs`; no logic in `lib.rs`.
- [ ] `make check` passes (Rust checks, extension build, Python checks).
- [ ] If behaviour deviates from or extends the specs, the spec and `docs/cli/` are updated in the same
      pull request, and the deviation appears in the final report ([AGENTS.md](../../AGENTS.md): branch
      and last commit SHA, modified files, exact commands with the output tail and pass/fail counts, anything
      unfinished or contradictory, unowned files that need changes).

## 10. Common mistakes (each has been a review failure)

| Mistake | Fix |
|---|---|
| `println!` of results | `emit(...)`; stderr output only through `output.rs` |
| Building a Markdown table inside a command | Add a renderer in `markdown.rs` |
| Computing a metric or default in the command | Call `vt-app`; defaults live in `BacktestConfig`/`RiskConfig`/`AlphaSpec` |
| Reading `std::env` outside `vt-cli` | Pass the value as an argument |
| Calling Python or PyO3 from `vt-cli` | Use the `AlphaCatalog`/`AlphaProvider` traits |
| Importing `vt-cli` from a lower crate | Never; move the shared code down a crate |
| Usage errors exiting with code 2 | Convert the `clap::Error` to `CONFIG_ERROR`, exit 1 |
| JSON output with `NaN` | `sanitize` before serializing |
| Progress percent going backwards (several symbols) | Clamp in `EventWriter` |
| A test that touches `./alpha.sqlite3` or the network | Use `tempfile` and recorded fixtures |
