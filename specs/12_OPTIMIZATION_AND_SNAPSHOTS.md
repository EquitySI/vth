# Spec 12: Parameter Optimization and the Snapshot Store

| | |
|---|---|
| **Status** | Ready |
| **Milestone** | Snapshot store for single backtests in M1. Optimization and train/test split in M3. |
| **Owner lane** | OPT |
| **Code** | Python over `_core`: `vector_trading/services/optimize.py` (grid, constraint, split, ranking, overfitting indicators, walk-forward and the sweep runner), `vector_trading/services/store.py`, `store_migrate.py` and `migrations/` (the run store), `vector_trading/services/snapshot_api.py` and `vector_trading/api.py` (`optimize`, `SnapshotStore`), `vector_trading/cli/commands/backtests.py` (`optimize`) and `vector_trading/cli/commands/runs.py`; Rust: the metric catalog (`crates/vt-core/src/metrics.rs`) and the ledger each step runs |
| **Depends on** | [10 Backtest](10_BACKTEST_ENGINE.md), [11 Registry](11_ALPHA_REGISTRY_AND_PLAYBOOK.md) |

---

> **Language.** The grid, the constraint, the split, the ranking, the overfitting indicators, the
> sweep runner and the store are Python over `_core` ([D-57](24_DECISIONS_AND_OPEN_QUESTIONS.md)):
> the runner evaluates the alpha through the alpha host and runs each step's ledger in Rust, and the
> store is SQLite through Python's `sqlite3`. See [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md).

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

It is read by `compile_constraint` (`vector_trading/services/optimize.py`): Python's `ast` parses
the text, and a small evaluator walks the tree. It accepts only: parameter names, numeric and string
literals, `+ - * / // %`, comparisons, `and`, `or`, `not`, and parentheses. Function calls,
attribute access and subscripts are rejected with `ConfigError`. No general expression engine, no
Python `eval`. A division by zero makes the combination fail the constraint.

In the Python API a callable may be passed instead: `constraint=lambda p: p["fast_span"] < p["slow_span"]`
(a user Python function, applied after the expansion and after the text constraint of an
`OptimizeConfig`). The CLI and the server take the text form only.

### 2.3 Expansion (`vector_trading/services/optimize.py`)

