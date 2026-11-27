# 12. Live run: `pbt live run`

Sources: [Spec 33](../../specs/33_LIVE_CONNECTORS.md) D8, D9, D10 and D12; [Spec 15](../../specs/15_PAPER_TRADING.md)
section 7 for the order limits; conventions in [01_conventions.md](01_conventions.md).

`pbt live run` decides **one closed bar** and sends the resulting orders through a connector. It is
the one-shot live path: no loop, no daemon and no scheduler. The targets come from the same
`signal_bar` path as [`pbt signal`](06_misc_and_later.md), seeded with the connector account's real
cash and positions instead of `--cash`. The Rust `Simulator` applies `max_order_value` and
`max_orders_per_bar`; the connector service applies the live guard, the per-account caps and the
order audit. The command validates its own arguments and the decision bar's age; it does not repeat
the live guard.

```text
pbt live run --connector <id>:<account> --alpha NAME --dataset ID --max-order-value N
             [--max-orders-per-bar N] [--bar ISO8601] [--profile ID] [--param name=value]
             [--risk JSON|@file|@file.yaml] [--dry-run|--live] [--json]
```

## 1. What one run does

1. Reads the account document; it must exist and the session must be authenticated.
2. Reads the connector's `account()` (cash and signed positions) and seeds the Rust simulator with
   them, plus the position cost (the same convention as `pbt signal`).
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
   venue touch), and `client_order_id = <connector>-<account>-<bar_epoch>-<symbol>-<n>` (`n` is the
   1-based pending index).
7. Writes one `vt.live.run.v1` document.

`--dry-run` is the default; `--live` is the only way to clear it. The connector service is the only
live guard: `submit` checks the halt file, `live_enabled`, the account's `max_order_value` and the
daily caps at send time. A dry run reports a failing guard as `would_submit: false` and the failing
`checks`, and exits 0; a live run records the first failure in `errors`, sends nothing for it, and
exits 1 (or 5 when the error is retryable). A run with no intents submits nothing. A real run stops
sending after the first connector error; the order audit row is already written by the service.

## 2. Output (`vt.live.run.v1`)

| Field | Type | Meaning |
|---|---|---|
| `bar` | datetime | The decision bar end. |
| `alpha` | string | Alpha name. |
| `account` | string | `<connector>:<account>`; never a secret. |
| `dry_run` | bool | `true` when nothing was sent. |
| `limits` | object | `max_order_value`, `max_orders_per_bar` (the Rust limits), `environment`, `live_enabled`, `account_max_order_value`, `max_orders_per_day`, `max_notional_per_day` (the account document, for context). Money caps are strings; the run limits are numbers. |
| `intents` | array | Every pending intent: `client_order_id`, `symbol`, `delta_qty`, `reason`, `reference_price` (the decision close; `null` when the symbol has no close). |
| `accepted` | array | The `OrderRequest` documents that passed the local constraint check. |
| `rejected` | array | An intent plus `problems`: `[{field, message}]`; nothing was sent for it. |
| `orders` | array | One row per accepted intent that reached the service: the `OrderRequest`, `reference_price` (the decision close), `order_value` (the exact value the service compared with the cap, at its trusted price), `checks` (the service's guard checks), and either `dry_run`, `would_submit`, `problems`, `duplicate: null` or `dry_run: false`, `status`, `venue_order_id`, `warnings`, `duplicate`. |
| `errors` | array | A submit that raised: `client_order_id`, `code`, `message`, `details` (the service's secret-free error). |
| `at` | datetime | The clock reading used for the age check and this report. |

Exit codes: `0` when every submit succeeded (including a dry run whose guard says
`would_submit: false`); `5` when an error is retryable (`VENUE_UNAVAILABLE`,
`CONNECTOR_RATE_LIMITED`, `ORDER_UNKNOWN`); `1` for any other submit error or a refusal. A refusal
is a normal `vt.error.v1` envelope.

## 3. The cap, the reference price and the venue touch

The run's own sizing (`--max-order-value`) and the local notional check use the **decision bar's
close** for each symbol. The same close is passed to `ConnectorService.submit(..., reference_price=...)`
and recorded as `reference_price` on every intent and order.

The account's caps do not use the close. The service values every order itself at the venue touch
(Spec 33 D8): a BUY MARKET at the ask, a SELL MARKET at the bid, and the close only raises that value
when it is higher. `orders[].order_value` is that value, the exact number the service compared with
`max_order_value`, and the service's audit row records `risk.price`, `risk.price_source` and
`risk.quote`. The bundled `fake` quotes `BTCUSDT` at 30999.95 / 31000.05 while the synthetic panel's
close is near 139, so a 0.5 BTC sell is worth 15499.975 and a 1000 account cap refuses it.

An order whose venue has no usable touch (no touch at all, an empty or crossed book, a touch more than
5 s from the clock) is refused as `CONNECTOR_CONFIG`, field `valuation`, and a real run stops there.
The value is still not the fill: a market buy can cost more (depth, movement), a sell can fill higher,
and fees are not counted.

## 4. Idempotency

The bar epoch is part of the id, so restarting inside one bar repeats the ids. The venue returns the
existing acknowledgement with `duplicate: true` for an identical request, and `ORDER_DUPLICATE` for
the same id with different content. The bundled `fake` keeps its order book in
`$VT_HOME/connectors/fake-<account>.fake.json`, so two separate command invocations prove the
same.

The staleness guard compares the decision bar with the wall clock. The bundled `pbt data sample`
panel ends in 2024, so it is **refused today**; use a current dataset. The test suite injects a clock
at the sample's newest bar to prove the fake idempotency:

```bash
pytest tests/cli/test_live_run.py -q \
  -k "second_live_run_reports_duplicate or client_order_id_names"
```

With a current panel, the command pattern is:

```bash
# First send: duplicate is false for every order.
pbt live run --connector fake:main --alpha sample_momentum --dataset "$CURRENT_PANEL" \
  --max-order-value 1000 --live --json

# Same bar, same ids: duplicate is true for every order and the book does not grow.
pbt live run --connector fake:main --alpha sample_momentum --dataset "$CURRENT_PANEL" \
  --max-order-value 1000 --live --json \
  | jq -e '[.data.orders[].duplicate] | all'
```

This proves idempotency, not a real venue: the fake's account is fixed, so the second run computes
the same quantities. A real venue needs the same account state (for example open limit orders) for a
repeat to be identical; the sandbox run is the follow-up evidence once a venue package and a test
account exist.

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
| The service guard refuses a submit: halt, missing `live_enabled`, no cap, daily cap | Dry run: the failing check is in `checks` and `would_submit` is false, exit 0. Live: the first failure is in `errors`, nothing was sent, exit 1 |
| The venue fails a submit | The order is in `errors`; exit 5 when retryable, else 1 |

The account's own constraints can be stricter than the market profile (the bundled `fake` uses
`step_size` 0.001 for BTC and 0.01 for ETH). A quantity the simulator produced from the profile's
`lot_size` can therefore be rejected at the connector boundary; that is D10 working, not a lost
order.

## 6. Surfaces

`pbt live run` is a terminal/agent command. It is registered with `gateway=False`, so the desktop
gateway, the web UI and remote devices cannot start it; the REST API has no live-run route. Run it on
the machine that holds the connector credentials. `pbt signal` remains the read-only preview and the
parity reference: with the same account and bar and a non-binding `--max-order-value`, both produce the
same target weights and quantities; a binding cap reduces the live quantities in the Rust simulator
(and is covered by its own test).
