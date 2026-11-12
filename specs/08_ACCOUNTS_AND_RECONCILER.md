# Spec 08: Accounts and the Reconciler

| | |
|---|---|
| **Status** | Ready |
| **Milestone** | Cash account and reconciler in M1. Margin account in M2. |
| **Owner lane** | ACC |
| **Code** | `vector_trading/portfolio/account.py`, `cash_account.py`, `margin_account.py`, `reconciler.py` |
| **Depends on** | [03 Contracts](03_DATA_MODEL_AND_CONTRACTS.md), [07 Profiles](07_MARKET_PROFILES.md) |
| **Used by** | [10 Backtest](10_BACKTEST_ENGINE.md), [15 Live](15_LIVE_AND_PAPER_TRADING.md) |

---

## 1. Overview

```
allowed target weights          Account (state)
(from the weight pipeline)      cash, positions, lots
            │                          │
            ▼                          ▼
        ┌───────────────────────────────────┐
        │            Reconciler             │──► list[OrderIntent]
        │  weights -> quantities -> deltas  │──► list[Rejection]
        └───────────────────────────────────┘
```

- The **account** holds state and knows what is possible: how much can be sold now, how much can be
  bought, what the equity is.
- The **reconciler** is a pure function of (target weights, prices, account, time, config). It holds
  no state.

There are two account classes because the money mechanics differ:

| | Cash account | Margin account |
|---|---|---|
| Used by | Stocks without shorting, crypto spot | Futures, perpetuals, margin stock accounts |
| Buying | Pays full value from cash | Posts margin; cash changes only by fees |
| Profit and loss | Realized when sold | Realized into cash when the position is reduced |
| Short positions | Not possible | Allowed |
| Settlement lock | Yes, per lot | No |
| Limit on size | Cash available | Initial margin against equity |

## 2. Common definitions

For a symbol with price `p` (raw), profile `price_scale = s`, `contract_multiplier = m`:

```
unit_value   = p * s * m                    # currency value of quantity 1
market_value = qty * unit_value             # signed
```

`s` and `m` come from the instruments table when present, otherwise from the profile.

## 3. Cash account (`cash_account.py`)

### 3.1 State

| Field | Meaning |
|---|---|
| `cash` | Currency balance. Never negative after `apply_fill`. |
| `lots` | List of `Lot` per symbol, oldest first (FIFO) |
| `realized_pnl`, `fees_paid`, `tax_paid` | Running totals |

### 3.2 Behaviour

| Method | Rule |
|---|---|
| `equity(prices)` | `cash + sum(qty * unit_value)` |
| `position_qty(symbol)` | Sum of lot quantities |
| `sellable_qty(symbol, at)` | Sum of quantities of lots with `sellable_from <= at` |
| `max_buy_qty(symbol, price, prices)` | Largest `q` with `q * unit_value * (1 + taker_fee_bps/1e4) + q * fee_per_contract <= cash * (1 - cash_buffer_pct)` |
| `max_short_qty(...)` | Always `0` |
| `apply_fill(buy)` | `cash -= value + fee`. Append a `Lot` with `sellable_from = calendar.sellable_from(fill.timestamp)`. |
| `apply_fill(sell)` | Consume **sellable** lots oldest first. `cash += value - fee - tax`. Realized PnL = sum over consumed lots of `(sell_price - lot_price) * qty * s * m`, minus fee and tax of this fill. Returns it. |
| `apply_adjustment(symbol, ratio, raw_open)` | Multiply each lot quantity by `ratio`, divide each lot price by `ratio`. Round the total down to `lot_size`; credit the remainder as cash at `raw_open`. |

Selling more than `sellable_qty` raises `ValueError`. It is a programming error: the reconciler
must never ask for it.

Buy cost per lot does not include the buy fee in the lot price. Fees are reported separately, and
the round-trip PnL in the trade list is net of both fees and the tax.

## 4. Margin account (`margin_account.py`)

### 4.1 State

| Field | Meaning |
|---|---|
| `cash` | Collateral balance |
| `positions` | Per symbol: signed `qty` and `avg_price` |
| `realized_pnl`, `fees_paid`, `tax_paid`, `funding_paid` | Running totals |

### 4.2 Behaviour

