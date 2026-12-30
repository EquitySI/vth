# Spec 15: Paper Trading

| | |
|---|---|
| **Status** | Ready for M5. The feeds are datasets (section 5 has the note): `dataset:ID`, `dataset:ID:follow` and `live:SOURCE:MARKET:SYMBOLS[:INTERVAL]`. Section 10: a custom broker is a connector of [Spec 33](33_LIVE_CONNECTORS.md). |
| **Milestone** | M5. May start as soon as M2 is accepted; it does not need M3. |
| **Owner lane** | LIV |
| **Code** | Rust: the shared `Simulator::step` of `crates/vt-core/src/sim/`; Python over `_core`: `vector_trading/services/paper.py` (the loop, the dataset feed, the state file and the signal path; a live feed downloads through `services/downloads.py`), `vector_trading/cli/commands/paper.py` (`signal` and `paper`) |
| **Depends on** | [06](06_CAUSALITY_AND_PARITY.md), [08](08_SIMULATED_ACCOUNT_AND_RECONCILER.md), [09](09_RISK_AND_WEIGHT_PIPELINE.md), [10](10_BACKTEST_ENGINE.md), [14](14_DATA_LOADING_AND_INGESTION.md) |
| **Install** | Nothing extra: a live feed uses the data sources of [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md), part of the wheel |
| **Scope decision** | [D-31 to D-34](24_DECISIONS_AND_OPEN_QUESTIONS.md): paper trading on public market data. **Paper trading never sends an order to any exchange**; live orders go only through the connectors of [Spec 33](33_LIVE_CONNECTORS.md). |

---

> **Language.** All of it is Rust: the simulated broker, fill model, risk state, order-level checks
> and idempotent ids (`PaperCore`, built on the same `Simulator::step` as the backtest ledger), the
> loop, the bar buffer, the feeds (replay, Binance REST and stream through blocking I/O and threads,
> no async runtime) and the SQLite state database. Python appears only in the alpha it calls, and,
> in M6, in optional **custom** feeds and brokers: Python classes that implement the `BarFeed` and
> `Broker` protocols of section 4 are adapted to the Rust traits by the alpha host
> ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 7). `PaperCore` state is serialized to JSON
> for the `account` and `risk_state` tables and restored on restart.

## 1. Goal and limits

Run the **same alpha** that was backtested, on bars as they close, and turn its targets into
**simulated** orders on one simulated account. The result is a paper track record that can be
compared with the backtest.

| In scope | Out of scope |
|---|---|
| One alpha (or one blend), one simulated account, one market profile per process | Several accounts or markets in one process |
| Bars from a replayed file or from Binance public market data | Tick or order-book reaction |
| Bar intervals of 1 minute and slower | Real orders on any exchange, including a test network |
| Market orders filled by the simulator at the next bar's open | Limit, TWAP, VWAP or passive orders |
| Restart safety, pause, stop, audit trail in SQLite | API keys, account endpoints, wallets |

A user who wants real execution can use `vth signal` (section 2) to export targets, or can write a
custom feed and broker later (section 9).

## 2. Two steps

| Step | Command | What it does | Risk |
|---|---|---|---|
| 1. Signal | `vth signal` | One shot. Evaluates the alpha on a data file and prints the target weights and the order intents for the latest bar, given a holdings file. Places nothing. | None |
| 2. Paper | `vth paper start` | A loop. Bars come from a feed, orders go to the simulated broker. | None |

`vth signal` is also the integration point for a user who already has an execution system: it writes
the positions frame ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md), section 4) and they take it from
there.

## 3. Components

```
 BarFeed ──► BarBuffer ──► alpha ──► weight pipeline ──► reconciler ──► order checks ──► Broker
 (replay or                              ▲                   ▲                              │
  binance)                           RiskState          account view  ◄──── fills, account │
                                         │                                                  │
                                         └──────────────► StateStore (paper.sqlite3) ◄──────┘
```

