# Spec 01: Overview and Scope

| | |
|---|---|
| **Status** | Ready |
| **Audience** | Everyone. Read this first. |
| **Related** | [02 Architecture](02_ARCHITECTURE.md), [22 Roadmap](22_ROADMAP_AND_MILESTONES.md), [24 Decisions](24_DECISIONS_AND_OPEN_QUESTIONS.md) |

---

## 1. What Vector Trading Harness is

Vector Trading Harness is a Rust library and command-line tool (`vth`), installed as a Python wheel, for
researching, simulating and paper trading bar-based strategies. Alphas are written in Python; the
indicators, the backtest, paper trading and the CLI are Rust. The backtest and paper trading simulate.
`vth connectors` can send an order to a venue, and only through the connector service and its gates:
the halt file (kill switch), the caps (`max_order_value` and the daily caps), the confirm step of
`vth export actions confirm`, and the send journal and order audit ([Spec 33](33_LIVE_CONNECTORS.md),
[D-110](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

A user writes one Python function, called an **alpha**. The alpha reads a table of price bars and
returns a **target weight** for every symbol at every bar. Everything else is done by the platform:

1. It checks that the alpha does not use future data.
2. It converts target weights into orders that respect the trading rules of the venue
   (quantity step, minimum order value, short-selling rule, leverage limit, fees).
3. It simulates those orders on history and reports honest performance numbers.
4. It searches parameter values and stores every result so runs can be compared later.
5. It runs the same alpha on live closed bars (from Binance public data, or from a custom feed
   later) against a simulated broker: **paper trading**. The first target market is Binance spot.

```
            alpha function                 platform
 bars  ───► (user code)  ───► target ───► weight   ───► reconciler ───► orders ───► fills ───► equity,
 panel      df -> Series      weights     pipeline      (trading rules)             (backtest   trades,
                                          (risk caps)                               or paper)   metrics
```

## 2. Who it is for

| User | What they do with it |
|---|---|
| Individual quant / student | Write an alpha in a few lines, backtest it on crypto data, then paper trade it. |
| Small research team | Share one alpha folder, sweep parameters, compare runs stored in one SQLite file. |
| AI coding agent | Generate an alpha file, run `vth check`, `vth backtest --json`, `vth optimize --json`, read the results. |
| Operator | Run one alpha on one simulated account against live Binance bars (paper mode). |

## 3. Design principles

These are rules for every design decision. If a feature conflicts with a principle, the principle wins.

### P1. One alpha function for research and paper trading
The alpha is a pure function `alpha(df, **params) -> Series`. The backtest, the optimizer, the
causality checker and the paper trading engine all call the same function. There is no second "paper version"
of a strategy.

### P2. Recompute on a window, no streaming state
Indicators are recomputed from a block of recent bars each time. There are no incremental
`update(bar)` state machines. This costs a few milliseconds per bar and is irrelevant next to network
latency for 1-minute bars and slower.

This does **not** mean "no warm-up". Every alpha needs a minimum number of past bars before its
output is stable. That number is called the alpha's **lookback**. It is **measured** by `vth check`
([Spec 06](06_CAUSALITY_AND_PARITY.md)), not assumed.

### P3. Look-ahead safety is proven by a test, not promised by an API
The API blocks the obvious mistakes (`shift(-1)`, `bfill()`). The real guarantee is the
**prefix test**: the alpha's output at bar *t* must not change when bars after *t* are removed.
Every backtest runs this test on a sample of bars. See [Spec 06](06_CAUSALITY_AND_PARITY.md).

### P4. The alpha never places orders
The alpha only says what it wants to hold. The **weight pipeline** and the **reconciler** decide
what can actually be traded. This keeps strategy logic free of market mechanics.

### P5. Market rules are data, not code
Every market is described by a **market profile** (a YAML file). Adding a market means adding a
file, not editing the engine. See [Spec 07](07_MARKET_PROFILES.md).

### P6. The CLI is the product surface
Every capability is available from `vth`. Output is Markdown by default (read by people and AI agents) and JSON with `--json` (for programs and the web UI). The web UI and AI agents are
clients of the CLI. No business logic lives in a UI.

### P7. One wheel
Everything ships as one compiled wheel. The aim is no Python runtime dependencies
([D-51](24_DECISIONS_AND_OPEN_QUESTIONS.md)); while the application layer is Python
([D-57](24_DECISIONS_AND_OPEN_QUESTIONS.md)), the wheel depends on the Python packages that layer
uses, listed in `pyproject.toml` ([D-94](24_DECISIONS_AND_OPEN_QUESTIONS.md)). The Terminal UI and
Python-Polars interop are optional build features; Binance connectivity is built in.

### P8. Honest numbers
- Performance claims in the docs must be measurable by a test.
- Example outputs in the specs are marked as illustrative.
- The optimizer shows out-of-sample results next to in-sample results by default.

### P9. Python to write ideas, Rust for everything else
The one thing users write is the alpha, in Python, on a `Series` API whose operations run in Rust.
Custom operators and (later) custom feeds and brokers may also be Python. The simulation, the
indicators, the data layer, the store, the optimizer, paper trading and the CLI are Rust
([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md)); one implementation of the step makes backtest and
paper trading agree by construction.

## 4. Scope

### 4.1 In scope for version 1 (milestones M0 to M3)

| Area | Included |
|---|---|
| Alpha authoring (Python code, Rust engine) | `DataFrame` / `Series` with pandas-like methods (Rust, exposed to Python), `ta` operator library (tier 1 and 2, Rust), `@register_alpha`, `@register_ta` (Python registers its function with the Rust registry) |
| Simulation, data, store, CLI (Rust) | Ledger, simulated account, reconciler, weight pipeline, stops and breakers, metrics, market rules, optimizer, loader, Binance fetcher, SQLite store, `vth` |
| Safety | Causality guard, prefix test, lookback measurement (`vth check`) |
| Markets | One built-in profile, Binance spot, and five official plugins: Binance perpetuals without funding, HOSE, HNX and UPCOM stocks, VN30 futures ([Spec 07](07_MARKET_PROFILES.md), section 5); custom YAML profiles |
| Account | One simulated account: cash, signed positions, fees, optional leverage limit. No settlement, margin calls, tax or funding. |
| Risk | Weight pipeline (position mode, per-asset cap, gross cap), stops, circuit breakers |
| Backtest | Next-bar execution, slippage, fees, volume cap, metrics, raw vs risk-managed vs benchmark comparison |
| Optimization | Grid search with constraints, train/test split, ranking |
| Storage | SQLite snapshot store for runs, steps and artifacts |
| CLI | `backtest`, `check`, `optimize`, `runs`, `alphas`, `profiles`, `data` with `--json` |
| Data | Parquet loader, validator, synthetic sample generator, Binance public data fetcher with progress and cancel, dataset catalog with refresh (M2) |
| Agent support | A skill file that teaches an AI agent the workflow |

### 4.2 Planned after version 1

The web UI and paper trading are built. The terminal UI is built (`apps/tui`). No milestone has
been accepted yet ([Spec 22](22_ROADMAP_AND_MILESTONES.md)).

| Milestone | Area |
|---|---|
| M4 | Web UI for research: Vite + React + TypeScript ([D-53](24_DECISIONS_AND_OPEN_QUESTIONS.md)), served by the local Python server, which runs every action as a CLI command through its gateway ([D-69](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-71](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| M5 | Paper trading: bar buffer, paper loop, simulated broker, replay feed, Binance live feed. Can start right after M2. |
| M6 | Custom feed and broker extension, terminal UI, tier-3 indicators |

### 4.3 Not in scope (non-goals)

| Not in scope | Reason |
|---|---|
| Tick or order-book strategies, sub-second latency | The design is bar-based. |
| Multi-tenant cloud service, billing, user accounts | Different product. The core must stay usable by one person on one machine. |
| Managing several investor accounts from one signal | Legal and operational scope is too large for this project. |
| Real accounts: settlement locks, margin calls, liquidation, funding, taxes, tax lots, corporate actions | The backtest and paper accounts are a simulator ([D-31](24_DECISIONS_AND_OPEN_QUESTIONS.md)). A custom account can implement the `Account` protocol later. |
| An order sent by the backtest, by paper trading or by an alpha; an order to a venue that is not one of the connectors | The backtest and paper trading simulate, and an alpha returns target weights only. Orders to a venue go through `vth connectors` under the gates of the connector service: the halt file, the caps, the confirm step and the send journal and order audit ([Spec 33](33_LIVE_CONNECTORS.md) section 14.4, [D-110](24_DECISIONS_AND_OPEN_QUESTIONS.md)). Custom brokers are a later extension ([Spec 15](15_PAPER_TRADING.md), section 10). |
| Options and bonds; the margin, funding and daily settlement of futures and perpetual contracts | Need different pricing and margin models. The `vn_futures_vn30` and `binance_perp` profiles of the official plugins trade futures and perpetuals as plain instruments without them ([Spec 07](07_MARKET_PROFILES.md), section 5; [D-60](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-95](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| Execution algorithms beyond market orders in v1 | Limit orders, TWAP and similar need quote data and a scheduler; revisit later. |
| A security sandbox for untrusted strategy code | The import check ([Spec 11](11_ALPHA_REGISTRY_AND_PLAYBOOK.md)) catches mistakes. It is not a security boundary. Run untrusted code in a container. |

## 5. Glossary

| Term | Meaning |
|---|---|
| **Bar** | One row of open, high, low, close, volume for one symbol and one time interval. |
| **Panel** | A long table of bars for many symbols: one row per `(symbol, datetime)`. |
| **Alpha** | A registered Python function `alpha(df, **params) -> Series` that returns target weights. |
| **Core** | The Rust workspace and its PyO3 module `vector_trading._core`: everything except the user's Python alpha code. |
| **Target weight** | Signed exposure of one symbol divided by account equity. `0.10` means 10% long, `-0.10` means 10% short. |
| **Gross exposure** | Sum of absolute weights. |
| **Net exposure** | Sum of signed weights. |
| **Weight pipeline** | The fixed sequence of steps that turns raw alpha output into allowed weights. |
| **Reconciler** | The component that turns allowed weights into order quantities under market rules. |
| **Market profile** | The description of one venue's trading rules (quantity step, minimum order value, fees, short rule, leverage limit, sessions). |
| **Simulated account** | The one account model of version 1: cash plus signed positions at average cost, with fees. |
| **Paper trading** | Running an alpha on live closed bars with a simulated broker. No real order is sent. |
| **Lookback** | The number of past bars an alpha needs so that its latest output equals the full-history output within tolerance. |
| **Prefix test** | Recompute the alpha with later bars removed and compare. Proves no look-ahead. |
| **Parity** | The property that paper trading output equals backtest output for the same bar. |
| **Run** | One backtest or one optimization, stored as an immutable record. |
| **Step** | One parameter combination inside an optimization run. |
| **Snapshot store** | The SQLite database that holds runs, steps and artifacts. |
| **Lane** | A work stream with its own files, so developers do not collide. See [Spec 21](21_TEAM_WORKFLOW.md). |

## 6. How to read the spec set

1. Everyone: this file, then [02 Architecture](02_ARCHITECTURE.md) and [03 Data model and contracts](03_DATA_MODEL_AND_CONTRACTS.md).
2. Project manager: [22 Roadmap](22_ROADMAP_AND_MILESTONES.md), [23 Task board](23_TASK_BOARD.md), [21 Team workflow](21_TEAM_WORKFLOW.md), [24 Decisions](24_DECISIONS_AND_OPEN_QUESTIONS.md).
3. Developer (human or AI): [19 Coding rules](19_CODING_RULES.md), [20 Testing](20_TESTING_AND_QUALITY.md), then the spec named on your task card.

The full list is in [00 Index](00_INDEX.md).
