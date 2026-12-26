# Binance Spot connector notes

No secret, signature, account number or real key appears in this file or in `fixtures/`.

## Base URLs

| Environment | Base URL | Source |
|---|---|---|
| `LIVE` | `https://api.binance.com` | [General API information](https://developers.binance.com/en/docs/products/spot/rest-api) |
| `SANDBOX` (`binance-sandbox`) | `https://testnet.binance.vision` | [Binance Spot Test Network](https://testnet.binance.vision/) |
| `SANDBOX` (`binance-demo`) | `https://demo-api.binance.com` | [Demo Mode for SPOT Trading](https://developers.binance.com/docs/binance-spot-api-docs/demo-mode/general-info) |

Binance also documents `api-gcp.binance.com` and `api1`..`api4.binance.com` for live traffic. `hosts`
declares all six under `LIVE` and only `testnet.binance.vision` under `SANDBOX`; `sandbox_headers` is
empty because the two environments use different hosts (C13). `base_urls` supplies the defaults above.
The core constructor refuses any config whose resolved host is not in `hosts[environment]`
(`CONNECTOR_CONFIG`, `field: base_url`), so a `SANDBOX` account cannot reach a live host, and a `LIVE`
account cannot be pointed at the testnet. Every request is built with `request_headers(extra)`, which
merges the HMAC key header (when signed) and then any active sandbox markers. The testnet serves only
`/api/*` (not `/sapi/*`), and its data is periodically reset, including open orders.

### Demo Trading (`binance-demo`)

Read on **2026-12-22** from the Demo Mode page above; no request was sent to the host to check it.

- The page gives `https://demo-api.binance.com/api` as the one REST URL in place of every
  `https://api*.binance.com/api`, and tells you to follow the Spot API documentation otherwise. This
  connector therefore sends the same `/api/v3` requests as the testnet connector.
- Its keys are made on <https://demo.binance.com/en/my/settings/api-management>. They are not Testnet keys;
  a key of the other system is refused with `-2015`.
- The page does not say whether `/sapi` paths exist there. None is called.
- It says that limits and exchange filters are exactly those of the live exchange, that prices and order
  books are similar to it, and that a balance is reset by its owner in the UI. During maintenance no order
  can be placed or canceled.
- `hosts` is `wire.DEMO_HOSTS`: only `demo-api.binance.com` under `SANDBOX`. The class refuses any other
  `base_url`, port or scheme, and `binance-sandbox` refuses this host.

## Pinned source

Read on **2026-11-24**:

- General REST information, request security, signing and timing:
  <https://developers.binance.com/en/docs/products/spot/rest-api>
- Endpoint catalogue, general: <https://developers.binance.com/en/docs/catalog/core-trading-spot-trading/api/rest-api/general>
- Endpoint catalogue, trade: <https://developers.binance.com/en/docs/catalog/core-trading-spot-trading/api/rest-api/trade>
- Endpoint catalogue, account: <https://developers.binance.com/en/docs/catalog/core-trading-spot-trading/api/rest-api/account>
- Endpoint catalogue, market: <https://developers.binance.com/en/docs/catalog/core-trading-spot-trading/api/rest-api/market>
- Symbol filters: <https://developers.binance.com/en/docs/products/spot/filters>
- Error codes and venue messages: <https://developers.binance.com/en/docs/products/spot/errors>
- Spot test network: <https://testnet.binance.vision/>

The documentation supersedes the card where they differ; see [Deltas from the card](#deltas-from-the-card).

## Endpoints used

| Method | Path | Auth | Weight | Used by |
|---|---|---|---|---|
| `GET` | `/api/v3/time` | none | 1 | clock offset |
| `GET` | `/api/v3/exchangeInfo?permissions=SPOT` | none | 20 | `instruments()`, cached 1 h |
| `GET` | `/api/v3/ticker/price` | none | 4 (all symbols) | marks in `account()` |
| `GET` | `/api/v3/ticker/bookTicker?symbol=S` | none | 2 | `quote()` |
| `GET` | `/api/v3/account?omitZeroBalances=true` | `USER_DATA` | 20 | `auth()`, `account()`, `fills_since()` symbol discovery, `doctor()` |
| `GET` | `/api/v3/openOrders` | `USER_DATA` | 80 (no symbol) | `open_orders()`, cancel lookup |
| `GET` | `/api/v3/order` | `USER_DATA` | 4 | pre-submit id check; fill → client id lookup |
| `GET` | `/api/v3/myTrades` | `USER_DATA` | 20 | `fills_since()` |
| `POST` | `/api/v3/order` | `TRADE` | 1 | `submit()` |
| `DELETE` | `/api/v3/order` | `TRADE` | 1 | `cancel()` |

`GET /api/v3/openOrders` returns only open orders and omits terminal ones, which is exactly the
reconciliation view D9 requires. `myTrades` requires `symbol`; the connector's cursor therefore holds the
last trade id per symbol.

## Touch

`quote()` reads `GET /api/v3/ticker/bookTicker?symbol=<symbol>` and maps `bidPrice`, `bidQty`,
`askPrice` and `askQty` onto `Quote` (Spec 35 C20). It is a public read: no key, weight 2 for one
symbol, and it counts as no write. `bookTicker` carries **no venue timestamp**, so a fresh touch is
stamped at the caller's snapshot reading `at`; when the caller read for no instant the connector
clock is used. That is honest for a live read and lets the executor's `max_quote_age_seconds`
refuse a stale reading.

An empty or missing side is `None` ("no book"); a published zero or inverted price/size is returned
unchanged, because repairing it would hide a venue fault the executor refuses as `EXEC_NO_QUOTE`.
The core `SANDBOX` half declares `Capabilities.supports_quote = true` for this published touch; the
external `LIVE` half declares it in its own card (CNX-05), and until then a LIVE account refuses
with `EXEC_NO_QUOTE`.

## Signing

Source: [Endpoint security](https://developers.binance.com/en/docs/products/spot/rest-api#request-security)
and [Timing security](https://developers.binance.com/en/docs/products/spot/rest-api#timingsecurity).

1. Every signed parameter is sent in the query string (`GET` must use the query string; `POST`/`DELETE`
   may use it too). The connector sends all of them there, so the signed payload is exactly the query.
2. `X-MBX-APIKEY: <api_key>` is a header and is **not** signed.
3. `timestamp` is epoch **milliseconds**. `recvWindow` is optional, defaults to 5000 ms, and the maximum
   is 60000 ms. The connector defaults to 5000 and validates the option against `1..60000`.
4. `signature = HMAC-SHA256(secret, query_string_without_signature)`, lowercase hex, appended last as
   `&signature=...`. Any non-ASCII value is percent-encoded before signing; the connector signs the
   encoded query it sends. Parameters may be in any order.
5. Binance compares `timestamp` with its own clock: the request is accepted when
   `timestamp < serverTime + 1 s` and `serverTime - timestamp <= recvWindow`. The connector measures
   `serverTime - local_midpoint` from `GET /api/v3/time` and adds that offset to every signed
   `timestamp`. The offset is refreshed every 30 minutes and again after a `-1021`.
   - The offset is wrong by at most half the round trip, when the whole delay is on one way. So a
     measurement counts only when its round trip is 0 to 1500 ms: the timestamp is then at most 750 ms
     ahead, which leaves 250 ms for rounding and for 30 minutes of clock drift.
   - A slower one is measured again, at most 3 times in all. Then the call is `VENUE_UNAVAILABLE` ("the
     clock could not be measured") and nothing signed is sent. A time request that fails (no connection,
     5xx, 429) is not repeated.
   - A failed new measurement keeps an offset younger than 30 minutes, unless a `-1021` came after it.
6. A `-1021` on a signed `GET` measures the clock again and sends that read once more with a new timestamp.
   **An order or a cancel is never sent again:** a `-1021` on one is reported at once, and the clock is
   measured before the next signed call. A `-1021` that is reported is `CONNECTOR_CONFIG` with
   `details.venue_code = "-1021"` and the clock fix, because it is a local configuration problem, not an
   order rejection.

The HMAC signature is credential material for the life of `recvWindow`. `httpx` logs full request URLs at
`INFO`; the connector installs a filter on the `httpx` logger that removes `signature=...` from those
records. The connector itself never logs a URL, query or venue message.

## Auth steps

One `credentials` step (`AuthKind.CREDENTIALS`):

| Field | Kind | Secret | Meaning |
|---|---|---|---|
| `api_key` | `text` | no | Spot API key |
| `api_secret` | `secret` | yes | HMAC secret for that key |

`auth()` validates that both are present and that no extra field was sent, stores them in private
attributes, and verifies them with `GET /api/v3/account?omitZeroBalances=true`. A refusal is
`CONNECTOR_AUTH_FAILED`; `-1022` names `api_secret`, `-2014` names the key format, and `-2015` names the
key, its IP allowlist and its permissions. The values are never returned, logged or placed in an error.
`close()` drops both.

There is no challenge, OTP or trading token: Binance HMAC keys are per-request credentials. 2FA is an
account-level requirement for key creation, not an API step.

## Rate limits

Source: [Limits](https://developers.binance.com/en/docs/products/spot/rest-api#limits) and the
`rateLimits` array of `GET /api/v3/exchangeInfo`.

- Limits are per **IP**, not per key. The default exchange limits are
  `REQUEST_WEIGHT 6000/MINUTE`, `ORDERS 50/10 SECONDS` and `ORDERS 160000/DAY`; read the live values from
  `exchangeInfo` rather than assuming these.
- Each response carries `X-MBX-USED-WEIGHT-*`; every successful order carries `X-MBX-ORDER-COUNT-*`.
- `429` means a request-rate breach; `418` means an automatic IP ban. Both may carry `Retry-After` in
  seconds. Bans scale from 2 minutes to 3 days. The connector maps either, or code `-1003`, to
  `CONNECTOR_RATE_LIMITED` with `details.retry_after`, using 60 s for a 429 and 120 s for a 418 when the
  header is absent.
- The connector performs no retry loop. What it repeats is bounded: `httpx` transport retries for
  connection setup, at most two more `GET /api/v3/time` when a measurement of the clock was slow, and one
  more send of a signed read after a `-1021` (see Signing). The pre-submit id query makes a duplicate id
  idempotent. An order or a cancel is sent once.

## Permissions

- The key needs reading (`USER_DATA`) for account, orders and fills, and Spot trading (`TRADE`) to place
  or cancel orders. Binance: "By default, an API key cannot `TRADE`."
- An IP allowlist can be attached to the key in API Management. A call from a non-allowlisted IP is
  reported as `-2015 Invalid API-key, IP, or permissions for action.`; `doctor()` returns that fix.
- Account-level 2FA is not part of the request signature. No trading token or session token exists for
  this API.
- The account response used by `doctor()` carries `canTrade` and `permissions` (for example `["SPOT"]`).
  It does not carry `enableReading` or `enableSpotAndTrading`; see the deltas.

## Field mapping

### Account and balances

| Venue field | Normalized field |
|---|---|
| `balances[].asset` + `free` + `locked` | one `Position` per non-quote asset, `qty = free + locked`; quote asset becomes `AccountSnapshot.cash` |
| `balances[].free` of the quote asset | `AccountSnapshot.buying_power` |
| `<asset><quote>` row of `/api/v3/ticker/price` | `Position.market_price`; `market_value = qty * market_price`; `equity = cash + sum(market_value)` |
| (no cost basis in the spot account) | `Position.avg_price` repeats the mark; the connector does not compute P&L |

A held asset with no `<asset><quote>` mark is **not valued**: it is left out of `positions` and `equity`
and named in `last_account_warnings` (and in the `marks` doctor check). Core's `Position.market_value` is a
non-nullable `Decimal`, so the connector cannot emit the card's `market_value: null`; omitting the
position is the only non-inventing representation. `quote_asset` (default `USDT`) selects the account
currency.

### Symbols and constraints

| Venue field | Normalized field |
|---|---|
| `symbols[].symbol` / `baseAsset` / `quoteAsset` | `Instrument.symbol` / `base` / `quote`; `kind = market = "spot"` |
| `status == "TRADING"` and `isSpotTradingAllowed != false` | kept; `HALT`, `BREAK`, `CANCEL_ONLY` are skipped |
| `PRICE_FILTER.tickSize` | `tick_size` (`Decimal`; `0` means the filter is disabled and the symbol is skipped) |
| `LOT_SIZE.stepSize` / `minQty` / `maxQty` | `step_size` / `min_qty` / `max_qty` (`Decimal`; `stepSize == 0` skips the symbol) |
| `NOTIONAL.minNotional` (fallback `MIN_NOTIONAL.minNotional`) | `min_notional` (`Decimal`; no filter → `0`) |

The normalized `Constraints` has one lot step, one tick and one minimum notional. Binance can additionally
publish `MARKET_LOT_SIZE`, `NOTIONAL.maxNotional`, `applyMinToMarket` and per-account filters; these are
not representable in core and remain enforced by the venue. The connector never rounds to a step and never
decides whether an order is allowed (C7): it calls the core `check_constraints()` helper, then sends.

### Orders and fills

| Venue field | Normalized field |
|---|---|
| `clientOrderId` | `OrderState.client_order_id` (mapped back to the core id when this home handed the order over; `orderId` when it is empty) |
| `orderId` | `venue_order_id` (string) |
| `origQty` / `executedQty` / `cummulativeQuoteQty` | `qty` / `filled_qty` / `avg_fill_price = cummulativeQuoteQty / executedQty` when executed > 0 |
| `price` (LIMIT only, > 0) | `limit_price` |
| `type` containing `LIMIT` | `OrderType.LIMIT`; otherwise `MARKET` |
| `side` | `Side` |
| `status` | see the status table |
| `myTrades[].id` | `Fill.fill_id = "<symbol>:<id>"` |
| `myTrades[].orderId` | looked up to `clientOrderId`, then to the core id when this home handed the order over |
| `myTrades[].isBuyer` | `Side.BUY` when true, else `SELL` |
| `myTrades[].qty` / `price` / `commission` / `commissionAsset` / `time` | `Fill.qty` / `price` / `fee` / `fee_currency` / `at` |

### Status

| Binance word | `OrderStatus` |
|---|---|
| `NEW` | `NEW` |
| `PENDING_NEW` | `PENDING` |
| `PARTIALLY_FILLED` | `PARTIALLY_FILLED` |
| `FILLED` | `FILLED` |
| `CANCELED` | `CANCELED` |
| `PENDING_CANCEL` | `UNKNOWN` (documented as unused; ambiguous, never guessed) |
| `REJECTED` | `REJECTED` |
| `EXPIRED`, `EXPIRED_IN_MATCH` | `EXPIRED` |
| anything else | `UNKNOWN` (kept visible by `open_orders`, never advanced) |

`open_orders()` keeps `PENDING`, `NEW`, `PARTIALLY_FILLED` and `UNKNOWN`, sorted by `(orderId, symbol)`.

## `newClientOrderId`

Binance's current page says only: "A unique id among open orders... Orders with the same newClientOrderID
can be accepted only when the previous one is filled, otherwise the order will be rejected." It does not
publish a character set or length. The connector uses a conservative subset of the historical rule:

- a core `client_order_id` matching `^[A-Za-z0-9_-]{1,36}$` is sent **as is**;
- any other id (spaces, `/`, Unicode, empty, > 36 chars) becomes
  `base32(sha256(client_order_id))` without padding, truncated to **32** characters. Base32 uses
  `A-Z2-7`, which is inside the conservative subset.

An id that `vth live run` makes on `binance-demo:main` has 38 characters, so it is one of the second kind.
Open orders and trades carry only the shortened id. `remember_orders` gives the connector the ids of the
orders this home handed over, and it works the shortened ones out of them with the same function: a new
process shows the core's id too. An id that this home does not know, and one that two of its orders share,
stays as Binance gives it. No symbol is polled because of `remember_orders`, so no request is added.

The mapping is deterministic, so a retry in a new process derives the same `newClientOrderId`. Binance may
accept a reused id once the earlier order is filled, so `submit()` first queries the id with
`GET /api/v3/order?origClientOrderId=...`:

- an existing order with the same symbol, side, quantity, type, price and mapped `timeInForce` is returned
  as the existing ack with `duplicate: true` and **no second write**;
- an existing order with different content is `ORDER_DUPLICATE`;
- no existing order → one `POST /api/v3/order`.

`DAY` has no Binance value; `TIF_MAP` sends it as `GTC` and the ack carries a warning. `DAY` and `GTC` are
therefore the same venue content during reconciliation.

## Fills cursor

`myTrades` requires a symbol, so the resume token holds the last trade id per symbol:

```
bn1:BTCUSDT=500,ETHUSDT=45:<64 lowercase hex>
```

The suffix is `HMAC-SHA256(payload, key)` where
`key = HMAC-SHA256(api_secret, "binance-fills-cursor-v1:<account>")`. The MAC covers the exact payload
(symbols sorted, trade ids as digits). A malformed cursor, a tampered MAC, a cursor issued for another
account or another `api_secret` is `CONNECTOR_CONFIG` with `field: "cursor"`; the same credentials in a
new process accept the cursor, so a restarted consumer resumes. The cursor contains only symbols, trade
ids and the MAC — never the key, secret or account id.

## Errors

The table is closed; only core classes are raised. `details.venue_code` holds the Binance code where one
exists and the venue `msg` is never copied. A message names the code and the fix.

| Condition | Core error |
|---|---|
| HTTP `429`, `418`, or `-1003` | `CONNECTOR_RATE_LIMITED`, exit 5, `retry_after` |
| `-1021` invalid timestamp: on a write, or twice on a read | `CONNECTOR_CONFIG`, `venue_code: -1021`, clock fix |
| the clock could not be measured (three slow time requests) | `VENUE_UNAVAILABLE`, exit 5, nothing signed was sent |
| `-1002`, `-1022`, `-2014`, `-2015`, HTTP 401 | `CONNECTOR_AUTH_FAILED` (with the key/IP/permission fix for `-2015`) |
| `-2011`, `-2013`, `-2026` on cancel or query | `ORDER_UNKNOWN`, exit 5, reconcile with `open_orders`/`fills_since` |
| `-2011` on cancel, including "already gone" | `ORDER_UNKNOWN`, **never a synthetic `CANCELED`** |
| `-2010 "Duplicate order sent."` on submit | reconcile via `GET /api/v3/order`; never a second write |
| `-2010 "This account may not place or cancel orders."` or `"This action is disabled on this account."` | `CONNECTOR_HALTED`, `reason: venue_trading_disabled` |
| `-2010` (other), `-1013` filter failure on submit | `ORDER_REJECTED`, `venue_code`, `retryable: false` |
| `-1013`/`-2010` rejection on cancel | `ORDER_REJECTED`, `venue_code`, `retryable: false` |
| HTTP 5xx, `-1000`, `-1001`, `-1006`, `-1007`, `-1008` on a **write** | `ORDER_UNKNOWN`, exit 5 (execution status unknown) |
| same codes on a **read** | `VENUE_UNAVAILABLE`, exit 5 |
| HTTP 403 (WAF) | `VENUE_UNAVAILABLE`, exit 5 |
| `-1121` invalid symbol, other request problems | `CONNECTOR_CONFIG`, `field: symbol` where applicable |
| transport error before a write is confirmed | `ORDER_UNKNOWN`; on a read, `VENUE_UNAVAILABLE` |

The connector does not map `-2010`/`-1013` to `ORDER_UNKNOWN`: Binance documents `-1013` as "the request
is rejected by the API (didn't reach the Matching Engine)" and `-2010` as a matching-engine rejection
without execution for these messages. A timeout (`-1007`) and 5xx are unknown by contrast.

## Doctor

`doctor()` returns:

- `credentials`: the key/secret were accepted (`/api/v3/account`);
- `permissions`: `canTrade` and `permissions` (an absent or empty list is unreported, not a refusal);
- `clock_skew`: measured offset, corrected on every signed call, flagged above 1000 ms;
- `ip_allowlist`: a signed read succeeded, or a hint to allowlist this machine after `-2015`;
- `host_match`: SANDBOX on a non-production host, LIVE on a production host;
- `account`: balances could be read and valued;
- `marks`: held assets with no `<asset><quote>` mark, left out of equity.

## Deltas from the card

1. **`-2011` / already-gone.** The card says "map to `OrderState` `CANCELED` if already gone"; the accepted
   plan delta and D9 say `ORDER_UNKNOWN`. The connector follows the accepted delta: a cancel that the venue
   says is gone is `ORDER_UNKNOWN`, never a state it did not observe.
2. **Permission fields.** The card names `enableReading`/`enableSpotAndTrading`. The current
   `/api/v3/account` response carries `canTrade` and `permissions`; the connector checks those.
3. **`newClientOrderId` charset.** Current docs do not publish one. The connector uses the conservative
   `[A-Za-z0-9_-]{1,36}` subset and the SHA-256/base32 digest for everything else (see above).
4. **`market_value: null`.** Core's `Position.market_value` is a non-nullable `Decimal`. An unpriced asset
   is omitted from `positions` and `equity` and reported in the `marks` warning instead of being valued by
   guess.
5. **Cost basis.** Spot balances carry no cost basis; `Position.avg_price` repeats the mark. P&L is not a
   connector concern.
6. **Extra venue filters.** `NOTIONAL.maxNotional`, `MARKET_LOT_SIZE`, `applyMinToMarket` and per-account
   filters have no slot in the normalized `Constraints`; the venue remains authoritative for them.
7. **`newOrderRespType=FULL`.** `MARKET` and `LIMIT` default to `FULL`; the connector sends it explicitly so
   the ack carries `executedQty` and `cummulativeQuoteQty`.
8. **`DAY`.** Binance has no day order; `DAY` is sent as `GTC` with an ack warning.
9. **Archived fills.** Binance eventually archives orders. If a fill's order can no longer be queried, the
   fill is still emitted and `client_order_id` falls back to the venue `orderId`; the fill is never dropped
   from the cursor stream.
10. **Signed URLs in logs.** `httpx` logs full URLs at INFO. A logger filter strips `signature=...`; without
    it the redaction test fails, and a signature is replayable inside `recvWindow`.
11. **`-2013` and `OrderNotFound`.** The card names `OrderNotFound`; the core error table is closed and has
    no such class, so `-2013` (and `-2011`/`-2026`) map to `ORDER_UNKNOWN` and the caller reconciles with
    `open_orders`/`fills_since`.

## Fixtures

`fixtures/` contains sanitized request/response pairs whose shapes follow the pinned pages:

- `server_time.json`, `exchange_info.json`, `ticker_price.json`, `book_ticker.json` — public reads;
- `account.json` — `omitZeroBalances=true`, a priced holding, a locked holding and an unpriced placeholder
  asset;
- `order_limit_new.json`, `order_market_filled.json`, `open_orders.json`, `my_trades.json`;
- `errors.json` — one entry per mapped condition (rate limit, ban, timestamp, signature, key, filter,
  rejection, trading disabled, duplicate, unknown order, archived/no-such order, unavailable, timeout,
  invalid symbol).

Every value is a placeholder; no fixture contains an API key, secret, signature, account number, email or
real balance. Tests replay them through `httpx.MockTransport`; `BinanceMock` verifies the key header, the
HMAC signature, the timestamp window, the lot/tick filters and the duplicate-id rule like the venue does.

## Verification

```bash
make check                                       # network-free, including this venue's contract case
pytest -q tests/python/test_venue_halves.py -k binance
pytest -q tests/python/test_binance_demo.py
pytest -q tests/python/test_binance_clock.py      # the clock, -1021 and one send per order
vth connectors show binance-sandbox --json | jq -e '.data.fields'
```

`VT_TEST_NETWORK=1 pytest -m network -q tests/python/test_venue_halves.py -k binance` is opt-in
and calls only the public testnet `GET /api/v3/time` and
`GET /api/v3/exchangeInfo?symbol=BTCUSDT`; it needs no credentials and is excluded from `make check`.