| Component | Module | Responsibility |
|---|---|---|
| `BarFeed` (protocol) | `vector_trading/services/paper.py` | Async stream of closed bars plus history. `ReplayFeed` reads a Parquet file. |
| `BinanceFeed` | `vt-io/src/binance/stream.rs` | History from the public REST API, live closed bars from the public WebSocket stream. Section 5. |
| `BarBuffer` | `vector_trading/services/paper.py` | Holds the last `capacity` bar times per symbol and produces a `DataFrame`. |
| `Broker` (protocol) | `vector_trading/services/paper.py` | Account state, order submission, fills. The extension point for custom venues. |
| `PaperBroker` | `vector_trading/services/paper.py` over `PaperCore` (`vt-core/src/paper/core.rs`) | The simulated broker: a `SimAccount` plus the fill model of the backtest, driven by the same `Simulator::step`. |
| `PaperEngine` | `vector_trading/services/paper.py` | The loop in section 6, with an injected clock. |
| `StateStore` | `vt-io/src/paper_state.rs` | SQLite persistence for restart and audit. |

Shared, unchanged from research: the registry, and the `weights`, `reconciler`,
`sim_account`, `risk/*` and `sim/fills` modules, all reached through the one `Simulator::step`.

## 4. Interfaces

### 4.1 `BarFeed`

```python
class BarFeed(Protocol):
    async def history(self, symbols: Sequence[str], bars: int) -> pl.DataFrame: ...   # panel schema
    def stream(self, symbols: Sequence[str]) -> AsyncIterator[BarBatch]: ...

@dataclass(frozen=True)
class BarBatch:
    datetime: datetime            # bar end, UTC
    bars: pl.DataFrame            # panel schema, all rows share this datetime
    complete: bool                # False if some symbols were missing when the grace period ended
```

A feed emits a batch when a bar interval ends and **only closed bars** are ever emitted. It waits up
to `grace_seconds` (default 5) for late symbols, then emits what it has.

### 4.2 `BarBuffer`

| Method | Rule |
|---|---|
| `BarBuffer(capacity)` | `capacity = ceil(lookback * 1.25) + 5`, where `lookback` is the alpha's measured or declared lookback |
| `seed(panel)` | Load history. Raises `PaperError` if fewer than `lookback` bar times are available. |
| `append(batch)` | Adds one bar time. A batch with a datetime not later than the newest one is ignored and logged (duplicate or out of order). Drops the oldest bar time when over capacity. |
| `to_dataframe()` | Sorted panel as a `DataFrame` with the right `interval` |
| `ready` | True when at least `lookback` bar times are held |

### 4.3 `Broker`

```python
class Broker(Protocol):
    async def connect(self) -> None: ...
    async def close(self) -> None: ...
    async def account(self) -> AccountSnapshot: ...
    async def submit(self, order: Order) -> OrderAck: ...      # idempotent on order.client_id
    async def cancel(self, client_id: str) -> None: ...
    async def open_orders(self) -> list[OrderState]: ...
    async def fills_since(self, cursor: str | None) -> tuple[list[Fill], str]: ...
```

**The broker is the source of truth** for cash and positions. `PaperEngine` builds a read-only view
with the account methods the reconciler needs (`equity`, `position_qty`, `max_open_qty`) from the
broker's snapshot, so the reconciler works unchanged.

### 4.4 `PaperBroker`

- Holds a `SimAccount` and a queue of submitted orders.
- When the next bar arrives, it fills queued market orders at that bar's **open** using
  the Rust fill model (`sim/fills.rs`) with the same slippage, fee and volume rules as the backtest (`fill_at: NEXT_OPEN`).
- It supports `NEXT_OPEN` only. Any other `fill_at` raises `ConfigError` at start.
- Because it uses the same code and the same timing as the backtest, the replay parity test is exact
  ([Spec 06](06_CAUSALITY_AND_PARITY.md), section 6).
