# Golden scenario `backtest_basic`

The worked scenario of Spec 10, section 9: 3 symbols (`A`, `B`, `C`), 12 daily bars, made-up
prices. Every expected number below was derived by hand from the rules of Spec 08 and Spec 10,
not copied from engine output. `crates/vt-core/tests/golden.rs` (Rust, a fake alpha that reads
the `weight` column) and `tests/python/test_golden_parity.py` (Python alpha through
`services.backtest`) both compare the engine with these files.

It shows the five cases the spec asks for:

| Case | Where |
|---|---|
| A buy rounded down to the lot size | Day 1 decision: `A` wants 42.857142…, orders 42.85 |
| A buy reduced by the volume cap | Day 2 fill: `B` wants 60, the cap allows 40 |
| An order dropped below the minimum notional | Day 2 fill: `C` capped to 0.4, worth 4.002 < 5 |
| A sell-funded buy | Day 7: the sale of `A` pays for the buy of `B` on the same bar |
| A fee on each fill | Every row of `expected_trades.csv` |

## Files

| File | Content |
|---|---|
| `setup.csv` | `section,key,value`: the market profile, the `BacktestConfig` and the `RiskConfig` (none here: all defaults) |
| `panel.csv` | The bars, one row per `(symbol, datetime)`, and the `weight` the alpha returns for that row |
| `expected_equity.csv` | One row per bar time |
| `expected_trades.csv` | One row per fill; `pnl` empty means `null` (an opening or adding fill) |
| `expected_rejections.csv` | Every reduced or dropped quantity, in the order the engine records them |
| `expected_counts.csv` | `rejection_counts`, `rule_counts` (one per positions-frame row) and event counts |

Money and ratio columns are compared within `1e-6`; text, times, ids and counts exactly.

## Rules used

Profile: long only, `max_leverage` 1, `lot_size` 0.01 (so `min_qty` 0.01), `min_notional` 5,
`taker_fee_bps` 10. Config: `initial_cash` 10,000, `NEXT_OPEN`, `slippage_bps` 5,
`max_volume_pct` 0.1, `rebalance_tolerance_pct` 0.0025, `cash_buffer_pct` 0.002.

```
buy price      = open * 1.0005            sell price = open * 0.9995          (Spec 10, 4.3)
fee            = qty * price * 0.001                                           (Spec 07, 2.4)
cash          -= signed qty * price + fee                                      (Spec 08, 3.5)
realized       = -dq * (price - avg_price)      on a reducing fill             (Spec 08, 3.5)
pnl (trade)    = realized - fee                 on a reducing fill, else null  (Spec 10, 11)
equity         = cash + sum(qty * close)                                       (Spec 08, 3.2)
drawdown       = equity / peak - 1, peak starts at initial_cash                (Spec 10, 11)
gross_exposure = sum(|qty * close|) / equity,   net_exposure = sum(qty * close) / equity
target qty     = round_down(weight * equity / close, 0.01)                     (Spec 08, 4.2)
tolerance      = 0.0025 * equity: a non-zero change worth less is skipped (BELOW_TOLERANCE)
max_open_qty   = (equity * 1 * 0.998 - gross) / (price * 1.001)                (Spec 08, 3.4)
volume cap     = round_down(0.1 * volume - already filled on the bar, 0.01)    (Spec 10, 4.3)
```

Fill checks in order: volume cap, affordability (only when the fill price is above the decision
close and the order increases exposure), size floors (Spec 10, section 11). Quantities are lot
multiples, so their differences are exact decimals (59.95 - 40 = 19.95).

**A zero change is no rejection.** When the target quantity equals the held quantity, nothing is
recorded: here `C` on the decisions of days 2 to 11 and `A` on those of days 7 to 11 (target 0,
held 0). Spec 03, section 5 (`RejectCode`), says that a rejection tells "why a wanted trade was
reduced or dropped", and a zero change is no wanted trade. The pseudocode of Spec 08, section
4.2, read literally, would record `BELOW_TOLERANCE` for it, because a value of 0 is below the
tolerance. This set follows Spec 03, by the decision recorded on issue #344; a later spec task
corrects the pseudocode.

The default `RiskConfig` only applies the mandate: long only and gross 1.0. No weight here is
negative and no bar's weights sum above 1.0, so every positions-frame rule is `NONE`.

## Bar by bar

Dates are the bar times (UTC bar close) of 2026-01-01 to 2026-01-12.

### Day 1 (2026-01-01): no fills

Mark: cash 10,000, no positions, equity **10,000**, drawdown 0.

Decision (equity 10,000, tolerance 25):

| Symbol | Target | Delta | Value |
|---|---|---|---|
| A | 0.3 * 10,000 / 70 = 42.857142… -> **42.85** (lot rounding) | +42.85 | 2,999.50 |
| B | 0.3 * 10,000 / 50 = 60.00 | +60.00 | 3,000.00 |
| C | 0.03 * 10,000 / 10 = 30.00 | +30.00 | 300.00 |

