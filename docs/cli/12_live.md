# 12. Live run: `pbt live run`

Sources: [Spec 33](../../specs/33_LIVE_CONNECTORS.md) D8, D9, D10 and D12; [Spec 15](../../specs/15_PAPER_TRADING.md)
section 7 for the order limits; conventions in [01_conventions.md](01_conventions.md).

`pbt live run` decides **one closed bar** and sends the resulting orders through a connector. It is
the one-shot live path: no loop, no daemon and no scheduler. The targets come from the same
`signal_bar` path as [`pbt signal`](06_misc_and_later.md), seeded with the connector account's real
cash and positions instead of `--cash`. The Rust `Simulator` applies `max_order_value` and
`max_orders_per_bar`; the connector service applies the live guard, the per-account caps and the
order audit. The command adds no second guard and no second rule.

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
   dataset, no newer than its newest bar, and no more than `2 x interval` older than that newest bar.
4. Reads `Simulator.pending()`: the intents the Rust order checks produced, already reduced or
   dropped by `--max-order-value` / `--max-orders-per-bar`.
5. Re-checks each intent against the connector's `instruments()` constraints (tick, step, min/max
   quantity, minimum notional) with the bar's close as the reference price. A violating intent
   becomes a `rejected` row and never reaches the service.
6. Submits each accepted intent through `ConnectorService.submit` with `dry_run` set from the flag,
   the bar's close as `reference_price`, and `client_order_id =
   <connector>-<account>-<bar_epoch>-<symbol>-<n>` (`n` is the 1-based pending index).
7. Writes one `vt.live.run.v1` document.

`--dry-run` is the default; `--live` is the only way to clear it. The connector service checks the
halt file, `live_enabled`, the account's `max_order_value` and the daily caps again at send time, so
the run cannot bypass a guard. A real run stops sending after the first connector error and reports
it in `errors`; the order audit row is already written by the service.

## 2. Output (`vt.live.run.v1`)

| Field | Type | Meaning |
|---|---|---|
| `bar` | datetime | The bar end that was decided. |
| `alpha` | string | Alpha name. |
| `account` | string | `<connector>:<account>`; never a secret. |
| `dry_run` | bool | `true` when nothing was sent. |
| `limits` | object | `max_order_value`, `max_orders_per_bar` (the Rust limits), `environment`, `live_enabled`, `account_max_order_value`, `max_orders_per_day`, `max_notional_per_day` (the account guard). Money caps are strings; the run limits are numbers. |
| `intents` | array | Every pending intent: `client_order_id`, `symbol`, `delta_qty`, `reason`. |
| `accepted` | array | The `OrderRequest` documents that passed the local constraint check. |
| `rejected` | array | An intent plus `problems`: `[{field, message}]`; nothing was sent for it. |
| `orders` | array | One row per accepted intent that reached the service: the `OrderRequest`, `checks` (the service's guard checks), and either `dry_run`, `would_submit`, `problems`, `duplicate: null` or `dry_run: false`, `status`, `venue_order_id`, `warnings`, `duplicate`. |
| `errors` | array | A submit that raised: `client_order_id`, `code`, `message`, `details` (the service's secret-free error). |
| `at` | datetime | When the report was written. |

Exit codes: `0` when every submit succeeded; `5` when an error is retryable
(`VENUE_UNAVAILABLE`, `CONNECTOR_RATE_LIMITED`, `ORDER_UNKNOWN`); `1` for any other submit error or
a refusal. A refusal is a normal `vt.error.v1` envelope.

## 3. Idempotency

The bar epoch is part of the id, so restarting inside one bar repeats the ids. The venue returns the
existing acknowledgement with `duplicate: true` for an identical request, and `ORDER_DUPLICATE` for
the same id with different content. The bundled `fake` keeps its order book in
`$VT_HOME/connectors/fake-<account>.fake.json`, so two separate `pbt` processes prove the same:

```bash
export VT_HOME=$(mktemp -d)
pbt data sample --symbols 2
pbt connectors add fake --account main --env sandbox --fields-file - --json \
  <<<'{"api_key":"k","api_secret":"s"}'
pbt connectors auth fake:main --json
pbt connectors enable fake:main --max-order-value 1000 --json

# First send: duplicate is false for every order.
pbt live run --connector fake:main --alpha sample_momentum --dataset sample_panel \
  --max-order-value 1000 --live --json

# Same bar, same ids: duplicate is true for every order and the book does not grow.
pbt live run --connector fake:main --alpha sample_momentum --dataset sample_panel \
  --max-order-value 1000 --live --json \
  | jq -e '[.data.orders[].duplicate] | all'
```

This proves idempotency, not a real venue: the fake's account is fixed, so the second run computes
the same quantities. A real venue needs the same account state (for example open limit orders) for a
repeat to be identical; the sandbox run is the follow-up evidence once a venue package and a test
account exist.

## 4. Refusals and rejections

| Condition | Result |
|---|---|
| `--max-order-value` missing or not positive | `CONFIG_ERROR` before any work |
| The account does not exist | `CONNECTOR_CONFIG` |
| The session is not authenticated | `CONNECTOR_AUTH_REQUIRED` with the pending step |
| The halt file exists | `CONNECTOR_HALTED` (even for a dry run) |
| `--live` on a `LIVE` account without `live_enabled`, or on any account without a cap | `CONNECTOR_CONFIG` naming the field |
| `--bar` is not a bar end, is after the newest bar, or is more than `2 x interval` older | `CONFIG_ERROR` |
| A symbol is absent from `instruments()` | That intent is `rejected`; other intents proceed |
| An intent breaks tick/step/min/max/min-notional | That intent is `rejected` before any network call |
| The service guard or the venue fails a submit | The order is in `errors`; exit 5 when retryable, else 1 |

The account's own constraints can be stricter than the market profile (the bundled `fake` uses
`step_size` 0.001 for BTC and 0.01 for ETH). A quantity the simulator produced from the profile's
`lot_size` can therefore be rejected at the connector boundary; that is D10 working, not a lost
order.

## 5. Surfaces

`pbt live run` is a terminal/agent command. It is registered with `gateway=False`, so the desktop
gateway, the web UI and remote devices cannot start it; the REST API has no live-run route. Run it on
the machine that holds the connector credentials. `pbt signal` remains the read-only preview and the
parity reference: with the same account and bar and a non-binding `--max-order-value`, both produce the
same target weights and quantities; a binding cap reduces the live quantities in the Rust simulator
(and is covered by its own test).
