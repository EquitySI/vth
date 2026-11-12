# Spec 15: Paper and Live Trading

| | |
|---|---|
| **Status** | Draft. Sections 1 to 8 are ready for M5 (paper). Section 9 (real broker) needs a design review before M6 starts. |
| **Milestone** | M5 paper trading with the mock broker. M6 one real broker. |
| **Owner lane** | LIV |
| **Code** | `vector_trading/live/`, `cli/cmd_signal.py`, `cli/cmd_paper.py`, `cli/cmd_live.py` |
| **Depends on** | [06](06_CAUSALITY_AND_PARITY.md), [08](08_ACCOUNTS_AND_RECONCILER.md), [09](09_RISK_AND_WEIGHT_PIPELINE.md), [10](10_BACKTEST_ENGINE.md) |
| **Install** | `pip install -e ".[live]"` |

---

## 1. Goal and limits

Run the **same alpha** that was backtested, on bars as they close, and turn its targets into orders
on **one** account.

| In scope | Out of scope |
|---|---|
| One alpha (or one blend), one account, one market profile per process | Several accounts or several markets in one process |
| Bar intervals of 1 minute and slower | Tick or order-book reaction |
| Market orders and marketable limit orders | TWAP, VWAP, passive quoting |
| Mock broker (M5), one real broker (M6) | A library of broker adapters |

## 2. Three steps toward live, in order

| Step | Command | What it does | Risk |
|---|---|---|---|
| 1. Signal | `pbt signal` | One shot. Evaluates the alpha on a data file and prints the target weights and the order intents for the latest bar, given a holdings file. Places nothing. | None |
| 2. Paper | `pbt paper` | A loop. Bars come from a feed, orders go to the mock broker. | None |
| 3. Live | `pbt live start` | The same loop with a real broker. | Real money |

Each step reuses the code of the previous one. `pbt signal` is also the integration point for a
user who already has an execution system: it writes the positions frame
([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md), section 4) and they take it from there.

## 3. Components

```
 BarFeed ──► BarBuffer ──► alpha ──► weight pipeline ──► reconciler ──► order checks ──► Broker
                                         ▲                   ▲                              │
                                     RiskState          BrokerAccountView ◄──── account, fills
                                         │                                                  │
                                         └──────────────► StateStore (live.sqlite3) ◄───────┘
```

| Component | Module | Responsibility |
|---|---|---|
| `BarFeed` (protocol) | `live/feed.py` | Async stream of closed bars. `ReplayFeed` reads a Parquet file. Real feeds come with the broker adapter. |
| `BarBuffer` | `live/buffer.py` | Holds the last `capacity` bar times per symbol and produces a `DataFrame`. |
| `Broker` (protocol) | `live/broker.py` | Account state, order submission, order status, fills. |
| `MockBroker` | `live/mock_broker.py` | Simulated broker built on the backtest's account classes and fill model. |
| `BrokerAccountView` | `live/broker.py` | Adapts a broker's account snapshot to the read side of the `Account` protocol, so the reconciler works unchanged. |
| `LiveEngine` | `live/engine.py` | The loop in section 5. |
| `StateStore` | `live/state.py` | SQLite persistence for restart and audit. |

Shared, unchanged from research: `core.registry`, `portfolio.weights`, `portfolio.reconciler`,
`risk.*`, `engine.fills` (mock broker only).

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

A feed emits a batch when a bar interval ends. It waits up to `grace_seconds` (default 5) for late
symbols, then emits what it has.

### 4.2 `BarBuffer`

| Method | Rule |
|---|---|
| `BarBuffer(capacity)` | `capacity = ceil(lookback * 1.25) + 5`, where `lookback` is the alpha's measured or declared lookback |
| `seed(panel)` | Load history. Raises `LiveError` if fewer than `lookback` bar times are available. |
| `append(batch)` | Adds one bar time. A batch with a datetime not later than the newest one is ignored and logged (duplicate or out of order). Drops the oldest bar time when over capacity. |
| `to_dataframe()` | Sorted panel as a `DataFrame` with the right `interval` |
| `ready` | True when at least `lookback` bar times are held |

### 4.3 `Broker`

