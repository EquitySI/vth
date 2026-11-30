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
| `--strategy PATH` | `-s` | - | Strategy file to load. |
| `--data PATH` | `-d` | `data/sample_crypto_panel.parquet` | Panel file (Parquet, CSV, or directory of Parquet files). |
| `--profile ID\|PATH` | `-p` | `binance_spot` | Market profile id or YAML path. |
| `--instruments PATH` | | none | Instruments table (CSV or Parquet). Not detected automatically. |
| `--set KEY=VALUE` | | repeatable | Override one alpha parameter. |
| `--start DATE` | | whole file | First bar on which the account may trade. |
| `--end DATE` | | whole file | Last bar. Data after it is removed **before** the alpha is evaluated. |
| `--interval STR` | | inferred | Force the bar interval (`1m 5m 1h 1d`, ...). |
| `--unsafe-imports` | | off | Disable the strategy import check; the stored run is flagged `unsafe_imports`. |

### 1.1 Resolution steps (the same order in all three commands)

1. **Alpha.** At least one of `--alpha` / `--strategy` is required, otherwise `CONFIG_ERROR`
   ("give --alpha NAME or --strategy PATH"). `backtest` also accepts `--combine` instead.
   - `--alpha NAME` alone: `discover_alphas(--alphas-dir)`, then `get_alpha(NAME)`; unknown name is
     `ALPHA_NOT_FOUND` with close matches. A file that fails to import during discovery is reported
     on stderr and skipped.
   - `--strategy PATH`: run the import check (unless `--unsafe-imports`), import the file, and
     discover its sibling files too. If the file registers exactly one alpha it is used; if it
     registers several, `--alpha NAME` must also be given ([Spec 11](../../specs/11_ALPHA_REGISTRY_AND_PLAYBOOK.md) §3).
   (Spec 13 §4.1 says "one of"; Spec 11 §3 allows both flags together. This document follows Spec 11.)
