# Spec 08: The Simulated Account and the Reconciler

| | |
|---|---|
| **Status** | Ready |
| **Milestone** | M1 (account and reconciler). Property tests in M2. |
| **Owner lane** | ACC |
| **Code** | Rust only: `crates/vt-core/src/{account,sim_account,reconciler,rules}.rs`; the instruments file loader is `crates/vt-io/src/instruments.rs` |
| **Depends on** | [03 Contracts](03_DATA_MODEL_AND_CONTRACTS.md), [07 Profiles](07_MARKET_PROFILES.md) |
| **Used by** | [10 Backtest](10_BACKTEST_ENGINE.md), [15 Paper trading](15_PAPER_TRADING.md) |
| **Scope decision** | [D-31](24_DECISIONS_AND_OPEN_QUESTIONS.md): one simple simulated account. No real-account features. |

---

## 1. Overview

> **Language.** Everything in this spec is implemented in Rust (`vt-core`). Code shown in Python
> notation below states the contract; the Rust signatures follow it with `f64`, `&str` and
> `Result<_, VtError>`. Python never calls it directly ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md)).
> The worked examples E1 to E10 are Rust unit tests and shared golden files.
```
allowed target weights          SimAccount (state)
(from the weight pipeline)      cash, positions
            │                          │
            ▼                          ▼
        ┌───────────────────────────────────┐
        │            Reconciler             │──► list[OrderIntent]
        │  weights -> quantities -> deltas  │──► list[Rejection]
        └───────────────────────────────────┘
```

- The **account** holds state (cash, positions) and answers two questions: what is the equity, and
  how much more can be opened.
- The **reconciler** is a pure function of (target weights, prices, account, symbol rules, config).
  It holds no state.

### 1.1 What this project does and does not do

This project **simulates**. It does not model a broker's account.

| Included | Not included (see [D-31](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
|---|---|
| One account in one currency | Several accounts, sub-accounts, currencies or transfers |
| Cash, signed positions, average cost | Lots, FIFO, tax lots |
| Fees as a share of traded value | Taxes, rebates, fee tiers by volume |
| Long positions; short positions when the profile allows | Borrow cost, funding, margin calls, liquidation |
| A leverage limit (`max_leverage`) | Interest on borrowed cash |
| Any quantity can be sold at once | Settlement locks, sellable quantity |
| Realized and unrealized PnL | Corporate actions applied to positions |

The `Account` protocol ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md), section 6) stays small so that a
different account model (for example one that talks to an exchange) can be added **later** as a
custom implementation without changing the engine. Version 1 ships exactly one implementation:
`SimAccount`.

## 2. Symbol rules (`core/instruments.py`)

The reconciler and the fill model need the size rules of a symbol. They get them from one place:

```python
@dataclass(frozen=True)
class TradingRules:
    lot_size: float
    min_qty: float
    min_notional: float

class SymbolRules:
    def __init__(self, profile: MarketProfile, instruments: pl.DataFrame | None = None): ...
    def get(self, symbol: str) -> TradingRules: ...     # instruments row if present, else profile default
```

A missing or null instruments value falls back to the profile value. `min_qty` is never below
`lot_size`.

## 3. `SimAccount` (`crates/vt-core/src/sim_account.rs`)

```python
SimAccount(profile: MarketProfile, initial_cash: float,
           max_leverage: float | None = None, cash_buffer_pct: float = 0.002)
```

`max_leverage` defaults to `profile.max_leverage`. The engine passes
`min(profile.max_leverage, risk.max_gross_leverage)` and `config.cash_buffer_pct`.

### 3.1 State

| Field | Meaning |
|---|---|
| `cash` | Balance in the profile currency. It can be negative only when leverage above 1 is used. |
| `positions` | Per symbol: signed `qty` and `avg_price` (average entry price). Long is positive. |
| `realized_pnl`, `fees_paid` | Running totals |

### 3.2 Definitions

```
market_value(symbol) = qty * price                      # signed
equity               = cash + sum(market_value)
gross                = sum(abs(market_value))
```

### 3.3 Methods

| Method | Rule |
|---|---|
| `equity(prices)` | As above. A symbol without a usable price (none, or one that is NaN, infinite, zero or negative) is valued at its last good price, or at its `avg_price` if none. The same holds for `gross`, the value of the positions, the open profit, `max_open_qty` and `snapshot`, and for the stock and the future account. |
| `position_qty(symbol)` | Signed quantity, `0.0` when absent |
| `max_open_qty(symbol, side, price, prices)` | Largest quantity that **increases** the absolute position in the direction of `side`. See 3.4. |
| `apply_fill(fill)` | See 3.5. Returns the realized PnL of this fill, net of its fee. |
| `snapshot(prices, at)` | `AccountSnapshot` ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md), section 5) |

