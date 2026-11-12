# VectorTrading (Polars Trading)

> **A Fully Open-Source, Minimalist, Educational Vectorized Quantitative Research & Multi-Market Trading Engine powered by Polars.**

---

## 🎯 Executive Summary

**VectorTrading** is a production-capable, education-first quantitative trading framework designed from first principles around **Polars**. It solves the core dilemmas in modern algorithmic trading:
1. **Zero Code Discrepancy (No Train-Serve Skew):** The exact same alpha function runs in vectorized historical backtesting and real-time live trading.
2. **No Stateful Warmup Headaches:** Eliminates complex incremental indicator state machines ($O(1)$ streaming state). In live trading, it maintains an in-memory rolling buffer of the last $N$ bars (e.g., 300 bars) and evaluates the vectorized expression freshly on each candle close in **under 50 microseconds**.
3. **Pluggable Multi-Market Microstructure:** Native first-class support for diverse global markets:
   - **Vietnam Equities (HSX/HNX):** Long-only, $T+2.5$ settlement delay tracking, 100-share board lots, $\pm7\%$ price bands, and 0.1% transaction tax.
   - **Vietnam Derivatives (VN30F):** Two-way shorting, $T+0$, margin management.
   - **Crypto Perpetuals:** 24/7 continuous trading, funding rates, fractional lots.
   - **US Equities:** Reg T margin, $T+1$ settlement, fractional shares.
4. **Pure Polars & Python:** Zero dependencies on Pandas or NumPy. All array math, rolling operations, and cross-sectional rankings are powered by Polars' multi-threaded AVX2/AVX-512 SIMD engine.
5. **Decoupled Architecture:** Follows the clean **Positions Frame Contract** discovered in institutional hedge fund engines: Alphas output pure target weights $\in [-1.0, 1.0]$; the Execution Reconciler handles lot sizes, cash availability, and broker routing.

---

## 🏗️ High-Level System Architecture

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                    Standalone Quantitative Architecture                         │
│                                                                                 │
│   CLI Interface: pbt (Typer & Rich)                                             │
│   • pbt simulate / backtest        • pbt profiles list/show/val/init            │
│   • pbt optimize (grid sweep)      • pbt alphas list                            │
│   • pbt runs list / show           • pbt data inspect                           │
└───────────────────┬────────────────────────────────────────┬────────────────────┘
                    │ In-Process Python Calls                ▲
                    │                                        │ Node child_process (Only CLI)
                    ▼                                        │
┌────────────────────────────────────────┐  ┌────────────────┴────────────────────┐
│      VectorTrading Core Engine         │  │       Next.js Web UI (web/)         │
│                                        │  │                                     │
│ • vector_trading.core (DataFrame, TA)  │  │ • Fullstack React 19 & TailwindCSS  │
│ • vector_trading.engine (Backtest, OMS)│  │ • TradingView Lightweight Charts    │
│ • vector_trading.optimize (Snapshots)  │  │ • Dynamic Parameter Form Studio    │
│ • Database: SQLite (alpha.sqlite3)     │  │ • Route Handlers call `pbt ...`     │
└───────────────────▲────────────────────┘  └─────────────────────────────────────┘
                    │ In-Process Microsecond Calls
┌───────────────────┴────────────────────┐
│      Terminal TUI (pbt tui)            │
│ • Pure Python (Textual & Rich)         │
│ • 4-Cockpit Terminal Workspace         │
│ • Zero Web/Node Dependencies           │
└────────────────────────────────────────┘
```

---

## ⚡ Standalone CLI & Simple Next.js Web Stack (`pbt`)

VectorTrading provides a 100% standalone Python CLI (`pbt`) powered by Typer and Rich. It interacts directly in-process with the core engine and SQLite database—**zero background server or daemon required**. The Next.js Web UI operates on a **simple stack that calls only the CLI**:

```bash
# 1. Submit a simulation / backtest standalone (in-process, no server needed)
pbt simulate --strategy alphas/sample_momentum.py --profile vn_stock_hsx

