# Golden scenario `backtest_shorts`

Spec 10, section 9: a custom profile with shorts allowed. One symbol `X`, 8 daily bars,
made-up prices. It shows a long to short flip, average-cost PnL on a short that is added to
three times, and the leverage cap (the gross scale of the weight pipeline and `NO_CASH` at the
buying-power limit). Every expected number was derived by hand from Spec 08, 09 and 10, not
copied from engine output. The file layout is the one of `backtest_basic/README.md`.

## Rules used

Profile: `allow_short` true, `max_leverage` 1.5, `lot_size` 0.01, `min_notional` 5,
`taker_fee_bps` 10. `RiskConfig`: `max_gross_leverage` 1.5, so the account leverage is
`min(1.5, 1.5) = 1.5` (Spec 10, 4.1) and the position mode is `LONG_SHORT`. Config:
`initial_cash` 10,000, `NEXT_OPEN`, `slippage_bps` 5, no volume cap, tolerance 0.0025, buffer
0.002.

The formulas are those of `backtest_basic/README.md`, with:

```
max_open_qty = (equity * 1.5 * 0.998 - gross) / (price * 1.001)               (Spec 08, 3.4)
gross scale: weights with sum(|w|) > 1.5 are multiplied by 1.5 / sum(|w|)     (Spec 09, 3.2)
average price when adding: (q0 * a0 + dq * p) / (q0 + dq)                      (Spec 08, 3.5)
realized on a reduction: -dq * (p - a0)
a trade that crosses zero is split into its reduction and its increase         (Spec 08, 4.2)
```

In this panel every open equals the close before it, so with the sell slippage each short sale
fills below its decision close, and the affordability check of the fill model does not apply to
it (Spec 10, section 11: only when the fill price is above the decision price). After a gap up a
short sale could fill above the decision close, and the check would apply.

## Bar by bar (2026-02-01 to 2026-02-08)

### Day 1: decide long

Equity 10,000. Weight 1.0: 10,000 / 100 = 100.00. Room 10,000 * 1.497 = 14,970, / (100 * 1.001) =
149.55 >= 100. Order `O000001` X +100.

### Day 2: the long fill, negative cash

Buy at 100 * 1.0005 = 100.05. Affordability: 14,970 / (100.05 * 1.001) = 149.47 >= 100. Value
10,005, fee 10.005, cash 10,000 - 10,005 - 10.005 = **-15.005** (allowed with leverage above 1,
Spec 08, 3.1). `F000001`. X is 100 at 100.05.

Mark: close 104, positions value **10,400**, equity **10,384.995**, gross and net
10,400 / 10,384.995 = **1.0014448731**.

Decision: 10,384.995 / 104 = 99.8557 -> 99.85, delta -0.15, value 15.60 < 25.96:
`BELOW_TOLERANCE` (wanted -0.15).

### Day 3: decide the flip

Mark: close 106, positions value **10,600**, equity **10,584.995**, gross **1.0014175727**.

Decision: weight -1.0: -10,584.995 / 106 = -99.8584 -> -99.85. Delta -99.85 - 100 = -199.85
crosses zero: a reduction of -100 and an increase of -99.85.

- Copy after the reduction at 106: value 10,600, fee 10.6, cash -15.005 + 10,600 - 10.6 =
  10,574.395, flat.
- Increase: room 10,574.395 * 1.497 = 15,829.8693, / (106 * 1.001) = 149.19 >= 99.85.

Orders: `O000002` X -100, `O000003` X -99.85.

### Day 4: the flip fills as two trades

Sell price 106 * 0.9995 = 105.947 for both.

- Reduction: value 10,594.7, fee 10.5947, realized 100 * (105.947 - 100.05) = 589.70, pnl
  589.70 - 10.5947 = **579.1053**, cash -15.005 + 10,594.7 - 10.5947 = 10,569.1003. `F000002`.
- Short sale: value 99.85 * 105.947 = 10,578.80795, fee 10.57880795, pnl null (it opens), cash
  **21,137.32944205**. `F000003`. X is -99.85 at 105.947.

Mark: close 103, positions value -99.85 * 103 = **-10,284.55**, equity
21,137.32944205 - 10,284.55 = **10,852.77944205** (new peak), gross **0.9476420354**, net
**-0.9476420354**.

Decision: weight -1.0: -10,852.77944205 / 103 = -105.3668 -> -105.36, delta -5.51, value 567.53.
Room 10,852.77944205 * 1.497 - 10,284.55 = 5,962.0608, / (103 * 1.001) = 57.83 >= 5.51.
Order `O000004` X -5.51.

