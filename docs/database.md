# Snapshot Database and Smoke Data

The CLI stores every `backtest`, `compare` and `optimize` run in one SQLite file, `./alpha.sqlite3`
(`--database` / `VT_DATABASE`). This page covers the schema, how to apply it, and the **synthetic smoke
data** that lets UI work proceed while the backend CLI is still being built.

Authority: [Spec 12](../specs/12_OPTIMIZATION_AND_SNAPSHOTS.md) §5. CLI commands that read it:
[`pbt runs`](cli/03_runs.md) and the `backtest`/`optimize` commands ([02](cli/02_run_commands.md)).

## 1. Files

| File | Purpose |
|---|---|
| `crates/vt-io/migrations/0001_init.sql` | The schema: Spec 12 §5.3, unchanged. Future changes are new numbered files (`0002_...sql`); applied files are never edited. |
| `scripts/seed_smoke_data.py` | Applies the migrations and inserts smoke data. Standard library only; uses Polars, if importable, to write real `parquet+zstd` artifacts. |
| `alpha.sqlite3` | The database. Git-ignored (`*.sqlite3`), so it is recreated with the script, not committed. |

## 2. Tables

```
runs 1 ──< run_steps          (run_id, idx)       one row per parameter combination
  │
  └────< run_artifacts        (run_id, params_hash, variant, artifact_type)
```

`run_steps.params_hash` links a step to its artifacts. Deleting a run cascades to both child tables
(`PRAGMA foreign_keys = ON` is required on every connection).

### `runs`

| Column | Type | Meaning |
|---|---|---|
| `id` | TEXT PK | 16 hex characters; any unique prefix of 4+ is accepted by the CLI |
| `kind` | TEXT | `backtest`, `optimize` or `compare` (CHECK) |
| `created_at` | TEXT | ISO 8601 UTC |
| `alpha_name`, `alpha_source_sha` | TEXT | Alpha and sha256 of its source file |
| `profile_id` | TEXT | Market profile id |
| `data_path`, `data_fingerprint`, `data_start`, `data_end`, `symbols`, `bar_interval` | | The panel that was used |
| `engine_version` | TEXT | `vector_trading.__version__` |
| `config_hash`, `config_json` | TEXT | sha256 of, and the canonical JSON of, everything that defines the run (reuse key) |
| `objective` | TEXT | Metric key; NULL for `backtest`/`compare` |
| `combinations` | INTEGER | Parameter sets tried (1 for a backtest) |
| `split_at` | TEXT | First test bar; NULL when not split |
| `best_params_hash` | TEXT | `params_hash` of the rank-1 step (optimize) |
| `overfit_json` | TEXT | Overfitting indicators; NULL when not an optimization or not split |
| `checked`, `unsafe_imports` | INTEGER | 0/1 flags |
| `seconds`, `note` | | Duration and free text |

### `run_steps`

One per parameter combination (a backtest has `idx = 0`). Columns: `run_id`, `idx`, `params_hash`
(first 16 hex of sha256 of the canonical params JSON), `params_json`, `error`, `eligible`, `rank` (1 =
best, NULL on error), `seconds`; **ranking-period** metric columns (`sharpe_ratio`, `sortino_ratio`,
`calmar_ratio`, `cagr`, `total_return`, `annual_volatility`, `max_drawdown`, `win_rate`,
`profit_factor`, `trades`, `turnover`, `fee_rate`) plus `metrics_json` (the full dictionary); and
**test-period** columns (`test_sharpe_ratio`, `test_cagr`, `test_total_return`, `test_max_drawdown`,
`test_trades`, `test_metrics_json`), all NULL without a split. `UNIQUE (run_id, params_hash)`.

### `run_artifacts`

