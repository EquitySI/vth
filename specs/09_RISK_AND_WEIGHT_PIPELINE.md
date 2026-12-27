# Spec 09: Risk Controls and the Weight Pipeline

| | |
|---|---|
| **Status** | Ready |
| **Milestone** | Weight pipeline (mode, caps, gross) in M1. Stops, breakers and comparison in M2. |
| **Owner lane** | RSK |
| **Code** | Rust only: `crates/vt-core/src/risk/{config,state,stops,breakers,weights}.rs` |
| **Depends on** | [03 Contracts](03_DATA_MODEL_AND_CONTRACTS.md), [07 Profiles](07_MARKET_PROFILES.md) |
| **Used by** | [10 Backtest](10_BACKTEST_ENGINE.md), [15 Paper trading](15_PAPER_TRADING.md) |

---

## 1. Overview

> **Language.** The pipeline, stops, breakers, `RiskState` and `RiskConfig` are Rust
> ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md)). Python code blocks below state the contract.
> Examples W1 to W9 are Rust unit tests and shared golden files.
Risk has three parts. All three are used unchanged by the backtest and by the paper trading engine.

| Part | Question it answers | When it runs |
|---|---|---|
| **Weight pipeline** | Given what the alpha wants, what is the portfolio allowed to hold? | Every bar, after the alpha, before the reconciler |
| **Stops** | Should a single position be closed because of its own price move? | Inside each bar |
| **Circuit breakers** | Should the whole portfolio stop trading? | At each bar close |

One configuration object, `RiskConfig`, controls all of them.

## 2. `RiskConfig`

Frozen dataclass in `risk/config.py`. Every protective feature is **off by default**. A default
`RiskConfig()` only applies the mandate (position mode and gross limit), so a "raw" backtest shows
the alpha as it is.

```python
@dataclass(frozen=True)
class RiskConfig:
    # 1. Mandate (always applied)
    position_mode: PositionMode | None = None     # None: LONG_ONLY if the profile forbids shorts, else LONG_SHORT
    max_gross_leverage: float = 1.0               # sum of abs(weights) allowed

    # 2. Concentration (off when None)
    max_asset_weight: float | None = None         # per-symbol cap on abs(weight)
    max_sector_weight: float | None = None        # per-sector cap on sum of abs(weights); needs instruments.sector

    # 3. Position stops (off when None)
    stop_loss_pct: float | None = None            # 0.05 = exit 5% against the entry price
    take_profit_pct: float | None = None          # 0.15 = exit 15% in favour
    trailing_stop_pct: float | None = None        # 0.04 = exit 4% back from the best price since entry
    atr_stop_mult: float | None = None            # 2.5 = exit 2.5 x ATR back from the best price
    atr_stop_period: int = 14
    max_holding_bars: int | None = None           # time stop
    stop_cooldown_bars: int = 0                   # extra bars to stay out after a stop
    stop_execution: StopExecution = StopExecution.INTRABAR   # INTRABAR or NEXT_BAR, see 4.3

    # 4. Portfolio breakers (off when None)
    max_portfolio_dd_pct: float | None = None     # 0.15 = flatten and halt at 15% drawdown from the peak
    daily_loss_limit_pct: float | None = None     # 0.03 = flatten and pause for the day at 3% daily loss
```

### 2.1 Validation

| Rule | Error |
|---|---|
| All percentages in `(0, 1]` when set; `max_gross_leverage > 0`; integers `>= 0` | `ConfigError` naming the field |
| `position_mode` other than `LONG_ONLY` on a profile with `allow_short: false` | `ConfigError("profile binance_spot does not allow short positions")` |
| `max_gross_leverage > profile.max_leverage` | `ConfigError` stating the ceiling of the profile |
| `max_sector_weight` set but no `sector` column in the instruments table | `ConfigError` |

### 2.2 Loading

`RiskConfig.from_dict()` and a YAML file via `--risk risk.yaml`. Single fields can be overridden on
the command line, for example `--position-mode long_short_balanced --max-gross-leverage 2`.

```yaml
# risk.yaml
position_mode: long_only
max_gross_leverage: 1.0
max_asset_weight: 0.10
stop_loss_pct: 0.06
trailing_stop_pct: 0.04
max_portfolio_dd_pct: 0.12
```