- **One bar of latency is by design.** An order decided when bar *t* closes is filled at the open of
  bar *t+1*, exactly like the backtest. The paper session therefore does not claim to act at the
  closing price.

## 5. Binance public market data (`vt-io/src/binance/stream.rs`, `data/sources/binance.py`)

> Replaced. No Rust stream client exists: a paper session reads a dataset. `--feed dataset:ID`
> replays it, `dataset:ID:follow` follows a dataset that `vth data live ID` keeps current, and
> `live:SOURCE:MARKET:SYMBOLS[:INTERVAL]` downloads the recent history into the dataset
> `paper_<source>_<market>` and keeps it current, through the sources and downloads of
> [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md). A bar is traded only once the source says it
> closed. The rule below on public endpoints still holds.

Only **public market-data** endpoints are used. No API key, no signed request, no account or order
endpoint. A test greps the package for order endpoint paths and fails if any appears.

The values below are the starting design. A person verifies them against the venue's current
documentation (task `LIV-12`), because limits and URLs change.

| Item | Design |
|---|---|
| Base URL | `https://api.binance.com`, configurable with `--base-url`; the public market-data mirror `https://data-api.binance.vision` is an accepted value |
| History | `GET /api/v3/klines` with `symbol`, `interval`, `startTime`, `endTime`, `limit` (at most 1000 rows). Paginate by advancing `startTime` past the last row. |
| Filters | `GET /api/v3/exchangeInfo` for tick size, quantity step, minimum quantity, minimum order value per symbol. They become the instruments table. |
| Live bars | WebSocket combined stream `wss://stream.binance.com:9443/stream?streams=<symbol>@kline_<interval>/...` (lower-case symbols). A message whose kline has `x == true` is a **closed** bar; others are ignored. |
| Bar time | A kline gives its open time `t` in milliseconds. `datetime = t + interval` (the bar **end**), converted to `Datetime("ns","UTC")` ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md), section 1.3). |
| Columns | `open, high, low, close, volume` (base-asset volume), plus the extra numeric columns `quote_volume` and `trades`, which pass through to alphas. |
| Intervals | `1m 3m 5m 15m 30m 1h 2h 4h 6h 8h 12h 1d`. Monthly bars are not supported. |
| Rate limits | Respect `429` and `418` responses: wait for `Retry-After`, then back off exponentially with a cap. Never loop without a delay. |
| Reconnect | The stream is dropped periodically by the server. On any disconnect: reconnect with exponential back-off, then backfill the missing closed bars through the REST history from the last emitted bar before resuming. A reconnect never produces a duplicate batch (the buffer ignores it) or a gap. |
| Clock | Bars are keyed by their own timestamps, not by the local clock. The local clock is only used for the grace period and the stale-data rule. |

Tests never use the network. They replay **recorded** REST pages and WebSocket messages stored in
`tests/fixtures/binance/`. A test with the marker `network` may call the real service; it is run by
hand only and is excluded from CI.

## 6. The loop

On each `BarBatch`:

| Step | Action | On failure |
|---|---|---|
| 1 | Append to the buffer. If not `ready`, stop here. | - |
| 2 | Read the control table (section 8). If stopped: flatten if requested, then end. If paused: skip to step 9. | - |
| 3 | Let the broker fill queued orders at this bar's open; collect fills since the last cursor; store them; update `RiskState`. | Log, continue |
| 4 | Read the account snapshot from the broker. | Fatal: stop (event `ACCOUNT_ERROR`); the simulator should never fail |
| 5 | Mark-to-market checks: stops (`NEXT_BAR` model) and circuit breakers with the snapshot's equity. | - |
| 6 | Evaluate the alpha on `buffer.to_dataframe()`; take the rows of the latest bar time. | Skip this bar, event `ALPHA_ERROR`; after 3 in a row, pause |
| 7 | Weight pipeline, then `reconcile` against the broker's account view. | - |
| 8 | Order checks (section 7), then `broker.submit` for each surviving intent. | Per order: event `ORDER_REJECTED` |
| 9 | Persist: decision rows, orders, risk state, equity point. | Fatal: stop the process (never continue without an audit trail) |

