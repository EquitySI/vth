# Spec 12: Parameter Optimization and the Snapshot Store

| | |
|---|---|
| **Status** | Ready |
| **Milestone** | Snapshot store for single backtests in M1. Optimization and train/test split in M3. |
| **Owner lane** | OPT |
| **Code** | Rust only: `crates/vt-core/src/optimize/` (grid, constraint, split, rank, overfit), `crates/vt-app/src/optimize/runner.rs`, `crates/vt-io/src/store/`, `crates/vt-cli/src/commands/{optimize,runs}.rs` |
| **Depends on** | [10 Backtest](10_BACKTEST_ENGINE.md), [11 Registry](11_ALPHA_REGISTRY_AND_PLAYBOOK.md) |

---

> **Language.** All of it is Rust: grid, constraint, split, ranking, overfitting indicators, the
> sweep runner (which calls the alpha through the host seam and runs the ledger) and the store
> (bundled SQLite through `rusqlite`). See [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md).

## 1. Principles

1. **Parameters are defined once**, in the alpha's function signature. Search grids are supplied
   when an experiment is launched (command line, YAML file, Python call), never inside the strategy
   file.
2. **Every run is recorded** as an immutable snapshot with enough information to reproduce it:
   alpha source hash, parameters, profile, configuration, data fingerprint and engine version.
3. **In-sample results are never shown alone.** By default the optimizer ranks on a training period
   and reports the same metrics on a held-out test period next to them.

## 2. Search grid

### 2.1 Syntax

| Form | Example | Expands to |
|---|---|---|
| List | `fast_span=[8,10,12]` | 8, 10, 12 |
| Inclusive range with step | `fast_span=8..16:2` | 8, 10, 12, 14, 16 |
| Float range | `k=1.5..2.5:0.5` | 1.5, 2.0, 2.5 |
| Single value | `atr_period=14` | 14 |
| Booleans and strings | `use_filter=[true,false]`, `benchmark=[equal_weight,none]` | as written |

Values are converted to the type declared in the alpha's signature. A name that is not a parameter
of the alpha raises `ConfigError` listing the valid names. Parameters not mentioned keep their
defaults.

### 2.2 Constraint

A boolean expression over parameter names, for example `fast_span < slow_span and slow_span - fast_span >= 10`.

It is evaluated by a small hand-written parser and evaluator in Rust (`optimize/constraint.rs`) that
accepts only: parameter names, numeric and string literals, `+ - * / // %`, comparisons, `and`, `or`,
`not`, and parentheses. Function calls, attribute access and subscripts are rejected with
`ConfigError`. No general expression engine, no Python `eval`.

In the Python API a callable may be passed instead: `constraint=lambda p: p["fast_span"] < p["slow_span"]`
(a user Python function, applied after the Rust expansion).

### 2.3 Expansion (`optimize/grid.py`)

```python
def parse_grid_spec(spec: str) -> tuple[str, list]: ...
def expand_grid(grid: Mapping[str, Sequence], constraint=None) -> list[dict]: ...
```

- Cartesian product in the order the parameters appear in the alpha's signature, so step indexes
  are stable.
- Combinations failing the constraint are removed.
- If the number of combinations exceeds `max_combos` (default 5,000) the command stops with a
  `ConfigError` that states the count. The user raises `--max-combos` deliberately.

### 2.4 Experiment file

```yaml
# experiments/trend_atr_sweep.yaml
alpha: trend_atr
profile: binance_spot
data: data/sample_crypto_panel.parquet
objective: sharpe_ratio
min_trades: 20
test_frac: 0.3
grid:
  fast_span: [8, 10, 12, 15]
  slow_span: [20, 25, 30, 40, 50]
  atr_period: [10, 14, 20]
constraint: "fast_span < slow_span"
backtest:
  initial_cash: 1000000000
  slippage_bps: 5
risk:
  max_gross_leverage: 1.0
```

Command-line flags override values from the file. Unknown keys are rejected.

## 3. Train/test split (`crates/vt-core/src/optimize/split.rs`)

| Option | Meaning |
|---|---|
| `test_frac` (default `0.3`) | The last 30% of bar times form the test period |
| `test_start` | A date; overrides `test_frac` |
| `no_split` | Use the whole period for ranking. The output is then labelled "in-sample only" in every table and JSON document. |