```python
def parse_values(spec: Any) -> list[Any]: ...
def expand_grid(spec: AlphaSpec, grid: Mapping[str, Any], constraint: str | None = None,
                max_combos: int = 5000, allow: Callable[[dict], Any] | None = None) -> list[dict]: ...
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

The same keys may come as text on standard input with `--experiment -` (the web page sends a file
picked in the browser this way). The text goes through the same loader, key and value checks, and
flags override it as they override the file. The text form has three limits of its own, each
refused with `CONFIG_ERROR` before anything runs: at most 65,536 bytes of UTF-8, no YAML anchors
or aliases, and no `source` or `instruments` key, since they name files. `--experiment` takes only
`-`, and is refused together with an experiment file in `--config` and with any other option read
from standard input (`--config -`, `--source -`, `--risk -`, `--sectors -`).

## 3. Train/test split (`vector_trading/services/optimize.py`)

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

Each indicator follows the objective's direction (section 4): for a lower-is-better objective the
percentile counts the test values at or above `best_test` and the warning's second condition is
`best_test > 2 * best_train`; for every other objective both read as above.

More advanced methods (deflated Sharpe ratio, combinatorial cross-validation) are backlog items
(`OPT-12`). Walk-forward is section 3.2.

### 3.2 Walk-forward (`vector_trading/services/optimize.py`, issue 249)

Instead of one split, the request's `walk_forward` option (CLI `--walk-forward`,
`--window-bars`, `--step-bars`, `--embargo-bars`; experiment file key `walk_forward`) ranks the
grid again on a sequence of past windows and trades each window's choice on the bars that follow
it.

| Option | Meaning |
|---|---|
| `mode` | `rolling` (default): each training window is the last `window_bars` bars. `expanding`: every training window starts at the first bar. |
| `window_bars` | Bars of the first training window (of every window when rolling). At least 10. |
| `step_bars` | Bars of each test fold. The next fold moves on by the same count, so the test folds follow each other without a gap or an overlap. At least 10. |
| `embargo_bars` | Bars skipped between each training window and its test fold (default 0). They belong to neither. |

Bar positions count the bar times from the run's `start` (`--from`); fold `k` (from 0) trains on
`[t, t + window_bars)` with `t = k * step_bars` when rolling and `[0, k * step_bars + window_bars)`
when expanding, and tests on the `step_bars` bars after the embargo. Only whole folds are made;
the last bars that do not fill a test fold are not used (`unused_bars`). Fewer bars than
`window_bars + embargo_bars + step_bars` fail the run with a `ConfigError` that states both counts.
`walk_forward` cannot be combined with `no_split` or `test_start`; `test_frac` is ignored.

Procedure:

1. **Choose, fold by fold.** For each fold the panel is cut at the last bar of its training
   window; every combination is evaluated on that cut panel and the ledger runs on the training
   window with fresh initial cash. The steps are ranked as in section 4 (eligibility, ties by step
   index), and the first eligible step is the fold's choice; a fold with no eligible step chooses
   none. No bar after the training window (the embargo, the test fold, later folds) reaches the
   alpha, the ledger or the choice, even for an alpha that is not causal.
2. **Test, in time order on chained cash.** Each choice is evaluated on the panel cut at the last
   bar of its test fold and the ledger runs on the test fold. The first fold starts with the
   configured initial cash, every later fold with the equity the fold before it ended with, so
   the stitched curve has no jump. A fold that chose nothing, or whose choice raises on the test
   fold, holds no position there. Positions are not carried from one fold to the next: each fold
   starts flat, which treats the end of a fold as a close at the last mark without fees.
3. **Cap.** `combinations x folds` training evaluations must not exceed `max_combos`; otherwise
   the run fails with a `ConfigError` before any fold is evaluated. The progress label names the
   fold, and the cancel token is checked before every combination of every fold and before every
   test fold: a cancelled run is stored as `cancelled` with no series.

What is stored for a walk-forward run (kind `optimization`):

| Data | Where |
|---|---|
| Folds: training and test periods, bar counts, the chosen step index and parameters, the training objective of the choice, its test objective and full test metrics, counts of eligible and failed steps, start and end equity, an `error` | `metrics.walk_forward.folds` |
| `stability_score` (share of consecutive folds with a choice on both sides that chose the same parameters), `param_changes` (per parameter, how often its chosen value changed), `rank_stability` (mean Spearman correlation of the eligible steps' training objectives between consecutive folds) | `metrics.walk_forward` |
| `oos_start`, `oos_end`, `oos_bars`, `oos_total_return` and `oos_max_drawdown` of the stitched curve, `mean_test`, `positive_test_folds`, `evaluations`, `unused_bars` and the four options | `metrics.walk_forward` |
| The stitched out-of-sample equity (drawdown taken again over the whole curve) and the trades of every test fold | `run_series` rows `equity` and `trades`, read by `vth runs series` like a backtest's |
| The ranking of the **last** training window: the steps whose first eligible step is `best_params`, the parameters to trade next | `run_series` row `steps` and `run_steps` (test columns `NULL`) |

The summary keeps the fields of section 3.1: `rank_correlation` and `test_percentile_of_best` are
`null`, `best_train` and `best_test` are the mean training and test objectives of the folds'
choices, `split_time` is the first out-of-sample bar, and `warning` follows the
`best_test < 0.5 * best_train` rule. No step artifacts are stored (`top_k_artifacts` is 0).

Identity: `walk_forward` is added to the `config_hash` fields only when it is given, and the API
leaves it out of the stored request when it is not, so a run made without it keeps the result,
the request and the `config_hash` it had before this option existed.

Decisions taken here, the safest where the issue left a choice:

- The alpha is evaluated again per fold on a cut panel rather than once on the whole panel as
  the train/test split does: it costs `combinations x folds` evaluations but makes the
  no-look-ahead guarantee hold by construction, not only for causal alphas.
- `max_combos` caps `combinations x folds`, not only combinations: the cap bounds the work.
- Only whole test folds: a short last fold would give the noisiest metrics the most weight.
- Folds without a choice hold no position rather than borrowing the best ineligible step.
- `step_bars` and `window_bars` have the same 10-bar floor as each side of a split.

**A strategy's fit** ([Spec 40](40_STRATEGIES.md) section 5.1,
[D-124](24_DECISIONS_AND_OPEN_QUESTIONS.md)) takes these options in days and departs from them in
three points: its folds end where its holdout starts; one ledger crosses the folds, so positions
carry from one fold to the next and the trades between two folds' weights pay fees; and each member
is computed once over the whole period, because every member passes the prefix check
([Spec 06](06_CAUSALITY_AND_PARITY.md)). An optimization keeps the rules above.

## 4. Runner (`vector_trading/services/optimize.py`, `run_optimization`)

```python
def optimize(
    data, alpha, grid: Mapping[str, Any] | OptimizeConfig, *,
    constraint: str | Callable[[dict], Any] | None = None, profile="binance_spot",
    config: BacktestConfig | None = None, risk: RiskConfig | None = None,
    objective="sharpe_ratio", min_trades=10,
    test_frac=0.3, test_start=None, no_split=False,
    max_combos=5000, top_k_artifacts=5, jobs=1,
    progress: Callable[[str, float, str], None] | None = None,
) -> OptimizationResult: ...
```

`optimize()` (`vector_trading/api.py`) runs `run_optimization` in a temporary home, so the user's
database is not written. `grid` is a mapping of parameters to values, or an `OptimizeConfig`
(`vector_trading/services/optimize_config.py`) that holds the grid and the options; an option is
then not given again as a keyword.

| Topic | Rule |
|---|---|
| Objective | Any metric key from [Spec 10](10_BACKTEST_ENGINE.md), section 5. Each metric ranks in its own direction, which the metric catalog gives (`crates/vt-core/src/metrics.rs`): smaller is better for `annual_volatility`, `max_drawdown_days`, `turnover`, `fees_paid` and `fee_rate`, larger for every other metric (`max_drawdown` is negative, so larger means shallower). |
| Eligibility | A step with fewer than `min_trades` fills in the training period, or with a `null` objective, is `eligible = false` and ranked after all eligible steps. |
| Ties | Broken by step index, so ranking is deterministic. |
| Errors | An exception inside one combination is caught, stored in the step's `error` field, and the sweep continues. |
| Pre-check | The prefix pre-check runs for the first combination and for the best-ranked one, not for all. A walk-forward run checks the first combination and every set a fold chooses, each on its own test fold (the panel up to the fold's last test bar) before that fold's test. |
| Parallelism | `jobs > 1` uses a pool of **threads**: each evaluates the alpha (the Python bytecode holds the GIL; every `Series` method releases it) and runs the ledger (no GIL). No processes, so no re-import of strategy files. Results are identical to `jobs = 1` and ordered by step index ([D-44](24_DECISIONS_AND_OPEN_QUESTIONS.md)). Scaling is limited by the share of time spent in Python bytecode ([R-18](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| Artifacts | Equity and trades are stored for the top `top_k_artifacts` steps (both periods). |
| Progress | The callback receives `(stage, percent, label)`, as every long operation does ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 5). The CLI turns it into a progress bar or NDJSON events. |

`OptimizationResult` has `alpha`, `objective`, `steps` (list of step records, in rank order),
`best` (the top eligible step or `None`), `overfit` (section 3.1 and the run summary), `warnings`,
`ranking_table()`, `to_dict()`.

## 5. Run store (`vector_trading/services/store.py`)

[D-96](24_DECISIONS_AND_OPEN_QUESTIONS.md) settles this contract. The store is Python
(`vector_trading/services/store.py`, with `store_migrate.py`, `store_recover.py` and the SQL files
of `migrations/`). Where the code still differs from the contract, the part says so.

### 5.1 Design

- **Location.** One SQLite file, `<VT_HOME>/data/vt.sqlite`, where `VT_HOME` defaults to the current
  directory. The env var `VT_DB_PATH` names another file. `--home DIR` sets the home and ignores
  `VT_DB_PATH` ([Spec 02](02_ARCHITECTURE.md) section 6). The file is opened in WAL mode with
  `PRAGMA foreign_keys = ON`, so a reader (for example the web UI) can list runs while another
  process writes. The switch to WAL is tried again while another connection holds the write lock.
  Opening a file that already has the newest schema only reads it: the write lock is taken only
  when an upgrade is due (section 5.5). Built today.
- **Lifecycle.** Built today ([Spec 26](26_PYTHON_API_AND_VITE_UI.md) section 5.1):
  1. When a run starts, its process takes the run's lock file and keeps it until the end update;
     then its `runs` row is inserted with `state = 'running'` and `created`. The lock file is
     `.<file name>.runs/<hash of the run id>.lock` next to the database; the operating system
     frees the lock when the process dies, and closing the store frees the locks of its runs.
  2. When it ends, that row gets one end update: `state` becomes `succeeded`, `failed` or
     `cancelled`, with `duration_ms`, the metrics, diagnostics, events and `error`. Its
     `run_series` rows (a backtest's `equity`, `trades` and `positions`, or an optimization's
     `steps`, plus a walk-forward optimization's `equity` and `trades`) are written in the same transaction.
  3. A row still `running` whose lock is free has no live process: it is marked `failed` with
     `error = 'interrupted'` and its `run_steps` rows are dropped. Only `vth serve` (at start),
     `vth worker` (at start) and `vth runs list` and `runs show` do this; opening the store for
     any other command marks nothing. A crashed run therefore leaves a failed row and no series,
     and a run another process still runs keeps its state and its rows.
  These are the only writes to a row. After its end update a row is never updated. The only
  destructive operation is `delete_run`, called by an explicit user command, and it removes the
  run's `run_series` rows with it (`ON DELETE CASCADE`). The run lock is not yet verified on
  Windows. A run's `run_steps` and `run_artifacts` rows (version 2) are written in the transaction
  of step 2 too and are removed with the run in the same way; an optimization also writes each
  step's `run_steps` row as the step ends (`add_step`), and its end update replaces them.
- **Versions.** The schema is made and upgraded by numbered SQL files
  `vector_trading/services/migrations/NNNN_<name>.sql` (`0001` to `0007`), and each applied
  version is a row of `schema_migrations`. `0001` is the version 1 baseline of section 5.3, so a
  new file and an upgraded file reach the same shape. On open the store follows section 5.5
  (`services/store_migrate.py`). `crates/vt-io/migrations/0001_init.sql` is read by no store code
  and is not version 1 of this store.

### 5.2 Identity and reproducibility

| Field | Definition | Today |
|---|---|---|
| `id` | 16 random hex characters (`store.new_run_id`). Any unique prefix of at least 4 characters is accepted wherever a run id is expected; a prefix that matches more than one run raises `StoreError`. Ids stored in the older form (`r_` or `o_` plus 8 hex characters) keep it, and the prefix rule applies to them too. | Built. |
| `kind` | `backtest`, `optimization` or `compare`. New optimizer rows write `optimization`. `optimize` is an alias of `optimization`: stored rows keep the value they were written with, rows are reported and filtered with that kind, and only reuse treats `optimization` and `optimize` as one kind. | Built. `backtest`, `optimization`, `compare`, `strategy_fit` and `strategy_holdout` are written; `store.KINDS` also accepts `optimize` and refuses any other. The optimizer writes `optimization` (`services/optimize.py`), and `runs steps` accepts only that kind. Reuse (`find_by_config_hash`) looks an `optimization` up under both names. |
| `config_hash` | sha256 of the canonical JSON of: alpha name, alpha source sha, parameters or grid, constraint, profile dict, `BacktestConfig`, `RiskConfig`, split settings, data fingerprint, engine version. Stored with that JSON as `config_json`. | Built (`services/backtest.py` `run_inputs` and `config_key`); the JSON also holds the kind, the dataset and profile ids, the symbols, the instant of the end of the range (`to`, below), the sectors, the instruments table when one is given, and the custom operators (below). |
| `data_fingerprint` | `"vt1:" + sha256(...)` of the file content (files up to 256 MB) or of size plus first and last 64 MB (larger files), stored in the column `dataset_fingerprint`. Values stored in the older form keep it. | Built (`services/data_read.py` `fingerprint_file`). Older rows hold the first 16 hex characters of the sha256 of the file, without `vt1:`. |
| `engine_version` | `vector_trading.__version__` | Built. |

Kinds of [Spec 40](40_STRATEGIES.md) section 9.1: `strategy_fit` and `strategy_holdout`, with
`alpha` `NULL` and `dataset`, `dataset_fingerprint` and `profile` set.

Reuse: before running, `vth backtest` and `vth optimize` look up `config_hash`. If a run with the
same hash exists, the stored result is printed with a notice (`reused run 3fa2...`) and nothing is
recomputed. `--rerun` forces a new run. A run stored before version 2 has no `config_hash`, so it
is never reused. An optimization (grid or walk-forward) started with `--unsafe-imports` is never
reused, as a backtest started with it: it looks up no stored result, stores the never-reuse mark
`diagnostics.reuse` and carries `not_reused` with the reason (`services/run_reuse.py`).

**The end of the period in `config_hash` (built).** `to` in `config_json` is the instant that the end
means, `YYYY-MM-DDTHH:MM:SSZ` with a fraction only when one is given: `2024-04-01T00:00:00Z` for
`--to 2024-03-31`. The stored `request` keeps the text of the person. A run stored before with a text
without an offset was read in the zone of its computer, which nobody wrote down. Its key differs from every
new one, so it is never reused (rule `DATA-R5` of [Spec 43](43_LOGIC_PROOF.md) section 3.3), its row does not change,
and `runs show` gives it `end_zone` `"unknown"` (`services/run_period.py`). A run without an end, or
with an end written `...Z`, keeps its hash.

**Custom operators in `config_hash` (built).** `config_json` has one more key, `operators`, for
every kind (backtest, optimization, compare; `services/backtest.py` `run_inputs`):

- `[]` when the process has no custom operator; an alpha with only built-in operators keeps
  reusing.
- `[[name, digest], ...]` sorted by name: every `@register_ta` operator present when the run
  starts (not only the ones the alpha calls), each with the 16-hex sha256 of the source text that
  `registry.load_source` executed to create that exact object. The digest comes from memory, not
  from the file on disk, so a long-running process (server, gateway jobs) records the code that
  ran even after the file changed on disk; a new process that loads the new file gets a new hash.
  A change to an operator's file (a constant, a default, a closure, a helper function in that
  file) therefore gives a new run.
- `{"unidentified": why, "run": run_id}` when one operator's source cannot be identified: the hash
  is unique, so the run is stored but runs again every time. Unidentified: an operator no checked
  load created (registered in a REPL, a script or a package; a callable object or a partial, as
  only a plain function whose globals are the loaded module counts); an operator name on `ta`
  that is not a registered operator; a name created from two different sources in one process;
  any source loaded with `--unsafe-imports`; any source loaded in the process that reaches past
  the alpha API (an AST walk of the text: `vector_trading` only as `ta`, `register_alpha`,
  `register_ta`, `DataFrame`, `Series`; `ta` only to call an operator or for `register_ta` and
  `Series`; an operator only called; `ta.CUSTOM` only as `"<name>" in ta.CUSTOM` or `not in`,
  the guard alpha files use before `register_ta`; no `getattr`, `setattr`, `vars` and the like;
  anything the walk cannot follow counts); and any error while building the identity. The walk applies to
  every loaded source, not only to operator files, because another file that writes to an
  operator (`ta.ts_k.k = 3`) or reads the engine's internals changes what an operator does.
- The records of what each load made live as long as the process. A test fixture that forgets
  the alphas (`registry.clear()`) but keeps an operator keeps the record of that operator; the
  next load that starts with no custom operator drops them, as a fresh process would.
- Nothing runs to build it: no user code, no file read, no source text or secret stored (names
  and digests only). It costs one pass over the custom operators and one cached AST walk per
  loaded source.

The result of a run that cannot be reused carries `not_reused` (why), and the CLI prints
`run <id> is not reused next time: <why>`. After a backtest or an optimization the identity is
built again; when the operator set changed during the run (an operator registered lazily inside
the alpha, a reload in another thread), the run still succeeds, its `config_hash` names the set at
the start of the run, and `diagnostics.reuse` holds `never: the custom operator set changed during
the run (...)`. That mark is written by the same `finish_run` update that sets the state
`succeeded`, so no succeeded row exists without it. Reuse (backtest `_reused`, which a book run
uses too, and optimize `_reused`; compare never reuses) skips a run with that mark, a run whose
diagnostics are missing or unreadable, and a run that is not `succeeded`. Every run stored
before this key existed has a different hash and runs again once.

Not covered (alpha-level, no custom operator involved): an alpha file that imports the engine's
internals (`from vector_trading.host import registry` passes the import check) and calls another
alpha or reads a file, and an alpha loaded with `--unsafe-imports` that imports a helper module,
keep reusing when that other source changes. With a custom operator present, the walk above makes
such a process unidentified. Mutable state kept between runs in one process is not source and is
not part of the identity.

The web UI (Studio and Optimize) has a **Run again** box, off by default, that adds `--rerun`, and
shows which stored run was reused from the result's `reused` and `run_id` fields. In the TUI, `r`
on the Alphas screen reuses and `F` adds `--rerun`; the job line says `reused stored run <id>`.
Both go through the same `vth backtest` / `vth optimize` commands (the web through the gateway).
Below the `md` width the Studio side panel stacks under the editor, so the box and the notice fit
on a phone.

Checked (temporary home, `vth data sample`, network cut with `unshare -rn`, server on
127.0.0.1 only): `vth backtest -a uses_op -d sample_panel --json` twice gives the same run with
`reused: true` and the notice `reused run <id> (identical inputs; --rerun runs it again)`; after
a constant in the operator's own file changed, the next run is new with a different
`total_return` (0.043630, then -0.074452); an operator registered as a callable object runs
again every time with `not_reused`; `--rerun` gives a new run. The same sequence through
`POST /api/v1/cli/stream` and `POST /api/v1/cli` on `vth serve` (the path the web uses) reuses,
reruns, and after the file changed and the server restarted gives a new run. Tests:
`tests/python/test_operator_identity.py`, `web/src/components/RerunControl.test.tsx`,
`cargo test` in `apps/tui`.

### 5.3 Schema

**Version 1, the baseline** (`0001_baseline.sql`): the tables `runs` and `run_series`, the indexes
`runs_alpha` and `runs_created`, and the automatic primary key indexes. It is what the store made
before versioned migrations.

```sql
CREATE TABLE runs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,                  -- section 5.2
    alpha TEXT,
    source_hash TEXT,
    dataset TEXT,
    dataset_fingerprint TEXT,
    profile TEXT,
    state TEXT NOT NULL,                 -- 'running' | 'succeeded' | 'failed' | 'cancelled'
    created TEXT NOT NULL,               -- ISO-8601 UTC, '%Y-%m-%dT%H:%M:%SZ'
    duration_ms INTEGER,
    request_json TEXT NOT NULL,
    metrics_json TEXT,
    diagnostics_json TEXT,
    events_json TEXT,
    error TEXT
);
CREATE INDEX runs_alpha ON runs(alpha);
CREATE INDEX runs_created ON runs(created DESC);
CREATE TABLE run_series (
    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    name TEXT NOT NULL,                  -- 'equity' | 'trades' | 'positions' | 'steps'
    payload BLOB NOT NULL,               -- zlib-compressed JSON (version 3: see below)
    PRIMARY KEY (run_id, name)
);
```

**Version 2, built** (`0002_snapshots.sql`). It only adds: no table, column or row of version 1 is
dropped, renamed, rewritten or moved. Every added `runs` column may be `NULL`, which is its value
for a run stored before version 2. The store creates `schema_migrations` itself, before it applies
`0001`.

```sql
CREATE TABLE schema_migrations (
    version     INTEGER PRIMARY KEY,
    applied_at  TEXT NOT NULL
);

