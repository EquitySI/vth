# 03. Stored Runs: `vth runs`

Sources: [Spec 13](../../specs/13_CLI.md) §4.5, §5; [Spec 12](../../specs/12_OPTIMIZATION_AND_SNAPSHOTS.md) §5.
Common rules: [01_conventions.md](01_conventions.md). Tags: **[spec]** / **[proposed]**
([legend](README.md#2-legend)). Numbers are illustrative.

Every `backtest`, `compare` and `optimize` run is stored as an immutable snapshot in the SQLite file
`--database` (default `./alpha.sqlite3`). `runs` reads and manages them. These commands never run
an alpha.

## 1. Store facts the commands rely on

| Fact | Detail |
|---|---|
| Kinds | `backtest`, `optimize`, `compare` |
| A backtest | One run with one step (`idx = 0`). A comparison: one run, one step, artifacts for variants `raw`, `managed`, `benchmark`. |
| Id | 16 random hex characters; any unique prefix of 4 or more is accepted. Unknown or ambiguous: `StoreError` -> `STORE_ERROR`. |
| Artifacts | Per step (top `--top-k-artifacts` steps for an optimization): `equity`, `trades`, `positions`, `result`; variants `main`, `train`, `test`, `raw`, `managed`, `benchmark`. Stored as `parquet+zstd` or `json`. |
| Database from another version | A prototype-format database is refused with `STORE_ERROR` telling the user to move or delete the file. A database with a newer schema than the code is also `STORE_ERROR`. |
| Missing database file | `runs list` on a missing file prints an empty list (the store creates and migrates the file on open); it is not an error. |
| Concurrency | WAL mode: `runs list` works while another command writes. |

All four commands are single-shot and fast; none supports `--ndjson`.

---

## 2. `vth runs list`

**Purpose.** List stored runs, newest first.

### 2.1 Flags

| Flag | Default | Meaning |
|---|---|---|
| `--alpha TEXT` | none | Case-sensitive **substring** of the alpha name. |
| `--profile ID` | none | Exact profile id. |
| `--kind KIND` | none | `backtest`, `optimize` or `compare`. Anything else is `CONFIG_ERROR`. |
| `--since DATE` | none | Runs created at or after this date/datetime (UTC). |
| `--sort KEY` | `created` | `created`, `alpha`, `dataset`, `profile`, `duration_ms`, or a figure of the run: `total_return`, `sharpe_ratio`, `max_drawdown`, `trades`. Largest first. A run without the figure is last in both directions, and equal figures go newest first. Any other key sorts by `created`. |
| `--asc` | off | Smallest or oldest first: `--sort max_drawdown --asc` starts at the deepest drawdown (-0.30 before -0.10). |
| `--page N` | `1` | 1-based page number. |
| `--page-size N` | `20` | Items per page (1 to 200 **[proposed upper bound]**). |

Library call: `SnapshotStore.list_runs(alpha=, profile=, kind=, since=, page=, page_size=)` returns a
`Page` (`items`, `page`, `page_size`, `total`).

### 2.2 Markdown

```markdown
## Runs

| Id | Kind | Created | Alpha | Profile | Combinations | Objective | Best | Checked |
|---|---|---|---|---|---:|---|---:|---|
| 3fa2c81e0b7d4a66 | optimize | 2025-07-01T09:12:44Z | trend_atr | binance_spot | 60 | sharpe_ratio | 1.21 | true |
| b19c04d27e5a8f31 | compare | 2025-07-01T08:55:02Z | sample_momentum | binance_spot | 1 | - | - | true |
| 7e03a9c5d1f24b88 | backtest | 2025-06-30T17:20:10Z | sample_momentum | binance_spot | 1 | - | - | true |

Page 1 of 1 (3 items).
```

- `Best` is `best_objective` formatted like the objective's metric ([01 §10.2](01_conventions.md#102-number-and-value-formats)); `-` for runs without an objective.
- Empty result: the heading, then the line `No runs found.` **[proposed]**.
- More pages: `Page 1 of 3 (57 items). Next page: vth runs list --page 2` (the command repeats the filters given).

### 2.3 JSON (`vt.runs.list.v1`)

```json
{
  "ok": true,
  "schema": "vt.runs.list.v1",
  "data": {
    "page": 1,
    "page_size": 20,
    "total": 3,
    "items": [
      {
        "id": "3fa2c81e0b7d4a66", "kind": "optimize", "created_at": "2025-07-01T09:12:44Z",
        "alpha": "trend_atr", "profile": "binance_spot", "combinations": 60,
        "objective": "sharpe_ratio", "best_objective": 1.21, "checked": true
      }
    ]
  }
}
```

`best_objective` is the training-period objective value of the rank-1 step, `null` for kinds without
an objective. `checked` is true when the prefix pre-check ran and passed.

### 2.4 Examples

```bash
vth runs list
vth runs list --alpha trend_atr --page 1 --page-size 10
vth runs list --sort sharpe_ratio --page-size 10
vth runs list --kind optimize --since 2025-06-01 --json | jq '.data.items[].id'
```

---

## 3. `vth runs show ID`

**Purpose.** Show one run's metadata and its ranked steps, with ordering and paging.

### 3.1 Arguments and flags

| Argument / flag | Default | Meaning |
|---|---|---|
| `ID` | required | Run id or unique prefix (at least 4 characters). |
| `--order-by COLUMN` | `rank` | A step column: `rank`, `idx`, `seconds`, `sharpe_ratio`, `sortino_ratio`, `calmar_ratio`, `cagr`, `total_return`, `annual_volatility`, `max_drawdown`, `win_rate`, `profit_factor`, `trades`, `turnover`, `fee_rate`, `test_sharpe_ratio`, `test_cagr`, `test_total_return`, `test_max_drawdown`, `test_trades`. Any other value is `CONFIG_ERROR` listing these (the store checks the name against this fixed list and never interpolates user text into SQL). |
| `--desc` | off | Descending order. |
| `--min-trades N` | none | Only steps with at least `N` trades. |
| `--eligible-only` | off | Only eligible steps. |
| `--page N`, `--page-size N` | `1`, `20` | Paging of the steps. |
| `--with-curve` | off | Include the best step's equity curve (the rank-1 step, variant `main`, else `train`). |

Library call: `get_run(id)` and `list_steps(id, order_by=, descending=, min_trades=, eligible_only=, page=, page_size=)`.
If the artifacts of the best step are not stored, `equity_curve` is `null` and a notice is printed
**[proposed]**.

### 3.2 Markdown

```markdown
## Run 3fa2c81e0b7d4a66

| Field | Value |
|---|---|
| Kind | optimize |
| Created | 2025-07-01T09:12:44Z |
| Alpha | trend_atr (source sha 5d1c...) |
| Profile | binance_spot |
| Data | data/sample_crypto_panel.parquet (vt1:9c1f0e5ab27d..., 8 symbols, 1h) |
| Data range | 2025-01-01T01:00:00Z to 2025-06-30T00:00:00Z |
| Engine version | 0.1.0 |
| Objective | sharpe_ratio |
| Split at | 2025-05-08T01:00:00Z |
| Combinations | 60 |
| Checked | true |
| Unsafe imports | false |
| Seconds | 41.2 |
| Note | - |

### Steps

| Rank | Idx | Params | Eligible | Trades | Sharpe | CAGR | Max DD | Test Sharpe | Test CAGR | Test Max DD |
|---:|---:|---|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | 17 | fast_span=8, slow_span=20, atr_period=14 | true | 142 | 1.21 | +14.20% | -9.80% | 0.44 | +4.10% | -12.30% |
| 2 | 23 | fast_span=10, slow_span=30, atr_period=14 | true | 118 | 1.15 | +13.00% | -10.40% | 0.61 | +5.90% | -10.10% |

Page 1 of 3 (60 steps). Next page: vth runs show 3fa2 --page 2
```

- For `backtest` and `compare` runs (one step) the document also prints a `### Metrics` table for that
  step ([02 §2.4](02_run_commands.md#24-markdown-output)) **[proposed]**.
- If the run has `overfit_json`, an `### Overfitting indicators` table and the warning block follow the steps table (as in `optimize`).
- A step with an error prints `error: <message>` in the `Params` cell, and `-` in the numeric cells.
- A run without a split omits the three `Test` columns.
- `--with-curve` adds a `### Equity curve (rank 1)` table `| Time | Equity | Drawdown |`, limited to 500 rows
  (evenly spaced, first and last included).

### 3.3 JSON (`vt.runs.show.v1`)

```json
{
  "ok": true,
  "schema": "vt.runs.show.v1",
  "data": {
    "run": {
      "id": "3fa2c81e0b7d4a66", "kind": "optimize", "created_at": "2025-07-01T09:12:44Z",
      "alpha": "trend_atr", "alpha_source_sha": "5d1c0b...", "profile": "binance_spot",
      "data_path": "data/sample_crypto_panel.parquet", "data_fingerprint": "vt1:9c1f0e5ab27d...",
      "data_start": "2025-01-01T01:00:00Z", "data_end": "2025-06-30T00:00:00Z",
      "symbols": 8, "bar_interval": "1h", "engine_version": "0.1.0", "config_hash": "e2a4...",
      "config": {}, "objective": "sharpe_ratio", "combinations": 60,
      "split_at": "2025-05-08T01:00:00Z", "overfit": {"rank_correlation": 0.18, "warning": "..."},
      "checked": true, "unsafe_imports": false, "seconds": 41.2, "note": null
    },
    "page": 1, "page_size": 20, "total": 60,
    "steps": [
      {"rank": 1, "idx": 17, "params": {"fast_span": 8, "slow_span": 20, "atr_period": 14},
       "eligible": true, "error": null,
       "metrics": {"sharpe_ratio": 1.21, "trades": 142}, "test_metrics": {"sharpe_ratio": 0.44, "trades": 51}}
    ],
    "equity_curve": null
  }
}
```

The `run` object mirrors the `runs` table ([Spec 12](../../specs/12_OPTIMIZATION_AND_SNAPSHOTS.md) §5.3) with
JSON-parsed columns: `alpha_name` is exposed as `alpha`, `profile_id` as `profile`, `config_json` as
`config` (object), `overfit_json` as `overfit` (object or `null`), integers `checked`/`unsafe_imports`
as booleans **[proposed field mapping]**. `metrics` and `test_metrics` are the parsed
`metrics_json`/`test_metrics_json`. `equity_curve` is present as `null` unless `--with-curve`; with
it, it is a list of `[datetime, equity, drawdown]`.

`run.end_zone` says whether the zone of the end of the period is known. It is worked out at each read; no
stored run changes.

| `end_zone` | When |
|---|---|
| `"known"` | The run succeeded, and the end it was stored with has an offset. Every new run with an end stores its instant, `2024-04-01T00:00:00Z` for `--to 2024-03-31`. |
| `"unknown"` | The run succeeded, and that end has no offset: the computer that made the run set the zone. Its result stays as it is, the text has the line `end_zone  unknown`, and the same command runs once more. |
| `null` | No end was given, the run did not succeed, or its kind has no period (a book, a strategy fit, a holdout look). |

### 3.4 Examples

```bash
vth runs show 3fa2
vth runs show 3fa2 --order-by test_sharpe_ratio --desc --min-trades 30
vth runs show 3fa2 --eligible-only --page 2 --json
```

---

## 4. `vth runs export ID`

**Purpose.** Write one stored artifact (equity, trades, positions or the result document) to a file
or stdout, for analysis outside the CLI.

### 4.1 Flags

| Flag | Default | Meaning |
|---|---|---|
| `ID` | required | Run id or unique prefix. |
| `--what equity\|trades\|positions\|result` | `equity` **[proposed default]** | Artifact type. |
| `--step RANK` | `1` | Which step, by **rank** (a backtest has rank 1 only). |
| `--variant main\|train\|test\|raw\|managed\|benchmark` | `main`, else `train` **[proposed]** | Artifact variant. A variant that does not exist for the run is `STORE_ERROR` listing the ones that do. |
| `--format parquet\|csv\|json` | inferred from `-o`, else `csv` **[proposed]** | Output format. `result` is JSON only. |
| `-o, --output FILE` | stdout for `csv` and `json` | Destination file. **Required** for `parquet` (binary data is never written to stdout). |

Steps whose artifacts were not stored (outside `--top-k-artifacts`) give `STORE_ERROR` explaining
that the step has no stored artifacts and how to rerun with `--top-k-artifacts`.

### 4.2 Behaviour and output **[proposed where noted]**

| Destination | stdout | stderr |
|---|---|---|
| `-o FILE` | The usual result document: Markdown summary, or `vt.runs.export.v1` with `--json` | notices |
| No `-o`, `--format csv` | **Only the CSV text** (header row, one row per record). Datetimes ISO 8601 UTC, nulls empty. This is data, not a Markdown document. | notices |
| No `-o`, `--format json` | The `vt.runs.export.v1` envelope with `data.records` filled (a list of row objects) | notices |

The file is written atomically (temporary file in the target directory, then rename). An existing
file is replaced. Columns (from [Spec 10](../../specs/10_BACKTEST_ENGINE.md) §6):

| `--what` | Columns |
|---|---|
| `equity` | `datetime, cash, positions_value, equity, drawdown, gross_exposure, net_exposure` |
| `trades` | `datetime, symbol, side, qty, price, value, fee, pnl, reason` |
| `positions` | `datetime, symbol, raw_weight, target_weight, price, price_time, rule` |
| `result` | The stored `result.json` document |

Markdown with `-o`:

```markdown
## Export

| Field | Value |
|---|---|
| Run | 3fa2c81e0b7d4a66 |
| Artifact | equity (step 1, variant test) |
| Format | parquet |
| Rows | 1320 |
| Output | equity.parquet |
| Size | 48,211 bytes |
```

JSON with `-o` (`vt.runs.export.v1`) **[proposed schema]**:

```json
{"ok": true, "schema": "vt.runs.export.v1",
 "data": {"run_id": "3fa2c81e0b7d4a66", "what": "equity", "step": 1, "variant": "test",
          "format": "parquet", "rows": 1320, "output": "equity.parquet", "bytes": 48211,
          "columns": ["datetime", "cash", "positions_value", "equity", "drawdown", "gross_exposure", "net_exposure"],
          "records": null}}
```

`records` is `null` when written to a file and the list of row objects when printed to stdout.

### 4.3 Examples

```bash
vth runs export 3fa2 --what equity --step 1 --variant test -o equity.parquet
vth runs export 3fa2 --what trades --format csv > trades.csv
vth runs export b19c --what equity --variant raw --format json | jq '.data.records | length'
vth runs export 7e03 --what result --format json -o result.json
```

---

## 5. `vth runs delete ID`

**Purpose.** Remove one run with its steps and artifacts. The only destructive command; rows are
never otherwise updated or deleted.

| Flag | Default | Meaning |
|---|---|---|
| `ID` | required | Run id or unique prefix. |
| `--yes` | off | Skip the confirmation prompt. |

Behaviour:

1. Resolve the id (`STORE_ERROR` if unknown or ambiguous) and **look at the target first**: show the
   run's id, kind, alpha and creation time.
2. In a terminal without `--yes`: prompt `Delete run 3fa2c81e0b7d4a66 (optimize, trend_atr)? [y/N]`;
   anything but `y` or `yes` exits with code 4 after printing `Aborted.` on stderr **[proposed exit
   code; the spec says only that the command may prompt]**. Without a terminal and without `--yes`:
   `CONFIG_ERROR` ("pass --yes").
3. `store.delete_run(id)`.

Markdown:

```markdown
## Deleted run 3fa2c81e0b7d4a66

| Field | Value |
|---|---|
| Kind | optimize |
| Alpha | trend_atr |
```

JSON (`vt.runs.delete.v1`, **[proposed schema]**):

```json
{"ok": true, "schema": "vt.runs.delete.v1", "data": {"id": "3fa2c81e0b7d4a66", "deleted": true}}
```

Example: `vth runs delete 3fa2 --yes`.

## 6. Tests

In-process `vt_cli::run` tests with a temporary database: list on an empty store; paging boundaries;
`--order-by` with an unknown column; an ambiguous prefix and an unknown id; `show` for each kind;
`export` of every `--what` in `csv`, `json`, `parquet`; delete with and without `--yes`; a `--json`
test per schema file; an error test per row of the error tables. Golden Markdown for list and show.