### Day 5: add to the short (first average)

Sell at 103 * 0.9995 = 102.9485: value 567.246235, fee 0.567246235, cash **21,704.008430815**.
`F000004`. Average: (10,578.80795 + 567.246235) / 105.36 = 11,146.054185 / 105.36 = 105.790188….

Mark: close 101, positions value -105.36 * 101 = **-10,641.36**, equity **11,062.648430815**
(new peak), gross **0.9619179409**.

Decision: weight -2.0. The pipeline scales gross 2.0 to 1.5: -1.5 (`GROSS_SCALE`). Target
-1.5 * 11,062.648430815 / 101 = -164.2968 -> -164.29, delta -58.93, value 5,951.93. Room
11,062.648430815 * 1.497 - 10,641.36 = 5,919.4247, / (101 * 1.001) = 58.5496 -> 58.54 < 58.93:
`NO_CASH` (wanted -58.93, allowed -58.54). Order `O000005` X -58.54.

### Day 6: add again (second average)

Sell at 101 * 0.9995 = 100.9495: value 5,909.58373, fee 5.90958373, cash **27,607.682577085**.
`F000005`. Average: (11,146.054185 + 5,909.58373) / 163.9 = 17,055.637915 / 163.9 = 104.061244….

Mark: close 98, positions value -163.9 * 98 = **-16,062.2**, equity **11,545.482577085** (new
peak), gross **1.3912107955**.

Decision: -2.0 scaled to -1.5 (`GROSS_SCALE`). Target -1.5 * 11,545.482577085 / 98 = -176.7166
-> -176.71, delta -12.81, value 1,255.38. Room 11,545.482577085 * 1.497 - 16,062.2 = 1,221.3874,
/ (98 * 1.001) = 12.4507 -> 12.45 < 12.81: `NO_CASH` (wanted -12.81, allowed -12.45).
Order `O000006` X -12.45.

### Day 7: add a third time (third average), then decide flat

Sell at 98 * 0.9995 = 97.951: value 1,219.48995, fee 1.21948995, cash **28,825.953037135**.
`F000006`. Short proceeds in total 17,055.637915 + 1,219.48995 = 18,275.127865 for 176.35 units,
average 103.629872….

Mark: close 99, positions value -176.35 * 99 = **-17,458.65**, equity **11,367.303037135**,
peak 11,545.482577085, drawdown **-0.0154328361**, gross **1.5358656264** (the price rose after
the fill; the cap applies when an order is sized).

Decision: weight 0: full exit, delta +176.35 (a reduction, exempt from the tolerance and the
floors). Order `O000007` X +176.35.

### Day 8: cover the short, average-cost PnL

Buy at 99 * 1.0005 = 99.0495: value 176.35 * 99.0495 = 17,467.379325, fee 17.467379325.
Realized `-dq * (p - a0)` = -176.35 * (99.0495 - a0) = 176.35 * a0 - 17,467.379325 =
18,275.127865 - 17,467.379325 = 807.74854, pnl 807.74854 - 17.467379325 = **790.281160675**.
Cash 28,825.953037135 - 17,467.379325 - 17.467379325 = **11,341.10633281**. `F000007`.

Mark: flat, equity **11,341.10633281**, drawdown 11,341.10633281 / 11,545.482577085 - 1 =
**-0.0177018364**. Last bar: no decision.

## Check: the accounting identity

Realized 589.70 + 807.74854 = 1,397.44854. Fees 10.005 + 10.5947 + 10.57880795 + 0.567246235 +
5.90958373 + 1.21948995 + 17.467379325 = 56.34220719. Unrealized 0 (flat).
`1,397.44854 - 56.34220719 = 1,341.10633281 = 11,341.10633281 - 10,000.`

## Counts

- Rejections: `BELOW_TOLERANCE` 1 (day 2), `NO_CASH` 2 (days 5 and 6).
- Rules: 7 decisions, one symbol: `NONE` 5 (days 1 to 4 and 7), `GROSS_SCALE` 2 (days 5 and 6).

**Unit of the `rule` rows.** `rule_counts` counts positions-frame rows (one per symbol with a
bar, on each decision), `NONE` included, by the decision recorded on issue #344. Spec 09,
section 3.4, still words it as "how many bar times each rule changed at least one weight"; a
later spec task corrects that wording. With one symbol there is one row per decision.
