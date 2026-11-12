---
name: vector-trading
description: Quantitative alpha creation, backtesting, simulation, and hyperparameter optimization with VectorTrading. Use to author alphas using custom Pandas-style DataFrame and ta module (no raw Polars imports), simulate backtests across market profiles (Vietnam HSX T+2.5, VN30F Futures, Crypto, US), run grid searches, and query immutable simulation snapshots from alpha.sqlite3.
---

# VectorTrading Alpha & Simulation Skill

VectorTrading (`vector-trading`) is an education-first, pure vectorized quantitative research and backtesting engine. It features zero look-ahead bias, zero-warmup in-memory live execution, multi-market profiles ($T+2.5$, board lots), and immutable snapshot logging.

---

## 1. Golden Rules for Writing Alphas

1. **Zero External Imports:** Never import `polars`, `numpy`, or `pandas` in alpha files. Import exclusively from `vector_trading`:
   ```python
   from vector_trading import DataFrame, Series, register_alpha, ta
   ```
2. **Pure Functional TA:** Technical indicators are functions in `ta.*`, NOT DataFrame methods:
   - `ta.ts_*(series, ...)` for rolling time-series (e.g. `ta.ts_ema`, `ta.ts_rsi`, `ta.ts_atr`, `ta.ts_bollinger`)
   - `ta.cs_*(series, ...)` for cross-sectional ranking (e.g. `ta.cs_rank`, `ta.cs_zscore`, `ta.cs_demean`)
   - `ta.cdl_*(open, high, low, close)` for candlestick pattern recognition
3. **Single Source of Truth for Parameters:** Declare parameters and baseline defaults **only once** in the function signature. Never duplicate them in `@register_alpha`:
   ```python
   @register_alpha("alpha_name", description="Clear explanation")
   def alpha_name(df: DataFrame, fast: int = 10, slow: int = 30) -> Series:
       ...
   ```
4. **Causality Enforcement:**
   - `df['close'].shift(1)` is valid (lagged feature).
   - `df['close'].shift(-1)` inside an alpha is forbidden (triggers `LookaheadBiasError`).
   - Forward returns are permitted only inside `with target_context():` for label creation.

---

## 2. Recipe: Authoring a New Alpha Strategy

```python
# alphas/my_momentum_strategy.py
from vector_trading import DataFrame, Series, register_alpha, ta

@register_alpha(
    name="my_momentum_strategy",
    description="Cross-sectional 20-day momentum filtered by 50-day EMA and RSI < 70"
)
def my_momentum_strategy(
    df: DataFrame,
    lookback: int = 20,
    ema_span: int = 50,
    rsi_max: float = 70.0,
    top_pct: float = 0.90
) -> Series:
    # 1. Trend Filter
    trend = df['close'] > ta.ts_ema(df['close'], span=ema_span)
    
    # 2. Overbought Filter
    rsi = ta.ts_rsi(df['close'], period=14)
    not_overbought = rsi < rsi_max
    
    # 3. 20-bar percentage momentum
    mom = df['close'].pct_change(lookback)
    
    # 4. Cross-sectional ranking across all symbols at timestamp t
    valid_mom = (trend & not_overbought) * mom
    rank = ta.cs_rank(valid_mom, pct=True)
    
    # 5. Emit target weights in [0.0, 1.0]
    return (rank >= top_pct).astype(float)
```

---

## 3. Recipe: Running Backtests & Tri-Variant Comparisons

```python
# run_backtest.py
from vector_trading import (
    load_data,
    backtest,
    compare,
    RiskConfig,
    VN_STOCK_PROFILE,
    VN_FUTURES_PROFILE,
    get_registered_alpha,
)

# 1. Load data panel (from Parquet file)
data = load_data("data/vietnam_stocks_5y.parquet")

# 2. Select strategy
alpha = get_registered_alpha("my_momentum_strategy", lookback=25)

# 3. Run backtest with realistic Vietnam T+2.5 settlement rules
result = backtest(
    alpha=alpha,
    data=data,
    profile=VN_STOCK_PROFILE,
    initial_cash=1_000_000_000, # 1B VND
)

print(result.summary())

# 4. Or run Tri-Variant Comparison (Raw vs Risk-Managed vs VN-INDEX Benchmark)
risk = RiskConfig(
    stop_loss_pct=0.06,          # 6% Stop Loss
    trailing_stop_pct=0.04,      # 4% Trailing Stop
    max_portfolio_dd_pct=0.12,   # 12% Max DD Kill Switch
    max_asset_weight=0.10,       # 10% per stock limit
)

comparison = compare(
    alpha=alpha,
    data=data,
    profile=VN_STOCK_PROFILE,
    risk_config=risk,
    initial_cash=1_000_000_000,
    benchmark_symbol="VNINDEX"
)
comparison.print_table()
```

---

## 4. Recipe: Grid Optimization & Querying Snapshots

Optimization search spaces are **decoupled** and submitted on the fly. Every combination evaluated creates an immutable snapshot in `alpha.sqlite3`.

### CLI Optimization:
```bash
# Ad-hoc CLI grid sweep
pbt optimize --strategy alphas/my_momentum_strategy.py \
             --grid "lookback=[15,20,25]" \
             --grid "ema_span=[30,50,60]" \
             --objective sharpe_ratio \
             --top 10

# Disqualify parameter sets with fewer than 30 trades
pbt optimize --strategy alphas/my_momentum_strategy.py --min-trades 30
```

### Python Querying Snapshots from SQLite (`alpha.sqlite3`):
```python
from vector_trading import list_runs, get_run_snapshots

# 1. List all historical optimization runs for a strategy
runs = list_runs(alpha_name="my_momentum_strategy")
print(runs) # Returns run IDs, source SHAs, combinations, and best Sharpe

# 2. Query ranked snapshots for a specific run ID
snapshots = get_run_snapshots(run_id=runs[0]["id"], top_k=5)
for snap in snapshots:
    print(f"Rank {snap['rank']}: Params={snap['params']}, Sharpe={snap['sharpe_ratio']}, MDD={snap['max_drawdown']}")
```

---

## 5. Standalone CLI Quick Reference (No Server Needed)

All commands execute directly in-process against the core engine and SQLite database without launching a web server or daemon:

| Command | Action |
| :--- | :--- |
| `pbt simulate --strategy <file.py>` | Run baseline simulation with terminal summary report. |
| `pbt simulate --strategy <file.py> --set p=10` | Run simulation with parameter override without modifying code. |
| `pbt optimize --strategy <file.py> --grid "p=[1,2]"` | Run parameter grid search and record immutable snapshots. |
| `pbt runs list --alpha <name> --page 1` | Query and filter historical runs with pagination. |
| `pbt runs show <run-id> --page 1 --page-size 10` | Show detailed run summary and paginated parameter steps. |
| `pbt profiles list` | List all built-in and discovered custom market profiles. |
| `pbt profiles validate <file.yaml>` | Strictly validate custom market profile against schema. |
| `pbt alphas list --strategy <file.py>` | Introspect registered alpha names and parameter signatures. |
| `pbt data inspect <file.parquet>` | Instant microsecond Parquet schema and bounds check. |
| `pbt tui` | Launch high-density 4-cockpit Python Textual terminal UI. |
| `pbt ui --open` | Launch Next.js fullstack quantitative web dashboard (calls CLI only). |