2. **Parameters.** Collect each `--set KEY=VALUE`; split at the first `=`; call
   `spec.bind(**overrides)`. Conversion uses the declared type; errors are described in
   [01 §11](01_conventions.md#11-common-input-rules).
3. **Profile.** `--profile` value: a file path if it exists, ends in `.yaml`/`.yml` or contains a path
   separator; otherwise an id looked up in `--profiles-dir` first, then in the built-ins. When a user
   profile overrides a built-in, print one notice on stderr.
4. **Data.** `load_data(path, profile=profile, start=..., end=..., interval=...)`. Warnings from
   validation are summarized once on stderr. A date-only panel needs the profile (the profile is
   always resolved first).
5. **Instruments.** `--instruments` if given.
6. **Period.** `--start`/`--end` become `BacktestConfig.start`/`end` (semantics in
   [01 §11](01_conventions.md#11-common-input-rules)).

Every one of these steps is a library call; `common.rs` only wires them and returns a plain
`RunInputs` object **[proposed name]**.

---

## 2. `vth backtest`

Alias: `simulate` (hidden in `--help`; Q-05 recommends keeping one alias).

**Purpose.** Run one backtest of one alpha, store it, and print the metrics, diagnostics and the
assumptions block.

### 2.1 Flags (in addition to the shared run flags)

| Flag | Default | Meaning |
|---|---|---|
| `--cash FLOAT` | `10000` | Initial cash in the profile currency. (Spec 13 §4.2 shows `1000000000`; Spec 10 §3 and decision D-31 say `10000`. See [10_open_points.md](10_open_points.md).) |
| `--fill-at next_open\|next_close` | `next_open` | Fill convention. |
| `--slippage-bps FLOAT` | `5` | Buys fill this much above, sells this much below the reference price. |
| `--max-volume-pct FLOAT` | off | A fill cannot exceed this fraction of the bar's volume. |
| `--risk FILE` | none | `RiskConfig` YAML ([Spec 09](../../specs/09_RISK_AND_WEIGHT_PIPELINE.md) §2.2). |
| `--position-mode MODE` | per `RiskConfig` | One of `long_only`, `short_only`, `long_short`, `long_short_balanced`. |
| `--max-gross-leverage FLOAT` | `1.0` | `RiskConfig.max_gross_leverage`. |
| `--max-asset-weight FLOAT` | off | `RiskConfig.max_asset_weight`. |
| `--stop-loss-pct FLOAT` | off | `RiskConfig.stop_loss_pct` (`0.05` = 5%). |
| `--take-profit-pct FLOAT` | off | `RiskConfig.take_profit_pct`. |
| `--trailing-stop-pct FLOAT` | off | `RiskConfig.trailing_stop_pct`. |
| `--max-dd-pct FLOAT` | off | `RiskConfig.max_portfolio_dd_pct`. |
| `--combine "a=0.4,b=0.6"` | none | Blend registered alphas (`combine_alphas(weights, normalize=True)`) instead of `--alpha`. |
| `--compare` | off | Also run the raw and benchmark variants; output is `vt.compare.v1`. |
| `--benchmark SPEC` | auto | `equal_weight`, `buy_hold:SYMBOL`, `none`. Auto: `equal_weight` for several symbols, `buy_hold:<symbol>` for one. |
| `--no-check` | off | Skip the look-ahead pre-check; the stored run has `checked = false`. |
| `--save / --no-save` | `--save` | Store the run in the snapshot store. |
| `--rerun` | off | Do not reuse an identical stored run. |
| `--out DIR` | none | Also write `equity.parquet`, `trades.parquet`, `positions.parquet`, `result.json` to a directory. |
| `--note TEXT` | none | Free text stored with the run. |
| `--curve-points N` | `500` | Maximum points of `equity_curve` in the JSON output. |

Fields of `RiskConfig` with no flag (`max_sector_weight`, `atr_stop_mult`, `atr_stop_period`,
`max_holding_bars`, `stop_cooldown_bars`, `stop_execution`, `daily_loss_limit_pct`) are set through
`--risk FILE`. Likewise `BacktestConfig` fields `rebalance_tolerance_pct`, `cash_buffer_pct`,
`risk_free_rate`, `check_samples` and `record_positions` keep their defaults on the command line.

### 2.2 Behaviour

1. Resolve inputs (section 1.1).
2. **Build `RiskConfig`:** start with `RiskConfig()`; apply `--risk FILE`; apply the individual flags.
   Precedence: defaults < file < flags. Validation errors are `CONFIG_ERROR` and happen **before** any
   computation ([Spec 09](../../specs/09_RISK_AND_WEIGHT_PIPELINE.md) §2.1).
3. **Build `BacktestConfig`** from `--cash`, `--fill-at`, `--slippage-bps`, `--max-volume-pct`,
   `--start`, `--end`, and `check = not --no-check`.
4. **Reuse check.** Unless `--rerun` or `--no-save`: compute `config_hash`
   ([Spec 12](../../specs/12_OPTIMIZATION_AND_SNAPSHOTS.md) §5.2) and call
   `store.find_by_config_hash`. If a run exists, print the stored result with the stderr notice
   `reused run <id>` and `reused: true`, and stop. `config_hash` includes the custom operators
   (`operators`, Spec 12 §5.2): a changed operator file gives a new run. When an operator's source
   cannot be identified, or the operator set changed during the run, the run is stored but never
   reused: the result carries `not_reused` and stderr says `run <id> is not reused next time: ...`.
   A stored run marked `diagnostics.reuse`, or with unreadable diagnostics, is never reused.
5. Call `backtest(...)` (or `compare(...)` with `--compare`). The engine runs the prefix pre-check
   (5 bars) first; on failure it raises `LookaheadBiasError` and nothing is simulated (exit 3).
   The pre-check evaluates the alpha in fresh processes; the run's own weights must then equal the
   fresh full run's, row by row, or the run fails with `LookaheadBiasError` (exit 3) before
   anything is simulated ([Spec 06](../../specs/06_CAUSALITY_AND_PARITY.md) §3.5 and §3.6).
6. Unless `--no-save`: `store.save_backtest(result, note=...)` (`save_comparison` for `--compare`),
   which returns the run id.
7. If `--out`: `result.to_parquet(DIR)`.
8. Render: Markdown summary or `--json` document. Downsample `equity_curve` to at most
   `--curve-points` points, always keeping the first and last point **[proposed]**.

Special cases **[proposed]**:

| Case | Behaviour |
|---|---|
| `--no-save` | No database file is created or read; no reuse lookup; `run_id` is `null` and `reused` is `false`. |
| `--benchmark` without `--compare` | `CONFIG_ERROR` ("--benchmark needs --compare"). |
| `--combine` together with `--alpha` or `--strategy` | `CONFIG_ERROR`. Components are registered alphas found in `--alphas-dir`; their default parameters are used. The run's alpha name is `combo(a=0.4,b=0.6)`. |
| `--compare --benchmark none` | `variants.benchmark` is `null`. |

### 2.3 Errors

| Situation | `error.code` | Exit |
|---|---|---|
| No `--alpha`/`--strategy`/`--combine` | `CONFIG_ERROR` | 1 |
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
    "reused": false,
    "alpha": "sample_momentum",
    "params": {"lookback": 20, "ema_span": 50, "top_pct": 0.2},
    "profile": "binance_spot",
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
    "trades_count": 214
  }
}
```

`equity_curve` points are `[datetime, equity, drawdown]` (drawdown is a negative fraction or 0).
`trades_count` equals `metrics.trades`. Trades and positions are not in this document; get them with
`vth runs export` ([03_runs.md](03_runs.md)) or `--out`.

### 2.6 NDJSON

`--ndjson`: `start` (command `backtest`), `progress` events for the stages `check`, `signal`, `ledger`
(**[proposed]** stage names), then `result` with the same payload as `--json` (schema `vt.backtest.v1`
or `vt.compare.v1`). See [01 §8](01_conventions.md#8-ndjson-events).

### 2.7 `--compare` JSON (`vt.compare.v1`)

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
vth backtest -a sample_momentum
vth backtest -a sample_momentum --set lookback=25 --cash 20000 --risk risk.yaml --compare
vth backtest -s alphas/trend_atr.py -p binance_spot -d data/binance_1h.parquet --json
vth backtest -a sample_momentum --start 2025-03-01 --end 2025-06-01 --no-save --json
vth backtest --combine "cs_momentum=0.6,liquidity_reversal=0.4" -p binance_spot_longshort \
    --position-mode long_short_balanced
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
3. Render. Exit code `0` when `report.ok()` (prefix `PASS` and lookback not `DECLARED_TOO_SMALL`),
   otherwise `3` (see [01 §7](01_conventions.md#7-report-commands-check-validate-lint-proposed)).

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
full sample). The final line is `Result: ok` or `Result: failed`; on failure stderr gets
`Error [CHECK_FAILED]: ...` and the exit code is 3.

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
    "alpha_eval_seconds": 0.084
  }
}
```

A failing check prints the **error** envelope with `code: CHECK_FAILED` (exit 3), and
`error.details` holds this same object with `ok: false`. A mismatch is
`{"datetime": "...", "symbol": "...", "full_value": 0.4, "prefix_value": 0.0}` **[proposed field names]**.

### 3.5 Examples

```bash
vth check --alpha sample_momentum                     # 30 bars, lookback measurement
vth check --alpha sample_momentum --full              # every bar
vth check --alpha trend_atr --set slow_span=60 --max-lookback 8192
vth check --alpha sample_momentum --json
```

---

## 4. `vth optimize`

**Purpose.** Run a grid of parameter combinations of one alpha, rank them on a **training** period,
and report the same metrics on a **held-out test** period next to them
([Spec 12](../../specs/12_OPTIMIZATION_AND_SNAPSHOTS.md)). Never show in-sample numbers alone unless
`--no-split` is given.

### 4.1 Flags

Shared run flags (section 1), the `backtest` flags for cash, fills and risk (`--cash`, `--fill-at`,
`--slippage-bps`, `--max-volume-pct`, `--risk`, `--position-mode`, `--max-gross-leverage`,
`--max-asset-weight`, `--stop-loss-pct`, `--take-profit-pct`, `--trailing-stop-pct`, `--max-dd-pct`,
`--note`, `--save/--no-save`, `--rerun`), plus:

| Flag | Short | Default | Meaning |
|---|---|---|---|
| `--grid SPEC` | `-g` | repeatable | `NAME=VALUES`, see 4.2. |
| `--constraint EXPR` | | none | Boolean expression over parameter names. |
| `--config FILE` | `-c` | none | Experiment YAML (4.3). Flags override it. |
| `--experiment -` | | none | Experiment YAML as text on standard input (4.3); the keys of an experiment file except `source` and `instruments`. Flags override it. |
| `--objective KEY` | `-o` | `sharpe_ratio` | Any metric key (`vth metrics list`). Larger is better. |
| `--min-trades N` | | `10` | A step with fewer training fills is not eligible. |
| `--test-frac F` | | `0.3` | The last fraction of bar times is the test period. |
| `--test-start DATE` | | none | First test bar; overrides `--test-frac`. |
| `--no-split` | | off | Rank on the whole period; output is labelled "in-sample only". |
| `--max-combos N` | | `5000` | Safety limit; more combinations is `CONFIG_ERROR` stating the count. |
| `--jobs N` | `-j` | `1` | Worker threads. Results are identical to `--jobs 1`. |
| `--top N` | | `10` | Rows shown in the table and included in JSON. |
| `--top-k-artifacts N` | | `5` | Number of steps whose equity curves are stored. |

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
  initial_cash: 10000
  slippage_bps: 5
risk:
  max_gross_leverage: 1.0
```

- Top-level keys are the long flag names in snake_case (`alpha`, `strategy`, `data`, `profile`,
  `instruments`, `objective`, `min_trades`, `test_frac`, `test_start`, `no_split`, `max_combos`,
  `jobs`, `grid`, `constraint`, `backtest`, `risk`) **[the keys above the grid are in the spec
  example; the full list is proposed]**.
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
4. `optimize(...)` with `progress` set to a callback `(done, total, step_summary)`; the CLI turns it
   into the stderr bar or NDJSON `progress` events (including `best`).
5. A combination that raises is stored with its `error` and the sweep continues.
6. The prefix pre-check runs for the first combination and for the best-ranked one. `LookaheadBiasError`
   is exit 3. With the check on, every trial's weights (and, with walk-forward, every train trial
   and every test fold) are compared with a fresh process's on the same data before they are
   simulated; a difference fails the run with `LookaheadBiasError` (exit 3)
   ([Spec 06](../../specs/06_CAUSALITY_AND_PARITY.md) §3.6).
7. Unless `--no-save`: `store.save_optimization(result, note=...)` (written atomically at the end).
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
    "reused": false,
    "alpha": "trend_atr",
    "profile": "binance_spot",
    "objective": "sharpe_ratio",
    "in_sample_only": false,
    "split": {
      "at": "2025-05-08T01:00:00Z",
      "train": {"start": "2025-01-01T01:00:00Z", "end": "2025-05-08T00:00:00Z", "bars": 3000},
      "test":  {"start": "2025-05-08T01:00:00Z", "end": "2025-06-30T00:00:00Z", "bars": 1320}
    },
    "combinations": 60,
    "eligible": 52,
    "overfit": {
      "combinations": 60,
      "rank_correlation": 0.18,
      "best_train": 1.21,
      "best_test": 0.44,
      "test_percentile_of_best": 0.35,
      "warning": "Ranking does not hold out of sample; treat the best parameters as untrustworthy."
    },
    "steps": [
      {
        "rank": 1, "idx": 17,
        "params": {"fast_span": 8, "slow_span": 20, "atr_period": 14},
        "eligible": true, "error": null,
        "metrics": {"sharpe_ratio": 1.21, "cagr": 0.142, "max_drawdown": -0.098, "trades": 142},
        "test_metrics": {"sharpe_ratio": 0.44, "cagr": 0.041, "max_drawdown": -0.123, "trades": 51}
      }
    ]
  }
}
```

`metrics` and `test_metrics` hold the full metric dictionaries (shortened above). With `--no-split`:
`split` is `null`, `in_sample_only` is `true`, `test_metrics` is `null` in every step, and `overfit`
contains only `combinations` **[proposed]**. `steps` holds the top `--top` steps in rank order.
`in_sample_only` is an additive field **[proposed]** (adding a field is allowed within `v1`).

### 4.7 NDJSON

`--ndjson` emits `start` (`total` = number of combinations), one `progress` per finished combination
(with `best`), optional `notice` (for example `reused run ...`), and `result` (`vt.optimize.v1`). Spec 13
§9 requires at least one `progress` event.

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
