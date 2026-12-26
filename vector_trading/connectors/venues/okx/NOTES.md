# okx notes

OKX v5 **spot** only. Derivatives need their own card: contract value, margin and position mode
are different objects and are not mapped here. No secrets, passphrases, signatures or account
numbers appear below; fixtures use placeholders.

## Base URLs

| Environment | REST base | Marker header |
|---|---|---|
| `LIVE` | `https://openapi.okx.com` | none |
| `SANDBOX` (demo trading) | `https://openapi.okx.com` | `x-simulated-trading: 1` on every request |

The pinned document read on 2026-11-24 lists `https://openapi.okx.com` as **both** the Production
Trading REST URL and the Demo Trading REST URL; `x-simulated-trading: 1` is the discriminator. The
connector declares the shared host with `hosts` for both environments and the marker with
`sandbox_headers`, builds every request header through `request_headers()`, and the base class
refuses a SANDBOX config on the shared host without the marker and a LIVE request that carries it
(Spec 33 C13, which amends C9). `www.okx.com` is not a REST base in the document; a `base_url` on
it is refused because it is not a declared host. The card's "same host" wording matches the
document.

Which endpoints honour the demo environment: the document's "Demo Trading Services" section says
the API works for demo trading and that some functions do not, naming `withdraw`, `deposit` and
`purchase/redemption`. Every endpoint this connector calls — `GET /api/v5/account/balance`,
`GET /api/v5/account/config`, `GET /api/v5/public/time`,
`GET /api/v5/public/instruments?instType=SPOT`, `GET /api/v5/market/ticker`,
`GET /api/v5/trade/orders-pending`,
`GET /api/v5/trade/order`, `GET /api/v5/trade/fills-history`, `POST /api/v5/trade/order`,
`POST /api/v5/trade/cancel-order` — is in the trading API. The connector sends the marker for
SANDBOX on public and private calls alike; the marker selects demo data on the shared host.

## Pinned source

- Document: <https://www.okx.com/docs-v5/en/> — read **2026-11-24**.
- Sections: *Demo Trading Services*, *REST Authentication*, *GET / Account balance*,
  *GET / Instruments*, *GET / Ticker*, *GET / Order details*, *GET / Order List*
  (`orders-pending`), *GET / Transaction details (last 3 months)* (`fills-history`),
  *POST / Place order*, *POST / Cancel order*, *Error Code*.
- Python SDK referenced by the document (not used here): `python-okx`.

## Touch

`quote()` reads `GET /api/v5/market/ticker?instId=<symbol>` and maps level one of the book:
`bidPx`, `bidSz`, `askPx`, `askSz` onto `Quote` (Spec 35 C20). It is a public read, so it needs no
key and never writes, and it is still built through `request_headers()` so a SANDBOX request
carries `x-simulated-trading: 1` on the shared host (C13).

`ts` is the venue's millisecond stamp and becomes `Quote.at`, not the caller's reading, so the
executor's `max_quote_age_seconds` can refuse a stale or cached ticker. An empty `bidPx`, `askPx`
or size means OKX published no book and is `None`; a published zero or inverted price is returned
unchanged and refused by the executor as `EXEC_NO_QUOTE`. The core `SANDBOX` half declares
`Capabilities.supports_quote = true` for this published touch; the external `LIVE` half declares it
in its own card (CNX-05), and until then a LIVE account refuses with `EXEC_NO_QUOTE`.

## Signing scheme

Private REST headers:

- `OK-ACCESS-KEY` — the API key.
- `OK-ACCESS-PASSPHRASE` — the passphrase chosen when the key was created.
- `OK-ACCESS-TIMESTAMP` — ISO 8601 UTC with millisecond precision, exactly
  `YYYY-MM-DDTHH:MM:SS.mmmZ`.
- `OK-ACCESS-SIGN` — `base64(HMAC-SHA256(secret, prehash))`.

`prehash = timestamp + METHOD + requestPath + body`, where `METHOD` is uppercase, `requestPath`
includes the query string (`/api/v5/trade/order?instId=...&clOrdId=...`), and `body` is the compact
JSON request body for POST or `""` for GET. The timestamp in the signature is byte-identical to the
`OK-ACCESS-TIMESTAMP` header. The document rejects a timestamp more than **30 seconds** from server
time with code `50102`; the connector measures `GET /api/v5/public/time` (offset = server − local
midpoint), refreshes it every 30 minutes, applies it to signed timestamps, and re-measures after a
`50102`. `doctor()` reports the measured skew.

