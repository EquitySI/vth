# Fill journal replay (DRIFT-03)

One UTC day (2026-11-24) of fill reads, replayed through the real `ConnectorService` to prove that
every fill a read returns is kept once in the fill journal (Spec 33 section 5.7), and that a
repeated or interleaved read changes nothing.

| File | What it is |
|---|---|
| `day.pages.jsonl` | 12 reads, one JSON object per line, in order |
| `day.golden.json` | The journal and its state at the end of the day, checked by hand |

The entrypoint is `tests/python/fill_journal_replay.py`. It reads the stream on stdin and runs it
on a `MemoryStore`, a temporary home and the in-memory fake (`fake:main`); nothing leaves the
process. Each line sets the service clock (`at`), the cursor the reader passes (`cursor`) and the
page the venue answers (`page`, cursors counting fills as the fake's do). `reader` names who read:
`runtime` (the execution runtime, from `null` to the end), `panel` (the web panel's page 1) and
`cli` (`vth connectors fills --since`).

## The day

Seven fills on three symbols: `c2` (ETHUSDT) and `c4` (BTCUSDT) fill in two parts each, and the
fees of `c1` (BTCUSDT, fee in BTC) and `c5` (SOLUSDT, fee in SOL) are paid in the base asset.

| Fill | Order | Symbol | Side | Qty | Price | Fee | At |
|---|---|---|---|---|---|---|---|
| 1 | c1 | BTCUSDT | BUY | 0.010 | 31000.50 | 0.00001 BTC | 09:00:01 |
| 2 | c2 | ETHUSDT | BUY | 0.5 | 1800.25 | 0.900125 USDT | 09:00:02 |
| 3 | c2 | ETHUSDT | BUY | 0.5 | 1800.75 | 0.900375 USDT | 09:00:03 |
| 4 | c3 | SOLUSDT | SELL | 10 | 95.10 | 0.951 USDT | 09:05:00 |
| 5 | c4 | BTCUSDT | SELL | 0.004 | 31010.00 | 0.12404 USDT | 14:00:00 |
| 6 | c4 | BTCUSDT | SELL | 0.006 | 31009.50 | 0.186057 USDT | 14:00:01 |
| 7 | c5 | SOLUSDT | BUY | 2.5 | 94.80 | 0.0025 SOL | 14:30:00 |

## How the end state was obtained

- **Fills.** Each fill once, oldest first, with the page's decimal strings unchanged (`0.010`
  stays `0.010`): 7 fills and 7 lines.
- **Cursor and anchor.** The runtime's morning read ends at `4` (anchor fill 4) with an empty page
  at 09:01:02. Its afternoon read starts at `null`: page 1 (fills 1 and 2) does not hold the
  anchor and moves nothing; page 2 from `2` holds fill 4, so it moves the cursor to `4`; `4` and
  `6` are the stored cursor in turn, so the cursor ends at `7`, anchor fill 7.
- **read_through.** `2026-11-24T15:00:04Z`, the clock of the runtime's last empty page at the stored
  cursor `7`. The `cli` read at 12:00 is an empty page at the stored `4`, so it claims 12:00 then;
  its read from `5` at 14:45 holds no anchor, so it stores fills 6 and 7 and moves nothing.
- **since.** `null`: the fake answers from its oldest fill, so the claim covers the whole history.

The test runs the runtime's reads alone, with every page delivered twice, and with all three
readers interleaved; all three give this file.