Stale-data rule: if the batch's datetime is older than `2 x interval` when it is processed, steps 5
to 8 are skipped (event `STALE_BAR`). A restart in the middle of the day must not act on old bars.

## 7. Order-level checks

| Check | Default | Effect |
|---|---|---|
| Stopped | - | No orders at all |
| Maximum order value | required setting, no default | An intent above it is reduced to the limit and flagged |
| Maximum orders per bar | `50` | Extra intents are dropped, event `ORDER_LIMIT` |
| Minimum notional and quantity | from the symbol rules | An intent below them is dropped (event `ORDER_REJECTED`) |
| Duplicate guard | on | A second order for a symbol in the same bar is dropped |
| Idempotent ids | on | `client_id = "<session>-<bar end as epoch>-<symbol>-<n>"`. A restart that reprocesses the same bar produces the same ids, and the broker rejects the duplicates. |

Order type is `MARKET` only.

> Changed by CCR-35-1 ([Spec 35](35_EXECUTION_MODEL.md) section 13). These checks stay authoritative
> for `vth live run`. A child order of an execution parent is guarded by the connector service only —
> halt file, `live_enabled`, caps, daily caps, audit — and the executor does not copy this table.

## 8. State and control (`vt-io/src/paper_state.rs`)

One SQLite file (default `./paper.sqlite3`).

| Table | Content |
|---|---|
| `sessions` | One row per process start: id, started_at, alpha, params, profile, feed, lookback, config JSON |
| `decisions` | Positions-frame rows for every processed bar |
| `orders` | Every order with status history |
| `fills` | Every fill |
| `equity` | One point per bar |
| `events` | Timestamped events with a code and JSON details |
| `risk_state` | Latest `RiskState` JSON |
| `account` | Latest `SimAccount` state (cash, positions, totals), so a restart resumes the same account |
| `control` | Single row: `state` (`running` / `paused` / `stopped`), `flatten_on_stop`, `updated_at`, `updated_by` |

Control commands write the `control` row; the engine reads it every loop and at least once a second
while waiting for bars. No network port is opened.

```bash
vth paper status [--json]       # session, last bar, equity, positions, control state
vth paper pause | resume
vth paper stop [--flatten]      # end the session; with --flatten, close all positions first
```

`stop` is also triggered by creating a file named `STOP` next to the state database, so it works
even if the command line tooling is broken. The file belongs to the folder: it stops every session
whose state file is there.

**A stop does not depend on the database.** `vth paper stop` writes the `STOP` file first, in one
step, then the `control` row. The file has one line: `stop now`, or `stop flatten` for `--flatten`,
and that line decides. For a file with other content, or none, `flatten_on_stop` of the row decides.
The command waits up to 5 s for the row. If it cannot be written, the command still exits 0 and its
answer has a warning that says so: the file ends the session without the row. When the file cannot be
written, the row does it, also with a warning; when neither can be written the command fails.

**When a stop takes effect.** The loop reads the control before the alpha runs, and again under the
write lock before the bar is traded; while it waits for that lock it keeps looking. So a stop that
comes while the alpha runs, or while another program holds the database, trades nothing more. The bar
at which a session stops is not stored: after `resume` and a new start it is the next bar traded.
`resume` and `pause` write the row and remove the `STOP` file in one transaction; when that fails the
stop stays. A session that has read a stop ends: a later `resume` is for the next start.

**While a session waits for a bar** of a followed dataset it looks at the `STOP` file and at the
`control` row eight times a second, whatever `--poll` is.

- `stop` ends it within one second: the row says `stopped`, the process exits and the files are free,
  so `--new-session` can start. While another program has the database locked the stop is heard within
  about a second, which is no promise; then only the `STOP` file says so, and the session says that in
  its output.
