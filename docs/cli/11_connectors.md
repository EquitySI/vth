# 11. Connectors: `vth connectors`

Sources: [Spec 33](../../specs/33_LIVE_CONNECTORS.md) (the contract, decisions D1-D12, deltas C1-C13).
Conventions (flags, envelope, exit codes) are in [01_conventions.md](01_conventions.md); the JSON fields
are in [07_json_schemas.md](07_json_schemas.md) sections 4.33-4.44.

A **connector** is the adapter to one venue. An **account** is the addressable unit, written
`<connector>:<account>` (`fake:main`), with an environment `SANDBOX` (the venue's test host) or `LIVE`.
Core ships three in-memory connectors, `fake` (one credentials step), `fake-otp` (credentials, then a
one-time code) and `fake-shared` (a sandbox that shares the production host); every real venue, its
sandbox too, is an installed plugin ([1.1](#11-the-plugin-of-a-connector)). A venue may run its demo trading on the production host behind a marker header (OKX sends
`x-simulated-trading: 1`), and the connector owns that marker: the CLI never sets it. Every command
calls the connector service; the CLI holds no guard of its own.

## 1. Commands

Every command takes `--json` (one `{"ok", "schema", "data"}` envelope), `--home` and `--quiet`; `auth`,
`doctor` and `watch` also stream with `--ndjson`.

| Command | What it does | Schema |
|---|---|---|
| `list` | Registered connectors with fields, auth steps and capabilities; a plugin that could not be loaded is listed with its `error` | `vt.connectors.list.v1` |
| `show <id>` | One connector descriptor | `vt.connectors.show.v1` |
| `add <id> --account NAME --env sandbox\|live [--fields-file PATH\|-] [--fields-env-file PATH] [--field k=v ...] [--caps-currency C]` | Create an account and store its fields encrypted | `vt.connectors.change.v1` |
| `accounts` | Every account of the home, redacted | `vt.connectors.accounts.v1` |
| `auth <id>:<account> [--fields-file PATH\|-] [--fields-env-file PATH] [--field k=v ...]` | Complete the pending auth step; print the next one; exit 6 while one waits | `vt.connectors.auth.v1` |
| `enable <id>:<account> --max-order-value N --caps-currency C [--max-orders-per-day N] [--max-notional-per-day N] [--live --i-understand-live-risk]` | Set the caps, their currency and `live_enabled` | `vt.connectors.change.v1` |
| `disable <id>:<account>` | Clear `live_enabled`; the caps stay | `vt.connectors.change.v1` |
| `halt <id>:<account> [--reason TEXT]` | Write the halt file: every submit is refused | `vt.connectors.change.v1` |
| `resume <id>:<account>` | Remove the halt file | `vt.connectors.change.v1` |
| `remove <id>:<account> [--yes]` | Delete the stored credentials; the order audit and a halt file stay | `vt.connectors.change.v1` |
| `doctor <id>:<account>` | Fields, session, the venue's checks, halt, live guard; exit 3 when one fails | `vt.connectors.doctor.v1` |
| `account <id>:<account> [--day]` | Cash, equity, buying power, positions with their unrealized profit; `--day` adds the profit and loss of the trading day ([section 8](#8-profit-and-loss)) | `vt.connectors.account.v1` |
| `positions [--by account\|symbol]` | The positions of every account, or their sum by symbol and currency | `vt.connectors.positions.v1` |
| `instruments <id>[:<account>] [--search TEXT]` | Instruments and constraints; a static source needs no account | `vt.connectors.instruments.v1` |
| `submit <id>:<account> --order FILE\|- [--live] [--reference-price P]` | Check the live guard; send only with `--live` | `vt.connectors.order.v1` |
| `cancel <id>:<account> --client-order-id ID` | Cancel one open order (allowed while halted) | `vt.connectors.change.v1` |
| `orders <id>:<account> [--open]` | Open orders at the venue, the account's order audit, and each order whose result vth never learned: "result unknown", or what the venue said later. On a demo account it asks the venue for such an order, by reading only | `vt.connectors.orders.v1` |
| `fills <id>:<account> [--since CURSOR]` | The next page of fills; pass the returned `cursor` to `--since` | `vt.connectors.fills.v1` |
| `watch <id>:<account>` | Follow the account until you stop it: one line for each change ([section 7](#7-follow-an-account)) | `vt.connectors.watch.v1` |

The commands are also reachable through the gateway and the desktop app, which run the same `--json`
form. Remote (phone) mode cannot send stdin, so it cannot complete a secret step.

### 1.1 The plugin of a connector

| Connectors | Plugin |
|---|---|
| `binance-demo`, `binance-sandbox` | `equitysi/binance-demo` |
| `okx-sandbox` | `equitysi/okx-sandbox` |
| `bybit-sandbox` | `equitysi/bybit-sandbox` |
| `dnse-sandbox` | `equitysi/dnse-sandbox` |
| `binance`, `okx`, `bybit`, `dnse`, `ssi` (real money) | `equitysi/connectors`, 0.2.0 or later |

Without its plugin a connector does nothing: every command on it, a sign-in, a read, an order or a cancel,
sends nothing and ends with the install step:

```text
The connector 'dnse-sandbox' is in the plugin 'equitysi/dnse-sandbox'. Run: vth plugins install equitysi/dnse-sandbox
```

`vth connectors accounts` still lists its accounts, with `Available  no` and the plugin's name. The
credentials, caps, halt and journals of an account stay in your home; once the plugin is installed the
account goes on with them. `vth plugins install --missing` installs every plugin that your accounts,
schedules and settings need ([14_plugins.md](14_plugins.md)).

An older `equitysi/connectors` (0.1.x) does not load. `vth connectors list` names it, and every other
plugin loads:

```text
vector-trading-connectors 0.1.1 needs 0.2.0 or later with this vth. Run: vth plugins update equitysi/connectors
```

## 2. Inputs and secrets

| Way | Use | Notes |
|---|---|---|
| `--fields-file PATH` | Secrets | A JSON object of strings, `{"api_key": "...", "api_secret": "..."}`. The file must be `0600`; a file other users can read is refused. |
| `--fields-file -` | Secrets from a program | The same object on stdin. |
| `--fields-env-file PATH` | The demo connectors' keys from an env file | `binance-demo`, `binance-sandbox`, `dnse-sandbox` and `dnse-lightspeed-api-v2-sandbox` only; see [2.1](#21-the-sandbox-keys-from-an-env-file). |
| `VT_CONNECTORS_<ID>_<FIELD>` | Secrets from the environment | `fake-otp` field `api_key` is `VT_CONNECTORS_FAKE_OTP_API_KEY`. Used, never stored; shown as `source: "env"`. |
| `--field name=value` | Tests and non-secret values | Visible in the process list and shell history; a secret field passed this way prints a notice on stderr. `--field name=@-` is not supported. |
| A prompt | A person at a terminal | Only when stdin is a terminal. Secret fields are read without echo; a `select` field accepts only its `options` and a `pattern` is enforced. |

`--fields-file` values come first and `--field` values replace them. When a required field is missing and
stdin is **not** a terminal, nothing is prompted: the command fails with `CONNECTOR_CONFIG`,
`details.missing` lists every missing field and `details.field` names the first (for `auth`,
`details.step` is the step descriptor). One case is not an error: `auth` without any field, while a step
after the credentials waits for a person, exits 6 with that step ([section 3](#3-authentication-steps)).
No value appears in an output, an error, a log line or the
order audit; the account view shows `present`, `source` and, for non-secret fields only, a fingerprint
such as `***7890`.

The credential store is `$VT_HOME/connectors/<connector>-<account>.enc`, AES-GCM encrypted with the key
`VT_CONNECTORS_KEY` (base64 of 32 bytes) when it is set, else `$VT_HOME/connectors/key` (created `0600`).

### 2.1 The sandbox keys from an env file

`connectors add`, `auth` and `test` take `--fields-env-file PATH` for the demo connectors only.
It reads fixed names from the file and nothing else:

| Connector | `api_key` from | `api_secret` from |
|---|---|---|
| `binance-demo` | `BINANCE_API_KEY` | `BINANCE_API_SECRET` |
| `binance-sandbox` | `BINANCE_API_KEY` | `BINANCE_API_SECRET` |
| `dnse-sandbox` | `DNSE_API_KEY` | `DNSE_API_SECRET` |
| `dnse-lightspeed-api-v2-sandbox` | `DNSE_API_KEY` | `DNSE_API_SECRET` |

```sh
chmod 600 sandbox.env
vth connectors add binance-demo --account demo --env sandbox --fields-env-file sandbox.env
vth connectors add dnse-sandbox --account demo --env sandbox --fields-env-file sandbox.env
vth connectors add dnse-lightspeed-api-v2-sandbox --account demo --env sandbox --fields-env-file sandbox.env
vth connectors auth dnse-sandbox:demo        # type the OTP method and the code at the prompt
```

- The two Binance connectors read the same two names, so name the one your key was made for:
  `binance-demo` for a key of [Demo Trading](https://demo.binance.com/en/my/settings/api-management),
  `binance-sandbox` for a key of the [Spot Testnet](https://testnet.binance.vision). A key of the other
  system fails to sign in (`CONNECTOR_AUTH_FAILED`, Binance's `-2015`).
- Every other connector is refused (`CONNECTOR_CONFIG`, `details.field: "fields_env_file"`) before the
  file is opened: those generic names may hold a live key. `dnse-lightspeed-api-v2`, the live account, is
  one of them.
- The id must be served by the plugin of its row ([1.1](#11-the-plugin-of-a-connector)) at its sandbox host (`demo-api.binance.com`,
  `testnet.binance.vision`, `sb-openapi.dnse.com.vn`), the same proof demo-only mode uses ([demo_only.md](../demo_only.md));
  otherwise the option is refused with `details.reason: "sandbox_endpoint"` and nothing is read.
- The file is named only on a command a person types on their own terminal, as `--fields-file PATH`:
  the gateway, the web and desktop apps, the phone and bots are refused. It must be `0600`; a file
  other users can read is refused.
- Lines are `NAME=value`, `export NAME=value` or a quoted value; `#` starts a comment. Lines with other
  names are skipped without reading their values; when a name repeats, the last one wins. Both names
  must have a value, else the error lists the missing names in `details.missing`.
- No value is printed, logged or put in an error. The values are stored encrypted as with
  `--fields-file`; `connectors accounts` shows them as `present`, never their value.
- It does not combine with `--fields-file`; `--field` values still replace its values.
- The DNSE one-time code is never read from a file: `auth` refuses the option while the account waits
  for the `otp` step, and `connectors auth <id>:demo` prompts for the code at the terminal. This holds for
  both DNSE connectors.

## 3. Authentication steps

A connector declares its authentication as an ordered list of **steps** (`AuthStep`): a `credentials`
step first, then any `challenge` steps (a one-time code, a method choice), and an optional `complete`
marker. Each step lists its input fields (`FieldSpec`: `name`, `label`, `kind`, `required`, `secret`,
`pattern`, `options`, `help`, `placeholder`, `default`) and never how to draw them, so the CLI, the web
page and the terminal UI render the same descriptor.

`vth connectors auth <id>:<account>` completes the step the account is waiting on and prints the next
one, or `step: null` once authenticated. The pending step and its `expires_at` are stored with the
account, so a step started in one client can be finished in another. The text output shows the expiry
with a countdown, `expires_at  2026-11-24T10:05:00Z (in 4m 59s)`; the JSON keeps `expires_at`. An
expired challenge is `CONNECTOR_CHALLENGE_EXPIRED` and the plan starts again at the first step. A
credentials step falls back on the stored fields and the environment, so `auth` with no input
re-authenticates a stored account. With `--ndjson`, a `step` event precedes the `result` event.

**Exit 6: a code is needed.** When `auth` ends with a step that still waits for a person, it prints that
step as usual (`ok: true`, `authenticated: false`) and exits 6. Without a terminal and without a field,
each further `auth` answers the same until the step's `expires_at`: it calls no venue and asks for no new
code. With some of the fields but not all that the step requires it fails with `CONNECTOR_CONFIG`. Exit 0
always means signed in.

**The sign-in lasts.** A token the venue gives (DNSE: 8 hours) is stored encrypted with the account and
used by every later command and by the server until it expires; `accounts` shows only
`session.expires_at`. While it is live, `auth` with no input changes nothing and exits 0. After it
expires a call fails with `CONNECTOR_AUTH_REQUIRED`: sign in again. `connectors remove` deletes the
token with the account, and sending the credentials again (`auth --fields-file`) replaces it. A one-time
code is never stored and never filled in. On the web, Connect while a code step waits opens the box for
that code and asks the venue for nothing new.

**An account whose plugin was removed.** `accounts` still lists it, with the reason and the plugin to
install in `unavailable`, and every other call on it names that plugin. The Accounts page shows it as
not available, with the reason and Remove (`connectors remove`), and offers no sign-in and no order.

### 3.1 A daily sign-in on a schedule

A schedule can start the sign-in each morning; the code stays yours to enter. When the command ends
waiting for a code it exits 6, so the scheduled run is marked failed, and it raises one alert for that
run, "DNSE needs your code", which opens the account. No email is requested and no code is asked for:
you do that when you open the sign-in. A token that is still live gives exit 0 and no alert.

Register the command on your own terminal. Bots may not sign in, so it drops the bot's name from its
environment, and a registered command does not get `VT_HOME`, so it names the home:

```bash
vth bots commands add desk sign-in --program /usr/bin/env --arg=-u --arg=VT_BOT_ID \
  --arg="$(command -v vth)" --arg=connectors --arg=auth --arg=dnse-sandbox:main \
  --arg=--home --arg="$VT_HOME"
vth bots schedules add desk morning --command sign-in --cron "30 8 * * 1-5" --tz Asia/Ho_Chi_Minh
```

### 3.2 Example: a two-step venue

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
vth connectors add examplebroker --account main --env sandbox --fields-file creds.json --json
vth connectors auth examplebroker:main --json
# -> data.step.id == "verify", data.step.expires_at == "2026-11-24T10:05:00Z"
# code.json holds {"otp_method": "email", "otp_code": "<the code you received>"}
chmod 600 code.json
vth connectors auth examplebroker:main --fields-file - --json < code.json
# -> data.authenticated == true, data.step == null
```

The same flow runs offline with the bundled `fake-otp` connector, whose code is always `123456`. The
`<<<` here-strings below are safe only because these values are fake; never use them for real ones.

```bash
export VT_HOME=$(mktemp -d)
vth connectors add fake-otp --account main --env sandbox --fields-file - --json <<<'{"api_key":"k","api_secret":"s"}'
vth connectors auth fake-otp:main --json | jq '.data.step | {id, kind, expires_at}'
vth connectors auth fake-otp:main --fields-file - --json <<<'{"otp":"123456"}' | jq '.data.authenticated'
```

## 4. The live guard

`submit` is a **dry run** unless `--live` is given; `--live` is the only switch. The dry run evaluates
every check and prints `dry_run: true`, `would_submit`, the `risk.checks` and `problems` (constraint
violations as `{field, message}`), and exits 0 even when `would_submit` is false. With `--live` the
connector service sends the order only when every check passes, and otherwise fails with the first
failing check named in `details.guard` (or `details.field`):

| Check | Needed for a real submit |
|---|---|
| `order_right` | The connector may order ([4.1](#41-who-may-order)). |
| `halt` | No halt file (`vth connectors halt` / `resume`). |
| `live_enabled` | A `LIVE` account, and an `okx-sandbox` or `bybit-sandbox` account, needs `live_enabled` (`enable`). Another `SANDBOX` account does not. |
| `max_order_value` | Every account needs a cap: `vth connectors enable <id>:<account> --max-order-value N --caps-currency C`. Without it the error says `has no max_order_value`. |
| `caps_currency` | The caps are amounts in the account's `caps_currency`, and the order's symbol must be quoted in it exactly (Spec 33 D8). No currency set is `CONNECTOR_CONFIG` on field `caps_currency`, refused before any venue read; a symbol quoted in another currency (ETHBTC on an account in USDT) is `ORDER_CONSTRAINT` on field `caps_currency`. Nothing is converted: USDT, USDC and USD are three currencies. |
| `authenticated` | A live session (`auth`). |
| `valuation` | A trusted price (Spec 33 D8): a BUY LIMIT is valued at its limit; every other order needs a usable venue touch, which the service reads itself. A SELL LIMIT is valued at `max(limit, bid)`, a MARKET order at the ask (BUY) or bid (SELL), or at `--reference-price P` when that is higher. Without a usable touch the order is refused with `details.reason`: `unsupported` (the connector has no touch), `missing`, `symbol`, `inverted`, `stale` (more than 5 s from the clock), `inexact` or `no_market_data` ([below](#dnses-sandbox-has-no-market-data)). |
| `price_band` | Never fails. Listed only on a sandbox that has no price band: the band was not checked. |
| `constraints` | Tick, step, min/max quantity and min notional of the instrument. |
| `order_value` | `qty x` the trusted price at most the cap. |
| `max_orders_per_day`, `max_notional_per_day` | The optional daily caps (UTC day). They count every send of the day at its own value, not each id once: an id an older release sent twice (a rejected id resent) counts twice. See Spec 33 section 5.6. |
| `venue_rules` | The connector's own check says that it would send this order. Listed only for a connector that has such a check, for an account that is signed in and an id that was not used. The check reads and sends nothing, so a refused order is not sent: it uses no daily cap and its id stays free (Spec 33 section 5.6). |
| `order_id` | Dry run only: the id was used before. `would_submit` is false, and the check says what `--live` would answer: the first acknowledgement (then `duplicate: true`), `ORDER_DUPLICATE` or `ORDER_UNKNOWN`. |
| `execution_profile` | Dry run only, and only when the account follows an execution profile ([13_exec.md](13_exec.md) section 12): a single order keeps the price that was typed and does not follow it. Always `ok` |
| `send_journal` | The account's send journal reads and writes cleanly; listed only when it fails, and then nothing is sent (Spec 33 section 5.6). |
| `order_audit` | For an id the send journal does not hold: every line of the order audit is a complete row, or a person has checked it. Listed only when it fails, and then this call sends nothing (Spec 33 section 5.6). |

So a `SANDBOX` account of `binance-demo`, `binance-sandbox` or a DNSE sandbox sends with a cap and without
`live_enabled`, and a `LIVE`, `okx-sandbox` or `bybit-sandbox` account needs `live_enabled` **and** the cap. Enabling a `LIVE` account also needs `--live --i-understand-live-risk`.
The right to order, the halt file, `live_enabled`, the cap and the caps currency are read again right before the send. Every submit and cancel
appends one row to `$VT_HOME/connectors/<connector>-<account>.orders.jsonl`; `orders` shows it.
A `MARKET` `--order` may also carry `reference_price` (a decimal string); the explicit
`--reference-price` wins when both are given. It is a floor: it can raise the value the service reads
at the touch, never lower it, and a `LIMIT` order ignores it. The trusted price, its source and the
touch are in `risk.price`, `risk.price_source` and `risk.quote`. A BUY MARKET can still cost more than
its value (a larger order walks the book, and the price can move before the match), a SELL can fill
above it, and fees are not counted. Each SELL LIMIT and MARKET submit, dry or real, reads the touch
once from the account's own venue host, carrying the symbol only.

Before a real send the service records the `client_order_id` in
`$VT_HOME/connectors/<connector>-<account>.sends.jsonl` and never hands that id to the venue again
(Spec 33 D9 and section 5.6). A repeat with the same content returns the first acknowledgement from
the audit with `duplicate: true` and places nothing new; its `status` is the one the venue gave at
the first send, so check the venue (`orders`, `fills`) for the current status. An id with no recorded
answer is `ORDER_UNKNOWN` and the same id with different content is `ORDER_DUPLICATE`: reconcile at the
venue first, and use a new id only once the venue shows no order for this one. This holds for one
`$VT_HOME` and one `<connector>:<account>` name; another home, another machine or a second account
name on the same venue account is not covered (Spec 33 section 5.6).

Every `fills` read, from this command, the API, the web panel or an execution runtime reconcile,
also keeps the page's fills in `$VT_HOME/connectors/<connector>-<account>.fills.jsonl`, one line
per fill id with the venue's decimal strings, and its read position in
`<connector>-<account>.fills.state.json` (both 0600, on this computer only, sent nowhere). It makes
no extra venue call, and the page you get is unchanged: when the journal cannot be written, the
service logs one warning and the page is still returned. The state's `read_through` and `since`
say which span of fills is known to be stored; it is never claimed for `binance` or another
connector without a known reach, and each venue's reach is an assumption, not checked on a real
venue (Spec 33 section 5.7). A damaged, cut or edited journal ends the claim for good, so never
edit a line in place; to start over, move both files away.
If the venue refuses the stored cursor, delete the state file; keep the journal.

A home from before the send journal holds its sent ids only in the order audit. While a line of
`<connector>-<account>.orders.jsonl` is damaged (cut by a crash, joined to the next row, not one
JSON row) and nobody has checked it, every real submit of an id the journal does not hold fails
with `CONNECTOR_CONFIG`, `details.field = "order_audit"`: that call sends nothing, and its
message and `details.damaged` give each line's number and SHA-256. Never edit, empty or delete the
audit or the journal. To clear it: `vth connectors halt`, check at the venue with
`vth connectors orders` and `fills`, add one line per damaged line by hand to
`$VT_HOME/connectors/<connector>-<account>.audit-checked.jsonl`, then `resume`:

```json
{"v": 1, "line": 3, "sha256": "<the 64 hex digits from the error>", "note": "checked at the venue"}
```

Only an exact line matching both the number and the hash clears that line; no command writes this
file. An id still readable in a damaged line stays held (`ORDER_UNKNOWN`). A deleted audit line
cannot be detected (Spec 33 section 5.6). The bundled `fake`, a test
double not for real money, persists orders, fills and the authenticated flag under `$VT_HOME`.

With the fake values below (safe on the command line only because they are fake):

```bash
export VT_HOME=$(mktemp -d)
vth connectors add fake --account main --env sandbox --fields-file - --json <<<'{"api_key":"k","api_secret":"s"}'
vth connectors auth fake:main --json
# -> data.authenticated true
vth connectors submit fake:main --order - --json <<<'{"client_order_id":"c1","symbol":"BTCUSDT","side":"BUY","type":"MARKET","qty":"0.01"}'
# dry run: data.dry_run true, data.would_submit false; the one failing check is max_order_value
vth connectors enable fake:main --max-order-value 1000 --caps-currency USDT --json
vth connectors submit fake:main --order - --live --json <<<'{"client_order_id":"c1","symbol":"BTCUSDT","side":"BUY","type":"MARKET","qty":"0.01"}'
# sent: data.ack.status "FILLED", data.duplicate false
```

Quantities and prices are decimal strings; a JSON number such as `0.01` is refused.

### 4.1 Who may order

`vth` itself decides which connector may place an order; nothing in a plugin, a setting or an account can
add one ([Spec 33](../../specs/33_LIVE_CONNECTORS.md) section 14.11).

| Connector | Orders |
|---|---|
| `binance-demo`, `binance-sandbox`, `dnse-sandbox`, `dnse-lightspeed-api-v2-sandbox` | on the demo host, with a cap |
| `okx-sandbox`, `bybit-sandbox` | after `enable` |
| `binance`, `okx`, `bybit`, `dnse`, `ssi`, `equitysi-demo-connector` | after `enable`, with the official plugin |
| every other connector | none: it reads the account |

`submit --live`, `cancel` and `enable` on a connector that only reads exit 1 with `CONNECTOR_HALTED`,
`details.reason` `orders_refused`, and send nothing:

```text
The connector 'dnse-lightspeed-api-v2' reads the live account only. Nothing was sent. Use the broker's
own app to place or cancel an order.
```

The official plugin must be installed from the catalog (`vth plugins install <package>`) and be unchanged:
one from a folder, or with a changed file, reads the account and places no order. The message then says
why. After an update of a plugin, start `vth serve` again.

### DNSE's sandbox has no market data

`dnse-sandbox` answers 404 to the reads of a stock's rules and of its price band. On this sandbox only:

- tick and lot are those of the shipped Vietnamese stock profiles: 100 VND and 100 shares;
- a LIMIT order is allowed and valued at its own price, so the caps are computed from it. Its checks
  include `price band not checked: the sandbox has no market data`: DNSE may still refuse the price;
- a MARKET order is refused (`details.reason: "no_market_data"`), and so is `instruments`.

Orders sent by one command can be listed by name, cancelled and matched to their fills by the next one.
`fills` lists a finished order as one fill taken from the order itself: its filled quantity at its
average price, marked `Source  order` (`source: "order"` in JSON). When DNSE gives no price, the fill
says `unknown` (`null`), and the page is not kept in the fill journal. Live accounts are unchanged: a
rule that cannot be read refuses the order.

### The caps currency

`--caps-currency C` names the currency the three caps are amounts in: 2 to 10 ASCII letters or
digits, stored upper case (`usdt` is stored `USDT`). A space, punctuation or a non-ASCII look-alike
(a Cyrillic or full-width letter) is refused, never cleaned up. There is no default and nothing is
inferred from the venue or the account currency (OKX reports `USD` for symbols quoted in USDT), so
`enable` needs `--caps-currency` every time it sets the caps; `add` takes it too, and `disable` keeps
it. `accounts`, `account` and the JSON `AccountView` show `caps_currency`; `risk.currency` in a
submit names it. Before valuing an order the service reads the symbol's instrument from the venue
(binance, okx and bybit from their cached instrument list; dnse with one more signed
`GET /market/instruments?symbol=` to the account's DNSE host per submit) and sends only when its quote
currency equals `caps_currency`.

After upgrading, an account added before the caps currency existed has none: it shows
`caps_currency: null`, `doctor` fails its `live_guard` row, and it sends nothing real (dry runs still
work) until you run, with the flags `enable` already needs on a `LIVE` account:

```bash
vth connectors enable <id>:<account> --max-order-value N --caps-currency C
```

Running it confirms that the cap numbers are amounts in `C`. An older build refuses the upgraded
account file instead of ignoring the currency.

## 5. Exit codes

| Exit | Meaning | Codes |
|---|---|---|
| 0 | Success, including a dry run that would not submit | - |
| 1 | The user must change something | `CONNECTOR_CONFIG`, `CONNECTOR_SEND_JOURNAL_MISSING`, `CONNECTOR_NOT_FOUND`, `CONNECTOR_ENVIRONMENT_UNAVAILABLE`, `CONNECTOR_AUTH_REQUIRED`, `CONNECTOR_AUTH_FAILED`, `CONNECTOR_CHALLENGE_EXPIRED`, `RESEND_UNSUPPORTED`, `CONNECTOR_HALTED`, `ORDER_CONSTRAINT`, `ORDER_DUPLICATE`, `ORDER_REJECTED` |
| 2 | A bug | `INTERNAL` |
| 3 | `doctor` found a failing check | (the `vt.connectors.doctor.v1` document, `data.ok: false`) |
| 4 | Cancelled (Ctrl-C or `VT_CANCEL_FILE`) | `CANCELLED`; a submit or cancel cut short is in the audit as `ORDER_UNKNOWN`. Through the gateway, a `submit` (or an `exec run` child) whose HTTP caller disconnected before the send is `CANCELLED` with a `sent: false` row and nothing sent |
| 5 | Retryable: wait, reconcile, retry | `CONNECTOR_RATE_LIMITED` (`details.retry_after`; also an account lock not free within `lock_wait`, with nothing sent), `VENUE_UNAVAILABLE`, `ORDER_UNKNOWN` |
| 6 | `auth` left a step that waits for a person, such as a one-time code | (the `vt.connectors.auth.v1` document, `data.step`) |

`CONNECTOR_AUTH_REQUIRED` carries the step to complete in `details.step`. After exit 5 on `submit` or
`cancel`, reconcile with `orders` and `fills` before sending again: never assume the order was or was
not placed. An error whose outcome may be unknown says so in its message, which ends "Reconcile at
<venue> with open_orders and fills_since before using a new id." Send the intent again under a new
`client_order_id` only once the venue shows no order for the old one.

**An order without an answer** is "result unknown" in `vth connectors orders <id>:<account>`: the venue may
have it. It counts as sent, its id stays used and vth never sends it again. On a demo account the same command
asks the venue for it, by reading only:

- from 90 seconds to 24 hours after the order was sent, for the 5 newest such orders in each call, at most 10
  seconds each. Run the command again when it is too early;
- found: the state is `at_venue` with the venue's order id, and the next `fills`, `orders` and `cancel` use your
  `client_order_id`. `day_over`: the venue lists only today's orders, and the order is of an earlier day;
- any other answer, "no such order" too, leaves it at "result unknown". Look at the venue's own order list then;
- an order of `vth live start` is settled by its session. One of `vth live run` is not looked up: look at the
  venue's own order list;
- a live account is not asked.

`CONNECTOR_SEND_JOURNAL_MISSING` means the send journal of the account is missing or empty while its
order audit holds sent orders: nothing is sent until the journal is restored from a copy or written
back by hand ([Spec 33](../../specs/33_LIVE_CONNECTORS.md) section 5.6).

## 6. The touch source

A connector may publish a **touch** of a symbol: bid, ask, the size at each and the reading time
(`Quote`, [Spec 35](../../specs/35_EXECUTION_MODEL.md) C20). `Capabilities.supports_quote` says
whether the **connector that serves the account** does; `ConnectorService.quote` returns
`None` for a connector that has the flag false without asking it. The execution source reads
the touch through that service call. An algorithm that needs it, such as `best-bid-ask` of the plugin
`equitysi/best-bid-ask`, is refused with `EXEC_NO_QUOTE` when there is none.

| Connector | Touch endpoint | `supports_quote` |
|---|---|---|
| `fake` | in-memory, five ticks either side of the mark | true on both environments (one class) |
| `binance` | `GET /api/v3/ticker/bookTicker` (public; no venue timestamp, stamped at the caller's reading) | `true` on `SANDBOX` and on `LIVE` |
| `okx` | `GET /api/v5/market/ticker` (public; `ts` is the quote's `at`) | `true` on `SANDBOX` and on `LIVE` |
| `dnse` | `GET /price/{symbol}/quotes/latest` (signed market data; G1 depth, prices in thousands of VND scaled to VND, GMT+7 `time` is `at`) | `true` on `SANDBOX` and on `LIVE` |
| `bybit` | `GET /v5/market/tickers?category=spot` (public; the response `time` is the quote's `at`) | `true` on `SANDBOX`; its live connector is not shipped yet |

The touch comes from the connector that serves the account, not from the venue: the endpoint in the
table is the one its plugin reads. The live connectors of binance, okx and dnse declare
`supports_quote` and read the same endpoint at the venue's live host. The live-only `ssi` connector
does not declare it, so a `best-bid-ask` run against an `ssi` account refuses with `EXEC_NO_QUOTE` and
submits nothing. A touch does not cross the environment fence: each connector answers for its own
environment.

A quote read is a read: it writes no order and no audit row, and it is allowed while the account is
halted because the halt stops submits, not reads. A venue whose API publishes no touch keeps the
flag false; `best-bid-ask` then refuses with `EXEC_NO_QUOTE` and submits nothing — never a market order
and never a last-trade price. A published inverted or non-positive touch is returned as the venue
sent it, and the executor refuses it rather than repairing it.

## 7. Follow an account

`vth connectors watch <id>:<account>` holds the venue's event stream open and says when something changed. It runs
until you press Ctrl-C. It only reads: it works on a halted account, sends no order and never asks for a code.

A connector needs an event stream for it. `vth connectors show <id> --json` says whether one has it:
`capabilities.supports_stream` is `true`. Many connectors have none, such as `dnse-sandbox` of the plugin
`equitysi/dnse-sandbox`.

```bash
vth connectors show fake --json | jq .data.capabilities.supports_stream   # true
vth connectors watch fake:main
# state    connecting
# state    waiting  again in 1 s
```

The bundled `fake` has a stream, but nothing answers at its test host, so its watch waits and tries again. At a venue
that answers, `state    live` follows, then `changed  orders` and `changed  account`.

| Event | Meaning |
|---|---|
| `state` | `connecting`, `live`, `waiting` (the connection was lost; the next one opens after `retry_in` seconds) or `signed_out` (sign in with `vth connectors auth`; the watch then goes on by itself) |
| `changed` | vth has read `orders` (the open orders and the fills) or `account` again. After each sign-in both are read once |

An event holds no amount, symbol, order id or account number. Read the part with `vth connectors orders`, `fills` or
`account`. With `--ndjson`, and through `POST /api/v1/cli/stream`, each event is one JSON object:

```json
{"event": "state", "state": "waiting", "retry_in": 4.0}
{"event": "changed", "parts": ["orders"]}
```

- **The end.** Ctrl-C, a cancel of the call or a client that leaves closes the connection to the venue within 5
  seconds; the command ends as `CANCELLED` (exit 4). When the account is removed the command ends within 30
  seconds with `CONNECTOR_CONFIG`, field `account`.
- **No stream.** With a connector that has none the command ends at once with exit 1 and `Error [CONNECTOR_CONFIG]:
  connector '<id>' has no event stream. Read its orders and fills instead.` (field `supports_stream`). Read the orders
  and the account from time to time instead.
- **One watch.** An account has one watch in a process; a second one answers `CONNECTOR_CONFIG`, field `account`.
- **A quiet account.** After 300 seconds without a message vth sends an empty WebSocket ping. With a pong within 20
  seconds the connection stays; without one a new connection opens.
- **What it sends.** One WebSocket to the stream host that the connector names: the sign-in, the names of the
  channels and pings.
- The phone and the bots cannot run it.

## 8. Profit and loss

`vth connectors account <id>:<account>` shows the notional and the unrealized profit of each position and of the
account. With `--day` it also reads the account's fills and shows what the trading day brought: the
realized profit, the fees and the total. The day starts at 00:00 in Vietnam for DNSE and at 00:00 UTC elsewhere.

vth never guesses a figure. One that it cannot know is `-` with the reason in brackets (`null` in
`--json`, with the reason under `unknown`):

| Reason | What it means |
|---|---|
| `no_average_price` | The venue gives no average price. Binance, OKX, Bybit and SSI are not read for one |
| `open_at_day_start` | You held the symbol when the day began, and vth has no price of that moment |
| `fills_not_complete` | vth does not have every fill of the day. Binance fills are never known to be complete |
| `older_position` | You closed a position from before the fills that vth has, so its cost is not known |
| `other_currency`, `fee_in_asset` | A fee or a trade was paid in something other than the account's currency |
| `no_mark`, `bad_mark`, `stale_mark` | The venue gave no usable price, or an old one |
| `other_value` | The venue's value is not quantity times price, as with a contract multiplier |
| `moving` | A fill came while vth was reading. Run the command again |
| `different_venues` | `positions --by symbol` only: the accounts are of more than one venue, so there is no one price |

These commands only read. `--day` cannot be used from the phone.
