# Spec 01: Overview and Scope

| | |
|---|---|
| **Status** | Ready |
| **Audience** | Everyone. Read this first. |
| **Related** | [02 Architecture](02_ARCHITECTURE.md), [22 Roadmap](22_ROADMAP_AND_MILESTONES.md), [24 Decisions](24_DECISIONS_AND_OPEN_QUESTIONS.md) |

---

## 1. What VectorTrading is

VectorTrading is a Python package and command-line tool (`pbt`) for researching and running
bar-based trading strategies.

A user writes one Python function, called an **alpha**. The alpha reads a table of price bars and
returns a **target weight** for every symbol at every bar. Everything else is done by the platform:

1. It checks that the alpha does not use future data.
2. It converts target weights into orders that respect the rules of the market
   (lot size, settlement lock, short-selling rules, margin, fees, tax, price limits).
3. It simulates those orders on history and reports honest performance numbers.
4. It searches parameter values and stores every result so runs can be compared later.
5. Later milestones run the same alpha on live bars, first against a mock broker, then a real one.

```
            alpha function                 platform
 bars  ───► (user code)  ───► target ───► weight   ───► reconciler ───► orders ───► fills ───► equity,
 panel      df -> Series      weights     pipeline      (market rules)              (backtest   trades,
                                          (risk caps)                               or broker)  metrics
```

## 2. Who it is for

| User | What they do with it |
|---|---|
| Individual quant / student | Write an alpha in a few lines, backtest it on Vietnam stocks, VN30 futures, crypto or US stocks. |
| Small research team | Share one alpha folder, sweep parameters, compare runs stored in one SQLite file. |
| AI coding agent | Generate an alpha file, run `pbt check`, `pbt backtest --json`, `pbt optimize --json`, read the results. |
| Operator (later) | Run one alpha on one account in paper mode, then live. |

## 3. Design principles

These are rules for every design decision. If a feature conflicts with a principle, the principle wins.

### P1. One alpha function for research and live
The alpha is a pure function `alpha(df, **params) -> Series`. The backtest, the optimizer, the
causality checker and the live engine all call the same function. There is no second "live version"
of a strategy.

### P2. Recompute on a window, no streaming state
Indicators are recomputed from a block of recent bars each time. There are no incremental
`update(bar)` state machines. This costs a few milliseconds per bar and is irrelevant next to network
latency for 1-minute bars and slower.

This does **not** mean "no warm-up". Every alpha needs a minimum number of past bars before its
output is stable. That number is called the alpha's **lookback**. It is **measured** by `pbt check`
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
Every capability is available from `pbt` with a `--json` output. The web UI and AI agents are
clients of the CLI. No business logic lives in a UI.

### P7. Small core, optional extras
The research core depends on `polars`, `typer`, `rich` and `pyyaml` only. UI, live trading and
broker code are optional extras installed separately.

### P8. Honest numbers
- Performance claims in the docs must be measurable by a test.
- Example outputs in the specs are marked as illustrative.
- The optimizer shows out-of-sample results next to in-sample results by default.

## 4. Scope

### 4.1 In scope for version 1 (milestones M0 to M3)

| Area | Included |
|---|---|
| Alpha authoring | `DataFrame` / `Series` wrapper with pandas-like methods, `ta` operator library (tier 1 and 2), `@register_alpha`, `@register_ta` |
| Safety | Causality guard, prefix test, lookback measurement (`pbt check`) |
| Markets | Vietnam stocks (HSX, HNX, UPCOM), VN30 index futures, crypto spot, crypto perpetuals, US stocks, custom YAML profiles |
| Accounts | Cash account (lots, settlement lock) and margin account (multiplier, leverage, margin check) |
| Risk | Weight pipeline (position mode, per-asset cap, gross cap), stops, circuit breakers |
| Backtest | Next-bar execution, slippage, fees, tax, price limits, metrics, raw vs risk-managed vs benchmark comparison |
| Optimization | Grid search with constraints, train/test split, ranking |
| Storage | SQLite snapshot store for runs, steps and artifacts |
| CLI | `backtest`, `check`, `optimize`, `runs`, `alphas`, `profiles`, `data` with `--json` |
| Data | Parquet loader, validator, synthetic sample generator |
| Agent support | A skill file that teaches an AI agent the workflow |

### 4.2 Planned after version 1

| Milestone | Area |
|---|---|
| M4 | Web UI for research (Next.js calling the CLI) |
| M5 | Paper trading: bar buffer, live loop, mock broker, replay feed |
| M6 | One real broker adapter, terminal UI, tier-3 indicators, data fetchers |

### 4.3 Not in scope (non-goals)

| Not in scope | Reason |
|---|---|
| Tick or order-book strategies, sub-second latency | The design is bar-based. |
| Multi-tenant cloud service, billing, user accounts | Different product. The core must stay usable by one person on one machine. |
| Managing several investor accounts from one signal | Legal and operational scope is too large for this project. |
| Options, bonds, portfolio margin | Needs different pricing and margin models. |
| Execution algorithms beyond market and limit orders in v1 | TWAP and similar need quote data and a scheduler; revisit in M6. |
| A security sandbox for untrusted strategy code | The import check ([Spec 11](11_ALPHA_REGISTRY_AND_PLAYBOOK.md)) catches mistakes. It is not a security boundary. Run untrusted code in a container. |

## 5. Glossary

| Term | Meaning |
|---|---|
| **Bar** | One row of open, high, low, close, volume for one symbol and one time interval. |
| **Panel** | A long table of bars for many symbols: one row per `(symbol, datetime)`. |
| **Alpha** | A registered function `alpha(df, **params) -> Series` that returns target weights. |
| **Target weight** | Signed exposure of one symbol divided by account equity. `0.10` means 10% long, `-0.10` means 10% short. |
| **Gross exposure** | Sum of absolute weights. |
| **Net exposure** | Sum of signed weights. |
| **Weight pipeline** | The fixed sequence of steps that turns raw alpha output into allowed weights. |
| **Reconciler** | The component that turns allowed weights into order quantities under market rules. |
| **Market profile** | The description of one market's rules (lot size, fees, settlement, margin, sessions). |
| **Cash account** | Account model where buying costs the full value and shares may be locked until settlement. |
| **Margin account** | Account model where a position needs only a margin deposit and profit or loss moves cash. |
| **Lookback** | The number of past bars an alpha needs so that its latest output equals the full-history output within tolerance. |
| **Prefix test** | Recompute the alpha with later bars removed and compare. Proves no look-ahead. |
| **Parity** | The property that live output equals backtest output for the same bar. |
| **Run** | One backtest or one optimization, stored as an immutable record. |
| **Step** | One parameter combination inside an optimization run. |
| **Snapshot store** | The SQLite database that holds runs, steps and artifacts. |
| **Lane** | A work stream with its own files, so developers do not collide. See [Spec 21](21_TEAM_WORKFLOW.md). |

## 6. How to read the spec set

1. Everyone: this file, then [02 Architecture](02_ARCHITECTURE.md) and [03 Data model and contracts](03_DATA_MODEL_AND_CONTRACTS.md).
2. Project manager: [22 Roadmap](22_ROADMAP_AND_MILESTONES.md), [23 Task board](23_TASK_BOARD.md), [21 Team workflow](21_TEAM_WORKFLOW.md), [24 Decisions](24_DECISIONS_AND_OPEN_QUESTIONS.md).
3. Developer (human or AI): [19 Coding rules](19_CODING_RULES.md), [20 Testing](20_TESTING_AND_QUALITY.md), then the spec named on your task card.

The full list is in [00 Index](00_INDEX.md).