Reducing a position is always possible, up to its size. The reconciler never asks for more.
Selling or buying more than the position when that would flip the sign is split by the reconciler
into a reduction and an increase.

### 3.4 Buying power

```
fee_rate = taker_fee_bps / 10000
room     = equity * max_leverage * (1 - cash_buffer_pct) - gross
max_open_qty = max(0, room) / (price * (1 + max(1, max_leverage) * fee_rate))
```

The fee of a fill lowers equity, and with it the limit `equity * max_leverage`, by `max_leverage`
units per unit of fee. The divisor therefore charges the fee at the leverage it uses up, and never
at less than 1. After a fill of `max_open_qty` at the decision price (before rounding down to the
lot):

```
max_leverage * equity' - gross' = max_leverage * equity - gross - q * price * (1 + max_leverage * fee_rate)
                               >= cash_buffer_pct * max_leverage * equity
```

so `gross' <= equity' * max_leverage` holds and at least the whole buffer stays as slack, which is
what it is for (section 4.3). At `max_leverage <= 1` the divisor is `price * (1 + fee_rate)`, as
before. Above 1 an increase is smaller by the ratio `(1 + fee_rate) / (1 + max_leverage * fee_rate)`
when buying power binds: leverage 5 at 10 bps, cash 10,000, price 100: `496.51`, not `498.50`
(whose gross 49,850 is over `equity' * 5 = 49,750.75`).

If the increase would open a short position (selling when flat or short) and `profile.allow_short`
is false, `max_open_qty` is `0`. `cash_buffer_pct` is the constructor argument (default from
`ReconcileConfig`, section 4.3).

With `max_leverage = 1` and no shorts this rule keeps cash positive: `gross <= equity * (1 - buffer)`
means at least the buffer is held in cash.

### 3.5 Fill accounting (average-cost method)

Let the position before the fill be `(q0, a0)` and the fill have signed quantity `dq` (positive for
a buy) at price `p`, with fee `f = abs(dq) * p * fee_rate`.

| Case | New quantity | New average price | Realized PnL (before fee) |
|---|---|---|---|
| Opening or adding (`q0 == 0` or same sign as `dq`) | `q0 + dq` | `(q0*a0 + dq*p) / (q0 + dq)` | `0` |
| Reducing (`abs(dq) <= abs(q0)`, opposite sign) | `q0 + dq` | `a0` (or `0` when flat) | `-dq * (p - a0)` |
| Flipping (`abs(dq) > abs(q0)`, opposite sign) | `q0 + dq` | `p` | `q0 * (p - a0)` on the closed part |

The new quantity `q0 + dq` is a decimal sum. When `q0` and `dq` are the nearest f64s to decimals
with at most `p` places (`p <= 12`), each under 1e15 units of `10^-p`, the account stores the
nearest f64 to their exact sum; otherwise it stores the binary sum. Whether the position is flat
is decided first, from the binary sum: flat when `abs(q0 + dq) <= 1e-9 * max(abs(q0), abs(dq))`.
A fill from flat is stored as given. Holding 1000 and selling 999.999 leaves `0.001`, where the
binary sum is `0.0009999999999763531`. The decimal sum rounds nothing to the lot: holding
0.07765227 and selling 0.07765 leaves `0.00000227`.

Then:

```
cash         -= dq * p + f            # a buy lowers cash, a sell raises it
realized_pnl += realized (before fee)
fees_paid    += f
return realized - f
```

**Accounting identity** (tested as invariant I1): `equity - initial_cash = realized_pnl + unrealized_pnl - fees_paid`
at all times, where `unrealized_pnl = sum(qty * (price - avg_price))`.

## 4. The reconciler (`crates/vt-core/src/reconciler.rs`)

### 4.1 Signature

```python
def reconcile(
    targets: Mapping[str, float],        # allowed target weight per symbol; missing symbol = 0.0
    prices: Mapping[str, float],         # raw decision price per symbol (close of the decision bar)
    account: Account,
    rules: SymbolRules,
    config: ReconcileConfig,             # rebalance_tolerance_pct, cash_buffer_pct
    at: datetime,                        # decision time, stamped on every Rejection
) -> tuple[list[OrderIntent], list[Rejection]]: ...
```

Weights mean `qty * price / equity` ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md), section 3).

### 4.2 Algorithm

