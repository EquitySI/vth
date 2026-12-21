# Spec 38: Live Export (keys, change feed, SSE and MCP)

| | |
|---|---|
| **Status** | Ready. Contract (CCR, decision [D-90](24_DECISIONS_AND_OPEN_QUESTIONS.md)). A change needs a CCR ([Spec 21](21_TEAM_WORKFLOW.md) section 6). |
| **Milestone** | M6 |
| **Code** | `vector_trading/services/export_keys.py`, `vector_trading/services/export/` (`__init__.py`, `events.py`, `feed.py`, `sources.py`, `mcp.py`), `vector_trading/server/export_auth.py`, `vector_trading/server/access_log.py`, `vector_trading/server/routes/export.py`, `vector_trading/server/routes/mcp.py`, `vector_trading/cli/commands/export.py`, `web/src/pages/Connections.tsx` |
| **Amends** | [Spec 26](26_PYTHON_API_AND_VITE_UI.md) sections 2, 3, 4.7, 4.8 and 7 (the export-path Origin rule), [Spec 30](30_MOBILE_REMOTE.md) sections 2 (M-4), 3.1, 3.2, 3.10, 4.2 and 7, [Spec 28](28_CLI_CORE_AND_CLIENTS.md) sections 3 and 4.2, [Spec 31](31_BOT_MODE.md) section 5.3 |
| **Related** | [Spec 33](33_LIVE_CONNECTORS.md) D7 and D11, [Spec 35](35_EXECUTION_MODEL.md) section 11, [Spec 15](15_PAPER_TRADING.md), [Spec 26](26_PYTHON_API_AND_VITE_UI.md) section 7 (error body) |

A user starts `vth serve`, creates an export key, and connects another web app to a live stream of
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
* **One prefix.** Everything is under `/api/v1/export/`, in the server that `vth serve` already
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
  does. Only `vth export keys create` creates the file; no request does.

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
* local file paths;
* the other files of a connector account: the send journal (`*.sends.jsonl`), the fill journal and
  its state (`*.fills.jsonl`, `*.fills.state.json`), the account trail (`*.events.jsonl`) and the
  checked-line list (`*.audit-checked.jsonl`). No source, route or tool reads them.

### 3.3 Destinations