ALTER TABLE runs ADD COLUMN config_hash TEXT;
ALTER TABLE runs ADD COLUMN config_json TEXT;      -- everything that went into config_hash
ALTER TABLE runs ADD COLUMN engine_version TEXT;
CREATE INDEX idx_runs_config_hash ON runs(config_hash);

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

CREATE INDEX idx_steps_run_rank ON run_steps(run_id, rank);
```

**Version 3, built (D-105).** It only adds two nullable `run_series` columns; no row is rewritten,
and the upgrade first copies the file to `<file>.v2.bak` like every upgrade.

```sql
ALTER TABLE run_series ADD COLUMN format TEXT;  -- 'parquet+zstd' | 'json+zlib'; NULL = json+zlib
ALTER TABLE run_series ADD COLUMN chart BLOB;   -- the chart index of an equity table, or NULL
```

A series that is a table (a dict of text names to lists of one length, at least one row, the
values of each list other than `null` all of one type among float, int, bool and text, and the
integers within 64 bits) is stored as Parquet with zstd, written and read with Python polars; it
reads back as exactly the values stored. Anything else (the `steps` list, mixed types, nested
values) stays zlib-compressed JSON, byte for byte as before. A run stored before version 3 keeps
its rows with `format` NULL and reads as before. An equity table of at least 16,384 rows whose
`equity` column is float or int without NaN also stores `chart`: Parquet of the rows each block
of 64 rows keeps under the downsampling rule of Spec 26 rule 8 (at most four per block), with
the columns `__row` and `__block`. An unknown `format` raises `StoreError`.

Where a run's data lives from version 2 on:

| Data | Table |
|---|---|
| Run facts, state and timing | `runs`, columns of version 1 plus those of version 2 |
| Series of a backtest (`equity`, `trades`, `positions`) | `run_series` |
| Steps of an optimization stored before version 2 | `run_series` row `steps`, kept and still read |
| Steps of an optimization from version 2 on | `run_steps`, one row per combination; the finished run also keeps the ranked list as its `run_series` row `steps` |
| Artifacts of an optimization step and the `raw`, `managed` and `benchmark` variants of a comparison | `run_artifacts` |

`kind` has no `CHECK` constraint: SQLite cannot add one to an existing table without copying every
row into a new table. The store checks the value it writes instead (`create_run` refuses a kind
outside `store.KINDS`).

**Version 4, built** ([Spec 30](30_MOBILE_REMOTE.md) section 14.6, D-118): the `alerts` table and its
two indexes, in `0004_alerts.sql`. It only adds a table; the upgrade first copies the file to
`<file>.v3.bak` like every upgrade. `services/alerts.py` owns the table and opens the file through
`services/store_migrate.py`, which holds the migration steps of section 5.5; it never runs the run
store's step that marks `running` runs interrupted.

**Version 5, built** ([Spec 40](40_STRATEGIES.md) section 9.2): the strategy tables
(`alpha_sources`, `strategies`, `strategy_versions`, `strategy_looks`, `account_assignments` and
`strategy_decisions`) in `0005_strategies.sql`. It only adds tables; the upgrade first copies the
file, like every upgrade. `services/alpha_sources.py` writes `alpha_sources`
([Spec 40](40_STRATEGIES.md) section 8.2), and `create_run` records a run's source in the
transaction that creates the run. The other five tables are written by the strategy services
(`vector_trading/services/strategies/`), and `runs delete` refuses a run that a saved strategy
version names: its fit, or a look at that fit's holdout.

**Version 6, built** ([Spec 30](30_MOBILE_REMOTE.md) section 14.14): the `agent_events` table and its two
indexes, in `0006_agent_events.sql`. It only adds a table; the upgrade first copies the file, like
every upgrade. `services/agent_events.py` owns the table and opens the file as `services/alerts.py`
does.

**Version 7, built** ([Spec 40](40_STRATEGIES.md) section 8.2): the column `saved_by` of
`alpha_sources`, in `0007_alpha_owner.sql`. It only adds a column, null for every row that is there;
the upgrade first copies the file, like every upgrade.

### 5.4 Python API

The canonical class name is `SnapshotStore` ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 8),
exported from `vector_trading` (`vector_trading/api.py` over `vector_trading/services/snapshot_api.py`).
It wraps the service class `Store(path)`, which the services and the CLI use, and answers typed
records:

```python
class SnapshotStore:
    def __init__(self, path: str | Path): ...                              # Settings.db_path
    def close(self) -> None: ...                                           # also a context manager
    def find_by_config_hash(self, config_hash: str) -> str | None: ...     # newest succeeded run, any kind
    def get_run(self, run_id: str) -> RunRecord: ...                       # accepts a unique prefix
    def list_runs(self, *, alpha=None, profile=None, kind=None, since=None,
                  page=1, page_size=20) -> Page[RunRecord]: ...            # newest first
    def list_steps(self, run_id, *, order_by="rank", descending=False, min_trades=None,
                   eligible_only=False, page=1, page_size=20) -> Page[StepRecord]: ...
    def get_artifact(self, run_id, params_hash, variant, artifact_type) -> bytes: ...
    def list_artifacts(self, run_id) -> list[dict]: ...
    def get_series(self, run_id, name): ...
    def backtest_summaries(self) -> list[dict]: ...
    def create_run(self, run_id, kind, request, **facts) -> None: ...      # step 1 of the lifecycle
    def finish_run(self, run_id, state, duration_ms, **results) -> None: ...  # step 2
    def delete_run(self, run_id) -> bool: ...