```
universe = symbols in targets  ∪  symbols with a position
equity   = account.equity(prices)

for each symbol in universe (sorted by name):
    w  = targets.get(symbol, 0.0)
    if symbol has no usable price:                # no bar on the decision bar, or a price that is
                                                  # NaN, infinite, zero or negative
        if position != 0: record Rejection(NO_PRICE)
        continue
    r          = rules.get(symbol)
    target_qty = round_toward_zero(w * equity / price, r.lot_size)
    exit_all   = (target_qty == 0 and position != 0)
    delta      = -sign(position) * closing_qty(position, r.lot_size) if exit_all
                 else round_toward_zero_of(target_qty - position, r.lot_size,
                                           max(abs(target_qty), abs(position)))
    if delta == 0:                                # nothing to order on the lot grid
        if exit_all: record Rejection(BELOW_MIN_QTY, wanted -position, allowed 0)
        continue

    # 1. tolerance band: ignore small changes, but always allow a full exit
    if not exit_all and abs(delta) * price < rebalance_tolerance_pct * equity:
        record Rejection(BELOW_TOLERANCE); continue
    # 2. size floors: also waived for a full exit
    if not exit_all and 0 < abs(delta) < r.min_qty:
        record Rejection(BELOW_MIN_QTY); continue
    if not exit_all and 0 < abs(delta) * price < r.min_notional:
        record Rejection(BELOW_MIN_NOTIONAL); continue
    collect (symbol, delta)

process reductions first (trades that lower abs(position)), then increases:

    reduction (selling a long, or buying back a short):
        allowed = closing_qty(position, r.lot_size) if the trade closes or crosses zero, else abs(delta)
        simulate the fill at the decision price on a copy of the account,
        so that later increases can use the proceeds
        the rest of a trade that crosses zero: round_toward_zero_of(delta - reduction, r.lot_size,
        max(abs(delta), abs(position))); a closing reduction is never above abs(position)

    increase, long side (buy while flat or long):
        allowed = min(delta, account_copy.max_open_qty(symbol, BUY, price, prices))
        round allowed down to r.lot_size
        if allowed < round_toward_zero(delta, r.lot_size): record Rejection(NO_CASH)

    increase, short side (sell while flat or short):
        if not profile.allow_short: record Rejection(NO_SHORT); allowed = 0
        else: allowed = min(abs(delta), account_copy.max_open_qty(symbol, SELL, price, prices)), rounded down
              if allowed < round_toward_zero(abs(delta), r.lot_size): record Rejection(NO_CASH)

    if allowed >= r.min_qty and allowed * price >= r.min_notional (or it is an exit):
        emit OrderIntent(symbol, signed allowed, REBALANCE)
        update the account copy with the simulated fill
```

Processing order inside each group is by symbol name, so the result is deterministic.

A trade that crosses zero (long to short) is split into the reduction part and the increase part
and each follows its own rule.

### 4.3 `ReconcileConfig` and rounding

| Field | Default | Meaning |
|---|---|---|
| `rebalance_tolerance_pct` | `0.0025` | Skip a change smaller than this fraction of equity. Stops churn caused by small equity moves. |
| `cash_buffer_pct` | `0.002` | Fraction of equity kept unused, so that a gap between the decision price and the fill price does not push cash below zero. |

These fields are part of `BacktestConfig` ([Spec 10](10_BACKTEST_ENGINE.md)).

`round_toward_zero_of(x, step, size)` = `sign(x) * floor(abs(x) / step + t) * step`, with a
tolerance of `t = min(0.5, max(1e-9, 1024 * 2^-52 * size / step))` lots, where `size` is the
largest operand `x` came from (`abs(x)` is always included). `round_toward_zero(x, step)` is the
same rule with `size = abs(x)`. Below 4,398 lots `t` is `1e-9`, so that `0.3000000001` does not
become `0.2`; above, `t` grows with the float error of the lot count, so that a grid value keeps
every lot at any size, and the cap of half a lot keeps an exact value from rounding up.
`closing_qty(position, lot)` is `round_toward_zero(abs(position), lot)`, or `abs(position)` when
that is larger. `round_toward_zero_of` lives in `crates/vt-core/src/reconciler.rs`:
`round_toward_zero` and `closing_qty` are built on it, and it is the only function that rounds a
quantity to the lot. The account's decimal sum (section 3.5) removes binary noise and rounds
nothing to the lot.

### 4.4 What the reconciler does not do

- It does not look at stops, drawdown or position modes. That is the weight pipeline and the risk
  module ([Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md)).