Procedure per parameter combination:

1. Evaluate the alpha once on the whole panel (indicators are warm at the split).
2. Run the ledger on the training period (`start` to the split) with fresh initial cash.
3. Run the ledger on the test period (the split to `end`) with fresh initial cash.
4. Store both metric sets.

Ranking uses **training** metrics only. Test metrics are reported, never used to choose.

### 3.1 Overfitting indicators

Reported once per optimization run:

| Field | Definition |
|---|---|
| `combinations` | How many parameter sets were tried. More trials make a lucky winner more likely. |
| `rank_correlation` | Spearman correlation between the train and test values of the objective across eligible steps. Near zero means the ranking does not carry over. |
| `best_train`, `best_test` | Objective of the top-ranked step in each period |
| `test_percentile_of_best` | Where the top-ranked step's test objective sits among all steps' test objectives |
| `warning` | Text shown when `rank_correlation < 0.2` or `best_test < 0.5 * best_train`: "Ranking does not hold out of sample; treat the best parameters as untrustworthy." |

More advanced methods (walk-forward, deflated Sharpe ratio, combinatorial cross-validation) are
backlog items (`OPT-12`).

## 4. Runner (`optimize/runner.py`)

```python
def optimize(
    data, alpha, grid, *,
    constraint=None, profile="binance_spot",
    config: BacktestConfig | None = None, risk: RiskConfig | None = None,
    objective="sharpe_ratio", min_trades=10,
    test_frac=0.3, test_start=None, no_split=False,
    max_combos=5000, top_k_artifacts=5, jobs=1,
    progress: Callable[[int, int, dict], None] | None = None,
) -> OptimizationResult: ...
```