- `stop --flatten` ends it as fast when it holds nothing and has ordered nothing. Else the positions
  need a price, and the session makes none up: it goes on until the next bars come, orders the close
  at the first and fills it at the open of the second (section 4.4). An order of the last bar is
  filled first. The answer of the command has a warning that says so, and the session says it once.
  A `stop` without `--flatten` ends it at once and keeps the positions; a `resume` before the next bar
  takes the flatten back.
- `pause` and `resume` show in `status` at once, and the session says each once in its output. They
  decide nothing: the next bar does.

The wait writes nothing, holds no lock of the database and reads the dataset again only when its file
has changed.

**The write lock is short.** One bar is one transaction, so the file always holds whole bars, and the
session does not hold the lock while the alpha runs or between bars. The bars of the history are
stored 200 at a time. While a session runs, the file is in SQLite's WAL mode, so `status`, `table` and
other readers never wait for it. When the session ends the state is one file again, without `-wal` and
`-shm` beside it. A session that cannot get the lock for 30 s ends with an error.

### 8.1 Restart

On start with an existing state file: load `risk_state` and `account`, seed the buffer from
`feed.history`, write a `RESTART` event, then continue with the next batch. A halted drawdown
breaker stays halted until `vth paper resume --clear-breaker`. Starting with a different alpha,
profile or feed than the stored session is refused unless `--new-session` is given, which archives
the old file.

`--new-session` starts clean. It renames the state file to `<name>.<time>.old` and then the `STOP`
file, if there is one, to `<name>.<time>.STOP`, so the stop of the old session does not stop the new
one. If it is interrupted between the two, the `STOP` file still stops, and the next `--new-session`
takes it away. A `STOP` file that comes after the start began is meant for the new session and stays.
While another program still has the state file open, such as a session that has not ended, it waits
up to 10 s and is then refused; nothing is archived.

The account is rebuilt by stepping a fresh simulator through the stored bars and decisions, so the
rebuilt account is the session's state. Fill ids are positional (`F000001`, `F000002`, ...): a build
or a setting that sizes orders differently from the one that wrote the file makes other fills under
the same ids. Before the next bar, the stored `fills` and `equity` rows are made equal to the replay's
and the `account` snapshot is saved again. A row that differs is rewritten, a row the file lacks is
added and a row the replay does not make is removed, so the `fills` table holds every fill of the
rebuilt account and a stored fill is never dropped for sharing an id. One `HISTORY_RECONCILED`
event counts the rows changed (`fills_added`, `fills_rewritten`, `fills_removed`, `equity_rows`).
A restart whose replay makes the stored rows changes no row and writes no such event, and a
finished session started again takes no bar and changes nothing.

## 9. Commands

```bash
# One shot
vth signal --alpha cs_momentum --data data/crypto_1h.parquet --profile binance_spot \
           --holdings holdings.csv --cash 10000 [--json] [--out positions.parquet]

# Paper trading on replayed history (fast, deterministic)
vth paper start --alpha cs_momentum --profile binance_spot --feed replay:data/crypto_1h.parquet \
                --from 2025-01-01 --speed max --cash 10000 --max-order-value 2000

# Paper trading on Binance live closed bars (the source is the plugin equitysi/binance-market-data)
vth paper start --alpha trend_atr --profile binance_spot --feed binance:BTCUSDT,ETHUSDT,SOLUSDT \
                --interval 1h --cash 10000 --max-order-value 2000
```

`vth paper start` refuses to start unless:

- the alpha passes the prefix test on the seed history,
- a lookback is known (measured or declared) and the feed can supply that much history,
- `--max-order-value` is given.

**A strategy version** ([Spec 40](40_STRATEGIES.md) section 10.1): `vth paper start
--strategy NAME@V`, in place of `--alpha`, runs a saved version for the whole session under the
version's profile and bar size. A version that is not `reproducible` is refused first (Spec 40
section 10.3); then the refusals above apply to every member. Before it starts, the command prints
the version's evidence: the `reproducible` gate, the out-of-sample, in-sample and equal-weight
blocks, and every warning. The `sessions` table gains
`strategy` and `version`, a `member_targets` table keeps each member's weighted target (Spec 40
section 9.2), and `paper status` shows the version, the members and the residual. Another version is
a new session (`--new-session`).