# 2. Run hyperparameter grid search and store immutable snapshots in alpha.sqlite3
pbt optimize --strategy alphas/vn30f_trend_atr.py \
             --grid "fast_span=[8,10,12]" \
             --grid "slow_span=[20,30]" \
             --constraint "fast_span < slow_span" \
             --profile vn_futures_vn30

# 3. Query, filter by alpha/profile, and paginate historical simulation runs
pbt runs list --alpha vn30f --profile vn_futures_vn30 --page 1 --page-size 10

# 4. Inspect specific run details and paginate through ranked parameter steps
pbt runs show <RUN_ID> --page 1 --page-size 10 --objective sharpe_ratio

# 5. List and validate market profiles (built-in and custom YAML/JSON profiles)
pbt profiles list
pbt profiles validate profiles/my_custom_exchange.yaml

# 6. Introspect registered alpha strategies and parameter signatures
pbt alphas list --strategy alphas/sample_momentum.py

# 7. Launch Python Textual TUI (pure terminal) or Next.js Web UI (browser)
pbt tui
pbt ui --open
```

---

## 🚀 Quick Start Example (Zero Polars Imports)

### 1. Define an Alpha (Pandas-style Ergonomics with SIMD Speed)
```python
# alphas/dual_momentum.py - No "import polars" needed!
from vector_trading import DataFrame, Series, register_alpha, ta

@register_alpha("dual_momentum", description="20-day returns filtered by 50 EMA trend")
def dual_momentum_alpha(
    df: DataFrame,
    lookback: int = 20,
    ema_span: int = 50,
    top_pct: float = 0.90
) -> Series:
    """Long top 10% momentum stocks whose price is above the 50 EMA."""
    trend_filter = df['close'] > ta.ts_ema(df['close'], span=ema_span)
    momentum = df['close'].pct_change(lookback)
    
    # Filtered momentum and cross-sectional ranking
    valid_mom = trend_filter * momentum
    is_top_decile = ta.cs_rank(valid_mom) >= top_pct
    
    return is_top_decile.astype(float)
```

### 2. Run a Backtest (Vietnam Stock Market with T+2.5)
```python
from vector_trading import DataFrame, BacktestEngine, get_alpha, get_profile

# Load historical multi-asset data as custom DataFrame
df = DataFrame.read_parquet("data/sample_vn30_panel.parquet")

# Run backtest with registered alpha
engine = BacktestEngine(profile=get_profile("vn_stock_hsx"))
result = engine.run(df=df, alpha_fn=get_alpha("sample_momentum").fn)

print(result.summary())
```

### 3. Local Alpha Blending (Ensemble Strategy)
```python
from vector_trading import DataFrame, Series, BacktestEngine, get_alpha, get_profile

df = DataFrame.read_parquet("data/sample_vn30_panel.parquet")

# Combine two registered alphas locally: 0.4 * Alpha_1 + 0.6 * Alpha_2
def ensemble_strategy(df: DataFrame) -> Series:
    a1 = get_alpha("sample_momentum").fn(df, lookback=20)
    a2 = get_alpha("vn30f_trend_atr").fn(df, fast_span=10, slow_span=30)
    return 0.4 * a1 + 0.6 * a2

