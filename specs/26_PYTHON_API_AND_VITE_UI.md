# Spec 26: Python API Server and Vite React UI

| | |
|---|---|
| **Status** | Ready. **Supersedes** [Spec 16](16_WEB_UI.md) (Next.js calling the CLI) and decisions D-06 and D-07 ([D-52 to D-57](24_DECISIONS_AND_OPEN_QUESTIONS.md)). Amended by [D-71](24_DECISIONS_AND_OPEN_QUESTIONS.md) (the browser reaches the core through the gateway) and [D-97](24_DECISIONS_AND_OPEN_QUESTIONS.md) (hand-written API types). |
| **Milestone** | M3 (API and core service layer), M4 (UI) |
| **Owner lane** | API (new), WEB |
| **Code** | `vector_trading/services/`, `vector_trading/server/`, `web/` (Vite) |
| **Depends on** | [25 Rust core and Python alpha host](25_RUST_CORE_AND_PYTHON_BINDING.md), [03 Contracts](03_DATA_MODEL_AND_CONTRACTS.md), [10 Backtest engine](10_BACKTEST_ENGINE.md) |

---

## 1. Decision in one paragraph

The research UI talks to a **Python FastAPI server that runs in the same process as the Rust core**
(`vector_trading._core`, through PyO3). The browser reaches the core through the **gateway**
([D-71](24_DECISIONS_AND_OPEN_QUESTIONS.md), [Spec 28](28_CLI_CORE_AND_CLIENTS.md) section 3):
`POST /api/v1/cli` runs one `vth` command in the server's process and returns its `--json`
envelope, and `POST /api/v1/cli/stream` streams its `--ndjson` events. So the CLI is in the request
path, but as an in-process call of the same runner: there is no process start-up per action (the
old design paid 0.3 to 1 s per call), and a long run reports progress and accepts cancellation
through the same `CancelToken` the library uses. The user's alphas are Python, so the one process
that must import Python code is the Python process anyway. The front end is a **Vite + React +
TypeScript** single-page app; its API types are written by hand in `web/src/api/`
([D-97](24_DECISIONS_AND_OPEN_QUESTIONS.md), [Spec 28](28_CLI_CORE_AND_CLIENTS.md) WEB-03). The REST
routes of section 4 other than the gateway and the connectors are marked `deprecated` in OpenAPI;
they stay until the tests in `tests/api` that use them move to the service or CLI level, then go.

```
 Browser (Vite, React, TS)                    Python process (uvicorn, 127.0.0.1)                Rust (in-process)
┌─────────────────────────┐  HTTP/JSON + SSE ┌────────────────────────────────────┐   PyO3    ┌────────────────────┐
│ pages, Monaco editor,   │ ───────────────► │ server/   FastAPI routes (thin)    │ ────────► │ vector_trading._core│
│ charts, TanStack Query  │ ◄─────────────── │ services/ data, alphas, backtest,  │           │ Series, DataFrame, │
│ hand-written API types  │                  │           optimize, store, jobs,   │           │ ta, simulate,      │
└─────────────────────────┘                  │           catalog, completion      │           │ CancelToken        │
                                             │ host/     alpha + operator registry│           └────────────────────┘
                                             └────────────────────────────────────┘
```

## 2. Rules