Buying power on the working copy, in symbol order:

- A: room 10,000 * 0.998 - 0 = 9,980; 9,980 / (70 * 1.001) = 142.43 >= 42.85.
- Copy after A at 70: cash 10,000 - 2,999.5 - 2.9995 = 6,997.5005, equity 9,997.0005,
  gross 2,999.5. B: room 9,997.0005 * 0.998 - 2,999.5 = 6,977.5065; / (50 * 1.001) = 139.41 >= 60.
- C: room 3,974.5125; / (10 * 1.001) = 397.05 >= 30.

Orders: `O000001` A +42.85, `O000002` B +60, `O000003` C +30.

### Day 2: three fills planned, two filled

- **A** at 70 * 1.0005 = 70.035 (above the decision close 70, so affordability is checked):
  room 9,980, 9,980 / (70.035 * 1.001) = 142.35 >= 42.85. Fill 42.85, value
  42.85 * 70.035 = 3,000.99975, fee 3.00099975, cash 10,000 - 3,000.99975 - 3.00099975 =
  **6,995.99925025**. `F000001`.
- **B**: volume cap 0.1 * 400 = 40 < 60: `VOLUME_CAP` (wanted 60, allowed 40). Price 50.025.
  Affordability: equity at the last closes 6,995.99925025 + 42.85 * 70 = 9,995.49925025,
  room 9,995.49925025 * 0.998 - 2,999.5 = 6,976.0083, / (50.025 * 1.001) = 139.31 >= 40.
  Fill 40, value 2,001, fee 2.001, cash **4,992.99825025**. `F000002`.
- **C**: volume cap 0.1 * 4 = 0.4: `VOLUME_CAP` (wanted 30, allowed 0.4). Affordability passes
  (room 4,973.013, 496.55 units). Size floor: 0.4 * 10.005 = 4.002 < 5: `BELOW_MIN_NOTIONAL`
  (wanted 30, allowed 0). No fill.

Mark: positions A 42.85 * 70 = 2,999.50 and B 40 * 50 = 2,000.00, positions value **4,999.50**,
equity 4,992.99825025 + 4,999.5 = **9,992.49825025**, drawdown 9,992.49825025 / 10,000 - 1 =
**-0.000750174975**, gross and net 4,999.5 / 9,992.49825025 = **0.5003253315**.

Decision (tolerance 0.0025 * 9,992.49825025 = 24.98):

- A: 0.3 * 9,992.49825025 / 70 = 42.8249 -> 42.82, delta -0.03, value 2.10 < 24.98:
  `BELOW_TOLERANCE` (wanted -0.03).
- B: 0.3 * 9,992.49825025 / 50 = 59.9550 -> 59.95, delta 59.95 - 40 = +19.95, value 997.50.
  Room 9,992.49825025 * 0.998 - 4,999.5 = 4,973.0133, / (50 * 1.001) = 99.36 >= 19.95.
  The unfilled part of day 1 is not carried; this order comes from the real account.
- C: target 0, held 0: a zero change, so no rejection (see "Rules used").

Order: `O000004` B +19.95.

### Day 3: B buys the rest

B at 50.025: room 4,973.01325375, / (50.025 * 1.001) = 99.31 >= 19.95. Fill 19.95, value
19.95 * 50.025 = 997.99875, fee 0.99799875, cash 4,992.99825025 - 997.99875 - 0.99799875 =
**3,994.0015015**. `F000003`. B now 59.95 at 50.025.

Mark: 42.85 * 70 + 59.95 * 50 = 2,999.5 + 2,997.5 = **5,997**, equity **9,991.0015015**,
drawdown **-0.00089984985**, gross and net 5,997 / 9,991.0015015 = **0.600240126**.

Decision (tolerance 24.98): A 0.3 * 9,991.0015015 / 70 = 42.8186 -> 42.81, delta -0.04, value
2.80: `BELOW_TOLERANCE`. B 0.3 * 9,991.0015015 / 50 = 59.946 -> 59.94, delta -0.01, value 0.50:
`BELOW_TOLERANCE`.

### Days 4 and 5: nothing changes

Same prices, same account: the same equity row as day 3 and the same two `BELOW_TOLERANCE`
rejections (A -0.04, B -0.01) on each decision.

### Day 6: A rises, the alpha moves A into B

Mark: A closes at 72. 42.85 * 72 + 59.95 * 50 = 3,085.2 + 2,997.5 = **6,082.7**, equity
3,994.0015015 + 6,082.7 = **10,076.7015015**, a new peak (drawdown 0), gross and net
6,082.7 / 10,076.7015015 = **0.6036399906**.

Decision (tolerance 25.19):

