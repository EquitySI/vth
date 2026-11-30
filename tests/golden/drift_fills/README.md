# Drift fill metrics replay (DRIFT-04)

One recorded morning (2026-11-24) of `fake:main`: 9 real orders on 3 symbols over 3 decision bars
(09:00, 10:00, 11:00 UTC), with the fills the connector service stored and the paper state the
decision closes and the expected fee come from. `tests/python/test_drift_fills.py` runs
`drift.drift_report` on a temporary home built from these files and compares every key but `at`
with `report.golden.json` (Spec 33 section 10.2).

| File | What it is |
|---|---|
| `audit.jsonl` | The order audit, written by `OrderAudit.write` |
| `fills.jsonl` | The fill journal, written by `FillJournal.record_locked` (two chain pages) |
| `fills.state.json` | Its state: cursor `9`, `read_through` 12:00, `since` null (the fake's whole history) |
| `paper.sql` | The decision closes (`bars`) and one paper session with profile `binance_spot` (10 bps taker and maker, USDT) |
| `report.golden.json` | The report, checked by hand |

## The orders

| Bar | Symbol | Side | Qty | Close | Fills | Fee |
|---|---|---|---|---|---|---|
| 09:00 | BTCUSDT | BUY | 0.010 | 30000 | 0.004 @ 30003, 0.006 @ 30006 | USDT |
| 09:00 | ETHUSDT | SELL | 1 | 2000 | 1 @ 1998 | 0.001 ETH (base asset) |
| 09:00 | SOLUSDT | BUY LIMIT | 10 | 100 | 4 @ 99.9 (partial) | USDT |
| 10:00 | BTCUSDT | SELL | 0.010 | 30100 | 0.010 @ 30097 | USDT |
| 10:00 | ETHUSDT | BUY | 1 | 2010 | none (unfilled) | |
| 10:00 | SOLUSDT | SELL | 5 | 101 | 5 @ 100.8 | 0 BNB |
| 11:00 | BTCUSDT | BUY | 0.020 | 30200 | 0.020 @ 30215 | USDT |
| 11:00 | ETHUSDT | BUY | 0.5 | 2020 | 0.5 @ 2021 | USDT |
| 11:00 | SOLUSDT | BUY | 2 | 102 | 2 @ 102.1 | USDT |

## Checked by hand

- **BTCUSDT 09:00:** fill price (120.012 + 180.036) / 0.01 = 30004.8; shortfall
  (30004.8 - 30000) / 30000 x 10000 = 1.6 bps; fee 0.300046 / 300.048 x 10000 = 9.99993 bps,
  so fee delta -0.0001 bps after rounding.
- **ETHUSDT 09:00 (SELL):** shortfall -(1998 - 2000) / 2000 x 10000 = 10 bps; fee 0.001 ETH x 1998
  = 1.998 USDT, 10 bps.
- **SOLUSDT 09:00 (LIMIT, partial):** the maker rate, 10 bps, is expected; fee 0.07992 / 399.6 =
  2 bps, delta -8 bps; shortfall (99.9 - 100) / 100 = -10 bps.
- **SOLUSDT 10:00:** a 0 fee in BNB counts as 0, so the delta is -10 bps.
- **Fill rate:** (0.01 + 1 + 4 + 0.01 + 0 + 5 + 0.02 + 0.5 + 2) / 19.54 = 0.6418.
- **Tracking error:** the bars' weighted shortfalls are 16480 / 2700 = 6.1037, 10300 / 806 =
  12.7792 and 10000 / 1818 = 5.5006 bps; their sample standard deviation is 4.0395 bps.

The test also runs the day with the journal appended to itself after the covered bytes (the
fills are kept once and the claim holds) and with the audit rows of two bars swapped; both give
this file. A journal with each line doubled in place changes the covered bytes, so its claim is
void and the test checks that it is no longer `read`.
