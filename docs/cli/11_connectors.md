# 11. Connectors: `pbt connectors`

Sources: [Spec 33](../../specs/33_LIVE_CONNECTORS.md) (the contract, decisions D1-D12, deltas C1-C13).
Conventions (flags, envelope, exit codes) are in [01_conventions.md](01_conventions.md); the JSON fields
are in [07_json_schemas.md](07_json_schemas.md) sections 4.33-4.44.

A **connector** is the adapter to one venue. An **account** is the addressable unit, written
`<connector>:<account>` (`fake:main`), with an environment `SANDBOX` (the venue's test host) or `LIVE`.
Core ships three in-memory connectors, `fake` (one credentials step), `fake-otp` (credentials, then a
one-time code) and `fake-shared` (a sandbox that shares the production host); real venues are installed
packages. A venue may run its demo trading on the production host behind a marker header (OKX sends
`x-simulated-trading: 1`), and the connector owns that marker: the CLI never sets it. Every command
calls the connector service; the CLI holds no guard of its own.

## 1. Commands

Every command takes `--json` (one `{"ok", "schema", "data"}` envelope), `--home` and `--quiet`; `auth`
also streams with `--ndjson`.

| Command | What it does | Schema |
|---|---|---|
| `list` | Registered connectors with fields, auth steps and capabilities | `vt.connectors.list.v1` |
| `show <id>` | One connector descriptor | `vt.connectors.show.v1` |
| `add <id> --account NAME --env sandbox\|live [--fields-file PATH\|-] [--field k=v ...]` | Create an account and store its fields encrypted | `vt.connectors.change.v1` |
| `accounts` | Every account of the home, redacted | `vt.connectors.accounts.v1` |
| `auth <id>:<account> [--fields-file PATH\|-] [--field k=v ...]` | Complete the pending auth step; print the next one | `vt.connectors.auth.v1` |
| `enable <id>:<account> --max-order-value N [--max-orders-per-day N] [--max-notional-per-day N] [--live --i-understand-live-risk]` | Set the caps and `live_enabled` | `vt.connectors.change.v1` |
| `disable <id>:<account>` | Clear `live_enabled`; the caps stay | `vt.connectors.change.v1` |
| `halt <id>:<account> [--reason TEXT]` | Write the halt file: every submit is refused | `vt.connectors.change.v1` |
| `resume <id>:<account>` | Remove the halt file | `vt.connectors.change.v1` |
| `remove <id>:<account> [--yes]` | Delete the stored credentials; the order audit and a halt file stay | `vt.connectors.change.v1` |
| `doctor <id>:<account>` | Fields, session, the venue's checks, halt, live guard; exit 3 when one fails | `vt.connectors.doctor.v1` |
| `account <id>:<account>` | Cash, equity, buying power, positions | `vt.connectors.account.v1` |
| `instruments <id>[:<account>] [--search TEXT]` | Instruments and constraints; a static source needs no account | `vt.connectors.instruments.v1` |
| `submit <id>:<account> --order FILE\|- [--live] [--reference-price P]` | Check the live guard; send only with `--live` | `vt.connectors.order.v1` |
| `cancel <id>:<account> --client-order-id ID` | Cancel one open order (allowed while halted) | `vt.connectors.change.v1` |
| `orders <id>:<account> [--open]` | Open orders at the venue and the account's order audit | `vt.connectors.orders.v1` |
| `fills <id>:<account> [--since CURSOR]` | The next page of fills; pass the returned `cursor` to `--since` | `vt.connectors.fills.v1` |

The commands are also reachable through the gateway and the desktop app, which run the same `--json`
form. Remote (phone) mode cannot send stdin, so it cannot complete a secret step.

## 2. Inputs and secrets

| Way | Use | Notes |
|---|---|---|
| `--fields-file PATH` | Secrets | A JSON object of strings, `{"api_key": "...", "api_secret": "..."}`. The file must be `0600`; a file other users can read is refused. |
| `--fields-file -` | Secrets from a program | The same object on stdin. |
| `VT_CONNECTORS_<ID>_<FIELD>` | Secrets from the environment | `fake-otp` field `api_key` is `VT_CONNECTORS_FAKE_OTP_API_KEY`. Used, never stored; shown as `source: "env"`. |
| `--field name=value` | Tests and non-secret values | Visible in the process list and shell history; a secret field passed this way prints a notice on stderr. `--field name=@-` is not supported. |
| A prompt | A person at a terminal | Only when stdin is a terminal. Secret fields are read without echo; a `select` field accepts only its `options` and a `pattern` is enforced. |

`--fields-file` values come first and `--field` values replace them. When a required field is missing and
stdin is **not** a terminal, nothing is prompted: the command fails with `CONNECTOR_CONFIG`,
`details.missing` lists every missing field and `details.field` names the first (for `auth`,
`details.step` is the step descriptor). No value appears in an output, an error, a log line or the
order audit; the account view shows `present`, `source` and, for non-secret fields only, a fingerprint
such as `***7890`.

The credential store is `$VT_HOME/connectors/<connector>-<account>.enc`, AES-GCM encrypted with the key
`VT_CONNECTORS_KEY` (base64 of 32 bytes) when it is set, else `$VT_HOME/connectors/key` (created `0600`).

## 3. Authentication steps

A connector declares its authentication as an ordered list of **steps** (`AuthStep`): a `credentials`
step first, then any `challenge` steps (a one-time code, a method choice), and an optional `complete`
marker. Each step lists its input fields (`FieldSpec`: `name`, `label`, `kind`, `required`, `secret`,
`pattern`, `options`, `help`, `placeholder`, `default`) and never how to draw them, so the CLI, the web
page and the terminal UI render the same descriptor.

`pbt connectors auth <id>:<account>` completes the step the account is waiting on and prints the next
one, or `step: null` once authenticated. The pending step and its `expires_at` are stored with the
account, so a step started in one client can be finished in another. The text output shows the expiry
with a countdown, `expires_at  2026-11-24T10:05:00Z (in 4m 59s)`; the JSON keeps `expires_at`. An
expired challenge is `CONNECTOR_CHALLENGE_EXPIRED` and the plan starts again at the first step. A
credentials step falls back on the stored fields and the environment, so `auth` with no input
re-authenticates a stored account. With `--ndjson`, a `step` event precedes the `result` event.

### 3.1 Example: a two-step venue

A broker that asks for a login, then a one-time code sent by e-mail or SMS, would declare (field names
are illustrative):

```text
step  credentials (credentials)   fields: login_id (text), login_password (password)
step  verify (challenge)          fields: otp_method (select: email, sms), otp_code (otp, pattern ^[0-9]{6}$)
step  complete (complete)
```

An agent drives it with files and stdin only. Keep real values in a file only you can read, never on
the command line: a value typed into the command, even in a `<<<'...'` here-string, lands in the shell
history.

```bash
# creds.json holds {"login_id": "...", "login_password": "..."}, written by an editor or a secret tool
chmod 600 creds.json
pbt connectors add examplebroker --account main --env sandbox --fields-file creds.json --json
pbt connectors auth examplebroker:main --json
# -> data.step.id == "verify", data.step.expires_at == "2026-11-24T10:05:00Z"
# code.json holds {"otp_method": "email", "otp_code": "<the code you received>"}
chmod 600 code.json
pbt connectors auth examplebroker:main --fields-file - --json < code.json
# -> data.authenticated == true, data.step == null
```

The same flow runs offline with the bundled `fake-otp` connector, whose code is always `123456`. The
`<<<` here-strings below are safe only because these values are fake; never use them for real ones.

```bash
export VT_HOME=$(mktemp -d)
pbt connectors add fake-otp --account main --env sandbox --fields-file - --json <<<'{"api_key":"k","api_secret":"s"}'
pbt connectors auth fake-otp:main --json | jq '.data.step | {id, kind, expires_at}'
pbt connectors auth fake-otp:main --fields-file - --json <<<'{"otp":"123456"}' | jq '.data.authenticated'
```

## 4. The live guard

`submit` is a **dry run** unless `--live` is given; `--live` is the only switch. The dry run evaluates
every check and prints `dry_run: true`, `would_submit`, the `risk.checks` and `problems` (constraint
violations as `{field, message}`), and exits 0 even when `would_submit` is false. With `--live` the
connector service sends the order only when every check passes, and otherwise fails with the first
failing check named in `details.guard` (or `details.field`):

| Check | Needed for a real submit |
|---|---|
| `halt` | No halt file (`pbt connectors halt` / `resume`). |
| `live_enabled` | A `LIVE` account needs `live_enabled` (`enable`). A `SANDBOX` account does not. |
| `max_order_value` | Every account needs a cap: `pbt connectors enable <id>:<account> --max-order-value N`. Without it the error says `has no max_order_value`. |
| `authenticated` | A live session (`auth`). |
| `valuation` | A trusted price (Spec 33 D8): a BUY LIMIT is valued at its limit; every other order needs a usable venue touch, which the service reads itself. A SELL LIMIT is valued at `max(limit, bid)`, a MARKET order at the ask (BUY) or bid (SELL), or at `--reference-price P` when that is higher. Without a usable touch the order is refused with `details.reason`: `unsupported` (the connector has no touch), `missing`, `symbol`, `inverted`, `stale` (more than 5 s from the clock) or `inexact`. |
| `constraints` | Tick, step, min/max quantity and min notional of the instrument. |
| `order_value` | `qty x` the trusted price at most the cap. |
| `max_orders_per_day`, `max_notional_per_day` | The optional daily caps (UTC day). |

So a `SANDBOX` account sends with a cap and without `live_enabled`, and a `LIVE` account needs
`live_enabled` **and** the cap. Enabling a `LIVE` account also needs `--live --i-understand-live-risk`.
The halt file, `live_enabled` and the cap are read again right before the send. Every submit and cancel
appends one row to `$VT_HOME/connectors/<connector>-<account>.orders.jsonl`; `orders` shows it.
A `MARKET` `--order` may also carry `reference_price` (a decimal string); the explicit
`--reference-price` wins when both are given. It is a floor: it can raise the value the service reads
at the touch, never lower it, and a `LIMIT` order ignores it. The trusted price, its source and the
touch are in `risk.price`, `risk.price_source` and `risk.quote`. A BUY MARKET can still cost more than
its value (a larger order walks the book, and the price can move before the match), a SELL can fill
above it, and fees are not counted. Each SELL LIMIT and MARKET submit, dry or real, reads the touch
once from the account's own venue host, carrying the symbol only.

A repeated `client_order_id` with the same content returns the venue's existing acknowledgement with
`duplicate: true` and places nothing new; the same id with different content is `ORDER_DUPLICATE`.
Idempotency is the venue's (Spec 33 D9): the bundled `fake`, a test double not for real money,
persists orders, fills and the authenticated flag under `$VT_HOME`, so two CLI invocations with the
same `client_order_id` show `duplicate: true`.

With the fake values below (safe on the command line only because they are fake):

```bash
export VT_HOME=$(mktemp -d)
pbt connectors add fake --account main --env sandbox --fields-file - --json <<<'{"api_key":"k","api_secret":"s"}'
pbt connectors auth fake:main --json
# -> data.authenticated true
pbt connectors submit fake:main --order - --json <<<'{"client_order_id":"c1","symbol":"BTCUSDT","side":"BUY","type":"MARKET","qty":"0.01"}'
# dry run: data.dry_run true, data.would_submit false; the one failing check is max_order_value
pbt connectors enable fake:main --max-order-value 1000 --json
pbt connectors submit fake:main --order - --live --json <<<'{"client_order_id":"c1","symbol":"BTCUSDT","side":"BUY","type":"MARKET","qty":"0.01"}'
# sent: data.ack.status "FILLED", data.duplicate false
```

Quantities and prices are decimal strings; a JSON number such as `0.01` is refused.

## 5. Exit codes

| Exit | Meaning | Codes |
|---|---|---|
| 0 | Success, including a dry run that would not submit | - |
| 1 | The user must change something | `CONNECTOR_CONFIG`, `CONNECTOR_NOT_FOUND`, `CONNECTOR_AUTH_REQUIRED`, `CONNECTOR_AUTH_FAILED`, `CONNECTOR_CHALLENGE_EXPIRED`, `CONNECTOR_HALTED`, `ORDER_CONSTRAINT`, `ORDER_DUPLICATE`, `ORDER_REJECTED` |
| 2 | A bug | `INTERNAL` |
| 3 | `doctor` found a failing check | (the `vt.connectors.doctor.v1` document, `data.ok: false`) |
| 4 | Cancelled (Ctrl-C or `VT_CANCEL_FILE`) | `CANCELLED`; a submit or cancel cut short is in the audit as `ORDER_UNKNOWN` |
| 5 | Retryable: wait, reconcile, retry | `CONNECTOR_RATE_LIMITED` (`details.retry_after`), `VENUE_UNAVAILABLE`, `ORDER_UNKNOWN` |

`CONNECTOR_AUTH_REQUIRED` carries the step to complete in `details.step`. After exit 5 on `submit` or
`cancel`, reconcile with `orders` and `fills` before sending again: never assume the order was or was
not placed.

## 6. The touch source

A connector may publish a **touch** of a symbol: bid, ask, the size at each and the reading time
(`Quote`, [Spec 35](../../specs/35_EXECUTION_MODEL.md) C20). `Capabilities.supports_quote` says
whether the **half serving the account's environment** does; `ConnectorService.quote` returns
`None` for a connector whose half has the flag false without asking it. The execution source reads
the touch through that service call and refuses best-bid-ask with `EXEC_NO_QUOTE` when there is none.

| Connector | Touch endpoint (core `SANDBOX` half) | `supports_quote` |
|---|---|---|
| `fake` | in-memory, five ticks either side of the mark | true on both environments (one class) |
| `binance` | `GET /api/v3/ticker/bookTicker` (public; no venue timestamp, stamped at the caller's reading) | `true` on `SANDBOX`; `false` on `LIVE` until CNX-05 in `EquitySI/vth-connector-contrib-oss` |
| `okx` | `GET /api/v5/market/ticker` (public; `ts` is the quote's `at`) | `true` on `SANDBOX`; `false` on `LIVE` until CNX-05 in `EquitySI/vth-connector-contrib-oss` |
| `dnse` | `GET /price/{symbol}/quotes/latest` (signed market data; G1 depth, prices in thousands of VND scaled to VND, GMT+7 `time` is `at`) | `true` on `SANDBOX`; `false` on `LIVE` until CNX-05 in `EquitySI/vth-connector-contrib-oss` |

The touch comes from the half, not the venue: the endpoint in the table is the core `SANDBOX` half
shipped here. The `LIVE` halves live in the external `vector-trading-connectors` distribution
(`EquitySI/vth-connector-contrib-oss`) and keep the default `false` until their own card (CNX-05)
declares it, so a `LIVE` best-bid-ask run against one of those venues refuses with `EXEC_NO_QUOTE`
and submits nothing today. That refusal is correct; the core half's touch does not cross the
environment fence.

A quote read is a read: it writes no order and no audit row, and it is allowed while the account is
halted because the halt stops submits, not reads. A venue whose API publishes no touch keeps the
flag false; best-bid-ask then refuses with `EXEC_NO_QUOTE` and submits nothing — never a market order
and never a last-trade price. A published inverted or non-positive touch is returned as the venue
sent it, and the executor refuses it rather than repairing it.
