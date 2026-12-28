# The home of a `vth` that had its venue connectors inside

`home.json` holds the `connectors/` folder of one home, file by file, as the last version of the
core with venue code left it (commit `made_by`). `tests/python/test_core_without_venues.py` writes it
into a temporary folder and opens it with the core of this repository.

| Account | Order cap | What it holds |
|---|---|---|
| `binance-demo:desk` | 100 USDT | 5 orders of the day, its limit is 5 |
| `binance-sandbox:desk` | 150 USDT | 4 orders of the day, its limit is 5; the fill of `a-1` was read |
| `okx-sandbox:desk` | 200 USDT | 1 order; halted by a person |
| `bybit-sandbox:desk` | 300 USDT | 3 orders; the fill of `a-1` was read |
| `dnse-sandbox:desk` | 7,500,000 VND | 2 orders; the fill of `a-1` was read; a session that is still valid |

* `files`: the content of each file, `base64:` for the encrypted accounts. The keys, the account
  number and the session are made up, and so is the key file that opens them.
* `orders`: what the venues got for each `client_order_id`: the venue's number, and the id in the form
  it was sent (`null` when the venue takes none).
* `at`: the time of the last step.

The venues were stand-ins in the process: nothing was sent to one. The file is never written
again: a later core must read what that version wrote.
