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
The alias prints one notice line on stderr, only when stderr is a terminal and the command has
no `--json` or `--ndjson` ([Spec 36](36_PRODUCT_NAMES.md) section 3). `pyproject.toml` installs
both console scripts ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 4): `vth` runs `main`
and `pbt` runs `legacy_main`. <!-- legacy name until 0.3.0 -->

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
│   ├── lint <file>     Import check without importing
│   ├── evals           Evaluations of the alpha files chat turns changed
│   └── auto-eval       The switch of those evaluations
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

`runner.cmd` gives every command these four options:

| Option | Env variable | Default | Meaning |
|---|---|---|---|
| `--json` | - | off | Print exactly one JSON document on stdout instead of text. |
| `--ndjson` | - | off | For long commands: print one JSON event per line on stdout, ending with a `result` or `error` event. |
| `--home PATH` | `VT_HOME` | the current directory | Data directory. With `--home`, the four variables below are ignored. |
| `--quiet` | - | off | Suppress progress output on stderr |

`vector_trading/services/settings.py` reads the other paths from the environment. Each one
defaults to a place under the home:

| Env variable | Default | Meaning |
|---|---|---|
| `VT_DATA_DIR` | `<home>/data` | Datasets |
| `VT_ALPHAS_DIR` | `<home>/alphas` | Where alphas are discovered |
| `VT_PROFILES_DIR` | `<home>/profiles` | Where user profiles are found |
| `VT_DB_PATH` | `<home>/data/vt.sqlite` | Snapshot store |

The CLI writes no colour codes, on stdout or on stderr.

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
| 1 | The user must change something | `ConfigError` -> `CONFIG_ERROR`; `ProfileValidationError` -> `PROFILE_INVALID`; `DataError` -> `DATA_ERROR`; `AlphaNotFoundError` -> `ALPHA_NOT_FOUND`; `DuplicateAlphaError` -> `ALPHA_DUPLICATE`; `AlphaImportError` -> `ALPHA_IMPORT`; `AlphaOutputError` -> `ALPHA_OUTPUT`; `BannedMethodError` -> `BANNED_METHOD`; `StoreError` -> `STORE_ERROR`; `SqlError` (of `data sql`, [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 13.4) -> `SQL_ERROR` |
| 2 | Unexpected failure (bug) | any other exception -> `INTERNAL`; `details.type` names the exception class, and `details.traceback` holds the traceback when `VT_DEBUG` is set |
| 3 | A check failed | `LookaheadBiasError` -> `LOOKAHEAD`; a `vth check` that is not ok exits 3 with its report (`data.ok` is false) and no error code: `CHECK_FAILED` is not emitted |
| 4 | Cancelled by the user | `CancelledError` -> `CANCELLED` (Ctrl-C, SIGTERM, or a cancel from the web UI) |
| 6 | A person must enter a code | no error code: `connectors auth` left a step waiting and prints its document (`data.step`); [Spec 33](33_LIVE_CONNECTORS.md) section 5.1. Exit 5, a retryable connector failure, is in Spec 33 section 6 |

### 3.5 NDJSON events

Used by the commands registered with `stream=True` (among them `backtest`, `compare`, `check`,
`optimize`, `strategies fit`, `data download` and `data refresh`) so a UI can show progress.
`Env.progress(stage, percent, label, **info)` in `runner.py` writes the `progress` event: the
`info` keys, then `stage`, `label` and `percent`.

```json
{"event": "start",    "command": "optimize"}
{"event": "progress", "stage": "search", "label": "12/60", "percent": 20.0}
{"event": "notice",   "message": "reused run 3fa2c81e0b7d4a66 (identical inputs; --rerun runs it again)"}
{"event": "result",   "ok": true, "schema": "vt.optimize.v1", "data": { }}
```

Data downloads report `(percent, label, info)` ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md),
section 5.1). The CLI sends them with the stage `download`, and `info` adds `chunks_done`,
`chunks_total`, `rows` and `symbol`:

```json
{"event": "start",     "command": "data download"}
{"event": "progress",  "chunks_done": 2, "chunks_total": 8, "rows": 2400, "symbol": "BTCUSDT", "stage": "download", "label": "BTCUSDT 2024-03-01", "percent": 23.8}
{"event": "cancelled", "message": "cancelled"}
{"event": "error",     "ok": false, "schema": "vt.error.v1", "error": {"code": "CANCELLED", "message": "cancelled", "details": {}}}
```