## Auth steps

One `credentials` step: `api_key` (text), `api_secret` (secret), `passphrase` (secret). `auth()`
verifies with a signed `GET /api/v5/account/balance`. A passphrase refusal (`50105`), a key or
signature refusal (`50111`/`50113`), a missing permission (`50120`/`50123`), an IP allowlist refusal
(`50110`/`50035`/`50121`) and a demo/live key mismatch (`50101`) all map to `AuthFailed` with the
fix in the message. Demo keys are created in **Demo Trading → Personal Center → Demo Trading API**
and are distinct from live keys.

## Permission requirements

- The key needs **Read** for balances and orders, and **Trade** to place or cancel orders.
- Each key can bind up to 20 IP addresses (IPv4/IPv6 or a network segment). A request from an
  unlisted IP is refused (`50110`); `doctor()` says so and the fix names the OKX API management
  page. An endpoint that requires an IP-bound key returns `50035`.
- The passphrase is set at key creation, is stored as a salted hash by OKX, and cannot be
  recovered. Withdraw permission is not needed and should not be granted for this connector.

## Rate limits (pinned document)

| Endpoint | Limit | Rule |
|---|---|---|
| `GET /api/v5/account/balance` | 10 requests / 2 s | User ID |
| `GET /api/v5/account/config` | 10 requests / 2 s | User ID |
| `GET /api/v5/public/time` | 10 requests / 2 s | IP |
| `GET /api/v5/public/instruments` | 20 requests / 2 s | IP + instrument type |
| `GET /api/v5/market/ticker` | 20 requests / 2 s | IP |
| `GET /api/v5/trade/orders-pending` | 60 requests / 2 s | User ID |
| `GET /api/v5/trade/order` | 60 requests / 2 s | User ID + instrument ID |
| `GET /api/v5/trade/fills-history` | 10 requests / 2 s | User ID |
| `POST /api/v5/trade/order` | 60 requests / 2 s | User ID + instrument ID |
| `POST /api/v5/trade/cancel-order` | 60 requests / 2 s | User ID + instrument ID |

`429` or code `50011` maps to `CONNECTOR_RATE_LIMITED` with `details.retry_after` (the
`Retry-After` header, else one 2-second window). `50013`, `50040`, `50061`, `51113` and `51115` are
also rate/back-off codes.

## Field mapping

| OKX field | Normalized field | Notes |
|---|---|---|
| `instId` (`BTC-USDT`) | `Instrument.symbol`, `OrderState.symbol`, `Fill.symbol` | Spot hyphen form, unchanged. |
| `baseCcy` / `quoteCcy` | `Instrument.base` / `.quote` | |
| `tickSz` | `Instrument.tick_size` | Must be > 0. |
| `lotSz` | `Instrument.step_size` | Must be > 0. |
| `minSz` | `Instrument.min_qty` | Base quantity for SPOT. |
| `maxLmtSz` | `Instrument.max_qty` | Base quantity for SPOT. Missing/empty means no published cap (`0`). |
| `maxMktSz` | **not used** | For SPOT the document denominates it in **USDT**, not the base currency, so it cannot be `max_qty`. |
| no minimum-notional field | `Instrument.min_notional = 0` | OKX publishes **no** per-instrument minimum notional for SPOT. `minSz` is the only published minimum; `51020`/`50122` enforce a venue-side minimum amount that the connector cannot pre-check. |
| `details[].ccy` | `Position.symbol` | An OKX balance is per currency; the currency code is the position symbol. |
| `details[].cashBal` | `Position.qty`; stablecoin `AccountSnapshot.cash` | |
| `details[].availBal` | stablecoin `AccountSnapshot.buying_power` | |
| `details[].eqUsd` | `Position.market_value` | Falls back to `disEq`; empty means `market_price` and `market_value` are null (core CON-13, never 0) and the currency is named in `last_account_warnings`. |
| `details[].openAvgPx` | `Position.avg_price` | OKX has no reliable spot cost basis; the USD mark is used when absent. With neither a mark nor a cost basis, the core-required `avg_price` is 0 and a warning says so. |
| `totalEq` | `AccountSnapshot.equity` | USD; authoritative, never recomputed. |
| `uTime` | `AccountSnapshot.at`, `OrderState.updated_at` | Epoch ms → aware UTC. |
| `sz` | `OrderState.qty` | |
| `accFillSz` | `OrderState.filled_qty` | |
| `avgPx` | `OrderState.avg_fill_price` | `""` (no fill) → `None`. |
| `px` | `OrderState.limit_price` | `""` for market. |
| `state` | `OrderState.status` | `live`→`NEW`, `partially_filled`→`PARTIALLY_FILLED`, `filled`→`FILLED`, `canceled`/`mmp_canceled`→`CANCELED`; anything else → `UNKNOWN` and stays visible. |
| `billId` | `Fill.fill_id` prefix | Fill id is `<instId>:<billId>`. |
| `fillSz` / `fillPx` | `Fill.qty` / `.price` | |
| `fee` | `Fill.fee` | OKX reports a charge as negative; the core field is a cost, so the absolute value is used. |
| `feeCcy` | `Fill.fee_currency` | |
| `fillTime` | `Fill.at` | `ts` is the fallback. |