engine = BacktestEngine(profile=get_profile("vn_stock_hsx"))
result = engine.run(df=df, alpha_fn=ensemble_strategy)
print(result.summary())
```

---

## 📚 Specification Index

The complete plan lives in [`specs/`](specs/). Start with [`specs/00_INDEX.md`](specs/00_INDEX.md).

| File | Document | Description |
| :--- | :--- | :--- |
| [`00_INDEX.md`](specs/00_INDEX.md) | **Index** | Reading order by role, status of every document. |
| [`01_OVERVIEW_AND_SCOPE.md`](specs/01_OVERVIEW_AND_SCOPE.md) | **Overview and scope** | Purpose, principles, what is in and out of scope, glossary. |
| [`02_ARCHITECTURE.md`](specs/02_ARCHITECTURE.md) | **Architecture** | Layers, repository layout, extension points, dependencies. |
| [`03_DATA_MODEL_AND_CONTRACTS.md`](specs/03_DATA_MODEL_AND_CONTRACTS.md) | **Data model and contracts** | Panel schema, alpha contract, types, public API names, errors. |
| [`04_SERIES_AND_DATAFRAME_API.md`](specs/04_SERIES_AND_DATAFRAME_API.md) | **Series and DataFrame API** | Pandas-like wrapper and its panel semantics. |
| [`05_TA_OPERATOR_CATALOG.md`](specs/05_TA_OPERATOR_CATALOG.md) | **TA operator catalog** | `ts_*`, `cs_*`, `tf_*`, `cdl_*` operators in three tiers. |
| [`06_CAUSALITY_AND_PARITY.md`](specs/06_CAUSALITY_AND_PARITY.md) | **Causality and parity** | Prefix test, lookback measurement, `pbt check`. |
| [`07_MARKET_PROFILES.md`](specs/07_MARKET_PROFILES.md) | **Market profiles** | Venue trading rules, calendar, the `binance_spot` profile, custom profiles. |
| [`08_SIMULATED_ACCOUNT_AND_RECONCILER.md`](specs/08_SIMULATED_ACCOUNT_AND_RECONCILER.md) | **Simulated account and reconciler** | One simulated account, weights to orders. |
| [`09_RISK_AND_WEIGHT_PIPELINE.md`](specs/09_RISK_AND_WEIGHT_PIPELINE.md) | **Risk and weight pipeline** | Position modes, caps, stops, circuit breakers. |
| [`10_BACKTEST_ENGINE.md`](specs/10_BACKTEST_ENGINE.md) | **Backtest engine** | Loop order, fill model, metrics, result object. |
| [`11_ALPHA_REGISTRY_AND_PLAYBOOK.md`](specs/11_ALPHA_REGISTRY_AND_PLAYBOOK.md) | **Alpha registry and playbook** | `@register_alpha`, discovery, example alphas. |
| [`12_OPTIMIZATION_AND_SNAPSHOTS.md`](specs/12_OPTIMIZATION_AND_SNAPSHOTS.md) | **Optimization and snapshots** | Grid search with train/test split, SQLite run store. |
| [`13_CLI.md`](specs/13_CLI.md) | **CLI** | `pbt` commands, flags, JSON output contract. |
| [`14_DATA_LOADING_AND_INGESTION.md`](specs/14_DATA_LOADING_AND_INGESTION.md) | **Data** | Loader, validation, fingerprint, sample generator, Binance public data fetcher. |
| [`15_PAPER_TRADING.md`](specs/15_PAPER_TRADING.md) | **Paper trading** | Feed (replay, Binance), simulated broker, paper loop. |
| [`16_WEB_UI.md`](specs/16_WEB_UI.md) | **Web UI** | Later milestone: browser dashboard that calls the CLI. |
| [`17_TERMINAL_UI.md`](specs/17_TERMINAL_UI.md) | **Terminal UI** | Optional, deferred. |
| [`18_AGENT_SKILL_AND_SETUP.md`](specs/18_AGENT_SKILL_AND_SETUP.md) | **Agent skill and setup** | `setup.sh` and the agent skill. |
| [`19_CODING_RULES.md`](specs/19_CODING_RULES.md) | **Coding rules** | Rules every pull request follows. |
| [`20_TESTING_AND_QUALITY.md`](specs/20_TESTING_AND_QUALITY.md) | **Testing and quality** | Required tests, invariants, CI. |
| [`21_TEAM_WORKFLOW.md`](specs/21_TEAM_WORKFLOW.md) | **Team workflow** | Lanes, file ownership, task lifecycle, working with AI developers. |
| [`22_ROADMAP_AND_MILESTONES.md`](specs/22_ROADMAP_AND_MILESTONES.md) | **Roadmap** | Milestones, exit criteria, effort. |
| [`23_TASK_BOARD.md`](specs/23_TASK_BOARD.md) | **Task board** | All tasks with dependencies and owned files. |
| [`24_DECISIONS_AND_OPEN_QUESTIONS.md`](specs/24_DECISIONS_AND_OPEN_QUESTIONS.md) | **Decisions and open questions** | Decision log, open questions, risks. |

---

## ⚖️ License & Open Source Commitment

This project is released under the **Apache 2.0 License**. It is 100% free and open-source for personal, academic, and commercial use, with zero proprietary enterprise paywalls.
