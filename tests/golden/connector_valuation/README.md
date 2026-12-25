# Connector valuation replay (CAP-01a, CAP-01b)

One UTC day (2026-11-24) of submits, replayed through the real `ConnectorService` to prove that every
order is valued at a trusted price (Spec 33 D8) and that a resent or redelivered submit changes
nothing.

| File | What it is |
|---|---|
| `day.events.jsonl` | 25 submits, one JSON object per line, in order |
| `day.golden.json` | The end state, checked by hand |

The entrypoint is `tests/python/connector_valuation_replay.py`. It reads the stream on stdin and runs
it on a `MemoryStore`, a temporary home and the in-memory fake; nothing leaves the process. Each event
sets the service clock (`at`) and the touch the venue answers (`touch`, `null` for none). Three
`SANDBOX` accounts; the fake also lists ETHBTC, quoted in BTC:

| Account | Venue | Caps |
|---|---|---|
| `fake:main` | the fake, with the event's touch | `max_order_value` 1000, `max_notional_per_day` 1000, `caps_currency` USDT |
| `fake-shared:main` | the fake without `supports_quote` | `max_order_value` 1000, `caps_currency` USDT |
| `fake:legacy` | the fake, with the event's touch | `max_order_value` 1000, no `caps_currency` (an account from before CAP-01b) |

## How the numbers were obtained

The fake's touch is 30999.95 / 31000.05 and it fills MARKET orders at 31000. Every value is
`qty x price` at the trusted price, with exact decimals:

| Event | Order | Price | Value | Outcome |
|---|---|---|---|---|
| e01 | BUY MARKET 1, reference 20 | ask 31000.05 | 31000.05 | refused, `max_order_value` |
| e02 | SELL MARKET 2, reference 20 | bid 30999.95 | 61999.90 | refused, `max_order_value` |
| e03 | SELL LIMIT 1 @ 100 | bid 30999.95 | 30999.95 | refused, `max_order_value` |
| e04 | SELL LIMIT 0.01 @ 32000 | limit | 320.00 | sent, rests |
| e05 | BUY LIMIT 0.01 @ 20000 | limit | 200.00 | sent, rests |
| e06 | BUY MARKET 0.01 (`m1`), reference 20 | ask | 310.0005 | sent, fills at 31000 |
| e07 | SELL MARKET 0.002, reference 40000 | reference | 80.000 | sent, fills at 31000 |
| e08 | `m1` again, same content | ask | 310.0005 | duplicate ack, counted once |
| e09 | `m1` again, qty 0.02 | ask | 620.0010 | `ORDER_DUPLICATE`, counted once |
| e10 | dry run BUY MARKET 0.002 | ask | 62.00010 | `would_submit` |
| e11 | `fake-shared` BUY MARKET, reference 20 | none | none | `valuation`, `unsupported` |
| e12 | `fake-shared` BUY LIMIT 0.01 @ 20000 | limit | 200.00 | sent, no touch read |
| e13 to e20 | one per reason | none | none | `missing`, `symbol`, `inverted` (zero bid, NaN ask, bid = ask), `stale` (-6 s, +6 s), `inexact` |
| e21 | BUY MARKET 0.003 | ask | 93.00015 | refused, `max_notional_per_day` (910.0005 + 93.00015 > 1000) |
| e22 | BUY MARKET 0.001, touch 5 s old | ask | 31.00005 | sent |
| e23 | ETHBTC BUY LIMIT 10 @ 0.07 | none | none | refused before valuation, `ORDER_CONSTRAINT` `caps_currency` (quoted in BTC, caps in USDT) |
| e24 | `fake:legacy` BUY LIMIT 0.01 @ 20000 | none | none | refused before any venue read, `CONNECTOR_CONFIG` `caps_currency` |
| e25 | `fake:legacy` dry run of the same order | limit | 200.00 | `would_refuse`, check `caps_currency` false |

The day on `fake:main`: 320.00 + 200.00 + 310.0005 + 80.000 + 31.00005 = 941.00055 over five ids.
Filled: (0.01 + 0.002 + 0.001) x 31000 = 403.000.

## Run it

```bash
.venv/bin/pytest -q tests/python/test_connector_valuation_replay.py
```

It runs the stream plain, with every event twice, and with the three events up to each one delivered
again after it; all three must equal `day.golden.json`. A redelivered event must also decide as it
did the first time, or its id is listed under `mismatches`. The golden file changes only on purpose,
with a sentence in the pull request on what behaviour changed and why.

Not replayed: venue errors on the touch read, an unauthenticated dry run and a cap lowered before the
send (unit tests in `tests/python/test_connector_valuation.py`); real venue books, sessions and
auctions; depth beyond level 1.