```python
class Broker(Protocol):
    async def connect(self) -> None: ...
    async def close(self) -> None: ...
    async def account(self) -> AccountSnapshot: ...            # includes sellable_qty per position
    async def submit(self, order: Order) -> OrderAck: ...      # idempotent on order.client_id
    async def cancel(self, client_id: str) -> None: ...
    async def open_orders(self) -> list[OrderState]: ...
    async def fills_since(self, cursor: str | None) -> tuple[list[Fill], str]: ...
    async def is_market_open(self) -> bool: ...
```

**The broker is the source of truth** for cash, positions and sellable quantity. The live engine
does not keep its own settlement ledger. (`MockBroker` does, because it *is* the broker.)

### 4.4 `MockBroker`

- Holds a `CashAccount` or `MarginAccount` and a queue of submitted orders.
- When the next bar arrives, it fills queued market orders at that bar's open using
  `engine.fills` with the same slippage, fee, tax, price band and volume rules as the backtest.
- This is what makes the replay parity test possible ([Spec 06](06_CAUSALITY_AND_PARITY.md),
  section 6).

## 5. The loop

On each `BarBatch`:

| Step | Action | On failure |
|---|---|---|
| 1 | Append to the buffer. If not `ready`, stop here. | - |
| 2 | Read the control table (section 7). If killed: cancel open orders, flatten if requested, stop. If paused: skip to step 9. | - |
| 3 | Collect fills since the last cursor; store them; update `RiskState` position data. | Log, continue |
| 4 | Read the account snapshot from the broker. | Skip this bar, event `ACCOUNT_UNAVAILABLE` |
| 5 | Mark-to-market checks: stops (`NEXT_BAR` model) and circuit breakers with the snapshot's equity. | - |
| 6 | Evaluate the alpha on `buffer.to_dataframe()`; take the rows of the latest bar time. | Skip this bar, event `ALPHA_ERROR`; after 3 in a row, pause |
| 7 | Weight pipeline, then `reconcile` against a `BrokerAccountView`, with `fill_time = now`. | - |
| 8 | Order checks (section 6), then `broker.submit` for each surviving intent. | Per order: event `ORDER_REJECTED` |
| 9 | Persist: decision rows, orders, risk state, equity point. | Fatal: stop the process (never trade without an audit trail) |

Stale-data rule: if the batch's datetime is older than `2 x interval` when it is processed, steps 5
to 8 are skipped (event `STALE_BAR`). A restart in the middle of the day must not act on old bars.

## 6. Order-level checks

| Check | Default | Effect |
|---|---|---|
| Kill switch | - | No orders at all |
| Market open | on | Orders are only submitted while `broker.is_market_open()` |
| Maximum order value | required setting, no default | An intent above it is reduced to the limit and flagged |
| Maximum orders per bar | `50` | Extra intents are dropped, event `ORDER_LIMIT` |
| Duplicate guard | on | If an open order exists for the symbol, it is cancelled first; a new order is sent only after the cancel is confirmed |
| Stale order sweep | on | Open orders older than one bar interval are cancelled at the start of step 8 |
| Idempotent ids | on | `client_id = "<session>-<bar end as epoch>-<symbol>-<n>"`. A restart that reprocesses the same bar produces the same ids, and the broker rejects the duplicates. |

Order type: `MARKET` by default. For markets or brokers without market orders, a marketable limit
is used: last close plus (buy) or minus (sell) `limit_offset_ticks` ticks, clamped to the day's
price band.

## 7. State and control (`live/state.py`)

One SQLite file (default `./live.sqlite3`).

| Table | Content |
|---|---|
| `sessions` | One row per process start: id, started_at, alpha, params, profile, mode (`paper` / `live`), lookback, config JSON |
| `decisions` | Positions-frame rows for every processed bar |
| `orders` | Every order with status history |
| `fills` | Every fill |
| `equity` | One point per bar |
| `events` | Timestamped events with a code and JSON details |
| `risk_state` | Latest `RiskState` JSON |
| `control` | Single row: `state` (`running` / `paused` / `killed`), `flatten_on_kill`, `updated_at`, `updated_by` |

Control commands write the `control` row; the engine reads it every loop and at least once a second
while waiting for bars. No network port is opened.