```

`RunRecord` and `StepRecord` are frozen dataclasses with `to_dict()`. `Page` has `items`, `page`,
`page_size`, `total` and `pages`. `since` is a `date`, a time-zone aware `datetime` or the stored
`created` text. `order_by` accepts only the step columns (`store.STEP_COLUMNS`, never interpolated
from user text), else `ConfigError`. `list_steps` reads the `steps` series of a finished run (the
only place a run stored before version 2 has them), or the `run_steps` rows of a run still running.

### 5.5 Opening an existing database

On open the store (`services/store_migrate.py` `migrate`) reads `sqlite_master`, ignoring indexes
and tables whose names start with `sqlite_`, and does the first case that applies:

| The file | The store |
|---|---|
| does not exist, or has no table | applies every migration from `0001` |
| has `schema_migrations` with a version newer than the code knows | raises `StoreError` and changes nothing |
| has `schema_migrations`, and its tables and their column names are those of its recorded version | applies the missing migrations |
| has no `schema_migrations`, a `runs` table with exactly the 15 version 1 column names (in any order), at most a `run_series` table with exactly its 3 version 1 column names, and no other table | treats it as version 1: records version 1, creates `run_series` if missing, then applies `0002` and later |
| anything else | raises `StoreError` naming the file and saying to move it or set `VT_DB_PATH`, and changes nothing |

The last case covers the prototype's database (`runs` with `created_at` and `alpha_name`)
and a file that `scripts/seed_smoke_data.py` made from `crates/vt-io/migrations/0001_init.sql`: its
`schema_migrations` records version 1, but its `runs` table has no `state` column. No automatic
conversion is provided for either.

Before the first migration on a file that has tables, the store copies the file next to itself as
`<file name>.v<version>.bak` with SQLite's backup API; an existing copy of that name is kept. The
whole upgrade runs in one transaction, so a failure leaves the file at its old version. The upgrade
runs before step 3 of the lifecycle.

## 6. CLI

Full flag tables are in [Spec 13](13_CLI.md). Summary:

```bash
vth optimize --alpha trend_atr --profile binance_spot \
    --grid "fast_span=[8,10,12]" --grid "slow_span=20..40:10" \
    --constraint "fast_span < slow_span" --objective sharpe_ratio --top 10

