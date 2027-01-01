# 01. Conventions for Every Command

Source: [Spec 13](../../specs/13_CLI.md) §3, §6, §7; [Spec 03](../../specs/03_DATA_MODEL_AND_CONTRACTS.md) §9, §10.
Tags: **[spec]** is stated in a spec; **[proposed]** fills a gap (see [10_open_points.md](10_open_points.md)).

## 1. Invocation

```
vth <command> [subcommand] [ARGUMENTS] [FLAGS]
```

- The console script is `vth = vector_trading.cli.main:main` (`pyproject.toml`). The alias
  `pbt` runs `vector_trading.cli.main:legacy_main` until 0.3.0. <!-- legacy name until 0.3.0 -->
- Global options (section 2) are accepted **after the command name** on every command:
  `vth backtest -a sample_momentum --json`. Also accepting them before the command name is allowed
  but not required **[proposed]**.
- Short flags exist only where a table says so. Flags taking a value accept `--flag VALUE` and
  `--flag=VALUE`.
- `--help` works on every group and command; `vth --help` lists the command tree and must start in
  well under a second (no heavy imports at start-up).

## 2. Global options

| Option | Env variable | Default | Meaning |
|---|---|---|---|
| `--json` | - | off | Print exactly **one JSON document** on stdout instead of text. |
| `--ndjson` | - | off | Long commands only: print **one JSON event per line** on stdout, ending with a `result` or `error` event. |
| `--home PATH` | `VT_HOME` | the current directory | Data directory. It holds `data/`, `alphas/`, `profiles/` and the store `data/vt.sqlite`. |
| `--quiet` | - | off | No progress on stderr. |

The runner (`vector_trading/cli/runner.py`, `cmd`) adds these four options to every command. The
directories can also be set one by one with `VT_DATA_DIR`, `VT_ALPHAS_DIR`, `VT_PROFILES_DIR` and
`VT_DB_PATH` (`vector_trading/services/settings.py`); `--home` drops those four for the command.
`VT_DEBUG` set puts the traceback of an unexpected error in `error.details.traceback`.

Rules:

- Precedence: **flag > environment variable > default**. The directory variables are read in one
  place, `load_settings` in `vector_trading/services/settings.py`.
- `--json` and `--ndjson` together is a `CONFIG_ERROR` **[proposed]**. `--ndjson` on a command that is
  not listed in section 8 is a `CONFIG_ERROR` **[proposed]**.
- `VT_UNSAFE_IMPORTS=1` is equivalent to `--unsafe-imports` on the commands that load a strategy
  file ([Spec 11](../../specs/11_ALPHA_REGISTRY_AND_PLAYBOOK.md) §4).
- Relative paths resolve against the current working directory.
- The database file is opened **lazily**: a command that does not read or write runs
  (`data`, `alphas`, `profiles`, `ta`, `metrics`, `version`, `check`, `backtest --no-save`) never
  creates the store `data/vt.sqlite` **[proposed]**.

## 3. Streams

| Stream | Content |
|---|---|
| **stdout** | The result: plain text (default), one JSON document (`--json`), or JSON lines (`--ndjson`). Nothing else. No colour codes. |
| **stderr** | Progress bar (only when stderr is a terminal and not `--quiet`), notices, warnings, errors, log lines. |

Library code logs with `logging.getLogger(__name__)`; the CLI attaches handlers that write to
**stderr**. The CLI writes results through the runner (`vector_trading/cli/runner.py`), which formats text
with `vector_trading/cli/render.py`.

A script can therefore always do `vth ... --json | jq`, and an agent can read the default output as
it is.

## 4. The JSON envelope

Success (exit code 0):

```json
{"ok": true, "schema": "vt.backtest.v1", "data": {}}
```

Failure (exit code 1 to 5):

```json
{"ok": false, "schema": "vt.error.v1",
 "error": {"code": "PROFILE_INVALID",
           "message": "profile 'x' is invalid (2 problems)",
           "details": {"problems": [{"field": "lot_size", "message": "must be > 0, got 0"}]}}}
```