## Order payload

`POST /api/v5/trade/order` with `tdMode=cash` and `sz` always in the **base** currency:

| Core | OKX |
|---|---|
| `LIMIT` + `GTC` or `DAY` | `ordType=limit`, `px=<limit_price>`; `DAY` also adds an ack warning because OKX has no day order. |
| `LIMIT` + `IOC` | `ordType=ioc`, `px=<limit_price>` |
| `LIMIT` + `FOK` | `ordType=fok`, `px=<limit_price>` |
| `MARKET` + `DAY`/`GTC`/`IOC` | `ordType=market`, no `px`, `tgtCcy=base_ccy`, `banAmend: true` (JSON boolean) |
| `MARKET` + `FOK` | refused locally as `ORDER_CONSTRAINT` (a market order cannot be fill-or-kill). |
| `reduce_only=true` | refused locally as `ORDER_CONSTRAINT`; OKX spot has no reduce-only. |

`tgtCcy=base_ccy` on market orders removes OKX's buy default (`quote_ccy`), so `sz` has the same
meaning for both sides. `banAmend: true` (a JSON boolean, per the Place order table) refuses a
silent size reduction when the balance is short; without it OKX may execute a smaller order than
requested, which the normalized ack cannot express.

`clOrdId` is deterministic from the core `client_order_id`: an id matching
`[A-Za-z0-9]{1,32}` is sent as is; any other id becomes the first 32 characters of the unpadded
base32 of `SHA-256(client_order_id)`. The mapping is stateless, so a retry after a crash derives
the same `clOrdId`.

An id that `vth live run` makes holds dashes, so it always becomes another one. `remember_orders` gives the
connector the ids of the orders this home handed over, and it works their `clOrdId`s out with the same
function: a new process shows open orders and fills under the core's id. A `clOrdId` that this home does
not know, and one that two of its orders share, stays as OKX gives it; an empty one shows as the `ordId`.

Before the first write the connector asks `GET /api/v5/trade/order?instId=...&clOrdId=...` for the
id. An existing order with the same content returns the ack with `duplicate: true`; different
content is `ORDER_DUPLICATE` and nothing is sent. A duplicate `sCode` race (`51016`) is reconciled
the same way. `open_orders` and `fills_since` are the only reconciliation paths; `UNKNOWN` is never
guessed into `FILLED`.

## Fills cursor

`GET /api/v5/trade/fills-history?instType=SPOT` is newest-first, 100 rows per page, and pages with
`after=<billId>` (earlier) / `before=<billId>` (newer). The connector returns the **oldest** page
first: with no cursor it walks back with `after` until the oldest retained fill, then returns the
oldest `fills_page_size` rows. With a cursor it walks back only until it reaches the cursor's
timestamp, filters strictly after `(ts, billId)` and returns the next oldest page. The cursor is
`okx1:<ts>:<billId>`; a cursor this connector did not issue is `CONNECTOR_CONFIG`,
`field: "cursor"`. A page with no fills echoes the input cursor. The initial walk is capped at
10,000 rows; a larger backfill is reported as `VENUE_UNAVAILABLE` rather than silently truncated.

