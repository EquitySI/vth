# 12. Live run: `vth live run`

Sources: [Spec 33](../../specs/33_LIVE_CONNECTORS.md) D8, D9, D10 and D12; [Spec 15](../../specs/15_PAPER_TRADING.md)
section 7 for the order limits; conventions in [01_conventions.md](01_conventions.md).

`vth live run` decides **one closed bar** and sends the resulting orders through a connector. It is
the one-shot live path: no loop, no daemon and no scheduler. To decide every new bar on a demo
account, start a live session: [15_live_session.md](15_live_session.md). The targets come from the same
`signal_bar` path as [`vth signal`](06_misc_and_later.md), seeded with the connector account's real
cash and positions instead of `--cash`. The Rust `Simulator` applies `max_order_value` and
`max_orders_per_bar`; the connector service applies the live guard, the per-account caps, the
`--max-order-value` of the run at the order's own price, and the order audit. The command validates its own arguments and the decision bar's age; it does not repeat
the live guard.

```text
vth live run --connector <id>:<account> --alpha NAME --dataset ID --max-order-value N
             [--max-orders-per-bar N] [--bar ISO8601] [--profile ID] [--param name=value]
             [--risk JSON|@file|@file.yaml] [--dry-run|--live] [--json]
```

An account with an **execution profile** has each order of the bar worked by it (section 4a).

## 1. What one run does

1. Reads the account document; it must exist and the session must be authenticated.
2. Reads the connector's `account()` (cash and signed positions) and seeds the Rust simulator with
   them, plus the position cost (the same convention as `vth signal`).
3. Computes the targets for the bar through `signal_bar` and steps the simulator once. The bar is
   `--bar` when given, else the newest bar of the dataset. An explicit bar must be a bar end in the
   dataset and no newer than its newest bar. **Every** decision bar, including the default newest
   one, must be within `2 x interval` of `clock()`; a bar older than that is `CONFIG_ERROR` before
   any submit.
4. Reads `Simulator.pending()`: the intents the Rust order checks produced, already reduced or
   dropped by `--max-order-value` / `--max-orders-per-bar`.
5. Re-checks each intent against the connector's `instruments()` constraints (tick, step, min/max
   quantity, minimum notional) with the **decision bar's close** as the reference price. A
   violating intent becomes a `rejected` row and never reaches the service. An intent whose symbol
   has no positive finite close at that bar is also rejected; the run never falls back to a venue
   mark.
6. Submits each accepted intent through `ConnectorService.submit` with `dry_run` set from the flag,
   the decision bar's close as `reference_price` (a floor; the service values the order at the
   venue touch), the run's `--max-order-value`, and
   `client_order_id = <connector>-<account>-<bar_epoch>-<symbol>-<n>` (`n` is the 1-based pending
   index). An order above the run's cap at that price is cut and submitted once more, or it becomes a
   `rejected` row (section 3).
7. Writes one `vt.live.run.v1` document.

`--dry-run` is the default; `--live` is the only way to clear it. An account whose version was assigned with
`vth strategies assign ... --mode paper` sends nothing, also with `--live`: the run is a dry run, and its text says
`paper: no order is sent` ([Spec 40](../../specs/40_STRATEGIES.md) section 10.6). The connector service is the only
live guard: `submit` checks the halt file, `live_enabled`, the account's `max_order_value` and the
daily caps at send time. A dry run reports a failing guard as `would_submit: false` and the failing
`checks`, and exits 0; a live run records the first failure in `errors`, sends nothing for it, and
exits 1 (or 5 when the error is retryable). A run with no intents submits nothing. A real run stops
sending after the first connector error; the order audit row is already written by the service. An
order that only the run's own `--max-order-value` refuses is no error: the other orders go on.

## 2. Output (`vt.live.run.v1`)