| Rule | Detail |
|---|---|
| Exactly one document | `--json` prints one JSON value followed by a newline. A test asserts that stdout parses as a single document and that stderr contains no JSON. |
| `ok` mirrors the exit code | `ok: true` if and only if the exit code is 0 **[proposed, see section 7]**. Two commands print a result and still exit with a code of their own: `connectors doctor` (3) and `connectors auth` (6). |
| `schema` | `vt.<name>.v1` for data, `vt.error.v1` for errors. The list is in [07_json_schemas.md](07_json_schemas.md). |
| `error.details` | Always an object (possibly empty). Content depends on the code. |
| Formatting | UTF-8, 2-space indent, keys in the order the schema tables list them, trailing newline **[proposed]**. |

### 4.1 JSON value conventions ([Spec 03](../../specs/03_DATA_MODEL_AND_CONTRACTS.md) §10)

| Item | Rule |
|---|---|
| Keys | `snake_case` |
| Datetimes | ISO 8601 UTC with `Z`: `"2026-03-02T07:45:00Z"` |
| Dates | `"2026-03-02"` |
| Fractions | Plain numbers, not percent strings: `0.153` means 15.3% |
| Drawdown | Negative fraction: `-0.12` |
| NaN and infinity | Written as `null` (never the tokens `NaN` or `Infinity`; use `allow_nan=False` after sanitizing) |
| Money | Number in the profile currency. The currency code appears once per document (field `currency`). |
| Hashes | Lower-case hex |
| Absent optional value | `null`, never a missing key, for fields listed in a schema |

## 5. Exit codes and error codes

Every library error is a subclass of `VectorTradingError` ([Spec 03](../../specs/03_DATA_MODEL_AND_CONTRACTS.md) §9).
The CLI maps the class to an exit code and an `error.code`:

| Exit | Meaning | Exception class | `error.code` | Typical `details` |
|---|---|---|---|---|
| 0 | Success | - | - | - |
| 1 | The user must change something | `ConfigError` | `CONFIG_ERROR` | `{}` |
| 1 | | `ProfileValidationError` | `PROFILE_INVALID` | `{"problems": [{"field", "message"}]}` |
| 1 | | `DataError` | `DATA_ERROR` | `{}` or a validation report |
| 1 | | `AlphaNotFoundError` | `ALPHA_NOT_FOUND` | `{"name", "close_matches": []}` |
| 1 | | `DuplicateAlphaError` | `ALPHA_DUPLICATE` | `{"name", "files": []}` |
| 1 | | `AlphaImportError` | `ALPHA_IMPORT` | `{"file", "line"}` |
| 1 | | `AlphaOutputError` | `ALPHA_OUTPUT` | `{}` |
| 1 | | `BannedMethodError` | `BANNED_METHOD` | `{"method"}` |
| 1 | | `StoreError` | `STORE_ERROR` | `{}` |
| 1 | | other `AlphaError` (for example an unknown `--set` name) | `ALPHA_ERROR` | `{}` |
| 1 | | `PaperError` | `PAPER_ERROR` | `{}` |
| 1 | | Usage error from the argument parser (unknown flag, missing value) | `CONFIG_ERROR` | `{}` **[proposed]** |
| 2 | Unexpected failure (a bug) | any other exception | `INTERNAL` | `{"traceback": "..."}` only with `VT_DEBUG` set |
| 3 | A check failed | `LookaheadBiasError` | `LOOKAHEAD` | first mismatch: `{"datetime", "symbol", "full_value", "prefix_value"}` |
| 3 | | `vth check` report not ok | `CHECK_FAILED` | the whole `vt.check.v1` data |
| 4 | Cancelled by the user | `CancelledError` | `CANCELLED` | `{}` |
| 5 | A retryable connector or venue failure: wait, reconcile, retry ([Spec 33](../../specs/33_LIVE_CONNECTORS.md) section 6, C6) | `RateLimited` | `CONNECTOR_RATE_LIMITED` | `{"retry_after"}` (seconds) |
| 5 | | `VenueUnavailable` | `VENUE_UNAVAILABLE` | `{"retry_after"}` or `{"cause"}` (the exception class name only) |
| 5 | | `UnknownOrderState` | `ORDER_UNKNOWN` | `{"client_order_id"}`; reconcile with `vth connectors orders` and `fills` before retrying |
| 6 | `connectors auth` left a step that waits for a person ([11_connectors.md](11_connectors.md) section 3) | - | - | not an error: `ok: true`, and `data.step` is the step |