`percent` is between 0 and 100 with one decimal and never decreases. A `progress` event holds
at most `99.9`; only the `result` event means done. The last line is always a `result` or an `error` event with the same payload as
`--json` would print (a cancelled run ends with a `cancelled` event followed by the `error` event).

### 3.6 Progress and cancellation in the terminal

- In a terminal, a progress bar is drawn on **stderr**: `[##########----------]  50.0%  BTCUSDT`.
  Not in a pipe, and not with `--quiet`.
- `Ctrl-C` and `SIGTERM` set the command's `CancelToken` (the handlers of `main.py` call
  `runner.cancel_current()`; creating the file named by `VT_CANCEL_FILE` does the same on every
  system). The command stops at
  the next safe point (within 2 seconds), deletes its temporary files, leaves existing outputs
  untouched and exits with code 4. In text mode it prints the `CANCELLED` error on stderr:
  `Error [CANCELLED]: the operation was cancelled by the user. Run the command again to restart
  it.` With `--json` it prints a `vt.error.v1` envelope with code `CANCELLED` on stdout. A
  second `Ctrl-C` exits at once.
- The web UI's cancel button sends `SIGTERM` ([Spec 16](16_WEB_UI.md), section 6), so it follows the
  same path.

## 4. Command reference

### 4.1 Shared run flags (`backtest`, `check`, `optimize`)

| Flag | Short | Default | Meaning |
|---|---|---|---|
| `--alpha NAME` | `-a` | - | Registered alpha name |
| `--source PATH` | `-s` | - | An alpha file, or `-` for standard input, run without saving it |
| `--dataset ID` | `-d` | the alpha's data recipe | Dataset id |
| `--profile ID` | `-p` | `binance_spot` | Market profile id (not on `check`) |
| `--param KEY=VALUE` | `-P` | repeatable | Alpha parameter |
| `--from DATE`, `--to DATE` | | whole dataset | First and last bar, `YYYY-MM-DD` or ISO |
| `--symbols A,B` | | all | Comma-separated symbols |
| `--interval STR` | | inferred | Bar interval of the data, such as `1d` or `60m` |
| `--instruments PATH` | | - | Instruments table, CSV or Parquet (not on `check`) |
| `--unsafe-imports` | | off | Turn the strategy import check off (only on a command a person types) |

The options are defined once in `vector_trading/cli/commands/common.py`.

### 4.2 `vth backtest`

Additional flags. `vth backtest --help` is the full list; the code is
`vector_trading/cli/commands/backtests.py` and `common.py`.

| Flag | Default | Meaning |
|---|---|---|
| `--initial-cash FLOAT` | `10000` | Initial cash |
| `--fill-at NEXT_OPEN|NEXT_CLOSE` | `NEXT_OPEN` | |
| `--slippage-bps FLOAT` | `5` | |
| `--config JSON|@FILE|-` | - | Backtest config |
| `--risk JSON|@FILE|YAML` | - | `RiskConfig` |
| `--sectors JSON|@FILE` | - | Symbol to sector map |
| `--position-mode`, `--max-gross-leverage`, `--max-asset-weight`, `--max-sector-weight` | - | Override single weight-pipeline fields |
| `--stop-loss`, `--take-profit`, `--trailing-stop`, `--atr-stop`, `--max-holding-bars`, `--stop-cooldown-bars`, `--stop-execution` | - | Override single stop fields (`0.05` is 5%) |
| `--max-drawdown`, `--daily-loss` | - | Override the breakers |
| `--no-check` | off | Skip the look-ahead pre-check |
| `--no-save` | off | Do not store the run |
| `--rerun` | off | Do not reuse an identical stored run; run it again (also on `optimize`) |
| `--combine NAME=W,...` | - | Blend registered alphas, each scaled to gross 1 ([Spec 10](10_BACKTEST_ENGINE.md) section 7), for example `a=0.4,b=0.6` |
| `--strategy NAME@V` | - | Run a saved strategy version on its own data and settings; takes `--from`, `--to` and `--initial-cash` ([Spec 40](40_STRATEGIES.md)) |
| `--book FILE` | - | Run a book of one or two legs from a YAML file (`-` is standard input); the file holds the profiles, datasets, alphas and settings ([Spec 10](10_BACKTEST_ENGINE.md) section 13) |
| `--book-json JSON|@FILE|-` | - | The book as JSON |
| `--validate` | off | With a book: check it, compute nothing and list its problems |