| Field | Type | Meaning |
|---|---|---|
| `bar` | datetime | The decision bar end. |
| `alpha` | string | Alpha name. |
| `account` | string | `<connector>:<account>`; never a secret. |
| `dry_run` | bool | `true` when nothing was sent. |
| `run_mode` | string or null | On an account with a strategy version: `paper` or `live`, from its assignment at the bar. `null` with `--alpha` and in a shadow run (`--strategy NAME@V --dry-run`). |
| `limits` | object | `max_order_value`, `max_orders_per_bar` (the Rust limits), `environment`, `live_enabled`, `account_max_order_value`, `max_orders_per_day`, `max_notional_per_day` (the account document, for context). Money caps are strings; the run limits are numbers. |
| `intents` | array | Every pending intent: `client_order_id`, `symbol`, `delta_qty`, `reason`, `reference_price` (the decision close; `null` when the symbol has no close). |
| `accepted` | array | The `OrderRequest` documents that passed the local constraint check. |
| `rejected` | array | An intent plus `problems`: `[{field, message}]`; nothing was sent for it. A row that the run's own cap refused has `status: "rejected"` too, and its problem of the field `max_order_value` has `of` (`run` or `account`: whose cap refused), `price` and `value` (the trusted price and the order value that were compared). |
| `orders` | array | One row per accepted intent that reached the service: the `OrderRequest`, `reference_price` (the decision close), `trusted_price` (the price the service valued it at), `order_value` (the exact value the service compared with the cap, at that price), `reduced` (`null`, or for a cut order `{code: "ORDER_REDUCED", asked_qty, trusted_price}`: the quantity that was asked for, and the price at which it was above the cap; `qty` is what was handed over), `checks` (the service's guard checks), and either `dry_run`, `would_submit`, `problems`, `duplicate: null` or `dry_run: false`, `status`, `venue_order_id`, `warnings`, `duplicate`. |
| `errors` | array | A submit that raised: `client_order_id`, `code`, `message`, `details` (the service's secret-free error). |
| `at` | datetime | The clock reading used for the age check and this report. |

Exit codes: `0` when every submit succeeded (including a dry run whose guard says
`would_submit: false`); `5` when an error is retryable (`VENUE_UNAVAILABLE`,
`CONNECTOR_RATE_LIMITED`, `ORDER_UNKNOWN`); `1` for any other submit error or a refusal. A refusal
is a normal `vt.error.v1` envelope.

## 3. The cap, the reference price and the venue touch

The run's own sizing (`--max-order-value` in the simulator) and the local notional check use the
**decision bar's close** for each symbol. The same close is passed to
`ConnectorService.submit(..., reference_price=...)` and recorded as `reference_price` on every intent
and order.

The caps at the send do not use the close alone. The service values every order itself at the venue touch
(Spec 33 D8): a BUY MARKET at the ask, a SELL MARKET at the bid, and the close only raises that value
when it is higher. `orders[].order_value` is that value and `orders[].trusted_price` that price. The
service compares the value with the **smaller** one of the run's `--max-order-value` and the account's
`max_order_value`, and again right before the send. A run can only tighten the account's cap. The service's audit row records `risk.price`, `risk.price_source` and
`risk.quote`. The bundled `fake` quotes `BTCUSDT` at 30999.95 / 31000.05 while the synthetic panel's
close is near 139, so a 0.5 BTC sell is worth 15499.975, above a cap of 1000.

What happens to an order above the smaller cap, in a dry run and in a real one:

| The cap that refuses | MARKET order | LIMIT order (a live session on DNSE) |
|---|---|---|
| the run's, also when both are equal | It is cut to the largest whole number of steps that fits, and submitted once more with the same id. The row says `reduced`. | `rejected`, not cut |
| the account's | An error: a real run stops | An error: a real run stops |

With `--max-order-value 1000` and a larger cap of the account, the 0.5 BTC above goes out as 0.032, worth
991.9984. The cut order is valued at the price of its own moment. When that price has risen so far that the
run's cap refuses it again, or when the cut quantity is below the smallest order of the venue, the order is
`rejected`. There is no third try. Nothing is cut either when something else refuses the order as well, such
as a halt or a cap of the day: that is an error, and a real run stops. An order that was handed to the venue
is never cut or sent again, whatever the venue answers.

`live run` sends MARKET orders only, on every account. A venue that takes no MARKET orders, such as DNSE's sandbox,
refuses them; [a live session](15_live_session.md#8-dnse) sends LIMIT orders at the close there.

An order whose venue has no usable touch (no touch at all, an empty or crossed book, a touch more than
5 s from the clock) is refused as `CONNECTOR_CONFIG`, field `valuation`, and a real run stops there.
The value is still not the fill: a market buy can cost more (depth, movement), a sell can fill higher,
and fees are not counted.

## 4. Idempotency

The bar epoch is part of the id, so restarting inside one bar repeats the ids. Within one `$VT_HOME`
and one `<connector>:<account>` name, the connector service hands each id to the venue at most once
(Spec 33 section 5.6). An identical repeat gets the first acknowledgement with `duplicate: true`; its
`status` is the one the venue gave at the first send, so check the venue (`vth connectors orders`,
`fills`) for the current status. A repeat whose first send has no recorded answer is `ORDER_UNKNOWN`
and the same id with different content is `ORDER_DUPLICATE`; for both, reconcile at the venue first
and use a new id only once the venue shows no order for this one.

A second run on the same bar compares and cuts again, at the price of that moment, whether the first run cut the
order or sent it whole. The same quantity is a repeat (`duplicate: true`). Another quantity is other content
under the same id: `ORDER_DUPLICATE`, nothing is sent, and the run stops. The order audit holds two rows for a cut order: the
quantity that was asked for with `sent: false`, and the one that went out. The bundled `fake` keeps its order
book in `$VT_HOME/connectors/<stem>.fake.json` (the account's stem of Spec 33 section 5.6:
`fake-main.fake.json` for `fake:main`), so two separate command invocations show the book does not
grow.

The staleness guard compares the decision bar with the wall clock. The bundled `vth data sample`
panel ends in 2024, so it is **refused today**; use a current dataset. The test suite injects a clock
at the sample's newest bar to prove the fake idempotency:

```bash
pytest tests/cli/test_live_run.py -q \
  -k "second_live_run_reports_duplicate or client_order_id_names"
```

With a current panel, the command pattern is:

```bash
# First send: duplicate is false for every order.
vth live run --connector fake:main --alpha sample_momentum --dataset "$CURRENT_PANEL" \
  --max-order-value 1000 --live --json

# Same bar, same ids: duplicate is true for every order and the book does not grow.
vth live run --connector fake:main --alpha sample_momentum --dataset "$CURRENT_PANEL" \
  --max-order-value 1000 --live --json \
  | jq -e '[.data.orders[].duplicate] | all'
```

This proves idempotency, not a real venue: the fake's account is fixed, so the second run computes
the same quantities. A real venue needs the same account state (for example open limit orders) for a
repeat to be identical; the sandbox run is the follow-up evidence once a venue package and a test
account exist.

## 4a. With an execution profile

When the account or its strategy has an execution profile at the bar ([16_exec_profiles.md](16_exec_profiles.md)
section 5), each order of the bar is a run of it: slices, price, times and sizes come from the file, and the close
of the bar is the price of the decision. The report names it in `execution_profile`.

* **`--dry-run`** (the default), and a slot on paper, show each order with its slices (`orders[].schedule`) and
  send nothing.
* **`--live`** decides the bar and works its runs to their end, in the foreground, those that make a position
  smaller first. It runs on demo accounts only (`LIVE_SESSION_DEMO_ONLY`). The age of the bar is checked once,
  at the decision; after that the latest end of the profile is the limit. Every order is a `LIMIT` order that is
  held to `--max-order-value` and the caps of the account.
* **One lock.** While it works it holds the lock of the session of the account, so a session and a second
  `live run` answer `LIVE_SESSION_RUNNING`. `vth live status` shows `running` meanwhile, with the profile in
  `execution_profile`, its runs in `runs` and no session ([15](15_live_session.md) section 3).
* **To end it**, press `Ctrl-C` or use `vth live stop`: each run takes back its open order with one cancel, no
  new order goes out, and the command ends with exit code 4 and `CANCELLED`. A halt writes nothing more to the
  venue, cancels included.
* **Nothing is decided** while an order of an earlier session or `live run` may still rest or has no known result
  (`LIVE_SESSION_UNSETTLED`).
* A start is refused with `EXEC_PROFILE_MISSING`, `EXEC_PROFILE_INVALID`, `EXEC_PROFILE_ALGO` or
  `EXEC_PROFILE_BAR` when the profile cannot be followed.
* `orders` has one row for each order of a run, named `<id of the bar's order>-0000` and so on, and `accepted`
  the orders of the decision. An order that a rule of the profile refuses is a `rejected` row with its `code`. A
  rest that the profile does not accept is `EXEC_UNFILLED` in `errors`, exit 1.

`vth live run --live` **without** a profile does not start while an order that a run by a profile left may still
trade (`LIVE_SESSION_UNSETTLED`, [15_live_session.md](15_live_session.md) section 7).

## 5. Refusals and rejections

| Condition | Result |
|---|---|
| `--max-order-value` missing, not finite (`inf`/`nan`) or not positive | `CONFIG_ERROR` naming the flag, before any work |
| The account does not exist | `CONNECTOR_CONFIG` |
| The session is not authenticated | `CONNECTOR_AUTH_REQUIRED` with the pending step |
| `--bar` is not a bar end, or is after the newest bar | `CONFIG_ERROR` |
| The decision bar (default or `--bar`) is more than `2 x interval` older than `clock()` | `CONFIG_ERROR`; no submit and no order audit row |
| A symbol is absent from `instruments()` | That intent is `rejected`; other intents proceed |
| No positive finite close at the decision bar for the intent's symbol | That intent is `rejected`; the run never uses a venue mark |
| An intent breaks tick/step/min/max/min-notional | That intent is `rejected` before any network call |
| The order is above the run's `--max-order-value` at the trusted price, and nothing else refuses it | A MARKET order is cut and goes out (`reduced`); when it cannot, and for a LIMIT order, that intent is `rejected`. Other intents proceed, exit 0 |
| The service guard refuses a submit: halt, missing `live_enabled`, no cap, the account's `max_order_value` when it is the smaller cap, daily cap | Dry run: the failing check is in `checks` and `would_submit` is false, exit 0. Live: the first failure is in `errors`, nothing was sent, exit 1 |
| The venue fails a submit | The order is in `errors`; exit 5 when retryable, else 1 |

The account's own constraints can be stricter than the market profile (the bundled `fake` uses
`step_size` 0.001 for BTC and 0.01 for ETH). A quantity the simulator produced from the profile's
`lot_size` can therefore be rejected at the connector boundary; that is D10 working, not a lost
order.

## 6. Surfaces

`vth live run` is a terminal/agent command. It is registered with `gateway=False`, so the desktop
gateway, the web UI and remote devices cannot start it; the REST API has no live-run route. Run it on
the machine that holds the connector credentials. `vth signal` remains the read-only preview and the
parity reference: with the same account and bar and a non-binding `--max-order-value`, both produce the
same target weights and quantities; a binding cap reduces the live quantities in the Rust simulator
(and is covered by its own test).

## 7. Drift: `vth live drift` (read only)

```text
vth live drift <connector>:<account> [--threshold-bps N] [--since ISO8601] [--limit N] [--db PATH] [--json]
```

`vth live drift` reports how far the venue price at submit was from the decision bar's close, per order
and per symbol, with an alert when a symbol's weighted slippage is above `--threshold-bps` (default 25).
It only reads: the account's order audit, its fill journal (the fills `vth connectors fills`, the web
panel and the execution runtime already read, [11_connectors.md](11_connectors.md)) and the paper state
(`paper.sqlite3`, opened with SQLite `mode=ro`). It builds no connector service, reads no credential and
calls no venue; a missing file is reported in `notes` and is not created. A fill metric the stored fills
cannot support reads `unknown: <reason>`, never `0`. With no fill journal the four read
`unknown: fills not stored`.

| Metric | Definition |
|---|---|
| order | One `client_order_id` of an audit `submit` row with `dry_run: false`; its first row with `sent: true` (else its first row) is measured. A dry-run row is only counted in `outcomes.dry_run`. |
| decision price | The close of the decision bar for the order's symbol. The bar is the epoch in a `live run` id `<connector>-<account>-<bar_epoch>-<symbol>-<n>`; the close is read from the paper `bars` table. Without that bar, the audit's `risk.price` when `risk.price_source` is `reference_price` (the run's decision close). Otherwise unknown. |
| arrival price | The venue touch the service read at submit, `risk.quote`: the ask for a BUY, the bid for a SELL. |
| arrival slippage (bps) | `side x (arrival - decision) / decision x 10000`, side +1 for a BUY and -1 for a SELL; positive is a cost. Unknown (`null`, with `unknown_reason`) when the order was not sent or either price is unknown or not positive; nothing is divided by zero. |
| mean, weighted, worst (bps) | Over the measured orders: the plain mean, the mean weighted by `qty x decision price`, and the largest value. `null` when no order was measured. |
| latency (ms) | The audit's `latency_ms` of the submits with `sent: true`: the guard, the touch read and the venue write until the acknowledgement. Median, p95 (nearest rank) and max. It is not time to fill. |
| alert | A symbol alerts when its weighted slippage is above `threshold_bps` (default 25). The report is `alert` when any symbol alerts, `unknown` when no order was measured, else `ok`. |
| fills of an order | The fill journal's lines with its `client_order_id` (Spec 33 section 5.7), one per `fill_id` (the first line is kept). `filled qty` is their summed qty and `fill price` is `sum(qty x price) / filled qty`, rounded half-even to 12 places. Arithmetic is `Decimal` (50 digits, half-even); bps and rates are rounded to 4 places. |
| claim | Read only through `FillJournal.state()`, before and after the fills; when the two differ the read is retried, and after 3 tries the claim is void. `fake`, `okx`, `bybit` and `dnse` claim every fill with `at` in [`since`, `read_through`]; `since: null` is the whole history on `fake` only. `binance` and other connectors never claim. A damaged, cut or edited journal empties the state: it claims nothing and none of its fills is used, so every sent order is `not_read`. A journal over 64 MiB is not read. |
| fill state | Per sent order (`null` when not sent): `filled` when the filled qty equals the order qty; else `partial` (filled qty above 0) or `unfilled` when the claim covers the order and is settled; else `not_read` with `fill_unknown_reason`. Covered: the order and all its fills are at or after `since`. Settled: `read_through` is at least 60 s after the order's audit time. An order whose fills exceed its qty, have another symbol or side, or whose id was sent more than once (not counting `duplicate: true` answers) is `not_read`. A resting order can still fill after it shows `partial` or `unfilled`. |
| implementation shortfall (bps) | `side x (fill price - decision) / decision x 10000` over the filled part; positive is a cost. The summary and each symbol take the mean weighted by `filled qty x decision`. |
| fill rate | `sum(min(filled qty, qty)) / sum(qty)` over the sent orders. |
| fee delta (bps) | `sum(fee) / sum(qty x price) x 10000` minus the expected rate of the newest paper session's profile (`taker_fee_bps` for `MARKET`, `maker_fee_bps` for `LIMIT`); the summary is weighted by fill notional. A fee counts in the profile's `currency`, as `fee x price` when paid in the symbol's base asset, or as 0 when it is 0; any other currency is `fee paid in <currency>`, never converted. Only a profile id is resolved; a path stored in a session is not opened. |
| tracking error (bps) | The sample standard deviation (n - 1) across decision bars of each bar's weighted shortfall; `null` below 2 bars. |
| unknown | A summary or symbol value is `null`, with its reason in `fills.reasons`, when any of its sent orders is `not_read` (counted in `fills.orders_not_read`) or any filled order lacks the value: never a mean over the rest, never `0`. Per-order values stay for the orders that are read. `fills.state` is `unknown` with no journal (the v1 block of six keys), `read` when the claim holds, is settled for the newest sent order and leaves no sent order `not_read`, else `stale` with `reason` and, when a read can help, `next`: the `vth connectors fills` command that reads on from the stored cursor. |

The gateway, the web UI's Paper page and the phone may run it, as they may run `connectors fills`.
`--db` reads another paper file, so only a person at the terminal may pass it; the phone's rule has no
`--db` and the Father may not set it. `GET /api/v1/live/drift?account=<connector>:<account>` returns the
same data in local mode only. Output: `vt.live.drift.v1` ([07_json_schemas.md](07_json_schemas.md)
§4.46).

When `fills` is `stale`, run the `next` command it prints (for example
`vth connectors fills fake:main --since 3`) until the page is empty, then run `vth live drift` again. An
account whose fills nobody reads, such as one used only by `vth live run`, stays `stale`. On `binance`
the fills are never claimed complete, so only fully filled orders are measured there.
