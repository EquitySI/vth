# Spec 13: Command-Line Interface (`vth`)

| | |
|---|---|
| **Status** | Ready |
| **Milestone** | `backtest`, `alphas`, `profiles`, `data` in M1. `check` in M2. `optimize`, `runs` in M3. |
| **Owner lane** | CLI |
| **Code** | Python: `vector_trading/cli/` (Typer). `main.py` builds the command tree and installs the cancel handlers; `runner.py` holds the output modes, the envelope, the error codes, the events and cancellation; `render.py` the text tables; `commands/` the command modules (section 2). The commands call `vector_trading.services`; some also call `vector_trading.connectors`, `vector_trading.host` or the Rust core, `vector_trading._core`, built from `crates/vt-py` ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md)) |
| **Depends on** | Every library spec. The CLI adds no business logic. |

---

## 1. Role

`vth` is the product surface. A person at a terminal, a shell script, an AI agent and the web UI
all use the same commands. Therefore:

- Every command works without any background process.
- Every command that returns information supports `--json`.
- The CLI only parses arguments, calls the library, and renders the result. If a command needs
  logic that is not in the library, the logic is added to the library first.

The command is `vth` (`vector_trading.cli.main:main`).
The old name `pbt` stays as an alias until 0.3.0. <!-- legacy name until 0.3.0 -->
The alias is to print one notice line on stderr, only when stderr is a terminal and the command has
no `--json` or `--ndjson` ([Spec 36](36_PRODUCT_NAMES.md) section 3). `pyproject.toml` is to
install both console scripts ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 4).

**Not built yet:** `pyproject.toml` installs one script, `pbt`, which runs `main`. <!-- legacy name until 0.3.0 -->
There is no `vth` script, no `legacy_main` and no notice. Where this spec writes `vth`, run
`pbt` today. <!-- legacy name until 0.3.0 -->

## 2. Command tree

```
vth
├── backtest            Run one backtest (alias: simulate)
├── check               Prefix test and lookback measurement for an alpha
├── optimize            Parameter sweep with train/test split
├── runs
│   ├── list            List stored runs
│   ├── show <id>       One run and its ranked steps
│   ├── export <id>     Write an artifact (equity, trades, positions, result) to a file or stdout
│   └── delete <id>     Remove a run
├── alphas
│   ├── list            Registered alphas with parameters
│   ├── show <name>     One alpha in detail
│   ├── new <name>      Create a strategy file from a template
│   └── lint <file>     Import check without importing
├── profiles
│   ├── list
│   ├── show <id|file>
│   ├── validate <file>
│   ├── init            Write a starter YAML
│   └── calendar <id>   List trading days in a range
├── data
│   ├── inspect <file>  Schema, rows, symbols, date range, interval
│   ├── validate <file> Full panel validation with a problem report
│   ├── convert <file>  Normalize a CSV or Parquet file to the panel format
│   ├── fetch binance   (M2) Download public Binance klines and symbol filters, with progress
│   ├── list            (M2) The datasets in data/ with their metadata
│   ├── show <name>     (M2) One dataset: metadata, columns, how it was downloaded
│   ├── preview <name>  (M2) First rows of a dataset
│   ├── refresh <name>  (M2) Download the dataset's snapshot again
│   └── sample          Generate the synthetic sample panel
├── ta list             Operator catalog with metadata
├── metrics list        Metric names and descriptions
├── version
├── ui                  (M4) Start the web UI
├── signal              (M5) One-shot: target weights and order intents for the latest bar
└── paper               (M5) Paper trading: start, status, pause, resume, stop
```

The tree above is the M1 to M5 design, not the list of what exists: `profiles init`,
`data convert`, `data fetch binance` and the alias `simulate` do not exist.
[Spec 28](28_CLI_CORE_AND_CLIENTS.md) section 4 is the command inventory. It does not list
`live run` yet.

The command modules are in `vector_trading/cli/commands/`. A module's `add(app)` function
registers its commands with the Typer app through the `runner.cmd` decorator, which gives every
command `--json`, `--ndjson`, `--home` and `--quiet`. Many groups have a module of their own.
Others share one (`profiles.py` also holds `ta` and `metrics`, `data.py` holds `ohlcv` and
`sources`, `alphas.py` holds `editor`, and `core.py` holds `config` and `update`), and the `bots`
group spans `bots.py`, `schedules.py` and `schedule_runs.py`. In `main.py` a new module adds one
import and one `add` call; which bots and remote devices may run a command is set in their own
scope tables. The entry point
`vector_trading.cli.main:main` installs the signal handlers and runs the app; the gateway runs the
same commands in process through `runner.run_in_process` ([Spec 28](28_CLI_CORE_AND_CLIENTS.md)).