| Method | Rule |
|---|---|
| `equity(prices)` | `cash + sum(qty * (p - avg_price) * s * m)` |
| `margin_used(prices)` | `sum(abs(qty) * unit_value) * initial_margin_pct` |
| `sellable_qty(symbol, at)` | `abs(position_qty)` (nothing is locked) |
| `max_buy_qty`, `max_short_qty` | Largest quantity that keeps `margin_used_after <= equity * (1 - cash_buffer_pct)`. Reducing an existing opposite position is always allowed. |
| `apply_fill` | See 4.3 |
| `apply_cash_flow(amount, note)` | `cash += amount`; used for funding |

### 4.3 Fill accounting (average-cost method)

Let the position before the fill be `(q0, a0)` and the fill be signed quantity `dq` at price `p`.

| Case | New quantity | New average price | Realized PnL |
|---|---|---|---|
| Opening or adding (`q0 == 0` or same sign as `dq`) | `q0 + dq` | `(q0*a0 + dq*p) / (q0 + dq)` | `0` |
| Reducing (`abs(dq) <= abs(q0)`, opposite sign) | `q0 + dq` | `a0` (or `0` when flat) | `-dq * (p - a0) * s * m` |
| Flipping (`abs(dq) > abs(q0)`, opposite sign) | `q0 + dq` | `p` | `q0 * (p - a0) * s * m` on the closed part |

Then `cash += realized_pnl - fee - tax`. The value returned is `realized_pnl - fee - tax`.

### 4.4 Funding (perpetuals)

If the panel has a `funding_rate` column, then on each bar where it is non-null:

```
cash_flow = -qty * unit_value(close) * funding_rate
```

A long position pays when the rate is positive. The engine calls `apply_cash_flow`. Funding is
included in equity and reported as `funding_paid`.

### 4.5 Liquidation

After marking to market at each bar close, if

```
equity < sum(abs(qty) * unit_value) * maintenance_margin_pct
```

