# 09. Agent Cookbook: Driving `vth` from a Program or an AI Agent

For a program or agent that **uses** the CLI. Everything here follows from
[01_conventions.md](01_conventions.md); the exact fields are in [07_json_schemas.md](07_json_schemas.md).
Examples are illustrative.

## 1. Rules of thumb

1. **Read the default text output** when you only need to understand a result. Add `--json` only when a
   program must parse it. Never parse the text output.
2. stdout is the result and nothing else. stderr is for humans and progress. Parse stdout only.
3. Branch on the **exit code first**, then on `error.code`.
4. Use `--ndjson` for long commands (`optimize`, `data download`, `data refresh`, `check`) so you can show
   progress and cancel (`SIGTERM`).
5. Do not pass `--no-check` or `--unsafe-imports` to make an error go away. A `LOOKAHEAD` error means the
   alpha is wrong; fix the alpha.
6. Quote the assumptions block and the **test** metrics when you report a result. Never present
   in-sample (training) numbers as expected performance.
7. Name a dataset by its id and give a file on standard input (`-`). A command reads a path you name
   only when a person typed it on their own terminal, so `alphas lint FILE`, `data inspect FILE`,
   `--fields-file FILE` and `runs export -o FILE` are refused to a program; `alphas lint -`,
   `data import - --filename NAME`, `--fields-file -` and `runs export` to stdout work.

## 2. Exit codes

| Exit | Meaning | What to do |
|---|---|---|
| 0 | Success | Read `data` |
| 1 | You must change something | Read `error.code` and `error.message`; fix the input and retry |
| 2 | A bug in the CLI | Do not retry blindly; report the message (with `VT_DEBUG=1` set, `error.details.traceback` holds the traceback) |
| 3 | A check failed | `LOOKAHEAD` or `CHECK_FAILED`: fix the alpha, then re-run `vth check` |
| 4 | Cancelled | Nothing was left behind; existing outputs are unchanged |
| 5 | A connector or venue failure you may retry (`CONNECTOR_RATE_LIMITED`, `VENUE_UNAVAILABLE`, `ORDER_UNKNOWN`) | Wait `error.details.retry_after` seconds when it is there; reconcile an `ORDER_UNKNOWN` with `vth connectors orders` and `fills` before sending again |

| `error.code` | Typical action |
|---|---|
| `CONFIG_ERROR` | A flag or file is wrong; the message names it |
| `PROFILE_INVALID` | Fix the fields in `error.details.problems`, then `vth profiles validate - < FILE` |
| `DATA_ERROR` | `vth data validate ID`; check the symbol or dataset name |
| `ALPHA_NOT_FOUND` | `vth alphas list`; the message lists close matches |
| `ALPHA_IMPORT` | Use only `vector_trading`, `math`, `typing`, `__future__`; run `vth alphas lint - < FILE` |
| `ALPHA_OUTPUT`, `BANNED_METHOD` | Return a finite `Series` built from `df`; use per-symbol rolling or `ta.cs_*` operators |
| `ALPHA_ERROR` | Unknown `--param` name; `vth alphas show NAME` lists the parameters |
| `STORE_ERROR` | Unknown or ambiguous run id, or an incompatible database file |
| `LOOKAHEAD` | The alpha uses future data. Fix it. |
| `CANCELLED` | You (or the user) cancelled |

## 3. A research session

```bash
# 0. See what is there
vth version
vth alphas list
vth profiles list
vth data list                      # datasets
vth data show sample_vn30_panel    # one dataset: symbols, interval, range

# 1. Write an alpha (one file per alpha, file name = alpha name)
vth alphas new my_alpha            # then edit alphas/my_alpha.py
vth alphas lint - < alphas/my_alpha.py

# 2. Prove it is causal and measure its lookback
vth check -a my_alpha              # exit 3 on failure

# 3. Backtest, then the raw/managed/benchmark comparison
vth backtest -a my_alpha
vth compare -a my_alpha

# 4. Sweep parameters (train/test split by default)
vth optimize -a my_alpha -g "lookback=10..40:10" -g "ema_span=[30,50,100]" --top 5

# 5. Read the stored result, ordered by the held-out metric
vth runs list --alpha my_alpha
vth runs show <run id> --order-by test_sharpe_ratio --desc --min-trades 30
```