## 3. The weight pipeline (`crates/vt-core/src/risk/weights.rs`)

### 3.1 Signature

```python
def apply_weight_pipeline(
    raw: Mapping[str, float],          # alpha output for one bar time
    config: RiskConfig,
    profile: MarketProfile,
    state: RiskState,                  # stopped symbols, halt flags (owned by the risk module)
    sectors: Mapping[str, str] | None,
) -> tuple[dict[str, float], dict[str, RuleCode]]:
    """Return allowed target weights and, per symbol, the last rule that changed it."""
```

Pure function. Same input, same output.

### 3.2 Steps, in this fixed order

| # | Step | Rule | `RuleCode` |
|---|---|---|---|
| 0 | Sanitize | `null`/`NaN` become `0.0`. Infinite values raise `AlphaOutputError`. | - |
| 1 | Stopped symbols | A symbol blocked after a stop gets `0.0` (section 4.5). | `STOPPED` |
| 2 | Halt | If a breaker is active, state `HALTED` or `PAUSED` (section 5), every weight is `0.0`. | `HALTED` |
| 3 | Position mode | `LONG_ONLY`: negative weights become `0`. `SHORT_ONLY`: positive weights become `0`. `LONG_SHORT` and `LONG_SHORT_BALANCED`: unchanged here. | `MODE_CLIP` |
| 4 | Asset cap | `w = sign(w) * min(abs(w), max_asset_weight)` | `ASSET_CAP` |
| 5 | Sector cap | For each sector whose sum of `abs(w)` exceeds the cap, multiply that sector's weights by `cap / sum`. | `SECTOR_CAP` |
| 6 | Balance | Only for `LONG_SHORT_BALANCED`. Let `P` = sum of positive weights, `N` = sum of absolute negative weights. If either is zero, all weights become `0`. Otherwise the larger side is multiplied by `min(P, N) / max(P, N)`. Net exposure is then exactly zero. | `BALANCE` |
| 7 | Gross limit | `G` = sum of `abs(w)`. If `G > max_gross_leverage`, multiply every weight by `max_gross_leverage / G`. | `GROSS_SCALE` |

The pipeline **never scales weights up**. An alpha that asks for 30% total exposure gets at most
30%.

### 3.3 What this means for alpha authors

| Alpha returns | With default `RiskConfig` the portfolio holds |
|---|---|
| `1.0` for 5 symbols, `0` for the rest | 20% in each of the 5 (gross scaled from 5.0 to 1.0) |
| `0.02` for 5 symbols | 2% in each, 90% cash (never scaled up) |
| `+1` top decile, `-1` bottom decile, on a long-only profile | Long side only, equal weight |
| `+1` / `-1` on one symbol with `max_gross_leverage: 1.0` | 100% notional long or short |
| Same with `max_gross_leverage: 3.0` | Still 100%: the alpha asked for 1.0. To use leverage the alpha returns `3.0` or the user wraps it. |

### 3.4 Diagnostics

The engine counts, per run, how many bar times each rule changed at least one weight, and reports
it (`diagnostics.rule_counts`). A run where `GROSS_SCALE` fired on every bar is normal for a
selection-style alpha. A run where `MODE_CLIP` fired is a hint that the alpha and the profile do
not fit.

## 4. Stops (`crates/vt-core/src/risk/stops.rs`)

### 4.1 Reference prices

Per open position the risk state keeps:

| Value | Definition |
|---|---|
| `entry_price` | Average entry price of the current position (`SimAccount.avg_price`) |
| `best_price` | Highest raw high since entry for a long, lowest raw low since entry for a short. Starts at the entry fill price. Updated at each bar close. |
| `bars_held` | Bars since the position was opened |
| `atr` | `ATR(atr_stop_period)` of the symbol at the previous bar close, computed by the engine on raw prices |

They reset when the position goes flat or changes sign.

### 4.2 Stop levels for a long position (short positions mirror every inequality)

```
fixed_stop    = entry_price * (1 - stop_loss_pct)
trailing_stop = best_price  * (1 - trailing_stop_pct)
atr_stop      = best_price  - atr_stop_mult * atr
stop_level    = max of the levels that are enabled
target_level  = entry_price * (1 + take_profit_pct)
```