| Topic | Rule |
|---|---|
| Objective | Any metric key from [Spec 10](10_BACKTEST_ENGINE.md), section 5. Larger is better for all of them (`max_drawdown` is negative, so larger means shallower). |
| Eligibility | A step with fewer than `min_trades` fills in the training period, or with a `null` objective, is `eligible = false` and ranked after all eligible steps. |
| Ties | Broken by step index, so ranking is deterministic. |
| Errors | An exception inside one combination is caught, stored in the step's `error` field, and the sweep continues. |
| Pre-check | The prefix pre-check runs for the first combination and for the best-ranked one, not for all. |
| Parallelism | `jobs > 1` uses a pool of **threads**: each evaluates the alpha (the Python bytecode holds the GIL; every `Series` method releases it) and runs the ledger (no GIL). No processes, so no re-import of strategy files. Results are identical to `jobs = 1` and ordered by step index ([D-44](24_DECISIONS_AND_OPEN_QUESTIONS.md)). Scaling is limited by the share of time spent in Python bytecode ([R-18](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| Artifacts | Equity and trades are stored for the top `top_k_artifacts` steps (both periods). |
| Progress | The callback receives `(done, total, step_summary)`. The CLI turns it into a progress bar or NDJSON events. |

`OptimizationResult` has `steps` (list of step records), `best`, `overfit` (section 3.1),
`ranking_table()`, `to_dict()`.

## 5. Snapshot store (`store/snapshots.py`)

### 5.1 Design

- One SQLite file, by default `./alpha.sqlite3`. Opened in WAL mode so a reader (for example the
  web UI) can list runs while the CLI writes.
- A run and all its steps and artifacts are written in **one transaction** when the run finishes.
  A crashed run leaves nothing behind.
- Rows are never updated. The only destructive operation is `delete_run`, called by an explicit
  user command.
- The schema is created and upgraded by numbered SQL files in `crates/vt-io/migrations/`. On open, missing
  migrations are applied in order. A database with a newer schema than the code raises `StoreError`.

### 5.2 Identity and reproducibility

| Field | Definition |
|---|---|
| `id` | 16 random hex characters. Any unique prefix of at least 4 characters is accepted wherever a run id is expected. |
| `config_hash` | sha256 of the canonical JSON of: alpha name, alpha source sha, parameters or grid, constraint, profile dict, `BacktestConfig`, `RiskConfig`, split settings, data fingerprint, engine version |
| `data_fingerprint` | `"vt1:" + sha256(...)` of the file content (files up to 256 MB) or of size plus first and last 64 MB (larger files); see `data/fingerprint.py` |
| `engine_version` | `vector_trading.__version__` |

Reuse: before running, `pbt backtest` and `pbt optimize` look up `config_hash`. If a run with the
same hash exists, the stored result is printed with a notice (`reused run 3fa2...`) and nothing is
recomputed. `--rerun` forces a new run.

### 5.3 Schema (`crates/vt-io/migrations/0001_init.sql`)

```sql
CREATE TABLE schema_migrations (
    version     INTEGER PRIMARY KEY,
    applied_at  TEXT NOT NULL
);

CREATE TABLE runs (
    id                TEXT PRIMARY KEY,
    kind              TEXT NOT NULL CHECK (kind IN ('backtest','optimize','compare')),
    created_at        TEXT NOT NULL,          -- ISO-8601 UTC
    alpha_name        TEXT NOT NULL,
    alpha_source_sha  TEXT NOT NULL,
    profile_id        TEXT NOT NULL,
    data_path         TEXT NOT NULL,
    data_fingerprint  TEXT NOT NULL,
    data_start        TEXT NOT NULL,
    data_end          TEXT NOT NULL,
    symbols           INTEGER NOT NULL,
    bar_interval      TEXT NOT NULL,
    engine_version    TEXT NOT NULL,
    config_hash       TEXT NOT NULL,
    config_json       TEXT NOT NULL,          -- everything that went into config_hash
    objective         TEXT,                   -- NULL for kind = 'backtest'
    combinations      INTEGER NOT NULL DEFAULT 1,
    split_at          TEXT,                   -- first test bar; NULL when not split
    best_params_hash  TEXT,
    overfit_json      TEXT,                   -- section 3.1; NULL when not an optimization
    checked           INTEGER NOT NULL,       -- 1 if the prefix pre-check ran and passed
    unsafe_imports    INTEGER NOT NULL DEFAULT 0,
    seconds           REAL NOT NULL,
    note              TEXT
);

CREATE TABLE run_steps (
    run_id            TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    idx               INTEGER NOT NULL,
    params_hash       TEXT NOT NULL,          -- first 16 hex of sha256(canonical params JSON)
    params_json       TEXT NOT NULL,
    error             TEXT,
    eligible          INTEGER NOT NULL DEFAULT 1,
    rank              INTEGER,                -- 1 = best; NULL when error
    seconds           REAL NOT NULL,
    -- ranking period (training period, or the full period when not split)
    sharpe_ratio REAL, sortino_ratio REAL, calmar_ratio REAL, cagr REAL, total_return REAL,
    annual_volatility REAL, max_drawdown REAL, win_rate REAL, profit_factor REAL,
    trades INTEGER, turnover REAL, fee_rate REAL,
    metrics_json      TEXT NOT NULL,          -- full metric dict of the ranking period
    -- test period (NULL when not split)
    test_sharpe_ratio REAL, test_cagr REAL, test_total_return REAL, test_max_drawdown REAL,
    test_trades INTEGER,
    test_metrics_json TEXT,
    PRIMARY KEY (run_id, idx),
    UNIQUE (run_id, params_hash)
);

CREATE TABLE run_artifacts (
    run_id        TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    params_hash   TEXT NOT NULL,
    variant       TEXT NOT NULL,              -- 'main' | 'train' | 'test' | 'raw' | 'managed' | 'benchmark'
    artifact_type TEXT NOT NULL,              -- 'equity' | 'trades' | 'positions' | 'result'
    format        TEXT NOT NULL,              -- 'parquet+zstd' | 'json'
    blob          BLOB NOT NULL,
    PRIMARY KEY (run_id, params_hash, variant, artifact_type)
);

CREATE INDEX idx_runs_alpha_created ON runs(alpha_name, created_at);
CREATE INDEX idx_runs_config_hash   ON runs(config_hash);
CREATE INDEX idx_steps_run_rank     ON run_steps(run_id, rank);
```

A single backtest is stored as a run with one step (`idx = 0`). A comparison is stored as one run
with one step and artifacts for the variants `raw`, `managed` and `benchmark`.

### 5.4 Python API

```python
class SnapshotStore:
    def __init__(self, path: str = "alpha.sqlite3"): ...
    def save_backtest(self, result: BacktestResult, *, note: str | None = None) -> str: ...
    def save_comparison(self, result: ComparisonResult, *, note: str | None = None) -> str: ...
    def save_optimization(self, result: OptimizationResult, *, note: str | None = None) -> str: ...
    def find_by_config_hash(self, config_hash: str) -> str | None: ...
    def get_run(self, run_id: str) -> RunRecord: ...                       # accepts a unique prefix
    def list_runs(self, *, alpha=None, profile=None, kind=None, since=None,
                  page=1, page_size=20) -> Page[RunRecord]: ...
    def list_steps(self, run_id, *, order_by="rank", descending=False, min_trades=None,
                   eligible_only=False, page=1, page_size=20) -> Page[StepRecord]: ...
    def get_artifact(self, run_id, params_hash, variant, artifact_type) -> bytes: ...
    def delete_run(self, run_id: str) -> None: ...
```

`Page` has `items`, `page`, `page_size`, `total`. `order_by` accepts only known column names
(checked against a fixed list, never interpolated from user text).

### 5.5 Existing prototype databases

A database created by the prototype has a different schema and no `schema_migrations` table. On
open, the store raises `StoreError` telling the user to move or delete the file. No automatic
conversion is provided; the old data lacks the fields needed for reproducibility.

## 6. CLI

Full flag tables are in [Spec 13](13_CLI.md). Summary:

```bash
pbt optimize --alpha trend_atr --profile binance_spot \
    --grid "fast_span=[8,10,12]" --grid "slow_span=20..40:10" \
    --constraint "fast_span < slow_span" --objective sharpe_ratio --top 10

pbt optimize --config experiments/trend_atr_sweep.yaml --jobs 4

pbt runs list --alpha trend_atr --page 1 --page-size 10
pbt runs show 3fa2 --order-by test_sharpe_ratio --min-trades 30
pbt runs export 3fa2 --what equity --step 1 --variant test -o equity.parquet
pbt runs delete 3fa2
```

Example ranking output for the experiment file in section 2.4 (numbers are illustrative):

```text
Alpha trend_atr | profile binance_spot | objective sharpe_ratio (ranked on train)
Train 2021-01-04 .. 2024-06-28 | Test 2024-07-01 .. 2025-12-31 | 60 combinations, 52 eligible

 Rank  Params                         Train Sharpe  Train CAGR  Train MDD  Trades | Test Sharpe  Test CAGR  Test MDD
    1  fast=8  slow=20 atr=14               1.21      14.2%     -9.8%      142 |      0.44       4.1%   -12.3%
    2  fast=10 slow=30 atr=14 (default)     1.15      13.0%    -10.4%      118 |      0.61       5.9%   -10.1%
    3  fast=8  slow=30 atr=10               1.09      12.1%    -11.0%      131 |      0.12       0.9%   -15.7%

Rank correlation train vs test: 0.18
WARNING: ranking does not hold out of sample; treat the best parameters as untrustworthy.
Saved run 3fa2c81e0b7d4a66 to alpha.sqlite3
```

## 7. Acceptance checklist

- [ ] `parse_grid_spec` handles every form in section 2.1 and rejects malformed input with a clear message.
- [ ] The constraint evaluator rejects function calls, attribute access and subscripts.
- [ ] `expand_grid` order is stable and independent of dictionary ordering of the input.
- [ ] `max_combos` stops an oversized sweep before any backtest runs.
- [ ] With a split, the training ledger never sees a bar of the test period, and ranking ignores test metrics (test with a grid where the best test step is not the best train step).
- [ ] `no_split` output is labelled "in-sample only".
- [ ] A failing combination is recorded with its error and does not stop the sweep.
- [ ] `jobs=4` gives the same result object as `jobs=1`.
- [ ] Saving is atomic: a simulated crash in the middle of `save_optimization` leaves the database unchanged.
- [ ] Re-running an identical command reuses the stored run; `--rerun` creates a new one.
- [ ] Changing one byte of the data file changes `data_fingerprint` and therefore `config_hash`.
- [ ] `get_run` accepts a unique prefix and raises `StoreError` for an ambiguous or unknown one.
- [ ] Opening a prototype-format database raises the documented `StoreError`.
- [ ] Performance target for a 50-combination sweep in [Spec 02](02_ARCHITECTURE.md), section 7 is met.

## 8. Tasks

`OPT-01` to `OPT-12` on the [task board](23_TASK_BOARD.md).
