# Live export: connect web apps and AI clients

`vth serve` can send live changes (orders, accounts, execution runs, paper trading and backtest
runs) to another app: a web page on another origin, a script or a server, or an MCP client. This
guide says how to create a key, connect each kind of client, reach the server from another
machine, revoke a key and read its usage, which fields leave the app, and how to let an AI client
propose orders that you confirm. The contract is [Spec 38](../specs/38_LIVE_EXPORT.md).

## What it is

* **Read only, unless you grant acting.** No export route or tool places, cancels or changes
  anything, or calls a venue. A key with an act grant may also propose orders over MCP: the
  four acting tools write only to the app's act store, and a person confirms each proposal in a
  terminal ([Letting an AI client act](#letting-an-ai-client-act)).
* **Keyed.** Every request needs an export key. A key opens the paths under `/api/v1/export/` and
  nothing else: not the gateway, not the web UI. A phone's device token does not open them.
* **Served by `vth serve`**, on the same address and port as the web UI, in local and remote mode.
  The stream is `<base>/api/v1/export/events` and MCP is `<base>/api/v1/export/mcp`. `<base>` is
  the server's address, `http://127.0.0.1:8000` by default.
* **No outbound connection.** Clients connect to the server. The export never connects anywhere:
  no telemetry, no webhook, no push.
* **Live, not history.** The feed starts with the first request that passes the key check. From
  then on it sees the changes made by the server, the CLI, the desktop app, bots and schedules.

## Create a key

```bash
vth export keys create my-dashboard \
    --topic orders --topic runs \
    --origin http://localhost:3000 \
    --expires-days 90
```

| Option | Meaning | Default |
|---|---|---|
| `NAME` | 1 to 64 letters, digits, spaces, `.`, `_` or `-`, starting with a letter or digit; unique among keys that are not revoked | required |
| `--topic` | a topic the key may read: `orders`, `accounts`, `executions`, `paper` or `runs` (repeat) | all five |
| `--origin` | the exact origin of a web page that may use the key, `http(s)://host[:port]` with no path (repeat) | none: no page on another origin may use it |
| `--expires-days` | the key stops working after 1 to 3650 days | never |
| `--base-url` | the server address that the printed URLs use, `http(s)://host[:port]` | `http://127.0.0.1:8000` |

The output (the key is masked here):

```text
Key
    vtk_…

Shown once. The app keeps only its hash.

Events           http://127.0.0.1:8000/api/v1/export/events
Events with key  http://127.0.0.1:8000/api/v1/export/events?key=vtk_…
MCP              http://127.0.0.1:8000/api/v1/export/mcp
curl             curl -N -H "Authorization: Bearer vtk_…" http://127.0.0.1:8000/api/v1/export/events

ID       k_14aa6572b5
Name     my-dashboard
Topics   orders, runs
Origins  http://localhost:3000
Expires  2027-02-28T00:29:17Z
```

* **The key is shown once.** The app keeps only its SHA-256 hash, in
  `<home>/export/keys.sqlite3`. If you lose the key, create a new one.
* `--json` prints the same data as JSON, with `key`, `urls.events`, `urls.events_with_key`,
  `urls.mcp`, `curl` and `mcp_config`.
* A key cannot be edited. To change its topics, origins or expiry, create a new key and revoke the
  old one.
* **Keys belong to a home folder**: `--home`, else `VT_HOME`, else the current folder. A server
  started on another folder refuses the key with 401 `EXPORT_KEY_INVALID`. Create keys with the
  same folder as `vth serve`.

**The Connections page** of the web UI does the same. Pick the topics, list the origins, set the
expiry and create. The new key is shown once, masked until you press Reveal. Copy buttons give the
stream URL with the key (for `EventSource`; do not open it in a tab), the header, the `curl` line
and the MCP config. Closing the panel drops the key from the page. The page also lists the keys
with their usage and revokes them.

**In the desktop app**, the Connections page shows the addresses of `http://127.0.0.1:8000`, but the
app starts no server. Start `vth serve` on the app's data folder, or it will not know the keys
you create in the app. The folder is the "Data directory" on the app's Setup page. By default it
is:

| System | Desktop app data folder |
|---|---|
| Linux | `~/.local/share/com.vectortrading.desktop/vector-trading` (under `$XDG_DATA_HOME` when it is set) |
| macOS | `~/Library/Application Support/com.vectortrading.desktop/vector-trading` |
| Windows | `%APPDATA%\com.vectortrading.desktop\vector-trading` |

```bash
vth serve --home ~/.local/share/com.vectortrading.desktop/vector-trading
```

## Start the server

```bash
vth serve
```

Its banner prints both addresses:

```text
  live export: http://127.0.0.1:8000/api/v1/export/events (create a key: vth export keys create NAME)
  MCP: http://127.0.0.1:8000/api/v1/export/mcp (header Authorization: Bearer <key>)
```

## A client that is not a browser

A script, another app's backend or `curl` sends the key in the `Authorization` header:

```bash
export VTH_KEY='vtk_…'   # the key that create printed
curl -N -H "Authorization: Bearer $VTH_KEY" "http://127.0.0.1:8000/api/v1/export/events?topics=orders"
```

`topics` is a comma list. Without it you get every topic of the key. A topic outside the five is
400 `TOPIC_UNKNOWN`; a topic the key does not have is 403 `TOPIC_NOT_ALLOWED`.

**The frames** are server-sent events, each ended by a blank line:

```text
retry: 5000

event: hello
data: {"boot":"750ead","topics":["orders"],"resumed":false}

id: 750ead-1
event: orders
data: {"id":"750ead-1","topic":"orders","kind":"order.submit","at":"2026-11-30T00:29:41.000Z","data":{"account":"fake:main","environment":"SANDBOX","dry_run":false,"client_order_id":"cid-after-ok","symbol":"BTCUSDT","side":"BUY","type":"LIMIT","qty":"0.010","limit_price":"31000.50","tif":"GTC","reduce_only":false,"risk_ok":true,"risk_failed":[],"sent":true,"latency_ms":7,"ok":true,"status":"NEW"}}

id: 750ead-3
event: orders
data: {"id":"750ead-3","topic":"orders","kind":"order.cancel","at":"2026-11-30T00:29:41.000Z","data":{"account":"fake:main","environment":"SANDBOX","dry_run":false,"client_order_id":"cid-after-ok","risk_ok":true,"risk_failed":[],"sent":true,"latency_ms":7,"ok":true,"canceled":true}}
```

1. `retry: 5000`: a browser waits 5 s before it reconnects.
2. `event: hello`: the `boot` id of this server run, your topics, and whether the stream `resumed`.
3. When not resumed, the current state as snapshot frames without an `id:` line. Only `accounts`
   has one: an `account.snapshot` per account. The other topics start empty.
4. Each change: `id: <boot>-<n>`, `event: <topic>` and `data:` with
   `{"id", "topic", "kind", "at", "data"}`. `at` is the time of the change in UTC. `data` holds
   only the fields in [Data that leaves the app](#data-that-leaves-the-app). Numbers are shared by
   all topics, so a stream of one topic has gaps.
5. The comment `: keep-alive` after 15 s without a frame.

**Resume.** Send the last `id:` you read as `Last-Event-ID`:

```bash
curl -N -H "Authorization: Bearer $VTH_KEY" -H "Last-Event-ID: a1b2c3-7" \
    "http://127.0.0.1:8000/api/v1/export/events?topics=orders"
```

* If the id is from this server run and among the last 1000 events, `hello` says
  `"resumed":true` and the events after it follow. No snapshot is sent.
* Otherwise (another server run, too old or malformed), you get the snapshot, then
  `event: reset` with `data: {}`. Events in between are lost: read the current state again, for
  example with the MCP tools.

**The stream ends** after one of these frames, each with `data: {}`:

* `event: revoked`: the key was revoked or has expired. Reconnecting gets 401; stop.
* `event: overflow`: the client fell 1000 events behind. Reconnect with `Last-Event-ID`; expect
  `reset`.

## A web page on another origin

A page on another origin, such as `http://localhost:3000`, can read the stream only when its
**exact** origin is listed on the key (`--origin http://localhost:3000`). `localhost` and
`127.0.0.1` are different origins, and so are two ports of one host. When no active key lists the
page's origin, the browser gets 403 `ORIGIN_NOT_ALLOWED` and the page sees a network error.

`EventSource` cannot set a header, so the key goes in the URL. Listen to each topic by name: a frame
with `event: orders` never reaches `onmessage`.

```js
const key = "vtk_…"; // from your app's settings or backend, never from this page's own URL
const url = "http://127.0.0.1:8000/api/v1/export/events?topics=orders&key=" + encodeURIComponent(key);
const source = new EventSource(url);
source.addEventListener("hello", (e) => console.log("hello", JSON.parse(e.data)));
source.addEventListener("orders", (e) => console.log(JSON.parse(e.data)));
source.addEventListener("reset", () => console.log("events were missed: reload the state"));
source.addEventListener("revoked", () => source.close());
```

`EventSource` reconnects by itself 5 s after a stream ends and sends `Last-Event-ID`. After
`revoked`, that reconnect is refused and `EventSource` stops: 403 `ORIGIN_NOT_ALLOWED` when no
other active key lists the page's origin, else 401. Closing it on `revoked` saves that request.

With `fetch`, the key stays in a header:

```js
const response = await fetch("http://127.0.0.1:8000/api/v1/export/events?topics=orders", {
  headers: { Authorization: "Bearer " + key },
});
const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
let buffer = "";
for (;;) {
  const { value, done } = await reader.read();
  if (done) break;
  buffer += value;
  let end;
  while ((end = buffer.indexOf("\n\n")) >= 0) {
    const frame = buffer.slice(0, end);
    buffer = buffer.slice(end + 2);
    console.log(frame); // "event: orders\ndata: {...}" and the other frames above
  }
}
```

**Keep the key out of the page's own URL.** Do not put it in your app's address, a link or a
bookmark: from there it reaches the browser history, other sites through `Referer`, and server
logs. The stream itself answers with `Referrer-Policy: no-referrer` and `Cache-Control: no-store`,
and the server's access log shows `key=REDACTED`.

## An MCP client

MCP is at `<base>/api/v1/export/mcp`: JSON-RPC over HTTP `POST`, with JSON answers and no session.
The key goes only in the header; `?key=` there is 400 `KEY_IN_URL_REFUSED`. Give your MCP client
this block, which `vth export keys create --json` prints as `mcp_config`:

```json
{
  "url": "http://127.0.0.1:8000/api/v1/export/mcp",
  "headers": { "Authorization": "Bearer vtk_…" }
}
```

The server speaks the MCP versions `2026-07-28`, `2025-11-25`, `2025-06-18` and `2025-03-26`, and
offers seven read-only tools, plus four acting tools for a key with a grant
([Letting an AI client act](#letting-an-ai-client-act)). A read-only tool whose topic the key lacks
is not listed, and calling it answers "this key does not allow topic <topic>".

| Tool | Topic | Input | Result |
|---|---|---|---|
| `list_topics` | none | none | the key's topics with their kinds and fields |
| `recent_events` | the key's | `topic`, `limit` 1 to 200 (50), `after_id` | `boot` and the feed's recent events, oldest first |
| `list_orders` | `orders` | `account` (`connector:account`), `limit` 1 to 200 (50) | recent order submits and cancels |
| `list_accounts` | `accounts` | none | the accounts, without credentials |
| `list_executions` | `executions` | `account`, `parent_id`, `limit` 1 to 200 (50) | recent execution rows |
| `paper_status` | `paper` | none | the paper session, control state, latest equity and last 20 fills |
| `list_runs` | `runs` | `alpha`, `limit` 1 to 100 (20) | recent backtest and optimization runs |

**What the MCP client does with the results is out of the app's reach.** An AI client sends tool
results to its language model. When the model is a hosted service, the results go to the model
provider. The app cannot see or stop this, so give the key only the topics the client needs.

To check the endpoint by hand:

```bash
curl -s -X POST "http://127.0.0.1:8000/api/v1/export/mcp" \
    -H "Authorization: Bearer $VTH_KEY" -H "Content-Type: application/json" \
    -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'
```

## Letting an AI client act

Read this section before you let an AI client propose real orders.

### What acting is

Without a grant, an export key only reads. An **act grant** lets one export key propose on one
account:

1. The AI client proposes an order over MCP. The app stores the proposal; nothing is sent.
2. You confirm it in a terminal on this computer by typing a code that only the terminal shows.
3. The app then sends it once, through the same connector service and the same checks as
   `vth connectors submit --live`: the halt file, the account caps and their currency, the order
   constraints and the send journal.

No MCP tool calls a venue. Of the acting commands, two do, and both run in a terminal:
`export act grant` reads the account's instrument list, and `export actions confirm` makes a dry
run and the send.

In this version:

| Action | Over MCP |
|---|---|
| a buy limit order on a SANDBOX account, on a symbol the grant lists | propose; you confirm |
| a cancel of an order that a proposal of the same key sent | propose, only with `--allow-cancel`; you confirm |
| withdraw its own pending proposal | allowed, no confirmation |
| list its own proposals | allowed |
| a sell order of any type; a market order | refused |
| any order on a LIVE account | refused |
| a cancel of any other order | refused |
| create or widen a grant; halt, resume, enable, disable, add, auth or remove an account; `exec run`; `live run`; paper trading | refused: no tool does it |

**Why only buy limit orders.** A buy limit never pays more than its quantity times its limit price,
before the venue's fees. Every limit checks that number, so the limits hold whatever price the
client writes. Every other order needs a market price that the app reads at send time. A buy
market order can cost more than that value, and a sell can fill above it.

### Where acting works

* Only through `vth serve` in local mode, with both the client and the server on a loopback address
  (`127.0.0.0/8` or `::1`).
* Not in remote mode (`vth serve --remote`), and not on another address
  (`vth serve --host <address> --allow-remote`).
* Not from a web page: a request with an `Origin` header cannot act, even when the key lists that
  origin.

Elsewhere the four acting tools are not listed, and a call to one is refused with `ACT_NOT_LOCAL`
or `ACT_FROM_WEB_PAGE`. The read-only tools work as before.

### Grant a key

You need an active export key and a SANDBOX account with a `max_order_value` cap and a caps
currency (`vth connectors enable ACCOUNT --max-order-value N --caps-currency C`). Then, in a
terminal:

```bash
vth export act grant my-agent fake:main --symbol BTCUSDT=0.01 \
    --max-order-value 500 --max-orders-per-day 5 --max-notional-per-day 1000
```

```text
Grant                 g_8a1040e628
Key                   k_ee6c10589f
Account               fake:main
Mode                  DRY RUN ONLY
State                 active
Max order value       500 USDT
Max orders per day    5
Max notional per day  1000 USDT
Max pending           3
Time in force         DAY, IOC, FOK, GTC
Cancels               not allowed
Created               2026-11-30T14:21:37Z
Expires               2026-12-01T14:21:37Z

Symbols (buy limit orders only)
Symbol   Base  Quote  Max qty per order
BTCUSDT  BTC   USDT                0.01
```

| Option | Meaning | Default |
|---|---|---|
| `KEY` | the export key, by id or name; it must be active | required |
| `ACCOUNT` | `<connector>:<account>`; a LIVE account is refused (`ACT_LIVE_REFUSED`) | required |
| `--symbol SYMBOL=MAX_QTY` | a symbol the client may buy, and the most one order may buy (repeat, 1 to 10) | required |
| `--max-order-value N` | the most one order may pay, in the symbols' quote currency | required |
| `--max-orders-per-day N` | orders per UTC day | required |
| `--max-notional-per-day N` | the value of all orders per UTC day, in the quote currency | required |
| `--max-pending N` | proposals waiting for you at once, 1 to 20 | 3 |
| `--expires-hours H` | the grant ends after 1 to 720 hours | 24 |
| `--mode dry-run\|send` | `dry-run`: a confirm runs every check and sends nothing. `send`: a confirm sends | `dry-run` |
| `--allow-cancel` | the client may also propose cancels of orders its own proposals sent | off |

* **Only in a terminal.** The gateway, and so the web page, refuses `export act grant`; the phone
  refuses it, and the app's bot rules deny it to the app's bots. No MCP tool, export key or web
  page can create or widen a grant. These are rules of the app's own paths. They do not stop a
  program of your user with a shell
  ([What no confirmation stops](#what-no-confirmation-stops)).
* **Symbols.** Each one must be in the account's instrument list. The grant reads that list once,
  the same request as `vth connectors instruments ACCOUNT` (the fake venue makes none).
* **One quote currency, the caps currency.** All symbols must share one quote currency, and the
  grant's value limits are in it. It must be the account's caps currency, exactly, with no
  conversion (USDT, USDC and USD are three currencies). A grant whose symbols are quoted in another
  currency, or on an account without a caps currency or a `max_order_value`, is refused with
  `ACT_INVALID` (`details.field` names it) and nothing is stored. Set both with
  `vth connectors enable ACCOUNT --max-order-value N --caps-currency C`.
* **Below the account caps.** Each limit must be no higher than the account cap of the same name
  (`ACT_ABOVE_ACCOUNT_CAP`). The account caps still apply when the order is sent.
* **Time in force.** The grant stores the values the account's connector supports (the "Time in
  force" line). The client must choose one for each order; there is no default. The Binance, OKX
  and Bybit sandbox connectors support `GTC`, `IOC` and `FOK`. A `GTC` order rests at the venue
  until it fills or is cancelled; `vth export act revoke` lists such orders with their cancel
  command.
* **One grant per key and account.** A second one is refused (`ACT_STATE`). A grant is never
  edited: to change it, revoke it and grant again.
* **It ends** when it expires, when you revoke it, and when its export key is revoked or expires.

`vth export act list` shows the active grants with today's usage; `--all` adds revoked and
expired ones.

**Start with `dry-run`.** Watch what the client proposes and confirm a few in dry-run mode. Grant
again with `--mode send` only when you trust the proposals.

### The limits

| Limit | Value |
|---|---|
| one order | `qty` at most the symbol's `MAX_QTY`; `qty × limit_price` at most `--max-order-value` |
| per UTC day | orders at most `--max-orders-per-day`; their value at most `--max-notional-per-day`. Confirmed, sent and `UNKNOWN` orders of this grant count |
| waiting | at most `--max-pending` unexpired pending proposals, orders and cancels alike |
| calls | every `propose_order` and `propose_cancel` call is refused while the key has 20 or more logged calls in the last 60 seconds (`ACT_RATE_LIMITED`), a retry with a used `request_id` too: it gets the refusal, not its stored proposal. Each acting tool call of the key counts, refused ones included; your own confirms and denies in the terminal or the web page do not. `withdraw_proposal` and `list_proposals` are not limited |
| a proposal | expires 5 minutes after the client makes it (`EXPIRED`) |

The limits are checked when the client proposes and again when you confirm. A cancel proposal
counts only toward `--max-pending`; the daily limits never refuse it. A refusal is `ACT_LIMIT`,
with the limit's name, its maximum, what is used and what was asked. The day counts belong to the
grant, so a new grant starts again from zero; the account caps still count every order of the
account.

### What the client sees

With a grant, `tools/list` adds four tools to the read-only ones:

| Tool | Input | Result |
|---|---|---|
| `propose_order` | `request_id`, `account`, `symbol`, `qty`, `limit_price`, `tif` (`GTC`, `IOC`, `FOK` or `DAY`), all required | the proposal, and the command for you to run |
| `propose_cancel` | `request_id`, `proposal_id` | the same |
| `withdraw_proposal` | `proposal_id` | the proposal, now `WITHDRAWN` |
| `list_proposals` | `state`, `limit` 1 to 100 (20) | this key's proposals |

* `propose_order` has no side or type field: the order is always a buy limit. Any other field
  is refused (see [Acting errors](#acting-errors)). The quantity and the limit price are decimal
  strings.
* `request_id` (8 to 64 letters, digits, `_` or `-`) makes a retry safe: the same `request_id`
  with the same order returns the same proposal, while the grant is active and the key is under
  the call limit.
An answer of `propose_order` or `propose_cancel` also holds `next`, a fixed text with the
proposal id that the client shows you:

```text
Ask the user to run, in a terminal on this computer: vth export actions confirm p3affd2c05f8c
```

### What the acting tools send

This is everything the four acting tools send to the client:

* **`tools/list`:** the four tools' fixed names, descriptions and input schemas, and one more
  fixed sentence in the server's instructions.
* **A proposal**, in every answer that is not a refusal: `id`, `state`, `account`, `action`,
  `mode`; for an order `symbol`, `side`, `type`, `qty`, `limit_price`, `tif` and `reduce_only`;
  for a cancel `target` (the order's proposal id); then `order_value`, `quote`, `created_at`,
  `expires_at` and `outcome`. `outcome` is `null` or empty, or holds only `code` (a fixed error
  code of the app), or only `status` (one of the app's order states), `duplicate` and
  `venue_order_id` (the venue's id for the order). `list_proposals` sends only this key's
  proposals.
* **`next`**, above.
* **A refusal:** `code`, `message` and `details`. The message is a fixed sentence of the app. It
  may repeat an account, a symbol or a proposal id that the client sent or that its own proposals
  hold, a proposal state, a limit name, or the numbers of a limit, such as "this key has 20 or more
  calls in the last 60 s". `details` holds only the keys `account`, `allowed`, `asked`, `field`,
  `limit`, `max`, `state` and `used`. So a refusal can tell the client the grant's symbols with
  their most per order (`ACT_SYMBOL_NOT_GRANTED`), the grant's time-in-force values (a `tif` the
  grant does not hold), a grant limit with today's usage and the amount asked (`ACT_LIMIT`), and
  how many logged calls the key has in the last 60 seconds, your confirms and denies included
  (`ACT_RATE_LIMITED`).
* **A JSON-RPC error** for input that breaks the schema, and the fixed text of a failure inside
  the app ([Acting errors](#acting-errors)).

No acting tool sends the confirmation code, the proposal's digest or random value, an export key
or a key id, a grant id, another key's proposals, or an error message of a connector or venue.
The only text from a venue they send is `venue_order_id`. The tools never call a venue.

### Confirm in a terminal

```bash
vth export actions confirm ID
```

Confirm:

1. checks that the proposal is pending and its grant and key are active;
2. checks that the account is still SANDBOX and that the stored order still fits the grant;
3. makes a fresh dry run through the connector service;
4. shows the screen below, and reads the code from the terminal;
5. checks the account again, then, in one step, checks the code, the grant, the key and the limits,
   and marks the proposal `CONFIRMED`. A proposal is confirmed at most once;
6. on a `dry-run` grant, stops: `CHECKED`. On a `send` grant, sends it once.

The screen of a `send` grant (the code is masked here):

```text
Proposal     p849f0c353f4c
Key          my-agent (k_746dcb39d2)
Age          0 s, expires in 299 s
Account      fake:main (SANDBOX)
Grant        g_ac3c906282 mode SEND
Action       BUY LIMIT 0.001 BTCUSDT @ 30000 GTC (GTC rests until cancelled)
Order value  30 USDT (the most this order can pay)
Limits       max_order_value 500 USDT; max_qty 0.01
Today (UTC)  0 of 5 orders; 0 of 1000 USDT
Dry run      would submit
  ok  halt: no halt file
  ok  live_enabled: not required for a SANDBOX account
  ok  max_order_value: cap 1000
  ok  authenticated: the session is authenticated
  ok  caps_currency: BTCUSDT is quoted in USDT; the caps are in USDT
  ok  valuation: valued at 30000 (limit)
  ok  constraints: the request meets the instrument constraints at price 30000
  ok  order_value: order value 30.000 against cap 1000
  ok  max_orders_per_day: 1 of 10 orders today
  ok  max_notional_per_day: 30.000 of 5000 today
Code         XXXX-XXXX
Type the code to send this order (anything else cancels): XXXX-XXXX
SENT: the venue acknowledged it.
Proposal        p849f0c353f4c
Account         fake:main
Action          BUY LIMIT 0.001 BTCUSDT @ 30000 GTC
State           SENT
Dry run         would submit
Ack             NEW duplicate=False
Venue order id  fake-000001
```

Read the dry run. When a check failed, it says `would be REFUSED` and still asks for the code;
type anything else to stop. On a `send` grant, an order that a check refuses at the send is not
sent; it ends `FAILED`, or `UNKNOWN` when the app cannot prove that (see below). On a `dry-run`
grant, confirm ends `CHECKED` even when a check failed: nothing is sent either way.

* **The code is read from the terminal device** (`/dev/tty`; `CONIN$` on Windows), never from the
  command line, standard input or an environment variable. Without a terminal, confirm fails with
  `ACT_NEEDS_TERMINAL` (exit code 2). The gateway, and so the web page, refuses it; the phone
  refuses it, and the app's bot rules deny it to the app's bots. These rules do not stop a
  program of your user with a shell (below).
* **Why a code.** It is made from the stored proposal and a random value that never leaves the
  app's store, so the MCP client cannot see it or work it out. Typing it is how you say yes to
  this exact proposal. It does not stop other programs of your user on this computer:
  see [What no confirmation stops](#what-no-confirmation-stops).
* **Anything else cancels.** A wrong code is `ACT_CODE_MISMATCH` (exit code 5). An empty line or
  end of input counts as a wrong code. The proposal stays pending until it expires, so you can run
  confirm again.
* `GTC` is shown as "GTC rests until cancelled".

**The outcome:**

| State | Meaning | Exit code |
|---|---|---|
| `CHECKED` | a `dry-run` grant: every check ran and nothing was sent | 0 |
| `SENT` | the venue acknowledged the order or the cancel | 0 |
| `FAILED` | nothing was sent, and the app can prove it | 1 |
| `UNKNOWN` | the order may be at the venue | 3 |
| (cancelled) | you pressed Ctrl-C; see below | 4 |
| (refused) | a check refused it before the send, with an `ACT_` code | 5 |

**`FAILED` is strict.** After an error, confirm records `FAILED` only when every order audit row
that this call added for the order's id says `sent: false` and one of them names the error. For an
order, the send journal and every line of the order audit must also read cleanly, and the journal
must not hold the id. For a cancel, `FAILED` means this call sent nothing. Any doubt gives
`UNKNOWN`, so some orders that never left show `UNKNOWN`.

**Ctrl-C:**

* at the code prompt: nothing is confirmed or sent; the proposal stays pending (exit code 4);
* on a `send` grant, while the send runs: confirm records `UNKNOWN` and prints the reconcile
  commands (exit code 4);
* on a `send` grant, when the send has already returned: confirm keeps its result and records
  the outcome it got (`SENT`, `FAILED` or `UNKNOWN`), with that outcome's exit code;
* on a `dry-run` grant there is no send: confirm records `CHECKED` as soon as the code matches,
  and a later Ctrl-C does not change it.

**Closing the terminal** during the send is not Ctrl-C. The process ends at once and records
nothing, so the proposal stays `CONFIRMED`. The app moves it to `UNKNOWN` (or `FAILED` on a
`dry-run` grant) at the next write to its act store that comes more than 120 seconds after you
typed the code. Every call of the four acting tools writes, `list_proposals` and refused calls
too; so do a grant, a revoke, a deny and most confirms. These only read and do not move it:
`vth export act list`, `vth export actions list`, `show` and `log`, and the client's
`tools/list`. From 121 seconds after you typed the code they already show what that next write
will store: `vth export actions list` and `show` show the proposal `UNKNOWN` (or `FAILED`) with
the outcome code `STALE_CONFIRMED`, `vth export actions list --state UNKNOWN` lists it, and
`vth export act list` counts it in the day's orders as `UNKNOWN` (a `FAILED` one is not counted).
`vth export actions log` lists calls, which have no proposal state, so it shows the same before
and after.

### When the outcome is `UNKNOWN`

The order is never sent again, and it counts against the daily limits. An `UNKNOWN` that confirm
records is final. One that the 120-second rule above records can still change once: if the
confirm that sends the order is still running, it records the outcome it gets. Confirm prints:

```text
UNKNOWN: the order may be at the venue. It is never sent again. Check it with:
  vth connectors orders fake:main --open
  vth connectors fills fake:main
```

1. `vth connectors orders ACCOUNT --open` lists the open orders at the venue and the account's
   order audit. Look for the client order id `mcp-<proposal id>`.
2. `vth connectors fills ACCOUNT` prints the first page of fills. Its output gives a cursor; pass it
   to `--since` for the next page. `--since` takes that cursor, not a time.
3. If the order rests and you do not want it:
   `vth connectors cancel ACCOUNT --client-order-id mcp-<proposal id>`.
4. Do not ask the client to propose the same order again until you know. A new order needs a new
   proposal.

`vth export actions list --state UNKNOWN` lists every proposal in this state.

### One send per order

The order's client order id is `mcp-<proposal id>`. Before the venue call, the connector service
writes it to the account's send journal and never hands that id to the venue again. This holds for
one home folder and one `<connector>:<account>` name. Another home, another machine, or a second
account name on the same venue account keeps its own journal and is not covered.

While a line of the account's order audit is damaged and nobody has checked it, a real send of a
new id is refused and nothing is sent (`CONNECTOR_CONFIG`, field `order_audit`). Confirm then
shows `UNKNOWN` (exit code 3), and the send journal does not hold the id.
[Connectors](cli/11_connectors.md#4-the-live-guard) says how to check and clear the line.

### See and stop

* `vth export actions list [--state S] [--key KEY] [--limit N]` lists proposals, newest first
  (`--limit` 1 to 200, default 50).
* `vth export actions show ID` shows one proposal and its calls.
* `vth export actions deny ID` denies a pending proposal; nothing is sent.
* `vth export actions log [--key KEY] [--since TIME] [--limit N]` lists every acting call, refused
  ones included, newest first (`--since` is an ISO time such as `2026-11-30T00:00:00Z`; `--limit`
  1 to 500, default 100).
* The **Connections page** lists the grants and proposals with their calls, denies, revokes, and
  copies the confirm command. It never grants or confirms.

```text
Proposal       Key           Account    Action                                 Value  State    Created
p3affd2c05f8c  k_ee6c10589f  fake:main  BUY LIMIT 0.001 BTCUSDT @ 30000 GTC  30 USDT  PENDING  2026-11-30T14:21:43Z
```

**The kill switch:**

| Command | Stops | Does not stop |
|---|---|---|
| `vth export actions deny ID` | that pending proposal | every other proposal |
| `vth export act revoke --all` (or `GRANT_ID`, or `--key KEY`) | every new proposal under the revoked grants, their pending proposals (they become `VOIDED`) and every later confirm of them. With `--all`, and with `--key` for that key, every acting call | a proposal already `CONFIRMED` whose send is running; orders resting at the venue. It lists the sent `GTC` and `DAY` orders, each with its `vth connectors cancel` command. It does not list `UNKNOWN` proposals |
| `vth export keys revoke KEY` | every call with that key, read or act, its streams within 2 seconds, and every later confirm of its proposals (`ACT_NOT_GRANTED`) | the same as revoke, and it lists no order. Its pending proposals are not voided: they stay `PENDING` until they expire, but cannot be confirmed |
| `vth connectors halt ACCOUNT` | every new order on the account, from every path: a confirmed order on a `send` grant is not sent, and confirm shows `FAILED` when it can prove that | cancels, a confirmed cancel proposal too; resting orders; the open orders of a running `exec run`; a send already past its last halt check. A confirm on a `dry-run` grant still ends `CHECKED`, its dry run showing the halt; nothing is sent |
| none of them | — | a program of your user with shell, HTTP or browser access (below) |

`vth export act revoke` also works through the gateway, so the web page can stop acting at once.
An unknown grant id, or a `--key` that names no export key and no key of a grant, is
`ACT_NOT_FOUND` and revokes nothing. The phone and a paired laptop or desktop
(`vth serve --remote`) refuse every `export keys`, `export act` and `export actions` command, and
the app's bot rules deny them to the app's bots: stop acting from a terminal on the server.

```text
$ vth export act revoke --all
Revoked 1 grant(s); voided 0 pending proposal(s).

Sent GTC or DAY orders that may still rest at the venue; cancel each with:
  vth connectors cancel fake:main --client-order-id mcp-p3953d2211319

Check the open orders of each account:
  vth connectors orders fake:main --open

Orders with an UNKNOWN outcome are not listed: vth export actions list --state UNKNOWN
```

### What no confirmation stops

This stops an AI client whose only reach is its MCP connection. It does not stop a program that
runs as the same operating-system user:

* with a shell, it can open a pseudo-terminal and type the code, grant itself, or skip MCP and run
  `vth connectors submit --live`;
* with an HTTP tool, it can post that command to the no-login gateway;
* with control of a browser, it can use the web order ticket.

All of that works today, without acting over MCP, because the local gateway has no login. The only
boundary is another operating-system user, or a sandbox with neither this home nor loopback access.
Acting keys belong to clients without shell, HTTP or browser tools.

A reverse proxy on the same computer makes remote requests arrive from loopback. Confirming still
needs the terminal.

**So:** give an acting key only to a client without shell, HTTP or browser tools on this computer,
or run that client as another operating-system user.

### Acting errors

A refused acting call reaches the MCP client in one of three forms:

* **Input that breaks the tool's schema** (a field the tool does not have, a missing field, a
  wrong type, or a value outside its pattern, list or range) is a JSON-RPC error `-32602` with the
  message `invalid arguments for <tool>: <field>`. `<field>` is a field name of the tool, one of
  `side`, `type`, `reference_price` and `reduce_only`, or `fields` (another unknown field) or
  `arguments`. The call log records it as `ACT_INVALID`. The checks of the connection and the
  grant come first, so such a call without them gets `ACT_NOT_LOCAL`, `ACT_FROM_WEB_PAGE` or
  `ACT_NOT_GRANTED` instead.
* **Any other refusal** is a tool result with `isError: true` and
  `{"error": {"code", "message", "details"}}`, the same JSON in its text.
* **A failure inside the app** is a tool result with `isError: true` and only the text
  `the tool could not complete; nothing was sent`.

In the terminal a refusal is the command's error, with exit code 5 (2 for `ACT_NEEDS_TERMINAL`).

| Code | When |
|---|---|
| `ACT_NOT_GRANTED` | no active grant for the key and account; the key or the grant ended before the confirm; a cancel without `--allow-cancel` |
| `ACT_NOT_LOCAL` | remote mode, or a client or server address that is not loopback |
| `ACT_FROM_WEB_PAGE` | the request carries an `Origin` header |
| `ACT_INVALID` | a value the schema allows but a rule refuses, such as a quantity of 0; a `tif` the grant does not hold (`details.allowed`); at grant time, an unknown symbol, mixed quote currencies, an account without `max_order_value` or a caps currency, or symbols not quoted in the caps currency (`details.field: caps_currency`). In the call log, also input that broke the schema (the client got `-32602`) |
| `ACT_SYMBOL_NOT_GRANTED` | the symbol is not in the grant (`details.allowed`: the grant's symbols with their most per order) |
| `ACT_LIMIT` | a grant limit (`details.limit`, `max`, `used`, `asked`) |
| `ACT_RATE_LIMITED` | a `propose_order` or `propose_cancel` call, a retry too, while the key has 20 or more logged calls in the last 60 seconds (your confirms and denies do not count) |
| `ACT_REQUEST_ID_REUSED` | a `request_id` of this key with another order |
| `ACT_NOT_FOUND` | an unknown proposal, another key's, or a cancel target that is not a sent order of this key and account; a revoke of an unknown grant or key |
| `ACT_STATE` | the proposal is not in the state the action needs, or a second active grant for the key and account |
| `ACT_CODE_MISMATCH` | the typed code is wrong |
| `ACT_NEEDS_TERMINAL` | confirm cannot open the terminal |
| `ACT_LIVE_REFUSED` | a grant on, or a confirm for, a LIVE account |
| `ACT_ABOVE_ACCOUNT_CAP` | a grant limit above the account cap of the same name |

## Another machine

* **Recommended, also over a VPN:** `vth serve --remote --tls`. It serves HTTPS with a self-signed
  certificate and prints its fingerprint; the default port is 8765. Without `--host` it picks a VPN
  address first (one in `100.64.0.0/10` or `fd7a:115c:a1e0::/48`), then a LAN address. For another
  VPN, pass its address: `vth serve --remote --tls --host 192.0.2.10`. Export paths need an export
  key and no device token, and an export key opens no other route. On the server machine, with the
  same home folder, create the key with the address the client uses:
  `vth export keys create laptop --base-url https://192.0.2.10:8765`. A client that is not a
  browser trusts the certificate file `<home>/remote/tls/cert.pem`, for example with
  `curl --cacert`.
* **The pairing code is not for export.** Remote mode is also the phone companion server. With no
  paired phone, its start-up output prints a pairing code and a link, and the code is valid for 5
  minutes. A phone paired with that code can watch runs, datasets, paper trading and connectors,
  control paper trading, chat and update the PC. An export client does not need the code. Do not
  share or log the start-up output where others can read it while the code is valid.
* **SSH tunnel:** a server on `127.0.0.1` is reachable only from the same machine, so from another
  machine only through an SSH tunnel. Point the client at `http://127.0.0.1:<local port>`. With
  the name `localhost`, a script's `GET` of the stream gets 403 `CROSS_SITE_REQUEST` unless it sends
  the header `X-Requested-By` (any value).
* **Not recommended:** `vth serve --host <address> --allow-remote` in local mode, on a LAN or a VPN
  address. The traffic is not encrypted, so the key can be read on the network. Worse, the server
  has no login: every device that reaches it can run the gateway commands that the Connections page
  uses, such as `export keys create` (which returns a new key), `list` and `revoke`, without any
  key.
* **Behind a reverse proxy**, forward only `/api/v1/export/`. A proxy that forwards every path to a
  local-mode server gives everyone who reaches the proxy the gateway, with no login. The proxy must
  pass on the client's `Host` (see [Server access](server_access.md)), so start the server with
  `--allow-host <that name>`; an unlisted name gets 400 `HOST_NOT_ALLOWED`, on the export paths too.
  In local mode, through a host name, a script's `GET` of the stream also needs the header
  `X-Requested-By`, or it gets 403 `CROSS_SITE_REQUEST`.
* **Keep the key out of proxy logs:** send it in the header, not as `?key=`, or make the proxy
  redact `key`. The server sees the proxy's address, not the client's, so the usage rows and the
  wrong-key limit apply to the proxy.

[Server access](server_access.md) covers host names, origins and proxies.

## Revoke a key and read its usage

```bash
vth export keys revoke my-dashboard   # by id, or by name among keys that are not revoked
vth export keys revoke --all          # every active key
```

The next request with a revoked key gets 401 `EXPORT_KEY_INVALID`, or 403 `ORIGIN_NOT_ALLOWED`
from a page whose origin no active key lists any more. Its open streams get
`event: revoked` and end within 2 s.

```bash
vth export keys list
vth export keys show my-dashboard
```

`list` shows each key's id, name, last four characters, topics, origins, creation, expiry, state
(`active`, `revoked` or `expired`), last use, last address and use count. `show` adds the last
origin and user agent, and one row per client: address, `Origin`, `User-Agent`, route, first and
last seen, and count. Neither prints a key or a hash.

* A use is recorded at most once a minute per client and route, so the counts are not request
  counts. Up to 50 clients are kept per key.
* **What cannot be known:** the person or app behind a key; the real client behind a proxy, NAT or
  VPN; whether a key was copied; what a client does with the data. A program can send any `Origin`
  and `User-Agent`; only a browser's `Origin` can be trusted.

## Data that leaves the app

Each topic sends only the fields listed here; no other field is ever sent. A topic never sends
free text (notes, messages, reasons, warnings, details). The same fields go to the stream and to
the read-only MCP tools. The four acting tools send proposals and the app's own refusal messages
and details: [What the acting tools send](#what-the-acting-tools-send) lists all of it.

| Topic | Source, read only | Kinds | Fields in `data` | Never sent |
|---|---|---|---|---|
| `orders` | every `<home>/connectors/*.orders.jsonl` | `order.submit`, `order.cancel` | `account`, `environment`, `dry_run`, `client_order_id`, `symbol`, `side`, `type`, `qty`, `limit_price`, `tif`, `reduce_only`, `risk_ok`, `risk_failed` (check names), `sent`, `latency_ms`, `ok`, `status`, `venue_order_id`, `submitted_at`, `duplicate`, `would_submit`, `canceled`, `error_code` | `request.note`, `risk.cap`, `risk.order_value`, `risk.checks[].detail`, `error.message`, `result.warnings` |
| `accounts` | `store.list()` with `redacted()` and `halt_path()`, re-read only when a `*.enc` or `*.halt` file changes | `account.snapshot` (on connect), `account.changed`, `account.halted`, `account.resumed`, `account.removed` | `account`, `connector`, `environment`, `live_enabled`, `halted`, `session_present`, `session_expires_at`, `auth_pending` (bool), `authenticated_at`, `max_order_value`, `max_orders_per_day`, `max_notional_per_day`, `updated_at` | `fields` (names, presence, fingerprints), every field and session value, the pending step, the halt reason, `<home>/connectors/key`, `VT_CONNECTORS_KEY` |
| `executions` | every `<home>/connectors/*.exec.jsonl` | `exec.plan`, `exec.run_started`, `exec.slice_sent`, `exec.slice_duplicate`, `exec.slice_skipped`, `exec.slice_failed`, `exec.cancel_sent`, `exec.run_done`, `exec.run_expired`, `exec.run_stopped` | `account`, `parent_id`, `attempt`, and by row: `symbol`, `side`, `qty`, `algo`, `window_start`, `window_end`, `window_interval_s`, `slice_count`, `profile`, `dry_run`, `index`, `client_order_id`, `price`, `reference_price`, `order_status`, `duplicate`, `code`, `field`, `before_slice`, `filled_qty`, `unfilled_qty`, `halted` | `message`, `reason`, `details`, `options`, the slice list (count only), `content_hash`, `contract_revision`, `schema` |
| `paper` | `<data>/paper.sqlite3` (default path only) | `paper.session`, `paper.fill`, `paper.equity`, `paper.event`, `paper.control` | session: `id`, `started_at`, `alpha`, `profile`, `feed`, `interval`. fill: `fill_id`, `client_id`, `datetime`, `symbol`, `side`, `qty`, `price`, `fee`, `pnl`. equity: `datetime`, `cash`, `positions_value`, `equity`, `drawdown`. event: `id`, `at`, `code`. control: `state`, `flatten_on_stop`, `clear_breaker`, `updated_at`, `updated_by` | session `params`, `config`, `risk`, limits; fill `reason`; event `details`; tables `bars`, `decisions`, `account` |
| `runs` | `runs` table of `vt.sqlite` | `run.created`, `run.state`, `run.deleted` | `id`, `kind`, `alpha`, `dataset`, `profile`, `state`, `created`, `duration_ms` | `source_hash`, `dataset_fingerprint`, `request_json`, `metrics_json`, `diagnostics_json`, `events_json`, `error`, `run_series` |

**Never sent** by any topic, route or tool:

* credentials and sessions of connector accounts, and the connector encryption key;
* export keys and their hashes;
* device tokens and pairing codes;
* chat text (`chat.sqlite3`), and bot instructions, memory, audit and schedule runs;
* alpha source and parameters;
* market data;
* local file paths;
* the other files of a connector account: the send journal (`*.sends.jsonl`), the fill journal and
  its state (`*.fills.jsonl`, `*.fills.state.json`), the account trail (`*.events.jsonl`) and the
  checked-line list (`*.audit-checked.jsonl`). The export does not read them.

## Limits and errors

* No history from before the feed started: the stream sends only later changes. `list_orders`,
  `list_executions`, `list_runs` and `paper_status` read recent rows from the stores.
* Venue balances and positions, and venue-side order states and fills, are not exported.
* At most 4 open streams per key and 32 per server.
* 10 wrong keys from one address within 60 s lock that address out of the export for 60 s.

An HTTP error has the body
`{"error": {"kind", "message", "details", "problems", "request_id"}}`:

| Status | `kind` | Cause | What to do |
|---|---|---|---|
| 400 | `KEY_IN_URL_REFUSED` | `?key=` on a path other than `GET /api/v1/export/events` | send the key in the `Authorization` header |
| 400 | `EXPORT_KEY_CONFLICT` | the header key and the `?key=` key differ, or `key` is repeated | send one key |
| 400 | `TOPIC_UNKNOWN` | a `topics` name outside the five | fix the name (`details.topic`) |
| 401 | `EXPORT_KEY_REQUIRED` | no key | send `Authorization: Bearer <key>` |
| 401 | `EXPORT_KEY_INVALID` | an unknown, revoked, expired or malformed key, or a key from another home folder | check the key and the server's home folder; create a new key |
| 403 | `ORIGIN_NOT_ALLOWED` | no active key lists the page's origin, or this key does not (`details.origin`) | create a key with `--origin <that origin>` |
| 403 | `TOPIC_NOT_ALLOWED` | the key lacks the topic (`details.topic`) | ask for the key's topics only, or create a key with that topic |
| 404 | `NOT_FOUND` | an unknown path under `/api/v1/export/` (after the key check), or an OAuth discovery path | use `/events` or `/mcp`; MCP needs no OAuth, only the header |
| 405 | `METHOD_NOT_ALLOWED` | `GET` or `DELETE` on the MCP path | send MCP messages with `POST` |
| 429 | `EXPORT_RATE_LIMITED` | 10 wrong keys from this address within 60 s | fix the key, then wait `Retry-After` seconds |
| 429 | `TOO_MANY_STREAMS` | the key already has 4 open streams | close a stream first |
| 503 | `EXPORT_BUSY` | the server already has 32 open export streams | try again later |

The MCP path answers JSON-RPC errors in its own body: a body over 64 KiB is 413 with code -32600, a
JSON array (batch) is -32600, invalid JSON is -32700, an unknown method is -32601, and a bad tool
input is -32602.
