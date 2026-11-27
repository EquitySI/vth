# Spec 38: Live Export (keys, change feed, SSE and MCP)

| | |
|---|---|
| **Status** | Ready. Contract (CCR, decision [D-90](24_DECISIONS_AND_OPEN_QUESTIONS.md)). A change needs a CCR ([Spec 21](21_TEAM_WORKFLOW.md) section 6). |
| **Milestone** | M6 |
| **Code** | `vector_trading/services/export_keys.py`, `vector_trading/services/export/` (`__init__.py`, `events.py`, `feed.py`, `sources.py`, `mcp.py`), `vector_trading/server/export_auth.py`, `vector_trading/server/access_log.py`, `vector_trading/server/routes/export.py`, `vector_trading/server/routes/mcp.py`, `vector_trading/cli/commands/export.py`, `web/src/pages/Connections.tsx` |
| **Amends** | [Spec 26](26_PYTHON_API_AND_VITE_UI.md) sections 2, 3, 4.7, 4.8 and 7 (the export-path Origin rule), [Spec 30](30_MOBILE_REMOTE.md) sections 2 (M-4), 3.1, 3.2, 3.10, 4.2 and 7, [Spec 28](28_CLI_CORE_AND_CLIENTS.md) sections 3 and 4.2, [Spec 31](31_BOT_MODE.md) section 5.3 |
| **Related** | [Spec 33](33_LIVE_CONNECTORS.md) D7 and D11, [Spec 35](35_EXECUTION_MODEL.md) section 11, [Spec 15](15_PAPER_TRADING.md), [Spec 26](26_PYTHON_API_AND_VITE_UI.md) section 7 (error body) |

A user starts `pbt serve`, creates an export key, and connects another web app to a live stream of
changes (SSE) or an AI client to the same server (MCP). This spec fixes every name, number, field
and answer of that export before any code is written.

---

## 1. Purpose and limits

* **Read only.** No export route, stream or tool submits, cancels, halts, resumes, edits, starts,
  stops or deletes anything, calls a venue, saves an account document, loads a plugin or reads a
  file named by its input.
* **No outbound connection.** The export answers requests; it never connects anywhere: no
  telemetry, no webhook, no push.
* **Not a login.** An export key opens the paths under `/api/v1/export/` and nothing else. A
  device token ([Spec 30](30_MOBILE_REMOTE.md)) never opens an export path, and `--allow-origin`
  is not used for export clients.
* **One prefix.** Everything is under `/api/v1/export/`, in the server that `pbt serve` already
  starts, in both modes. No new dependency, service or port.
* **Owner decisions** (recorded in D-90):
  * OD-1: the owner chose that MCP may also act, as separate work with its own CCR. This spec and
    its packages stay read only; no part of them adds an acting tool (section 7.4).
  * OD-2: the key may travel in the URL (`?key=`) only on `GET /api/v1/export/events`.
  * OD-3: export paths are served in remote mode too (section 8).
  * OD-5: no cloud-hosted AI clients for now; clients on this machine or the network that send a
    header.
  * OD-6: the export-path Origin rule of Spec 26 section 4.7 and the remote-mode pass-through of
    Spec 30 section 3.2 are approved.
  * OD-7: the owner accepted account settings and state, without balances or positions, for now.

## 2. Export keys

### 2.1 Format and storage

* A key is `vtk_` + `secrets.token_urlsafe(32)`: 256 random bits, 47 characters, matching
  `KEY_RE = ^vtk_[A-Za-z0-9_-]{43}$`. Secret scanners can match the prefix, and a key never parses
  as a device token.
* The **hint** is the key's last four characters. The **id** is `"k_" + secrets.token_hex(5)`.
* Only `hashlib.sha256(key.encode("ascii")).hexdigest()` is stored, under a unique index, and
  compared with `hmac.compare_digest`. There is no slow hash: the key carries 256 random bits, as
  the device token does. The plain key is returned once, by `create`, and is never logged or
  stored.
* The store is `<home>/export/keys.sqlite3`. `export_dir(home)` is `<home>/export`, mode 0700; the
  file is mode 0600. Each call opens a short-lived connection under a lock, as the device store
  does. Only `pbt export keys create` creates the file; no request does.

```sql
CREATE TABLE IF NOT EXISTS keys (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    key_hash TEXT NOT NULL UNIQUE,
    hint TEXT NOT NULL,
    topics TEXT NOT NULL,
    origins TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT,
    revoked INTEGER NOT NULL DEFAULT 0,
    revoked_at TEXT,
    last_used_at TEXT,
    last_ip TEXT,
    last_origin TEXT,
    last_user_agent TEXT,
    last_route TEXT,
    use_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS key_uses (
    key_id TEXT NOT NULL REFERENCES keys(id) ON DELETE CASCADE,
    ip TEXT NOT NULL,
    origin TEXT NOT NULL,
    user_agent TEXT NOT NULL,
    route TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    count INTEGER NOT NULL,
    PRIMARY KEY (key_id, ip, origin, user_agent, route)
);
```

`topics` and `origins` are sorted JSON lists. Times are ISO-8601 UTC with `Z`.

### 2.2 Grants

* **Name:** 1 to 64 characters, `^[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}$`, unique among keys that are
  not revoked.
* **Topics:** a non-empty subset of `TOPICS = ("orders", "accounts", "executions", "paper",
  "runs")`, deduplicated and sorted. The default is all five.
* **Origins:** exact web origins, checked one by one with the entry rule of `--allow-origin`
  ([Spec 26](26_PYTHON_API_AND_VITE_UI.md) section 4.7, `services/origins.py`; there is no second
  parser): `http(s)://host[:port]`, no path, no wildcard, never `null`. The default is none, so
  every browser page on a foreign origin is refused.
* **Expiry:** optional, 1 to 3650 days after creation. A key is **active** while it is not revoked
  and `now` is before `expires_at`.
* **No editing.** To change a key's topics, origins or expiry, create a new key and revoke the old
  one, so a key's grants never change under a running client.