## 3. Conventions for every command

### 3.1 Global options

| Option | Env variable | Default | Meaning |
|---|---|---|---|
| `--json` | - | off | Print exactly one JSON document on stdout instead of text. |
| `--ndjson` | - | off | For long commands: print one JSON event per line on stdout, ending with a `result` or `error` event. |
| `--database PATH` | `VT_DATABASE` | `./alpha.sqlite3` | Snapshot store |
| `--alphas-dir PATH` | `VT_ALPHAS_DIR` | `./alphas` | Where alphas are discovered |
| `--profiles-dir PATH` | `VT_PROFILES_DIR` | `./profiles` | Where user profiles are found |
| `--quiet` | - | off | Suppress progress output on stderr |
| `--no-color` | `NO_COLOR` | off | No colours on stderr (stdout never has colours) |

### 3.2 Output rules

| Stream | Content |
|---|---|
| stdout | The result as **plain text** (the default; people and AI agents read this), or JSON with `--json`, or JSON events with `--ndjson`. Nothing else, and never colour codes. |
| stderr | Progress bar (only when stderr is a terminal), notices, warnings, errors, log lines |

A script can therefore always do `vth ... --json | jq`, and an agent can read the default output
as it is ([D-70](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

### 3.3 JSON envelope

Success:

```json
{"ok": true, "schema": "vt.backtest.v1", "data": { }}
```

Failure:

```json
{"ok": false, "schema": "vt.error.v1",
 "error": {"code": "PROFILE_INVALID", "message": "profile 'x' is invalid (2 problems)",
           "details": {"problems": [{"field": "lot_size", "message": "must be > 0, got 0"}]}}}
```

### 3.4 Exit codes and error codes

| Exit | Meaning | Error classes -> `error.code` |
|---|---|---|
| 0 | Success | - |
| 1 | The user must change something | `ConfigError` -> `CONFIG_ERROR`; `ProfileValidationError` -> `PROFILE_INVALID`; `DataError` -> `DATA_ERROR`; `AlphaNotFoundError` -> `ALPHA_NOT_FOUND`; `DuplicateAlphaError` -> `ALPHA_DUPLICATE`; `AlphaImportError` -> `ALPHA_IMPORT`; `AlphaOutputError` -> `ALPHA_OUTPUT`; `BannedMethodError` -> `BANNED_METHOD`; `StoreError` -> `STORE_ERROR` |
| 2 | Unexpected failure (bug) | any other exception -> `INTERNAL` (traceback on stderr, or in `details.traceback` with `--json --debug`) |
| 3 | A check failed | `LookaheadBiasError` -> `LOOKAHEAD`; a `vth check` that is not ok exits 3 with its report (`data.ok` is false) and no error code: `CHECK_FAILED` is not emitted |
| 4 | Cancelled by the user | `CancelledError` -> `CANCELLED` (Ctrl-C, SIGTERM, or a cancel from the web UI) |

### 3.5 NDJSON events

Used by `backtest`, `check`, `optimize` and `data fetch` / `data refresh` so a UI can show progress.

```json
{"event": "start",    "command": "optimize", "total": 60}
{"event": "progress", "done": 12, "total": 60, "percent": 20.0, "best": {"params": {"fast_span": 8}, "sharpe_ratio": 1.1}}
{"event": "notice",   "message": "reused run 3fa2c81e0b7d4a66"}
{"event": "result",   "ok": true, "schema": "vt.optimize.v1", "data": { }}
```

Data downloads use the `ProgressEvent` fields of [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md), section 5.1:

```json
{"event": "start",     "command": "data.fetch", "total": 8640}
{"event": "progress",  "stage": "download", "label": "BTCUSDT", "done": 2400, "total": 4320, "percent": 26.4}
{"event": "cancelled", "message": "cancelled by user", "partial_output": false}
{"event": "error",     "ok": false, "schema": "vt.error.v1", "error": {"code": "CANCELLED", "message": "..."}}
```

`percent` is between 0 and 100 with one decimal, never decreases, and reaches `100.0` only in the
`result` event. The last line is always a `result` or an `error` event with the same payload as
`--json` would print (a cancelled run ends with a `cancelled` event followed by the `error` event).

### 3.6 Progress and cancellation in the terminal

- In a terminal, a progress bar is drawn on **stderr**: `[##########----------]  50.0%  BTCUSDT`.
  Not in a pipe, and not with `--quiet`.
- `Ctrl-C` and `SIGTERM` set the command's `CancelToken` (the handlers of `main.py` call
  `runner.cancel_current()`; creating the file named by `VT_CANCEL_FILE` does the same on every
  system). The command stops at
  the next safe point (within 2 seconds), deletes its temporary files, leaves existing outputs
  untouched, prints `Cancelled.` on stderr and exits with code 4. A second `Ctrl-C` exits at once.
- The web UI's cancel button sends `SIGTERM` ([Spec 16](16_WEB_UI.md), section 6), so it follows the
  same path.

## 4. Command reference

### 4.1 Shared run flags (`backtest`, `check`, `optimize`)

| Flag | Short | Default | Meaning |
|---|---|---|---|
| `--alpha NAME` | `-a` | - | Registered alpha name |
| `--strategy PATH` | `-s` | - | Strategy file. One of `--alpha` / `--strategy` is required. |
| `--data PATH` | `-d` | `data/sample_crypto_panel.parquet` | Panel file |
| `--profile ID|PATH` | `-p` | `binance_spot` | Market profile |
| `--instruments PATH` | | - | Instruments table |
| `--set KEY=VALUE` | | repeatable | Parameter override |
| `--start DATE`, `--end DATE` | | whole file | Trading period |
| `--interval STR` | | inferred | Force the bar interval |
| `--unsafe-imports` | | off | Disable the strategy import check |

### 4.2 `vth backtest`

Additional flags:

| Flag | Default | Meaning |
|---|---|---|
| `--cash FLOAT` | `1000000000` | Initial cash |
| `--fill-at next_open|next_close` | `next_open` | |
| `--slippage-bps FLOAT` | `5` | |
| `--max-volume-pct FLOAT` | off | |
| `--risk FILE` | - | `RiskConfig` YAML |
| `--position-mode`, `--max-gross-leverage`, `--max-asset-weight`, `--stop-loss-pct`, `--take-profit-pct`, `--trailing-stop-pct`, `--max-dd-pct` | - | Override single risk fields |
| `--combine "a=0.4,b=0.6"` | - | Blend registered alphas instead of `--alpha` |
| `--compare` | off | Also run the raw and benchmark variants |
| `--benchmark SPEC` | auto | `equal_weight`, `buy_hold:SYMBOL`, `none` |
| `--no-check` | off | Skip the look-ahead pre-check |
| `--save / --no-save` | `--save` | Store the run |
| `--rerun` | off | Do not reuse an identical stored run |
| `--out DIR` | - | Also write Parquet and JSON files to a directory |
| `--note TEXT` | - | Free text stored with the run |
| `--curve-points N` | `500` | Points of the equity curve included in JSON output |

Examples with options that exist today, after `vth data sample` has written the dataset
`sample_panel`. Several flags of the tables above do not exist; `vth backtest --help` lists those
that do.

```bash
vth backtest -a sample_momentum -d sample_panel
vth backtest -a sample_momentum -d sample_panel -P lookback=25 --initial-cash 2000000000 --risk '{"max_gross_leverage": 1.0}'
vth backtest -s alphas/sample_momentum.py -a sample_momentum -d sample_panel -p binance_spot --json
```

### 4.3 `vth check`

See [Spec 06](06_CAUSALITY_AND_PARITY.md), section 8.

### 4.4 `vth optimize`

Shared run flags plus the `backtest` flags for cash, fills and risk, plus:

| Flag | Short | Default | Meaning |
|---|---|---|---|
| `--grid SPEC` | `-g` | repeatable | [Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md), section 2.1 |
| `--constraint EXPR` | | - | Boolean expression |
| `--config FILE` | `-c` | - | Experiment YAML; flags override it |
| `--objective KEY` | `-o` | `sharpe_ratio` | Any metric key |
| `--min-trades N` | | `10` | Eligibility threshold |
| `--test-frac F` / `--test-start DATE` / `--no-split` | | `0.3` | Split |
| `--max-combos N` | | `5000` | Safety limit |
| `--jobs N` | `-j` | `1` | Worker threads |
| `--top N` | | `10` | Rows shown in the table and included in JSON |
| `--top-k-artifacts N` | | `5` | Steps whose curves are stored |

### 4.5 `vth runs`

| Command | Flags |
|---|---|
| `runs list` | `--alpha TEXT` (substring), `--profile ID`, `--kind`, `--since DATE`, `--page N`, `--page-size N` (default 20) |
| `runs show ID` | `--order-by COLUMN` (default `rank`), `--desc`, `--min-trades N`, `--eligible-only`, `--page`, `--page-size`, `--with-curve` (include the best step's equity curve) |
| `runs export ID` | `--what equity|trades|positions|result`, `--step RANK` (default 1), `--variant main|train|test|raw|managed|benchmark`, `--format parquet|csv|json`, `-o FILE` (default stdout for csv and json) |
| `runs delete ID` | `--yes` to skip the confirmation prompt |

### 4.6 `vth alphas`, `vth profiles`, `vth data`

See [Spec 11](11_ALPHA_REGISTRY_AND_PLAYBOOK.md) section 6, [Spec 07](07_MARKET_PROFILES.md)
section 7, and [Spec 14](14_DATA_LOADING_AND_INGESTION.md) sections 6 and 8. `vth signal` and
`vth paper` are in [Spec 15](15_PAPER_TRADING.md), section 9.

## 5. JSON schemas

The output differs from the field lists below in places: `data` of `vt.version.v1` has `version`,
`engine` and `python`, and an item of `vt.profiles.list.v1` has `id`, `builtin`, `file`, `profile`,
`valid` and `problems`. `docs/cli/07_json_schemas.md`, which gives the lists with types, differs in
the same two places. Which side changes is not decided. No test checks these lists as a whole; tests
in `tests/cli/` run many commands with `--json` and check their envelopes. No JSON Schema files
exist yet. Field lists (summary):

| Schema | `data` fields |
|---|---|
| `vt.backtest.v1` | `run_id`, `reused`, `alpha`, `params`, `profile`, `currency`, `period {start,end,bars}`, `metrics {}`, `diagnostics {}`, `assumptions [str]`, `events [..]`, `equity_curve [[datetime, equity, drawdown], ...]`, `trades_count` |
| `vt.compare.v1` | `run_id`, `variants {raw, managed, benchmark}` each shaped like `vt.backtest.v1` without `run_id` |
| `vt.check.v1` | The `CheckReport` fields ([Spec 06](06_CAUSALITY_AND_PARITY.md), section 7) plus `ok` |
| `vt.optimize.v1` | `run_id`, `reused`, `alpha`, `profile`, `objective`, `split {at, train, test}` or `null`, `combinations`, `eligible`, `overfit {}`, `steps [..top N..]` |
| `vt.runs.list.v1` | `page`, `page_size`, `total`, `items [{id, kind, created_at, alpha, profile, combinations, objective, best_objective, checked}]` |
| `vt.runs.show.v1` | `run {..}`, `page`, `page_size`, `total`, `steps [{rank, idx, params, eligible, error, metrics {}, test_metrics {}}]`, optional `equity_curve` |
| `vt.alphas.list.v1` | `items [{name, description, params [{name,type,default}], lookback, tags, source_file}]`, `errors [{file, message}]` |
| `vt.alphas.show.v1` | One item plus `source_sha` |
| `vt.profiles.list.v1` | `items [{market_id, description, currency, source}]` |
| `vt.profiles.show.v1` | Full profile dict plus `source` |
| `vt.profiles.validate.v1` | `valid`, `problems [{field, message}]` |
| `vt.data.inspect.v1` | `path`, `rows`, `symbols`, `symbol_list` (first 50), `start`, `end`, `interval`, `columns [{name,dtype,nulls}]`, `fingerprint` |
| `vt.data.validate.v1` | `valid`, `problems [{rule, symbol, datetime, message}]` (first 100), `problem_count` |
| `vt.data.list.v1` | `items [{name, path, source, symbols, interval, start, end, rows, size_bytes, updated_at, refreshable}]` |
| `vt.data.show.v1` | One list item plus `columns [{name, dtype}]`, `recipe {...}` or `null`, `fingerprint`, `symbol_list` |
| `vt.data.preview.v1` | `name`, `columns [str]`, `rows [[...]]`, `limit`, `offset`, `total` |
| `vt.data.fetch.v1` | `source`, `symbols`, `interval`, `start`, `end`, `rows`, `output`, `instruments_output`, `appended`, `problem_count` |
| `vt.signal.v1` | `datetime`, `alpha`, `profile`, `targets [{symbol, raw_weight, target_weight, rule}]`, `intents [{symbol, delta_qty}]`, `rejections [..]` |
| `vt.paper.status.v1` | `session`, `control_state`, `last_bar`, `equity`, `cash`, `positions [{symbol, qty, avg_price, market_value, unrealized_pnl}]`, `open_orders`, `breaker` |
| `vt.exec.run.v1` | `parent_id`, `attempt`, `state`, `algo`, `profile`, `connector`, `account`, `symbol`, `side`, `qty`, `window {start,end,interval}`, `filled_qty`, `unfilled_qty`, `reference_price`, `halted`, `dry_run`, `slices [{index, client_order_id, due_at, qty, price_rule, price, reference_price, plan_status, order_status, filled_qty, duplicate, would_submit, error}]`, `totals {planned,sent,would_submit,duplicate,skipped,failed,not_sent}`, `errors [{code,message,details,exit_code,slice?}]`, `journal {path,plan_hash}` ([Spec 35](35_EXECUTION_MODEL.md) section 11) |
| `vt.ta.list.v1` | `items [{name, kind, memory, tier, params, outputs}]` |
| `vt.metrics.list.v1` | `items [{key, description}]` |
| `vt.version.v1` | `version`, `python`, `polars` |

Compatibility rule: adding a field is allowed within `v1`. Removing or renaming a field, or
changing its meaning, needs `v2` and a contract change request.

## 6. Text output (the default)

[D-70](24_DECISIONS_AND_OPEN_QUESTIONS.md) replaces the Markdown default of D-36: "**CLI output is
plain text by default** (aligned tables, `key  value` blocks, no colour, no Markdown syntax);
`--json` prints one envelope; `--ndjson` prints events."
[Spec 28](28_CLI_CORE_AND_CLIENTS.md) section 2 is the output contract.

- A command's error goes to stderr as `Error [CODE]: message`, followed by the listed problems when
  there are any, with the exit code of section 3.4. With `--json` the error envelope is printed on
  stdout instead.
- A command line that cannot be parsed, such as one with an unknown command or option, gets Typer's
  own usage message on stderr and exit code 2, also with `--json`.
- The rendering helpers are in `vector_trading/cli/render.py` (pure functions); the stderr progress
  bar is drawn by `runner.py`.

The M1 to M5 design also asks for the following. This spec does not claim that every command does
it today:

- Numbers: percentages with two decimals and a sign for returns, ratios with two decimals, money
  with thousands separators, datetimes as ISO 8601 UTC.
- Long lists are paged and the page footer says how to get the next page (`--page 2`).
- Every `backtest` summary ends with the assumptions block ([Spec 10](10_BACKTEST_ENGINE.md),
  section 6.1) and the run id.
- Warnings (overfitting, unbounded lookback, rule counts that suggest a mismatch) are clearly
  marked after the table.

## 7. Implementation rules

| Rule | Reason |
|---|---|
| Command functions contain at most: parse, call one library function, render | Keeps logic testable without the CLI |
| Output goes through `runner.py` (the `cmd` decorator prints the result, `_fail` the error) and `render.py`. Also today: `runs export` writes its table to stdout itself, the text events of `data live` and `paper start` use `typer.echo`, and the bot guard (`services/bots/guard.py`) writes the envelope of a command it refuses | One place for the envelope, the text form and exit codes |
| A command returns a `Result` and the runner prints it; `print` is denied by the linter (`ruff` rule `T20`); the Rust crates never print | stdout must stay clean for JSON |
| Nothing heavy runs before a command needs it: `vth --help` and `vth version` do not read data, discover alphas or import user code | They stay fast |
| A command never prompts for input unless stdin is a terminal and `--yes` was not given | Scripts must not hang |

## 8. Testing

- The command groups, all but `update` (its tests are in `tests/services/test_updater.py`), have
  tests in `tests/cli/` that run the Typer app in process on a temporary home. These tests cover text
  output, `--json` envelopes and error paths, though not every command has each. A few tests run the
  command in a subprocess, as `python -m vector_trading.cli.main`; no test runs the installed console
  script yet.
- Every error class has one test that checks exit code and `error.code`.
- Not written yet: a test that runs each `--json` command and asserts that stdout parses as a single
  JSON document and stderr contains no JSON.

## 9. Acceptance checklist

- [ ] The command tree in section 2 (M1 to M3 parts) exists; `vth --help` lists it.
- [ ] `vth version` runs in under 0.3 s (no heavy imports at start-up).
- [ ] Every command in the tree supports `--json` and its output validates against its schema file.
- [ ] Exit codes follow section 3.4 for every error class.
- [ ] `--ndjson` on `optimize` emits `start`, at least one `progress`, and a final `result`.
- [ ] Nothing but the result is ever written to stdout.
- [ ] The prototype's `serve` command and `history` alias are removed.
- [ ] `vector_trading/cli/main.py` contains no command logic (each group registers its commands), and every command module only parses, calls `vector_trading.services` and renders.

## 10. Tasks

`CLI-01` to `CLI-12` on the [task board](23_TASK_BOARD.md).