Mapping rules:

- Walk the exception's method resolution order and take the **most specific** class in the table
  (`ProfileValidationError` before `ConfigError`, `AlphaNotFoundError` before `AlphaError`).
- The argument parser (Typer, on Click) exits with code 2 on a usage error by default. That would
  collide with `INTERNAL`, so usage errors are converted to `CONFIG_ERROR`, exit 1 **[proposed]**.
- Every message says what was wrong **and** what to do about it ([Spec 03](../../specs/03_DATA_MODEL_AND_CONTRACTS.md) §9).
- A connector error (a subclass of `ConnectorError`) carries its own `code` and `exit_code`; the CLI
  reports those, so the whole connector table of [Spec 33](../../specs/33_LIVE_CONNECTORS.md) section 6
  applies as written (`CONNECTOR_CONFIG`, `CONNECTOR_AUTH_REQUIRED`, `ORDER_CONSTRAINT`, ... exit 1; the
  three rows above exit 5).
- An executor error (`ExecutionError`) declares its code and exit the same way: every `EXEC_*` code is
  1, and `EXEC_UNFILLED` is 1, never 3 ([13_exec.md](13_exec.md) §5). No row was added to the table
  above.
- `error.details` keeps JSON-native values: numbers stay numbers and `problems` stays a list of
  `{"field", "message"}` objects (Spec 33 C5). Only a value JSON cannot hold becomes a string.
- Exit 5 never means "a check failed" (3) or "cancelled" (4): an agent may retry it, after
  `details.retry_after` seconds when present.

### 5.1 Error rendering

Text mode, on **stderr** ([Spec 13](../../specs/13_CLI.md) §6):

```
Error [PROFILE_INVALID]: profile 'x' is invalid (2 problems)
  - lot_size: must be > 0, got 0
  - trading_sessions[1]: '9am-5pm' is not HH:MM-HH:MM
Fix: correct the fields above, then run `vth profiles validate x.yaml`.
```

- Line 1: `Error [CODE]: message`.
- Detail lines (`  - field: message`), one for each entry of `details.problems`.
- The CLI prints no `Fix:` line (`_text_error` in `vector_trading/cli/runner.py`): the message says
  what to do. The terminal UI shows a last line `Fix: ...` under an error: `error.details.fix` when
  the command gives one, else its default for the code (`default_fix` in `apps/tui/src/backend.rs`).
  It has a default for the connector codes and `INTERNAL`; the defaults of the other codes below are
  **[proposed]**:

| Code | Default `Fix:` text |
|---|---|
| `CONFIG_ERROR` | `check the flag or file named above; see 'vth <command> --help'.` |
| `PROFILE_INVALID` | `correct the listed fields; check with 'vth profiles validate FILE'.` |
| `DATA_ERROR` | `check the data file with 'vth data validate FILE'.` |
| `ALPHA_NOT_FOUND` | `run 'vth alphas list' to see the registered names.` |
| `ALPHA_DUPLICATE` | `rename one alpha or delete the duplicate file.` |
| `ALPHA_IMPORT` | `use only the allowed imports; see 'vth alphas lint FILE'.` |
| `ALPHA_OUTPUT` | `return a Series built from df with finite values.` |
| `BANNED_METHOD` | `use the per-symbol rolling or ta.cs_* equivalent.` |
| `STORE_ERROR` | `check the --home path or choose a run id from 'vth runs list'.` |
| `ALPHA_ERROR` | `run 'vth alphas show NAME' to see the valid parameters.` |
| `PAPER_ERROR` | `see the message above and 'vth paper status'.` |
| `LOOKAHEAD` | `fix the alpha so it uses only past data; never pass --no-check to hide this.` |
| `CHECK_FAILED` | `fix the alpha or raise its declared lookback, then re-run 'vth check'.` |
| `CANCELLED` | `(no fix line; the stderr text is just 'Cancelled.')` |
| `CONNECTOR_RATE_LIMITED` | `wait details.retry_after seconds, then retry.` |
| `VENUE_UNAVAILABLE` | `retry later; run 'vth connectors doctor <connector>:<account>' if it keeps failing.` |
| `ORDER_UNKNOWN` | `reconcile with 'vth connectors orders' and 'vth connectors fills' before sending again.` |
| `CONNECTOR_NOT_FOUND` | `install a connector package or set VT_CONNECTORS=module:Class, then retry.` |
| `CONNECTOR_CONFIG` | `check the account and the fields named above; run 'vth connectors doctor <connector>:<account>'.` |
| `CONNECTOR_AUTH_REQUIRED` | `complete the auth step with 'a', or run 'vth connectors auth <connector>:<account> --fields-file -'.` |
| `CONNECTOR_AUTH_FAILED` | `check the credentials, then complete the auth step again.` |
| `CONNECTOR_CHALLENGE_EXPIRED` | `start the authentication step again with 'a'.` |
| `CONNECTOR_HALTED` | `resume the account with 'h', or 'vth connectors resume <connector>:<account>'.` |
| `ORDER_CONSTRAINT` | `adjust the order to the instrument constraints; see 'vth connectors instruments'.` |
| `ORDER_DUPLICATE` | `send the order with a new client_order_id.` |
| `ORDER_REJECTED` | `read the venue's message, then check the account with 'd'.` |
| `INTERNAL` | `this is a bug; re-run with VT_DEBUG=1 and report the traceback.` |

JSON mode: the error envelope is printed on **stdout** and nothing is written to stderr except
notices and log lines.

## 6. Prompts

A command never prompts unless stdin is a terminal and `--yes` was not given. The only prompting
command is `runs delete`. Without a terminal and without `--yes` it fails with `CONFIG_ERROR`
("pass --yes to delete without a prompt") **[proposed]**, so a script can never hang or delete by
accident.

## 7. Report commands: `check`, `validate`, `lint` **[proposed]**

Some commands produce a *report* about something that can fail (`vth check`, `vth data validate`,
`vth profiles validate`, `vth alphas lint`). The specs give each report its own schema
(`vt.check.v1`, `vt.data.validate.v1`, `vt.profiles.validate.v1`) **and** an error code
(`CHECK_FAILED`, `DATA_ERROR`, `PROFILE_INVALID`). This document combines them as follows so that
`ok` always mirrors the exit code:

| Report result | Exit | stdout, `--json` | stdout, text | stderr |
|---|---|---|---|---|
| Passes (warnings allowed) | 0 | `ok: true`, schema `vt.<x>.v1`, `valid: true` / `ok: true` | the report | notices |
| Fails | 1 (`3` for check) | `ok: false`, `vt.error.v1`, `error.details` = the **whole report** (the same fields as the data document, with `valid`/`ok` set to false) | the report (so a reader sees the table) | `Error [CODE]: ...` |
| Cannot be produced (file missing, unreadable) | 1 | error envelope with the usual details | nothing | `Error [CODE]: ...` |

So an agent reads `error.details` of `PROFILE_INVALID`, `DATA_ERROR` or `CHECK_FAILED` exactly as it
would read `data` of a passing run.