| # | Rule |
|---|---|
| 1 | **No trading logic in routes or in TypeScript.** A route validates input, calls one `services` function and returns its result. Trading rules live in Rust ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md)). |
| 2 | **One service layer.** `vector_trading.services` is used by the server, the CLI and tests. A feature exists once. |
| 3 | **The API is versioned** (`/api/v1`), described by OpenAPI 3.1 at `/openapi.json`, with Swagger UI at `/docs`. TypeScript API types are written by hand in `web/src/api/` (`types.ts`, `bots-types.ts`, `schedules-types.ts`; [D-97](24_DECISIONS_AND_OPEN_QUESTIONS.md)); a page imports them and never re-declares them. The pages call the gateway (`/api/v1/cli`); the other routes under `/api/v1` except the connectors (`/api/v1/connectors`) are marked `deprecated` ([D-71](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| 4 | **Every long action is a job** (backtest, check, optimize, download). The route returns `202` with a job id; progress and the result come from the job endpoints (section 6). |
| 5 | **Errors have one shape** (section 7) and map the error tree of [Spec 03 section 9](03_DATA_MODEL_AND_CONTRACTS.md). |
| 6 | **Local, single user.** The server binds `127.0.0.1` by default, has no login, runs the user's own alpha code and refuses a foreign Host or Origin and, in local mode, cross-site reads of `/api/` (section 4.7); on `/api/v1/export/` an export key decides instead ([Spec 38](38_LIVE_EXPORT.md)). Alpha files are written only inside the alphas directory, with validated names (section 5.2). Binding to another address needs `--allow-remote` and prints a warning. |
| 7 | **Numbers cross the wire as JSON numbers; a missing value is `null`** (never `NaN`). Times are ISO-8601 UTC strings with `Z`. Money and prices are not rounded by the server. |
| 8 | **Large series are downsampled on request** (`max_points`), by a rule that keeps the first and last point and the extremes of each bucket. The equity route answers a run with a stored chart index (Spec 12 section 5.3, version 3) with buckets rounded up to whole blocks of 64 rows, read from that index, when a bucket holds at least 1,024 rows; otherwise it keeps exactly the rows of the rule. |

## 3. Python package layout

```
vector_trading/
├── __init__.py            # the public names of Spec 03 section 8, re-exported from _core and host
├── _core.pyi, ta.pyi      # stubs (ta.pyi is generated from the Rust operator registry)
├── ta/                    # Series-level operators: functions generated from _core.ta.list_operators()
├── host/                  # the Python seam of Spec 25 section 7
│   ├── registry.py        # @register_alpha, @register_ta, discovery, import check
│   └── evaluate.py        # runs an alpha under the alpha-evaluation guard
├── services/              # application layer, no web types
│   ├── data.py  profiles.py  alphas.py  backtest.py  optimize.py
│   ├── store.py  jobs.py  catalog.py  completion.py  lint.py  origins.py
│   ├── export_keys.py     # export keys: hashes, grants, usage rows (Spec 38 section 2)
│   └── export/            # live export (Spec 38): events.py  feed.py  sources.py  mcp.py
└── server/
    ├── app.py             # create_app(): FastAPI factory, CORS for the dev origin, static mount
    ├── origin_guard.py    # the Host, Origin and read guard (section 4.7)
    ├── export_auth.py     # the export key check and export-path CORS (Spec 38 section 5)
    ├── access_log.py      # redacts the `key` query parameter in the access log (Spec 38 section 5.6)
    ├── errors.py          # exception handlers (section 7)
    ├── schemas.py         # request and response models (pydantic), the source of openapi.json
    └── routes/            # one module per resource group; export.py and mcp.py are Spec 38's
```

## 4. Resources and endpoints

All paths are under `/api/v1` unless stated. `{id}` values are short opaque strings.

### 4.1 Service

| Method and path | Purpose |
|---|---|
| `GET /healthz` (root) | `{status, service, version, engine_version, python, api_versions}` |
| `GET /meta` | Paths of the data, alphas and database directories; limits; feature flags |

### 4.2 Catalog (feeds the editor and the forms)

| Method and path | Purpose |
|---|---|
| `GET /catalog/operators` | Every `ta` operator: name, kind, memory, tier, outputs, parameters (name, type, default), inputs, one-line and full documentation, example |
| `GET /catalog/series-api` | Methods of `Series`, `Rolling`, `Ewm` and `DataFrame` with signatures and docs, plus the blocked methods and their advice |
| `GET /catalog/columns?dataset={id}` | Column names and dtypes of a dataset (also the price aliases) |

### 4.3 Alphas (files in the alphas directory)

| Method and path | Purpose |
|---|---|
| `GET /alphas` | List: name, file, description, parameters with types and defaults, last import error, modified time |
| `POST /alphas` | Create from a template: `{name?, template, data?, description?}`. Templates: `blank`, `momentum`, `mean_reversion`, `cross_sectional`; with `data` (the data recipe, Spec 27 section 6a): `blank`, `trend`, `mean_reversion`, `spread`, `cross_sectional`. No `name`: a readable random one |
| `GET /alphas/suggest-name` | `{name}`: a readable random name no alpha uses |
| `POST /alphas/preview` | `{name, source}` the source a create would write, without writing it |
| `GET /alphas/library` | One row per alpha: file facts, parameters, run counts, the latest backtest (`last_run`) and its metrics (`metrics`, from the newest successful one; `best_sharpe` over all), the profiles and datasets it was run on. Declared before `/alphas/{name}` |
| `POST /alphas/pool` | `{alphas, runs?, suggest?}`: compare alphas as a pool (section 5.6) |
| `GET /alphas/{name}` | Metadata and parameter specs |
| `GET /alphas/{name}/source` | `{source, path, etag}` |
| `PUT /alphas/{name}/source` | Save `{source}`; `If-Match: etag` to avoid overwriting a concurrent edit; re-imports the file and returns diagnostics |
| `DELETE /alphas/{name}` | Delete the file (confirmation is a UI concern) |
| `POST /alphas/validate` | `{source, dataset?}` returns diagnostics without saving (section 8.4) |
| `POST /alphas/{name}/check` | Job: import check and the prefix (causality) test of [Spec 06](06_CAUSALITY_AND_PARITY.md) |
| `POST /completions` | Autocomplete, hover and signature help (section 8) |

### 4.4 Data and profiles

| Method and path | Purpose |
|---|---|
| `GET /datasets` | Panels in the data directory: id, rows, symbols, interval, start, end, fingerprint, size |
| `POST /datasets/sample` | Generate the reproducible sample panel (`{symbols, bars, interval, seed}`) |
| `POST /datasets/upload` | Multipart Parquet or CSV; validated by the loader ([Spec 14](14_DATA_LOADING_AND_INGESTION.md)) |
| `GET /datasets/{id}` | Details and per-symbol coverage |
| `GET /datasets/{id}/preview?symbol=&limit=` | First rows |
| `GET /datasets/{id}/bars?symbol=&from=&to=&max_points=` | OHLCV for a chart |
| `DELETE /datasets/{id}` | Remove a file |
| `POST /datasets/download` | Job: Binance public data ([Spec 14](14_DATA_LOADING_AND_INGESTION.md) section 6) |
| `GET /profiles`, `GET /profiles/{id}` | Market profiles ([Spec 07](07_MARKET_PROFILES.md)) |
| `POST /profiles/validate` | `{yaml}` returns every problem (the `problems` list of `ProfileValidationError`) |

### 4.5 Backtests, runs and optimizations

| Method and path | Purpose |
|---|---|
| `POST /backtests` | Job. Body `BacktestRequest` (below). Returns `202 {job_id, run_id}` |
| `GET /runs` | Stored runs: filters `alpha`, `dataset`, `profile`, `kind`, `status`; `page`, `page_size`, `sort` |
| `GET /runs/{id}` | Summary: request, metrics, diagnostics, events, timings |
| `GET /runs/{id}/equity?max_points=` | `{datetime[], equity[], drawdown[], cash[], exposure[]}` |
| `GET /runs/{id}/trades?page=&page_size=&symbol=` | Fills |
| `GET /runs/{id}/positions?symbol=&max_points=` | Positions over time |
| `DELETE /runs/{id}` | Delete a stored run |
| `POST /runs/compare` | `{run_ids[]}` returns aligned equity and a metrics table |
| `POST /optimizations` | Job. Grid or random search ([Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md)) |
| `GET /optimizations/{id}`, `GET /optimizations/{id}/results?page=&sort=&min_trades=` | Ranked combinations with train and test metrics and the overfit indicators |

The run weights ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 4.1) have no route of their own:
a client reads them through the gateway with `runs series RUN --what weights`.

`BacktestRequest`:

```json
{
  "alpha": "sample_momentum",
  "params": {"lookback": 20},
  "source": null,
  "dataset": "sample_panel",
  "profile": "binance_spot",
  "range": {"from": null, "to": null, "symbols": null},
  "risk": {},
  "config": {"initial_cash": 100000, "fill_at": "next_open"},
  "save": true
}
```

`source` (optional) runs unsaved editor text instead of the saved file; the run records the source hash.
`risk` and `config` are the dictionaries of `RiskConfig` and `BacktestConfig` (validated in Rust,
unknown keys are rejected with a hint).

### 4.6 Jobs

| Method and path | Purpose |
|---|---|
| `GET /jobs?state=` | Recent jobs |
| `GET /jobs/{id}` | `{id, kind, state, progress, label, started, finished, result_ref, error}` |
| `GET /jobs/{id}/events` | **Server-sent events** (section 6) |
| `POST /jobs/{id}/cancel` | Sets the job's `CancelToken`; returns the job |

### 4.7 Host and Origin

No web page may make the server act for it; the gaps that the headers cannot cover are stated
under **Read rule**. One pure ASGI middleware, `OriginGuardMiddleware` (`server/origin_guard.py`),
is the outermost middleware in normal ("local") mode and in remote mode
([Spec 30](30_MOBILE_REMOTE.md)). It decides every HTTP and websocket request from the `Host`,
`Origin`, `Sec-Fetch-Site` and `X-Requested-By` headers, the method and the path; any other request
type, such as lifespan, passes through. So it covers every route, the docs, the static files, the
web UI and both streams, and it answers before CORS and before the auth rule of Spec 30 section
3.2. A pure function in `services/origins.py` (no ASGI, no FastAPI) makes the whole decision, in
this order: the number and syntax of `Host`, the host name, `Origin`, then, in local mode, the read
rule. Header values are decoded as latin-1, so the parsers see and refuse non-ASCII bytes. The
guard stops web pages; it is not a login (rule 6).

**Host rule.**

* A request has exactly one `Host` header, and it parses; otherwise the answer is 400. An empty
  value, a control or non-ASCII character, userinfo, bad brackets, a bad or out-of-range port and a
  name outside the host-name characters do not parse.
* A host name holds only ASCII letters, digits, `-`, `_` and `.`, in labels of 1 to 63 characters
  and 253 characters in all. Anything else is malformed, so a name that a message quotes is safe to
  paste into a shell.
* A name is read in lower case, with no trailing dot, and an IPv6 address without its brackets.
* **Local mode** allows any IP literal (IPv4, or IPv6 in brackets), `localhost` and the names the
  user listed. The port is not compared. An IP literal is safe: DNS rebinding needs a name the
  attacker controls, which the browser sends as the `Host` (a proxy that replaces `Host` hides it:
  **Read rule**, stated gaps), and a page served from an IP literal is its own origin, so the
  Origin rule covers it. So `--host 0.0.0.0`, Docker port publishing, LAN and VPN addresses and
  `[::1]` need no listed address.
* **Remote mode** does not check names: every route except `GET /healthz`, pairing and the paths
  below needs a device token, which no page can hold, and phones pair by name. The export paths
  take an export key, which a page can hold. A DNS-rebound page is its own origin there, so the
  key's list of origins does not apply to it; it still needs a valid key. The OAuth discovery paths
  only answer 404 ([Spec 38](38_LIVE_EXPORT.md) section 8).
* `X-Forwarded-Host` and `Forwarded` are never read: a rebinding page is same-origin and can set
  them.

**Origin rule** (both modes).

* No `Origin` header: allowed. Browsers send `Origin` on every request whose method is not `GET` or
  `HEAD`, and on CORS and websocket requests. So a cross-site write always carries one; a
  cross-site read usually does not, and the read rule handles that. Scripts, curl, httpx and the
  phone app send none.
* `Origin: null`, more than one `Origin`, or one that does not parse: 403. A page can make its own
  `POST`s send `null`, for example with `Referrer-Policy: no-referrer`. An origin parses when it is
  `http` or `https` with a host and an optional port that parse as in the Host rule, with no IPv6
  zone ID (`%`), and no path, query or userinfo. So an origin that a message quotes is also safe to
  paste into a shell.
* Allowed:
  * the request's own origin: the `Origin`'s host and port equal the `Host`, after lower-casing,
    removing a trailing dot and dropping the default port of the `Origin`'s scheme;
  * in local mode only, the two Vite dev origins `http://127.0.0.1:5173` and
    `http://localhost:5173`, in every local server, and the listed origins.
* Anything else: 403.

**Read rule** (local mode only). Nine `GET` routes under `/api/` act when they are called: the
connector routes `account`, `positions`, `orders`, `fills`, `instruments` and `doctor` call the
venue; `GET /api/v1/system/update` calls GitHub; the source symbol and dataset quote routes can
call a data vendor (D-89). `account`, `positions`, `orders`, `fills` and `doctor` can authenticate
with the stored key, which can clear a session the venue refuses and rewrite the account file.
`instruments` also sends the stored key where the venue signs that read, as the built-in DNSE
connector does, even before any authentication. A page needs no `Origin` to send such a `GET`, so
reads are checked too.

* It applies to an HTTP `GET` or `HEAD`, and to a websocket handshake, whose path is `/api` or
  starts with `/api/`. The path is the router's path, the decoded path the router matches:
  `scope["path"]` without the `root_path` (Starlette's `get_route_path`), which differs from
  `scope["path"]` only under a root path, such as `uvicorn --root-path` or a parent mount.
* The request passes when one of these holds:
  1. it has an `Origin` (the Origin rule has allowed it by then);
  2. some `X-Requested-By` value is non-empty after trimming spaces and tabs;
  3. it has exactly one `Sec-Fetch-Site`, and the value is `same-origin`;
  4. it has no `Sec-Fetch-Site`, and its `Host` is a loopback IP literal: IPv4 in `127.0.0.0/8`,
     or IPv6 `::1`.
* Otherwise the answer is 403 `CROSS_SITE_REQUEST`, with the reason `fetch_site_cross_site`,
  `fetch_site_same_site`, `fetch_site_none`, `fetch_site_invalid` (another value, or more than one
  `Sec-Fetch-Site`) or `no_fetch_metadata`.

Why each pass is safe, with no proxy in front that replaces `Host` (stated gaps below):

1. A browser adds `Origin` to a `GET` only in CORS mode, and the Origin rule refuses a foreign one.
2. A page on an origin that the Origin rule does not allow cannot send `X-Requested-By` here. A
   CORS fetch needs a preflight, which carries the page's `Origin` and gets 403; a `no-cors` fetch
   drops the header. Only this server's own pages, pages on an allowed origin (a dev or listed one)
   and clients that are not browsers can send it.
3. `same-origin` comes only from this server's own pages, or from the dev page through the Vite
   proxy, which forwards the browser's header.
4. Browsers set `Sec-Fetch-Site` on every request to `127.0.0.0/8` and `::1`, which are always
   potentially trustworthy, redirects included. So a request there without it comes from curl, a
   script or a test, unless it comes from an old browser or through a proxy (stated gaps below).

Pass 4 does not take `localhost` (whether a browser trusts it depends on the browser), `0.0.0.0`,
`::`, IPv4-mapped forms such as `::ffff:127.0.0.1` (browsers send them no Fetch Metadata) or any
name. The check compares the address with the two networks (`ipaddress.ip_network`); it must not
use `ipaddress`'s `is_loopback`, whose answer for `::ffff:127.0.0.1` depends on the Python release
(true on 3.12.14 and 3.14.7, false on 3.12.3).

An unknown `Sec-Fetch-Site` value is refused, not ignored as the Fetch Metadata standard's SHOULD
says: ignoring it would let it through on loopback, and only a broken client can send one, because
page scripts cannot set `Sec-` headers.

Outside `/api/` the rule does not apply. The seven `GET` routes there (`/healthz`, `/openapi.json`,
`/docs`, `/docs/oauth2-redirect`, `/redoc`, the `/assets` mount and the web UI fallback
`/{path:path}`) only serve, and a test lists them. The four OAuth discovery routes of
[Spec 38](38_LIVE_EXPORT.md) section 7.3 join that list: they only answer 404. So a link from
another site opens the web UI, and the UI's own calls are same-origin `POST`s.

What stops working:

* A `GET` URL under `/api/` that is typed, bookmarked or opened from another app gets 403:
  `fetch_site_none`, or `no_fetch_metadata` over a plain-HTTP LAN address or name (next bullet).
  Use the web UI, `/docs` or curl.
* Over a plain-HTTP LAN address or name (`--allow-remote`, Traefik over HTTP), browsers send no
  Fetch Metadata. `/docs` "Try it out" gets 403 on `GET` routes; its `POST`s and the web UI work.
* curl or a script that reads `/api/` through `localhost`, a LAN address, `0.0.0.0` or a name gets
  403 until it adds `X-Requested-By: <anything>` or calls `127.0.0.1` or `[::1]`. The message says
  so.

What the headers cannot cover (stated gaps):

* A browser that sends no `Sec-Fetch-Site` (older than Chrome 76, Firefox 90 or Safari 16.4): a
  page in it can still make the acting `GET`s on `127.0.0.1` or `[::1]`. On every other address,
  with no proxy that rewrites `Host` (next bullet), the rule still holds, because pass 4 needs a
  loopback `Host`.
* A proxy that replaces the client's `Host` with one the Host rule allows, such as its target's
  address, hides from the server the name or address that the browser used. Make such a proxy keep
  the client's `Host`. Otherwise:
  * over plain HTTP, unless the proxy checks the `Host` itself, this guard cannot stop DNS
    rebinding through it, even when it listens on loopback only. The rebinding page is same-origin
    there, so it can send `X-Requested-By`: its `GET`s pass, and it can read the answers. Its
    `POST`s carry its own `Origin`, which is refused unless listed.
  * when the new `Host` is a loopback IP literal and the proxy is reached where browsers send no
    Fetch Metadata, such as a plain-HTTP LAN address or name, a page on another site also passes
    pass 4 through it. One case is Vite dev opened on a LAN address (`npm run dev -- --host`),
    whose proxy sends `Host: 127.0.0.1:8000`; Vite checks the `Host` itself, so a name it does not
    allow does not get through. The default `npm run dev` listens on `localhost` only, where the
    browser's `cross-site` is forwarded and refused.
* Safari was not tested; its behaviour rests on the standards.
* Any page on port 5173 of the same machine passes as a dev origin.
* Remote mode has no read rule; the device token is the boundary, and on export paths the export
  key. A tokenless cross-site `GET` without an `Origin`, of any path but `/healthz` and the paths of
  Spec 30 section 3.2 rule 0, gets 401 and writes one audit line, bounded by the 5 MiB rotation
  (Spec 30 section 3.10). On an export path it gets the key check's answer and no audit line.
* Local programs, a bot's agent and, with `--allow-remote`, LAN devices are not stopped: there is
  still no login (rule 6).

**Export paths** ([Spec 38](38_LIVE_EXPORT.md) section 5, both modes). These rules are for HTTP
requests whose router path starts with `/api/v1/export/` (compared exactly and with case;
`/api/v1/export` and `/api/v1/exportx` are not export paths). A websocket handshake there is judged
as on any other path.

* The Host rule is unchanged.
* An `Origin` that is missing, the request's own, a dev origin or a listed origin passes as on any
  other path. `Origin: null`, more than one `Origin` and one that does not parse get 403
  `ORIGIN_NOT_ALLOWED` as on any other path.
* Any other well-formed `Origin` is not refused by the guard. It is written to
  `scope["state"]["vt_foreign_origin"]`, and the export key check decides: 403
  `ORIGIN_NOT_ALLOWED` unless the presented key lists that origin. An origin that no active key
  lists gets that 403 before the key is read and counts no failure.
* Every cross-site or same-site refusal this section holds is deferred the same way. In local mode,
  a refusal of the read rule is not sent: its reason is written to
  `scope["state"]["vt_cross_site"]`, and the export key check decides. A request whose reason comes
  from Fetch Metadata counts no failure there. Remote mode has no read rule, so its key check
  applies the same test itself. So in a browser that sends Fetch Metadata, another site's page
  cannot lock clients out with wrong keys it sends without an `Origin` (Spec 38 section 5.3 states
  the gaps).
* A deferred request is not a refusal: the guard does not log it and, in remote mode, does not
  write an audit line for it.
* Why this is safe: every HTTP route under the prefix checks the key, whatever its method, and a
  catch-all route holds the rest of the prefix ahead of the web UI fallback (Spec 38 section 5.1).
  No export request writes, starts or calls anything before a valid key. No request creates the key
  file, failures are counted in memory, the usage row and the change feed start only after the key
  check, and the export routes only read local stores.
* No other path changes.

**Content type.**

* `pyproject.toml` requires `fastapi>=0.138`. It covers `strict_content_type` (0.132.0): FastAPI
  0.131.0 reads a body that has no content type as JSON, and a browser can send such a body to
  another site without a preflight. It also gives the route test
  `fastapi.routing.iter_route_contexts` (0.138.0): since 0.137.0 included routers stay lazy, so a
  scan of `app.routes` misses the API routes.
* No route may turn `strict_content_type` off. A test pins 422 for a JSON route called without a
  JSON media type (`application/json` or `application/*+json`).
* Content types cannot protect the multipart route or the routes without a body; the Origin rule
  does.

**Extra hosts and origins** (local mode only).

| Option of `vth serve` (repeatable) | Variable (comma list; empty items skipped) | An entry is |
|---|---|---|
| `--allow-host NAME` | `VT_ALLOWED_HOSTS` | an exact host name with the characters of the Host rule, with no wildcard, port or scheme |
| `--allow-origin URL` | `VT_ALLOWED_ORIGINS` | an exact `http(s)://host[:port]`, with no path; never `null` |

* A bad entry raises `ConfigError` naming it: a wildcard, a leading dot, a scheme or port in a
  host, a path, `null`, or a character outside the host-name characters. An IP literal or
  `localhost` in the host list is accepted and changes nothing. A good entry is read as the header
  is: lower case, with no trailing dot on a host and no default port on an origin.
* `serve` merges the options with the variables already set, checks every entry, and writes the
  merged, sorted lists back to the two variables before it starts uvicorn, as it does for
  `VT_SCHEDULER`. A bad entry stops `serve` before it binds.
* `create_app` has the keyword-only parameters `allowed_hosts: str | None = None` and
  `allowed_origins: str | None = None`, after `scheduler`, comma lists in the variables' format;
  `None` reads the variable. A bad value raises `ConfigError`, which also covers `vth ui`.
* Listed origins are also added to CORS.
* After its banner, `serve` prints one more line on stderr:
  `  answers to: localhost, any IP address[, NAME...]; web pages: same origin, Vite dev[, ORIGIN...]; cross-site reads of /api/ refused`.
* With `--remote`, both options are refused with
  "--allow-host and --allow-origin are only allowed without --remote". Remote mode reads neither
  variable (nor either parameter) and prints nothing about them.
* List only names that you control and that point at this machine: whoever controls a name's DNS
  can rebind it.

**Errors, websockets, logging and audit.** The guard sends its own answer, with the error body of
section 7 (`make_error_body`, `server/remote.py`) and kinds in the style of the remote-mode kinds
(Spec 30 section 3.3).

| Status | `kind` | When | `details` |
|---|---|---|---|
| 400 | `HOST_NOT_ALLOWED` | `Host` missing, repeated or malformed, or (local mode) a name that is not allowed | `reason`, `host` |
| 403 | `ORIGIN_NOT_ALLOWED` | `Origin` `null`, repeated, malformed or not allowed | `reason`, `origin` |
| 403 | `CROSS_SITE_REQUEST` | local mode: the read rule refuses | `reason`, `sec_fetch_site` |

* `details.reason` is the refusal's reason.
* `details.host`, `details.origin` and `details.sec_fetch_site` are `""` when the header is
  missing; every value in arrival order, joined with `", "`, when it is repeated; otherwise the
  value as received (latin-1). They are cut to 255 characters after joining.

Each reason selects the message (exact):

| Reason | Local mode message | Remote mode message |
|---|---|---|
| `host_missing`, `host_repeated`, `host_malformed` | "the request needs exactly one valid Host header" | the same |
| `host_not_listed` | "this server does not answer to the host name '<name>'; to use it, start it with: vth serve --allow-host <name>" | never sent |
| `origin_null`, `origin_repeated`, `origin_malformed` | "the Origin header is not one valid origin" | "remote mode takes no requests from pages of other sites, only from its own web UI" |
| `origin_not_listed` | "this server takes no requests from pages on <origin>; to allow it, start it with: vth serve --allow-origin <origin>" | "remote mode takes no requests from pages of other sites, only from its own web UI" |
| `fetch_site_cross_site`, `fetch_site_same_site`, `fetch_site_none` | "this server takes no reads of /api/ from other sites or from the address bar; use the web UI or /docs on this server" | never sent |
| `fetch_site_invalid` | "the Sec-Fetch-Site header is not one valid value" | never sent |
| `no_fetch_metadata` | "a read of /api/ needs the header X-Requested-By (any value), or a call to 127.0.0.1 or [::1]" | never sent |

* A refused websocket is closed with code 1008 before it is accepted.
* Each distinct `(reason, value)` is logged once as a warning, with `%r` and the value cut to 255
  characters, up to 100 per process. The 101st logs one last warning, "further refused requests
  are not logged", and then nothing.
* In remote mode every refusal, except one of `GET /healthz`, writes one line to
  `<home>/remote/audit.log` (Spec 30 section 3.10): `device_id` null, `route` `other`, `command`
  null, the status, `ok` false, `code` the kind, `reason` the refusal's reason, `duration_ms`, and
  `client` the peer address. Local mode has no audit log.

**Clients** and the headers they send:

| Client | How it calls | `Host` it sends | `Origin` it sends | A `GET` under `/api/` passes by |
|---|---|---|---|---|
| Web UI served by the server | same origin: `fetch("/api/v1/cli")` with JSON, `POST` only (`web/src/api/transport.ts`) | what the user typed | its own, on `POST` | it sends none |
| Vite dev, `npm run dev` | proxies `/api`, `/healthz`, `/docs` and `/openapi.json` to `VT_API`, default `http://127.0.0.1:8000`; a string proxy entry has `changeOrigin` on (`web/vite.config.ts`) | the proxy target, `127.0.0.1:8000` by default | `http://localhost:5173` or `http://127.0.0.1:5173`, on `POST` | `Sec-Fetch-Site: same-origin`, forwarded |
| `/docs` "Try it out" | same origin | what the user typed | none on `GET` | `same-origin` on loopback or HTTPS; refused over plain-HTTP LAN |
| Web end-to-end tests (Playwright) | `request.post` to `VT_E2E_URL`, default `http://127.0.0.1:8123` (`web/playwright.config.ts`, `web/e2e/cli.ts`) | `127.0.0.1:8123` | its own | it sends none |
| curl, scripts, a bot's agent | direct | as typed | none | a loopback IP literal, or `X-Requested-By` |
| Phone | `expo/fetch` to `scheme://host:port` (`apps/mobile/src/api/http.ts`) | an IP address or a name | none expected; not checked on a device | remote mode: no read rule |
| `vth remote status` and `vth remote pair` | `httpx.get` of `/healthz` (`services/remote/server_json.py`) | the IP in `server.json` | none | remote mode: no read rule |
| `make mobile-e2e` | a real `serve --remote` on loopback, plain and `--tls`, with the app's client in Node (`scripts/mobile_e2e.py`) | `127.0.0.1` | none | remote mode: no read rule |
| Container | `vth serve --allow-remote` with `VT_HOST=0.0.0.0` and `VT_PORT=8976` (`Dockerfile`); published on `${VT_HOST:-0.0.0.0}:${VT_PORT:-8976}` with the home `${VT_HOME_DIR:-~/.vth}` mounted as `/vth` (`compose.yaml`, [docs/docker.md](../docs/docker.md)); with the override, plus the Traefik router for `VT_TRAEFIK_HOST` (default `vth.equitysi.local`), on the `web` entrypoint (`compose.traefik.yaml`) | any IP address, or the router name, since Traefik passes `Host` through by default | its own | a loopback IP literal; through Traefik over HTTP, `X-Requested-By`; over HTTPS also `same-origin` |
| Export client: a web page on an origin listed on its key, a backend or script, an MCP client ([Spec 38](38_LIVE_EXPORT.md)) | `GET /api/v1/export/events` (`EventSource` or `fetch`), `POST /api/v1/export/mcp`, with an export key | as typed | a page: its own, then decided by the key; others: none | export paths: the key check decides (**Export paths**) |
| Terminal UI | starts the CLI as a child (`apps/tui/src/backend.rs`) | no HTTP | none | — |
| Desktop | Tauri IPC with a CLI child per call; `serve` is refused (`apps/desktop/src-tauri/src/allowlist.rs`) | no HTTP | none | — |

Through the Vite proxy the dev page is not the server's own origin, because the proxy sends the
target as `Host`; its `POST`s pass because the two dev origins are allowed. In local mode a LAN
name needs `--allow-host`, and LAN reads of `/api/` need `X-Requested-By`. The Traefik override,
which holds the router labels, reads one `VT_TRAEFIK_HOST` into both the router rule and
`VT_ALLOWED_HOSTS`. A proxy that rewrites `Host`
needs `--allow-origin` for the public origin. Rewriting it also weakens the Host and read rules
(**Read rule**, stated gaps), so a proxy should keep the client's `Host`.

**Tests.** A function-scoped autouse fixture in `tests/conftest.py` wraps
`starlette.testclient.TestClient.__init__` (the class `fastapi.testclient` re-exports) with
`monkeypatch`, so that `base_url` defaults to `"http://127.0.0.1"`. A loopback IP literal passes
the Host rule and pass 4 of the read rule, as curl on loopback does; a test that gives `base_url`
or a `Host` header keeps it. The fixture also sets `VT_ALLOWED_HOSTS` and `VT_ALLOWED_ORIGINS` to
`""`. No code and no test lists `testserver`: it is a name, so even listed, the read rule would
refuse its `GET`s. The route gate `tests/api/test_read_guard.py` walks
`fastapi.routing.iter_route_contexts(app.routes)`: every `GET` and `HEAD` route under `/api/` must
answer a cross-site read with 403, so a new one is covered with no edit, and the set of `GET`
routes outside `/api/` must equal the seven above plus the four OAuth discovery routes, so a new
one fails until a reviewer adds it with a purity case. A `GET` or `HEAD` route under
`/api/v1/export/` answers a cross-site read with the export key check instead: without a key, 401
`EXPORT_KEY_REQUIRED` ([Spec 38](38_LIVE_EXPORT.md) section 5.3); the gate expects that answer
there.

### 4.8 Live export

Keyed and read only ([Spec 38](38_LIVE_EXPORT.md)); an export key, not the guard's Origin rule,
decides a foreign origin (section 4.7, **Export paths**).

| Method and path | Purpose |
|---|---|
| `GET /export/events?topics=a,b` | Server-sent events of the key's topics, with `Last-Event-ID` resume ([Spec 38](38_LIVE_EXPORT.md) section 6) |
| `POST /export/mcp` | MCP Streamable HTTP endpoint, JSON answers only, seven read-only tools ([Spec 38](38_LIVE_EXPORT.md) section 7) |

## 5. Services

### 5.1 Jobs

`JobManager` owns a `ThreadPoolExecutor` (default `min(4, cpu_count)`). Rust releases the GIL, so
two backtests overlap in Rust and interleave only in the user's Python alpha. A job has a
`CancelToken`, a bounded event buffer (last 500 events, replayed to a late subscriber) and a state:
`queued`, `running`, `succeeded`, `failed`, `cancelled`. Jobs live in memory; the stored result
(a run) is durable in SQLite. A run's row is inserted as `running` when its job starts and gets
one end update when it ends; after that it is never updated. Every open of the store (the server at
start-up, the CLI at its first store access) marks runs left `running` as `failed` with
`interrupted` ([Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md) section 5.1, D-96).

### 5.2 Alpha files

* Directory: `alphas/` (setting `VT_ALPHAS_DIR`). One alpha per file; `name` matches `^[a-z][a-z0-9_]{1,63}$`; the file is `{name}.py`.
* The server never builds a path from user text except through this rule; paths are resolved and
  checked to be inside the directory.
* Saving imports the file in a fresh module namespace (the old registration for that file is
  dropped first), so a syntax error or an import of `pandas`/`numpy` is reported as a diagnostic and
  the previous working version stays registered.
* The import check of [Spec 11](11_ALPHA_REGISTRY_AND_PLAYBOOK.md) forbids `pandas`, `numpy` and file or
  network access from an alpha module.

### 5.3 Store

One SQLite file, `<VT_HOME>/data/vt.sqlite` or the file `VT_DB_PATH` names, in WAL mode. Numbered
SQL files in `vector_trading/services/migrations/` are applied when the store opens and recorded in
`schema_migrations` ([Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md) section 5.3, D-96). Version 1 has
`runs` (id, kind, alpha, source_hash, dataset, dataset_fingerprint, profile, state, created,
duration_ms, request_json, metrics_json, diagnostics_json, events_json, error) and `run_series`
(run_id, name, payload as zlib-compressed JSON, or Parquet for a table from version 3 on: equity,
trades, positions, or the steps of an optimization). Version 2 adds the `runs` columns config_hash,
config_json and engine_version, and the tables `run_steps` and `run_artifacts`; version 3 the
`run_series` columns format and chart; version 4 the `alerts` table; version 5 the strategy tables of
[Spec 40](40_STRATEGIES.md) section 9.2; version 6 the `agent_events` table. A database without `schema_migrations` that has exactly the
version 1 tables is treated as version 1 and upgraded in place, and an unknown shape raises
`StoreError` (Spec 12 section 5.5).

### 5.6 Library and pool (`library.py`, `pool.py`)

The **library** joins the alpha files with the run store: for each alpha the count of backtests (and
how many succeeded), the latest one, and the metrics of the newest *successful* one. "Newest" is the
order runs were stored in, not the second they were stamped with. A failed run never replaces the
metrics. The list is filtered and sorted in the page (hundreds of rows), so no query parameters.

The **pool** compares alphas by their daily returns, all with Polars. Each alpha is its latest
successful backtest (or the run named in `runs`); the daily return is the change of the last equity of
each UTC day. It returns:

* the Pearson **correlation** of every pair **on the days both have** and the number of those days (a
  Vietnam alpha has no weekend rows, a crypto alpha does, so the pair uses the shared days);
* each alpha's **compounded return** on one date axis (flat before its first and between its days);
* the **pool**: equal weight in every alpha that traded the day (the mean of the available returns),
  compounded, with Sharpe and annual return on a fixed 252-day year (`YEAR` in `pool.py`), total return,
  maximum drawdown, days and period. This is not the `trading_days_per_year` of the members' profiles
  that a backtest's own metrics use ([Spec 10](10_BACKTEST_ENGINE.md), section 5), so a member's pool
  Sharpe can differ from the Sharpe of its run;
* per member: days, return, Sharpe (on the same 252-day year) and the mean absolute correlation with
  the others;
* **suggestions**: the alphas outside the pool with a backtest, least correlated first (mean and
  maximum absolute correlation with the members, and the correlation with the pool).

A pool has at most 40 alphas; an alpha without a successful backtest is listed in `missing`.
Pool figures describe the in-sample runs they are built from: they do not predict anything.

The library is the first step of a strategy's builder, and the pool stays a quick in-sample look
([Spec 40](40_STRATEGIES.md) section 1): a strategy's figures come from its own fit, judged
out of sample, never from the pool, and only a saved strategy version is traded.

## 6. Progress and streaming

`GET /jobs/{id}/events` is `text/event-stream`. Each event has a name and a JSON body:

```
event: state
data: {"job_id":"a1b2","state":"running","at":"2026-11-13T09:00:00Z"}

event: progress
data: {"job_id":"a1b2","phase":"simulate","current":1200,"total":4320,"percent":27.8,"label":"BTCUSDT"}

event: log
data: {"job_id":"a1b2","level":"info","message":"alpha evaluated in 41 ms"}

event: result
data: {"job_id":"a1b2","kind":"backtest","run_id":"r_9f3c","summary":{"sharpe":1.42}}

event: error
data: {"job_id":"a1b2","error":{"kind":"AlphaError","message":"..."}}
```

The stream ends after `result`, `error` or `cancelled`. `Last-Event-ID` resumes from the buffer. The
UI uses one `EventSource` per open job; React Query invalidates `runs` and `jobs` on `result`.

## 7. Errors

```json
{
  "error": {
    "kind": "AlphaError",
    "message": "Alpha 'x' returned 3 rows but the data has 4320. Return one value per row.",
    "details": {"alpha": "x"},
    "problems": [],
    "request_id": "q_01HX..."
  }
}
```

`kind` is the name of the error class of [Spec 03 section 9](03_DATA_MODEL_AND_CONTRACTS.md)
(`ConfigError`, `DataError`, `AlphaError`, `LookaheadBiasError`, `ProfileValidationError`, ...).
Mapping to HTTP: validation and `*Error` caused by the request 422; `AlphaNotFoundError`, unknown
ids 404; `If-Match` mismatch 412; `CancelledError` 409; `InternalError` and panics 500 (message
"internal error", the detail goes to the log with the `request_id`). `problems` carries the list for
`ProfileValidationError` and for lint results.

The guard of section 4.7 answers before any route, in both modes, with `HOST_NOT_ALLOWED` (400),
`ORIGIN_NOT_ALLOWED` (403) and, in local mode, `CROSS_SITE_REQUEST` (403), in the style of the remote-mode kinds
([Spec 30](30_MOBILE_REMOTE.md) section 3.3). Export paths add the kinds of
[Spec 38](38_LIVE_EXPORT.md) section 5.5, with this body.

## 8. Autocomplete, hover, signature help and diagnostics

The editor is **Monaco**. The language intelligence runs on the server because it knows the Rust
operator registry, the datasets and the stubs.

### 8.1 Sources

| Source | Gives |
|---|---|
| **Jedi** over the buffer, with `vector_trading/*.pyi` and the generated `ta.pyi` on its path | Attributes of `df.`, `Series`, `Rolling`, `Ewm`, `ta.`; names in scope; imports; docstrings |
| **Operator registry** (`_core.ta.list_operators()` plus signatures) | Rich `ta.` items: kind, memory class, tier, outputs, parameters, snippet with tab stops |
| **Dataset columns** | String completion inside `df["..."]`, `df['...']` and `df.get(...)` for the dataset chosen in the editor |
| **Alpha parameter model** | Inside `@register_alpha(...)` and in the function signature: parameter names and the types the parameter form understands (`int`, `float`, `bool`, `str`, `Literal[...]`) |
| **Blocked-method table** (Spec 04 section 8) | Items that are forbidden are shown with a warning detail and the advice instead of being hidden |

### 8.2 Request

`POST /api/v1/completions`

```json
{
  "source": "...whole buffer...",
  "line": 14, "column": 22,
  "kind": "complete",
  "dataset": "sample_panel",
  "trigger": "."
}
```

`kind` is `complete`, `hover` or `signature`. Positions are 1-based line and 0-based column, as in Jedi.

Response for `complete`:

```json
{
  "items": [
    {"label": "ts_ema", "kind": "function", "detail": "ts | decaying | tier 1 -> ema",
     "documentation": "Exponential moving average ...", "insert_text": "ts_ema(${1:x}, span=${2:20})",
     "insert_text_format": "snippet", "sort_text": "0010", "deprecated": false}
  ],
  "incomplete": false,
  "elapsed_ms": 18
}
```

Targets: p95 under 100 ms for a buffer of 500 lines on the local machine. Jedi runs in a
worker thread with a 300 ms budget; on timeout the response contains only the registry and column
items and `"incomplete": true`.

Jedi keeps the files it parsed in `~/.vector-trading/cache/jedi`, a folder of vth's own that only the
person can open, because the files are loaded as Python objects. vth never touches `~/.cache/jedi`,
which other programs use. All vth processes share the folder. When a request (`complete`, `hover`,
`signature` or the warm-up) meets a file that cannot be read, vth drops the folder and runs the request
once more in an empty temporary folder. A second failure is logged and the answer is empty.

### 8.3 Editor behaviour

* Completion is triggered by `.`, `(`, `"`, `'`, `,` and by typing; requests are debounced (60 ms) and the
  previous one is aborted (`AbortController`).
* Parameter hints (`signature`) show the operator's full parameter list with the active parameter.
* Hover shows the docstring and, for a `ta` operator, its memory class and the lookback to expect.
* A buffer is sent whole (no incremental sync); alpha files are small.

### 8.4 Diagnostics

`POST /alphas/validate` returns `{diagnostics: [{line, column, end_line, end_column, severity, code, message, fix?}]}`,
shown as Monaco markers. Checks, cheapest first:

1. `SyntaxError` with its position.
2. Import check: `pandas`, `numpy`, `os`, `subprocess`, `socket`, `requests`, `open(` (error); unused alpha parameter (hint).
3. Registration: exactly one `@register_alpha`; the function takes `df` first; every other parameter has a default and a simple type (otherwise the form cannot be generated).
4. Names: unknown `ta.<name>` (error, with the closest registered names as `fix`); wrong keyword name for an operator; a missing required keyword such as `periods_per_year`.
5. Blocked patterns of [Spec 04 section 8](04_SERIES_AND_DATAFRAME_API.md): `.values`, `.to_numpy()`, `.iloc` loops, whole-column statistics such as `df['close'].mean()` (warning, with the advice text).
6. The return statement returns a value (warning if every path returns `None`).

These checks are static (`ast`); the authoritative proof of causality is still the prefix test
(`POST /alphas/{name}/check`).

## 9. Front end

### 9.1 Stack

| Part | Choice |
|---|---|
| Build | Vite, React 19, TypeScript strict, pnpm or npm with a committed lock file |
| Routing | React Router (data router) |
| Server state | TanStack Query; the gateway client `web/src/api/cli.ts` (`run`, `stream`) with the hand-written types of `web/src/api/` (rule 3) |
| Editor | `@monaco-editor/react` (Monaco loaded from the bundle, no CDN) |
| Charts | TradingView Lightweight Charts for price, equity and drawdown; a small SVG heatmap for optimization grids |
| Styling | Tailwind CSS with design tokens (dark and light), `lucide-react` icons |
| Tests | Vitest + Testing Library for components and hooks; Playwright for the three flows of section 9.4; MSW for API mocks |

### 9.2 Pages

| Route | Page | Content |
|---|---|---|
| `/` | Overview | Counts (alphas, with a backtest, runs, datasets, bars, live feeds), the best alphas by Sharpe, recent runs, the markets in the OHLCV store |
| `/alphas` | Alpha **Library** and **Pool** | Section 9.2.1 |
| `/alphas/new` | **New alpha** | Three steps: select datasets, transform and merge, alpha code (Spec 27 section 7) |
| `/alphas/:name` | **Alpha Studio** | Section 9.3 |
| `/runs` | Runs | Table with filters, sort, multi-select and **Compare** |
| `/runs/:id` | Run detail | Metrics grid, equity and drawdown chart, positions, trades table, diagnostics, events, the saved request and a **Re-run** button |
| `/optimize` | Optimization | Grid builder, constraint field, train/test split, live progress, result table and heatmap |
| `/datasets` | Datasets | List, sample generator, upload, Binance download with progress and cancel, preview chart |
| `/profiles` | Profiles | List and editor with live validation (`problems` shown by line) |
| `/jobs` | Jobs drawer | Global panel, not a page: running jobs with progress and a cancel button |

#### 9.2.1 Alphas: library, pool and dialog

* **Library** tab: a search box, *All / With runs / No runs*, multi-select **Profile** and **Dataset**,
  numeric limits (*Sharpe ≥, Return % ≥, Max DD % ≥, Turnover ≤*), *Reset* and the count
  *"N of M alphas"*. One sortable table: a tick (pool), the alpha with its description and file, the
  dataset and profile of its last run, when it ran, Sharpe, Sortino, Return, CAGR, Max DD, Calmar,
  Turnover, Trades and the number of runs; a value that is missing sorts last. Every filter, the sort,
  the pool and the open dialog are in the address (a view is a link); the pool is also remembered.
* **Pool** tab: *Pool Sharpe, annual and total return, max drawdown, days, period*; the correlation
  heat map (red together, blue against; hover for the pair and the common days); the compounded
  return of each member and of the pool; the members table (Remove); and the alphas that add least
  correlation (Add).
* **Dialog** (a click on a row, a pool member or a suggestion): the metrics of the latest successful
  run with its equity and drawdown, a *Runs* tab (every backtest of the alpha), *Parameters*, *Code*,
  **Add to pool** and **Open in Studio**. Escape or a click outside closes it.
* The same shell serves every page: a collapsible menu, a top bar with the API state, live feeds and
  running jobs, a theme switch (**Auto** follows the system, **Light**, **Dark**) and a refresh button.
  Colours are tokens; charts re-create when the theme changes. The OHLCV store opens an instrument in
  a dialog (candles, last bars); *Compare* on Runs overlays the equity of up to six runs in one.
* An alpha with a data recipe shows a *data* badge in the library and a **Data** tab in its dialog; Alpha Studio opens on "Alpha's own data (recipe)" and runs without a dataset.
* Alpha Studio opens with the dataset and profile of the alpha's last run and a **Capital** field in
  the profile's currency (2,000,000,000 for VND, otherwise 10,000): one VN30 contract is about 180
  million VND, so the default capital of a crypto account would never trade it.

#### 9.2.2 Bot Dock

A panel on the right of every page and of the desktop app, except `/setup`. It talks to one bot at a time
and sends nothing the person did not type except the page address, when the switch is on. There is no new
HTTP route: every call is a gateway argv through `run` and `stream` (`web/src/api/dock.ts`), and the
desktop spawns the same argv.

* **Layout:** the rail, `<main>` and the dock. The top bar shows the page address (path and query) as a pill
  that copies it. Below 900 px the dock opens as a full-width sheet. The width is dragged at the left edge.
* **Nav section "Bots":** the chief first, then the others by name; a row shows the avatar, the name and
  the title of the bot's newest session (one `chat sessions list --limit 100`), and a dot while this tab runs
  a turn. A disabled bot is muted. A click opens the dock on that bot; while a turn runs, the other rows and
  the session picker are closed.
* **Header:** the bot, the session picker (Home first, the other sessions newest first, then **History** for
  the sessions of earlier Homes, which have `home_until`) and a link to the bot's workspace.
* **Toolbar:** harness, model and reasoning pills call `chat sessions harness`; a new harness starts a new
  conversation and the dock says that it does not see the earlier messages. **New session** calls
  `chat sessions new --bot`. **Renew Home** asks for confirmation and calls `chat sessions renew --bot --if-home`;
  a `BOT_CONFLICT` (another tab renewed first) is shown and the Home is read again.
* **Feed and composer:** the transcript, with a **context card** on each user message that was sent with page
  context ("Context sent to `<harness>`": the page address and the summary lines; it opens to the exact block
  that was sent). The composer says `Context: <address> · sent to <harness>` before sending, and has a
  **Send page context** switch, on by default. A turn is `chat send [--context-url <path?query>] -- <session>
  <text>`; the stored user message is the text as typed (Spec 29 section 6.3).
* **What the page sends:** only the path and the keys `run` and `session` of the query, percent-encoded to
  the characters `--context-url` accepts. A page it cannot name (a dot segment, more than 2,048 characters)
  sends no context.
* **State:** `localStorage` key `vt-dock` holds `{open, width, bot, sessionByBot, sendContext}`; reading and
  writing are in try/catch like `vt-rail`, so a browser without storage still works for the page's lifetime.
  Server state is in the TanStack Query keys `["bots"]`, `["chat-home", bot]`, `["chat-sessions", bot]`,
  `["chat-session", id]` and `["chat-harnesses"]`. The dock never changes the page address.
* **Page addresses:** the objects the server reads for context have an address: `/alphas/:name`, `/runs/:id`,
  `/optimize/:id`, `/datasets/:id` and `/bots/:id`; Studio writes `?run=<id>` (with `replace`) when a
  backtest finishes and shows that run when it opens with one, and Paper writes `?session=<id>` from
  `paper status`.
* **Tests:** `web/tests/dock.test.tsx` and `web/tests/page-urls.test.tsx` (Vitest), and `web/e2e/dock.spec.ts`
  (Playwright, through `make web-e2e`, which starts its own server on a temporary home with a fake `claude`).

### 9.3 Alpha Studio

```
┌ Alphas ────────┬───────────────────────────────────────────────────────────┬ Run ───────────────┐
│ ▸ sample_mom.. │ sample_momentum.py                        ● saved  [Save]  │ Dataset  [sample ▾]│
│   mean_rev..   │ ┌───────────────────────────────────────────────────────┐ │ Profile  [spot   ▾]│
│ + New          │ │ 1  from vector_trading import register_alpha, ta       │ │ Range    [all    ▾]│
│                │ │ 2                                                      │ │ ── Parameters ──   │
│                │ │ 3  @register_alpha(name="sample_momentum")             │ │ lookback  [ 20 ]   │
│                │ │ 4  def sample_momentum(df, lookback: int = 20):        │ │ ema_span  [ 50 ]   │
│                │ │ 5      trend = df["close"] > ta.ts_e|                  │ │ rsi_max   [70.0]   │
│                │ │                              ┌ ts_ema    ts|decaying ┐ │ │ ── Risk / Config ─ │
│                │ │                              │ ts_ema(x, span=20)    │ │ │ ▸ risk   ▸ config  │
│                │ │                              └ ts_ewm ...            ┘ │ │ [ Run backtest ▶ ] │
│                │ └───────────────────────────────────────────────────────┘ │ [ Check causality ]│
│                │ Problems (1)  Output  Result                               │ ▓▓▓▓▓░░ 62%  [Stop]│
│                │ ⚠ 5:21  unknown ta name 'ts_e'. Did you mean ts_ema?       │                    │
│                │ Equity ──────────  Drawdown ────────  Metrics  Sharpe 1.42 │                    │
└────────────────┴───────────────────────────────────────────────────────────┴────────────────────┘
```

* The parameter form is generated from the alpha's parameter specs (`GET /alphas/{name}`); no per-alpha form code.
* Run uses the unsaved buffer (`source` in the request) so the user can try before saving; the run records the hash.
* `Ctrl+S` saves, `Ctrl+Enter` runs, `Ctrl+Space` forces completion, `F1` opens the Monaco command palette.
* The bottom panel has three tabs: **Problems** (diagnostics, click to jump), **Output** (job log and Python tracebacks trimmed to the alpha file), **Result** (the run summary with charts).

### 9.4 End-to-end flows (Playwright)

1. Load sample data, open `sample_momentum`, run, see an equity curve and metrics.
2. Edit an alpha: type `ta.ts_e`, accept `ts_ema` from the completion list, introduce an unknown name and see the marker, fix it, save, run.
3. Optimize two parameters, watch progress, open the best run.

**The list of screens.** `web/e2e/screens.json` is the only list of the pages. `screens` has for each page its address and the
parts that make it what it is (1 to 5 pairs of an ARIA role and its exact name), `skipped` a route without an entry and the reason,
`open` a row of the design that is not built yet and its issue. In an address and a name `{run}` stands for the id of a backtest and
`{optimize}` for that of an optimization; `"fake": "error"` answers every command of the page with status 500.
`web/e2e/screens.spec.ts` opens every entry at 1,024 x 800 and at 1,440 x 900: the parts are visible, nothing scrolls sideways, no
error goes uncaught. `web/tests/screens.test.ts` fails when a route has no line. A new page adds its line in the pull request that
adds the page. A part that goes on purpose changes its line, and the pull request says why. A row that gets built leaves `open`, and
its part joins `screens`. `open` is empty now: every row it held is built.

### 9.5 Directory layout

```
web/
├── package.json  vite.config.ts  tsconfig.json  index.html  tailwind.config.ts
├── src/
│   ├── main.tsx  router.tsx
│   ├── api/            # hand-written types (types.ts, ...), cli.ts (gateway client), hooks.ts, sse.ts
│   ├── editor/         # Monaco setup, completion/hover/signature providers, markers
│   ├── features/       # alphas, runs, datasets, profiles, optimize, jobs
│   ├── components/     # Chart, MetricsGrid, DataTable, ParamForm, JobProgress
│   │   └── dock/       # Bot Dock: BotDock, DockNavBots, SessionPicker, DockToolbar, ContextCard, useDockState, usePageContext
│   └── styles/
└── tests/  e2e/        # e2e/dock.spec.ts runs through `make web-e2e` (scripts/web_e2e.py)
```

`web/src/api/dock.ts` and `dock-types.ts` hold the commands and types of the dock (`sessionHome`,
`sessionRenew`, `sessionHarness`, `sessionsForBots`, `sendDockTurn`).

The built app (`web/dist`) is served by the FastAPI process (`StaticMount`) so a user runs one command:
`vth serve` (or `uvicorn vector_trading.server.app:create_app --factory`). In development Vite runs on
`5173` and proxies `/api` and `/healthz` to the server.

## 10. Performance and limits

| Item | Target |
|---|---|
| Route overhead without work (`GET /alphas`) | under 5 ms |
| Backtest of 500 symbols x 1,000 bars with a 20-operator alpha | alpha evaluation under 1 s on the reference machine; the ledger under 0.5 s |
| Completion | p95 under 100 ms |
| Equity endpoint for 1,000,000 bars with `max_points=2000` | under 200 ms |
| Concurrent jobs | 4 (setting `VT_MAX_JOBS`) |
| Upload size | 500 MB (setting) |

## 11. Tests

* **Service tests** (pytest): every service function with the sample panel; the job manager (states, cancel, replay); the store; lint and completion with fixed buffers.
* **API contract tests**: FastAPI `TestClient`; every route's success and error shape. `web/openapi.json` is written on request by `scripts/export_openapi.py web/openapi.json`; no test compares it with the app, and no type is generated from it.
* **Autocomplete tests**: a table of `(buffer, cursor) -> expected labels` for `df.`, `ta.`, `df["`, keyword arguments and the `@register_alpha` parameters.
* **Front end**: Vitest for providers and hooks; Playwright for the flows of section 9.4 against a server started with the sample data.

## 12. Acceptance checklist

- [ ] `uvicorn` starts one process serving `/healthz`, `/docs`, `/api/v1/*` and the built UI.
- [ ] A backtest started from the UI streams progress, can be cancelled, and is stored and listed.
- [ ] A new alpha can be created, edited with completion and diagnostics, saved and run without leaving the page.
- [ ] The pages call the core through the gateway client and import the hand-written API types ([Spec 28](28_CLI_CORE_AND_CLIENTS.md) WEB-00 and WEB-03).
- [ ] No route contains trading logic; no TypeScript file computes a metric.
- [ ] The CLI and the server call the same `services` functions.

## 13. Tasks

| ID | Task | Size | Depends on |
|---|---|---|---|
| API-01 | `_core.ta` Series-level operators from the Rust registry; generated `ta` wrappers and `ta.pyi` | M | RS-02 |
| API-02 | `host/` registry (`register_alpha`, `register_ta`, discovery, import check) and evaluation guard on `_core` types | M | API-01 |
| API-03 | `services/data`, `profiles`, sample generator, Parquet and CSV load | M | API-02 |
| API-04 | `services/backtest` (alpha to weights to `simulate`), `store`, `jobs` | L | API-02, API-03 |
| API-05 | FastAPI app: routes, error mapping, SSE, OpenAPI file, static mount, `vth serve` | L | API-04 |
| API-06 | `catalog`, `lint`, `completion` services and routes | M | API-01, API-02 |
| API-07 | `services/optimize` and routes | L | API-04 |
| WEB-V1 | Vite app shell, router, generated client, theme, jobs drawer | M | API-05 |
| WEB-V2 | Alpha Studio: Monaco, providers, markers, parameter form, run panel | L | WEB-V1, API-06 |
| WEB-V3 | Runs list, run detail with charts, compare | L | WEB-V1 |
| WEB-V4 | Datasets and profiles pages | M | WEB-V1 |
| WEB-V5 | Optimization page | M | WEB-V1, API-07 |
| WEB-V6 | Playwright flows, contract tests, docs | M | all |