```bash
pbt live status [--json]        # session, last bar, equity, positions, open orders, control state
pbt live pause | resume
pbt live kill [--flatten]       # stop trading; with --flatten, close all positions first
```

`kill` is also triggered by creating a file named `KILL` next to the state database, so it works
even if Python tooling is broken.

### 7.1 Restart

On start with an existing state file: load `risk_state`, fetch open orders and the account from the
broker, seed the buffer from `feed.history`, write a `RESTART` event, then continue with the next
batch. A halted drawdown breaker stays halted until `pbt live resume --clear-breaker`.

## 8. Commands

```bash
# One shot
pbt signal --alpha cs_momentum --data data/vn_stocks_1d.parquet --profile vn_stock_hsx \
           --holdings holdings.csv --cash 500000000 [--json] [--out positions.parquet]

# Paper trading on replayed history (fast, deterministic)
pbt paper --alpha cs_momentum --profile vn_stock_hsx --feed replay:data/vn_stocks_1d.parquet \
          --from 2025-01-01 --speed max --cash 1000000000 --max-order-value 200000000

# Paper trading on a real-time feed (M6, needs a feed adapter)
pbt paper --alpha trend_atr --profile vn_futures_vn30 --feed <adapter>:VN30F1M --interval 5m ...
```

`pbt paper` and `pbt live start` refuse to start unless:

- the alpha passes the prefix test on the seed history,
- a lookback is known (measured or declared) and the feed can supply that much history,
- `--max-order-value` is given.

## 9. Real broker adapter (M6, needs design review)

Open points to settle in the review, recorded in [Spec 24](24_DECISIONS_AND_OPEN_QUESTIONS.md):

| Topic | Question |
|---|---|
| Which broker first | Decide by API quality, sandbox availability and the target market |
| Authentication | Many retail broker APIs need a daily manual confirmation (one-time code). If so, unattended 24x7 operation is not possible and the operator procedure must say so. |
| Order types | Which of market, limit, auction orders the API accepts in each session phase |
| Sellable quantity | Confirm the API reports it; the engine relies on it |
| Fill reporting | Push or polling; how partial fills are reported |
| Rate limits | Requests per second; back-off policy |
| Credentials | Environment variables only. Never written to the state file, logs or events. |

Structure: `live/brokers/<name>.py` implementing `Broker` and a matching `BarFeed`. A contract test
suite (`tests/integration/broker_contract.py`) runs against any `Broker` implementation; the mock
broker passes it in CI, a real adapter passes it against the broker's sandbox before merge.

## 10. Go-live checklist (operator, not developer)

- [ ] `pbt check --full` passes with the exact parameters to be traded.
- [ ] The strategy was backtested with `stop_execution: NEXT_BAR` if it uses stops.
- [ ] Replay parity test passes for this alpha and profile.
- [ ] At least 20 trading days of paper trading on the real-time feed, reviewed.
- [ ] `--max-order-value` and a drawdown breaker are set.
- [ ] Kill switch drill done: `pbt live kill --flatten` on the sandbox closes positions.
- [ ] Restart drill done: stop the process during a session and start it again; no duplicate orders.
- [ ] Start with the smallest tradable size.

## 11. Acceptance checklist (M5)

- [ ] `BarBuffer` rejects duplicates and out-of-order batches and never exceeds capacity.
- [ ] `pbt signal` output for the last bar equals the backtest's decision for that bar.
- [ ] Replay parity: orders from `pbt paper --feed replay:...` equal the backtest's fills in symbol, side and quantity for the playbook alphas on the sample data.
- [ ] Killing the process and restarting it mid-replay produces no duplicate order ids and ends with the same final positions.
- [ ] `pbt live kill` stops order submission within one loop iteration; the `KILL` file works too.
- [ ] A feed gap longer than `2 x interval` produces `STALE_BAR` and no orders.
- [ ] Three consecutive alpha errors pause the session.
- [ ] Per-bar processing time (steps 3 to 9, mock broker) meets the target in [Spec 02](02_ARCHITECTURE.md), section 7.
- [ ] No credential ever appears in the state file or logs (test with a marker string).

## 12. Tasks

`LIV-01` to `LIV-12` on the [task board](23_TASK_BOARD.md).
