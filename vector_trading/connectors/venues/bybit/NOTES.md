# bybit notes

Bybit v5 **spot** on **demo trading** only (the core connector `bybit-sandbox`). The `LIVE`
connector, `bybit`, is an external package (`KNOWN_LIVE`). No key, secret, signature or account number appears below;
fixtures use placeholders. Nothing here was tried against a Bybit host: every statement rests on
the pages listed under *Pinned source* and on the fixtures adapted from them.

## Base URLs

| Environment | REST base | Marker header |
|---|---|---|
| `SANDBOX` (demo trading) | `https://api-demo.bybit.com` | none |
| `LIVE` (external half) | `https://api.bybit.com` | none |

The *Demo Trading Service* page says: "Mainnet Demo Trading URL: Rest API:
https://api-demo.bybit.com" and "When you create the key from demo trading, please use above
domain to connect." The hosts differ, so no marker header is needed (`MARKERS` is empty).
`https://api-testnet.bybit.com` is a different service the page advises against for demo trading;
it is not a declared host and a `base_url` on it is refused.

How the SANDBOX half stays on the demo host:

- `HOSTS[SANDBOX]` holds only `api-demo.bybit.com`; the base class refuses any other `base_url`
  host at construction (`Connector._check_host`).
- `connect()` refuses a base URL that is not `https` on a declared host.
- Every request's URL host is checked again against `HOSTS[SANDBOX]` before it is sent.
- Every request is sent with `follow_redirects=False`, so a 3xx (even from a client built with
  `follow_redirects=True`) is never followed; on a write it is `ORDER_UNKNOWN`.
- No environment variable is read for the host or the keys.
- `LIVE` is not in `Capabilities.environments`, so `registry.resolve("bybit", LIVE)` and a LIVE
  config are refused.

## Endpoints the half calls, and demo trading

The *Demo Trading Service* page has an "Available API List". Every endpoint this half calls is in
it:

| Call | Endpoint | Row of the list |
|---|---|---|
| clock | `GET /v5/market/time` | Market: all endpoints |
| instruments | `GET /v5/market/instruments-info?category=spot` | Market: all endpoints |
| touch | `GET /v5/market/tickers?category=spot&symbol=` | Market: all endpoints |
| auth, account | `GET /v5/account/wallet-balance?accountType=UNIFIED` | Account: Get Wallet Balance |
| submit | `POST /v5/order/create` | Trade: Place Order |
| cancel | `POST /v5/order/cancel` | Trade: Cancel order |
| open orders, lookup by id | `GET /v5/order/realtime` | Trade: Get Open Orders |
| fills | `GET /v5/execution/list` | Trade: Get Trade History |

The page also says "Orders generated in demo trading keep 7 days" and "Default rate limit, not
upgradable".

## Pinned source

All pages under <https://bybit-exchange.github.io/docs/v5/>, read **2026-11-30**:

- <https://bybit-exchange.github.io/docs/v5/guide> — Integration Guidance (signing, headers,
  timestamp rule, examples, the mainnet and testnet key pages)
- <https://bybit-exchange.github.io/docs/v5/demo> — Demo Trading Service
- <https://bybit-exchange.github.io/docs/v5/order/create-order> — Place Order
- <https://bybit-exchange.github.io/docs/v5/order/cancel-order> — Cancel Order
- <https://bybit-exchange.github.io/docs/v5/order/open-order> — Get Open & Closed Orders
- <https://bybit-exchange.github.io/docs/v5/order/execution> — Get Trade History
- <https://bybit-exchange.github.io/docs/v5/account/wallet-balance> — Get Wallet Balance
- <https://bybit-exchange.github.io/docs/v5/market/instrument> — Get Instruments Info
- <https://bybit-exchange.github.io/docs/v5/market/tickers> — Get Tickers
- <https://bybit-exchange.github.io/docs/v5/market/time> — Get Bybit Server Time
- <https://bybit-exchange.github.io/docs/v5/enum> — Enums (`orderStatus`, `rejectReason`)
- <https://bybit-exchange.github.io/docs/v5/error> — Error Codes
- <https://bybit-exchange.github.io/docs/v5/rate-limit> — Rate Limit Rules

No SDK is used.

## Signing scheme

Private request headers: `X-BAPI-API-KEY`, `X-BAPI-TIMESTAMP` (milliseconds),
`X-BAPI-RECV-WINDOW` (`5000`) and `X-BAPI-SIGN`.

