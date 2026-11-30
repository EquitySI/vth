# Live export: connect web apps and AI clients

`vth serve` can send live changes (orders, accounts, execution runs, paper trading and backtest
runs) to another app: a web page on another origin, a script or a server, or an MCP client. This
guide says how to create a key, connect each kind of client, reach the server from another
machine, revoke a key and read its usage, and which fields leave the app. The contract is
[Spec 38](../specs/38_LIVE_EXPORT.md).

## What it is

* **Read only.** No export route or tool places, cancels or changes anything, or calls a venue.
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
offers seven read-only tools. A tool whose topic the key lacks is not listed, and calling it
answers "this key does not allow topic <topic>".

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
  paired phone, its start-up output prints a pairing code, a link and a QR code, valid for 5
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

Each topic sends only the fields listed here; no other field is ever sent. Free text (notes,
messages, reasons, warnings, details) is never sent. The same fields go to the stream and to the
MCP tools.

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
* local file paths.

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