## 8. NDJSON events

`--ndjson` is supported by the long commands: `backtest`, `check`, `optimize`, `data download`,
`data refresh` (and `paper start`, [06](06_misc_and_later.md), and `exec run` by an execution profile, [13](13_exec.md)). It exists so a UI can show progress.

### 8.1 Event types

| `event` | When | Fields |
|---|---|---|
| `start` | First line | `command` (`backtest`, `check`, `optimize`, `data download`, `data refresh`), `total` (number of units or `null`) |
| `progress` | Repeatedly | `done`, `total`, `percent`; optional `stage`, `label`, `message`, `best` |
| `notice` | A thing the user should know (same text as the stderr notice) | `message` |
| `exec` | A change of `exec run` by an execution profile ([13_exec.md](13_exec.md) §12.7) | `change`, `at`, `parent_id`, `attempt` and the fields of that change |
| `result` | Success, last line | `ok: true`, `schema`, `data` (the same payload `--json` prints) |
| `cancelled` | After a cancel | `message` |
| `error` | Failure, last line | `ok: false`, `schema: "vt.error.v1"`, `error` (the same payload `--json` prints) |

### 8.2 Rules

1. Every line is one complete JSON object ending in `\n`; flush after every line.
2. Stdout always ends with **exactly one** terminal event: `result`, or `error`. A cancelled run ends
   with a `cancelled` event followed by the `error` event (`code: CANCELLED`).
3. `percent` is a number from 0 to 100 with one decimal, **never decreases**, and is `100.0` only
   in the `result` event (the `result` event does not need to repeat it).
4. `progress` events are throttled to at most 10 per second but at least one per unit of work such as a
   received page (data downloads) or a finished combination (optimize).
5. The `start` event is the first line whenever the command got far enough to run. If the arguments
   are invalid, the only line is the `error` event.
6. No event may contain colour codes. Nothing but events may appear on stdout.

### 8.3 Examples

Optimize:

```json
{"event": "start",    "command": "optimize", "total": 60}
{"event": "progress", "done": 12, "total": 60, "percent": 20.0, "best": {"params": {"fast_span": 8}, "sharpe_ratio": 1.1}}
{"event": "notice",   "message": "reused run 3fa2c81e0b7d4a66"}
{"event": "result",   "ok": true, "schema": "vt.optimize.v1", "data": {}}
```

Data download, cancelled after its first request:

```json
{"event": "start",     "command": "data download"}
{"event": "progress",  "stage": "download", "label": "BTCUSDT 2025-01-01", "symbol": "BTCUSDT", "chunks_done": 1, "chunks_total": 4, "rows": 1000, "percent": 23.8}
{"event": "cancelled", "message": "the operation was cancelled by the user. Run the command again to restart it."}
{"event": "error",     "ok": false, "schema": "vt.error.v1", "error": {"code": "CANCELLED", "message": "the operation was cancelled by the user. Run the command again to restart it.", "details": {}}}
```

`best` in an optimize `progress` event holds the best eligible combination so far:
`{"params": {...}, "<objective key>": value}` where the second key is the name of the objective.

### 8.4 What `done` and `total` count

| Command | `stage` values | `done` / `total` |
|---|---|---|
| `optimize` | (none) | combinations finished / combinations |
| `backtest` **[proposed]** | `check`, `signal`, `ledger` | pre-check evaluations / 1 + samples; then bar times processed / bar times |
| `check` **[proposed]** | `prefix`, `lookback` | alpha evaluations done / planned (upper bound) |
| `data download`, `data refresh` | `download` | they send `chunks_done` / `chunks_total` instead: requests finished / requests, with `rows`, the bars received so far |

## 9. Progress bar and cancellation in a terminal

- A bar is drawn on **stderr**: `[##########----------]  50.0%  BTCUSDT`. Not in a pipe, not with
  `--quiet`, not with `--json` unless stderr itself is a terminal (stdout is unaffected either way).
  The runner draws it (`Env.progress` in `vector_trading/cli/runner.py`).