## Error mapping (closed table)

| OKX | Core | Notes |
|---|---|---|
| `429`, `50011`, `50013`, `50040`, `50061`, `51113`, `51115` | `CONNECTOR_RATE_LIMITED` | `retry_after` seconds; exit 5. |
| `50105` | `CONNECTOR_AUTH_FAILED` | Passphrase; the fix names the passphrase field. |
| `50110`, `50035`, `50121` | `CONNECTOR_AUTH_FAILED` | IP allowlist; the fix names the OKX API management page. |
| `50101` | `CONNECTOR_AUTH_FAILED` | Demo key on LIVE or live key on SANDBOX. |
| `50111`, `50113`, `50119`, `50103`, `50104`, `50106`, `50107`, `50114`, `50120`, `50123`, `50030`, `50100` | `CONNECTOR_AUTH_FAILED` | Key/signature/permission. |
| `50102`, `50112` | `CONNECTOR_CONFIG` | Clock/timestamp; sync NTP. |
| `51008`, `51008_*` | `ORDER_REJECTED` | Insufficient balance, `retryable=false`. |
| `51022`, `51021`, `50033`, `54101` | `ORDER_REJECTED` | Instrument suspended/blocked/not listed. |
| `51020`, `50122`, `51120`, `51121`, `51101`, `51006`, `51004`, `51000`, `51009`, `51116` | `ORDER_REJECTED` | Venue-side order rule. |
| `51016`, `50071` on submit | duplicate reconciliation | Same content → `duplicate: true`; different → `ORDER_DUPLICATE`. |
| `51063`, `51400`, `51401`, `51402`, `51403`, `51405`, `51503`, `51603` | `ORDER_UNKNOWN` | Already gone; never a new class, never a guessed `CANCELED`. |
| `50004`, `50026`, `51054`, HTTP 5xx | `ORDER_UNKNOWN` on a write, `VENUE_UNAVAILABLE` on a read | The order may have executed. |
| `50007`, `50009`, `50012`, `50027`, `50029`, `51024` | `CONNECTOR_HALTED` | Account-level restriction. |
| `51001`, `51015`, `51026` on a read | `CONNECTOR_CONFIG` | `field: symbol`. |
| `50038`, `50053` | `CONNECTOR_CONFIG` | Demo-only / demo-unsupported feature. |

The venue's own `msg`/`sMsg` is never copied into an error, and no error contains a key, secret,
passphrase, signature or request body.

## `doctor()`

- `credentials` — a signed `GET /api/v5/account/config` after authentication; failure reports the
  core code.
- `permissions` — `perm` contains `trade` (the balance endpoint cannot prove write permission).
- `clock_skew` — measured offset from `GET /api/v5/public/time`; OK above 30 s is false.
- `ip_allowlist` — a signed call from this machine succeeded; a blocked IP is reported as `50110`.
- `environment` — SANDBOX uses the shared host with the marker; LIVE uses the same host without
  it.

## Fixtures and tests

`fixtures/` holds sanitized request/response pairs in the documented shapes: `time`,
`instruments` (live, suspended, post-only, pre-open, zero tick/lot rows), `ticker` (level-one
bid/ask with a fixed `ts`), `balance`,
`balance_unpriced`, `account_config`, `place_order`, `cancel_order`, `order_detail`,
`orders_pending`, `fills_history`, `fills_page` (three executions with fixed `billId`s and
`ts` values, used to pin the exact page-1 cursor), `errors`. Placeholders `key-<marker>`,
`secret-<marker>` and `pass-<marker>` stand in for credentials; no live key, passphrase,
signature, UID or account number is present. `testing.OkxMock` replays them through
`httpx.MockTransport` and verifies the four signature headers, the ISO millisecond timestamp
window and the demo header exactly as the document describes. Tests never call a host; the one
opt-in `@pytest.mark.network` test in `tests/python/test_venue_halves.py` reads the public
instrument list from the demo environment by hand and is excluded from `make check`.