- It does not bring an account back under its leverage limit because a price move put it over.
  A reduction is sized on equity before its own fee, the tolerance band and the minimum quantity
  and notional can skip a small one, and a target at or beyond the held size records `NO_CASH` and
  trades nothing. The gross limit of the weight pipeline ([Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md),
  step 7) caps every target at the limit, so the next decision reduces toward it as toward any
  target. With equity at or below zero no position size meets the bound: every target is zero and
  the position is closed in full.
- It does not keep pending orders. Each bar it recomputes from the current account state.
- It does not know about fill prices. A fill can still be reduced by the fill model
  ([Spec 10](10_BACKTEST_ENGINE.md), section 4.3).

## 5. Worked examples (these become unit tests)

Unless stated: fee 10 bps, `cash_buffer_pct` 0.002, `rebalance_tolerance_pct` 0.0025, `max_leverage` 1.0.

**E1. Lot rounding.** Equity 10,000, target weight 0.5, price 64,321.5, lot 0.00001.
`target_qty = 5,000 / 64,321.5 = 0.0777373...` -> `0.07773`.

**E2. Sells fund buys.** Holding 100 of A at price 100 (equity 10,000, cash 0). Targets A = 0 and
B = 1.0, B at price 50, lot 0.01. B wants `10,000 / 50 = 200`.
The sale of A is simulated first: cash `10,000 - 10 (fee) = 9,990`. Room for B is
`9,990 * 0.998 = 9,970.02`; `max_open_qty = 9,970.02 / (50 * 1.001) = 199.2012`, rounded down to
`199.20`. Result: `SELL 100 A`, `BUY 199.20 B`, and `Rejection(NO_CASH, wanted 200, allowed 199.20)`.

**E3. Short refused.** Flat, `allow_short: false`, target -0.5, price 100, equity 10,000, lot 0.01 ->
`Rejection(NO_SHORT, wanted -50, allowed 0)`, no intent. (The weight pipeline normally clips this
earlier; the reconciler is the last line of defence.)

**E4. Short opened.** Same, but `allow_short: true`. `target_qty = -50.00`. Room is `9,980`;
`max_open_qty = 9,980 / 100.1 = 99.70`, which is enough. Intent: `SELL 50`.

**E5. Leverage cap.** `allow_short: true`, `max_leverage` 1.0, target -1.5, price 100, equity 10,000.
`target_qty = -150`. `max_open_qty = 99.70`. Intent `SELL 99.70` and
`Rejection(NO_CASH, wanted -150, allowed -99.70)`.

**E6. Tolerance.** Equity 10,000, tolerance 0.25% = 25. Holding 0.07773 at price 64,321.5.
A new target quantity of `0.07793` changes the position by `0.0002` = 12.86 -> `BELOW_TOLERANCE`.
A new target of `0.07833` changes it by `0.0006` = 38.59 -> `BUY 0.0006`.

**E7. Minimum notional.** Equity 100, price 10, lot 0.1, `min_notional` 5, flat, target 0.03.
`target_qty = 0.3` (value 3.0): above the tolerance (0.25) but below 5 -> `BELOW_MIN_NOTIONAL`,
no intent.

**E8. A full exit is never blocked.** Equity 100,000 (tolerance 250). Holding 0.3 of a symbol at
price 10 (value 3), target 0 -> `SELL 0.3` is emitted although the value is below both the
tolerance and `min_notional`. A position under one lot cannot be ordered (E12).

**E9. Held symbol without a usable price.** A symbol with a position has no bar on the decision bar,
or its price there is NaN, infinite, zero or negative -> `Rejection(NO_PRICE, wanted -position,
allowed 0)`, no exception, no order. Without a position there is no record either. The orders of every
other symbol are those of a bar without that price (`REC-R4`,
[Spec 43](43_LOGIC_PROOF.md) section 3.10): holding 40 A and 40 B at 100 with an equity of 10,000 and
targets of 0.4 and 0.5, a NaN price of A gives `BUY 10 B`.

A paper session, a live run and a live session leave out a bar whose open, high, low or close is such a
price before the alpha and the account see it: the symbol counts as without a bar, and no price is made up.
A paper session writes the event `BAD_PRICE` with the time and the prices by symbol; the report of a live
run has a row in `rejected` with the reason `BAD_PRICE`; the `reason` of the bar of a live session names the
prices. When no symbol has a good price at a bar, nothing is decided there, and an older bar never takes its
place: a live session skips it. Every other fault of the dataset is refused as before.