Levels used during bar *t* are computed from information available at the close of bar *t-1*
(plus the entry fill of bar *t* if the position was opened at this bar's open).

### 4.3 Trigger and fill inside bar *t*

| Condition (long) | Exit price before slippage | Reason |
|---|---|---|
| `open <= stop_level` | `open` (gap through the stop) | `STOP_LOSS` or `TRAILING_STOP` (whichever level was highest) |
| else `low <= stop_level` | `stop_level` | same |
| `open >= target_level` | `open` | `TAKE_PROFIT` |
| else `high >= target_level` | `target_level` | `TAKE_PROFIT` |

- If a bar touches both the stop and the target, **the stop wins**. Bar data cannot tell which came
  first, so the worse outcome is assumed.
- Exit fills pay slippage and fee like any market order.
- The whole position is closed.
- `max_holding_bars`: when `bars_held >= max_holding_bars` at a bar close, the symbol's target is
  forced to zero for the next reconciliation (`TIME_STOP`). It exits at the next fill like a normal
  order.

**Two execution models (`stop_execution`).**

| Value | Assumption | Fill |
|---|---|---|
| `INTRABAR` (default) | A resting stop order sits at the broker and triggers during the bar. | The table above. |
| `NEXT_BAR` | The system only sees closed bars. The stop is detected after the bar closes. | The position is closed at the next fill (next open or next close), at that price. |

`NEXT_BAR` is what the paper trading engine in [Spec 15](15_PAPER_TRADING.md) does in version 1.
A strategy meant for paper trading should be backtested with `NEXT_BAR`, which gives worse and more
realistic stop fills. The backtest summary states which model was used.

### 4.4 Interaction with market rules

The simulated account can always sell what it holds ([Spec 08](08_SIMULATED_ACCOUNT_AND_RECONCILER.md)),
and no price limits are modelled, so a triggered stop always exits at the price its execution model
gives. A stop exit below the minimum notional is allowed (exits are exempt).

### 4.5 Re-entry rule

After a stop closes a position in symbol `S` with sign `d` (`+1` long, `-1` short), `S` is
**blocked**: pipeline step 1 forces its weight to zero. The block is lifted on the first bar where
both are true:

1. at least `stop_cooldown_bars` bars have passed since the stop, and
2. the alpha's raw weight for `S` was zero (or null) or had the opposite sign on some bar after the
   stop.

In words: the alpha must "let go" of the idea before it may enter again. Without this rule a stop
would be undone on the next bar, because the alpha still asks for the same position.

## 5. Circuit breakers (`crates/vt-core/src/risk/breakers.rs`)

Evaluated at each bar close, after marking to market.

| Breaker | Trigger | Effect | Reset |
|---|---|---|---|
| `max_portfolio_dd_pct` | `(peak_equity - equity) / peak_equity >= limit` | State `HALTED`. All targets become zero; positions are closed at the next fill (`BREAKER_FLATTEN`). | Backtest: never; the run continues flat so the report shows the date. Live: only by an explicit operator command. |
| `daily_loss_limit_pct` | `(equity_at_previous_day_close - equity) / equity_at_previous_day_close >= limit` | State `PAUSED`. Same flattening. | Automatically at the first bar of the next trading day. |

Every trigger is recorded as an event with time, equity and the measured value.

## 6. `RiskState`

A small mutable object owned by the engine, passed to the risk functions. It is the only mutable
risk data.

```python
@dataclass
class RiskState:
    peak_equity: float
    day_open_equity: float
    halted: bool
    paused_until: date | None
    positions: dict[str, PositionRiskState]     # entry_price, best_price, bars_held, sign
    blocked: dict[str, BlockState]              # sign, bars_since_stop, released_seen
```

It has `to_dict()` / `from_dict()` so the paper trading engine can persist it across restarts.

## 7. Comparison: raw, risk-managed, benchmark

`compare()` in `engine/compare.py` runs three backtests on the same data, profile and
`BacktestConfig`:

| Variant | Alpha | `RiskConfig` |
|---|---|---|
| **Raw** | The user's alpha | Only `position_mode` and `max_gross_leverage` from the user's config; everything else off |
| **Managed** | The user's alpha | The user's full config |
| **Benchmark** | See below | Same as raw |

Benchmark choices (`--benchmark`):

| Value | Meaning |
|---|---|
| `equal_weight` (default for more than one symbol) | Weight `1.0` on every symbol every bar; the pipeline makes it equal-weight, the tolerance band limits rebalancing |
| `buy_hold:SYMBOL` (default for one symbol) | Weight `1.0` on one symbol of the panel |
| `none` | Skip |

The benchmark goes through the same engine, so it pays the same fees and obeys the same quantity rules.

`ComparisonResult` holds the three `BacktestResult` objects and a method `table()` that prints the
metrics side by side. Numbers in any example table in the docs are illustrative; risk controls do
not improve returns as a rule, and the docs must not suggest that they do.

## 8. Order-level checks for paper trading

Separate from the above and used only by the paper trading engine ([Spec 15](15_PAPER_TRADING.md),
section 7): maximum value per order, maximum orders per bar, stop switch, duplicate-order guard.
They are not part of `RiskConfig` because they make no sense in a backtest.

## 9. Worked examples (these become unit tests)

**W1. Selection alpha.** Raw `{A:1, B:1, C:1, D:0}`, defaults -> `{A:0.333, B:0.333, C:0.333, D:0}`, rule `GROSS_SCALE`.

**W2. Asset cap then gross.** Raw `{A:0.6, B:0.3, C:0.3}`, `max_asset_weight=0.4` -> after cap
`{0.4, 0.3, 0.3}`, gross 1.0, no scaling.

**W3. Long-only clip.** Raw `{A:0.5, B:-0.5}` on a long-only profile -> `{A:0.5, B:0}`.

**W4. Balanced.** Raw `{A:0.6, B:0.2, C:-0.4}` with `LONG_SHORT_BALANCED`, gross limit 2.0 ->
`P=0.8`, `N=0.4`; long side multiplied by 0.5 -> `{A:0.3, B:0.1, C:-0.4}`, net 0.

**W5. Balanced with an empty side.** Raw `{A:0.5, B:0.5}` -> all zero.

**W6. Gap through a stop.** Long from 100, `stop_loss_pct=0.05`. Next bar opens at 92 -> exit at 92,
not 95.

**W7. Stop and target in one bar.** Long from 100, stop 95, target 110, bar low 94, high 111 -> exit
at 95, reason `STOP_LOSS`.

**W8. Re-entry.** Long stopped out on bar 10. The alpha returns `1.0` on bars 11 to 14, `0` on bar 15
and `1.0` from bar 16. The symbol stays flat through bar 15's decision and is bought again on the
decision of bar 16.

**W9. Drawdown breaker.** Peak 100, equity 84.9, limit 0.15 -> halted; next bar flattens; equity is
constant afterwards except for costs of the flattening.

## 10. Acceptance checklist

- [ ] `RiskConfig()` with no arguments enables no stop, no cap and no breaker.
- [ ] Examples W1 to W9 are unit tests.
- [ ] Property test: for random raw weights the pipeline output satisfies every enabled limit, and no weight has a larger absolute value than its raw input.
- [ ] Property test: `LONG_SHORT_BALANCED` output has net exposure within `1e-12` of zero.
- [ ] The pipeline is pure: calling it twice with the same arguments gives equal results and does not change `RiskState`.
- [ ] Stop logic is symmetric: mirroring prices around the entry and flipping the sign gives the mirrored result.
- [ ] A stopped symbol is not re-entered while the alpha keeps asking for the same side.
- [ ] `compare()` raw variant ignores every protective field of the user's config.
- [ ] Each validation rule in section 2.1 has a test.

## 11. Tasks

`RSK-01` to `RSK-09` on the [task board](23_TASK_BOARD.md).

## 12. Risk in a book

> Built ([D-112](24_DECISIONS_AND_OPEN_QUESTIONS.md), issue #616): `crates/vt-core/src/risk/book.rs`
> holds `BookRisk`, the book check and the book breaker; `crates/vt-core/src/book/engine.rs` runs
> them at each decision. Sections 1 to 11 stay true for a run with one profile. A book is
> [Spec 10](10_BACKTEST_ENGINE.md) section 13; its profiles are [Spec 07](07_MARKET_PROFILES.md)
> section 10.

### 12.1 Two levels, the stricter wins

| Level | Config | Limits | Applied to |
|---|---|---|---|
| Leg | the leg's `risk`: a `RiskConfig` (section 2) | position mode, gross leverage, asset and sector caps, stops, the leg's drawdown and daily-loss breakers | the leg's own weights and positions, against the leg's own equity |
| Book | the book's `risk`: a `BookRisk` | `max_net_exposure`, `max_gross_leverage`, `max_drawdown_pct` | every leg together, against the book's equity |

A leg's weights are fractions of the **leg's** equity (its own cash and positions in its own
currency), never of the book. A leg limit and a book limit both apply; neither relaxes the other.

### 12.2 `BookRisk`

| Field | Type | Default | Rule | Meaning |
|---|---|---|---|---|
| `max_net_exposure` | float or None | None | `>= 0` | `abs(sum of the legs' signed exposure) / book equity` |
| `max_gross_leverage` | float or None | None | `> 0` | `sum of the legs' gross exposure / book equity` |
| `max_drawdown_pct` | float or None | None | `> 0` and `< 1` | Book drawdown from its peak that flattens every leg and halts the book |

Exposure of a position in base currency: `qty * close` for `spot` and `stock`,
`qty * close * contract_multiplier` for `future` (signed: short is negative). Version 1 books have one
currency, so no conversion happens.

### 12.3 Order at each decision of the book

1. **Each alpha leg** runs the pipeline of section 3 on its own raw weights with its own `RiskConfig`.
2. **Each hedge leg** computes its target from the targets of the leg it hedges
   ([Spec 10](10_BACKTEST_ENGINE.md) section 13.3).
3. **The book check.** With `G` the book gross leverage and `N` the book net exposure of those
   targets, `f = min(1, max_gross_leverage / G, max_net_exposure / N)` (a limit that is None is left
   out). When `f < 1`, every alpha leg's weights are multiplied by `f`, then the hedge legs are
   computed again from the scaled targets. One pass, never a loop; what lot rounding leaves over is
   reported, and the book never scales up. Rule code `BOOK_SCALE`.
4. Each leg reconciles its targets against its own account
   ([Spec 08](08_SIMULATED_ACCOUNT_AND_RECONCILER.md)).

Scaling every alpha leg by one factor keeps a hedge's ratio: the hedge follows its scaled base leg.

### 12.4 Breakers

| Breaker | Measured on | Effect |
|---|---|---|
| A leg's `max_portfolio_dd_pct`, `daily_loss_limit_pct` | the leg's equity at its own closes | as section 5, for that leg only. A hedge leg whose base leg is flat targets zero, so it closes too |
| `BookRisk.max_drawdown_pct` | the book equity on the book's rows ([Spec 10](10_BACKTEST_ENGINE.md) section 13.3) | every leg is flattened at its next fill and the book is `HALTED`; the run continues flat so the report shows the date |

Each trigger is an event of its leg or of the book, with time, equity and the measured value.

### 12.5 Tests

Worked cases in `crates/vt-core` unit tests (`book/engine.rs`, `risk/book.rs`): the stricter of a leg
and a book limit wins (`the_stricter_of_the_leg_and_the_book_limit_wins`); `BOOK_SCALE` keeps a 1.0
hedge ratio within one lot (`the_book_scale_keeps_the_hedge_ratio_within_one_lot`); a leg breaker on
the base leg closes the hedge (`a_leg_breaker_on_the_base_leg_closes_its_hedge`); a book drawdown
flattens both legs (`a_book_drawdown_flattens_both_legs`); a one-leg book with no `BookRisk` gives
the weights of section 3 (`a_book_of_one_spot_leg_equals_the_backtest_of_every_scenario` in
`tests/golden.rs`, which compares every table of the three golden scenarios).

Two readings the build took where this section is silent: the book check measures `G` and `N` on the
legs' targets at the decision (the weights times the leg's equity, and the hedge's lots times the
contract value), and what lot rounding leaves over is reported as the `gross_after` and `net_after`
of the `BOOK_SCALE` event; the book breaker's event is a `BREAKER` with `breaker:
book_max_drawdown_pct`.