Report: the best **training** parameters, their **test** metrics, `overfit.rank_correlation`, the
overfitting warning if present, the number of trades, and the assumptions block.

## 4. Parsing JSON with `jq`

```bash
# Metrics of a backtest
vth backtest -a sample_momentum --json | jq '.data.metrics | {sharpe_ratio, max_drawdown, trades}'

# Fail a script on a look-ahead
vth check -a my_alpha --json > check.json || { jq -r '.error.code + ": " + .error.message' check.json; exit 1; }

# Best step of an optimization with its test metrics
run=$(vth optimize -a trend_atr -g "fast_span=[8,10,12]" --json | jq -r '.data.run_id')
vth runs show "$run" --json \
  | jq '.data.steps.items[0] | {params, train: .train_metrics.sharpe_ratio, test: .test_metrics.sharpe_ratio}'

# Is the ranking trustworthy?
vth runs show "$run" --json | jq -r '.data.run.metrics.warning // "no warning"'

# All run ids of one alpha, newest first
vth runs list --alpha trend_atr --json | jq -r '.data.items[].id'
```

### 4.1 Reading every page of a list

```bash
page=1
while :; do
  out=$(vth runs list --page "$page" --page-size 50 --json) || break
  echo "$out" | jq -r '.data.items[].id'
  total=$(echo "$out" | jq '.data.total')
  [ $((page * 50)) -ge "$total" ] && break
  page=$((page + 1))
done
```

### 4.2 Python

```python
import json
import subprocess

def vth_json(*args: str) -> dict:
    proc = subprocess.run(["vth", *args, "--json"], capture_output=True, text=True, check=False)
    doc = json.loads(proc.stdout)                 # stdout is always exactly one JSON document
    if not doc["ok"]:
        raise RuntimeError(f'{doc["error"]["code"]}: {doc["error"]["message"]}')
    return doc["data"]

metrics = vth_json("backtest", "-a", "sample_momentum", "--no-save")["metrics"]
```

Use an argument list, never a shell string.

## 5. Long commands with progress and cancel

The source `binance` is a plugin. A person installs it once: `vth plugins install equitysi/binance-market-data`.

```bash
vth data download --id binance_1h -s binance -m spot-usdt --symbols BTCUSDT,ETHUSDT --interval 1h \
    --start 2025-01-01 --ndjson | while read -r line; do
  case $(echo "$line" | jq -r .event) in
    progress) echo "$line" | jq -r '"\(.percent)%  \(.label // "")"' ;;
    result)   echo "done" ;;
    error)    echo "$line" | jq -r '.error.code' ;;
  esac
done
```

Event order: `start`, any number of `progress` and `notice`, then exactly one terminal event
(`result`, or `error`; a cancel produces `cancelled` followed by `error`). `percent` never decreases
and is `100.0` only in the result. To cancel, send `SIGTERM` to the `vth` process: it stops within 2
seconds, deletes its temporary files, leaves existing data untouched and exits with 4.

## 6. Working with stored runs

| Goal | Command |
|---|---|
| Re-run an identical command without recomputing | Run it again; the stored run is reused (`reused: true`). Add `--rerun` to force a new run. |
| Do not store a throwaway run | `--no-save` (the database file is not touched) |
| Get the equity curve for plotting | `vth runs export 3fa2 --what equity --format csv > equity.csv` |
| Get the trades | `vth runs export 3fa2 --what trades --format csv > trades.csv` |
| Compare raw vs managed | `vth compare -a NAME`, then `vth runs export ID --variant raw ...` |
| Remove a run | `vth runs delete 3fa2 --yes` |

## 7. Honesty checklist before reporting a result

- [ ] The pre-check ran (`diagnostics.checked` is `true`); never skip it.
- [ ] You show test-period metrics next to training metrics, or say "in-sample only".
- [ ] You state the number of combinations tried; many trials make a lucky winner likely.
- [ ] You say when a result rests on few trades (`metrics.trades`).
- [ ] You include the assumptions block: next-bar-open fills, flat slippage, no funding or borrow cost
      (shorts are free in the simulator), no price limits, no taxes.
- [ ] You do not claim the numbers predict live performance.