* **Revoke** one key by exact id, or by name among keys that are not revoked; zero matches raise the
  same not-found error `remote revoke` uses. **Revoke all** revokes every active key. The next
  request with a revoked key gets 401, and its open streams end within 2 s (section 6).

### 2.3 Usage rows

Each request that passes the key check is recorded (step 6 of section 5.3), never with the key:

* per key: `last_used_at`, `last_ip`, `last_origin`, `last_user_agent`, `last_route` and
  `use_count`;
* per client tuple (IP, `Origin`, `User-Agent`, route), up to 50 tuples per key, each with
  `first_seen`, `last_seen` and `count`. A missing origin or user agent is `""`; the user agent is
  cut to 200 characters. Beyond 50, the rows with the oldest `last_seen` are deleted.
* A tuple is written at most once per 60 s: `touch` writes nothing when that tuple's `last_seen`
  is less than 60 s before `now`. So `use_count` and `count` count recorded uses, at most one per
  tuple per minute, not requests.
* The number of open streams per key is held in memory (section 6.2).

**What cannot be known:**

* the person or the app behind a key;
* the real client behind a proxy, NAT or VPN: only the proxy's address is seen;
* whether a key was copied;
* what a client does with the data, such as forwarding it to a model provider.

A client that is not a browser can forge `Origin` and `User-Agent`; only a browser's `Origin` is
trustworthy.

### 2.4 Python interface (`services/export_keys.py`, no web types, no printing)

* `export_dir(home) -> Path`, `KEY_PREFIX = "vtk_"`, `KEY_RE`, `TOPICS`.
* Frozen `ExportKey(id, name, hint, topics, origins, created_at, expires_at, revoked, revoked_at,
  last_used_at, last_ip, last_origin, last_user_agent, last_route, use_count)` and frozen
  `KeyUse(key_id, ip, origin, user_agent, route, first_seen, last_seen, count)`. `key_hash` never
  leaves the module.
* `KeyStore(path)`:
  * `create(name, topics, origins, expires_at, now) -> tuple[ExportKey, str]` (the `str` is the
    plain key);
  * `verify(presented, now) -> ExportKey | None`: `KEY_RE` must match the whole value, then select
    by hash, compare with `hmac.compare_digest`, and require an active key. Unknown, revoked,
    expired and malformed all give `None`;
  * `is_active(key_id, now) -> bool`;
  * `touch(key_id, ip, origin, user_agent, route, now)`;
  * `revoke(id_or_name, now) -> int` and `revoke_all(now) -> int`;
  * `list() -> list[ExportKey]` (newest first) and `uses(key_id) -> list[KeyUse]` (newest
    `last_seen` first);
  * `allowed_origins(now) -> frozenset[str]`: the union of the origins of active keys.

### 2.5 CLI (`cli/commands/export.py`)

The group `export` has a subgroup `keys`. Each command is `@cmd(..., group="export",
gateway=True)`; none streams. Each is in `REFUSED` for the phone ([Spec 30](30_MOBILE_REMOTE.md)
section 4.2) and in `FATHER_DENY` for bots ([Spec 31](31_BOT_MODE.md) section 5.3).

| Path | Schema | Arguments | Output |
|---|---|---|---|
| `export keys create` | `vt.export.key.v1` | `NAME`, `--topic` (repeatable, one of `TOPICS`), `--origin` (repeatable), `--expires-days` (1 to 3650), `--base-url` (an origin, default `http://127.0.0.1:8000`) | `id, name, key, hint, topics, origins, created_at, expires_at, urls{events, events_with_key, mcp}, curl, mcp_config{url, headers{Authorization}}` |
| `export keys list` | `vt.export.keys.v1` | none | `keys[]`: `id, name, hint, topics, origins, created_at, expires_at, state` (`active`, `revoked` or `expired`), `last_used_at, last_ip, last_origin, last_user_agent, use_count` |
| `export keys show` | `vt.export.key.v1` | `ID_OR_NAME` | the row plus `uses[]`; never `key` |
| `export keys revoke` | `vt.export.revoke.v1` | `ID_OR_NAME` or `--all` (exactly one, else a usage error) | `revoked, ids[]` |

* `create` text output: the key in a block, the line "Shown once. The app keeps only its hash.",
  then the URLs. `urls.events` is `<base>/api/v1/export/events`, `urls.events_with_key` is
  `<base>/api/v1/export/events?key=<key>` (present while OD-2 allows `?key=`), `urls.mcp` is
  `<base>/api/v1/export/mcp`; `curl` sends the header; `mcp_config` is
  `{"url": <mcp>, "headers": {"Authorization": "Bearer <key>"}}`.
* After creation the key cannot be shown again; every later view uses the placeholder `<KEY>`.
* `revoke` text: "revoked N key(s); their live streams end within 2 s".
* `list` and `show` never print a key or a hash.

## 3. Topics and fields

### 3.1 Topic table

One positive list per topic: a field not listed is never sent. Free text (notes, messages,
reasons, warnings, details) is excluded everywhere, which also keeps untrusted text away from AI
clients. Adding a field needs a change of this table.