- A: weight 0, held 42.85: full exit, delta -42.85 (a reduction).
- B: 0.95 * 10,076.7015015 / 50 = 191.4573 -> 191.45, delta +131.50, value 6,575.00. The cash,
  3,994.00, is not enough; the reconciler first simulates the sale of A.
- Copy after selling A at 72: value 3,085.2, fee 3.0852, cash 3,994.0015015 + 3,085.2 - 3.0852 =
  7,076.1163015, equity 10,073.6163015, gross 2,997.5. Room 10,073.6163015 * 0.998 - 2,997.5 =
  7,055.9691, / (50 * 1.001) = 140.98 >= 131.5.

Orders: `O000005` A -42.85 (reductions first), `O000006` B +131.5.

### Day 7: the sell-funded buy

- **A** sells at 72 * 0.9995 = 71.964 (a reduction: no affordability, no floors). Value
  42.85 * 71.964 = 3,083.6574, fee 3.0836574, realized 42.85 * (71.964 - 70.035) = 82.65765,
  pnl 82.65765 - 3.0836574 = **79.5739926**. Cash 3,994.0015015 + 3,083.6574 - 3.0836574 =
  **7,074.5752441**. `F000004`.
- **B** buys at 50.025. Affordability: equity 7,074.5752441 + 59.95 * 50 = 10,072.0752441, room
  10,072.0752441 * 0.998 - 2,997.5 = 7,054.4311, / (50.025 * 1.001) = 140.87 >= 131.5. Cost
  6,578.2875 + fee 6.5782875 = 6,584.87: more than the 3,994.00 held before the sale, less than
  the 7,074.58 after it. Cash **489.7094566**. `F000005`. B now 191.45 at 50.025.

Mark: B closes at 51. 191.45 * 51 = **9,763.95**, equity **10,253.6594566** (new peak), gross
and net 9,763.95 / 10,253.6594566 = **0.9522405187**.

Decision (tolerance 25.63): B 0.95 * 10,253.6594566 / 51 = 190.9995 -> 190.99, delta -0.46, value
23.46 < 25.63: `BELOW_TOLERANCE`.

### Day 8: nothing changes

Same close for B (51): the same equity row and the same `BELOW_TOLERANCE` (B -0.46).

### Day 9: B rises, the alpha halves B

Mark: B closes at 52. 191.45 * 52 = **9,955.4**, equity **10,445.1094566** (new peak), gross and
net **0.9531159095**.

Decision: B 0.5 * 10,445.1094566 / 52 = 100.4337 -> 100.43, delta -91.02: a reduction.
Order `O000007` B -91.02.

### Day 10: a partial sale with realized PnL

B sells at 52 * 0.9995 = 51.974. Value 91.02 * 51.974 = 4,730.67348, fee 4.73067348, realized
91.02 * (51.974 - 50.025) = 177.39798, pnl 177.39798 - 4.73067348 = **172.66730652**. Cash
489.7094566 + 4,730.67348 - 4.73067348 = **5,215.65226312**. `F000006`. B now 100.43.

Mark: 100.43 * 52 = **5,222.36**, equity **10,438.01226312**, peak 10,445.1094566, drawdown
10,438.01226312 / 10,445.1094566 - 1 = **-0.0006794753**, gross and net **0.5003213129**.

Decision (tolerance 26.10): B 0.5 * 10,438.01226312 / 52 = 100.3655 -> 100.36, delta -0.07, value
3.64: `BELOW_TOLERANCE`.

### Day 11: nothing changes

Same row as day 10 and the same `BELOW_TOLERANCE` (B -0.07).

### Day 12: last bar

No fills (nothing pending). B closes at 53: 100.43 * 53 = **5,322.79**, equity
**10,538.44226312** (new peak), gross and net **0.5050831866**. The last bar decides nothing.

## Check: the accounting identity

Fees: 3.00099975 + 2.001 + 0.99799875 + 3.0836574 + 6.5782875 + 4.73067348 = 20.39261688.
Realized: 82.65765 + 177.39798 = 260.05563. Unrealized: 100.43 * (53 - 50.025) = 298.77925.
`260.05563 + 298.77925 - 20.39261688 = 538.44226312 = 10,538.44226312 - 10,000.`

## Counts

- Rejections: `VOLUME_CAP` 2 (B and C on day 2), `BELOW_MIN_NOTIONAL` 1 (C on day 2),
  `BELOW_TOLERANCE` 11 (A on days 2 to 5, B on days 3, 4, 5, 7, 8, 10, 11).
- Rules: 11 decisions (days 1 to 11) times 3 symbols = 33 positions-frame rows, all `NONE`.

**Unit of the `rule` rows.** `rule_counts` counts positions-frame rows (one per symbol with a
bar, on each decision), `NONE` included, by the decision recorded on issue #344. Spec 09,
section 3.4, still words it as "how many bar times each rule changed at least one weight"; a
later spec task corrects that wording.
