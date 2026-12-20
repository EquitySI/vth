# 02. Run Commands: `backtest`, `check`, `optimize`

Sources: [Spec 13](../../specs/13_CLI.md) §4; [Spec 10](../../specs/10_BACKTEST_ENGINE.md);
[Spec 06](../../specs/06_CAUSALITY_AND_PARITY.md); [Spec 12](../../specs/12_OPTIMIZATION_AND_SNAPSHOTS.md);
[Spec 09](../../specs/09_RISK_AND_WEIGHT_PIPELINE.md). Common rules: [01_conventions.md](01_conventions.md).
Tags: **[spec]** / **[proposed]** as in [README](README.md#2-legend). All numbers are illustrative.

## 1. Shared run flags

Used by `backtest`, `check` and `optimize` (the option types of `vector_trading/cli/commands/common.py`).

| Flag | Short | Default | Meaning |
|---|---|---|---|
| `--alpha NAME` | `-a` | - | Registered alpha name. |
| `--source PATH` | `-s` | - | An alpha file, or `-` for standard input, run without saving it. |
| `--dataset ID` | `-d` | the alpha's data recipe | Dataset id. |
| `--profile ID` | `-p` | `binance_spot` | Market profile id (not on `check`). |
| `--param KEY=VALUE` | `-P` | repeatable | One alpha parameter. |
| `--from DATE` | | whole dataset | First bar, `YYYY-MM-DD` or ISO. |
| `--to DATE` | | whole dataset | Last bar. |
| `--symbols A,B` | | all | Comma-separated symbols. |
| `--interval STR` | | inferred | Bar interval of the data, such as `1d` or `60m`. |
| `--instruments PATH` | | none | Instruments table, CSV or Parquet (not on `check`). Not detected automatically. |
| `--unsafe-imports` | | off | Turn the strategy import check off, only on a command a person types; the stored run is never reused. |

### 1.1 Resolution steps (the same order in all three commands)

1. **Alpha.** `--alpha NAME` or `--source PATH` names the alpha; `backtest` also takes
   `--combine`, `--strategy` or a book instead (section 2.1). Without any of them the service
   refuses with `CONFIG_ERROR` ("a backtest needs an 'alpha' name or a 'source'.").
   - `--alpha NAME` alone: `discover_alphas` over the alphas directory (`VT_ALPHAS_DIR`, by
     default `<home>/alphas`), then `get_alpha(NAME)`; an unknown name is `ALPHA_NOT_FOUND`.
   - `--source PATH`: run the import check (unless `--unsafe-imports`) and load the text. When it
     registers several alphas, `--alpha NAME` picks one; otherwise the first is used. A text that
     registers none is `ALPHA_NOT_FOUND`.
2. **Parameters.** Collect each `--param KEY=VALUE` (`parse_params` of `common.py`); split at the
   first `=`. Conversion uses the declared type; errors are described in
   [01 §11](01_conventions.md#11-common-input-rules).
3. **Profile.** `--profile` is an id, looked up in the profiles directory first, then in the
   built-ins. Without it the run uses `binance_spot`.
4. **Data.** `--dataset ID` names a dataset. Without it the alpha's data recipe builds the panel
   from the OHLCV store; an alpha with no recipe needs `--dataset` (`CONFIG_ERROR`).
5. **Instruments.** `--instruments` if given.
6. **Period.** `--from`/`--to` become the run's `start`/`end` (semantics in
   [01 §11](01_conventions.md#11-common-input-rules)).

`run_request` in `vector_trading/cli/commands/common.py` turns the flags into one request mapping;
the services in `vector_trading/services/` do every step.

---

## 2. `vth backtest`

**Purpose.** Run one backtest of one alpha, a blend, a saved strategy version or a book, store it,
and print the metrics, diagnostics and the assumptions block. The alias `simulate` does not exist.

### 2.1 Flags (in addition to the shared run flags)

| Flag | Default | Meaning |
|---|---|---|
| `--initial-cash FLOAT` | `10000` | Initial cash in the profile currency. |
| `--fill-at NEXT_OPEN\|NEXT_CLOSE` | `NEXT_OPEN` | Fill convention. |
| `--slippage-bps FLOAT` | `5` | Buys fill this much above, sells this much below the reference price. |
| `--config JSON\|@FILE\|-` | none | `BacktestConfig` fields as JSON, such as `{"max_volume_pct": 0.1}`. |
| `--risk JSON\|@FILE\|YAML` | none | `RiskConfig` ([Spec 09](../../specs/09_RISK_AND_WEIGHT_PIPELINE.md) §2.2). |
| `--sectors JSON\|@FILE` | none | Symbol to sector map. |
| `--position-mode MODE` | per `RiskConfig` | One of `LONG_ONLY`, `SHORT_ONLY`, `LONG_SHORT`, `LONG_SHORT_BALANCED`. |
| `--max-gross-leverage`, `--max-asset-weight`, `--max-sector-weight` | per `RiskConfig` | One weight-pipeline field each. |
| `--stop-loss`, `--take-profit`, `--trailing-stop` | off | Stops as fractions (`0.05` = 5%). |
| `--atr-stop`, `--max-holding-bars`, `--stop-cooldown-bars`, `--stop-execution INTRABAR\|NEXT_BAR` | off | The other stop fields. |
| `--max-drawdown`, `--daily-loss` | off | The breakers. |
| `--no-check` | off | Skip the look-ahead pre-check; the stored run has `checked = false`. |
| `--no-save` | off | Do not store the run. |
| `--rerun` | off | Do not reuse an identical stored run. |
| `--combine "a=0.4,b=0.6"` | none | Blend registered alphas, each scaled to gross 1 ([Spec 10](../../specs/10_BACKTEST_ENGINE.md) §7), instead of `--alpha`. |
| `--strategy NAME@V` | none | Run a saved strategy version on its own data and settings ([Spec 40](../../specs/40_STRATEGIES.md)); takes `--from`, `--to` and `--initial-cash`. |
| `--book FILE` | none | Run a book of one or two legs from a YAML file (`-` is standard input) ([Spec 10](../../specs/10_BACKTEST_ENGINE.md) §13). |
| `--book-json JSON\|@FILE\|-` | none | The book as JSON. |
| `--validate` | off | With a book: check it, compute nothing and list its problems. |

Flags of the first design that do not exist: `--cash` (named `--initial-cash`), `--max-volume-pct`
(use `--config`), `--stop-loss-pct`, `--take-profit-pct`, `--trailing-stop-pct` and `--max-dd-pct`
(named `--stop-loss`, `--take-profit`, `--trailing-stop` and `--max-drawdown`), `--compare` (use
`vth compare`), `--benchmark` (on `vth compare`), `--out` (use `vth runs export`), `--note` (on
`vth strategies save`) and `--curve-points`. Precedence for the risk fields: defaults < `--risk` <
the single flags.

### 2.2 Behaviour

1. Resolve inputs (section 1.1).
2. **Build `RiskConfig`:** start with `RiskConfig()`; apply `--risk FILE`; apply the individual flags.
   Precedence: defaults < file < flags. Validation errors are `CONFIG_ERROR` and happen **before** any
   computation ([Spec 09](../../specs/09_RISK_AND_WEIGHT_PIPELINE.md) §2.1).
3. **Build `BacktestConfig`** from `--config`, then `--initial-cash`, `--fill-at`,
   `--slippage-bps`, `--from`, `--to`, and `check = not --no-check`.
4. **Reuse check.** Unless `--rerun` or `--no-save`: compute `config_hash`
   ([Spec 12](../../specs/12_OPTIMIZATION_AND_SNAPSHOTS.md) §5.2) and call
   `store.find_by_config_hash`. If a run exists, print the stored result with the stderr notice
   `reused run <id>` and `reused: true`, and stop. `config_hash` includes the custom operators
   (`operators`, Spec 12 §5.2): a changed operator file gives a new run. When an operator's source
   cannot be identified, or the operator set changed during the run, the run is stored but never
   reused: the result carries `not_reused` and stderr says `run <id> is not reused next time: ...`.
   A stored run marked `diagnostics.reuse`, or with unreadable diagnostics, is never reused.
5. Call the backtest service (`vector_trading/services/backtest.py`). The engine runs the prefix pre-check
   (5 bars) first; on failure it raises `LookaheadBiasError` and nothing is simulated (exit 3).
   The pre-check evaluates the alpha in fresh processes; the run's own weights must then equal the
   fresh full run's, row by row, or the run fails with `LookaheadBiasError` (exit 3) before
   anything is simulated ([Spec 06](../../specs/06_CAUSALITY_AND_PARITY.md) §3.5 and §3.6).
6. Unless `--no-save`: the run is stored as it goes (`store.create_run`, then
   `store.finish_run`). Its id is 16 hex characters (`new_run_id`).
7. Render: plain text, or the `--json` document. `equity_curve` holds at most 500 points, always
   keeping the first and last point; `vth runs series ID --what equity` gives the whole curve.

Special cases:

| Case | Behaviour |
|---|---|
| `--no-save` | No reuse lookup and nothing stored; `saved` is `false`. |
| `--combine` together with `--alpha`, `--source`, `--param` or `--unsafe-imports` | `CONFIG_ERROR`. Components are registered alphas found in the alphas directory; their default parameters are used. The run's alpha name is `combo(a=0.4,b=0.6)`, with the names sorted. |
| `--strategy` with an option that changes the version's alphas, data, profile or settings | `CONFIG_ERROR`: a version pins them. |
| `--book` together with `--book-json` | `CONFIG_ERROR`. |

### 2.3 Errors

| Situation | `error.code` | Exit |
|---|---|---|
| No `--alpha`, `--source`, `--combine`, `--strategy` or book | `CONFIG_ERROR` | 1 |
| Unknown alpha | `ALPHA_NOT_FOUND` | 1 |
| Strategy file imports something forbidden | `ALPHA_IMPORT` | 1 |
| Bad data file or schema | `DATA_ERROR` | 1 |
| Profile does not validate | `PROFILE_INVALID` | 1 |
| Risk option not allowed by the profile (for example `--position-mode long_short` on `binance_spot`) | `CONFIG_ERROR` | 1 |
| The alpha uses future data (prefix pre-check failed) | `LOOKAHEAD` | 3 |
| Ctrl-C / SIGTERM | `CANCELLED` | 4 |

### 2.4 Markdown output

````markdown
## Backtest: sample_momentum

| Field | Value |
|---|---|
| Alpha | sample_momentum |
| Parameters | lookback=20, ema_span=50, top_pct=0.2 |
| Profile | binance_spot (USDT) |
| Data | data/sample_crypto_panel.parquet (8 symbols, 1h) |
| Period | 2025-01-01T01:00:00Z to 2025-06-30T00:00:00Z (4320 bars) |
| Initial cash | 10,000.00 USDT |
| Pre-check | PASS on 5 bars |

### Metrics

| Metric | Value |
|---|---:|
| total_return | +4.12% |
| cagr | +8.71% |
| annual_volatility | 18.53% |
| sharpe_ratio | 0.52 |
| sortino_ratio | 0.71 |
| max_drawdown | -9.34% |
| max_drawdown_days | 41 |
| calmar_ratio | 0.93 |
| var_95 | -1.21% |
| trades | 214 |
| round_trips | 107 |
| win_rate | 49.53% |
| profit_factor | 1.12 |
| avg_win_loss_ratio | 1.14 |
| turnover | 12.40 |
| avg_gross_exposure | 71.20% |
| avg_net_exposure | 71.20% |
| fees_paid | 38.62 |
| fee_rate | 0.39% |

### Diagnostics

| Rule | Bars changed |
|---|---:|
| GROSS_SCALE | 3120 |
| MODE_CLIP | 0 |

| Rejection | Count |
|---|---:|
| BELOW_TOLERANCE | 512 |
| BELOW_MIN_NOTIONAL | 3 |

### Assumptions

```text
Assumptions: profile binance_spot, fills at next open, slippage 5.0 bps, fee 10.0 bps,
long-only, leverage 1.0, min order value 5.0 USDT (per-symbol values from the instruments table).
No taxes, funding, borrow cost, margin calls or price limits are modelled. Shorts (if enabled) are free to hold.
Look-ahead pre-check: PASS on 5 bars.
```

Run id: 3fa2c81e0b7d4a66
````

Layout rules: the metric table lists **every key of `metrics`** in the order of
[07 §4.2](07_json_schemas.md#42-vtbacktestv1); the diagnostics tables list only rules/rejections with
a count above zero **plus** `MODE_CLIP` (so the reader sees that it did not fire); the events list
(stops, breaker triggers) follows the diagnostics as a table `| Time | Kind | Code | Symbol | Detail |`
when `events` is not empty; warnings ([01 §10.3](01_conventions.md#103-warnings)) follow the table they
refer to; the document **ends** with the assumptions block, then the run id line. When the run was
reused the run id line reads `Run id: 3fa2c81e0b7d4a66 (reused)`. With `--no-save` it reads
`Run id: not saved`.

With `--compare` the metrics table has the columns `Metric | Raw | Managed | Benchmark (equal_weight)`,
the heading is `## Compare: sample_momentum`, and the assumptions block is printed once (managed
variant).

### 2.5 JSON output (`vt.backtest.v1`)

```json
{
  "ok": true,
  "schema": "vt.backtest.v1",
  "data": {
    "run_id": "3fa2c81e0b7d4a66",
    "alpha": "sample_momentum",
    "alpha_name": "sample_momentum",
    "dataset": "sample_panel",
    "profile": "binance_spot",
    "params": {"lookback": 20, "ema_span": 50, "top_pct": 0.2},
    "data_fingerprint": "vt1:9c1f0e5ab27d...",
    "engine_version": "0.2.0",
    "currency": "USDT",
    "period": {"start": "2025-01-01T01:00:00Z", "end": "2025-06-30T00:00:00Z", "bars": 4320},
    "metrics": {
      "total_return": 0.0412, "cagr": 0.0871, "annual_volatility": 0.1853,
      "sharpe_ratio": 0.52, "sortino_ratio": 0.71, "max_drawdown": -0.0934,
      "max_drawdown_days": 41, "calmar_ratio": 0.93, "var_95": -0.0121,
      "trades": 214, "round_trips": 107, "win_rate": 0.4953, "profit_factor": 1.12,
      "avg_win_loss_ratio": 1.14, "turnover": 12.4, "avg_gross_exposure": 0.712,
      "avg_net_exposure": 0.712, "fees_paid": 38.62, "fee_rate": 0.00386
    },
    "diagnostics": {
      "checked": true, "check_bars": 5,
      "rule_counts": {"GROSS_SCALE": 3120},
      "rejection_counts": {"BELOW_TOLERANCE": 512, "BELOW_MIN_NOTIONAL": 3},
      "bars": 4320, "symbols": 8, "interval": "1h", "fill_at": "next_open",
      "seconds_alpha": 0.084, "seconds_ledger": 1.9
    },
    "assumptions": [
      "Assumptions: profile binance_spot, fills at next open, slippage 5.0 bps, fee 10.0 bps,",
      "long-only, leverage 1.0, min order value 5.0 USDT (per-symbol values from the instruments table).",
      "No taxes, funding, borrow cost, margin calls or price limits are modelled. Shorts (if enabled) are free to hold.",
      "Look-ahead pre-check: PASS on 5 bars."
    ],
    "events": [],
    "equity_curve": [
      ["2025-01-01T01:00:00Z", 10000.0, 0.0],
      ["2025-03-15T12:00:00Z", 10215.4, -0.031],
      ["2025-06-30T00:00:00Z", 10412.0, -0.012]
    ],
    "trades_count": 214,
    "duration_ms": 2140,
    "saved": true
  }
}
```

`reused: true` is present only when an identical stored run was reused.

`equity_curve` points are `[datetime, equity, drawdown]` (drawdown is a negative fraction or 0).
`trades_count` equals `metrics.trades`. Trades and positions are not in this document; get them with
`vth runs export` ([03_runs.md](03_runs.md)).

### 2.6 NDJSON

`--ndjson`: `start` (command `backtest`), `progress` events with the stages of the service
(`load`, `check`, `simulate`, `store`), each `{"event": "progress", "stage", "label", "percent"}`,
then `result` with the same payload as `--json` (schema `vt.backtest.v1`). See [01 §8](01_conventions.md#8-ndjson-events).

### 2.7 `vth compare` JSON (`vt.compare.v1`)

`vth compare` runs the raw, managed and benchmark variants; `backtest` has no `--compare`.

```json
{
  "ok": true,
  "schema": "vt.compare.v1",
  "data": {
    "run_id": "b19c04d27e5a8f31",
    "reused": false,
    "variants": {
      "raw":       {"alpha": "sample_momentum", "metrics": {"total_return": 0.0501}, "...": "same fields as vt.backtest.v1 except run_id and reused"},
      "managed":   {"alpha": "sample_momentum", "metrics": {"total_return": 0.0412}, "...": "..."},
      "benchmark": {"alpha": "equal_weight",    "metrics": {"total_return": 0.0233}, "...": "..."}
    }
  }
}
```

The ellipsis keys above are for documentation only; real documents contain every field. The three
variants run on the same data, profile and `BacktestConfig`; the *raw* variant keeps only
`position_mode` and `max_gross_leverage` of the user's risk config
([Spec 09](../../specs/09_RISK_AND_WEIGHT_PIPELINE.md) §7). The docs and output must not suggest that
risk controls improve returns.

### 2.8 Examples

```bash
vth backtest -a sample_momentum -d sample_panel
vth backtest -a sample_momentum -d sample_panel -P lookback=25 --initial-cash 20000 --risk @risk.json
vth backtest -s alphas/trend_atr.py -p binance_spot -d sample_panel --json
vth backtest -a sample_momentum -d sample_panel --from 2025-03-01 --to 2025-06-01 --no-save --json
vth backtest --combine "cs_momentum=0.6,liquidity_reversal=0.4" -d sample_panel \
    -p binance_spot_longshort --position-mode LONG_SHORT_BALANCED
vth backtest --strategy crypto_core@3 --from 2025-01-01
vth backtest --book book.yaml --validate
```

---

## 3. `vth check`

**Purpose.** Measure two properties of an alpha's behaviour by running it ([Spec 06](../../specs/06_CAUSALITY_AND_PARITY.md)):
whether it uses future data (**prefix test**) and how many past bars it needs (**lookback**).

### 3.1 Flags

Shared run flags (section 1), plus:

| Flag | Default | Meaning |
|---|---|---|
| `--samples N` | `30` | Bar times for the prefix test. |
| `--full` | off | Test every bar time. |
| `--max-lookback N` | `2048` | Largest window to try (extends the candidate list `32, 64, ..., 2048`). |
| `--no-lookback` | off | Prefix test only. |
| `--atol FLOAT` | `1e-9` | Absolute tolerance. |
| `--rtol FLOAT` | `1e-6` | Relative tolerance. |

`check` does **not** store a run and does not touch the database.

### 3.2 Behaviour

1. Resolve inputs (section 1.1).
2. `check_alpha(data, alpha, params=..., samples=..., full=..., max_lookback=..., atol=..., rtol=..., lookback=not --no-lookback)` returns a `CheckReport`.
3. Render. Exit code `0` when the report is ok (prefix `PASS` and lookback not
   `DECLARED_TOO_SMALL`), otherwise `3` with the report itself (see [01 §7](01_conventions.md#7-report-commands-check-validate-lint-proposed)).

Every evaluation of the check runs in a new process in which no alpha was loaded, so a value the
alpha keeps in any module or on a shared operator cannot reach the next evaluation
([Spec 06](../../specs/06_CAUSALITY_AND_PARITY.md) §3.5). Each evaluation pays a process start.
An alpha defined inside a function, in a notebook cell or in a script's `__main__` cannot be
loaded again in that process and is refused (`CONFIG_ERROR`): define it in a file of the alphas
directory or at the top level of an importable module. What the alpha prints goes to stderr.

Outcomes to explain in the Markdown output:

| `lookback_status` | Meaning | Extra line |
|---|---|---|
| `OK` | Measured lookback `L*` (the smallest passing candidate; an upper bound). | none |
| `UNBOUNDED` | Output depends on the start of the data (a cumulative operator reaches the output). | Warning block (see [01 §10.3](01_conventions.md#103-warnings)). Not a failure by itself. |
| `DECLARED_TOO_SMALL` | The alpha declares `lookback=` smaller than measured. | Counts as failed: exit 3. |
| `SKIP` | Panel too short for the smallest candidate, or `--no-lookback`. | The reason. |

### 3.3 Markdown output

```markdown
## Check: sample_momentum

| Field | Value |
|---|---|
| Alpha | sample_momentum |
| Parameters | lookback=20, ema_span=50, top_pct=0.2 |
| Data fingerprint | vt1:9c1f0e5ab27d... |
| Prefix test | PASS (30 bars tested) |
| Lookback | OK, measured 512 bars (declared: -) |
| Worst difference | 4.2e-07 |
| One alpha evaluation | 0.084s |

Result: ok
```

A failing prefix test adds a table `| Time | Symbol | Full value | Prefix value |` (the first 20
mismatches) and the usual causes (a whole-column statistic; a custom operator that normalizes by the
full sample). The final line is `Result: ok` or `Result: failed`; on failure the exit code is 3.

### 3.4 JSON output (`vt.check.v1`)

```json
{
  "ok": true,
  "schema": "vt.check.v1",
  "data": {
    "ok": true,
    "alpha": "sample_momentum",
    "params": {"lookback": 20, "ema_span": 50, "top_pct": 0.2},
    "data_fingerprint": "vt1:9c1f0e5ab27d...",
    "prefix_status": "PASS",
    "prefix_bars_tested": 30,
    "prefix_mismatches": [],
    "lookback_status": "OK",
    "lookback_measured": 512,
    "lookback_declared": null,
    "worst_difference": 4.2e-07,
    "alpha_eval_seconds": 0.084,
    "rows_checked": 240,
    "message": "...",
    "causal": true
  }
}
```

A failing check prints this same `vt.check.v1` document with `data.ok: false` and exits 3;
`CHECK_FAILED` is not emitted ([Spec 13](../../specs/13_CLI.md) §3.4). A mismatch is
`{"datetime": "...", "symbol": "...", "full_value": 0.4, "prefix_value": 0.0}` **[proposed field names]**.

### 3.5 Examples

```bash
vth check --alpha sample_momentum                     # 30 bars, lookback measurement
vth check --alpha sample_momentum --full              # every bar
vth check --alpha trend_atr -P slow_span=60 --max-lookback 8192
vth check --alpha sample_momentum --json
```

---

## 4. `vth optimize`

**Purpose.** Run a grid of parameter combinations of one alpha, rank them on a **training** period,
and report the same metrics on a **held-out test** period next to them
([Spec 12](../../specs/12_OPTIMIZATION_AND_SNAPSHOTS.md)). Never show in-sample numbers alone unless
`--no-split` is given.

### 4.1 Flags

Shared run flags (section 1), `--risk`, `--sectors`, `--rerun` and these `backtest` overrides:
`--position-mode`, `--max-gross-leverage`, `--max-asset-weight`, `--stop-loss`, `--take-profit`,
`--trailing-stop`, `--stop-execution` and `--max-drawdown`. Cash, fills and slippage come from
`--config` (the `backtest:` key of an experiment file). An optimization is always stored. Plus:

| Flag | Short | Default | Meaning |
|---|---|---|---|
| `--grid SPEC` | `-g` | repeatable | `NAME=VALUES`, see 4.2. |
| `--constraint EXPR` | | none | Boolean expression over parameter names. |
| `--config FILE` | | none | Experiment YAML, `.yaml` or `.yml` (4.3), or the backtest config as JSON, `@FILE` or `-`. Flags override it. |
| `--experiment -` | | none | Experiment YAML as text on standard input (4.3); the keys of an experiment file except `source` and `instruments`. Flags override it. |
| `--objective KEY` | | `sharpe_ratio` | Any metric key (`vth metrics list`). Larger is better. |
| `--min-trades N` | | `10` | A step with fewer training fills is not eligible. |
| `--test-frac F` | | `0.3` | The last fraction of bar times is the test period. |
| `--test-start DATE` | | none | First test bar; overrides `--test-frac`. |
| `--no-split` | | off | Rank on the whole period; output is labelled "in-sample only". |
| `--max-combos N` | | `5000` | Safety limit; more combinations is `CONFIG_ERROR` stating the count. |
| `--jobs N` | `-j` | `1` | Worker threads. Results are identical to `--jobs 1`. |
| `--top N` | | `10` | Rows shown in the table and included in JSON. |
| `--top-k-artifacts N` | | `5` | Number of steps whose equity curves are stored. |
| `--walk-forward MODE` | | none | Walk-forward folds instead of one split: `rolling` or `expanding` training windows, with `--window-bars`, `--step-bars` and `--embargo-bars`. |
| `--preview` | | off | Only count and sample the combinations. |

`--test-frac`, `--test-start` and `--no-split` are mutually exclusive (`CONFIG_ERROR`).

### 4.2 Grid syntax ([Spec 12](../../specs/12_OPTIMIZATION_AND_SNAPSHOTS.md) §2)

| Form | Example | Expands to |
|---|---|---|
| List | `fast_span=[8,10,12]` | 8, 10, 12 |
| Inclusive range with step | `fast_span=8..16:2` | 8, 10, 12, 14, 16 |
| Float range | `k=1.5..2.5:0.5` | 1.5, 2.0, 2.5 |
| Single value | `atr_period=14` | 14 |
| Booleans and strings | `use_filter=[true,false]`, `benchmark=[equal_weight,none]` | as written |

Quote the whole spec in a shell: `-g "fast_span=[8,10,12]"`. Values are converted to the type the
alpha declares. A name that is not a parameter is an `ALPHA_ERROR`/`CONFIG_ERROR` listing the valid
names. Parameters not mentioned keep their defaults. The combination order is the Cartesian product
in the order of the alpha's signature, so step indexes are stable. The constraint is evaluated by a
small `ast`-based evaluator: parameter names, numeric and string literals, `+ - * / // %`,
comparisons, `and`, `or`, `not`, parentheses. Calls, attributes and subscripts are `CONFIG_ERROR`.
Python's `eval` is never used.

### 4.3 Experiment file (`--config`)

```yaml
# experiments/trend_atr_sweep.yaml
alpha: trend_atr
profile: binance_spot
data: sample_panel
objective: sharpe_ratio
min_trades: 20
test_frac: 0.3
grid:
  fast_span: [8, 10, 12, 15]
  slow_span: [20, 25, 30, 40, 50]
  atr_period: [10, 14, 20]
constraint: "fast_span < slow_span"
backtest:
  initial_cash: 10000
  slippage_bps: 5
risk:
  max_gross_leverage: 1.0
```

- The top-level keys are `EXPERIMENT_KEYS` of `vector_trading/cli/commands/experiment.py`:
  `alpha`, `source`, `data` (the dataset id), `profile`, `start`, `end`, `symbols`, `objective`,
  `min_trades`, `test_frac`, `test_start`, `no_split`, `max_combos`, `top_k_artifacts`, `jobs`,
  `grid`, `constraint`, `backtest`, `risk`, `instruments` and `walk_forward`.
- `backtest:` holds `BacktestConfig` fields; `risk:` holds `RiskConfig` fields (YAML keys equal the
  field names).
- Flags override file values; the experiment file may not contain unknown keys (`CONFIG_ERROR`).
- A `grid` value may be a YAML list or a string using the syntax of 4.2.
- `--experiment -` reads the same keys as text on standard input (the web page sends a file
  picked in the browser this way), through the same checks; flags override it. The text is refused
  (`CONFIG_ERROR`) when it is larger than 65,536 bytes of UTF-8, holds a YAML anchor or alias, or
  has a `source` or `instruments` key, since they name files. `--experiment` takes only `-`, and
  is refused with an experiment file in `--config` and with `--config -`, `--source -`, `--risk -`
  or `--sectors -`: standard input carries one value.

(The experiment file of Spec 12 §2.4 shows `initial_cash: 1000000000`; the default decided in D-31 is
`10000`, which is what this document uses.)

### 4.4 Behaviour

1. Resolve inputs; load `--config` first and let flags override it.
2. Build `grid` from every `--grid`/file entry; parse constraint; `expand_grid` (stable order);
   enforce `--max-combos` **before any backtest runs**.
3. Reuse check as for `backtest` (config hash includes grid, constraint, split settings, objective).
4. `run_optimization(...)` with `progress` set to a callback `(stage, percent, label)`; the CLI
   turns it into the stderr bar or NDJSON `progress` events.
5. A combination that raises is stored with its `error` and the sweep continues.
6. The prefix pre-check runs for the first combination and for the best-ranked one. `LookaheadBiasError`
   is exit 3. With the check on, every trial's weights (and, with walk-forward, every train trial
   and every test fold) are compared with a fresh process's on the same data before they are
   simulated; a difference fails the run with `LookaheadBiasError` (exit 3)
   ([Spec 06](../../specs/06_CAUSALITY_AND_PARITY.md) §3.6).
7. The run is stored as it goes (`store.create_run`, then `store.finish_run` with the steps).
8. Render the top `--top` steps.

Ranking uses **training** metrics only. Ineligible steps (fewer than `--min-trades` fills or a null
objective) are ranked after all eligible steps. Ties break by step index.

### 4.5 Markdown output

```markdown
## Optimize: trend_atr

| Field | Value |
|---|---|
| Alpha | trend_atr |
| Profile | binance_spot (USDT) |
| Objective | sharpe_ratio (ranked on train) |
| Train | 2025-01-01T01:00:00Z to 2025-05-08T00:00:00Z |
| Test | 2025-05-08T01:00:00Z to 2025-06-30T00:00:00Z |
| Combinations | 60 (52 eligible) |

### Ranking (top 3)

| Rank | Params | Train sharpe_ratio | Train CAGR | Train Max DD | Trades | Test sharpe_ratio | Test CAGR | Test Max DD |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | fast_span=8, slow_span=20, atr_period=14 | 1.21 | +14.20% | -9.80% | 142 | 0.44 | +4.10% | -12.30% |
| 2 | fast_span=10, slow_span=30, atr_period=14 | 1.15 | +13.00% | -10.40% | 118 | 0.61 | +5.90% | -10.10% |
| 3 | fast_span=8, slow_span=30, atr_period=10 | 1.09 | +12.10% | -11.00% | 131 | 0.12 | +0.90% | -15.70% |

### Overfitting indicators

| Field | Value |
|---|---|
| Combinations tried | 60 |
| Rank correlation, train vs test | 0.18 |
| Best train sharpe_ratio | 1.21 |
| Best test sharpe_ratio | 0.44 |
| Test percentile of the best step | 0.35 |

> **Warning:** Ranking does not hold out of sample; treat the best parameters as untrustworthy.

Run id: 3fa2c81e0b7d4a66
```

Layout rules: the ranking columns are `Rank`, `Params`, then for each period the objective, `CAGR`,
`Max DD`, and a single `Trades` column (training trades). When the objective is `cagr` or
`max_drawdown` the duplicate column is dropped. A step with an error shows `error: <message>` in
`Params`'s row and `-` elsewhere. With `--no-split` the test columns and the overfitting block are
omitted, the heading is `### Ranking (top N, in-sample only)` and the in-sample warning of
[01 §10.3](01_conventions.md#103-warnings) is printed. The run-id line reads `(reused)` when reused.

### 4.6 JSON output (`vt.optimize.v1`)

```json
{
  "ok": true,
  "schema": "vt.optimize.v1",
  "data": {
    "run_id": "3fa2c81e0b7d4a66",
    "alpha": "trend_atr",
    "summary": {
      "combinations": 60,
      "in_sample_only": false,
      "rank_correlation": 0.18,
      "best_train": 1.21,
      "best_test": 0.44,
      "test_percentile_of_best": 0.35,
      "warning": "Ranking does not hold out of sample; treat the best parameters as untrustworthy.",
      "objective": "sharpe_ratio",
      "best_params": {"fast_span": 8, "slow_span": 20, "atr_period": 14},
      "label": null,
      "split_time": "2025-05-08T01:00:00Z",
      "min_trades": 10,
      "eligible": 52,
      "errors": 0,
      "top_k_artifacts": 5
    },
    "best_params": {"fast_span": 8, "slow_span": 20, "atr_period": 14},
    "duration_ms": 41200,
    "objective": "sharpe_ratio",
    "in_sample_only": false,
    "label": null,
    "steps": [
      {
        "index": 17, "rank": 1,
        "params": {"fast_span": 8, "slow_span": 20, "atr_period": 14},
        "eligible": true, "error": null, "trades": 142,
        "train": 1.21, "test": 0.44,
        "train_metrics": {"sharpe_ratio": 1.21, "cagr": 0.142, "max_drawdown": -0.098, "trades": 142},
        "test_metrics": {"sharpe_ratio": 0.44, "cagr": 0.041, "max_drawdown": -0.123, "trades": 51}
      }
    ],
    "failed": []
  }
}
```

`train` and `test` are the objective on each period. `train_metrics` and `test_metrics` hold the
full metric dictionaries (shortened above). With `--no-split` the summary is
`{combinations, in_sample_only: true, warning: null}` plus the keys from `objective` on, `test` and
`test_metrics` are `null` in every step. `steps` holds the top `--top` ranked steps in rank order;
`failed` lists the combinations that raised. `reused: true` is present only on a reused run.

### 4.7 NDJSON

`--ndjson` emits `start` (command `optimize`), `progress` events (`stage` such as `check` or
`search`, `label` such as `12/60`, `percent`), optional `notice` (for example `reused run ...`), and
`result` (`vt.optimize.v1`). Spec 13 §9 requires at least one `progress` event.

### 4.8 Examples

```bash
vth optimize --alpha trend_atr --profile binance_spot \
    --grid "fast_span=[8,10,12]" --grid "slow_span=20..40:10" \
    --constraint "fast_span < slow_span" --objective sharpe_ratio --top 10
vth optimize --config experiments/trend_atr_sweep.yaml --jobs 4
vth optimize -a trend_atr -g "fast_span=8..16:2" --no-split --json
vth optimize -a trend_atr -g "fast_span=[8,10]" --ndjson | jq -c 'select(.event=="progress")'
```

## 5. Tests for this document's commands

Per command ([Spec 13](../../specs/13_CLI.md) §8, [Spec 20](../../specs/20_TESTING_AND_QUALITY.md) §3):
a Markdown golden test; a `--json` test validated against its schema file; one test per error row of
the tables above checking exit code and `error.code`; for `optimize`, an `--ndjson` test that sees
`start`, at least one `progress` and a final `result`; a subprocess test that sends `SIGTERM` and sees
exit code 4 and no partial output within 2 seconds.
