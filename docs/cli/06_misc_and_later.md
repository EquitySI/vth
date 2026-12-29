# 06. Catalog Commands and Later Milestones: `ta`, `metrics`, `version`, `ui`, `signal`, `paper`

Sources: [Spec 13](../../specs/13_CLI.md) §2, §5; [Spec 05](../../specs/05_TA_OPERATOR_CATALOG.md) §3;
[Spec 10](../../specs/10_BACKTEST_ENGINE.md) §5; [Spec 15](../../specs/15_PAPER_TRADING.md) §2, §8, §9;
[Spec 16](../../specs/16_WEB_UI.md) §8. Common rules: [01_conventions.md](01_conventions.md).
Tags: **[spec]** / **[proposed]** ([legend](README.md#2-legend)). Numbers are illustrative.

---

# Part A. Catalog commands (M1, M2)

## A1. `vth version`

Must run in **under 0.2 seconds**. The values are compile-time constants of the Rust build (package
version, Polars crate version) plus the interpreter version passed by the launcher; it reads no files.
See [08 §6](08_implementation_guide.md#6-start-up-time).

Markdown:

```markdown
## Version

| Field | Value |
|---|---|
| vector-trading | 0.1.0 |
| Python | 3.11.9 |
| Polars | 1.12.0 |
```

JSON (`vt.version.v1`):

```json
{"ok": true, "schema": "vt.version.v1", "data": {"version": "0.1.0", "python": "3.11.9", "polars": "1.12.0"}}
```

`vth --version` is not defined by the spec; `vth version` is the command.

## A2. `vth ta list`

Prints the operator catalog with the metadata of `@ta_op` ([Spec 05](../../specs/05_TA_OPERATOR_CATALOG.md) §3). The
causality checker uses `memory` to explain its findings. The command lists the operators that are
registered at run time (tier 1 in M1, tier 2 in M2); the catalog is **not** repeated in any other
document.

| Metadata | Values |
|---|---|
| `name` | `ts_*` (per symbol over a lookback), `cs_*` (per datetime), `tf_*` (single bar), `cdl_*` (candlestick), utilities (`ref`, `if_else`, `ts_latch`) |
| `kind` | `ts`, `cs`, `tf`, `cdl`, `util` |
| `memory` | `finite` (depends on exactly the last N bars), `decaying` (all history with geometrically shrinking weights), `cumulative` (depends on the first bar; unbounded) |
| `tier` | `1`, `2`, `3` |
| `params` | Parameters after the input series with defaults |
| `outputs` | Names of the returned Series, in order |

Markdown:

```markdown
## TA operators

| Name | Kind | Memory | Tier | Parameters | Outputs |
|---|---|---|---:|---|---|
| ts_bollinger | ts | finite | 1 | window=20, k=2.0 | upper, mid, lower, percent_b, bandwidth |
| ts_ema | ts | decaying | 1 | span=20 | ema |
```

JSON (`vt.ta.list.v1`); `params` entries are `{name, default}` **[proposed shape]**:

```json
{"ok": true, "schema": "vt.ta.list.v1",
 "data": {"items": [{"name": "ts_ema", "kind": "ts", "memory": "decaying", "tier": 1,
                     "params": [{"name": "span", "default": 20}], "outputs": ["ema"]}]}}
```

Items are sorted by name. There is no filter flag; use `jq` (`select(.kind=="cs")`).

## A3. `vth metrics list`

Prints the metric registry (`METRICS` in the Rust core, `crates/vt-core/src/metrics.rs`, exposed by the library): the key, and a one-line description. The
keys are valid values for `vth optimize --objective` and for `vth runs show --order-by` (for the
step columns). Larger is better for every objective (`max_drawdown` is negative, so larger means shallower).

The registry holds exactly these keys at M1 ([Spec 10](../../specs/10_BACKTEST_ENGINE.md) §5; descriptions are
**[proposed wording]**):

| Key | Description |
|---|---|
| `total_return` | Final equity divided by initial cash, minus 1 |
| `cagr` | Compound annual growth rate over the calendar span |
| `annual_volatility` | Standard deviation of daily returns times the square root of trading days per year |
| `sharpe_ratio` | Mean excess daily return over its standard deviation, annualized |
| `sortino_ratio` | Mean excess daily return over downside deviation, annualized |
| `max_drawdown` | Worst peak-to-trough fall of equity (a negative fraction) |
| `max_drawdown_days` | Longest stretch in calendar days from a peak to its recovery |
| `calmar_ratio` | CAGR divided by the absolute maximum drawdown |
| `var_95` | 5th percentile of daily returns |
| `trades` | Number of fills |
| `round_trips` | Number of fills that closed or reduced a position |
| `win_rate` | Share of round trips with positive realized PnL net of fees |
| `profit_factor` | Sum of winning round-trip PnL over the absolute sum of losing ones |
| `avg_win_loss_ratio` | Mean winning PnL over the absolute mean losing PnL |
| `turnover` | Traded value over twice the mean equity, annualized |
| `avg_gross_exposure` | Mean gross exposure over bars |
| `avg_net_exposure` | Mean net exposure over bars |
| `fees_paid` | Total fees in account currency |
| `fee_rate` | Fees paid divided by initial cash |

JSON (`vt.metrics.list.v1`): `{"items": [{"key": "sharpe_ratio", "description": "..."}]}`. Markdown: a
`| Key | Description |` table under `## Metrics`.

---

# Part B. Web UI (M4)

## B1. `vth ui`

Starts the server on `127.0.0.1` and opens the web UI in the browser
(`vector_trading/cli/commands/serve.py`, with `vth tui` and `vth serve`). The web app contains no
trading logic: it calls the same commands through the server's gateway
([Spec 28](../../specs/28_CLI_CORE_AND_CLIENTS.md)).

| Flag | Default | Meaning |
|---|---|---|
| `--port N` | `8000` | Port, 1 to 65535. |
| `--no-open` | off | Do not open the browser. |

Behaviour:

1. Print `Vector Trading Harness on http://127.0.0.1:<port>` on **stderr** and, unless
   `--no-open`, open that URL in the browser after 1.5 seconds.
2. Serve the API and the built web app from the same process (uvicorn) until it is stopped. The
   server reads the web app from `vector_trading/webui/` in an installed wheel and from `web/dist`
   in a source checkout (`vector_trading/server/app.py`).
3. When the server stops, the result is the `vt.ui.v1` document, `{"url": "http://127.0.0.1:<port>"}`.

`vth ui` binds only to `127.0.0.1`; `vth serve` takes `--host` and the access options of
[`docs/server_access.md`](../server_access.md). `vth tui` starts the separate `vth-tui` program
(found on `PATH`, `pbt-tui` as the fallback until 0.3.0, or `--binary PATH`). <!-- legacy name until 0.3.0 -->

Development alternative: `cd web && npm install && npm run dev`.

---

# Part C. Signal and paper trading (M5)

Safety statement ([Spec 15](../../specs/15_PAPER_TRADING.md) §1, decisions D-26 and D-110): `signal`
places nothing; `paper` fills orders in a simulator. `vth connectors` sends an order to a venue only
under the gates of [Spec 33](../../specs/33_LIVE_CONNECTORS.md) (section 14.4). `signal` and `paper`
download only public market data.

## C1. `vth signal`

**Purpose.** One-shot. Evaluate the alpha on a data file and print the target weights and the order
intents for the **latest bar**, given a holdings file. It is also the integration point for a user
with their own execution system: it can write the positions frame.

Flags: the shared run flags ([02 §1](02_run_commands.md#1-shared-run-flags)), plus:

| Flag | Default | Meaning |
|---|---|---|
| `--holdings FILE` | none (empty account) | CSV of current holdings with columns `symbol,qty` and optional `avg_price` **[proposed format]**. |
| `--cash FLOAT` | `10000` | Cash in the profile currency. |
| `--risk FILE` and the risk flags of `backtest` (`--position-mode`, `--max-gross-leverage`, `--max-asset-weight`, ...) | as `backtest` | Weight pipeline settings **[proposed]**. |
| `--no-check` | off | Skip the prefix pre-check **[proposed]**. |
| `--out FILE` | none | Write the positions frame of the latest bar to Parquet. |

Behaviour:

1. Resolve inputs; evaluate the alpha once on the whole panel; take the **latest bar time**.
2. Apply the weight pipeline with a fresh `RiskState` (stops and breakers need history and are not
   evaluated; only the mandate, concentration and gross steps apply **[proposed limitation]**).
3. Build the account view from `--cash` and the holdings valued at that bar's raw closes; call the
   reconciler; collect the intents and rejections.
4. Print. Nothing is stored. The result equals what a backtest would have decided on that bar.

Markdown:

```markdown
## Signal: cs_momentum

| Field | Value |
|---|---|
| Decision time | 2025-06-30T00:00:00Z |
| Alpha | cs_momentum |
| Profile | binance_spot (USDT) |

### Targets

| Symbol | Raw weight | Target weight | Rule |
|---|---:|---:|---|
| SYM02USDT | 1.0000 | 0.2000 | GROSS_SCALE |
| SYM05USDT | 1.0000 | 0.2000 | GROSS_SCALE |

### Order intents

| Symbol | Delta quantity |
|---|---:|
| SYM02USDT | 12.5 |
| SYM05USDT | -3.0 |

### Rejections

| Symbol | Wanted | Allowed | Code |
|---|---:|---:|---|
| SYM07USDT | 0.4 | 0 | BELOW_MIN_NOTIONAL |
```

Weights in the targets table use 4 decimals **[proposed]**. Empty sections print `None.`

JSON (`vt.signal.v1`; `rejections` use the `Rejection` fields of Spec 03 §5):

```json
{"ok": true, "schema": "vt.signal.v1",
 "data": {"datetime": "2025-06-30T00:00:00Z", "alpha": "cs_momentum", "profile": "binance_spot",
          "targets": [{"symbol": "SYM02USDT", "raw_weight": 1.0, "target_weight": 0.2, "rule": "GROSS_SCALE"}],
          "intents": [{"symbol": "SYM02USDT", "delta_qty": 12.5}],
          "rejections": [{"datetime": "2025-06-30T00:00:00Z", "symbol": "SYM07USDT", "wanted_qty": 0.4,
                          "allowed_qty": 0.0, "code": "BELOW_MIN_NOTIONAL"}]}}
```

With `--out`, a `positions_output` field names the file **[proposed additive field]**.

Example: `vth signal --alpha cs_momentum --data data/crypto_1h.parquet --profile binance_spot --holdings holdings.csv --cash 10000 --json --out positions.parquet`

## C2. `vth paper`

**Purpose.** Run the same alpha on bars as they close and turn its targets into **simulated** orders on
one simulated account. A paper track record can be compared with the backtest.

State: one SQLite file, default `./paper.sqlite3`; `--state PATH` on every `paper` command selects
another **[proposed flag]**. Control commands write a `control` row (`running`/`paused`/`stopped`) in
that file; the loop reads it every iteration and at least once a second while waiting for bars. **No
network port is opened.** Creating a file named `STOP` next to the state database also stops the
session.

### `vth paper start`

| Flag | Default | Meaning |
|---|---|---|
| `--alpha`, `--strategy`, `--set`, `--profile`, `--instruments`, `--unsafe-imports` | as `backtest` | Alpha and venue. |
| `--feed SPEC` | required | `replay:PATH` (a Parquet panel) or `binance:SYM1,SYM2,...` (public closed bars). |
| `--interval I` | from the feed | Bar interval for the Binance feed. |
| `--from DATE` | feed start | Replay start. |
| `--speed VALUE` | `max` | Replay speed: `max` or a multiple of real time **[proposed semantics]**. |
| `--cash FLOAT` | `10000` | Initial cash. |
| `--max-order-value FLOAT` | **required** | Maximum value of one order; larger intents are reduced and flagged. |
| `--risk FILE` and the risk flags of `backtest` | as `backtest` | Risk settings. |
| `--base-url URL` | Binance default | For the Binance feed. |
| `--state PATH` | `./paper.sqlite3` | State file. |
| `--new-session` | off | Allow a different alpha/profile/feed than the stored session; archives the old file. |

`start` **refuses to start** unless: the alpha passes the prefix test on the seed history, a lookback is
known (measured or declared) and the feed can supply that much history, and `--max-order-value` is
given. Only `fill_at: next_open` is supported. On restart with an existing state file it reloads the
account and risk state, seeds the buffer, writes a `RESTART` event and continues; when the rebuilt account
makes other fills than the file holds (after an upgrade that sizes orders differently), it first rewrites the
stored `fills` and `equity` rows to the rebuilt account's and writes one `HISTORY_RECONCILED` event with the
row counts; a halted drawdown breaker stays halted until `vth paper resume --clear-breaker`.

The command runs until the replay ends, the feed fails, or the session is stopped. At the end it prints
the final `vt.paper.status.v1` document **[proposed]**. With `--ndjson`: `start` (`command: paper.start`),
one `progress` per processed bar (`stage: bar`, `label`: the bar datetime, `done`/`total` for replay,
`total: null` for a live feed), `notice` for session events (`STALE_BAR`, `ORDER_REJECTED`, `ALPHA_ERROR`,
...), then `result` **[proposed]**. `SIGTERM` is the same as `paper stop`.

### `vth paper status`

Prints the current state; works while the session runs in another process.

Markdown:

```markdown
## Paper session

| Field | Value |
|---|---|
| Session | 20250701-0912 |
| Alpha | trend_atr |
| Profile | binance_spot (USDT) |
| Feed | binance:BTCUSDT,ETHUSDT (1h) |
| Control state | running |
| Last bar | 2025-07-01T09:00:00Z |
| Equity | 10,142.55 |
| Cash | 4,310.20 |
| Breaker | none |

### Positions

| Symbol | Qty | Avg price | Market value | Unrealized PnL |
|---|---:|---:|---:|---:|
| BTCUSDT | 0.06 | 93,500.00 | 5,610.00 | 38.40 |

### Open orders

None.
```

JSON (`vt.paper.status.v1`; the nested shapes are **[proposed]**):

```json
{"ok": true, "schema": "vt.paper.status.v1",
 "data": {"session": {"id": "20250701-0912", "started_at": "2025-07-01T09:12:00Z", "alpha": "trend_atr",
                      "params": {"fast_span": 10, "slow_span": 30}, "profile": "binance_spot",
                      "feed": "binance:BTCUSDT,ETHUSDT", "lookback": 400},
          "control_state": "running", "last_bar": "2025-07-01T09:00:00Z",
          "equity": 10142.55, "cash": 4310.2,
          "positions": [{"symbol": "BTCUSDT", "qty": 0.06, "avg_price": 93500.0,
                         "market_value": 5610.0, "unrealized_pnl": 38.4}],
          "open_orders": [], "breaker": {"state": "none", "since": null}}}
```

### `vth paper pause`, `vth paper resume [--clear-breaker]`, `vth paper stop [--flatten]`

Each writes the `control` row and returns at once. `stop --flatten` closes all positions in the simulator
first. `resume --clear-breaker` also clears a halted drawdown breaker. A missing state file is
`PAPER_ERROR` ("no paper session found at ./paper.sqlite3") **[proposed]**.

JSON (`vt.paper.control.v1`, **[proposed schema]**):

```json
{"ok": true, "schema": "vt.paper.control.v1",
 "data": {"control_state": "stopped", "flatten_on_stop": true, "updated_at": "2025-07-01T10:00:00Z"}}
```

Markdown: `## Paper session stopped` with the same fields as a record table.

### Examples

A feed of `binance` needs the source's plugin: `vth plugins install equitysi/binance-market-data`.

```bash
vth paper start --alpha cs_momentum --profile binance_spot --feed replay:data/crypto_1h.parquet \
                --from 2025-01-01 --speed max --cash 10000 --max-order-value 2000
vth paper start --alpha trend_atr --profile binance_spot --feed binance:BTCUSDT,ETHUSDT,SOLUSDT \
                --interval 1h --cash 10000 --max-order-value 2000
vth paper status --json
vth paper stop --flatten
```

# Part D. Deferred

`vth tui` (the optional two-screen terminal monitor, [Spec 17](../../specs/17_TERMINAL_UI.md), M6) is not in
the command tree of Spec 13. If implemented it prints a clear hint when the `tui` feature is
missing.