| Topic | Source, read only | Kinds | Fields in `data` | Never sent |
|---|---|---|---|---|
| `orders` | every `<home>/connectors/*.orders.jsonl` | `order.submit`, `order.cancel` | `account`, `environment`, `dry_run`, `client_order_id`, `symbol`, `side`, `type`, `qty`, `limit_price`, `tif`, `reduce_only`, `risk_ok`, `risk_failed` (check names), `sent`, `latency_ms`, `ok`, `status`, `venue_order_id`, `submitted_at`, `duplicate`, `would_submit`, `canceled`, `error_code` | `request.note`, `risk.cap`, `risk.order_value`, `risk.checks[].detail`, `error.message`, `result.warnings` |
| `accounts` | `store.list()` with `redacted()` and `halt_path()`, re-read only when a `*.enc` or `*.halt` file changes | `account.snapshot` (on connect), `account.changed`, `account.halted`, `account.resumed`, `account.removed` | `account`, `connector`, `environment`, `live_enabled`, `halted`, `session_present`, `session_expires_at`, `auth_pending` (bool), `authenticated_at`, `max_order_value`, `max_orders_per_day`, `max_notional_per_day`, `updated_at` | `fields` (names, presence, fingerprints), every field and session value, the pending step, the halt reason, `<home>/connectors/key`, `VT_CONNECTORS_KEY` |
| `executions` | every `<home>/connectors/*.exec.jsonl` | `exec.plan`, `exec.run_started`, `exec.slice_sent`, `exec.slice_duplicate`, `exec.slice_skipped`, `exec.slice_failed`, `exec.cancel_sent`, `exec.run_done`, `exec.run_expired`, `exec.run_stopped` | `account`, `parent_id`, `attempt`, and by row: `symbol`, `side`, `qty`, `algo`, `window_start`, `window_end`, `window_interval_s`, `slice_count`, `profile`, `dry_run`, `index`, `client_order_id`, `price`, `reference_price`, `order_status`, `duplicate`, `code`, `field`, `before_slice`, `filled_qty`, `unfilled_qty`, `halted` | `message`, `reason`, `details`, `options`, the slice list (count only), `content_hash`, `contract_revision`, `schema` |
| `paper` | `<data>/paper.sqlite3` (default path only) | `paper.session`, `paper.fill`, `paper.equity`, `paper.event`, `paper.control` | session: `id`, `started_at`, `alpha`, `profile`, `feed`, `interval`. fill: `fill_id`, `client_id`, `datetime`, `symbol`, `side`, `qty`, `price`, `fee`, `pnl`. equity: `datetime`, `cash`, `positions_value`, `equity`, `drawdown`. event: `id`, `at`, `code`. control: `state`, `flatten_on_stop`, `clear_breaker`, `updated_at`, `updated_by` | session `params`, `config`, `risk`, limits; fill `reason`; event `details`; tables `bars`, `decisions`, `account` |
| `runs` | `runs` table of `vt.sqlite` | `run.created`, `run.state`, `run.deleted` | `id`, `kind`, `alpha`, `dataset`, `profile`, `state`, `created`, `duration_ms` | `source_hash`, `dataset_fingerprint`, `request_json`, `metrics_json`, `diagnostics_json`, `events_json`, `error`, `run_series` |

Projection rules:

* Each projection builds a new dict from named keys and never copies a mapping.
* `orders`: the kind is `order.<action>`; `symbol`, `side`, `type`, `qty`, `limit_price`, `tif` and
  `reduce_only` come from `request`; `risk_ok` is `risk.ok` and `risk_failed` the sorted names of
  the checks whose `ok` is false; `status`, `venue_order_id`, `submitted_at`, `duplicate`,
  `would_submit` and `canceled` come from `result`; `error_code` is `error.code`; `ok` is true when
  `result` is present.
* `executions`: `window_start`, `window_end` and `window_interval_s` come from the `window` object;
  `slice_count` is the length of the slice list.
* `accounts`: `account` is the view's key; `session_present` and `session_expires_at` come from
  `session`; `auth_pending` is true when a pending step exists; `halted` is whether the halt file
  exists.
* Values of type `str`, `int`, `float`, `bool` and `None` are copied; money strings stay strings.
  Any other value is dropped, except the derived `risk_failed` and `slice_count`.
* A row without its time field or kind gives no event and is counted.

### 3.2 Never sent by any topic, route or tool

* credentials and sessions of connector accounts, and the connector encryption key;
* export keys and their hashes;
* device tokens and pairing codes;
* chat text (`chat.sqlite3`), and bot instructions, memory, audit and schedule runs;
* alpha source and parameters;
* market data;
* local file paths.

### 3.3 Destinations