Flags of the M1 design that do not exist:

- `--cash`: named `--initial-cash`.
- `--stop-loss-pct`, `--take-profit-pct`, `--trailing-stop-pct`, `--max-dd-pct`: named
  `--stop-loss`, `--take-profit`, `--trailing-stop` and `--max-drawdown`.
- `--max-volume-pct`: use `--config '{"max_volume_pct": ...}'`.
- `--compare`: use `vth compare`.
- `--benchmark`: not built on `backtest`; `vth compare --benchmark` has it.
- `--out`: use `vth runs export`.
- `--curve-points`: use `vth runs series`.
- `--note`: not on `backtest`; `vth strategies save --note` has it.

Examples, after `vth data sample` has written the dataset `sample_panel`:

```bash
vth backtest -a sample_momentum -d sample_panel
vth backtest -a sample_momentum -d sample_panel -P lookback=25 --initial-cash 2000000000 --risk '{"max_gross_leverage": 1.0}'
vth backtest -s alphas/sample_momentum.py -a sample_momentum -d sample_panel -p binance_spot --json
```

### 4.3 `vth check`

See [Spec 06](06_CAUSALITY_AND_PARITY.md), section 8.

### 4.4 `vth optimize`

Shared run flags, `--risk`, `--sectors`, `--rerun` and these `backtest` overrides:
`--position-mode`, `--max-gross-leverage`, `--max-asset-weight`, `--stop-loss`, `--take-profit`,
`--trailing-stop`, `--stop-execution` and `--max-drawdown`. Cash, fills and slippage come from
`--config`. Plus:

| Flag | Short | Default | Meaning |
|---|---|---|---|
| `--grid SPEC` | `-g` | repeatable | [Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md), section 2.1 |
| `--constraint EXPR` | | - | Boolean expression |
| `--config FILE|JSON|@FILE|-` | | - | Experiment file (`.yaml` or `.yml`; flags override it), or the backtest config as JSON |
| `--experiment -` | | - | Experiment YAML as text on standard input; the keys of an experiment file except `source` and `instruments` ([Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md), section 2.4) |
| `--objective KEY` | | `sharpe_ratio` | Any metric key |
| `--min-trades N` | | `10` | Eligibility threshold |
| `--test-frac F` / `--test-start DATE` / `--no-split` | | `0.3` | Split |
| `--max-combos N` | | `5000` | Safety limit |
| `--jobs N` | `-j` | `1` | Worker threads |
| `--top N` | | `10` | Rows shown in the table and included in JSON |
| `--top-k-artifacts N` | | `5` | Steps whose curves are stored |

### 4.5 `vth runs`