**E10. Average cost and PnL.** Buy 2 at 100, buy 2 at 110 (average 105), sell 3 at 120, fee 0:
realized `3 * (120 - 105) = 45`; remaining 1 at average 105. Then sell 3 at 100 (flip): the closed
part is 1 unit, `1 * (100 - 105) = -5`; new position -2 at average 100.

**E11. A partial reduction on the grid.** Lot 0.01, holding 59.95 at price 100, target 40.00. The
change `40.00 - 59.95` is `-19.950000000000003` in binary -> `SELL 19.95`, no rejection. A short of
-59.95 with target -40.00 -> `BUY 19.95`.

**E12. A venue position off the grid.** Lot 0.00001, `min_notional` 5, holding 0.07765227 at price
64,321.5, target 0 -> `SELL 0.07765`; the rest stays held. Holding 0.00000227, target 0 -> no
intent and `Rejection(BELOW_MIN_QTY, wanted -0.00000227, allowed 0)`. At lot 100: holding 150,
target 0 -> `SELL 100`; holding 50, target 0 -> `BELOW_MIN_QTY(wanted -50, allowed 0)`; holding
150, target 100 -> the change rounds to 0: no intent and no rejection; holding 1,050, target 500
-> `SELL 500`.

**E13. A reversal off the grid.** `allow_short: true`, lot 0.00001, holding 0.07765227 at price
64,321.5, target -0.05 -> `SELL 0.07765`, then `SELL 0.05`.

**E14. One lot at tolerance 0.** Lot 0.01, price 100, `rebalance_tolerance_pct` 0. Holding 40.00,
target 40.01 -> `BUY 0.01`; holding 40.01, target 40.00 -> `SELL 0.01`. Holding
`0.30000000000000004` (the binary `0.1 + 0.2`, seeded as one fill), target 0.3 -> no intent and no
rejection.

**E15. A large order keeps every lot.** Lot 0.00001, price 1, `rebalance_tolerance_pct` 0. Flat,
target 776.79936 -> `BUY 776.79936`; holding 776.79936, target 0 -> `SELL 776.79936`; target 500
-> `SELL 276.79936`.

**E16. An exit after a large reduction ends flat.** Lot 0.00001, price 1, `min_notional` 5. Buy
1000, then sell 999.999: the account holds `0.001` (section 3.5). Target 0 -> `SELL 0.001`, and the
account is flat. With `min_notional` 0 and `rebalance_tolerance_pct` 0, target 0.0005 ->
`SELL 0.0005`.

## 6. Acceptance checklist

- [ ] `SimAccount` satisfies the `Account` protocol (`isinstance` check with `runtime_checkable` plus the shared behaviour suite).
- [ ] Examples E1 to E10 are unit tests.
- [ ] Property test: for random targets and prices on a long-only profile with `max_leverage` 1, after reconcile and fill at the decision price, cash is never negative and no position is negative.
- [ ] Property test (`crates/vt-core/tests/leverage_bound.rs`): after reconcile and fills at the decision price, gross exposure is at most the larger of `equity * max_leverage` and the gross exposure before the decision; an account at or under the limit before a decision is at or under it after, while `max_leverage * fee_rate < 1`. The test covers shorts, several symbols, a price move between decisions and targets beyond the limit.
- [ ] Property test: `equity - initial_cash = realized_pnl + unrealized_pnl - fees_paid` to within `1e-6` of equity after random fill sequences.
- [ ] Mirror test: flipping all signs of positions and mirroring prices around the entry mirrors the PnL.
- [ ] `reconcile` is deterministic: same inputs, same output order.
- [ ] A symbol that is held but absent from `targets` is sold.
- [ ] A held symbol with no usable price on the decision bar (none, or one that is NaN, infinite, zero or negative) is skipped with `NO_PRICE` and does not raise.
- [ ] The bad price of one held symbol changes no order of another symbol (`REC-R4`).
- [ ] Rounding a quantity to the lot exists in exactly one function, `round_toward_zero_of`.
- [ ] Per-symbol `lot_size`, `min_qty`, `min_notional` from the instruments table override the profile defaults.
- [ ] Examples E11 to E16 are unit tests.
- [ ] Every order quantity is a whole number of lots or exactly the position it closes, and no reduction exceeds the position.
- [ ] Property test: after a chain of fills whose quantities are decimals of at most 8 places (lots 100 to 1e-8, long and short), the position is the nearest f64 to the exact decimal position, or flat.

## 7. Tasks

`ACC-01` to `ACC-05` and `ACC-10` on the [task board](23_TASK_BOARD.md). (`ACC-06` to `ACC-09` were removed with the scope change; see the board's list of removed tasks.)