vth optimize --config experiments/trend_atr_sweep.yaml --jobs 4

vth runs list --alpha trend_atr --page 1 --page-size 10
vth runs show 3fa2 --order-by test_sharpe_ratio --min-trades 30
vth runs export 3fa2 --what equity --step 1 --variant test -o equity.parquet
vth runs delete 3fa2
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
Saved run 3fa2c81e0b7d4a66 to data/vt.sqlite
```

## 7. Acceptance checklist

- [ ] `parse_values` handles every form in section 2.1 and rejects malformed input with a clear message.
- [ ] The constraint evaluator rejects function calls, attribute access and subscripts.
- [ ] `expand_grid` order is stable and independent of dictionary ordering of the input.
- [ ] `max_combos` stops an oversized sweep before any backtest runs.
- [ ] With a split, the training ledger never sees a bar of the test period, and ranking ignores test metrics (test with a grid where the best test step is not the best train step).
- [ ] `no_split` output is labelled "in-sample only".
- [ ] A failing combination is recorded with its error and does not stop the sweep.
- [ ] `jobs=4` gives the same result object as `jobs=1`.
- [ ] Saving is atomic: a simulated crash in the middle of the end update (`finish_run`) leaves the database unchanged.
- [ ] Re-running an identical command reuses the stored run; `--rerun` creates a new one.
- [x] A changed custom operator source gives a new run; an unidentifiable one runs again every time (`tests/python/test_operator_identity.py`).
- [ ] Changing one byte of the data file changes `data_fingerprint` and therefore `config_hash`.
- [ ] `get_run` accepts a unique prefix and raises `StoreError` for an ambiguous or unknown one.
- [ ] Opening a prototype-format database raises the documented `StoreError`.
- [x] Walk-forward: no bar after a fold's training window (embargo included) changes its choice, and no bar after a fold's test period changes its out-of-sample points (tested with an alpha that is not causal).
- [x] Walk-forward: too few bars, `combinations x folds` over `max_combos`, ties and cancellation are covered; a run without `walk_forward` keeps its result and `config_hash`.
- [ ] Performance target for a 50-combination sweep in [Spec 02](02_ARCHITECTURE.md), section 7 is met.

## 8. Tasks

`OPT-01` to `OPT-12` on the [task board](23_TASK_BOARD.md).