`variant` is `main` (single backtest), `train`/`test` (optimization steps), or `raw`/`managed`/`benchmark`
(comparison). `artifact_type` is `equity`, `trades`, `positions` or `result`. `format` is
`parquet+zstd` (tables) or `json` (`result`). Columns of each table are listed in
[03_runs.md §4.2](cli/03_runs.md#42-behaviour-and-output-proposed-where-noted).

### How the columns become CLI output

| CLI field | Source |
|---|---|
| `vt.runs.list.v1` item `alpha`, `profile` | `runs.alpha_name`, `runs.profile_id` |
| `best_objective` | the rank-1 step's objective column (for example `run_steps.sharpe_ratio`) |
| `vt.runs.show.v1` `run.config` / `run.overfit` | `json.loads(config_json)` / `json.loads(overfit_json)` |
| a step's `metrics` / `test_metrics` | `json.loads(metrics_json)` / `json.loads(test_metrics_json)` |
| `checked`, `unsafe_imports` | `bool(...)` of the integer |

## 3. Apply the schema

```bash
python scripts/seed_smoke_data.py --schema-only          # creates or upgrades ./alpha.sqlite3
python scripts/seed_smoke_data.py --db other.sqlite3 --schema-only
```

The script applies `NNNN_*.sql` files in order, records each in `schema_migrations`, sets WAL mode, and
is idempotent. It refuses a file that has tables but no `schema_migrations` table (a prototype-format
database, [Spec 12](../specs/12_OPTIMIZATION_AND_SNAPSHOTS.md) §5.5): move or delete such a file first.
The store (crate `vt-io`) does the same on open (task OPT-01) and embeds the `.sql` files in the binary,
so no package data is needed.

## 4. Smoke data

```bash
python scripts/seed_smoke_data.py            # schema + smoke data (refuses if already seeded)
python scripts/seed_smoke_data.py --reset    # remove earlier smoke runs, then reseed
python scripts/seed_smoke_data.py --purge    # remove smoke runs only
python scripts/seed_smoke_data.py --format json   # artifacts as JSON, when Polars is not installed
```

Run it with an interpreter that has Polars (for example the project venv) to get real
`parquet+zstd` artifacts; without Polars use `--format json` (`{"columns": [...], "rows": [[...]]}`).
The result is deterministic (seed 7); only `schema_migrations.applied_at` varies.

**Read this before using the numbers.** All data is **synthetic**. It was generated by the seed script,
not by the backtest engine. The equity curves, trades and metrics are internally plausible (metrics are
computed from the seeded equity and trades with the definitions of
[Spec 10](../specs/10_BACKTEST_ENGINE.md) §5, and `equity = cash + positions_value` holds on every
row) but trades and equity are only loosely tied, and nothing here says anything about any strategy.
Every seeded run has a note that starts with `[smoke] `, so `--purge` removes exactly these rows and real
runs are never touched. The referenced data files (`data/sample_crypto_panel.parquet`, hourly, and
`data/sample_crypto_daily.parquet`, daily) use fictional symbols `SYM01USDT`...; the daily file is
a label only and does not exist yet. Datasets are **files**, not database rows, so the Datasets page
needs `pbt data list` or a mock.

### What is seeded

13 runs, 109 steps, 102 artifacts (about 4 MB). The mix covers each state a page must render:

| Run id | Kind | Alpha | Bars | Steps | `checked` | `unsafe` | Shows |
|---|---|---|---|---|---:|---:|---|
| `0797b4c6739b9812` | backtest | sample_momentum | 1h | 1 | 1 | 0 | baseline defaults |
| `9fb6063b021f35fe` | optimize | trend_atr | 1h | 60 | 1 | 0 | split; 52 eligible; **overfitting warning**; top 5 steps have train/test curves |
| `6842d53a30c9d6c3` | backtest | sample_momentum | 1h | 1 | 1 | 0 | `lookback=25` |
| `5f44d1ef27306b49` | compare | sample_momentum | 1h | 1 | 1 | 0 | variants `raw`, `managed`, `benchmark` |
| `3cec9b60c09bd1e6` | backtest | trend_atr | 1d | 1 | 1 | 0 | daily bars |
| `619069838909c8fb` | optimize | cs_momentum | 1d | 24 | 1 | 0 | split; 22 eligible; **no warning** (ranking carries over) |
| `4cc0c7d9f09fa643` | backtest | cs_momentum | 1d | 1 | 1 | 0 | stops and a drawdown breaker: `events` present |
| `cb54e92e665bbc32` | backtest | liquidity_reversal | 1h | 1 | 1 | 0 | profile `binance_spot_longshort`, shorts, `BALANCE` rule |
| `31519100c149f1d9` | compare | cs_momentum | 1d | 1 | 1 | 0 | second comparison |
| `29d8d7564650dee2` | backtest | iqr_breakout | 1d | 1 | **0** | 0 | `--no-check`: `checked = false`, negative return |
| `42a39b24d423d8f7` | optimize | sample_momentum | 1d | 15 | 1 | 0 | **no split** ("in-sample only"), `split_at`/`overfit_json`/test columns NULL; one step with an **error** and `rank` NULL |
| `1ec398c1c264a190` | backtest | quantile_reversion | 1d | 1 | 1 | **1** | few trades, `unsafe_imports = true` |
| `43d9913ea5460ce2` | backtest | sample_momentum | 1h | 1 | 1 | 0 | 15-day period: ratio metrics are **NULL** ("too short") |

Also covered: optimize steps that are **ineligible** (too few trades, ranked after the eligible ones),
rows with `rank` beyond one page (60 steps), runs spread over a month of `created_at` values for
sorting and the `--since` filter, two profiles, two bar intervals, and artifacts in every variant and type.
The runs are created between `2025-06-24` and `2025-07-01`.

## 5. Queries the UI and the CLI need

```sql
-- runs list (filters: alpha substring, profile, kind, since), newest first, paged
SELECT r.id, r.kind, r.created_at, r.alpha_name, r.profile_id, r.combinations, r.objective,
       (SELECT s.sharpe_ratio FROM run_steps s WHERE s.run_id = r.id AND s.rank = 1) AS best_objective,
       r.checked
FROM runs r
WHERE r.alpha_name LIKE '%' || :alpha || '%'
ORDER BY r.created_at DESC
LIMIT :page_size OFFSET (:page - 1) * :page_size;

-- unique run-id prefix (at least 4 characters; more than one row means ambiguous)
SELECT id FROM runs WHERE id LIKE :prefix || '%';

-- steps of a run, ordered by a column from the fixed allow-list (never interpolate user text)
SELECT * FROM run_steps WHERE run_id = :id AND eligible = 1 AND trades >= :min_trades
ORDER BY rank LIMIT :page_size OFFSET (:page - 1) * :page_size;

-- artifacts of the best step
SELECT variant, artifact_type, format, length(blob) AS bytes
FROM run_artifacts WHERE run_id = :id AND params_hash = :params_hash;

-- reuse lookup before running
SELECT id FROM runs WHERE config_hash = :hash;
```

`order_by` must be checked against the column list in
[03_runs.md §3.1](cli/03_runs.md#31-arguments-and-flags); the store never builds SQL from user text.

Reading a `parquet+zstd` artifact (for example with Polars):

```python
import io, sqlite3, polars as pl

con = sqlite3.connect("alpha.sqlite3")
blob = con.execute(
    "SELECT blob FROM run_artifacts WHERE run_id = ? AND variant = 'main' AND artifact_type = 'equity'",
    ("0797b4c6739b9812",)).fetchone()[0]
equity = pl.read_parquet(io.BytesIO(blob))
```

`result` artifacts are JSON documents shaped like `vt.backtest.v1` (without `run_id` and `reused`),
plus `config`, `risk`, `engine_version` and `data_fingerprint`; their `equity_curve` holds at most 500
points.

## 6. Handing over to the real implementation

The backend task `OPT-01` and its follow-ups (`SnapshotStore`, [Spec 12](../specs/12_OPTIMIZATION_AND_SNAPSHOTS.md) §5.4)
must read and write exactly this schema. Once `pbt backtest` and `pbt optimize` work, run
`python scripts/seed_smoke_data.py --purge` and let real runs replace the smoke data. If the schema has
to change, add `0002_*.sql`; do not edit `0001_init.sql`.