the engine creates `OrderIntent(reason=MARGIN_LIQUIDATION)` for every position, to be filled on the
next bar like any other order, and records a `MARGIN_LIQUIDATION` event. Trading resumes normally
after the liquidation fills (the alpha's next targets apply). If equity is zero or negative the run
stops and the result is marked `bankrupt = true`.

## 5. The reconciler (`reconciler.py`)

### 5.1 Signature

```python
def reconcile(
    targets: Mapping[str, float],        # allowed target weight per symbol; missing symbol = 0.0
    prices: Mapping[str, float],         # raw decision price per symbol (close of the decision bar)
    account: Account,
    fill_time: datetime,                 # when these orders will execute
    config: ReconcileConfig,             # rebalance_tolerance_pct, cash_buffer_pct
) -> tuple[list[OrderIntent], list[Rejection]]: ...
```

### 5.2 Algorithm

```
universe = symbols in targets  ∪  symbols with a position
equity   = account.equity(prices)

for each symbol in universe:
    w  = targets.get(symbol, 0.0)
    if symbol has no price:                       # no bar on the decision bar
        if position != 0: record Rejection(NO_PRICE)
        continue
    target_qty = w * equity / unit_value
    target_qty = round_toward_zero(target_qty, lot_size)
    delta      = target_qty - account.position_qty(symbol)

    # 1. tolerance band: ignore small changes, but always allow a full exit
    if target_qty != 0 and abs(delta) * unit_value < rebalance_tolerance_pct * equity:
        record Rejection(BELOW_TOLERANCE); continue
    if 0 < abs(delta) < min_qty and target_qty != 0:
        record Rejection(BELOW_MIN_QTY); continue
    collect (symbol, delta)

process reductions first (trades that lower abs(position)), then increases:

    reduction (selling a long, or buying back a short):
        allowed = min(abs(delta), account.sellable_qty(symbol, fill_time))   # cash account lock
        if allowed < abs(delta): record Rejection(SETTLEMENT_LOCK)
        simulate the cash effect so that later buys can use the proceeds

    increase, long side:
        allowed = min(delta, account.max_buy_qty(...) given the simulated cash)
        round allowed down to lot_size
        if allowed < delta: record Rejection(NO_CASH or MARGIN)

    increase, short side:
        if not profile.allow_short: record Rejection(NO_SHORT); allowed = 0
        else: allowed = min(abs(delta), account.max_short_qty(...)), rounded down

    if allowed >= min_qty (or it is a full exit): emit OrderIntent(symbol, signed allowed, REBALANCE)
```

Processing order inside each group is by symbol name, so the result is deterministic.

A trade that crosses zero (long to short) is split into the reduction part and the increase part
and each follows its own rule.

### 5.3 Rounding

`round_toward_zero(x, step)` = `sign(x) * floor(abs(x) / step) * step`, computed with a small
epsilon (`1e-9 * step`) so that `300.0000001` does not become `200`. This function lives in
`portfolio/reconciler.py` and is the only quantity-rounding function in the code base.

### 5.4 `ReconcileConfig`

| Field | Default | Meaning |
|---|---|---|
| `rebalance_tolerance_pct` | `0.0025` | Skip a change smaller than this fraction of equity. Stops daily churn caused by small equity moves. |
| `cash_buffer_pct` | `0.002` | Fraction of cash (or equity, for margin) kept unused, so that a gap between the decision price and the fill price does not make cash negative. |

These fields are part of `BacktestConfig` ([Spec 10](10_BACKTEST_ENGINE.md)).

### 5.5 What the reconciler does not do

- It does not look at stops, drawdown or position modes. That is the weight pipeline and the risk
  module ([Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md)).
- It does not know about price bands. A fill can still be refused by the fill model
  ([Spec 10](10_BACKTEST_ENGINE.md), section 4.3). The next bar's reconciliation simply tries again.
- It does not keep pending orders. Each bar it recomputes from the current account state.

## 6. Worked examples (these become unit tests)

**E1. Lot rounding.** Equity 1,000,000,000, target 10% in a stock at 28,400, lot 100.
`target_qty = 100,000,000 / 28,400 = 3,521.1` -> `3,500`.

**E2. Settlement lock.** Holding 4,000 shares bought on Monday. On Tuesday the target is 0. Fill time
is Wednesday 09:00. `sellable_qty = 0` -> no order, `Rejection(SETTLEMENT_LOCK, wanted 4000, allowed 0)`.
With fill time Thursday 09:00 the full 4,000 is sold.

**E3. Sells fund buys.** Cash 0, holding A worth 100, target A = 0 and B = 1.0. The sell of A is
simulated first, so the buy of B is sized against the proceeds minus fee and tax and the buffer.

**E4. Futures sizing.** Equity 1,000,000,000 VND, target weight 1.0, price 1,300, multiplier 100,000.
`unit_value = 130,000,000`. `target_qty = 7.69` -> `7` contracts. Margin used at 17% is
154,700,000.

**E5. Opening a short.** Margin account, flat, target -0.5, price 100, equity 10,000, lot 1.
`target_qty = -50`. `max_short_qty` allows it. Intent: sell 50.

**E6. Short refused.** Cash account, flat, target -0.5 -> `Rejection(NO_SHORT)`, no intent.
(The weight pipeline normally clips this earlier; the reconciler is the last line of defence.)

**E7. Tolerance.** Equity 1,000,000,000, default tolerance 0.25%, lot 100. Holding 3,500 shares and
the new target quantity is 3,600. At a price of 28,400 one lot is 0.284% of equity -> order emitted.
At a price of 2,840 one lot is 0.028% of equity -> `BELOW_TOLERANCE`, no order.

**E8. Fractional quantity.** Crypto spot, lot 0.00001, equity 10,000, target 0.5, price 64,321.5.
`target_qty = 0.07773...` -> `0.07773`.

## 7. Acceptance checklist

- [ ] `CashAccount` and `MarginAccount` both satisfy the `Account` protocol (`isinstance` check with `runtime_checkable` plus a shared behaviour test suite).
- [ ] Examples E1 to E8 are unit tests.
- [ ] Property test: for random targets and prices, a cash account never ends with negative cash, never sells more than `sellable_qty`, and never holds a negative quantity.
- [ ] Property test: for a margin account, after reconcile and fill at the decision price, `margin_used <= equity`.
- [ ] Property test: the sum of realized PnL, unrealized PnL, fees, tax and funding equals `equity - initial_cash` to within `1e-6` of equity.
- [ ] `reconcile` is deterministic: same inputs, same output order.
- [ ] A symbol that is held but absent from `targets` is sold.
- [ ] A symbol with no price on the decision bar is skipped with `NO_PRICE` and does not raise.
- [ ] Quantity rounding exists in exactly one function.

## 8. Tasks

`ACC-01` to `ACC-09` on the [task board](23_TASK_BOARD.md).