| Destination | Reached by | Data |
|---|---|---|
| A web page at an origin listed on the key | browser `EventSource` or `fetch` to this server's address | SSE events of the key's topics (3.1) |
| A client that is not a browser and holds the key (another app's backend, a script) | HTTP(S) to this server | the same |
| An MCP client holding the key | `POST /api/v1/export/mcp` | tool results: the same projections |
| The MCP client's language model, when hosted: the model provider's service | the client forwards tool results to its model | at most the tool results above; the app cannot see or stop this, so the user docs say it |
| The local user | CLI output; the web UI on the same origin through the gateway | the key once at creation; key rows with hint and usage, never a hash |
| Local files | `<home>/export/keys.sqlite3` (0600); `<home>/export/act.sqlite3` (0600, section 7.4); the access log on the console, with `key` redacted | hashes and usage rows; act grants, proposals and their `calls` rows; no event data |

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
  inode or a size below the offset restarts at 0; a malformed line, or one longer than 4 MiB, is
  skipped and counted. A journal that is a link, or not a regular file, is never read; a link is
  logged once, without its path. The account of an execution file is the known account key whose
  `<stem>.exec.jsonl` ([Spec 33](33_LIVE_CONNECTORS.md) section 5.6) is its name, else the account
  its first `plan` row names when that account's `<stem>.exec.jsonl` is its name; a file with
  neither is skipped.
* **SQLite** is opened read-only, `sqlite3.connect(f"file:{path}?mode=ro", uri=True,
  timeout=1.0)`, and closed after each poll. The export never calls `services/paper.connect()` or
  opens `services/store.Store`, because both write. Paper rows are read by `rowid` above the
  watermark taken at the first poll (0 for a database that appears later), at most 1000 per table
  per poll; the one-row `control` table is compared on its fields. Runs are compared over the
  newest 200 rows; an id missing from that window is `run.deleted` only when the table no longer
  has it.
* **Accounts** sit behind a file-signature gate: the sorted `(name, mtime_ns, size, inode)` of
  `*.enc` and `*.halt`, of the link target where one is a link; the inode catches an atomic replace
  within one timestamp tick. Only when it changes are the documents listed with `store.list()`,
  viewed with `redacted()` plus whether `halt_path()` exists, and compared with the previous views.
  The first poll sets the baseline without events. The export never calls
  `ConnectorService.accounts()` (it loads every connector class and fails the whole list when one is
  not installed), nor any method that reaches a venue or saves a document.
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

The guard of Spec 26 section 4.7 answers first. On an HTTP request to an export path it defers one
of its refusals to this check and marks the request: `scope["state"]["vt_foreign_origin"]`, a
well-formed `Origin` that is not the request's own, not a dev origin and not a listed origin. A
websocket handshake is never deferred; there is no export websocket.

Every other refusal of the guard holds on an export path as on any other path: the Host rule, a
repeated, `null` or malformed `Origin`, and, in local mode, the read rule. So in local mode a `GET`
or `HEAD` of an export path without an `Origin` gets 403 `CROSS_SITE_REQUEST` before the key is
read when its `Sec-Fetch-Site` is not exactly one `same-origin`, or, with no Fetch Metadata, when
it carries no `X-Requested-By` header and its Host is not a loopback IP literal. Nothing is
counted for it.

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

**Cross-site failures are not counted.** `require_key` applies the test itself, in both modes: the
request has no `Origin`, and its `Sec-Fetch-Site` headers are present and are not exactly one
`same-origin`. A browser sets that header itself and a page cannot change it. So wrong keys that
another site's page sends without an `Origin` do not count when the browser sends Fetch Metadata.
In local mode the read rule already refuses such a `GET` before the key check, so the test decides
for the other methods and for remote mode, which has no read rule. Stated gaps:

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
`vth serve`, in both modes, and `vth ui` start uvicorn with `proxy_headers=False`, as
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
| 401 | `EXPORT_KEY_REQUIRED` | no key | `{}` | `WWW-Authenticate: Bearer` | `an export key is required; create one with: vth export keys create NAME` |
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
* Only the foreign-`Origin` refusal of Spec 26 section 4.7 is deferred, and only for HTTP requests
  under `/api/v1/export/`, where the key decides. The read rule's refusal by Fetch Metadata is not
  deferred: it holds on export paths too.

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
  tools read live trading data and change nothing. When the acting tools are listed (section
  7.4.4), it adds one fixed sentence, and otherwise it stays this text.

### 7.3 Tools

This section holds for every key. The acting tools of section 7.4.4 are listed only beside these
seven, for a key with an act grant. Every tool of this table carries `annotations:
{"readOnlyHint": true, "destructiveHint": false, "idempotentHint": true, "openWorldHint": false}`.
Inputs are checked by hand: no extra keys, types checked, limits enforced; an invalid input gets
-32602. Results are `structuredContent`, with the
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
* For a key without an active act grant, and for every caller to which section 7.4.4 does not list
  the acting tools, the list is exactly these seven, pinned by a test.

**OAuth discovery:** `GET /.well-known/oauth-protected-resource`,
`/.well-known/oauth-protected-resource/{rest:path}`, `/.well-known/oauth-authorization-server` and
`/.well-known/oauth-authorization-server/{rest:path}` answer 404 with the Spec 26 section 7 body,
kind `NOT_FOUND`, in both modes. They are registered before the web UI fallback, so a client never
takes the HTML page for OAuth metadata. There is no OAuth authorization server.

### 7.4 Acting over MCP

This section is a CCR (decision [D-92](24_DECISIONS_AND_OPEN_QUESTIONS.md)). On purpose, it lifts
the read-only rule of section 1 and OD-1 for one case: a key with an act grant. For a key without a
grant, sections 1, 3.3, 7.3 and 10 hold unchanged. For a key with a grant, its read-only tools
still follow sections 3 and 7.3. In section 5.7, "Export routes only read local stores" no longer
holds for the MCP route: after the key check, an acting call, a refused one included, writes to
`<home>/export/act.sqlite3`. The route still calls no venue, saves no account document, loads no
plugin and writes nothing before a valid key. An acting call with an `Origin` is refused (section
7.4.4), so the export-path exception lets no page act.

**In one line:** MCP only proposes. A person confirms each proposal in a terminal on the same
computer. The confirmation sends through the existing `ConnectorService.submit` and `cancel`, with
every guard of [Spec 33](33_LIVE_CONNECTORS.md) D8. There is no other order path.

**Code:** `vector_trading/services/export/act.py` (the store, `ActStore`),
`vector_trading/services/export/act_send.py` (the confirmation), `vector_trading/cli/commands/export_act.py`
(the commands), and the acting tools in `services/export/mcp.py` and `server/routes/mcp.py`.

**What an AI client may do in v1** (OD-A, OD-B and OD-H of the EVT-10 plan, the owner's answers in
D-92):

| Action | Over MCP |
|---|---|
| a buy limit order on a SANDBOX account, on a symbol the grant lists | propose; a person confirms |
| a cancel of an order that a proposal of the same key sent | propose, only with `allow_cancel`; a person confirms |
| withdraw its own `PENDING` proposal | allowed, no confirmation |
| read its own proposals | allowed |
| a sell order of any type; a market order | refused (OD-H) |
| any order on a LIVE account | refused (OD-B) |
| a cancel of any other order | refused |
| halt, resume, enable, disable, add, auth or remove an account; `exec run`; `live run`; paper start, pause, resume or stop | refused |

Only a terminal confirms (OD-C). Acting is refused in remote mode and on a connection that is not
loopback (OD-D).

#### 7.4.1 Act grants

A grant lets one export key propose on one account. It is off by default, it expires, and anyone
local can revoke it. It is a row of the table `grants` in `<home>/export/act.sqlite3` (mode 0600,
in `export_dir(home)`).

| Field | Value |
|---|---|
| `id` | `g_` + 10 hex characters |
| `key_id` | the export key's id (section 2.1) |
| `account` | `<connector>:<account>` |
| `mode` | `dry-run` (the default) or `send` |
| `allow_cancel` | false unless `--allow-cancel` is given |
| `max_order_value` | a decimal string, in `quote` |
| `max_orders_per_day` | an integer |
| `max_notional_per_day` | a decimal string, in `quote` |
| `max_pending` | an integer, 1 to 20 |
| `symbols` | JSON `{symbol: {"base", "quote", "max_qty"}}`; `max_qty` is the most one order may buy |
| `quote` | the one quote currency of every symbol |
| `tifs` | JSON list of the time-in-force values the account's connector declares |
| `created_at`, `expires_at`, `revoked_at` | ISO-8601 UTC with `Z`; `revoked_at` is empty until a revoke |

**Defaults and bounds** (OD-E):

* expiry: 24 h by default, 1 to 720 h (`GRANT_DEFAULT_HOURS`, `GRANT_MAX_HOURS`);
* `max_order_value`, `max_orders_per_day` and `max_notional_per_day`: required, each positive;
* `max_pending`: 3 by default (`MAX_PENDING_DEFAULT`);
* symbols: 1 to 10, each with a positive `max_qty`, all of one quote currency;
* 20 acting calls per minute per key (`CALLS_PER_MINUTE`);
* a proposal expires 5 minutes after it is made (`PROPOSAL_TTL`).

**Creating a grant.** Only this command creates one:

```
vth export act grant KEY ACCOUNT --symbol SYMBOL=MAX_QTY [--symbol SYMBOL=MAX_QTY ...]
    --max-order-value N --max-orders-per-day N --max-notional-per-day N
    [--max-pending N] [--expires-hours H] [--mode dry-run|send] [--allow-cancel]
```

* It is registered with `gateway=False`, so the runner refuses it through `POST /api/v1/cli`
  ("'export act grant' is not available through the gateway."). The phone refuses it
  ([Spec 30](30_MOBILE_REMOTE.md) section 4.2) and bots are denied it ([Spec 31](31_BOT_MODE.md)
  section 5.3). No MCP tool, export key, web page or route can create or widen a grant.
* `KEY` is a key id or name; the key must be active (`KeyStore.is_active`).
* It reads the account with `ConnectorService.get_account`, which makes no venue call. An account
  without `max_order_value` is `ACT_INVALID` (`field: max_order_value`), and one without a
  `caps_currency` is `ACT_INVALID` (`field: caps_currency`); each message names
  `vth connectors enable`, which sets both.
* **LIVE is refused** with `ACT_LIVE_REFUSED` while `LIVE_ACT_ALLOWED` in `act.py` is `False`
  (OD-B). A test pins it `False`.
* **Each limit is no higher than the account cap** of the same name when that cap is set
  (`ACT_ABOVE_ACCOUNT_CAP`). The account caps still apply at send.
* **The symbols:** it reads the account's instrument list once with
  `ConnectorService.instruments(ACCOUNT)`. This is a venue read run by the person, the same request
  `vth connectors instruments ACCOUNT` makes; the fake makes none. A symbol the list does not hold
  is `ACT_INVALID` with `field: symbol`, and nothing is stored. Each symbol stores its `base` and
  `quote` from the instrument document and its `max_qty` from the flag. Symbols of more than one
  quote currency are `ACT_INVALID` ("list symbols of one quote currency; the value limits are in
  it").
* **The caps currency.** The symbols' quote currency must equal the account's `caps_currency`
  ([Spec 33](33_LIVE_CONNECTORS.md) D8) exactly; nothing is converted, so USDT, USDC and USD are
  three currencies. Otherwise the grant is `ACT_INVALID` (`field: caps_currency`). This check runs
  before the limits are compared with the account caps and before anything is written: no grant
  row, no `calls` row and no act file.
* **The time-in-force values** come from `Capabilities.tifs` of the class that
  `registry.discover()` serves for the account's connector and environment. There is no venue call.
* **One grant per key and account.** A second active grant of the pair is refused with
  `ACT_STATE`. An expired grant of the pair is marked revoked first.
* A grant is never edited. To widen one, revoke it and grant again in a terminal.

**Active** means: not revoked, `now` before `expires_at`, and the key active. Revoking or expiring
the export key (section 2.2) ends the grant too: every `propose` and every confirm checks the key.

**Listing and revoking:**

* `vth export act list [--all]` shows each grant with `state` (`active`, `expired`, `revoked` or
  `key inactive`) and today's usage.
* `vth export act revoke GRANT_ID | --key KEY | --all` (exactly one) is a gateway command, so the
  terminal and the web page can stop acting at once. An unknown `GRANT_ID` is `ACT_NOT_FOUND`.
  `--key` takes a key id or name, active or not, or a key id that only its grants still name; any
  other text is `ACT_NOT_FOUND` and nothing is revoked, voided or logged.
* In remote mode no paired device runs it: the phone (`mobile` scope) and a laptop or desktop
  (`operator` scope) refuse every `export keys`, `export act` and `export actions` command (OD-G
  keeps phone acting and a phone kill switch out of v1). Stop acting from a terminal on the server.

**The effect on proposals in flight:**

* A revoke voids every `PENDING` proposal of the grant (`VOIDED`) in the same transaction.
* A confirm re-checks the grant and the key in the transaction that marks the proposal `CONFIRMED`
  (section 7.4.3), so a proposal shown before a revoke is never sent after it.
* Not stopped: a proposal already `CONFIRMED` whose venue call is running, and orders resting at
  the venue. The revoke returns them as `in_flight` and `maybe_open`. `maybe_open` holds every
  `SENT` order with `tif` `GTC` or `DAY` and no `SENT` cancel, with no time window: binance and okx
  send `DAY` as `GTC`, and a GTC order can rest for weeks. The text prints `vth connectors cancel
  ACCOUNT mcp-<id>` for each one, and `vth connectors orders ACCOUNT --open`.
* Neither list holds an `UNKNOWN` order proposal, though its order may rest at the venue, so a
  revoke does not show it. Find these with `vth export actions list --state UNKNOWN`, and check
  each account with `vth connectors orders ACCOUNT --open`.

#### 7.4.2 Proposals

A proposal is a row of the table `proposals`. It is never updated except for its state, `decided_at`,
`decided_by` and `outcome`, so what is sent is what was shown.

| Field | Value |
|---|---|
| `id` | `p` + 12 hex characters |
| `key_id`, `grant_id`, `account` | the proposing key, its grant and the grant's account |
| `action` | `order` or `cancel` |
| `request_id` | the client's retry key, `^[A-Za-z0-9_-]{8,64}$`; `UNIQUE(key_id, request_id)` |
| `body`, `digest` | the canonical body and its SHA-256 hex digest |
| `order_value` | `qty × limit_price`, exact, in the grant's `quote` (orders only) |
| `state` | one of the ten states below |
| `created_at`, `expires_at` | `expires_at` is `created_at` + 5 minutes |
| `decided_at`, `decided_by` | set by withdraw, deny or confirm |
| `outcome` | JSON with fixed keys: an error `code` and `message`, the dry run's `would_submit` and `problems`, or the ack's `status`, `duplicate` and `venue_order_id` |

**The canonical body** is JSON with sorted keys, no spaces and ASCII only:
`json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)`. Decimals are written
in plain notation without trailing zeros, and never rounded:
`format(d.normalize(valuation.EXACT), "f")` (`connectors/valuation.py`). A bare `normalize()` uses
Python's 28-digit default context, which rounds some values that the field rules allow.
`order_value`, the confirm's check of it and the usage sums are computed exactly too
(`valuation.order_value` and `valuation.exact_sum`); a result that would round is `ACT_INVALID`,
as D8 refuses it. The keys:

* an order: `v` (1), `action` (`"order"`), `account`, `symbol`, `side`, `type`, `qty`, `limit_price`,
  `tif`, `reduce_only`, `client_order_id` and `nonce`;
* a cancel: `v`, `action` (`"cancel"`), `account`, `target` (the id of the order proposal it
  cancels), `client_order_id` and `nonce`.

`client_order_id` is `mcp-<proposal id>`. `nonce` is `secrets.token_hex(16)` and never leaves the
store.

**The order fields:**

* From the client: `symbol`, `qty`, `limit_price` and `tif`, all required.
* Set by the store, never taken from the client: `side` is always `BUY`, `type` always `LIMIT`, and
  `reduce_only` always `false`.
* There is no `reference_price` (OD-H). Any other key, such as `side`, `type`, `reference_price` or
  `reduce_only`, is refused.
* At send, the order also gets `note = "mcp:<proposal id>"`.

**The value rule.** Every limit values an order at `qty × limit_price`, the most a buy limit can
pay. The connector service values a BUY LIMIT the same way, at its `limit_price` with no touch and
no `reference_price` ([Spec 33](33_LIVE_CONNECTORS.md) D8), so the grant limits and the account caps
check one number.

Why only buy limits: a buy limit is the only order whose value needs no market price and is the
most it can pay. Every other order needs a touch that the service reads at send (D8). A BUY MARKET
can cost more than that value, and a SELL can fill above it. The MCP tools make no venue call, so
they cannot read a touch. History: the EVT-10 plan found that the caps used a price the caller
chose (finding F9: a market order was valued at the caller's `reference_price`, and a sell limit
at its limit, which is a floor). D-91 closed that for every caller.

**The field rules** (`ACT_INVALID` unless named otherwise):

* `symbol` matches `^[A-Za-z0-9][A-Za-z0-9._:/-]{0,39}$` and is one of the grant's symbols, an
  exact match with no case folding. Otherwise `ACT_SYMBOL_NOT_GRANTED`, with `details.allowed`:
  each symbol of the grant and its `max_qty`.
* `qty` and `limit_price` match `^(0|[1-9][0-9]{0,17})(\.[0-9]{1,18})?$` and are greater than 0.
* `tif` is one of the grant's `tifs`, with `details.allowed`. It has no default: binance and okx
  send `DAY` as `GTC`, so a default would leave an order resting that the person believes ends with
  the day.
* No value takes free text, and a character outside printable ASCII cannot pass, so an escape
  sequence cannot repaint the confirm screen.

**The digest and the code.** `digest` is the SHA-256 hex digest of the body. The code is its first 8
hex characters, upper case, shown as `XXXX-XXXX` (`digest[:4].upper() + "-" + digest[4:8].upper()`).
The body holds the nonce, which is never sent over MCP, so the client cannot compute the code. No
MCP or gateway output holds the body, the digest, the nonce or the code; the `Proposal` dataclass has
none of them.

**Proposing** (`ActStore.propose`), in this order:

1. the key is active and the grant is active (`ACT_NOT_GRANTED`);
2. fewer than 20 acting calls of the key in the last 60 s (`ACT_RATE_LIMITED`);
3. `request_id`: the same `request_id` with an equal body (ignoring `nonce` and `client_order_id`)
   returns the stored proposal; with another body it is `ACT_REQUEST_ID_REUSED`;
4. the field rules above;
5. a cancel needs `allow_cancel` (`ACT_NOT_GRANTED`) and a `SENT` order proposal of the same key and
   account as `target` (`ACT_NOT_FOUND`);
6. the limits (`ACT_LIMIT`, with `details.limit`, `max`, `used` and `asked`). An order: `qty`
   against the symbol's `max_qty` (`limit: "max_qty"`), the order value against
   `max_order_value`, then `max_pending`, today's orders plus one and today's notional plus this
   order. A cancel: only `max_pending`;
7. the insert, `PENDING`, with `expires_at = now + 5 minutes`.

**Usage** counts, per grant and per UTC day, the `CONFIRMED`, `SENT` and `UNKNOWN` orders and their
notional; the daily limits never refuse a cancel. `max_pending` counts the unexpired `PENDING`
proposals of the grant, orders and cancels alike, so a key never holds more pending proposals than
its grant allows. A confirm takes no pending place.

**The call rate** counts the key's `calls` rows of the last 60 s, except a person's confirm or deny:
a row whose tool is `export actions confirm` or `export actions deny` and whose peer is `terminal`
or `gateway`. So a key at its limit is still refused, while a person can still confirm or deny its
proposals, and those rows add nothing to the key's count.

**The states:**

| State | Meaning | From | Final |
|---|---|---|---|
| `PENDING` | waiting for a person | (insert) | no |
| `WITHDRAWN` | withdrawn by its key (`withdraw_proposal`) | `PENDING` | yes |
| `DENIED` | denied by a person (`vth export actions deny`) | `PENDING` | yes |
| `EXPIRED` | not confirmed within 5 minutes | `PENDING` | yes |
| `VOIDED` | the grant was revoked, or the grant or key was no longer active at confirm | `PENDING` | yes |
| `CONFIRMED` | the code was typed; the send runs | `PENDING` | no |
| `CHECKED` | a `dry-run` grant: the dry run ran and nothing was sent | `CONFIRMED` | yes |
| `SENT` | the venue answered with an ack | `CONFIRMED`, or a recovered `UNKNOWN` (below) | yes |
| `FAILED` | nothing was sent: the order audit row says `sent: false` | `CONFIRMED`, or a recovered `UNKNOWN` (below) | yes |
| `UNKNOWN` | the send may have reached the venue | `CONFIRMED` | yes, except for the running confirm's own `finish` (below); never re-sent |

* Every write transaction first moves each `PENDING` proposal past `expires_at` to `EXPIRED`.
* Every write transaction also moves each proposal left `CONFIRMED` for more than 120 s
  (`STALE_CONFIRMED`, counted from `decided_at`, not from `created_at`) to `UNKNOWN` under a
  `send` grant, or `FAILED` under a `dry-run` grant. So a confirm that died mid-way is never left
  `CONFIRMED` after a restart.
* The read commands report the state this rule gives at the time of the read, as the sweep of a
  write at that time stores it: `vth export actions list` and `show` show such a proposal
  `UNKNOWN` (`FAILED` under a `dry-run` grant) with the outcome `STALE_CONFIRMED`, `list --state`
  selects it by that state, and the daily order count of `vth export act list` counts it as the
  sweep does (a recovered `send` order counts, a recovered `dry-run` one does not). One rule
  function (`stale_recovery` in `act_rules.py`) serves the sweep and the reads. A read writes
  nothing, creates no file and takes no write lock; the stored state changes at the next write
  transaction. Every other state is reported as stored, and `vth export actions log` lists calls,
  which carry no proposal state.
* `finish` records a running confirm's outcome on a `CONFIRMED` proposal, or on one this recovery
  set to `UNKNOWN` while that confirm still ran. That is the only way out of `UNKNOWN`.
* Withdraw and deny move only a `PENDING` proposal; any other state is `ACT_STATE`.

**Idempotency:**

* A retried MCP call with the same `request_id` returns the same proposal.
* A replayed confirm finds the proposal no longer `PENDING`, gets `ACT_STATE`, and nothing reaches
  the venue.
* A replayed send carries the same `client_order_id = mcp-<id>` and `note = mcp:<id>`, so the
  `content_key` (`connectors/models.py`) is equal, and a connector that can find the id again at
  the venue answers `duplicate: true` ([Spec 33](33_LIVE_CONNECTORS.md) D9). `dnse` cannot from
  another service instance (section 7.4.5), and each confirm builds its own, so the single use of
  `begin` is what stops a second send of a proposal.

#### 7.4.3 Confirmation

`vth export actions confirm ID` (`gateway=False`, schema `vt.export.action.v1`) is the only way a
proposal reaches a venue. It runs `confirm(store, service, proposal_id, *, read_code, show)` in
`services/export/act_send.py`, in this order:

1. **Load.** The proposal is `PENDING` and unexpired, with an active grant and key; otherwise the
   store's `ActRefused`.
2. **Check the account, then the stored body against the grant again,** before any venue call, so
   a changed account or a row written by an older or broken build never sends:
   * **the account:** the confirm reads it with `ConnectorService.get_account`, which makes no
     venue call. While `LIVE_ACT_ALLOWED` is `False`, a `LIVE` account is `ACT_LIVE_REFUSED`
     (OD-B): a grant stores only `<connector>:<account>`, and an account can be removed and added
     again as `LIVE` under the same name;
   * **both actions:** the body's `account` is the grant's `account`;
   * **an order:** `side == "BUY"`, `type == "LIMIT"`, `reduce_only` false, a `limit_price`, no
     `reference_price` key, a listed symbol with `qty` at most its `max_qty`, a `tif` among the
     grant's `tifs`, and `order_value == qty × limit_price`;
   * **a cancel** (its body has no order fields): the grant has `allow_cancel`, and `target` is a
     `SENT` order proposal of the same key and account.

   A body that fails its checks is `ACT_INVALID`. Either refusal writes one `calls` row; nothing
   is sent, no dry run is made, and the proposal stays `PENDING` until it expires.
3. **Build the action** from the stored body: an `OrderRequest` with `client_order_id = "mcp-<id>"`
   and `note = "mcp:<id>"`, or, for a cancel, the target id `mcp-<target id>`.
4. **A fresh dry run** (orders): `ConnectorService.submit(account, request, dry_run=True)`, with no
   `reference_price`. It runs every guard check and writes its order audit row with `dry_run: true`.
   A `ConnectorError` is shown and raised again; the proposal stays `PENDING`.
5. **Show** the screen, on the terminal device: the proposal id, the key's name and id, its age and
   the time left; the account and its environment; the grant id and mode (`DRY RUN ONLY` or `SEND`);
   the action (`BUY LIMIT`, quantity, symbol, limit price and time in force, with "GTC rests until
   cancelled" for `GTC`; or the target order of a cancel); the order value in the grant's quote
   currency, as "the most this order can pay", against `max_order_value`, and the symbol's
   `max_qty`; today's orders and notional against the grant limits; each dry-run check, ok or
   failed; and the code. Every value is rendered from the stored body; a character outside
   printable ASCII is shown as `\xNN`.
6. **Read the code from the terminal device,** never from argv, stdin or an environment variable:
   `/dev/tty` on POSIX, `CONIN$` and `CONOUT$` on Windows. When the device cannot be opened, the
   command fails with `ACT_NEEDS_TERMINAL` ("confirm needs an interactive terminal on this
   computer"), exit code 2.
7. **The account again, then one transaction.** With the code typed, the confirm first repeats the
   account check of step 2, with the same refusal. Then `ActStore.begin` (`BEGIN IMMEDIATE`)
   re-checks, in order: the proposal is `PENDING` (`ACT_STATE`); it has not expired (else
   `EXPIRED`, then `ACT_STATE`); the typed code, with `-` removed and upper-cased, equals the
   digest's code by `hmac.compare_digest` (else `ACT_CODE_MISMATCH`, and it stays `PENDING`); the
   key and the grant are active (else `VOIDED`, then `ACT_NOT_GRANTED`); the grant limits, counted
   again (`ACT_LIMIT`; it stays `PENDING`). Then it marks the proposal `CONFIRMED`, with
   `decided_at` and `decided_by = "terminal"`. It is single use.
8. **A `dry-run` grant** stops here: `CHECKED`, with the dry run's `would_submit` and `problems`.
   Nothing is sent.
9. **A `send` grant** calls `ConnectorService.submit(account, request, dry_run=False)` with no
   `reference_price`, or `ConnectorService.cancel(account, "mcp-<target id>")`. Every guard of D8
   runs again inside the service, under the account lock (section 7.4.5). Then:
   * an ack: `SENT`, with the ack's `status`, `duplicate` and `venue_order_id`;
   * a `ConnectorError`: the call's newest order audit row (`service.audit(account).read()`)
     decides. For an order it is the newest row with `action` `submit`, `dry_run: false` and
     `client_order_id` `mcp-<id>`; for a cancel, the newest row with `action` `cancel` and
     `client_order_id` `mcp-<target id>` (section 7.4.6). A cancel of the order carries the
     order's id, so the id alone does not name the row. `sent: false` gives `FAILED`, with the
     error's `code` and `message`; anything else, no such row included, gives `UNKNOWN`;
   * any other exception (an interruption): `UNKNOWN`, recorded, then raised again.

**`UNKNOWN` is final** once its confirm has ended (section 7.4.2). It counts against the limits
and is never re-sent; a new order needs a new proposal. The output prints the two reconcile
commands ([Spec 33](33_LIVE_CONNECTORS.md) D9): `vth connectors orders ACCOUNT --open` and
`vth connectors fills ACCOUNT` (its `--since` takes the cursor of the previous page).

**Output:** stdout gets the proposal and its final state, the dry-run summary, the ack and, for
`UNKNOWN`, the reconcile commands: Markdown by default, JSON with `--json`. It never holds the code.

**`vth export actions list|show|deny|log`** are gateway commands for the terminal and the web page:
`list [--state S] [--key KEY] [--limit N]` (1 to 200, default 50), `show ID` (with the proposal's
`calls` rows), `deny ID`, and `log [--key KEY] [--since ISO] [--limit N]` (1 to 500, default 100).
The web page lists, denies, revokes and copies the confirm command; it never confirms (OD-C).

#### 7.4.4 MCP acting tools

**When they are listed.** `tools/list` adds the four acting tools to the read-only tools of section
7.3 only when all of these hold:

* the key has an active grant;
* the connection is local: the server is not in remote mode, and both the client address and the
  server address are loopback IP literals (`127.0.0.0/8` or `::1`). A name that is not an IP literal
  is not loopback. So `vth serve --host <LAN IP> --allow-remote` lists no acting tool;
* the request carries no `Origin` header, listed on the key or not. So a browser page never acts,
  and the export-path exception of section 5 never reaches acting.

Otherwise the list is the seven tools of section 7.3, and a call to an acting tool is refused.

**The tools.** Inputs are checked by hand with `additionalProperties: false`, as in section 7.3.
Decimals are JSON strings.

| Tool | Input | Annotations | Result (`structuredContent`, also as one text item) |
|---|---|---|---|
| `propose_order` | exactly `request_id`, `account`, `symbol`, `qty`, `limit_price` and `tif` (`GTC`, `IOC`, `FOK` or `DAY`), all six required, none with a default | `readOnlyHint: false`, `destructiveHint: false`, `idempotentHint: true`, `openWorldHint: true` | `{"proposal": {...}, "next": "Ask the user to run, in a terminal on this computer: vth export actions confirm <id>"}` |
| `propose_cancel` | `request_id`, `proposal_id` (`^p[0-9a-f]{12}$`) | as `propose_order`, with `destructiveHint: true` | as `propose_order` |
| `withdraw_proposal` | `proposal_id` | `readOnlyHint: false`, `destructiveHint: false`, `idempotentHint: true`, `openWorldHint: false` | `{"proposal": {...}}` |
| `list_proposals` | `state` (one of the ten, optional), `limit` (1 to 100, default 20) | the read-only set of section 7.3 | `{"proposals": [...]}`, this key's only |

* `propose_order` has no `side`, `type`, `reference_price` or `reduce_only`: the order is always a
  buy limit. Any of them gets -32602.
* `proposal` holds `id`, `state`, `account`, `action`, `mode`, the normalized fields (with
  `side: "BUY"` and `type: "LIMIT"`), `order_value`, the grant's `quote`, `created_at`,
  `expires_at` and `outcome` (an error `code`, or the ack's `status`, `duplicate` and
  `venue_order_id`). It never holds a digest, a nonce or a code.
* The descriptions and `instructions` are fixed texts; no result text is copied into them.
  `propose_order`'s description: "Propose a buy limit order on a symbol your grant lists. A person
  confirms it in a terminal on this computer; nothing is sent before that. The order value is qty
  times limit_price." The extra `instructions` sentence: "The propose tools only create proposals:
  a person confirms each one in a terminal on this computer, and nothing is sent before that."
* Annotations are hints that a client may ignore; the server enforces every rule itself.

**The order of the checks** for an acting tool call:

1. the caller is not local: `ACT_NOT_LOCAL`;
2. the request carries `Origin`: `ACT_FROM_WEB_PAGE`;
3. no active grant: `ACT_NOT_GRANTED`. For `propose_order` it is a grant of the key for the
   call's `account`; the other three tools take no `account`, so for them it is any grant of the
   key (the listing rule above);
4. the input schema: -32602, recorded as `ACT_INVALID`;
5. the store's checks (section 7.4.2). For `propose_cancel`, the store takes the account from the
   target proposal (an unknown target, or another key's, is `ACT_NOT_FOUND`) and checks the grant
   of that account.

A refusal from steps 1 to 3 or from the store is a tool result with `isError: true` and
`structuredContent: {"error": {"code", "message", "details"}}`, `details` with fixed keys only.

**No venue call.** No MCP tool calls a venue or `ConnectorService`, so section 7.3's rule that no
tool calls a venue holds for every tool. Both eras of section 7.2 serve the tools. There is no
elicitation, no `input_required` result and no `requestState`: MCP form elicitation exposes the
question to the client, which produces the answer, so the server cannot tell a person's answer from
the client's.

#### 7.4.5 Limits and concurrency

* **The grant limits** are checked in `propose` and counted again in `begin`, each inside
  `BEGIN IMMEDIATE`, which allows one writer across processes. SQLite connections use `timeout=5`,
  and no venue call runs inside a transaction.
* **The account caps** are checked by `ConnectorService.submit` under the per-account lock of
  [Spec 33](33_LIVE_CONNECTORS.md) D8. Inside the per-instance `asyncio.Lock`, the whole `submit`
  or `cancel`, its order audit row included, holds a file lock on
  `<home>/connectors/locks/<stem>.lock` (the account's file stem, Spec 33 section 5.6), shared by
  every process on the home. It
  polls every 50 ms for up to `lock_wait` seconds (30 by default, on the injected monotonic clock).
  A wait that runs out is `CONNECTOR_RATE_LIMITED` with `retry_after` 1, audited, and nothing is
  sent. The lock does not close every gap; the docstring of
  `vector_trading/connectors/service.py` states them. Two matter here: a process that dies between
  the venue write and its row leaves no row, and a connector that keeps its ids in memory (`dnse`)
  sends a repeated id from another instance as a new order.
* **One value.** Every order is valued at `qty × limit_price` in the grant's `quote`. The grant
  limits, the screen and the account caps see the same number. Per symbol, `qty` is at most
  `max_qty`, a bound that needs no price and no currency.
* **The currency.** The account caps are amounts in the account's `caps_currency`, and a grant's
  `quote` equals it (section 7.4.1), so the grant limits and the caps count in one currency. The
  connector service also sends an order only when its symbol is quoted in that currency
  ([Spec 33](33_LIVE_CONNECTORS.md) D8).
* **Rate:** 20 acting calls per minute per key (`ACT_RATE_LIMITED`); a person's confirm and deny do
  not count (section 7.4.2).
* **Restart:** all state is in SQLite and in the order audit file, so nothing resets.

#### 7.4.6 Audit

Every acting call is a row of the table `calls`, refusals included. So is every confirm, deny,
revoke and outcome.

| Field | Value |
|---|---|
| `seq` | an increasing integer |
| `at` | ISO-8601 UTC with `Z` |
| `key_id` | the export key's id |
| `tool` | the MCP tool or the command |
| `proposal_id` | the proposal, when there is one |
| `result` | `ok` or an error code |
| `peer` | the client address, `terminal` or `gateway` |
| `detail` | JSON with fixed keys only |

* **Never stored:** the key, the code, the nonce or free text.
* **Which refusals are rows:** every refusal of the acting code. A request that the guard of
  [Spec 26](26_PYTHON_API_AND_VITE_UI.md) section 4.7 or `require_key` refuses never reaches it.
* **The order audit:** every submit and cancel also writes its row in
  `<home>/connectors/<stem>.orders.jsonl`. A submit row, the dry run's included,
  carries `client_order_id` `mcp-<id>` and `note` `mcp:<id>`. A cancel row carries the target's id,
  `mcp-<target id>`, and no request, so no note, as every cancel row does; only the `calls` rows
  tie it to the cancel proposal.
* **Where to read it:** `vth export actions log` and the Connections page.

#### 7.4.7 Kill switch

| Command | Stops | Does not stop |
|---|---|---|
| `vth export act revoke --all` | every acting call, every `PENDING` proposal (voided) and every later confirm | a proposal already `CONFIRMED`; orders resting at the venue. It lists the `SENT` `GTC` and `DAY` ones, each with `vth connectors cancel ACCOUNT mcp-<id>`, and no `UNKNOWN` order proposal (section 7.4.1) |
| `vth export keys revoke K` (section 2.5) | every call with that key, read or act, and its SSE streams within 2 s | the same; it lists no order |
| `vth connectors halt ACCOUNT` | every new submit on the account from every path; a running `exec run` stops at its next child | cancels; resting orders; the open children of a running `exec run`; a send already past `_recheck_at_send` |
| none of them | — | a process of the user with shell, HTTP or browser access (section 7.4.8) |

#### 7.4.8 What this does not protect against

This stops an AI client whose only reach is its MCP connection. It does not stop a program that
runs as the same operating-system user:

* with a shell, it can open a pseudo-terminal and type the code, grant itself, or skip MCP and run
  `vth connectors submit --live`;
* with an HTTP tool, it can post that command to the no-login gateway;
* with control of a browser, it can use the web order ticket.

All of that works today, without acting over MCP, because the local gateway has no login. The only
boundary is another operating-system user, or a sandbox with neither this home nor loopback access.
Acting keys belong to clients without shell, HTTP or browser tools.

A reverse proxy on the same computer makes remote requests arrive from loopback
([Spec 30](30_MOBILE_REMOTE.md) M-4 says the same). Confirming still needs the terminal.

#### 7.4.9 Staged rollout

Accounts are SANDBOX or LIVE ([Spec 34](34_SANDBOX_LIVE_SPLIT.md)); paper is not offered.

| Stage | What | Gate |
|---|---|---|
| 1 | grants in the default `dry-run` mode | EVT-11 to EVT-17 merged |
| 2 | `--mode send` on SANDBOX accounts (the fake connector, venue testnets) | the user's own choice per grant |
| 3 | LIVE accounts | a later card after OD-B, with a money-path review, which flips `LIVE_ACT_ALLOWED` in `act.py` (pinned `False` by a test) |

#### 7.4.10 Errors

`ActRefused(code, message, details)`. In the CLI it is the envelope error of
[Spec 13](13_CLI.md); over MCP it is the tool error result of section 7.4.4. `details` keys are
fixed; the ones named here are the only ones a client may rely on.

| Code | When | Exit code |
|---|---|---|
| `ACT_NOT_GRANTED` | no active grant for the key and account (for an MCP tool without an `account`, no active grant of the key, section 7.4.4); the key or the grant is not active at confirm; a cancel without `allow_cancel` | 5 |
| `ACT_NOT_LOCAL` | an acting tool in remote mode, or from a client or server address that is not loopback | 5 |
| `ACT_FROM_WEB_PAGE` | an acting tool call that carries an `Origin` header | 5 |
| `ACT_INVALID` | a field rule or an extra key; an order value or a usage sum that would round; a stored body that fails the confirm re-check; at grant time, an unknown symbol (`details.field`), symbols of more than one quote currency, an account without `max_order_value` or `caps_currency`, or symbols not quoted in the account's `caps_currency` (`field: caps_currency`); a `tif` the grant does not hold (`details.allowed`) | 5 |
| `ACT_SYMBOL_NOT_GRANTED` | the symbol is not in the grant; `details.allowed` lists each symbol of the grant and its `max_qty` | 5 |
| `ACT_LIMIT` | a grant limit: `max_qty`, `max_order_value`, `max_pending` (orders and cancels), `max_orders_per_day` or `max_notional_per_day`; `details.limit`, `max`, `used` and `asked` | 5 |
| `ACT_RATE_LIMITED` | the key's 21st acting call within 60 s; a person's confirm and deny do not count | 5 |
| `ACT_REQUEST_ID_REUSED` | a `request_id` of this key with another body | 5 |
| `ACT_NOT_FOUND` | an unknown proposal, another key's proposal, or a cancel target that is not a `SENT` order of this key and account; a revoke of an unknown grant, or with `--key` that names no export key and no key id of a grant | 5 |
| `ACT_STATE` | the proposal is not in the state the action needs (the state is named), or a second active grant for the pair | 5 |
| `ACT_CODE_MISMATCH` | the typed code is not the proposal's code | 5 |
| `ACT_NEEDS_TERMINAL` | `confirm` cannot open the terminal device | 2 |
| `ACT_LIVE_REFUSED` | a grant on, or a confirm for, a LIVE account while `LIVE_ACT_ALLOWED` is `False` | 5 |
| `ACT_ABOVE_ACCOUNT_CAP` | a grant limit above the account cap of the same name | 5 |

## 8. Remote mode (OD-3)

* `RemoteAuthMiddleware` passes an HTTP request to the app without a device token when its router
  path (section 5.1) is an export path or starts with one of `OAUTH_DISCOVERY_PREFIXES`. It matches
  the router path (Starlette's `get_route_path`), never `scope["path"]`: under the root path
  `/api/v1/export`, a match on `scope["path"]` would pass every route without a device token. On
  export paths the key check of section 5 decides; the discovery paths answer 404. They are not
  added to the route table of Spec 30 section 3.2 and are not written to the device audit log.
  Nothing else changes.
* A device token, or a laptop's sign-in cookie, does not open an export path, and an export key does
  not open any other route.
* No paired device manages export: the `mobile` and `operator` scopes refuse every `export keys`,
  `export act` and `export actions` command. Create, list and revoke keys, and stop acting, from a
  terminal on the server.
* No acting tool is listed in remote mode, and a call to one is `ACT_NOT_LOCAL` (section 7.4.4).
* Stated gap, DNS rebinding: remote mode does not check host names, and a rebound page's `Origin`
  matches its `Host`, so it passes as the server's own origin and the key's list of origins does not
  apply to it. It still needs a valid key; for such a page the key is the only barrier, as for a
  program that is not a browser.
* Recommended for another machine: `vth serve --remote --tls`, with the pinned self-signed
  certificate trusted by the client. Other ways: an SSH tunnel or a VPN to a local-mode server, or a
  reverse proxy with a real certificate that forwards only `/api/v1/export/`. Local mode with
  `--allow-remote` on a LAN address is not recommended: the whole gateway has no login.
* Browser rules not run here: an HTTPS page cannot call `http://` on a LAN address (mixed content;
  loopback is exempt), and a browser that gates local-network access may ask the user.

### 8.1 Clients

| Client | Where it reaches | How it sends the key |
|---|---|---|
| `serve` banner | prints `  live export: <base>/api/v1/export/events (create a key: vth export keys create NAME)` and `  MCP: <base>/api/v1/export/mcp (header Authorization: Bearer <key>)`, in both modes | none |
| Browser `EventSource` on a listed origin | events | `?key=` |
| `fetch`-based SSE reader | events | header (a CORS preflight, which 5.4 answers) |
| MCP client with a static header | mcp | header |
| Web UI page "Connections" (same origin) | the gateway: `export keys create`, `list`, `show`, `revoke` | shows a new key once, masked until revealed, in component state only (never the query cache, browser storage or the URL), with copy buttons for the SSE URL with the key (only while the result has `events_with_key`), the SSE URL plus the header, the `curl` line and the MCP config; lists the keys with their usage and offers Revoke; after creation it shows the URLs without the key; in the desktop app the addresses are those of `http://127.0.0.1:8000`, with "start the server with `vth serve`" |
| Phone, a paired laptop or desktop (remote mode), bots | refused / denied | none |

## 9. Tests

| Test (package) | Proves |
|---|---|
| `tests/python/test_export_keys.py` (EVT-02) | the plain key is not in the database file's bytes; revoked, expired (injected `now`), wrong and malformed keys all verify as `None`; name uniqueness; each bad origin (wildcard, path, `null`, non-ASCII) and bad topic refused; the 50-row cap and the 60 s write rule; `allowed_origins` leaves out revoked and expired keys; modes 0700 and 0600 on POSIX |
| `tests/cli/test_export_keys_cmd.py` (EVT-02) | JSON and text of the four commands; revoke by id, by name and with `--all`; `list` and `show` print no key or hash; the phone scope refuses `export keys list` |
| `tests/python/test_export_events.py` (EVT-03) | every projection on rows of the real shapes; a poison row (`fields`, `session`, `note`, `message`, `details`, `reason`, `warnings`, `options`, `password`, a fake credential) leaks nothing; `TOPICS` equals a literal copy of table 3.1 |
| `tests/python/test_export_feed.py` (EVT-03) | ids, topic filter, resume, reset (other boot, too old, malformed), overflow, a raising source does not stop the others, snapshot id `""`, `recent`, `stop` |
| `tests/python/test_origins_export.py` (EVT-04) | the guard's export-path outcomes: a foreign origin is deferred only under the exact prefix; a cross-site read without an `Origin` is still refused there; a websocket handshake there is refused as on any other path; `null`, repeated and malformed origins still get 403; near-misses of the prefix are not export paths |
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
4.7 says: a read of an export path from a foreign origin gets the key check's answer, a cross-site
read without an `Origin` gets 403 `CROSS_SITE_REQUEST`, and the four discovery routes are listed
outside `/api/`.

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