| Command | Flags |
|---|---|
| `runs list` | `--alpha NAME`, `--dataset ID`, `--profile ID`, `--kind`, `--state` (each an exact match), `--query TEXT` (text in the id, alpha, dataset or profile), `--since`, `--until`, `--sort` (default `created`), `--asc`, `--page N`, `--page-size N` (default 20) |
| `runs show ID` | `--order-by COLUMN` (default `rank`), `--desc`, `--min-trades N`, `--eligible-only`, `--page`, `--page-size` (default 25), `--with-curve` (include the best step's equity curve) |
| `runs export ID` | `--what equity|trades|positions|result`, `--step RANK` (default 1), `--variant main|train|test|raw|managed|benchmark`, `--format parquet|csv|json` (default: from the `-o` suffix, else csv), `--out`/`-o FILE` (default stdout) |
| `runs delete ID` | `--yes` to skip the confirmation prompt |

### 4.6 `vth alphas`, `vth profiles`, `vth data`

See [Spec 11](11_ALPHA_REGISTRY_AND_PLAYBOOK.md) section 6, [Spec 07](07_MARKET_PROFILES.md)
section 7, and [Spec 14](14_DATA_LOADING_AND_INGESTION.md) sections 6 and 8. `vth signal` and
`vth paper` are in [Spec 15](15_PAPER_TRADING.md), section 9.

The evaluation of the alpha files a chat turn changed has four `alphas` commands; the rules are
in [Spec 29](29_CHAT_HARNESSES.md) section 9:

| Command | Schema | Gateway | Does |
|---|---|---|---|
| `vth alphas evals [--session ID] [--limit N]` | `vt.alphas.evals.v1` | yes, not the phone | The records, newest first; `--limit` 1 to 200, 50 by default |
| `vth alphas auto-eval [on\|off]` | `vt.alphas.auto_eval.v1` | yes, not the phone | Shows the switch, or sets it; `on` only from a person (Spec 29 section 9.1) |
| `vth alphas eval-run TURN_ID` | `vt.alphas.eval_run.v1` | no | The supervisor of one turn; started by `chat send` |
| `vth alphas eval-step` | `vt.alphas.eval_step.v1` | no | One limited step, started by the supervisor |

## 5. JSON schemas

The schema files are in `vector_trading/cli/schemas/`, one file per schema id, named
`<schema id>.json` (`vt.backtest.v1.json`), in JSON Schema draft 2020-12. There is a file for
each schema id in the table below and one for `vt.error.v1`. Each file describes the whole
envelope (`ok`, `schema`, `data` and the optional `warnings` list). It lists as `required` the
fields the command prints today and sets `additionalProperties: true`, so that a field can be
added within `v1`. The files give the types and which fields may be `null`; this table is a
summary of them.

`tests/cli/test_json_contract.py` runs each command of the table on a temporary home with the
sample panel and validates its output against its file. It also runs every registered command
with `--json` (section 8). The other schema ids, such as those of `bots`, `chat`, `connectors`
and `runs series`, have no file yet.

| Schema | Command | Required `data` fields |
|---|---|---|
| `vt.backtest.v1` | `backtest` | `run_id`, `alpha`, `alpha_name`, `dataset`, `data_fingerprint`, `engine_version`, `profile`, `params`, `currency`, `period {start, end, bars}`, `metrics {}` (the 19 keys of `metrics list`), `trades_count`, `diagnostics {bars, check_bars, checked, fill_at, interval, rejection_counts, rule_counts, symbols, too_short}`, `assumptions [str]`, `duration_ms`, `saved`, `events [{datetime, type, ...}]`, `equity_curve [[datetime, equity, drawdown]]`; `reused: true` when an identical stored run was reused |
| `vt.compare.v1` | `compare` | `run_id`, `params_hash`, `alpha`, `dataset`, `profile`, `benchmark`, `variants {raw, managed, benchmark}`, each `{metrics, diagnostics, events}`; `benchmark` is absent with `--benchmark none` |
| `vt.check.v1` | `check` | `ok`, `alpha`, `params`, `data_fingerprint`, `prefix_status`, `prefix_bars_tested`, `prefix_mismatches`, `lookback_status`, `lookback_measured`, `lookback_declared`, `worst_difference`, `alpha_eval_seconds`, `rows_checked`, `message`, `causal` |
| `vt.optimize.v1` | `optimize` | `run_id`, `summary {combinations, in_sample_only, rank_correlation, best_train, best_test, test_percentile_of_best, warning, objective, split_time}`, `best_params`, `duration_ms`, `steps [{index, params, train, train_metrics, test, test_metrics, eligible, rank}]`; `reused: true` as for `backtest` |
| `vt.runs.list.v1` | `runs list` | `total`, `page`, `page_size`, `items [{id, kind, alpha, source_hash, dataset, profile, state, created, duration_ms, error, dataset_fingerprint, config_hash, engine_version, request, metrics, diagnostics, events}]` |
| `vt.runs.show.v1` | `runs show` | `run` (one item of `runs list`) |
| `vt.alphas.list.v1` | `alphas list` | `items [{name, description, file, source_hash, params, error}]`; an alpha that loaded also has `data`, `lookback` and `tags` |
| `vt.alphas.evals.v1` | `alphas evals` | `enabled`, `evals [{id, turn_id, session_id, message_id, bot_id, schedule_id, origin, file, alpha, change, before_hash, after_hash, state, reason, benchmark {run_id, dataset, profile}, check, before, after, created_at, started_at, finished_at}]` ([Spec 29](29_CHAT_HARNESSES.md) section 9) |
| `vt.alphas.auto_eval.v1` | `alphas auto-eval` | `enabled` |
| `vt.alphas.show.v1` | `alphas show` | `name`, `description`, `file`, `source_hash`, `params [{name, type, default, choices}]`, `path`, `etag` |
| `vt.profiles.list.v1` | `profiles list` | `items [{id, builtin, file, profile, valid, problems}]` |
| `vt.profiles.show.v1` | `profiles show` | The profile: `market_id`, `description`, `currency`, `timezone`, `trading_sessions`, `weekmask`, `holidays`, `trading_days_per_year`, `allow_short`, `max_leverage`, `lot_size`, `min_qty`, `min_notional`, `tick_size`, `taker_fee_bps`, `maker_fee_bps` |
| `vt.profiles.validate.v1` | `profiles validate` | `valid`, `problems`, `profile`; an invalid file is a `vt.error.v1` |
| `vt.data.inspect.v1` | `data inspect` | `path`, `rows`, `columns [{name, dtype, nulls}]`, `symbols`, `start`, `end` |
| `vt.data.validate.v1` | `data validate` | `valid` (no error), `problems [{rule, severity, symbol, datetime, message}]` (the first 100, errors first), `problem_count`, `error_count`, `warning_count`; an invalid panel has `valid: false` and exit code 1, a target that cannot be read is a `vt.error.v1` |
| `vt.data.list.v1` | `data list` | `items [{id, file, size_bytes, modified, fingerprint, rows, valid, problems, symbols [str], interval, start, end, source, market, refreshable, live}]` |
| `vt.data.show.v1` | `data show` | One item of `data list` plus `columns [{name, dtype}]` and `recipe` |
| `vt.data.preview.v1` | `data preview` | `columns [str]`, `rows [[...]]`, `total` |
| `vt.signal.v1` | `signal` | `datetime`, `alpha`, `profile`, `targets [{symbol, price, raw_weight, target_weight, rule}]`, `intents [{symbol, client_id, delta_qty, reason}]`, `rejections [{datetime, symbol, wanted_qty, allowed_qty, code}]` |
| `vt.paper.status.v1` | `paper status` | `session {id, started_at, alpha, params, profile, feed, interval, config, risk, max_order_value, max_orders_per_bar}`, `control_state`, `flatten_on_stop`, `stop_file`, `last_bar`, `equity`, `cash`, `drawdown`, `positions [{symbol, qty, avg_price, market_value}]`, `counts {bars, fills, decisions}`, `events` |
| `vt.exec.run.v1` | `exec run` | `schema`, `parent_id`, `attempt`, `state`, `algo`, `profile`, `connector`, `account`, `symbol`, `side`, `qty`, `window {start, end, interval}`, `filled_qty`, `unfilled_qty`, `reference_price`, `halted`, `dry_run`, `slices [..]`, `totals {..}`, `errors [{code, message, details, exit_code, slice?}]`, `journal {path, plan_hash}` ([Spec 35](35_EXECUTION_MODEL.md) section 11) |
| `vt.live.drift.v1` | `live drift` | `account`, `since`, `threshold_bps`, `audit_found`, `paper_found`, `alert {state, threshold_bps, symbols}`, `summary {orders, sent, arrival_slippage_bps {measured, mean_bps, weighted_bps, worst_bps}, latency {median_ms, p95_ms, max_ms}}`, `outcomes {submits, dry_run, sent, not_sent, duplicate, statuses, errors}`, `fills {state, reason, implementation_shortfall_bps, fill_rate, fee_delta, tracking_error_bps}` (always unknown), `symbols [..]`, `orders [..]`, `notes`, `at` ([Spec 33](33_LIVE_CONNECTORS.md) section 10.2) |
| `vt.ta.list.v1` | `ta list` | `items [{name, kind, memory, tier, outputs, forward, inputs, summary, doc, params [{name, type, required, default}]}]` |
| `vt.metrics.list.v1` | `metrics list` | `items [{key, description}]` |
| `vt.version.v1` | `version` | `version`, `engine`, `python` |
| `vt.alerts.list.v1` | `alerts list` | `unread`, `total`, `worst`, `newest`, `next`, `items [{id, kind, severity, subject, message, time, read, read_at, count, ref, link, details {}}]` ([Spec 30](30_MOBILE_REMOTE.md) section 14.7) |
| `vt.alerts.read.v1` | `alerts read` | `marked`, `unread`, `worst`, `newest` ([Spec 30](30_MOBILE_REMOTE.md) section 14.7) |
| `vt.activity.list.v1` | `activity list` | `unread`, `total`, `items [{type, id, kind, agent_id, session, title, details {}, at, read, count}]`, an item of type `alert` also with `severity`, `message` and `link` ([Spec 30](30_MOBILE_REMOTE.md) section 14.14) |
| `vt.activity.read.v1` | `activity read` | `marked`, `unread` ([Spec 30](30_MOBILE_REMOTE.md) section 14.14) |
| `vt.usage.summary.v1` | `usage summary` | `by`, `since`, `until`, `rows [{key, turns, input_tokens, output_tokens, cache_tokens, cost_usd, cost_known}]`, `unknown_turns` ([Spec 41](41_EXTENSION_INTERFACES.md) section 8.6) |

`vt.error.v1` is `{"ok": false, "schema": "vt.error.v1", "error": {code, message, details}}`
(section 3.3).

Where today's output differs from the M1 design of this table:

- `vt.backtest.v1` and `vt.optimize.v1` have `reused` only when they reused a stored run, not
  `false` otherwise. `vt.backtest.v1` has `equity_curve`, at most 500 `[datetime, equity,
  drawdown]` points with the first and last kept; `vth runs series ID --what equity` gives the
  whole curve. A stop event has `symbol`, `reason`, `price` and `level`.
- `vt.optimize.v1` holds the overfitting summary in `summary`. Beside it are `alpha`,
  `objective`, `in_sample_only`, `label` and `failed` (the combinations that raised); it has no
  top-level `profile`, `split`, `combinations` or `eligible`.
- An item of `vt.runs.list.v1` is the stored run: `created` instead of `created_at`, `kind` is
  `backtest` (also a book run), `optimization`, `compare`, `strategy_fit` or `strategy_holdout`
  ([Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md) section 5.2), and an optimization keeps its summary
  in `metrics`.
- `vt.alphas.list.v1` has no top-level `errors`: a file that fails to load is an item whose
  `error` is set.
- An item of `vt.data.list.v1` has `id`, `file` and `modified` instead of `name`, `path` and
  `updated_at`.
- `vt.data.inspect.v1` has no `symbol_list`, `interval` or `fingerprint`.
- An item of `vt.profiles.list.v1` is `{id, builtin, file, profile, valid, problems}`.
- `vt.version.v1` has `engine` instead of `polars`.
- `vt.data.fetch.v1` is not printed: there is no `data fetch`; `data download` prints
  `vt.data.download.v1`.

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
- `tests/cli/test_json_contract.py` runs every registered command with `--json`, offline, from a
  table of arguments, on a temporary home with the sample panel. It asserts that stdout is exactly
  one JSON document, an envelope whose `schema` is the command's (or `vt.error.v1`), and that no
  stderr line parses as JSON. It fails when a registered command has no row. The test refuses
  sockets and child processes, so a command that needs the network, a server or another program
  ends with an error envelope. It also validates the commands of section 5 against their schema
  files.
- When uvicorn cannot start the server, such as on a port already in use, `vth ui --json` and
  `vth serve --json` print a `CONFIG_ERROR` envelope and exit 1; a `--port` outside 1 to 65535 is
  refused the same way before any server starts.

## 9. Acceptance checklist

- [ ] The command tree in section 2 (M1 to M3 parts) exists; `vth --help` lists it.
- [ ] `vth version` runs in under 0.3 s (no heavy imports at start-up).
- [ ] Every command in the tree supports `--json` and its output validates against its schema file.
  Today every registered command takes `--json`, the commands of section 5 validate against their
  files, and the other schema ids have no file.
- [ ] Exit codes follow section 3.4 for every error class.
- [ ] `--ndjson` on `optimize` emits `start`, at least one `progress`, and a final `result`.
- [ ] Nothing but the result is ever written to stdout.
- [ ] The prototype's `serve` command and `history` alias are removed.
- [ ] `vector_trading/cli/main.py` contains no command logic (each group registers its commands), and every command module only parses, calls `vector_trading.services` and renders.

## 10. Tasks

`CLI-01` to `CLI-12` on the [task board](23_TASK_BOARD.md).
