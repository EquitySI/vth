# Golden scenario `backtest_stops`

Spec 10, section 9: a gap through a stop and the re-entry rule. One symbol `S`, 12 daily bars,
made-up prices, long only. It also shows an intrabar stop that fills at the stop level (no gap)
and the affordability reduction of the fill model. Every expected number was derived by hand
from Spec 08, 09 and 10, not copied from engine output. The file layout is the one of
`backtest_basic/README.md`.

## Rules used

Profile: long only, `max_leverage` 1, `lot_size` 0.01, `min_notional` 5, `taker_fee_bps` 10.
Config: `initial_cash` 10,000, `NEXT_OPEN`, `slippage_bps` 5, no volume cap, tolerance 0.0025,
buffer 0.002. `RiskConfig`: `stop_loss_pct` 0.05, `stop_cooldown_bars` 0, `stop_execution`
`INTRABAR`.

The formulas are those of `backtest_basic/README.md`, with (Spec 09, section 4):

```
entry       = average entry price of the position, set by the fill that opened it
stop level  = entry * (1 - 0.05)
open <= level            -> exit at the open (gap through the stop)
else low <= level        -> exit at the level
exit price  = (open or level) * 0.9995, plus the fee; the whole position closes, reason STOP_LOSS
```

Stops run after the open fills of a bar (Spec 10, 4.2 step 2), so a position opened at this
bar's open is checked on the same bar. A stop exit takes the next order id.

Re-entry (Spec 09, 4.5): after the stop the symbol is blocked; its weight is forced to 0
(`STOPPED`). The block lifts on the first decision where at least `stop_cooldown_bars` bars have
passed since the stop and the raw weight was 0 (or of the other sign) on some bar after the stop.

**A zero change is no rejection.** When the target quantity equals the held quantity, nothing is
recorded: here the decisions of days 4 to 7, 10 and 11 (target 0, held 0). Spec 03, section 5
(`RejectCode`), says that a rejection tells "why a wanted trade was reduced or dropped", and a
zero change is no wanted trade. The pseudocode of Spec 08, section 4.2, read literally, would
record `BELOW_TOLERANCE` for it, because a value of 0 is below the tolerance. This set follows
Spec 03, by the decision recorded on issue #344; a later spec task corrects the pseudocode.

With weight 1.0 the target is `equity / close` while the account holds `(equity - cash) / close`,
so the wanted change is worth about the cash, about 20 here, which stays below the tolerance of
about 25: no rebalancing while a position is held.

## Bar by bar (2026-03-01 to 2026-03-12)

### Day 1: decide

Equity 10,000. Target 10,000 / 100 = 100.00. Room 10,000 * 0.998 = 9,980, / (100 * 1.001) =
99.7003 -> 99.70 < 100: `NO_CASH` (wanted 100, allowed 99.7). Order `O000001` S +99.70.

### Day 2: the entry

Buy at 100 * 1.0005 = 100.05, above the decision close 100, so affordability is checked again:
9,980 / (100.05 * 1.001) = 99.6505 -> 99.65 < 99.70: `NO_CASH` (wanted 99.7, allowed 99.65).
Value 99.65 * 100.05 = 9,969.9825, fee 9.9699825, cash 10,000 - 9,969.9825 - 9.9699825 =
**20.0475175**. `F000001`. Entry 100.05, stop level 100.05 * 0.95 = **95.0475**.

Stop check on this bar: open 100 and low 99.5 are above 95.0475: no exit.

Mark: close 100.5, positions value 99.65 * 100.5 = **10,014.825**, equity **10,034.8725175**
(new peak), gross and net **0.998002215**.

Decision: 10,034.8725175 / 100.5 = 99.8495 -> 99.84, delta +0.19, value 19.095 < 25.09:
`BELOW_TOLERANCE`.

### Day 3: a drop that does not reach the stop

Stop check: open 100, low 96 > 95.0475: no exit.

Mark: close 97, positions value **9,666.05**, equity **9,686.0975175**, drawdown
9,686.0975175 / 10,034.8725175 - 1 = **-0.034756296**, gross **0.9979302792**.

Decision: 9,686.0975175 / 97 = 99.8567 -> 99.85, delta +0.20, value 19.40 < 24.22:
`BELOW_TOLERANCE`.

### Day 4: gap through the stop