| Destination | Reached by | Data |
|---|---|---|
| A web page at an origin listed on the key | browser `EventSource` or `fetch` to this server's address | SSE events of the key's topics (3.1) |
| A client that is not a browser and holds the key (another app's backend, a script) | HTTP(S) to this server | the same |
| An MCP client holding the key | `POST /api/v1/export/mcp` | tool results: the same projections |
| The MCP client's language model, when hosted: the model provider's service | the client forwards tool results to its model | at most the tool results above; the app cannot see or stop this, so the user docs say it |
| The local user | CLI output; the web UI on the same origin through the gateway | the key once at creation; key rows with hint and usage, never a hash |
| Local files | `<home>/export/keys.sqlite3` (0600); the access log on the console, with `key` redacted | hashes and usage rows; no event data |

The export sends nothing else.

## 4. Change feed

No change-event source exists outside the export. The feed polls the durable stores that every
process writes (server, terminal CLI, desktop CLI child, bots, schedules), so it sees writes from
all of them.

### 4.1 Sources (`services/export/sources.py`)

| Source | Topic | Interval | Reads |
|---|---|---|---|
| `OrdersSource` | `orders` | 1 s | `*.orders.jsonl` under `<home>/connectors/`, in sorted order |
| `ExecutionsSource` | `executions` | 1 s | `*.exec.jsonl` under `<home>/connectors/` |
| `AccountsSource` | `accounts` | 2 s | the account documents and halt files |
| `PaperSource` | `paper` | 2 s | `<data>/paper.sqlite3` |
| `RunsSource` | `runs` | 2 s | the `runs` table of `vt.sqlite` |

* **JSONL** is read by byte offset. A file present at the first poll starts at its current end; a
  file created later starts at 0. Only complete lines are read, at most 4 MiB per poll; a changed
  inode or a size below the offset restarts at 0; a malformed line is skipped and counted. The
  account of an execution file is found by matching `<connector>-<account>.exec.jsonl` against the
  known account keys, then by its first `plan` row; a file with neither is skipped.
* **SQLite** is opened read-only, `sqlite3.connect(f"file:{path}?mode=ro", uri=True,
  timeout=1.0)`, and closed after each poll. The export never calls `services/paper.connect()` or
  opens `services/store.Store`, because both write. Paper rows are read by `rowid` above the
  watermark taken at the first poll (0 for a database that appears later), at most 1000 per table
  per poll; the one-row `control` table is compared on its fields. Runs are compared over the
  newest 200 rows; an id missing from that window is `run.deleted` only when the table no longer
  has it.
* **Accounts** sit behind a file-signature gate: the sorted `(name, mtime_ns, size)` of `*.enc` and
  `*.halt`. Only when it changes are the documents listed with `store.list()`, viewed with
  `redacted()` plus whether `halt_path()` exists, and compared with the previous views. The first
  poll sets the baseline without events. The export never calls `ConnectorService.accounts()`
  (it loads every connector class and fails the whole list when one is not installed), nor any
  method that reaches a venue or saves a document.
* A poll with nothing new does only `stat` calls and one cheap query per database. A source that
  raises is logged once, by exception class only, and the others go on.

### 4.2 Feed (`services/export/feed.py`)

* **Start:** the feed is built in the server's lifespan, not started. It starts on the first export
  request that passes the key check (`ensure_started()`, idempotent): one daemon thread,
  `vt-export-feed`, wakes every 0.25 s and polls each source that is due.
* **Ids:** `"<boot>-<seq>"`. `boot` is 6 hex characters (`secrets.token_hex(3)`) per feed start;
  `seq` counts from 1.
* **Order and time:** events are ordered by when the feed saw the change; `at` is the source's own
  time of the change, ISO-8601 UTC with `Z`.
* **Ring:** the last 1000 events are kept in memory. Nothing is persisted.
* **Subscribers:** each has an `asyncio.Queue` of up to 1000 events, filled through
  `loop.call_soon_threadsafe`. A subscriber 1000 events behind is marked overflowed, gets nothing
  more, and reads an overflow marker after its queued events.
* **Resume:** a `Last-Event-ID` of this boot that is still in the ring replays the later matching
  events (`resumed`). An id that is malformed, from another boot or older than the ring sets
  `reset`.
* **Snapshots** (`account.snapshot`, and the current state of a source) carry the id `""` and are
  sent without an `id:` line, so a client never resumes from one.
* One lock guards the ring, the sequence and the subscribers; sources are polled outside it.
  `stop()` joins the thread for up to 2 s.

**Not sent:** order history from before the feed started (pollers start at the current end; the
`list_orders` tool and the CLI serve history), and venue-side order states, fills, balances and
positions (they need venue polling).

### 4.3 Python interface (`services/export/events.py` pure, and `feed.py`)

* `Change = tuple[str, str, dict[str, Any]]`, meaning `(kind, at, data)`.
* Frozen `ExportEvent(id, topic, kind, at, data)` with `to_dict()` and `to_json()` (compact
  separators, `ensure_ascii=False`). Its JSON is `{"id", "topic", "kind", "at", "data"}`.
* `TopicSpec(name, kinds, fields)` and `TOPICS: Mapping[str, TopicSpec]`, exactly table 3.1; one
  projection function per row type.
* The `Source` protocol: `topic`, `interval_s`, `poll(now) -> list[Change]`,
  `recent(limit, account) -> list[Change]` and `snapshot() -> list[Change]`.
* `Feed(sources, clock)` with `ensure_started()`, `stop()`,
  `subscribe(topics, last_event_id, loop) -> Subscription` (the queue plus `resumed` and `reset`),
  `unsubscribe(sub)`, `recent(topic, limit, after_id) -> list[ExportEvent]` (oldest first) and
  `snapshot(topics) -> list[ExportEvent]`.
* The topic names of `services.export.TOPICS` equal `services.export_keys.TOPICS`.

## 5. Export paths and the key check

### 5.1 Paths

* `EXPORT_PREFIX = "/api/v1/export/"`. A path is an export path when the router path (the decoded
  path the router matches, as in Spec 26 section 4.7) starts with it, compared exactly and with
  case. `/api/v1/export` and `/api/v1/exportx` are not export paths.
* Routes: `GET /api/v1/export/events` (`EVENTS_PATH`, section 6) and `POST /api/v1/export/mcp`
  (`MCP_PATH`, section 7), `GET` and `DELETE` on `MCP_PATH` (405, section 7.1), plus the CORS
  preflight `OPTIONS` on both paths, which is answered before routing (section 5.4).
* Every HTTP route under `EXPORT_PREFIX`, whatever its method, depends on `require_key`
  (section 5.3).
* After every other export route, and before the web UI fallback, `create_app` registers
  `/api/v1/export/{rest:path}` for `GET`, `HEAD`, `POST`, `PUT`, `PATCH`, `DELETE` and `OPTIONS`,
  in both modes. It depends on `require_key`, then answers 404 `NOT_FOUND`. It is in place no
  later than the first export route; until then there is no export route to protect. With it, a
  deferred request never runs a handler that skips the key check, and never reaches the web UI
  fallback. Export routes added later are registered ahead of it.
* `OAUTH_DISCOVERY_PREFIXES = ("/.well-known/oauth-protected-resource",
  "/.well-known/oauth-authorization-server")` are outside the prefix and answer 404 (section 7.3).

### 5.2 The presented key

* `Authorization: Bearer <key>` is accepted on every export route. The scheme is compared without
  case, with one space, as in Spec 30 section 3.2.
* The query parameter `key` is accepted only on `GET /api/v1/export/events` (OD-2), because a
  browser `EventSource` cannot set headers. On any other export path it gets 400
  `KEY_IN_URL_REFUSED`: MCP 2026-07-28 says access tokens must not be in the query string.
* A header key and a query key that differ get 400 `EXPORT_KEY_CONFLICT`.

### 5.3 Check order (`server/export_auth.py`, the dependency `require_key(request) -> ExportKey`)

The guard of Spec 26 section 4.7 answers first. On an HTTP request to an export path it defers two
of its refusals to this check and marks the request. A websocket handshake is never deferred; there
is no export websocket.

* `scope["state"]["vt_foreign_origin"]`: a well-formed `Origin` that is not the request's own, not
  a dev origin and not a listed origin;
* `scope["state"]["vt_cross_site"]`: in local mode, the read rule's refusal reason
  (`fetch_site_cross_site`, `fetch_site_same_site`, `fetch_site_none`, `fetch_site_invalid` or
  `no_fetch_metadata`).

Then, in this order:

1. **Unlisted foreign origin:** `vt_foreign_origin` is set and not in `allowed_origins(now)` (cached
   for 2 s; empty while the key file does not exist): 403 `ORIGIN_NOT_ALLOWED` at once. The
   presented key is not read, no failure is counted and nothing is written.
2. **Failure limiter:** an address that is locked gets 429 `EXPORT_RATE_LIMITED`.
3. **No key:** 401 `EXPORT_KEY_REQUIRED`.
4. **Invalid key:** `verify` (in a worker thread) gives `None`: 401 `EXPORT_KEY_INVALID`, and one
   failure is counted for the address, unless it is a cross-site failure (below).
5. **Origin not on the key:** `vt_foreign_origin` is set and not in `key.origins`: 403
   `ORIGIN_NOT_ALLOWED`.
6. **Usage row:** `touch(key.id, client address, Origin, User-Agent, route path, now)` (section
   2.3); then `request.state.export_key = key`.

Only after step 6 may a route start the feed or subscribe. While `<home>/export/keys.sqlite3` does
not exist, the store is `None`: every key is invalid and no origin is listed. It is checked again on
each call until it exists. No request creates it.

**Cross-site failures are not counted.** In local mode these are the requests whose
`vt_cross_site` holds a Fetch Metadata reason (any reason but `no_fetch_metadata`). Remote mode has
no read rule and sets no mark, so `require_key` applies the test itself: the request has no
`Origin`, and its `Sec-Fetch-Site` headers are present and are not exactly one `same-origin`. A
browser sets that header itself and a page cannot change it. So wrong keys that another site's page
sends without an `Origin` do not count when the browser sends Fetch Metadata. Stated gaps:

* A browser sends no Fetch Metadata over plain HTTP to a LAN address or to a name other than
  `localhost`, and an old browser may send none. There these failures are counted, so a page on
  another site can lock the address of that browser, and with it every client behind the same proxy
  or NAT address.
* A page at an origin that an active key lists reaches the key check, so its wrong keys count.
* A program that is not a browser can send the header and skip the limit. The limit only slows
  wrong keys; the key's 256 random bits are what protect it.

**Failure limit:** 10 failures per client address in 60 s lock that address for 60 s; the answer is
then 429 `EXPORT_RATE_LIMITED` with `Retry-After`. Failures are counted in memory. The address,
here and in the usage rows, is the TCP peer address; `X-Forwarded-For` is never read. So
`pbt serve`, in both modes, and `pbt ui` start uvicorn with `proxy_headers=False`, as
[Spec 30](30_MOBILE_REMOTE.md) section 3.1 does for remote mode. Without it, uvicorn takes the
client address from that header when the peer is `127.0.0.1`, so a local program or proxy would
choose the address.

### 5.4 CORS on export paths only (`ExportCorsMiddleware`)

It acts only on HTTP requests under `EXPORT_PREFIX` that carry `vt_foreign_origin`:

* **Preflight** (`OPTIONS` with `Access-Control-Request-Method`): when the origin is in
  `allowed_origins(now)`, 204 with `Access-Control-Allow-Origin: <origin>`,
  `Access-Control-Allow-Methods: GET, POST, OPTIONS`, `Access-Control-Allow-Headers: authorization,
  content-type, accept, last-event-id, mcp-protocol-version, mcp-method, mcp-name`,
  `Access-Control-Max-Age: 600` and `Vary: Origin`. Otherwise 403 `ORIGIN_NOT_ALLOWED`.
* **Other requests** from an origin in that set: the response gets `Access-Control-Allow-Origin:
  <origin>`, `Vary: Origin` and `Access-Control-Expose-Headers: mcp-protocol-version`.
* **Never** `Access-Control-Allow-Credentials`; the export uses no cookies.
* It sits inside the guard and outside Starlette's `CORSMiddleware`, in both modes.

### 5.5 Errors

The body is that of [Spec 26](26_PYTHON_API_AND_VITE_UI.md) section 7; `details` values are
strings; `problems` is `[]`.

| Status | `kind` | When | `details` | Extra header | `message` (exact) |
|---|---|---|---|---|---|
| 400 | `KEY_IN_URL_REFUSED` | `?key=` on an export path other than `GET` events | `{}` | | `send the key in the Authorization header` |
| 400 | `EXPORT_KEY_CONFLICT` | header key and query key differ | `{}` | | `the key in the URL and the key in the Authorization header differ` |
| 400 | `TOPIC_UNKNOWN` | a `topics` name outside `TOPICS` | `{"topic"}` | | `unknown topic '<t>'; topics: orders, accounts, executions, paper, runs` |
| 401 | `EXPORT_KEY_REQUIRED` | no key | `{}` | `WWW-Authenticate: Bearer` | `an export key is required; create one with: pbt export keys create NAME` |
| 401 | `EXPORT_KEY_INVALID` | unknown, revoked, expired or malformed key (one answer for all) | `{}` | `WWW-Authenticate: Bearer` | `the export key is not valid` |
| 403 | `ORIGIN_NOT_ALLOWED` | step 1, a preflight from an unlisted origin | `{"origin"}` | | `no export key allows requests from pages on <origin>` |
| 403 | `ORIGIN_NOT_ALLOWED` | step 5 | `{"origin"}` | | `this key does not allow requests from pages on <origin>` |
| 403 | `TOPIC_NOT_ALLOWED` | a `topics` name not on the key | `{"topic"}` | | `this key does not allow topic '<t>'` |
| 404 | `NOT_FOUND` | the catch-all of 5.1, after the key check | `{}` | | `not found` |
| 429 | `EXPORT_RATE_LIMITED` | the address is locked | `{"retry_after"}` | `Retry-After: <seconds>` | `too many invalid export keys from this address; try again in <n> s` |
| 429 | `TOO_MANY_STREAMS` | the key already has 4 open streams | `{"limit": "4"}` | | `this key already has 4 open streams; close one first` |
| 503 | `EXPORT_BUSY` | the server already has 32 open export streams | `{"limit": "32"}` | | `the server already has 32 open export streams; try again later` |

### 5.6 Access log

`server/access_log.py` installs `RedactKeyFilter` once on the `uvicorn.access` logger (idempotent
over several `create_app` calls). In the path of each record, every query parameter whose
percent-decoded name is `key` (`key=`, `%6Bey=`) gets the value `REDACTED`; `monkey=` is left
alone. The filter never drops a record. Export requests are not written to the remote audit log,
and usage rows never hold the key.

### 5.7 Why the export-path exception is safe

* The Host rule is unchanged on every path, and the Origin and read rules are unchanged on every
  path outside `/api/v1/export/`.
* A foreign origin that no active key lists gets 403 before the presented key is read. It writes
  nothing, counts no failure and starts nothing; it may refresh the cached origin set, a read of
  the key file at most every 2 s. So such a request can neither probe keys nor count toward the
  lock. A cross-site request without an `Origin` is not counted when it carries Fetch Metadata
  (section 5.3, which states the gaps).
* Every HTTP route under the prefix checks the key, and a catch-all holds the rest of the prefix
  (section 5.1), so a deferred request runs no handler without the key check.
* No export request writes or starts anything before a valid key: no request creates the key file,
  failures are counted in memory, and the usage row and the feed start only after the key check.
  So the exception does not reopen what D-89 closes: cross-site requests that make the server
  act.
* Export routes only read local stores (section 4.1): no venue call, no saved document, no plugin
  loaded.
* CORS is added only on export paths, only for origins listed on an active key, and never with
  credentials.
* An export key never opens the gateway or another route; a device token never opens an export
  route.
* Every cross-site refusal of Spec 26 section 4.7 (by `Origin` or by Fetch Metadata) is deferred the
  same way: only for HTTP requests under `/api/v1/export/`, and there the key decides.

**Leak channels of a key in a URL**, and what limits them:

| Channel | Limit |
|---|---|
| Server access log | the filter of 5.6 |
| Remote audit log | export requests are not written there |
| Proxy logs | use the header form behind a proxy, or the proxy's own redaction; TLS ends at the proxy, which sees URLs and headers alike |
| Browser history | an `EventSource` request is not a navigation; only a pasted URL enters history; the copy UI labels the URL "for EventSource, do not open it in a tab"; `Cache-Control: no-store` |
| `Referer` | the stream is never a page; `Referrer-Policy: no-referrer`; a web app must not put the key in its own page URL |
| Plain HTTP on a network | another machine only over TLS (section 8), a VPN or a tunnel |

The damage of a leaked key is bounded by its topics and origins, its expiry, revocation within
2 s, the `vtk_` prefix that scanners match, and usage rows that show each new client.

## 6. SSE: `GET /api/v1/export/events`

### 6.1 Request

* `?topics=a,b`: a comma list, trimmed and deduplicated. Missing or empty means the key's topics.
  An unknown name gets 400 `TOPIC_UNKNOWN`; a name not on the key gets 403 `TOPIC_NOT_ALLOWED`.
* The key comes from the header, or from `?key=` (section 5.2).
* `Last-Event-ID` (header) resumes (section 4.2).

### 6.2 Limits

* At most 4 open streams per key (429 `TOO_MANY_STREAMS`) and 32 per server (503 `EXPORT_BUSY`).
  The counters are held under a lock and released when the stream ends.
* The route is an async generator; no worker thread is held per stream.
* Keep-alive: the comment `: keep-alive` after 15 s without a frame.
* Revocation check: every 2 s, `is_active(key.id, now)` runs in a worker thread; a key that is
  revoked or expired gets `event: revoked`, and the stream ends. The browser then reconnects, gets
  401 and stops.

### 6.3 Response

Headers: `Content-Type: text/event-stream; charset=utf-8`, `Cache-Control: no-store`,
`X-Accel-Buffering: no`, `Referrer-Policy: no-referrer`, `X-Content-Type-Options: nosniff`, and the
CORS headers of 5.4.

Frames, in this order:

1. `retry: 5000`
2. `event: hello` with `data: {"boot": "<boot>", "topics": [...], "resumed": <bool>}`
3. when not resumed, one frame per snapshot event: `event: <topic>` and `data: <ExportEvent JSON>`,
   without an `id:` line
4. when `reset`, `event: reset` with `data: {}`
5. each event: `id: <id>`, `event: <topic>`, `data: <ExportEvent JSON>`

Control frames: `reset` (an unknown or old `Last-Event-ID`), `revoked` (then the stream ends),
`overflow` (the subscriber fell 1000 events behind; then the stream ends), each with `data: {}`,
and the comment `: keep-alive`.

Example (illustrative values):

```
retry: 5000

event: hello
data: {"boot":"a1b2c3","topics":["orders"],"resumed":false}

id: a1b2c3-7
event: orders
data: {"id":"a1b2c3-7","topic":"orders","kind":"order.submit","at":"2026-11-27T09:00:00Z","data":{"account":"fake:main","symbol":"BTCUSDT","side":"buy","qty":"0.01","ok":true,"status":"accepted"}}
```

## 7. MCP: `POST /api/v1/export/mcp`

An in-house Streamable HTTP endpoint (no MCP library), JSON-RPC over `POST`, protocol pages at
`https://modelcontextprotocol.io/specification/2026-07-28/` (`basic/transports/streamable-http`,
`basic/versioning`, `basic/authorization`, `server/tools`).

### 7.1 Transport

* JSON answers only (`application/json`); no SSE response, no session. `GET` and `DELETE` are
  routes of their own: each checks the key first (section 5.3), so without a key it gets 401, and
  then answers 405 with `Allow: POST`. No `Mcp-Session-Id` is minted, and one that arrives is
  ignored.
* The key travels in `Authorization: Bearer`; `?key=` gets 400 `KEY_IN_URL_REFUSED` (section 5.2).
* The answer echoes `MCP-Protocol-Version` and carries `Cache-Control: no-store`.
* A notification gets 202 with no body. A JSON array (batch) gets -32600, "batches are not
  supported". Invalid JSON gets -32700 with 400.

### 7.2 Versions

`SUPPORTED = ("2026-07-28", "2025-11-25", "2025-06-18", "2025-03-26")`, one constant.

* **2026-07-28 (modern):** the request has `MCP-Protocol-Version: 2026-07-28`, or the `_meta`
  value `io.modelcontextprotocol/protocolVersion`. Methods: `server/discover`, `tools/list`,
  `tools/call`. The header must equal the `_meta` value, `Mcp-Method` must equal `method`, and
  `Mcp-Name` must equal `params.name` for `tools/call`; otherwise 400 with -32020
  (`HeaderMismatch`). An unsupported version gets 400 with -32022 and `data.supported`. An unknown
  method gets 404 with -32601. Each result carries `resultType: "complete"` and the fields the
  2026-07-28 schema requires.
* **2025-11-25, 2025-06-18 and 2025-03-26 (legacy, `initialize`-based):** methods `initialize`,
  `notifications/initialized` (202), `ping` (`{}`), `tools/list`, `tools/call`, served without
  state. `initialize` answers `protocolVersion` (the client's when it is in `SUPPORTED`, else
  `2025-11-25`), `capabilities: {"tools": {"listChanged": false}}`, `serverInfo` and
  `instructions`. A request without `MCP-Protocol-Version` is read as `2025-03-26`.
* Tools only: no resources, prompts or subscriptions. `instructions` says in one sentence that the
  tools read live trading data and change nothing.

### 7.3 Tools

Every tool carries `annotations: {"readOnlyHint": true, "destructiveHint": false,
"idempotentHint": true, "openWorldHint": false}`. Inputs are checked by hand: no extra keys, types
checked, limits enforced; an invalid input gets -32602. Results are `structuredContent`, with the
same JSON as one text content item.

| Tool | Topic | Input | Result |
|---|---|---|---|
| `list_topics` | none | `{}` | the key's topics, with their kinds and fields |
| `recent_events` | the given one, or all of the key's | `topic?`, `limit` 1 to 200 (default 50), `after_id?` | `{"boot", "events": [...]}` from `Feed.recent` |
| `list_orders` | `orders` | `account?` (`<connector>:<account>`), `limit` 1 to 200 (50) | `{"orders": [...]}` from the orders source's `recent` |
| `list_accounts` | `accounts` | `{}` | `{"accounts": [...]}` (snapshot views) |
| `list_executions` | `executions` | `account?`, `parent_id?`, `limit` 1 to 200 (50) | `{"rows": [...]}` |
| `paper_status` | `paper` | `{}` | `{"session", "control", "equity", "fills": [...]}` (the last 20 fills) |
| `list_runs` | `runs` | `alpha?`, `limit` 1 to 100 (20) | `{"runs": [...]}` |

* `tools/list` lists `list_topics`, `recent_events` and the tools whose topic the key allows. A call
  to a tool whose topic the key does not allow returns a tool result with `isError: true` and the
  text "this key does not allow topic <t>".
* An `account` input must parse with `AccountRef.parse`; a tool never builds a path from an input.
* The list is exactly these seven, pinned by a test.

**OAuth discovery:** `GET /.well-known/oauth-protected-resource`,
`/.well-known/oauth-protected-resource/{rest:path}`, `/.well-known/oauth-authorization-server` and
`/.well-known/oauth-authorization-server/{rest:path}` answer 404 with the Spec 26 section 7 body,
kind `NOT_FOUND`, in both modes. They are registered before the web UI fallback, so a client never
takes the HTML page for OAuth metadata. There is no OAuth authorization server.

### 7.4 Acting (not allowed)

No tool acts, and no package of this spec may add one. Acting would need all of these, as a
separate design with its own CCR and a money-path review:

* a separate `act` scope, granted per key and per account, off by default;
* the existing `ConnectorService` order path with its live-enable, caps and halt guards (no new
  path);
* a human confirmation of each action (MCP elicitation, or a pending order the user confirms in the
  CLI or web UI), because an AI client can be steered by text it reads;
* dry run by default;
* an audit row per call, with the key id;
* per-key rate and daily limits below the account caps;
* revoke plus `connectors halt` as the kill switch;
* a CCR to the read-only rules of [Spec 33](33_LIVE_CONNECTORS.md) (D11) and
  [Spec 30](30_MOBILE_REMOTE.md).

## 8. Remote mode (OD-3)

* `RemoteAuthMiddleware` passes an HTTP request to the app without a device token when its router
  path (section 5.1) is an export path or starts with one of `OAUTH_DISCOVERY_PREFIXES`. It matches
  the router path (Starlette's `get_route_path`), never `scope["path"]`: under the root path
  `/api/v1/export`, a match on `scope["path"]` would pass every route without a device token. On
  export paths the key check of section 5 decides; the discovery paths answer 404. They are not
  added to the route table of Spec 30 section 3.2 and are not written to the device audit log.
  Nothing else changes.
* A device token does not open an export path, and an export key does not open any other route.
* Stated gap, DNS rebinding: remote mode does not check host names, and a rebound page's `Origin`
  matches its `Host`, so it passes as the server's own origin and the key's list of origins does not
  apply to it. It still needs a valid key; for such a page the key is the only barrier, as for a
  program that is not a browser.
* Recommended for another machine: `pbt serve --remote --tls`, with the pinned self-signed
  certificate trusted by the client. Other ways: an SSH tunnel or a VPN to a local-mode server, or a
  reverse proxy with a real certificate that forwards only `/api/v1/export/`. Local mode with
  `--allow-remote` on a LAN address is not recommended: the whole gateway has no login.
* Browser rules not run here: an HTTPS page cannot call `http://` on a LAN address (mixed content;
  loopback is exempt), and a browser that gates local-network access may ask the user.

### 8.1 Clients

| Client | Where it reaches | How it sends the key |
|---|---|---|
| `serve` banner | prints `  live export: <base>/api/v1/export/events (create a key: pbt export keys create NAME)` and `  MCP: <base>/api/v1/export/mcp (header Authorization: Bearer <key>)`, in both modes | none |
| Browser `EventSource` on a listed origin | events | `?key=` |
| `fetch`-based SSE reader | events | header (a CORS preflight, which 5.4 answers) |
| MCP client with a static header | mcp | header |
| Web UI page "Connections" (same origin) | the gateway: `export keys create`, `list`, `show`, `revoke` | shows a new key once, masked until revealed, in component state only (never the query cache, browser storage or the URL), with copy buttons for the SSE URL with the key (only while the result has `events_with_key`), the SSE URL plus the header, the `curl` line and the MCP config; lists the keys with their usage and offers Revoke; after creation it shows the URLs without the key; in the desktop app the addresses are those of `http://127.0.0.1:8000`, with "start the server with `pbt serve`" |
| Phone, bots | refused / denied | none |

## 9. Tests

| Test (package) | Proves |
|---|---|
| `tests/python/test_export_keys.py` (EVT-02) | the plain key is not in the database file's bytes; revoked, expired (injected `now`), wrong and malformed keys all verify as `None`; name uniqueness; each bad origin (wildcard, path, `null`, non-ASCII) and bad topic refused; the 50-row cap and the 60 s write rule; `allowed_origins` leaves out revoked and expired keys; modes 0700 and 0600 on POSIX |
| `tests/cli/test_export_keys_cmd.py` (EVT-02) | JSON and text of the four commands; revoke by id, by name and with `--all`; `list` and `show` print no key or hash; the phone scope refuses `export keys list` |
| `tests/python/test_export_events.py` (EVT-03) | every projection on rows of the real shapes; a poison row (`fields`, `session`, `note`, `message`, `details`, `reason`, `warnings`, `options`, `password`, a fake credential) leaks nothing; `TOPICS` equals a literal copy of table 3.1 |
| `tests/python/test_export_feed.py` (EVT-03) | ids, topic filter, resume, reset (other boot, too old, malformed), overflow, a raising source does not stop the others, snapshot id `""`, `recent`, `stop` |
| `tests/python/test_origins_export.py` (EVT-04) | the guard's export-path outcomes: a foreign origin and a read-rule refusal are deferred only under the exact prefix; a websocket handshake there is refused as on any other path; `null`, repeated and malformed origins still get 403; near-misses of the prefix are not export paths |
| `tests/api/test_export_auth.py` (EVT-04) | each step of 5.3, local and remote, on probe routes that the test puts ahead of the app's own routes, so the catch-all never shadows them; 20 requests from an unlisted origin with wrong keys count no failure, and a client with a valid key still gets 200; in both modes the same for 20 cross-site requests without an `Origin` that carry Fetch Metadata, while remote requests without it are counted; `X-Forwarded-For` does not change the address; in remote mode under the root path `/api/v1/export` the gateway still needs a device token; no request creates `keys.sqlite3`; CORS and preflight; 10 failures give 429; an export key does not open `/api/v1/cli`; a device token does not open an export path |
| `tests/api/test_access_log.py` (EVT-04) | `key=` and `%6Bey=` redacted, `monkey=` kept, the filter installed once |
| `tests/python/test_export_sources.py` (EVT-05) | each source on stores written by the real writers; partial lines, truncation, replacement, late files and databases; polls leave database bytes and modification times unchanged; polls succeed with a connector whose every venue method raises and leave `*.enc` files unchanged; an account whose connector is not installed still appears |
| `tests/api/test_export_sse.py` (EVT-06) | the frames of 6.3; resume and reset; 400, 403, 429 and 503; `revoked` within the patched interval; `overflow`; `?key=` only here; remote mode serves the route with an export key and no device token; every HTTP route under the prefix, whatever its method, answers 401 without a key; an unrouted export path gets 401 without a key and 404 `NOT_FOUND` with one, never the web UI |
| `tests/cli/test_serve_export.py` (EVT-06) | the banner line in both modes; local `serve`, `ui` and remote `serve` start uvicorn with `proxy_headers=False` |
| `tests/python/test_export_topics_contract.py` (EVT-06) | the topic names of `services.export.TOPICS` equal `services.export_keys.TOPICS` |
| `tests/python/test_export_mcp.py` (EVT-07) | golden pairs per era (discover, initialize, `tools/list`, `tools/call`, `ping`, notifications); errors -32020, -32022, -32601 with 404, -32602, -32600, -32700; exactly the seven tools with the read-only annotations; topic gating; output keys within table 3.1; tools succeed with a connector whose every venue method raises |
| `tests/api/test_export_mcp_http.py` (EVT-07) | 401 on `GET` and `DELETE` without a key and 405 with one, 202 for a notification, 401 without a key, 400 with `?key=`, a foreign origin listed or not; the discovery paths answer 404 JSON with a built UI and in remote mode |
| `web/tests/connections.test.tsx` (EVT-08) | the list renders with usage; create sends the right argv and shows the key once, masked until revealed; after the panel closes the key is in neither the DOM nor storage; the copy texts are built from the base; revoke and revoke-all; the desktop note |

The route gate of Spec 26 section 4.7 (`tests/api/test_read_guard.py`) treats the export paths as Spec 26 section
4.7 says: a cross-site read of an export path gets the key check's answer, and the four discovery
routes are listed outside `/api/`.

## 10. Checklist

- [ ] A key is stored only as its SHA-256 hash and shown once.
- [ ] Every field that leaves the app is in table 3.1; the poison tests pass.
- [ ] No export request writes, starts or calls anything before a valid key.
- [ ] A foreign origin that no key lists gets 403 before the key is read and counts no failure.
- [ ] Every HTTP route under the prefix checks the key, and the catch-all holds the rest.
- [ ] The remote pass-through matches the router path.
- [ ] The Host, Origin and read rules outside `/api/v1/export/` are unchanged, and the tests of
  Spec 26 section 4.7 pass.
- [ ] A revoked key loses its streams within 2 s.
- [ ] The MCP tool list is exactly the seven read-only tools.
- [ ] The access log never shows a key.
- [ ] `make check` stays network-free.