`X-BAPI-SIGN = hex(HMAC-SHA256(secret, timestamp + api_key + recv_window + payload))`, lowercase,
where `payload` is the query string for GET and the JSON body for POST. The half builds the query
string once (`urlencode`) and sends exactly that string; it serializes the JSON body once (compact,
`ensure_ascii`) and sends exactly those bytes. The signature is computed over the same text that
goes on the wire, and the mock verifies it against the raw query or body it received.

The guide gives GET and POST examples with the pre-sign string and a signature, but not the secret
behind the signature, so it is not a complete vector. The tests check the documented pre-sign
strings exactly and check `sign()` against values computed independently of this code with
`openssl dgst -sha256 -hmac secret`; they are labelled as such, not as documentation vectors.

Timestamp: the guide's rule is `server_time - recv_window <= timestamp < server_time + 1000`. The
half measures `GET /v5/market/time` (`timeNano`, else `timeSecond`), refreshes it every 30
minutes, applies the offset to signed timestamps and re-measures after `10002`. `doctor()` reports
the skew.

## Auth steps

One `credentials` step: `api_key` (text), `api_secret` (secret). `auth()` verifies with a signed
wallet read. Bybit does not report the key's permissions on the endpoints
this half calls, so `doctor()` proves Read only and reports Trade as not proven.

### Key text for both environments

The `LIVE` half carries this descriptor unchanged, so the key help, the auth step, the description,
the capability notes and the error messages name the key of each environment and never say `LIVE`
is not served. No code picks a message by environment; each string is true for both. They rest on
these sentences, read **2026-11-30**:

- *Demo Trading Service*, "Create API Key": "You need to log in to your mainnet account; Switch to
  Demo Trading, please note it is an independent account for demo trading only, and it has its own
  user ID; Hover the mouse on user avatar, then click "API" to generate api key and secret". This
  is the `SANDBOX` key.
- *Demo Trading Service*, "Tips": "Please note that demo trading is an isolated module. When you
  create the key from demo trading, please use above domain to connect." (`api-demo.bybit.com`).
- *Integration Guidance*, "Authentication": "Please visit Bybit's testnet or mainnet to generate an
  API key", the mainnet link being <https://www.bybit.com/app/user/api-management>, and "Mainnet
  (both endpoints are available): https://api.bybit.com https://api.bytick.com". This is the
  `LIVE` key; the half declares only `api.bybit.com`. The key help names that page, the one link in
  the text.
- *Error Codes*: "10003 API key is invalid. Check whether the key and domain are matched, there
  are 4 env: mainnet, testnet, mainnet-demo, testnet-demo". So the help says to use each key only
  with its own environment. No page says which other host refuses a key, so no text claims it.
- *Error Codes*: "10028 The API can only be accessed by unified account users." and "100028 The
  API cannot be accessed by unified account users." The half always reads
  `accountType=UNIFIED`, so the account-type message says it needs a unified account in both
  environments.

## Orders

`POST /v5/order/create`, keys in this order:

```json
{"category":"spot","symbol":"BTCUSDT","side":"Buy","orderType":"Limit","qty":"0.005",
 "price":"1000","timeInForce":"GTC","orderLinkId":"<orderLinkId>","isLeverage":0,
 "orderFilter":"Order"}
```

- Every number is a plain decimal string from `Decimal` (`format(normalize(), "f")`); no float.
- **Market orders**: the Place Order page says that for spot market orders `qty` of a **Buy** is
  in the quote coin by default and of a Sell in the base coin, and that `marketUnit` (`baseCoin` /
  `quoteCoin`) selects the unit. Core `qty` is always base, so a MARKET order always sends
  `"marketUnit":"baseCoin"` with no `price`. The page says market orders are IOC; the half sends
  `"timeInForce":"IOC"` and refuses MARKET with FOK.
- LIMIT: GTC, IOC and FOK map to themselves; DAY has no Bybit word and is sent as GTC with a
  warning on the ack.