## 10. Custom feeds and brokers

> Changed by CCR-33-1 ([Spec 33](33_LIVE_CONNECTORS.md) section 12).

A custom **broker** is a `Connector` as defined in [Spec 33](33_LIVE_CONNECTORS.md): the `Broker` methods
of section 4.3 keep their semantics and the connector adds instruments, constraints and a declarative
authentication plan. Venues register through the connector registry (entry-point group
`vector_trading.connectors`), and the contract suite `ConnectorContract` replaces the planned broker
contract test for Python venues. Rules that stay: no credentials in the state file, logs or events; a
real-money connector needs its own design review before it is merged.

> Changed by CCR-35-1 ([Spec 35](35_EXECUTION_MODEL.md) section 13). An execution child is not a custom
> broker: it reaches a venue only through `ConnectorService.submit`, so the same service guard applies
> and the order checks of section 7 are not copied into the executor.

A new data source is still a class implementing `BarFeed` in `vector_trading/paper/feeds/<name>.py`.

## 11. Promotion review (operator, not developer)

Paper results are only worth trusting if the following are true.

- [ ] `vth check --full` passes with the exact parameters traded.
- [ ] The strategy was backtested with `stop_execution: NEXT_BAR` if it uses stops.
- [ ] The replay parity test passes for this alpha and profile.
- [ ] At least 14 days of paper trading on the Binance feed, reviewed against a backtest of the same period.
- [ ] `--max-order-value` and a drawdown breaker are set.
- [ ] Stop drill done: `vth paper stop --flatten` closes all positions in the simulator.
- [ ] Restart drill done: stop the process during a session and start it again; no duplicate orders and the same account.
- [ ] For a strategy version: the gates of [Spec 40](40_STRATEGIES.md) section 10.3, which require these 14 days for a sandbox or a live account, and 100 decided bars for a live one.

## 12. Acceptance checklist (M5)

- [ ] `BarBuffer` rejects duplicates and out-of-order batches and never exceeds capacity.
- [ ] `vth signal` output for the last bar equals the backtest's decision for that bar.
- [ ] Replay parity: fills from `vth paper start --feed replay:...` equal the backtest's fills in symbol, side, quantity and price for the playbook alphas on the sample data.
- [ ] Killing the process and restarting it mid-replay produces no duplicate order ids and ends with the same final positions and cash.
- [ ] A restart whose replay makes other fills than the file holds ends with the stored `fills` equal to the fills of the replay and adding up to the stored position, with one `HISTORY_RECONCILED` event; a restart that makes the same fills changes no row.
- [ ] `vth paper stop` ends order submission within one loop iteration; the `STOP` file works too. Both hold while another program has the database locked.
- [ ] While a session waits for a bar of a followed dataset, `vth paper stop` ends it within one second, or within about a second while another program has the database locked, and a `--flatten` that needs the next bars says so.
- [ ] `status` and `table` do not wait for the running session, and the write lock is free while the alpha runs.
- [ ] After `vth paper stop`, `vth paper start --new-session` trades every bar, and the old state and `STOP` files are kept.
- [ ] A feed gap longer than `2 x interval` produces `STALE_BAR` and no orders.
- [ ] Three consecutive alpha errors pause the session.
- [ ] The Binance feed, driven by recorded fixtures, emits only closed bars, handles a dropped connection with backfill and no duplicate or missing bar, and never calls a non-public endpoint.
- [ ] Per-bar processing time (steps 3 to 9, simulated broker) meets the target in [Spec 02](02_ARCHITECTURE.md), section 7.
- [ ] No secret-like value ever appears in the state file or logs (test with a marker string).

## 13. Tasks

`LIV-01` to `LIV-13` on the [task board](23_TASK_BOARD.md).
