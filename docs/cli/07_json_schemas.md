# 07. JSON Schema Reference

Sources: [Spec 13](../../specs/13_CLI.md) §3.3, §5; [Spec 03](../../specs/03_DATA_MODEL_AND_CONTRACTS.md) §10.
This is the field-level reference for every JSON document the CLI prints (`--json`, and the `result`
payload of `--ndjson`).

**The schema files are the contract.** `vector_trading/cli/schemas/<schema id>.json` holds one JSON
Schema file for each schema id of Spec 13 §5 that a command prints, and one for `vt.error.v1`. They
are written from what the commands print today. Where this document and a file disagree, the file is
right: Spec 13 §5 lists the differences between today's output and the design tables in section 4.
Section 4 stays the design reference, and the only reference for schema ids that have no file yet.
Tags: **[spec]** is a field list from Spec 13 §5 (types filled in here); **[proposed]** is a schema
or field the specs do not define yet ([10_open_points.md](10_open_points.md)). Examples are
illustrative.

## 1. Rules

| Rule | Detail |
|---|---|
| Where the schema files live | `vector_trading/cli/schemas/`, JSON Schema draft 2020-12. File name = schema id plus `.json`: `vt.backtest.v1` is `vt.backtest.v1.json`. Each file describes the whole envelope (`ok`, `schema`, `data`, optional `warnings`). |
| Which ids have a file | `vt.backtest.v1`, `vt.compare.v1`, `vt.check.v1`, `vt.optimize.v1`, `vt.runs.list.v1`, `vt.runs.show.v1`, `vt.alphas.list.v1`, `vt.alphas.show.v1`, `vt.alphas.evals.v1`, `vt.alphas.auto_eval.v1`, `vt.profiles.list.v1`, `vt.profiles.show.v1`, `vt.profiles.validate.v1`, `vt.data.inspect.v1`, `vt.data.validate.v1`, `vt.data.list.v1`, `vt.data.show.v1`, `vt.data.preview.v1`, `vt.signal.v1`, `vt.paper.status.v1`, `vt.exec.run.v1`, `vt.exec.profile.v1`, `vt.exec.profiles.list.v1`, `vt.live.drift.v1`, `vt.ta.list.v1`, `vt.metrics.list.v1`, `vt.version.v1` and `vt.error.v1`. The other ids have none yet. |
| What validates them | `tests/cli/test_json_contract.py` runs the command of each file on a temporary home with the sample panel and validates its `--json` output with the `jsonschema` package (a `dev` dependency). It also runs every registered command with `--json` and checks that stdout is exactly one JSON document and that stderr holds no JSON. |
| Strictness | Every object lists as `required` the fields the command prints today. Objects set `"additionalProperties": true` so that fields can be added within `v1`. |
| Compatibility | Adding a field is allowed within `v1`. Removing or renaming a field, or changing its meaning, needs `v2` and a contract change request ([Spec 21](../../specs/21_TEAM_WORKFLOW.md) §6). A change to a command's output changes its schema file in the same pull request. |
| Nullability | A field whose type includes `null` in the file may be `null`. A few keys are optional and listed as such in the file: `reused` of `vt.backtest.v1` and `vt.optimize.v1` (present only on a reused run), the `data`, `lookback` and `tags` of an alpha that failed to load, the `benchmark` variant of `vt.compare.v1` with `--benchmark none`, and `slice` of an `vt.exec.run.v1` error. |
| Value conventions | [01 §4.1](01_conventions.md#41-json-value-conventions-spec-03-10): `snake_case`, ISO datetimes with `Z`, fractions not percent strings, NaN as `null`. Spec 13 §5 lists the fields that do not follow the datetime rule yet. |

Type notation used below:

| Notation | JSON type |
|---|---|
| `str` | string |
| `int`, `num` | integer, number |
| `bool` | boolean |
| `dt` | string, ISO 8601 UTC datetime with `Z` (`2025-06-30T00:00:00Z`) |
| `date` | string, `YYYY-MM-DD` |
| `obj` | object |
| `list[T]` | array of `T` |
| `T?` | `T` or `null` |
| `enum(a,b)` | string, one of the listed values |

## 2. The envelope

Every document, data or error, has this outer shape.

Success:

| Field | Type | Meaning |
|---|---|---|
| `ok` | `bool` | `true` |
| `schema` | `str` | `vt.<name>.v1` |
| `data` | `obj` | The fields of the schema in section 4 |

Failure:

| Field | Type | Meaning |
|---|---|---|
| `ok` | `bool` | `false` |
| `schema` | `str` | `vt.error.v1` |
| `error` | `obj` | See `vt.error.v1` in 4.1 |

NDJSON `result` and `error` events carry the same fields plus `"event"` ([01 §8](01_conventions.md#8-ndjson-events)).

The smallest schema file, `vector_trading/cli/schemas/vt.version.v1.json`, shows the pattern of the
others (shortened):

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "vt.version.v1.json",
  "title": "vt.version.v1",
  "type": "object",
  "required": ["ok", "schema", "data"],
  "properties": {
    "ok": {"const": true},
    "schema": {"const": "vt.version.v1"},
    "data": {
      "type": "object",
      "required": ["version", "engine", "python"],
      "properties": {
        "version": {"type": "string"},
        "engine": {"type": "string"},
        "python": {"type": "string"}
      },
      "additionalProperties": true
    },
    "warnings": {"type": "array", "items": {"type": "string"}}
  },
  "additionalProperties": true
}
```

## 3. Shared shapes

### 3.1 `Metrics` (object `metrics`, `test_metrics`)

Keys of the metric registry ([Spec 10](../../specs/10_BACKTEST_ENGINE.md) §5). A metric that cannot be computed
is `null`, never `0` and never `inf`; with fewer than 20 daily returns the ratio metrics are `null`.

| Key | Type | `null` when |
|---|---|---|
| `total_return` | `num?` | never in practice |
| `cagr` | `num?` | span too short |
| `annual_volatility` | `num?` | fewer than 20 daily returns |
| `sharpe_ratio` | `num?` | std is zero, or too short |
| `sortino_ratio` | `num?` | no downside, or too short |
| `max_drawdown` | `num?` | negative fraction or 0 |
| `max_drawdown_days` | `int?` | |
| `calmar_ratio` | `num?` | drawdown is zero |
| `var_95` | `num?` | too short |
| `trades` | `int` | |
| `round_trips` | `int` | |
| `win_rate` | `num?` | no round trips |
| `profit_factor` | `num?` | no losses |
| `avg_win_loss_ratio` | `num?` | no wins or no losses |
| `turnover` | `num?` | |
| `avg_gross_exposure` | `num?` | |
| `avg_net_exposure` | `num?` | |
| `fees_paid` | `num` | |
| `fee_rate` | `num` | |

### 3.2 `Diagnostics` (object `diagnostics`)

| Field | Type | Meaning |
|---|---|---|
| `checked` | `bool` | Prefix pre-check ran and passed |
| `check_bars` | `int` | Bar times sampled by the pre-check (0 with `--no-check`) |
| `rule_counts` | `obj` | `RuleCode` -> number of bar times that rule changed at least one weight (`STOPPED, HALTED, MODE_CLIP, ASSET_CAP, SECTOR_CAP, BALANCE, GROSS_SCALE`); codes with count 0 may be absent |
| `rejection_counts` | `obj` | `RejectCode` -> count (`NO_SHORT, NO_CASH, VOLUME_CAP, BELOW_TOLERANCE, BELOW_MIN_QTY, BELOW_MIN_NOTIONAL, NO_PRICE`) |
| `bars` | `int` | Bar times in the run |
| `symbols` | `int` | |
| `interval` | `str` | `1h`, `1d`, ... |
| `fill_at` | `enum(next_open,next_close)` | |
| `seconds_alpha` | `num` | |
| `seconds_ledger` | `num` | |

### 3.3 `EquityPoint`

A 3-element array `[datetime: dt, equity: num, drawdown: num]`. Drawdown is a negative fraction or `0`.

### 3.4 `Step` (in `vt.optimize.v1` and `vt.runs.show.v1`)

| Field | Type | Meaning |
|---|---|---|
| `rank` | `int?` | 1 = best; `null` when the step has an error |
| `idx` | `int` | Index in the expanded grid (stable order) |
| `params` | `obj` | Parameter name -> value |
| `eligible` | `bool` | Enough trades and a non-null objective |
| `error` | `str?` | Error message if the combination raised |
| `metrics` | `Metrics` | Ranking period (the training period, or the whole period without a split) |
| `test_metrics` | `Metrics?` | Test period; `null` without a split |

### 3.5 `Period`

`{start: dt, end: dt, bars: int}`.

### 3.6 `Problem`

| Field | Type | Used by |
|---|---|---|
| `field` | `str` | profile problems |
| `rule`, `severity`, `symbol?`, `datetime?` | `str`, `enum(error,warning)`, `str?`, `dt?` | data problems |
| `line` | `int` | lint problems |
| `message` | `str` | all |

## 4. The schemas

### 4.1 `vt.error.v1`

| Field | Type | Meaning |
|---|---|---|
| `error.code` | `str` | One of the codes of [01 §5](01_conventions.md#5-exit-codes-and-error-codes) |
| `error.message` | `str` | What was wrong and what to do |
| `error.details` | `obj` | Depends on the code; `{}` when empty |

### 4.2 `vt.backtest.v1`

| Field | Type | Meaning |
|---|---|---|
| `run_id` | `str?` | Stored run id; `null` with `--no-save` |
| `reused` | `bool` | The stored result was reused (`--rerun` to force a new run) |
| `not_reused` | `str` | Present only when this run will never be reused: a custom operator whose source cannot be identified, or an operator set that changed during the run (Spec 12 §5.2) |
| `alpha` | `str` | Alpha name (`combo(a=0.4,b=0.6)` for `--combine` **[proposed]**) |
| `params` | `obj` | Parameters used (defaults plus `--set`) |
| `profile` | `str` | Profile id |
| `currency` | `str` | Account currency, stated once |
| `period` | `Period` | First and last bar time of the run and the number of bar times |
| `metrics` | `Metrics` | |
| `diagnostics` | `Diagnostics` | |
| `assumptions` | `list[str]` | The assumptions block, one line per element |
| `events` | `list[Event]` | Stops and breaker triggers, in time order |
| `equity_curve` | `list[EquityPoint]` | At most `--curve-points` points, first and last included |
| `trades_count` | `int` | Equals `metrics.trades` |

`Event` **[proposed shape]**: `{datetime: dt, kind: enum(stop,breaker), code: str, symbol: str?, details: obj}`.
`code` is a `ReasonCode` (`STOP_LOSS`, `TAKE_PROFIT`, `TRAILING_STOP`, `TIME_STOP`, `BREAKER_FLATTEN`) or a
breaker name (`max_portfolio_dd_pct`, `daily_loss_limit_pct`); breaker `details` hold the equity and the measured value.

### 4.3 `vt.compare.v1`

| Field | Type | Meaning |
|---|---|---|
| `run_id` | `str?` | |
| `reused` | `bool` | |
| `variants.raw` | `Variant` | Only `position_mode` and `max_gross_leverage` of the user's risk |
| `variants.managed` | `Variant` | The user's full config |
| `variants.benchmark` | `Variant?` | `null` with `--benchmark none` |

`Variant` is shaped like `vt.backtest.v1` **without** `run_id` and `reused` (Spec 13 says "without
`run_id`"; dropping `reused` as well is **[proposed]**).

### 4.4 `vt.check.v1`

The `CheckReport` fields ([Spec 06](../../specs/06_CAUSALITY_AND_PARITY.md) §7) plus `ok`.

| Field | Type | Meaning |
|---|---|---|
| `ok` | `bool` | Prefix `PASS` and lookback not `DECLARED_TOO_SMALL` |
| `alpha` | `str` | |
| `params` | `obj` | |
| `data_fingerprint` | `str` | `vt1:...` |
| `prefix_status` | `enum(PASS,FAIL,SKIP)` | |
| `prefix_bars_tested` | `int` | |
| `prefix_mismatches` | `list[Mismatch]` | First 20; `Mismatch` = `{datetime: dt, symbol: str, full_value: num?, prefix_value: num?}` **[proposed field names]** |
| `lookback_status` | `enum(OK,UNBOUNDED,DECLARED_TOO_SMALL,SKIP)` | |
| `lookback_measured` | `int?` | `L*`, `null` if unbounded or skipped |
| `lookback_declared` | `int?` | From `@register_alpha(lookback=...)` |
| `worst_difference` | `num?` | |
| `alpha_eval_seconds` | `num` | One full evaluation |

### 4.5 `vt.optimize.v1`

| Field | Type | Meaning |
|---|---|---|
| `run_id` | `str?` | |
| `reused` | `bool` | |
| `not_reused` | `str` | As in `vt.backtest.v1` |
| `alpha` | `str` | |
| `profile` | `str` | |
| `objective` | `str` | Metric key |
| `in_sample_only` | `bool` | `true` with `--no-split` **[proposed additive field]** |
| `split` | `Split?` | `null` with `--no-split` |
| `combinations` | `int` | Parameter sets tried |
| `eligible` | `int` | |
| `overfit` | `Overfit` | See below |
| `steps` | `list[Step]` | Top `--top` steps in rank order |

`Split` = `{at: dt, train: Period, test: Period}` (`at` is the first test bar) **[proposed inner shape]**.
`Overfit` = `{combinations: int, rank_correlation: num?, best_train: num?, best_test: num?, test_percentile_of_best: num?, warning: str?}`
([Spec 12](../../specs/12_OPTIMIZATION_AND_SNAPSHOTS.md) §3.1); without a split only `combinations` is filled and the other fields are `null`.

### 4.6 `vt.runs.list.v1`

| Field | Type | Meaning |
|---|---|---|
| `page`, `page_size`, `total` | `int` | |
| `items` | `list[RunItem]` | |

`RunItem` = `{id: str, kind: enum(backtest,optimize,compare), created_at: dt, alpha: str, profile: str, combinations: int, objective: str?, best_objective: num?, checked: bool}`.

### 4.7 `vt.runs.show.v1`

| Field | Type | Meaning |
|---|---|---|
| `run` | `Run` | See below |
| `page`, `page_size`, `total` | `int` | Paging of `steps` |
| `steps` | `list[Step]` | |
| `equity_curve` | `list[EquityPoint]?` | `null` unless `--with-curve` (and stored) |

`Run` **[proposed mapping of the `runs` table]**: `{id, kind, created_at: dt, alpha, alpha_source_sha, profile, data_path, data_fingerprint, data_start: dt, data_end: dt, symbols: int, bar_interval, engine_version, config_hash, config: obj, objective: str?, combinations: int, split_at: dt?, overfit: Overfit?, checked: bool, unsafe_imports: bool, seconds: num, note: str?}`.

`run.end_zone: enum(known,unknown)?` says whether the zone of the end of the period is known
([03 §3.3](03_runs.md#33-json-vtrunsshowv1)).

### 4.8 `vt.runs.export.v1` **[proposed]**

`{run_id: str, what: enum(equity,trades,positions,result), step: int, variant: str, format: enum(parquet,csv,json), rows: int, output: str?, bytes: int?, columns: list[str], records: list[obj]?}`.
`output`/`bytes` are set when written to a file; `records` when printed to stdout as JSON.

### 4.9 `vt.runs.delete.v1` **[proposed]**

`{id: str, deleted: bool}`.

### 4.10 `vt.alphas.list.v1`

| Field | Type | Meaning |
|---|---|---|
| `items` | `list[AlphaItem]` | Sorted by name |
| `errors` | `list[{file: str, message: str}]` | Files that failed to import |

`AlphaItem` = `{name: str, description: str, params: list[{name: str, type: enum(int,float,bool,str), default: any}], lookback: int?, tags: list[str], source_file: str?}`.

### 4.11 `vt.alphas.show.v1`

One `AlphaItem` plus `source_sha: str` (64 lower-case hex characters) and
`owner: {kind: enum(person,agent), id: str, name: str?}?`: who first saved a source under this name, `null` when that is
not known.

### 4.12 `vt.alphas.new.v1` **[proposed]**

`{name: str, file: str}`.

### 4.13 `vt.alphas.lint.v1` **[proposed]**

`{file: str, valid: bool, problems: list[{line: int, message: str}]}`.

### 4.14 `vt.profiles.list.v1`

`{items: list[{market_id: str, description: str?, currency: str, source: str}]}`; `source` is `builtin` or the file path.

### 4.15 `vt.profiles.show.v1`

The full profile dict plus `source`: `{market_id, description, currency, timezone, trading_sessions: list[str], weekmask: str, holidays: list[date], trading_days_per_year: int, allow_short: bool, max_leverage: num, lot_size: num, min_qty: num, min_notional: num, tick_size: num?, taker_fee_bps: num, maker_fee_bps: num, source: str}`.

### 4.16 `vt.profiles.validate.v1`

`{valid: bool, problems: list[{field: str, message: str}]}`. In a data envelope `valid` is `true` and `problems` is empty;
a failing validation is a `PROFILE_INVALID` error whose `details` has the same two fields with `valid: false`
([01 §7](01_conventions.md#7-report-commands-check-validate-lint-proposed)).

### 4.17 `vt.profiles.init.v1` **[proposed]**

`{file: str, market_id: str, extends: str?}`.

### 4.18 `vt.profiles.calendar.v1` **[proposed]**

`{market_id: str, timezone: str, from: date, to: date, count: int, days: list[{date: date, open: dt, close: dt}]}`.

### 4.19 `vt.data.inspect.v1`

`{path: str, rows: int, symbols: int, symbol_list: list[str] (first 50), start: dt, end: dt, interval: str, columns: list[{name: str, dtype: str, nulls: int}], fingerprint: str}`.

### 4.20 `vt.data.validate.v1`

`{valid: bool, problem_count: int, problems: list[{rule: str, severity: enum(error,warning), symbol: str?, datetime: dt?, message: str}] (first 100)}`.
`severity` is an additive field **[proposed]**. `valid` is false only inside the `DATA_ERROR` details.

### 4.22 `vt.data.sample.v1` **[proposed]**

The facts of the new sample dataset ([05_data.md](05_data.md) §5): `{id: str, file: str, size_bytes: int, modified: dt, fingerprint: str, rows: int, valid: bool, problems: list[str], symbols: list[str], interval: str, start: dt, end: dt}` plus the dataset's provenance fields.

### 4.24 `vt.data.list.v1`

`{items: list[DatasetItem]}`; `DatasetItem` = `{name: str, path: str, source: enum(binance,sample,import,unknown), symbols: int, interval: str, start: dt, end: dt, rows: int, size_bytes: int, updated_at: dt?, refreshable: bool, modified: bool}` (`modified` **[proposed additive]**).

### 4.25 `vt.data.show.v1`

One `DatasetItem` plus `columns: list[{name: str, dtype: str}]`, `recipe: obj?`, `fingerprint: str`, `symbol_list: list[str]`.
`recipe` = `{command: str, symbols: list[str], interval: str, start: dt, end: dt?, base_url: str}`.

### 4.26 `vt.data.preview.v1`

`{name: str, columns: list[str], rows: list[list[any]], limit: int, offset: int, total: int}`.

### 4.27 `vt.signal.v1` (M5)

`{datetime: dt, alpha: str, profile: str, targets: list[{symbol: str, raw_weight: num, target_weight: num, rule: str}], intents: list[{symbol: str, delta_qty: num}], rejections: list[Rejection], positions_output?: str}`.
`Rejection` = `{datetime: dt, symbol: str, wanted_qty: num, allowed_qty: num, code: str}` ([Spec 03](../../specs/03_DATA_MODEL_AND_CONTRACTS.md) §5).
`positions_output` is **[proposed]** and present only with `--out`.

### 4.28 `vt.paper.status.v1` (M5)

`{session: Session, control_state: enum(running,paused,stopped), last_bar: dt?, equity: num, cash: num, positions: list[{symbol: str, qty: num, avg_price: num, market_value: num, unrealized_pnl: num}], open_orders: list[OpenOrder], breaker: {state: enum(none,halted,paused), since: dt?}}`.
**[proposed inner shapes]**: `Session` = `{id: str, started_at: dt, alpha: str, params: obj, profile: str, feed: str, lookback: int}`;
`OpenOrder` = `{client_id: str, symbol: str, side: enum(BUY,SELL), qty: num, status: str}`.

### 4.29 `vt.paper.control.v1` (M5) **[proposed]**

`{control_state: enum(running,paused,stopped), flatten_on_stop: bool, updated_at: dt}`.

### 4.30 `vt.ta.list.v1`

`{items: list[{name: str, kind: enum(ts,cs,tf,cdl,util), memory: enum(finite,decaying,cumulative), tier: int, params: list[{name: str, default: any}], outputs: list[str]}]}`. `params` entry shape **[proposed]**.

### 4.31 `vt.metrics.list.v1`

`{items: list[{key: str, description: str}]}`.

### 4.32 `vt.version.v1`

`{version: str, python: str, polars: str}`.

### 4.33 Connector shapes ([Spec 33](../../specs/33_LIVE_CONNECTORS.md), [11_connectors.md](11_connectors.md))

Money and quantities are **decimal strings** (`"0.01"`, never a number); datetimes end in `Z`. No
document holds a credential or session value.

| Shape | Fields |
|---|---|
| `FieldSpec` | `{name: str, label: str, kind: enum(text,password,secret,otp,select), required: bool, secret: bool, pattern: str?, help: str, placeholder: str, default: str?, options: list[str]}` (`options` is non-empty only for `select`) |
| `AuthStep` | `{id: str, kind: enum(credentials,challenge,complete), title: str, description: str, fields: list[FieldSpec], expires_at: dt?, hint: str?}` |
| `Capabilities` | `{markets: list[str], order_types: list[enum(MARKET,LIMIT)], tifs: list[enum(DAY,IOC,FOK,GTC)], environments: list[enum(SANDBOX,LIVE)], supports_cancel: bool, supports_partial_fill: bool, supports_stream: bool, instrument_source: str, notes: str}` |
| `Descriptor` | `{id: str, name: str, version: str, description: str, fields: list[FieldSpec], auth_steps: list[AuthStep], capabilities: Capabilities}` |
| `AccountView` | `{key: str, connector: str, account: str, environment: enum(SANDBOX,LIVE), version: int, fields: list[{name: str, present: bool, secret: bool, required: bool, fingerprint: str?, source: enum(store,env)?}], session: {present: bool, expires_at: dt?}, pending: {step_id: str, started_at: dt, expires_at: dt?}?, authenticated_at: dt?, live_enabled: bool, max_order_value: str?, max_orders_per_day: int?, max_notional_per_day: str?, caps_currency: str?, created_at: dt, updated_at: dt, halted: bool}`. `caps_currency` is the currency the caps are amounts in (Spec 33 D8), `null` until it is set; `version` is the stored document version, 2. `fingerprint` is `***` plus the last four characters of a non-secret value, `null` for a secret. |
| `Check` | `{name: str, ok: bool, detail: str, fix: str}` |
| `Instrument` | `{symbol: str, base: str, quote: str, kind: str, market: str, tick_size: str, step_size: str, min_qty: str, max_qty: str, min_notional: str}` |
| `Position` | `{symbol: str, qty: str, avg_price: str, market_price: str?, market_value: str?}` |
| `OrderRequest` | `{client_order_id: str, symbol: str, side: enum(BUY,SELL), type: enum(MARKET,LIMIT), qty: str, limit_price: str?, tif: enum(DAY,IOC,FOK,GTC), reduce_only: bool, note: str}` |
| `OrderAck` | `{client_order_id: str, venue_order_id: str?, status: OrderStatus, submitted_at: dt, warnings: list[str], duplicate: bool}` |
| `OrderState` | `{client_order_id: str, venue_order_id: str?, symbol: str, side: enum(BUY,SELL), type: enum(MARKET,LIMIT), qty: str, filled_qty: str, avg_fill_price: str?, limit_price: str?, status: OrderStatus, updated_at: dt, reject_reason: str?}` |
| `OrderStatus` | `enum(PENDING,NEW,PARTIALLY_FILLED,FILLED,CANCELED,REJECTED,EXPIRED,UNKNOWN)` |
| `Fill` | `{fill_id: str, client_order_id: str, symbol: str, side: enum(BUY,SELL), qty: str, price: str?, fee: str?, fee_currency: str, at: dt}`, plus `source: "order"` when the venue lists no executions and the fill was taken from the order; only then can `price` and `fee` be `null` (the venue gave no price) |
| `AuditRow` | `{at: dt, action: enum(submit,cancel), account: str, environment: enum(SANDBOX,LIVE), dry_run: bool, client_order_id: str, request: OrderRequest?, risk: Risk, sent: bool, latency_ms: int}` plus `result: obj?` on success or `error: {code: str, message: str}` on failure |

A null `Position.market_price` or `market_value` means the venue had no mark for the base asset; it is
never `0` and never a number.

### 4.34 `vt.connectors.list.v1`

`{connectors: list[Descriptor]}`, sorted by `id`. Needs no account and creates no file.

### 4.35 `vt.connectors.show.v1`

One `Descriptor`.

### 4.36 `vt.connectors.accounts.v1`

`{accounts: list[AccountView]}`, sorted by `key`. An account whose connector plugin was removed is
listed too: `unavailable` is `{reason: str, plugin: str?}`, where `plugin` is the package to install,
and `null` on every other account.

### 4.37 `vt.connectors.change.v1`

The result of `add`, `enable`, `disable`, `halt`, `resume`, `remove` and `cancel`:
`{action: enum(add,enable,disable,halt,resume,remove,cancel), key: str, account: AccountView?, removed: bool, canceled: bool, client_order_id: str?, reason: str?}`.
`account` is the view after the change (`null` for `remove` and `cancel`); `reason` is the `halt` reason.

### 4.38 `vt.connectors.auth.v1`

`{key: str, authenticated: bool, step: AuthStep?, account: AccountView}`. `step` is the next step to
complete (a challenge carries `expires_at`), `null` once authenticated. With `--ndjson` a `step` event
`{event: "step", key: str, step: AuthStep}` comes before the `result` event when a step is pending.

### 4.39 `vt.connectors.account.v1`

`{key: str, account_id: str, environment: enum(SANDBOX,LIVE), currency: str, cash: str, equity: str, buying_power: str, positions: list[Position & Figures], at: dt, totals: {notional: str?, unrealized_pnl: str?, unknown: Unknown}, day: Day?}`.
`day` is there only with `--day`. `Unknown` is `{field: reason}` for each null field beside it; the reasons are in
[Spec 33](../../specs/33_LIVE_CONNECTORS.md) section 10.3.

- `Figures`: `{notional: str?, unrealized_pnl: str?, mark_at: dt?, mark_source: enum(venue)?, average_source: enum(venue)?, unknown: Unknown}`.
- `Day`: `{date: str, timezone: enum(Asia/Ho_Chi_Minh,UTC), start: dt, read_through: dt?, realized_pnl: str?, fees: str?, fees_included: bool?, total_pnl: str?, symbols: list[{symbol: str, realized_pnl: str?, fees: str?, fees_included: bool?, total_pnl: str?, unknown: Unknown}], unknown: Unknown}`.

`vt.connectors.positions.v1` has a `Position & Figures` with `account` and `currency` for each row of `--by account`. A row of `--by symbol` is
`{symbol: str, currency: str?, qty: str, avg_price: str?, market_value: str?, market_price: str?, mark_at: dt?, notional: str?, unrealized_pnl: str?, unknown: Unknown, accounts: list[str]}`.

### 4.40 `vt.connectors.instruments.v1`

`{connector: str, account: str?, instruments: list[Instrument]}`, sorted by `symbol`. `account` is
`null` for a static instrument source.

### 4.41 `vt.connectors.order.v1`

`{key: str, environment: enum(SANDBOX,LIVE), dry_run: bool, would_submit: bool, request: OrderRequest, risk: Risk, problems: list[Problem], ack: OrderAck?, duplicate: bool}`, with
`Risk = {ok: bool, cap: str?, currency: str?, order_value: str?, price: str?, price_source: enum(limit,bid,ask,reference_price)?, quote: {bid: str, ask: str, at: dt}?, checks: list[{name: str, ok: bool, detail: str}]}`
(the same object is `AuditRow.risk`). `currency` is the account's caps currency, the currency of
`cap`, `price` and `order_value`; `null` when the account names none and on a cancel row.
`price` is the one trusted price the service valued the order at
(Spec 33 D8), `order_value` is `qty x price` exactly, and `quote` is the touch the service read, kept
even when it was refused; all three are `null` when there is none (a cancel, a BUY LIMIT has no
`quote`).
`ack` is set only when the order reached the venue, now or at an earlier send of the same id;
`duplicate` is `ack.duplicate`, `false` without an ack. An id this `$VT_HOME` and account name already
sent never reaches the venue again (Spec 33 section 5.6). A repeat of the same order whose first
acknowledgement is in the audit is answered with that acknowledgement and `duplicate: true`; its
`status` is as of the first send, so check the venue for the current one. A repeat with another order
is refused `ORDER_DUPLICATE`, and one with no recorded acknowledgement `ORDER_UNKNOWN`: reconcile at
the venue first. Check names: `halt`, `live_enabled`, `max_order_value`,
`authenticated`, `caps_currency`, `valuation`, `constraints`, `order_value`, `max_orders_per_day`,
`max_notional_per_day`, `price_band`, listed only on a sandbox without a price band (it passes, and its
detail says that the band was not checked), and `send_journal`, listed only when it fails (the
account's send journal cannot be read or written). `valuation` replaces the
former `reference_price` check: it is false when the order has no trusted price, and a real submit
then fails as `CONNECTOR_CONFIG` with `details.field: "valuation"` and `details.reason` one of
`unsupported`, `missing`, `symbol`, `inverted`, `stale`, `inexact` or `no_market_data` (a MARKET
order on a sandbox without market data). A LIMIT
order without a `limit_price` has no trusted price either, but `constraints` refuses it first, as
`ORDER_CONSTRAINT` on `limit_price`.

### 4.42 `vt.connectors.orders.v1`

`{key: str, open_orders: list[OrderState], history: list[AuditRow], unknown: list[UnknownOrder], notes: list[str]}`. `open_orders` is what the venue
reports as open (`PENDING`, `NEW`, `PARTIALLY_FILLED`, `UNKNOWN`); `history` is the account's order
audit, oldest first, and is empty with `--open`.

`unknown` holds the orders that vth handed to the venue and whose result it never learned, oldest first, and is
empty with `--open`. An order is there when the audit has neither the venue's acknowledgement nor a definite
refusal (`ORDER_CONSTRAINT`, `ORDER_REJECTED`) of every send of it.
`UnknownOrder` is `{at: dt, client_order_id: str, state: str, symbol: str?, side: str?, type: str?, qty: str?, limit_price: str?, order_value: str?, venue_order_id: str?, settled_at: dt?}`.
`state` is `result unknown`, or what was settled later: `at_venue` or `day_over` by this command, which looks
up the orders of a demo account at the venue, or `at_venue`, `not_at_venue`, `day_over` or `by_person` by a live
session. `settled_at` and `venue_order_id` come from there and are null before. While a live session runs, an
answer of this command is not stored, and its `settled_at` is null.
`notes` are plain sentences: how to find out the result, and that the send journal could not be read when
it is damaged, or missing although the audit has sent orders.

### 4.43 `vt.connectors.fills.v1`

`{key: str, fills: list[Fill], cursor: str?}`. `cursor` is the resume token: pass it to `--since` for
the next page; a page without fills echoes the cursor it was given.

### 4.44 `vt.connectors.doctor.v1`

`{key: str, ok: bool, checks: list[Check]}`. Checks: `fields`, `session`, the connector's own
(`credentials`, `permissions`, `clock_skew`, `ip_allowlist`), `halt`, `live_guard`. `ok` is false when
any check fails, and the command then exits 3 with this document (like `vt.check.v1`).

### 4.45 `vt.exec.run.v1` **[spec]**

One parent order from `vth exec run` ([Spec 35](../../specs/35_EXECUTION_MODEL.md) §11,
[13_exec.md](13_exec.md)). The runtime returns the document unchanged; prices, quantities and weights
are decimal strings and every datetime ends in `Z`.

`{schema: "vt.exec.run.v1", parent_id: str, attempt: int, state: enum(PLANNED,RUNNING,DONE,EXPIRED,STOPPED), algo: str, profile: enum(touch,uniform,volume), connector: str, account: str, symbol: str, side: enum(BUY,SELL), qty: str, window: {start: dt, end: dt, interval: int?}, filled_qty: str, unfilled_qty: str, reference_price: str?, halted: bool, dry_run: bool, slices: list[ExecSlice], totals: {planned: int, sent: int, would_submit: int, duplicate: int, skipped: int, failed: int, not_sent: int}, errors: list[ExecError], journal: {path: str, plan_hash: str}, execution_profile: ExecProfileRun?}`.

- `window.interval` is whole seconds or `null`; `market` and `limit` ignore it and usually show
  `null`.
- `ExecSlice = {index: int, client_order_id: str, due_at: dt, qty: str, price_rule: enum(market,limit,touch-join,touch-take,touch-clamped), price: str?, reference_price: str?, plan_status: enum(planned,sent,duplicate,skipped,failed,not_sent,would_submit), order_status: enum(PENDING,NEW,PARTIALLY_FILLED,FILLED,CANCELED,REJECTED,EXPIRED,UNKNOWN)?, filled_qty: str, duplicate: bool, would_submit: bool?, error: str?}`.
  `price` is the planned or resolved limit and `null` for a `MARKET` child; `reference_price` is the
  value the service valued that child against the caps.
- `ExecError = {code: str, message: str, details: obj, exit_code: int, slice?: int}`; ordered by slice
  index, then occurrence. `exit_code` is the code the command exits with when this error stopped the
  run. `slice` is present when the error names a slice (a service submit error); an algorithm refusal
  and the final `EXEC_UNFILLED` omit the key.
- A dry run sets `dry_run: true`, `state: "PLANNED"`, `would_submit` from the guard and
  `order_status: null`; it exits 0. An `EXPIRED` run is not this schema on stdout: the command prints
  `vt.error.v1` with `error.code: "EXEC_UNFILLED"` and this whole document under `error.details`.
- `execution_profile` is `null` for an order that follows no execution profile. Else ([13_exec.md](13_exec.md) §12)
  `ExecProfileRun = {id: str, version: str, sha256: str, from: enum(order,strategy,account), rules: list[Rule], decided_at: dt, price_unit: str?, latest_end: dt?, last_order_at: dt?, rest_qty: str?, unknown_qty: str?, orders_per_day: list[DayOrders]?, value_per_day: list[DayValue]?}`.
  `Rule` is that of §4.45a. `rest_qty` and `unknown_qty` are `null` in a dry run, the two `per_day` in a live one and for an
  account without that cap. `window` is from the start to the latest end, `interval` the pace, and `profile` is `uniform`.
- `DayOrders = {day: str, planned: int, sent: int, cap: int, fits: bool}` and
  `DayValue = {day: str, planned: str?, sent: str?, cap: str, currency: str?, fits: bool?}`, one for each UTC day of the plan.
  `fits` is `null` when a value is not known.
- With `--ndjson` a run by an execution profile prints one event `exec` for each change before the `result`:
  `{event: "exec", change: enum(started,sent,not_sent,filled,taken_back,settled,waits,done,expired,stopped), at: dt, parent_id: str, attempt: int}`
  with the fields of that change.

### 4.45a `vt.exec.profile.v1` **[spec]**

One execution profile, from `vth exec profiles show`, `check`, `save` and `remove`
([Spec 44](../../specs/44_EXECUTION_PROFILES.md), [16_exec_profiles.md](16_exec_profiles.md)). The file itself has the
same schema name.

`{status: enum(stored,valid,saved,unchanged,removed), id: str?, owner: str?, name: str, version: str?, source: enum(own,catalog,git,folder)?, commit: str?, sha256: str?, stored_at: dt?, versions: list[str], used_by: list[Use], removed: list[str], file: obj?, rules: list[Rule]?}`.

- `status` is `stored` for `show`, `valid` for `check`, `saved` or `unchanged` for `save`, and `removed`.
- `id` is `<owner>/<name>`; `id`, `owner`, `source`, `commit`, `sha256` and `stored_at` are `null` for `check`, which
  stores nothing. `commit` is also `null` for an own one and for one from a folder.
- `versions` are the versions on this computer, after a `remove` those that are left; `removed` those that went.
- `Use = {kind: str, name: str, version: str}`: what uses it, a `kind` of `account` or `strategy`. A `strategy` is named as
  `<strategy>@<version> on <account>`, for the assignment in force and for the one that waits for its bar.
- `file` has every field of the file as it is written: a decimal and a time as text (`"0.2"`, `"10m"`), a whole number as
  a number, and `"none"` where the file says so.
- `Rule = {field: str, kind: enum(hard,aim), text: str}`, one for each rule in a fixed order. `file` and `rules` are `null`
  for `remove`. `vt.plugins.entry.v1` has the same two under `execution_profile`.
- A file that breaks a rule is `vt.error.v1` with the code `EXEC_PROFILE_INVALID`, exit code 1, and `details`
  `{field: str, allowed: str}`.

### 4.45b `vt.exec.profiles.list.v1` **[spec]**

`{items: list[{id: str, owner: str, name: str, version: str, source: enum(own,catalog,git,folder), commit: str?, sha256: str?, stored_at: dt?, title: str?, summary: str?, valid: bool, problem: str?, used_by: list[Use]}]}`,
one item for each stored version, from `vth exec profiles list`. An item that cannot be used, because its file was
changed or is gone, has `valid: false`, the reason in `problem`, and no title; the exit code stays 0 and `warnings`
names it.

### 4.45c `vt.exec.profiles.choice.v1` **[spec]**

What one account follows, from `vth exec profiles use` ([16_exec_profiles.md](16_exec_profiles.md) §5):

`{account: str, id: str?, version: str?, sha256: str?, picked_at: dt?, problem: {code: str, message: str}?, newer: str?}`.

All but `account` is `null` when no profile is picked. `problem` is why the next order would be refused, and `newer` a higher
version on this computer.

### 4.46 `vt.live.drift.v1` **[spec]**

The read-only drift of one account from `vth live drift` ([Spec 33](../../specs/33_LIVE_CONNECTORS.md)
§10.2, [12_live.md](12_live.md) §7). Prices and quantities are decimal strings; bps are numbers rounded
to 4 decimals; every unknown metric is `null`, never `0`.

`{account: str, since: dt?, threshold_bps: num, audit_found: bool, paper_found: bool, alert: {state: enum(ok,alert,unknown), threshold_bps: num, symbols: list[str]}, summary: {orders: int, sent: int, arrival_slippage_bps: Slippage, latency: {median_ms: int?, p95_ms: int?, max_ms: int?}}, outcomes: {submits: int, dry_run: int, sent: int, not_sent: int, duplicate: int, statuses: obj, errors: obj}, fills: Fills, symbols: list[Slippage + {symbol: str, orders: int, sent: int, latency_median_ms: int?, alert: bool?, shortfall_bps: num?, fill_rate: num?}], orders: list[DriftOrder], notes: list[str], at: dt}`.

- `Slippage = {measured: int, mean_bps: num?, weighted_bps: num?, worst_bps: num?}`.
- `DriftOrder = {at: dt, client_order_id: str, symbol: str, side: str, qty: str?, bar: dt?, sent: bool, status: str?, error_code: str?, latency_ms: int?, decision_price: str?, decision_source: enum(paper_bar,reference_price)?, arrival_price: str?, arrival_slippage_bps: num?, unknown_reason: str?, filled_qty: str?, fill_price: str?, fill_state: enum(filled,partial,unfilled,not_read)?, shortfall_bps: num?, fee_bps: num?, expected_fee_bps: num?, fee_delta_bps: num?, fill_unknown_reason: str?}`, newest first. `fill_state` is `null` for an order not sent; `filled_qty` and `fill_price` are `null` unless the state is `filled`, `partial` or `unfilled`.
- `Fills = {state: enum(unknown,stale,read), reason: str?, implementation_shortfall_bps: num?, fill_rate: num?, fee_delta: num?, tracking_error_bps: num?}`, plus, when the account has a fill journal, `{reasons: {implementation_shortfall_bps: str?, fill_rate: str?, fee_delta: str?, tracking_error_bps: str?}, read_through: dt?, since: dt?, cursor: str?, stored: int, unreadable_lines: int, unmatched: int, orders_read: int, orders_not_read: int, profile: str?, next: str?}`. With no journal, `state` is `unknown`, `reason` is `"unknown: fills not stored"` and the four metrics are `null`, as before. `fee_delta` is in bps and `fill_rate` runs from 0 to 1. `reasons` says why each `null` metric is unknown; `next` is the `vth connectors fills` command to read on, `null` when `read` or when a read cannot help.

### 4.47 `vt.alphas.evals.v1` **[spec]**

The evaluations of the alpha files chat turns changed, from `vth alphas evals`
([Spec 29](../../specs/29_CHAT_HARNESSES.md) §9, [04_alphas_profiles.md](04_alphas_profiles.md) A6),
newest first.

`{enabled: bool, evals: list[Eval]}`.

- `Eval = {id: str, turn_id: str, session_id: str, message_id: str?, bot_id: str?, schedule_id: str?, origin: enum(local,schedule,remote), file: str, alpha: str, change: enum(added,changed,deleted), before_hash: str?, after_hash: str?, state: enum(queued,running,done,failed,timeout,skipped), reason: str?, benchmark: {run_id: str, dataset: str?, profile: str?}?, check: Check?, before: Metrics?, after: Metrics?, created_at: str, started_at: str?, finished_at: str?}`.
- `Check = {ok: bool, causal: bool?, prefix_status: str?, lookback_status: str?, message: str?}`, or an error `{code: str, message: str}`.
- `Metrics = {sharpe_ratio: num?, cagr: num?, max_drawdown: num?, win_rate: num?, turnover: num?}`, or an error `{code: str, message: str}` (at most 500 characters).
- `before` is `null` when the alpha has no old revision (the card shows "new").

### 4.47a `vt.alphas.setup.v1`: `lookahead` **[spec]**

The answer of `vth alphas setup NAME --lookahead` ([04_alphas_profiles.md](04_alphas_profiles.md) A7);
`null` without the option. The rest of the schema is in [Spec 28](../../specs/28_CLI_CORE_AND_CLIENTS.md) §4.2.

- `lookahead = {status: enum(passed,refused,skipped), cells_checked: int, bars_tested: int, seconds: num, text: str}?`.
- `refused` adds a row to `checks`: `{id: "lookahead:CELL", kind: "lookahead", severity: "refused", text: str}`.

### 4.48 `vt.alphas.auto_eval.v1` **[spec]**

The switch of those evaluations, from `vth alphas auto-eval [on|off]`: `{enabled: bool}`. It is
`false` when `<home>/evals/settings.json` is missing or unreadable.

### 4.49 `vt.plugins.list.v1` **[spec]**

The plugin packages from `vth plugins list` ([Spec 37](../../specs/37_PLUGIN_PACKAGES.md) §3,
[14_plugins.md](14_plugins.md)).

`{install_mode: enum(frozen_sidecar,editable_git,pip_wheel), changes: enum(terminal,by_hand,none), cli: str, items: list[PluginItem], starter: list[{plugin: str, kind: str, group: str, line: str, program_found?: bool}]}`. `starter` names the plugins of the starter groups ([Spec 37](../../specs/37_PLUGIN_PACKAGES.md) §16.1); only a row of the group `chat` has `program_found`, whether the program of that chat harness is on this computer.

- `PluginItem = {name: str, kind: enum(connector,execution,dataset,profile,harness,execution-profile), group: str, package: str, installed: bool, version: str?, source: PluginSource?, status: enum(ok,broken,not_installed), error: str?, provides: list[str]}`, the two catalog rows first, then every other installed distribution that registers one of the four groups, sorted by `name` ([Spec 41](../../specs/41_EXTENSION_INTERFACES.md) §9.1). `group` is `vector_trading.connectors`, `vector_trading.execution`, `vector_trading.sources` or `vector_trading.harnesses`.
- `kind` is one of the plugin kinds ([Spec 41](../../specs/41_EXTENSION_INTERFACES.md) §1.1): `connector` (formerly `connectors`), `execution`, `dataset` (a data source package; formerly `source`), `profile`, `harness` (a chat harness) and `execution-profile` (its `provides` is its name). `name`, `group`, `package` and `provides` keep their values.
- `PluginSource` is `{kind: "git", url: str, commit: str?, folder: str?}`, `{kind: "folder", path: str, editable: bool}` or `{kind: "other", url: str}`; `null` when not installed or installed from a package index. No URL holds a user or password.
- `error` is `"<ExceptionClass>: <message>"`, at most 500 characters, set when `status` is `broken`.
- `provides` is sorted: `"<id>:<ENVIRONMENT>"` keys for connectors, algorithm names for execution, source ids for a source, the harness name for a harness.
- Each item also has `owner: str` (`""` for a package whose name has no owner), `slug: str`, `display: str`, `tier: enum(official,community)` and `display_name: str`, how a person reads the plugin: the name alone when it is official, else `<owner>/<name>` ([Spec 41](../../specs/41_EXTENSION_INTERFACES.md) §8.6.1). `tier` of an installed plugin follows its `source`. `included: bool` says that it came with the desktop app or the Docker image, at this version and commit.
- `cli` is the absolute path of the `vth` next to this Python, else `"vth"`.

### 4.50 `vt.plugins.change.v1` **[spec]**

One change from `vth plugins install`, `update` or `remove` ([Spec 37](../../specs/37_PLUGIN_PACKAGES.md) §9).

`{action: enum(install,update,remove), name: str, before: PluginState?, after: PluginState?, status: enum(changed,unchanged,check_failed,dry_run), error: str?, restart_required: bool, manifest: PackageManifest?, display_name: str}`.

- `name` is the id or the package name; `display_name` is how a person reads it (§4.49).
- `PluginState = {version: str, commit: str?}`; `commit` is null for a folder source. `null` means
  not installed.
- `check_failed` exits 1 with this document and leaves the environment as it was (`after` equals
  `before`); `error` is the check's error. `restart_required` is true only for `changed`.
- `PackageManifest = {kind: enum(connector,execution,dataset), contract_revision: int, hosts: list[str], sends: str, credentials: list[str], adjusted?: bool}`, the `[tool.vth]` table the person reviewed (`adjusted` only when a data source declares it; a `kind = "source"` reads as `dataset`, and `native` and `languages` are refused) before pip ran; null for a catalog name installed without one ([Spec 41](../../specs/41_EXTENSION_INTERFACES.md) §9.2).
- `install [<name>] --url <address> [--folder <folder>] --dry-run` (or `--path <folder on disk> --dry-run`) finds the plugin and inspects it, prints the notice and the manifest, installs nothing and exits 0 with `status: "dry_run"`; `after` is the version and commit an install would give and `restart_required` is false.
- `--folder` is the plugin's folder in the repository, 1 to 4 parts: `<kind>/<owner>/<name>` in a repository of many owners (such as `page/kimnt93/demo`), or the older `data/<name>`, `execution/<name>` or `broker/<name>` of a package. Without it the plugin is at the root ([14_plugins.md](14_plugins.md) §2).
- A refusal is `vt.error.v1` (`CONFIG_ERROR` or `DATA_ERROR`, exit 1). With `--ndjson` the
  progress stages are `resolve`, `inspect`, `stage`, `check`, `install` and `verify`, and the source
  line printed before pip runs is a `notice` event.

### 4.51 `vt.plugins.js.list.v1` **[spec]**

The JS plugins from `vth plugins js-list` and `GET /api/v1/plugins-js`
([Spec 41](../../specs/41_EXTENSION_INTERFACES.md) §9.3, [14_plugins.md](14_plugins.md) §8). The
server adds `schema` to the same document.

`{changes: enum(terminal,by_hand,none), cli: str, items: list[JsItem], installed: list[JsPlugin], reviews: list[JsReview]}`.

- `JsItem = {name: str, title: str, version: str, commit: str?, source: JsItemSource?, entry: str, icon: str, host_api: int, permissions: list[str], connect: list[str], sends: str, status: enum(ok,broken), error: str?, display_name: str, tier: enum(official,community)}`; `JsItemSource` is `{kind: "git", url: str, commit: str?, folder: str}` or `{kind: "folder", path: str}`, null for a folder with no `install.json`.
- `JsPlugin = {manifest: JsManifest, source: JsSource, commit: str?, installed_at: dt, checks: JsChecks, status: enum(ok,broken), error: str?}`; the same plugins as `items`, by name. `JsSource` is `{kind: "git", url: str, folder: str}` or `{kind: "path", path: str}`. `JsManifest` is the `vth-plugin.json` fields (`schema`, `name`, `title`, `version`, `entry`, `icon`, `host_api`, `permissions`, `connect`, `sends`).
- `JsChecks = {files: int, bytes: int, limit_bytes: int, types_allowed: bool, symlinks: int, submodules: int}`: the install checks as counted.
- `JsReview = {plugin_id: str, manifest: JsManifest, source: JsSource, commit: str, staged_at: dt, checks: JsChecks, problems: list[str], installed_version: str?}`: a `js-install --dry-run` kept for a decision, newest first; `commit` is `""` for a `--path`; `problems` holds `"<check>: <message>"` for each failed check and is empty when the plugin can be installed.
- No URL holds a user or password; `error` is `"<ExceptionClass>: <message>"`, at most 500 characters.

### 4.52 `vt.plugins.js.change.v1` **[spec]**

One change from `vth plugins js-install` or `js-remove` ([Spec 41](../../specs/41_EXTENSION_INTERFACES.md) §9.4).

`{action: enum(js-install,js-remove), name: str, before: PluginState?, after: PluginState?, status: enum(changed,unchanged,dry_run), error: str?, manifest: JsManifest?, display_name: str}`.

- `js-install --dry-run` installs nothing and exits 0 with `status: "dry_run"`; when a check fails it exits 1 with `vt.error.v1` (`CONFIG_ERROR`, `the dry run failed: <check>: <message>; ...`) and keeps the review with its `problems`.
- A refusal is `vt.error.v1` (`CONFIG_ERROR`, exit 1). A JS change needs no restart, so there is no `restart_required`.

### 4.52a `vt.plugins.migrate.v1` **[spec]**

The result of `vth plugins migrate` ([Spec 37](../../specs/37_PLUGIN_PACKAGES.md) §3.1,
[14_plugins.md](14_plugins.md) §11), terminal only.

`{status: enum(changed,unchanged), moved: list[MovedRecord], kept: list[MovedRecord], pins: {schema: str?, sorted: list[str], unplaced: list[str]}}`.

- `MovedRecord = {kind: enum(profile,dataset), file: str, from: str, to: str}`: `from` and `to` are the record's former and new paths. A former record whose bytes equal the new one is deleted and listed in `moved`; one the new folder holds with other bytes stays and is listed in `kept`.
- `pins.schema` is `vt.plugins.pins.v2` after a run that found a `pins.json`, else null; `sorted` are the ids moved from the v1 `python` table into the table of their kind, `unplaced` those whose kind is unknown (still read).
- A second run is `unchanged` with empty lists.

### 4.53 `vt.connectors.log.v1`

The account trail from `vth connectors log <id>:<account> [--limit N]`
([Spec 33](../../specs/33_LIVE_CONNECTORS.md) §14.6): the account's order audit and its events file,
in one list, newest first. It reads the two files and changes nothing. A gateway command; the phone
refuses it.

`{key: str, items: list[LogItem], total: int}`.

- `LogItem = {at: dt, kind: enum(sent,dry_run,refused,cancel,halt,resume,enable,disable,sign_in), actor: str?, client_order_id: str?, symbol: str?, side: str?, order_value: str?, currency: str?, price_source: str?, error: str?, reason: str?}`. A field an item lacks is `null`.
- From the order audit: `cancel` is a `cancel` row; `sent` a `submit` row with `dry_run` false and `sent` true; `refused` any other `submit` row with an `error`, or with `dry_run` false (a real submit that sent nothing, such as a repeat of a sent id); `dry_run` every other dry run. `error` is the row's error code, never its message.
- From the events file: `halt`, `resume`, `enable`, `disable` and `sign_in`; `reason` is the halt's reason, one line of at most 500 characters with every secret value of the account masked.
- `actor` is `user`, `export`, `bot:<id>` or `device:<id>`; an audit row written before the trail existed reads `null`.
- `--limit` is 1 to 500 (default 100); `total` counts every item, whatever `--limit`. Items of one instant keep the file order, the later line first and an event before an order. A line of either file that is not a complete row or event is skipped.

### 4.54 `vt.live.session.v1`

The live session of one demo account, from `vth live start`, `live status` and `live stop`
([Spec 33](../../specs/33_LIVE_CONNECTORS.md) §14.8 and §14.9, [15_live_session.md](15_live_session.md) §5).
Without a session every key but `account`, `state`, `needs_restart`, `wanted`, `back`, `counts` and `at`
is `null`.

`{account: str, state: enum(none,starting,running,waiting,stopping,stopped), needs_restart: bool, session: str?, started_at: dt?, started_by: str?, stopped_at: dt?, stop: Stop?, alpha: str?, strategy: str?, dataset: str?, profile: str?, max_order_value: num?, max_orders_per_bar: int?, evidence: str?, bar: Bar?, counts: {decided: int, skipped: int, failed: int, orders: int, errors: int}, checked_at: dt?, wanted: bool, wait: Wait?, back: {count: int, last_at: dt?}, execution_profile: Profile?, runs: list[Run], at: dt}`.

- `Stop = {code: str, message: str, cause: str?}`. `code` is a `LIVE_SESSION_*` code.
- `Bar = {at: dt, state: enum(deciding,done,skipped,failed,unsettled), reason: str?}`; optional `message: str`, why a bar failed, when vth can say it; optional `schedule: list[{symbol: str, side: enum(BUY,SELL), schedule: list[{due_at: dt, qty: str}]}]`, on paper with an execution profile.
- `Profile = {id: str, version: str, sha256: str, from: enum(strategy,account)}`: the execution profile the session, or a `live run` that works its runs, goes by; `null` without one.
- `Run = {symbol: str, side: enum(BUY,SELL), qty: str, filled_qty: str, latest_end: dt?, waits: str?, waited_seconds: int}`: a run that works or waits to begin; `runs` is empty when no session and no `live run` works. `latest_end` is `null` before the run begins.
- `Wait = {reason: enum(VENUE,SIGN_IN,SETTLING,FEED,RESTART), since: dt, next_try: dt?, message: str}`; `null` unless `state` is `waiting`.
- The NDJSON events `session`, `bar` and `stopped` come only from `live start --foreground`. They hold `account`, `session`, `bar`, `counts` and `stop`.

### 4.55 `vt.connectors.watch.v1`

The end of `vth connectors watch <id>:<account>` ([Spec 33](../../specs/33_LIVE_CONNECTORS.md) §14.12,
[11_connectors.md](11_connectors.md) §7). A gateway command; the phone and the bots cannot run it.

`{key: str, state: enum(connecting,live,waiting,signed_out)}`: the account, and the last state of the watch.

- A watch runs until it is stopped, and then ends as `CANCELLED`. This document is written only when the watch ends
  without an error by itself, because its service was closed.
- The NDJSON events are `state` (`state`: one of the four above; `retry_in: num`, seconds, only with `waiting`) and
  `changed` (`parts: list[enum(orders,account)]`, sent after vth has read that part again). They hold no amount,
  symbol, order id or account number.

### 4.56 An assignment: `vt.strategies.assign.v1`, `vt.strategies.history.v1`, `vt.live.slot.v1`, `vt.live.run.v1`

What a person chose with `strategies assign --mode` and `--symbol` ([Spec 40](../../specs/40_STRATEGIES.md) §10.6).
The whole documents are in Spec 40 §11.5 and §10.6 and in [12_live.md](12_live.md) §2. All of these fields were
added; a document of an older vth has none of them.

- `vt.strategies.assign.v1`: `from` and `to` are `{strategy: str, version: int, run_mode: enum(paper,live)?, symbols: list[str]?}`
  or `null`. `run_mode: null` was not chosen and runs live; `symbols: null` runs on every symbol of the version. An
  assignment with an execution profile of its own also has `execution_profile: {id: str, version: str?, sha256: str?}`;
  the id `none` has no version and no hash. The document has `execution_profile: Counts?`
  ([Spec 40](../../specs/40_STRATEGIES.md) §10.7), the profile that would count after the change, and `ok` is `false`
  while it has a problem. `Counts = {id: str, version: str?, hash: str?, from: enum(strategy,account),
  problem: {code: str, message: str, command: str?}?, bar: {interval: str, closes: str, trading_ends: str,
  timezone: str}?}`.
- `vt.strategies.history.v1`: each item has the same `run_mode`, `symbols` and `execution_profile` (`null` without
  one).
- `vt.live.slot.v1`: `slot.run_mode: enum(paper,live)`, `slot.picked: list[str]?`, `pending.run_mode` and
  `pending.picked` (both `null` when the change takes the version away), `choices[].targets = {mode: enum(pick,fixed),
  symbols: list[str], futures: bool}` and `modes: list[{mode: enum(paper,live), available: bool, reason: str?}]`.
- `vt.live.run.v1`: `run_mode: enum(paper,live)?`. A run of an account with an execution profile also has
  `execution_profile: Profile` (§4.54), and its `orders` are the orders of the runs ([12_live.md](12_live.md) §4a).

`vt.live.run.v1` also gained the fields of the run's own cap ([12_live.md](12_live.md) §3):
`orders[].trusted_price: str?`, `orders[].reduced: {code: "ORDER_REDUCED", asked_qty: str, trusted_price: str}?`,
and in a row that this cap refused `rejected[].status: "rejected"`. An `ORDER_CONSTRAINT` problem of the field
`max_order_value` has `of: enum(run,account)`, `price: str` and `value: str`.

## 5. The dataset sidecar `vt.dataset.v1`

Not a CLI output. The file `<name>.meta.json` next to a dataset ([05 §1.2](05_data.md#12-datasets-and-sidecars)):
`{schema: "vt.dataset.v1", name: str, source: enum(binance,sample,import), created_at: dt, updated_at: dt, recipe: obj?, rows: int, symbols: int, interval: str, first_datetime: dt, last_datetime: dt, fingerprint: str, size_bytes: int}`.

## 6. NDJSON event schemas

| Event | Required fields |
|---|---|
| `start` | `event`, `command: str`, `total: int?` |
| `progress` | `event`, `done: num`, `total: num?`, `percent: num` (0 to 100, one decimal, non-decreasing); optional `stage: str`, `label: str?`, `message: str?`, `best: obj` |
| `notice` | `event`, `message: str` |
| `state` | `event`, `state: str`; `retry_in: num` with `waiting` (`connectors watch`, section 4.55) |
| `changed` | `event`, `parts: list[str]` (`connectors watch`, section 4.55) |
| `result` | `event`, `ok: true`, `schema: str`, `data: obj` |
| `cancelled` | `event`, `message: str` |
| `error` | `event`, `ok: false`, `schema: "vt.error.v1"`, `error: obj` |

## 7. Checklist for adding or changing a schema

1. Write or update the schema file in `vector_trading/cli/schemas/`.
2. Add the command to `SCHEMA_RUNS` in `tests/cli/test_json_contract.py`; a new command also needs
   a row in its `COMMANDS` table.
3. Within `v1` only **add** fields. Anything else needs `v2` and a contract change request.
4. Update this file, the command document, and Spec 13 §5 in the same pull request.