Stop check: open 92 <= 95.0475: the bar gapped through the stop, so the exit is at the open 92,
not at 95.0475. Sell price 92 * 0.9995 = 91.954, value 99.65 * 91.954 = 9,163.2161, fee
9.1632161, realized 99.65 * (91.954 - 100.05) = -806.7664, pnl -806.7664 - 9.1632161 =
**-815.9296161**, reason `STOP_LOSS`, order `O000002`, fill `F000002`. Cash
20.0475175 + 9,163.2161 - 9.1632161 = **9,174.1004014**. S is blocked.

Mark: flat, equity **9,174.1004014**, drawdown 9,174.1004014 / 10,034.8725175 - 1 =
**-0.0857780818**.

Decision: raw 1.0, blocked: weight 0 (`STOPPED`). Flat and target 0: no order.

### Days 5 and 6: still blocked

The alpha still asks for 1.0 (the same side as the stopped position), so the block stays:
`STOPPED`, no order. Equity unchanged.

### Day 7: the alpha lets go

Raw weight 0 on a bar after the stop, and 0 cooldown bars are needed: the block lifts. Target 0,
flat: no order, rule `NONE`. Equity unchanged.

### Day 8: re-entry decided

Raw 1.0, not blocked. Target 9,174.1004014 / 96 = 95.5635 -> 95.56. Room
9,174.1004014 * 0.998 = 9,155.7522, / (96 * 1.001) = 95.2771 -> 95.27 < 95.56: `NO_CASH`
(wanted 95.56, allowed 95.27). Order `O000003` S +95.27.

### Day 9: the second entry

Buy at 96 * 1.0005 = 96.048: 9,155.7522006 / (96.048 * 1.001) = 95.2295 -> 95.22 < 95.27:
`NO_CASH` (wanted 95.27, allowed 95.22). Value 95.22 * 96.048 = 9,145.69056, fee 9.14569056,
cash **19.26415084**. `F000003`. Entry 96.048, stop level 96.048 * 0.95 = **91.2456**.

Stop check: open 96, low 95.5 > 91.2456: no exit.

Mark: close 97, positions value **9,236.34**, equity **9,255.60415084**, drawdown
**-0.0776560305**, gross **0.9979186501**.

Decision: 9,255.60415084 / 97 = 95.4186 -> 95.41, delta +0.19, value 18.43 < 23.14:
`BELOW_TOLERANCE`.

### Day 10: a stop inside the bar

Stop check: open 97 > 91.2456, low 90 <= 91.2456: exit at the level. Sell price
91.2456 * 0.9995 = 91.1999772, value 95.22 * 91.1999772 = 8,684.061828984, fee 8.684061828984,
realized 95.22 * (91.1999772 - 96.048) = -461.628731016, pnl **-470.312792845**, reason
`STOP_LOSS`, order `O000004`, fill `F000004`. Cash
19.26415084 + 8,684.061828984 - 8.684061828984 = **8,694.641917995**. S is blocked again.

Mark: flat, equity **8,694.641917995**, drawdown 8,694.641917995 / 10,034.8725175 - 1 =
**-0.133557312**.

Decision: raw 1.0, blocked: `STOPPED`.

### Days 11 and 12

Day 11: still blocked (`STOPPED`), equity unchanged. Day 12 is the last bar: no decision.

## Check: the accounting identity

Realized -806.7664 - 461.628731016 = -1,268.395131016. Fees 9.9699825 + 9.1632161 +
9.14569056 + 8.684061828984 = 36.962950988984. Flat at the end.
`-1,268.395131016 - 36.962950988984 = -1,305.358082005 = 8,694.641917995 - 10,000.`

## Counts

- Rejections: `NO_CASH` 4 (days 1, 2, 8, 9), `BELOW_TOLERANCE` 3 (days 2, 3, 9).
- Rules: 11 decisions: `STOPPED` 5 (days 4, 5, 6, 10, 11), `NONE` 6.
- Events: 2 `STOP` events (days 4 and 10).

**Unit of the `rule` rows.** `rule_counts` counts positions-frame rows (one per symbol with a
bar, on each decision), `NONE` included, by the decision recorded on issue #344. Spec 09,
section 3.4, still words it as "how many bar times each rule changed at least one weight"; a
later spec task corrects that wording. With one symbol there is one row per decision.