- `Ctrl-C` and `SIGTERM` set the command's `CancelToken` (the handlers of `main` in
  `vector_trading/cli/main.py`). The command stops at the
  next safe point (**within 2 seconds**), deletes its temporary files, leaves existing outputs
  untouched, prints `Cancelled.` on stderr and exits with code **4**. A second `Ctrl-C` exits at once.
- The web UI's cancel button sends `SIGTERM`, so it takes the same path.
- Only the CLI installs signal handlers. Library functions accept optional `progress` and `cancel`
  arguments ([Spec 03](../../specs/03_DATA_MODEL_AND_CONTRACTS.md) §5.1).

## 10. Markdown output rules (the original design)

The CLI prints plain text, not Markdown ([Spec 28](../../specs/28_CLI_CORE_AND_CLIENTS.md) §2, which
supersedes the Markdown default). `vector_trading/cli/render.py` formats it as aligned tables and
`key  value` blocks with pure functions. This section is the Markdown design of Spec 13 §6, kept
for reference; the number formats of 10.2 are the design, not a description of `render.py`.

### 10.1 Structure

| Element | Rule |
|---|---|
| Heading | One `##` heading per command result: `## Backtest: sample_momentum`. Sub-sections use `###`. |
| Many rows | GitHub-style table. All rows have the **same number of cells**. A `\|` inside a cell is written `\\|`. Numeric columns are right-aligned (`---:`). |
| One record | A two-column table `\| Field \| Value \|`. |
| Free text | Fenced code block with the language `text` (the assumptions block, the symbol list, a YAML starter). |
| Warnings | A block `> **Warning:** text`, placed after the table it refers to. |
| Forbidden | HTML, colour codes, box-drawing characters, emoji. |
| End of output | Exactly one trailing newline. |
| Paging | A footer line: `Page 1 of 3 (57 items). Next page: vth runs list --page 2` (the command repeats the user's flags). |

### 10.2 Number and value formats

In the design, one place formats numbers (the only place besides the reconciler where rounding
happens; [Spec 19](../../specs/19_CODING_RULES.md) §5). The values below are **[spec]** where the rule
is "two decimals, a sign for returns, thousands separators, ISO 8601 UTC", and **[proposed]** for the
exact patterns.

| Kind | Pattern | Example |
|---|---|---|
| Signed percentage (returns, drawdown, VaR) | fraction x 100, `+.2f` and `%` | `+4.12%`, `-9.34%` |
| Unsigned percentage (volatility, win rate, exposure, fee rate) | `.2f` and `%` | `18.53%` |
| Ratio | `.2f` | `0.52` |
| Money | `,.2f` | `10,412.35` |
| Quantity | up to 8 decimals, trailing zeros trimmed | `0.07773` |
| Integer | plain digits | `4320` |
| Datetime | ISO 8601 UTC with `Z` | `2025-06-30T00:00:00Z` |
| Date | ISO 8601 | `2025-06-30` |
| Boolean | `true` / `false` | `true` |
| Null / not computable | `-` | `-` |
| Parameters | `name=value` joined by `, ` in signature order | `lookback=20, ema_span=50` |
| Duration | seconds with 3 decimals and `s` | `0.084s` |

The metric keys and their format:

| Format | Metric keys |
|---|---|
| Signed percentage | `total_return`, `cagr`, `max_drawdown`, `var_95` |
| Unsigned percentage | `annual_volatility`, `win_rate`, `avg_gross_exposure`, `avg_net_exposure`, `fee_rate` |
| Ratio | `sharpe_ratio`, `sortino_ratio`, `calmar_ratio`, `profit_factor`, `avg_win_loss_ratio`, `turnover` |
| Integer | `trades`, `round_trips`, `max_drawdown_days` |
| Money | `fees_paid` |

The JSON never contains these formatted strings: JSON numbers are raw (`0.0412`), Markdown numbers
are formatted (`+4.12%`).

### 10.3 Warnings

A `> **Warning:**` block is printed after the table it refers to. Known warnings:

| Where | Condition | Text (starts with) |
|---|---|---|
| `optimize` | `overfit.warning` is set | the library text: `Ranking does not hold out of sample; treat the best parameters as untrustworthy.` |
| `optimize --no-split` | always | `In-sample only: no held-out period; these numbers will usually look better than live results.` |
| `backtest` | `diagnostics.rule_counts.MODE_CLIP > 0` | `The alpha asked for positions the position mode or profile forbids (MODE_CLIP fired on N bars).` |
| `backtest` | fewer than 20 daily returns | `Too short: fewer than 20 daily returns; ratio metrics are not computed.` |
| `backtest` **[proposed]** | `metrics.trades < 10` | `The result rests on N trades.` |
| `check` | `lookback_status = UNBOUNDED` | `Unbounded lookback: paper and live modes refuse to start unless the alpha declares lookback=.` |
| any | the library returned `unsafe_imports = true` | `The strategy import check was disabled; the run is flagged unsafe_imports.` |

### 10.4 The assumptions block (every `backtest`)

Every backtest summary ends with the assumptions block, then the run id
([Spec 10](../../specs/10_BACKTEST_ENGINE.md) §6.1). In JSON it is `data.assumptions`, a list of lines.

```text
Assumptions: profile binance_spot, fills at next open, slippage 5.0 bps, fee 10.0 bps,
long-only, leverage 1.0, min order value 5.0 USDT (per-symbol values from the instruments table).
No taxes, funding, borrow cost, margin calls or price limits are modelled. Shorts (if enabled) are free to hold.
Look-ahead pre-check: PASS on 5 bars.
```

## 11. Common input rules

| Input | Rule |
|---|---|
| Run id | 16 hex characters; any unique prefix of at least 4 characters is accepted. Unknown or ambiguous prefix: `STORE_ERROR`. |
| Alpha name | `^[a-z][a-z0-9_]*$` |
| Profile id | lowercase snake case, e.g. `binance_spot`; lookup is case-insensitive. A value that exists as a file, or ends in `.yaml`/`.yml`, or contains a path separator is treated as a path **[proposed]**. |
| Dataset name | `^[a-z0-9_]{1,64}$` for datasets created by the tool; a path, `..` or a separator in a name is a `DataError`. |
| `--set KEY=VALUE` | Split at the first `=`; the value is converted with the type the alpha declares (`"12"` to `12`, `"0.5"` to `0.5`, `"true"` to `true`); a failed conversion is `ConfigError`; an unknown key is `AlphaError` listing the valid names. |
| Dates (`--start`, `--end`, `--since`, `--from`, `--to`) | ISO 8601: `2025-03-01` or `2025-03-01T12:00:00Z`. Naive datetimes are UTC. |
| Booleans in YAML/JSON | `true` / `false` |

**The period of a dataset read** (`--from` and `--to` of `backtest`, `compare`, `check`, `optimize`,
`data bars`, `data query`, `data stats`, `data anomalies` and `data merge`) is the same on every
computer, whatever its time zone:

| Written as | A start means | An end means |
|---|---|---|
| a date, `2024-03-31` | from `2024-03-31T00:00:00Z` | up to and including `2024-04-01T00:00:00Z`: the whole UTC day |
| a time without an offset, `2024-03-31T00:00:00` | that time in UTC | that time in UTC, included |
| a time with `Z` or an offset, `2024-03-31T00:00:00+07:00` | that instant | that instant, included |
| anything else, `1711843200` | `CONFIG_ERROR` | `CONFIG_ERROR` |

A bar is stamped at its end, so the daily bar of 31 March on a market that never closes is stamped
`2024-04-01T00:00:00Z`, and `--to 2024-03-31` keeps it. Between a date and a time stands `T` or a space.
