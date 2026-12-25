# DNSE OpenAPI notes

No secrets, no account numbers, no real email. Every placeholder here is obvious on purpose.

## Base URLs

| Environment | Host | Source |
|---|---|---|
| SANDBOX | `https://sb-openapi.dnse.com.vn` | [DNSE's sandbox guide](https://developers.dnse.com.vn/docs/guide/sandbox/), read on 2026-12-23 |
| SANDBOX WebSocket (not used yet) | `wss://ws-sb-openapi.dnse.com.vn` | the same guide |
| LIVE | `https://openapi.dnse.com.vn` | the vendor SDK's `DNSEClient` default and the examples |

The pinned document names another sandbox host in `servers[0].url`, `openapi-uat.dnse.com.vn`. It
accepts no connection and is not a host of this connector: the guide is the source.

`hosts` declares both REST host sets (`SANDBOX: (sb-openapi.dnse.com.vn,)`,
`LIVE: (openapi.dnse.com.vn,)`) and `base_urls` supplies the two defaults. The hosts are
distinct, so `sandbox_headers` is empty: DNSE needs no marker. The constructor refuses a
`base_url` outside `hosts[environment]` (`CONNECTOR_CONFIG`, `field: base_url`); a `SANDBOX`
config resolving to `openapi.dnse.com.vn` and a `LIVE` config resolving to the sandbox host are both
refused, and so is the old UAT host in either. Every request header is built through
`Connector.request_headers()`, which also writes the markers last for a venue that shares its hosts
(Spec 33 C13). There is no separate production path prefix.

An account never stores a base URL, so an account added before the host changed uses the new host
on its next call, with nothing to migrate. A `ConnectorConfig` built with the old host is refused
with an error that names the new one; remove its `base_url`.

This connector opens no WebSocket (`supports_stream` is `False`): order states and fills are read
over REST. `demo_guard.DEMO_STREAM_ENDPOINTS` already fixes the one WebSocket host a later stream
may use, checked by the same rules as REST.

## Pinned source

| Item | Value |
|---|---|
| Repository | `https://github.com/dnse-tech/openapi-sdk` |
| Commit | `aa55a5117de2534707bca6165b6738e1cc6fc6a4` (2026-10-05) |
| OpenAPI document | `spec/dnse-openapi-2026-09-15.yaml` |
| OpenAPI SHA-256 | `95f697391537ab01cb5850dc9c3c63951e29b1867d98a3b72ccd6e788df5b82a` |
| Python SDK client | `python/dnse/api/client.py`, SHA-256 `5d17f502b98619b434f9d7d49f86f56978b1f6d54a79439147717aef14159769` |
| Python signing helper | `python/dnse/api/common.py`, SHA-256 `0af0e3767c8fe3ec7b572da9f0d9fc3eda2bdd370e2475d13356c13179a09314` |
| `version` header | `2026-07-23` (the document's example and the SDK's `DEFAULT_API_VERSION`) |

The SDK is **not** vendored: the two rules below were read from it and reimplemented with
`hmac`, `hashlib` and `httpx`.

## Signing scheme

Every request carries `X-API-Key`, `X-Aux-Date`, `X-Signature` and `version`. Order writes add
`trading-token`.

1. `X-Aux-Date` is an RFC 1123 GMT date: `Wed, 18 Mar 2026 16:14:37 GMT`. The clock is the
   injected connector clock, so a skewed machine is visible in `doctor()`.
2. `nonce` is 32 lowercase hex characters from `uuid.uuid4().hex`.
3. The signing string is exactly:

   ```
   (request-target): <method lowercase> <path without query string>
   x-aux-date: <the same date value>
   nonce: <the nonce>
   ```

   The query string, the body and `X-API-Key` are not signed. The SDK's `build_signature` uses
   the lowercase date header name in the second line and appends the nonce line only when a
   nonce is sent.
4. `signature = urlquote(base64(hmac_sha256(api_secret, signing_string)), safe="")` — the base64
   is percent-encoded, so `+`, `/` and `=` become `%2B`, `%2F`, `%3D`.
5. The header is assembled without spaces inside the fields:

   ```
   Signature keyId="<api_key>",algorithm="hmac-sha256",headers="(request-target) x-aux-date",signature="<encoded>",nonce="<nonce>"
   ```

The pinned document requires `X-Aux-Date`. The SDK's `get_date_header_name()` defaults to `Date`
unless `DATE_HEADER` is set; the document is authoritative here, and the signature rule is
identical with `x-aux-date` in both the header name and the signing string.

### The guide against the pinned document

DNSE's [authentication guide](https://developers.dnse.com.vn/docs/guide/intro/authentication/),
read on 2026-12-23, describes the same scheme: HMAC-SHA256 over request target, date and nonce,
base64, then percent-encoded. It differs from the pinned document in these points. The code follows
the pinned document, and the sandbox took it: the live test of 2026-12-23 signed in with it.

| Point | Guide | Pinned document and this code |
|---|---|---|
| Date header, and its line in the signing string | `Date`, "or a header name configured separately" | `X-Aux-Date` |
| Date value | `Fri, 15 May 2026 07:11:30 +0000` | the same instant ending in `GMT` |
| `version` in the samples | `2026-05-07` | `2026-07-23` |
| Trading-token path in the sample | `/openapi/registration/trading-token` | `/registration/trading-token` |
| Trading-token field of the answer | `trading-token` | `tradingToken` |

If a sign-in starts to fail, look here first: a refused signature points at the date header,
and `DNSE returned no trading token` at the last row.

## Auth steps

1. `credentials` — `api_key` (text), `api_secret` (secret). The connector signs
   `GET /accounts`; a 401/403 is `AuthFailed`. It reads the sub-account id (`accounts[].id`)
   and uses the `account_no` option when set.
2. `otp` — `otp_type` (select: `email_otp`, `smart_otp`) and `passcode` (optional six-digit
   `otp`). This is the only place the second-factor requests happen:
   - `otp_type=email_otp` with no `passcode` is the explicit send action:
     `POST /registration/send-email-otp`. The same step is returned with a hint.
   - A submitted `passcode` calls `POST /registration/trading-token` with
     `{"otpType": "email_otp" | "smart_otp", "passcode": "..."}`.
   - `smart_otp` without a passcode is `CONNECTOR_CONFIG` (`field: passcode`); no OTP is sent.
   - The response's `tradingToken` is a **session** value with `expires_at = now + 8 h`. The service
     stores it (below).
3. `complete` — the token is live. There is no human-free renewal: `refresh()` returns `False`.

**The stored token** (Spec 33 section 5.1). `export_session` hands the token, its expiry, the SHA-256 of
the API key it was minted for and the OTP method to the service, which keeps them in the encrypted
account document. `restore_session` gives them to the connector of the next process. It takes a token
only while it is live, for at most 8 hours ahead, and only for the same API key; anything else drops
the token and the next call asks for the `otp` step. A token DNSE refuses is deleted. There is no
sign-out call at DNSE: removing the account, or sending new credentials to `auth`, deletes the stored
token here, and DNSE's own copy ends after 8 hours. The code itself is never stored.

Expiry: the next `account`, `submit`, `cancel`, `open_orders` or `fills_since` raises
`AuthRequired` whose `details.step` is the `otp` descriptor (a challenge with a two-minute
local window).

**How long a code lasts.** DNSE's [FAQ](https://developers.dnse.com.vn/docs/guide/faq/), read on
2026-12-25: an email OTP 2 minutes, a smart OTP 30 seconds. The window of the `otp` step is the 2
minutes (`CHALLENGE_TTL`), counted anew when the email is asked for. The 30 seconds run from the
moment the DNSE app shows the code, which this connector cannot see: DNSE refuses a late one, and the
step then takes the next code.

The connector never sends an email OTP on its own, and `connect()`, `account()`, `instruments()`,
`constraints()` and `doctor()` never call either registration endpoint.

`send-email-otp` works only for accounts whose second factor is Email OTP. `POST
/registration/trading-token` answers HTTP 400 with code `OA-100` and the message `Invalid input:
otpType is not registered for this account`; that becomes `AuthFailed` with
`details.field = "otp_type"`, and `doctor()` reports it. `doctor()` reports `otp_method` and
`clock_skew` as not checked (`ok: false`, detail starting `not checked:`) until a token has been
minted or a DNSE `Date` header has been seen; green always has evidence behind it.

## Endpoints used

| Operation | Request |
|---|---|
| Accounts | `GET /accounts` |
| Cash | `GET /accounts/{accountNo}/balances` |
| Positions | `GET /accounts/{accountNo}/positions?marketType=STOCK` |
| Buying power | `GET /accounts/{accountNo}/ppse?marketType=STOCK&symbol=…&price=…&loanPackageId=…` |
| Loan packages | `GET /accounts/{accountNo}/loan-packages?marketType=STOCK&symbol=…` |
| Instruments | `GET /market/instruments?securityGroupId=ST&limit=100&page=N` |
| Trading rules | `GET /price/{symbol}/secdef?boardId=G1` |
| Touch (bid/ask) | `GET /price/{symbol}/quotes/latest?boardId=G1` |
| Order book | `GET /accounts/{accountNo}/orders?marketType=STOCK&orderCategory=NORMAL&pageIndex=N&pageSize=…` |
| Order detail | `GET /accounts/{accountNo}/orders/{orderId}?marketType=STOCK&orderCategory=NORMAL` |
| Executions | `GET /accounts/{accountNo}/executions/{orderId}?marketType=STOCK&orderCategory=NORMAL` |
| Send email OTP | `POST /registration/send-email-otp` |
| Trading token | `POST /registration/trading-token` |
| Submit | `POST /accounts/{accountNo}/orders?marketType=STOCK&orderCategory=NORMAL` |
| Cancel | `DELETE /accounts/{accountNo}/orders/{orderId}?marketType=STOCK&orderCategory=NORMAL` |

This card ships the `STOCK` market type only. `DERIVATIVE` (VN30 futures) and `BOND` are a later
card; no endpoint or field for them is used here.

## The sandbox's own behaviour

Seen in the live test of 2026-12-23. These rules read the connector's environment and hold on
`SANDBOX` only; on `LIVE` each of these answers stays the error it was.

| The sandbox | This connector, on `SANDBOX` only |
|---|---|
| `GET /market/instruments` answers 404 | no market data: tick and lot are those of the shipped profiles `vn_stock_hose`, `vn_stock_hnx` and `vn_stock_upcom`, the coarsest of the three (100 VND, 100 shares), because the exchange is unknown (`market: "unknown"`, no `max_qty`). A symbol must have the shape of a stock: three capitals or digits. `instruments()` is an error that says so, never an empty list |
| `GET /price/{symbol}/secdef` answers 404 | no price band: the order check says `price band not checked: the sandbox has no market data` and goes on; DNSE decides on the price |
| `GET /accounts/{accountNo}/executions/{orderId}` answers 404 | the fill is built from the order detail (below) |
| `GET /accounts/{accountNo}/positions` lists its rows under `deals` | read like `positions` (on `LIVE` too, below) |

- Only an exact 404 of these three reads counts, whatever its body holds. A 404 of any other read, a
  5xx, a 429 or a timeout keeps its error, and so does a 404 of the touch
  (`/price/{symbol}/quotes/latest`): an execution that needs a quote refuses.
- Without market data a LIMIT order, BUY or SELL, is valued at its own price, so the caps are computed
  from it; a SELL can fill higher. A MARKET order is refused (`details.reason: no_market_data`).
- **Holdings.** Rows are read from `positions` or `deals`. Neither name, a value that is not a list,
  rows under both, or a row whose quantity or price is missing, not a number, `NaN` or infinite is an
  error, never an empty list or a guessed number. The `LIVE` half reads both names too, but **no one has
  seen a production answer**: the pinned document names `positions`, the sandbox sent `deals`.
- **A fill from the order.** `fillQuantity` at `averagePrice`, once the order is final (`Filled`,
  canceled or expired after a partial fill). An order that is still filling shows its filled quantity
  in `open_orders` and gives no fill yet, because a fill id must not change its quantity. The fill
  carries `source: "order"`; without a price in the answer its price is `null`, "unknown". The fee is
  computed from `feeRate` as for an execution. A `fillQuantity` above the order's quantity, another
  order's id or a value that is not a number is an error.

From the sandbox guide:

- The OTP is simulated: no code is sent, either `otp_type` is taken, and the guide publishes the one
  passcode that works. The person types it like any other code; no code, default or hint here fills
  it in. The trading token lives 8 hours, as in production.
- An order goes `PendingNew`, `New`, `PartiallyFilled`, `Filled` by itself, so a cancel can come after
  the fill. That answer is normal and is shown as it is: `ORDER_UNKNOWN` with "is FILLED at DNSE, not
  cancelable" when the read before the cancel sees the fill, else DNSE's own refusal, with its code
  in the message and its text in `details.venue_message`.
- The guide does not describe a cancel, the trading hours or the fill price. DNSE may reset sandbox data.
- Sandbox accounts, balances and loan packages are not the production ones, and neither side's keys
  work on the other.

## Touch

`quote()` reads `GET /price/{symbol}/quotes/latest?boardId=G1`: the pinned document's
*Dữ liệu bid/ask gần nhất* ("latest bid/ask"), a market-depth snapshot. `bid` and `offer` are
arrays of `{price, quantity}` levels; the touch is the **highest bid** and the **lowest offer**
with the quantity at that level. The array order is not trusted, and a malformed level makes the
whole side unusable (`None`) rather than letting a skipped level hide the true best.

- It is a **signed** market-data read: it needs `X-API-Key`, `X-Aux-Date` and `X-Signature` but
  not the 8-hour trading token, so it works while the OTP step is pending, like `instruments()`.
- Prices are **thousands of VND** (`24.55` = 24,550 VND), like `secdef` and unlike orders and
  positions. `wire.parse_quote` multiplies by `MARKET_DATA_PRICE_SCALE` (1000); sizes are shares
  and are not scaled.
- `time` is `YYYY-MM-DD HH:mm:ss.SSS` **GMT+7**; it becomes `Quote.at` in UTC. The caller's `at`
  is only the fallback when the row carries no time.
- A missing `bid` or `offer` side is `None` ("no book"); a published zero or inverted price is
  returned unchanged and refused by the executor as `EXEC_NO_QUOTE`. Nothing is repaired and no
  last-trade price is invented: `/price/{symbol}/trades/latest` is a trade, not a touch.

This endpoint is in the pinned document but was not used by CNX-02b, so its table above and this
section are the record of the touch source. The core `SANDBOX` half declares
`Capabilities.supports_quote = true` for it; the external `LIVE` half declares it in its own card
(CNX-05), and until then a LIVE account refuses with `EXEC_NO_QUOTE`.

## Order types

`capabilities.order_types` is `("LIMIT",)` and `tifs` is `("DAY",)`. The document also accepts
`MOK/MAK/MTL` (market), `ATO/ATC` (session) and `PLO` (after-hours). Those are not a plain core
`MARKET` order: their remainder, price protection and auction rules differ by board and session,
so mapping one of them to `MARKET` would promise semantics the venue does not give. This
connector therefore sends `orderType: "LO"` only and refuses another type locally with
`ORDER_CONSTRAINT` before any write.

Submit body (the document's `NORMAL - STOCK` example):

```json
{"symbol": "ACB", "side": "NB", "orderType": "LO", "quantity": 100,
 "price": 1000000, "loanPackageId": 5757}
```

`side` is `NB` (buy) / `NS` (sell). `loanPackageId` is mandatory; the connector takes the
symbol's cash package (`initialRate == 1`) or the account option `loan_package_id`, and refuses
with `CONNECTOR_CONFIG` (`field: loan_package_id`) when neither exists.

## Constraints and the price band

The pinned document publishes **no** tick, lot, minimum or maximum per instrument:
`/market/instruments` carries identity only and `/price/{symbol}/secdef` carries the band. So:

| Rule | Value | Basis |
|---|---|---|
| Round lot / `step_size` | 100 shares | exchange round-lot board (`G1`) |
| `min_qty` | 100 shares | one round lot |
| `tick_size` | 100 VND | coarsest step; a multiple is valid at every HOSE/HNX/UPCoM price |
| HOSE `max_qty` | 500,000 shares | HOSE per-order cap |
| HNX/UPCoM `max_qty` | 0 (no local cap) | not in the pinned document; the venue enforces it |
| `min_notional` | 0 | no documented minimum value |

Consequence, recorded as a delta: the local tick check is **conservative**. A HOSE price below
50,000 VND is valid at a 10 or 50 VND step but is refused locally unless it is a multiple of
100 VND. That never sends an off-tick price; the venue would accept some prices we refuse.

The band comes from the `G1` row of `secdef`:

- `basicPrice` → reference, `ceilingPrice` → ceiling, `floorPrice` → floor; all three are in
  **thousands of VND** and are multiplied by 1000. Example: `basicPrice: 94.1` → 94,100 VND.
- A limit price outside `[floor, ceiling]` is `ORDER_REJECTED` with `details.floor`,
  `details.ceiling` and `details.reference` (VND strings), **before** the POST. Nothing is sent.
- `securityStatus: HALT` or `symbolTradingSanctionStatusCode` in `{SUS, DTL}` is `AccountHalted`
  (`reason: symbol_halted`) before the POST.
- No `G1` row or a row without the three prices means the band is unavailable: the connector
  does not guess one and lets the venue decide.

## Units

| Endpoint group | Unit |
|---|---|
| `/price/{symbol}/secdef` | thousands of VND (`94.1` = 94,100 VND) |
| `/price/{symbol}/quotes/latest` | thousands of VND for `bid[].price` / `offer[].price`; `quantity` is shares |
| orders, executions, `ppse`, balances, positions | VND |
| `/market/instruments` | no prices |

The `/positions/{positionId}` STOCK example in the pinned document shows `costPrice: 28000`,
`marketPrice: 25200`, confirming positions speak VND while `secdef` speaks thousands.

## Field mapping

| Venue field | Normalized field |
|---|---|
| `accounts[].id` | sub-account (`account_no` option, else the first) |
| `stock.availableCash` | `AccountSnapshot.cash` |
| `stock.totalCash` | equity part: `totalCash + Σ market_value - totalDebt` |
| `stock.totalDebt` | subtracted from equity |
| `ppse.pp0Buy` | `AccountSnapshot.buying_power` |
| `positions[].openQuantity` or `deals[].openQuantity` (negative for `side: NS`) | `Position.qty` |
| `positions[].costPrice` | `Position.avg_price` |
| `positions[].marketPrice` | `Position.market_price` (null when 0/absent) |
| `openQuantity × marketPrice` | `Position.market_value` (null when the mark is unknown) |
| `symbol`, `marketId` (`STO`/`STX`/`UPX`) | `Instrument.symbol`, `.market` (`hose`/`hnx`/`upcom`) |
| `securityGroupId == "ST"` | only cash stocks are accepted |
| order `side` `NB`/`NS` | `BUY`/`SELL` |
| order `quantity`, `price` | `OrderRequest.qty`, `.limit_price` (integers in VND) |
| `quotes[].bid[].price`, `quotes[].offer[].price` | `Quote.bid`, `Quote.ask` (best level, ×1000 to VND) |
| `quotes[].bid[].quantity`, `quotes[].offer[].quantity` | `Quote.bid_size`, `Quote.ask_size` (at the best level) |
| `quotes[].time` (GMT+7) | `Quote.at` (UTC) |
| `orderStatus` | `OrderStatus` (see below) |
| `orderType` | `LO`/`PLO` → `LIMIT`; `MOK`/`MAK`/`MTL` → `MARKET`; anything else keeps `LIMIT` and puts the raw word in `reject_reason` |
| `executions[].reports[].lastQuantity/lastPrice/fillQuantity/feeRate` | `Fill` |
| `executions[].reports[].modifiedDate` | `Fill.at` (UTC) |
| order detail `fillQuantity`, `averagePrice`, `feeRate`, `modifiedDate` (`SANDBOX`, no executions) | `Fill` with `source: "order"` |

An unknown `orderType` is not silently treated as a member of the closed core vocabulary: it
keeps `LIMIT` as the safe normalized value and the raw word is visible in `reject_reason`.

Status words: `Pending`/`PendingNew` → `PENDING`, `New` → `NEW`, `PartiallyFilled` →
`PARTIALLY_FILLED`, `Filled` → `FILLED`, `Canceled`/`Cancelled` → `CANCELED`, `Rejected` →
`REJECTED`, `Expired`/`DoneForDay` → `EXPIRED`. `PendingReplace` and `PendingCancel` are
`UNKNOWN` and stay visible in `open_orders` for reconciliation; an unrecognized word is
`UNKNOWN` too, never guessed into `FILLED` or `CANCELED`.

A fill id is `<venue order id>-<cumulative fillQuantity>`, because the execution reports identify
a fill only by the cumulative quantity it brought the order to. The fills cursor is
`dnse1|<UTC timestamp with microseconds>Z|<fill id>`; it is strictly-after and echoed unchanged
on an empty page. It is not a venue cursor.

## Buying power

`/ppse` requires a symbol, a price and a `loanPackageId`, so `account()` asks for the configured
`buying_power_symbol` (default `HPG`) at that symbol's reference price with its cash package. The
number is the account's `pp0Buy`; this is a documented simplification, not a per-symbol maximum.
Override it with the account options `buying_power_symbol` and `loan_package_id`. On a sandbox without
market data there is no reference price, so the request names 23,000 VND, the price of the pinned
document's own example; only `pp0Buy`, an amount, is read.

## Errors

The error body is `{"status", "code", "message"}`. Mapping:

| Venue signal | Core error |
|---|---|
| 429, and 403 with code `OA-401` (the daily quota), on a read, an order or a sign-in | `RateLimited`; the trading token stays and nothing is sent again ("Rate limits") |
| 401, 403 with another code or none, or a refused signature/key | `AuthFailed`; on an order `AuthRequired`, and the trading token is dropped |
| `OA-003` / other 4xx on submit | `OrderRejected`, `details.venue_code` kept, `retryable: false` |
| `OA-009` or 5xx | `VenueUnavailable` |
| `OA-100` on `trading-token` | `AuthFailed`, `details.field = otp_type` |
| 404 on a read | `ConnectorConfigError`; three reads differ on `SANDBOX` ("The sandbox's own behaviour") |
| cancel refused or an unknown/terminal order | `UnknownOrderState` |

Both venue-controlled strings (`code` and `message`) are scrubbed by one `_clean` at the response
boundary, before the log line, `map_error()` or `details` can see them. A value is copied only
when it contains no configured field value and no live trading token; otherwise it is dropped.
No signature, key, secret or token is ever in a message, log line, repr or `details`.

## Rate limits

DNSE publishes its limits, in the [rate-limit guide](https://developers.dnse.com.vn/docs/guide/ratelimits/)
and the [FAQ](https://developers.dnse.com.vn/docs/guide/faq/), both read on 2026-12-25. Each API key
has, for each endpoint, a number of requests an hour (the rate) and one for 24 hours (the quota):

| Endpoint | An hour | 24 hours |
|---|---|---|
| Place, replace or cancel an order | 50,000 | 100,000 |
| Order book, order detail | 50,000 | 100,000 |
| Balances, positions, loan packages, buying power, executions, latest quotes | 10,000 | 100,000 |
| Accounts, instruments, security definition | 1,000 | 10,000 |
| Send the email OTP, trading token | 100 | 1,000 |

The FAQ gives the order book and the order detail 100,000 an hour and 1,000,000 a day: the lower
numbers are the ones to count on.

- **Over the rate** DNSE answers HTTP 429 (`{"error": "Rate Limit Exceeded"}`); **over the quota**
  HTTP 403 with code `OA-401` and the message `Quota exceeded`. Both are `RateLimited`
  (`CONNECTOR_RATE_LIMITED`), for a read, an order and a sign-in. The key is not refused, so the
  trading token stays and no new OTP is needed.
- **An order or a cancel that meets a limit is sent once.** Nothing sends it again; the message says to
  wait and to reconcile.
- **The wait** (`details.retry_after`) is `Retry-After` first, else the epoch `X-Ratelimit-Reset`. The
  guides name `X-RateLimit-Limit`, `-Remaining` and `-Reset`, no `Retry-After` and no format of the
  reset; the pinned document's examples show an epoch. Without a usable header it is one second for a
  429. For the quota it is left out, because DNSE does not say when its 24 hours end.
- **`OA-401` has a second meaning.** The FAQ shows it, without an HTTP status, for a `version` header
  DNSE does not know. An account whose `api_version` option is wrong can therefore read as a used-up
  quota: check that option when a new key says so on its first request. A 401 with this code stays a
  refused key.
- The connector does not count its requests and has no rate limiter of its own.

## Permission requirements

- An OpenAPI key and secret per environment (sandbox and production keys differ).
- The account's second factor must be registered and must match the submission:
  `email_otp` or `smart_otp`. `OA-100` means it is not registered.
- Order entry (`POST`/`DELETE`) needs the 8-hour `trading-token`; reads do not.
- The pinned document documents no IP allowlist for API keys; `doctor()` says so instead of
  guessing.

## Fixtures

These are sanitized response shapes from the pinned document's examples, not live recordings.
Account numbers are `0000000001`/`0000000000`, names are `PLACEHOLDER …`, the trading token is
`TOKEN-PLACEHOLDER-NOT-A-SECRET`, and no signature is stored. The mock in `testing.py` verifies
the signature of every request it receives.

| File | Shape |
|---|---|
| `accounts.json` | `GET /accounts` 200 |
| `balances.json` | `GET …/balances` 200 |
| `positions.json` | `GET …/positions` 200, STOCK + DERIVATIVE + CLOSED rows |
| `ppse.json` | `GET …/ppse` 200 |
| `loan_packages.json` | `GET …/loan-packages` 200, margin + cash packages |
| `instruments.json` | `GET /market/instruments` 200, stocks + a future + an ETF |
| `secdef.json` | `GET /price/{symbol}/secdef` 200, G1 + G4 boards |
| `quotes_latest.json` | `GET /price/{symbol}/quotes/latest` 200, three bid and three offer levels with a GMT+7 `time` |
| `order.json` | `POST …/orders` 200 and the detail row |
| `execution.json` | `GET …/executions/{orderId}` 200 with one report |
| `errors.json` | 401/429/503/400/404 bodies, including `OA-100`; the 403 `OA-401` body of the rate-limit guide |

## Known limitations

- **Client ids of other processes.** DNSE's order body has no client-supplied id. The service gives
  the connector the orders this home sent, from the account's order audit (`remember_orders`), so a new
  process names and cancels them. The link is DNSE's order id; the name is used only while the order
  under that id still has the symbol, side, quantity and price that were sent. An order sent from
  elsewhere is `dnse-<venue id>` and cannot be cancelled by a client id. This holds on both
  environments.
- **An order whose answer was lost** (`find_order`). It has no DNSE id here, so it is looked for by
  content in the order book: every page of it, NORMAL STOCK orders with the symbol, side, quantity and
  price that were sent, `createdDate` not before the send, without the orders this home knows by DNSE's
  id. One is the order, two or more are `ORDER_UNKNOWN`, reason `ambiguous`. An `orderType` that is not
  known counts as LIMIT, as in every other read, because it proves no other order. The book lists the
  orders of today, and a day begins at 00:00 in UTC+7: an order sent before that is `day_over` without a
  request. Assumed, not documented: a new order is in the book within 90 s, and `createdDate` is the time
  at which DNSE took the order. An equal order that another program sent after a lost one cannot be told
  from it.
- **Hardcoded tick/lot/cap.** The pinned document publishes no per-instrument tick, lot or cap;
  the 100 VND tick, 100-share lot and 500,000-share HOSE cap are exchange-wide constants. A valid
  HOSE price below 50,000 VND on the finer 10/50 VND tick can be refused locally. Nothing off-tick
  reaches the venue, so this is a usability limit, not a money-safety one.
- **Fixture venue signs with the connector's own `sign`.** A regression that changed both sides
  identically would not be caught by the mock. `test_signing_known_answers` in
  `tests/python/test_venue_halves.py` is the independent oracle for the signing rule, and the
  fixture venue never reaches a real host.

## Documented deltas

1. `otp_type` is the descriptor field name; the request body key is the venue's `otpType`.
   Core field names must match `[a-z][a-z0-9_]*`, so the camelCase spelling cannot be the
   `FieldSpec.name`.
2. `account()`, `open_orders()` and `fills_since()` require a live trading token. The venue
   accepts those signed reads without one; this connector asks for the token first so an expired
   session surfaces as `AuthRequired` with the OTP step on the next operation, as the card
   requires. `instruments()`/`constraints()` (market data) and `doctor()` only need the key;
   `doctor()` reports token expiry as a check.
3. `refresh()` is `False`: the pinned document offers no non-interactive renewal, and an OTP is
   not a refresh.
4. The local tick/lot/max rules are the conservative exchange-wide values above, because the
   document publishes none per instrument.
5. `MARKET` is not offered (see "Order types").
6. DNSE's order body has no client-supplied id, so idempotency is local: a repeat of the same
   `client_order_id` with the same content returns the stored ack with `duplicate: true` and
   sends nothing, and a different content is `ORDER_DUPLICATE`. If the network drops a `POST`
   after the venue accepted it, the connector raises `VENUE_UNAVAILABLE` and stores no ack; the
   caller reconciles with `open_orders` and `fills_since` (Spec 33 D9) and does not resend blindly.