- `isLeverage: 0` keeps it a cash spot order; `orderFilter: "Order"` keeps it a plain order.
- `reduce_only` is refused (no spot meaning).
- `orderLinkId`: the page limits it to 36 characters of letters, digits, `-` and `_`. The rule
  (`wire.order_link_id` and `wire.client_order_id_of`; `<connector>` is the account's connector id):
  - a core `client_order_id` that fits and reads back as itself is sent unchanged;
  - else an id that starts with `<connector>-` is sent as `_` and the rest, when that fits.
    `bybit-sandbox-main-1796774400-BTCUSDT-1` (39) goes as `_main-1796774400-BTCUSDT-1` (26);
  - any other id is refused locally with `ORDER_CONSTRAINT` before a request. It is never hashed
    or cut.
  - `client_order_id_of` reads a link back: one that starts with `_` and gives more than 36
    characters once `<connector>-` replaces the `_` is that longer id; any other link is the id
    itself. So any process names the order by its core id from the link alone, and no two ids
    share a link.
- The create answer is asynchronous ("the order is accepted"), so the ack status is `PENDING`.
  The answer must echo `orderId` and the same `orderLinkId`; otherwise it is `ORDER_UNKNOWN`.

**Once only.** Before a create, the half looks the id up (`GET /v5/order/realtime?orderLinkId=`).
A found order is reconciled: same content → `duplicate=True`, different content →
`DuplicateOrder`. Right after that lookup, with no await in between, the id is checked again and
then held, and it stays held while the create is in flight. A concurrent `submit` of the same id
raises `ORDER_UNKNOWN` and sends nothing. The hold is released only by a clear answer: an accepted
create (later calls replay its ack) or a documented refusal (`OrderRejected`, `RateLimited`,
`AccountHalted`, an auth or config error), which leaves the id free to be sent again. Every other
exit keeps the id held, and later calls for it raise `ORDER_UNKNOWN` without sending. These exits
are: an unclear answer (transport error, timeout, redirect, HTTP error without a documented code,
an unreadable body, a code not in the error table, a documented timeout/unavailable code, a missing
echo), a cancelled call, or an unexpected exception. A duplicate answer (`170141`, `110072`) is
reconciled by a lookup; if the order is not visible it is `ORDER_UNKNOWN`. Nothing retries a
write. The hold lives in one connector instance; across processes the core send journal (Spec 33
section 5.6) hands an id to a connector once.

Constraints: `tick_size = priceFilter.tickSize`, `step_size = lotSizeFilter.basePrecision`,
`min_qty = lotSizeFilter.minOrderQty`, `min_notional = lotSizeFilter.minOrderAmt`, `max_qty` = the
smallest positive of `maxLimitOrderQty`, `maxMarketOrderQty` and `maxOrderQty`. The instruments
page marks `minOrderQty` and `maxOrderQty` as deprecated for spot (the venue checks `minOrderAmt`
and the per-type maxima); the half still reads them as the issue asks and adds the others. Only
`status = Trading` rows are listed; a row missing a filter or with a zero tick or step is dropped.

## Cancel

`POST /v5/order/cancel` `{"category":"spot","symbol":<symbol>,"orderLinkId":<orderLinkId>}`.
The symbol comes from the order seen in this process or from the open orders, whose links are read
back to core ids (`client_order_id_of`). The answer must echo the `orderLinkId`. `170213` / `110001` (order does not exist) and every unclear answer are
`ORDER_UNKNOWN`: the order may be filled or never placed, and the caller reconciles.

## Status map

`orderStatus` from the Enums page, exact spelling only:

| Bybit | Core |
|---|---|
| `New` | `NEW` |
| `PartiallyFilled` | `PARTIALLY_FILLED` |
| `Untriggered` | `PENDING` |
| `Triggered` | `NEW` |
| `Rejected` | `REJECTED` |
| `PartiallyFilledCanceled` | `CANCELED` |
| `Filled` | `FILLED` |
| `Cancelled` | `CANCELED` |
| `Deactivated` | `CANCELED` |

Any other value, another spelling, a missing or a non-string value is `UNKNOWN`. A market row
sized in the quote coin (`marketUnit = quoteCoin`, placed outside this half) cannot be compared
with a base quantity, so it is read with `qty = cumExecQty` and status `UNKNOWN`.
`rejectReason` is kept only as a sanitized token (letters, digits, `_.:-`, at most 64);
`EC_NoError` is none.

## Errors

`retCode` from the Error Codes page; `retMsg` is never copied into an error (it can echo request
values). Success is HTTP 200 **and** an integer `retCode` of `0`.

| Kind | Codes | Core error |
|---|---|---|
| rate limit | 429, 10006, 10018, 170005, 170222 | `RateLimited` (1 s unless `Retry-After`) |
| gateway 403, no code | — | `RateLimited` 600 s on a read (the Rate Limit page: an IP ban of at least 10 minutes); `ORDER_UNKNOWN` on a write |
| clock | -1, 10002 | `ConnectorConfigError`, clock re-measured |
| key, signature | -2015, 10003, 10004, 10007, 33004 | `AuthFailed` |
| IP allowlist | 10010 | `AuthFailed` |
| permission | 10005 | `AuthFailed` |
| account restricted | 10008, 10009, 10024, 10027, 110066, 110124, 170219, 170241 | `AccountHalted` |
| unavailable, timeout | 10000, 10016, 110079, 170001, 170007, 170032, 170035, 170146, 170147, 170149, 170150, 170191, 170212, 170234 | read: `VenueUnavailable`; write: `ORDER_UNKNOWN` |
| duplicate id | 110072, 170141 | reconciled by lookup (see *Once only*) |
| order gone | 110001, 110008, 110010, 170139, 170142, 170143, 170190, 170213 | `ORDER_UNKNOWN` |
| balance | 110004, 110007, 110012, 170033, 170131 | submit: `OrderRejected` |
| symbol closed | 110134, 170151, 170157, 170159, 170209 | submit: `OrderRejected` |
| order rule (qty, price, amount) | see `ERROR_TABLE` | submit: `OrderRejected` |
| parameter | 10001, 10017, 170105, 170115, 170116, 170117, 170130 | submit/cancel: `OrderRejected` |
| symbol | 10029, 170121 | submit/cancel: `OrderRejected`; read: `ConnectorConfigError` |
| account type | 10028, 100028 | `ConnectorConfigError` (the half needs a unified account, `SANDBOX` and `LIVE`) |

Any code not in the table is `ORDER_UNKNOWN` on a write and `VenueUnavailable` on a read.

## Account

`GET /v5/account/wallet-balance?accountType=UNIFIED`, the `UNIFIED` row:

- `equity` = `totalEquity` (USD).
- `cash` = the sum over USDT and USDC of `walletBalance - spotBorrow` (counted 1:1 as USD).
- `buying_power` = cash minus their `locked`, floored at 0. It is an approximation: the borrow
  quota endpoint is not called.
- every other coin with a non-zero `walletBalance` is a position marked by its `usdValue`; a coin
  without a readable `usdValue` has no mark and adds a warning (`last_account_warnings`).

## Touch

`quote()` reads `GET /v5/market/tickers?category=spot&symbol=<symbol>` (public, unsigned) and maps
`bid1Price`, `bid1Size`, `ask1Price`, `ask1Size`. The response envelope's `time` becomes
`Quote.at`, not the caller's reading, so a stale answer is visible to the executor. An empty price
or size is `None`. The SANDBOX half declares `supports_quote = true`.

## Fills cursor

`GET /v5/execution/list?category=spot` is newest first, pages with `nextPageCursor`, answers at
most 7 days per query (`endTime - startTime <= 7 days`) and, without times, the last 7 days.

- Cursor: `bybit1:<execTime>:<execId>`, the position after the last fill returned. Fills are
  ordered by `(execTime, execId)` and de-duplicated on that key.
- No cursor: the default window (the last 7 days); older fills are not read.
- With a cursor at T: windows `[T, T + 7d - 1]`, then the next, are read until one holds a fill
  after the cursor or a window reaches the venue's clock (at most 120 windows).
- A page holds at most `fills_page_size` fills (option, 1–100, default 100); a page with no fills
  echoes the input cursor.
- `execFee` keeps its sign (a negative fee is a rebate); `feeCurrency` is required. The Get Trade
  History page says the spot fee coin depends on maker/taker and side, so it is read, never
  assumed.
- `nextPageCursor` is sent back as received and URL-encoded once by the query builder; the
  signature covers that encoded string.

## Fixtures

Every file in `fixtures/` has a `source` field naming the page and what was adapted:

- `time.json`, `tickers.json`: the page examples, unchanged.
- `instruments.json`: the spot BTCUSDT example row unchanged; ETHUSDT and two malformed rows
  added.
- `wallet_balance.json`, `place_order.json`, `cancel_order.json`, `open_orders.json`,
  `executions.json`: shapes from the page examples with spot values (the examples are linear or
  hold zero balances).
- `errors.json`: the envelope shape with codes and messages from the Error Codes page.

## Not confirmed by the documentation

- Whether `nextPageCursor` must be sent back decoded or as received; the half sends it as
  received.
- Demo-trading behaviour beyond the endpoint list (matching, fees, restarts): no demo request was
  made.
- How long the venue keeps honouring the deprecated `minOrderQty` / `maxOrderQty`.
- Whether the guide's example signatures match the documented pre-sign strings (the secret is
  not given).
- Whether a key has Trade permission before the first order.
- The Get Open & Closed Orders page says that after a Bybit service restart closed orders are found
  only in order history, which this half does not read; such an order's lookup answers not found
  and its cancel is `ORDER_UNKNOWN`.
