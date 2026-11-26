# Spec 26: Python API Server and Vite React UI

| | |
|---|---|
| **Status** | Ready. **Supersedes** [Spec 16](16_WEB_UI.md) (Next.js calling the CLI) and decisions D-06 and D-07 ([D-52 to D-57](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| **Milestone** | M3 (API and core service layer), M4 (UI) |
| **Owner lane** | API (new), WEB |
| **Code** | `vector_trading/services/`, `vector_trading/server/`, `web/` (Vite) |
| **Depends on** | [25 Rust core and Python alpha host](25_RUST_CORE_AND_PYTHON_BINDING.md), [03 Contracts](03_DATA_MODEL_AND_CONTRACTS.md), [10 Backtest engine](10_BACKTEST_ENGINE.md) |

---

## 1. Decision in one paragraph

The research UI talks to a **Python FastAPI server that runs in the same process as the Rust core**
(`vector_trading._core`, through PyO3). There is no CLI in the request path, so there is no process
start-up per action (the old design paid 0.3 to 1 s per call), and a long run reports progress and
accepts cancellation through the same `CancelToken` the library uses. The user's alphas are
Python, so the one process that must import Python code is the Python process anyway. The front
end is a **Vite + React + TypeScript** single-page app; its types are generated from the server's
OpenAPI document. The `pbt` CLI stays (Spec 13) and calls the same service layer; it is not used by the
server.

```
 Browser (Vite, React, TS)                    Python process (uvicorn, 127.0.0.1)                Rust (in-process)
┌─────────────────────────┐  HTTP/JSON + SSE ┌────────────────────────────────────┐   PyO3    ┌────────────────────┐
│ pages, Monaco editor,   │ ───────────────► │ server/   FastAPI routes (thin)    │ ────────► │ vector_trading._core│
│ charts, TanStack Query  │ ◄─────────────── │ services/ data, alphas, backtest,  │           │ Series, DataFrame, │
│ types from openapi.json │                  │           optimize, store, jobs,   │           │ ta, simulate,      │
└─────────────────────────┘                  │           catalog, completion      │           │ CancelToken        │
                                             │ host/     alpha + operator registry│           └────────────────────┘
                                             └────────────────────────────────────┘
```

## 2. Rules

| # | Rule |
|---|---|
| 1 | **No trading logic in routes or in TypeScript.** A route validates input, calls one `services` function and returns its result. Trading rules live in Rust ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md)). |
| 2 | **One service layer.** `vector_trading.services` is used by the server, the CLI and tests. A feature exists once. |
| 3 | **The API is versioned** (`/api/v1`), described by OpenAPI 3.1 at `/openapi.json`, with Swagger UI at `/docs`. TypeScript types are generated (`npm run gen:api`); hand-written copies of API types are not allowed. |
| 4 | **Every long action is a job** (backtest, check, optimize, download). The route returns `202` with a job id; progress and the result come from the job endpoints (section 6). |
| 5 | **Errors have one shape** (section 7) and map the error tree of [Spec 03 section 9](03_DATA_MODEL_AND_CONTRACTS.md). |
| 6 | **Local, single user.** The server binds `127.0.0.1` by default, has no login, runs the user's own alpha code and refuses a foreign Host or Origin (section 4.7). Alpha files are written only inside the alphas directory, with validated names (section 5.2). Binding to another address needs `--allow-remote` and prints a warning. |
| 7 | **Numbers cross the wire as JSON numbers; a missing value is `null`** (never `NaN`). Times are ISO-8601 UTC strings with `Z`. Money and prices are not rounded by the server. |
| 8 | **Large series are downsampled on request** (`max_points`), by a rule that keeps the first and last point and the extremes of each bucket. |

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
└── server/
    ├── app.py             # create_app(): FastAPI factory, CORS for the dev origin, static mount
    ├── origin_guard.py    # the Host and Origin guard (section 4.7)
    ├── errors.py          # exception handlers (section 7)
    ├── schemas.py         # request and response models (pydantic), the source of openapi.json
    └── routes/            # one module per resource group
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
| `GET /runs/{id}/weights?symbol=` | Target and realized weights |
| `DELETE /runs/{id}` | Delete a stored run |
| `POST /runs/compare` | `{run_ids[]}` returns aligned equity and a metrics table |
| `POST /optimizations` | Job. Grid or random search ([Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md)) |
| `GET /optimizations/{id}`, `GET /optimizations/{id}/results?page=&sort=&min_trades=` | Ranked combinations with train and test metrics and the overfit indicators |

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

No web page may make the server act for it. One pure ASGI middleware, `OriginGuardMiddleware`
(`server/origin_guard.py`), is the outermost middleware in normal ("local") mode and in remote mode
([Spec 30](30_MOBILE_REMOTE.md)). It decides every HTTP and websocket request from the `Host` and
`Origin` headers alone; any other request type, such as lifespan, passes through. So it covers
every route, the docs, the static files, the web UI and both streams, and it answers before CORS
and before the auth rule of Spec 30 section 3.2. A pure function in `services/origins.py` (no
ASGI, no FastAPI) makes the whole decision, in this order: the number and syntax of `Host`, the
host name, then `Origin`. Header values are decoded as latin-1, so the parsers see and refuse
non-ASCII bytes. The guard stops web pages; it is not a login (rule 6).

**Host rule.**

* A request has exactly one `Host` header, and it parses; otherwise the answer is 400. An empty
  value, a control or non-ASCII character, userinfo, bad brackets and a bad or out-of-range port do
  not parse.
* A name is read in lower case, with no trailing dot, and an IPv6 address without its brackets.
* **Local mode** allows any IP literal (IPv4, or IPv6 in brackets), `localhost` and the names the
  user listed. The port is not compared. An IP literal is safe: DNS rebinding needs a name the
  attacker controls, which the browser sends as the `Host`, and a page served from an IP literal is
  its own origin, so the Origin rule covers it. So `--host 0.0.0.0`, Docker port publishing, LAN
  and VPN addresses and `[::1]` need no listed address.
* **Remote mode** does not check names: every route except `GET /healthz` and pairing needs a
  device token, which no page can hold, and phones pair by name.
* `X-Forwarded-Host` and `Forwarded` are never read: a rebinding page is same-origin and can set
  them.

**Origin rule** (both modes).

* No `Origin` header: allowed. Browsers send `Origin` on every non-`GET` request and on every
  cross-origin fetch, so a cross-site write always carries one. Scripts, curl, httpx and the phone
  app send none.
* `Origin: null`, more than one `Origin`, or one that does not parse: 403. A page can make its own
  `POST`s send `null`, for example with `Referrer-Policy: no-referrer`. An origin parses when it is
  `http` or `https` with a host and an optional port, and no path, query or userinfo.
* Allowed:
  * the request's own origin: the `Origin`'s host and port equal the `Host`, after lower-casing,
    removing a trailing dot and dropping the default port of the `Origin`'s scheme;
  * in local mode only, the two Vite dev origins `http://127.0.0.1:5173` and
    `http://localhost:5173`, in every local server, and the listed origins.
* Anything else: 403.
* A cross-site `GET` without an `Origin` is not refused by `Sec-Fetch-Site`: `GET` routes only
  read, and a foreign page cannot read the answer.

**Content type.**

* `pyproject.toml` requires `fastapi>=0.132`. FastAPI 0.131.0 reads a body that has no content type
  as JSON, and a browser can send such a body to another site without a preflight.
* No route may turn `strict_content_type` off. A test pins 422 for a JSON route called without a
  JSON media type (`application/json` or `application/*+json`).
* Content types cannot protect the multipart route or the routes without a body; the Origin rule
  does.

**Extra hosts and origins** (local mode only).

| Option of `pbt serve` (repeatable) | Variable (comma list; empty items skipped) | An entry is |
|---|---|---|
| `--allow-host NAME` | `VT_ALLOWED_HOSTS` | an exact ASCII host name, with no wildcard, port or scheme |
| `--allow-origin URL` | `VT_ALLOWED_ORIGINS` | an exact `http(s)://host[:port]`, with no path; never `null` |

* A bad entry raises `ConfigError` naming it: a wildcard, a leading dot, a scheme or port in a
  host, a path, `null` or a non-ASCII character. An IP literal or `localhost` in the host list is
  accepted and changes nothing. A good entry is read as the header is: lower case, with no trailing
  dot on a host and no default port on an origin.
* `serve` merges the options with the variables already set, checks every entry, and writes the
  merged, sorted lists back to the two variables before it starts uvicorn, as it does for
  `VT_SCHEDULER`. A bad entry stops `serve` before it binds.
* `create_app` has the keyword-only parameters `allowed_hosts: str | None = None` and
  `allowed_origins: str | None = None`, comma lists in the variables' format; `None` reads the
  variable. A bad value raises `ConfigError`, which also covers `pbt ui`.
* Listed origins are also added to CORS.
* After its banner, `serve` prints one more line on stderr:
  `  answers to: localhost, any IP address[, NAME...]; web pages: same origin, Vite dev[, ORIGIN...]`.
* With `--remote`, both options are refused with
  "--allow-host and --allow-origin are only allowed without --remote". Remote mode reads neither
  variable (nor either parameter) and prints nothing about them.
* List only names that you control and that point at this machine: whoever controls a name's DNS
  can rebind it.

**Errors, websockets and logging.** The guard sends its own answer, with the error body of
section 7 and kinds in the style of the remote-mode kinds (Spec 30 section 3.3).

| Status | `kind` | When | `details` |
|---|---|---|---|
| 400 | `HOST_NOT_ALLOWED` | `Host` missing, repeated or malformed, or (local mode) a name that is not allowed | `host` |
| 403 | `ORIGIN_NOT_ALLOWED` | `Origin` `null`, repeated, malformed or not allowed | `origin` |

Each refusal has a reason, which selects the message (exact):

| Reason | Local mode message | Remote mode message |
|---|---|---|
| `host_missing`, `host_repeated`, `host_malformed` | "the request needs exactly one valid Host header" | the same |
| `host_not_listed` | "this server does not answer to the host name '<name>'; to use it, start it with: pbt serve --allow-host <name>" | never sent |
| `origin_null`, `origin_repeated`, `origin_malformed` | "the Origin header is not one valid origin" | "remote mode takes no requests from web pages" |
| `origin_not_listed` | "this server takes no requests from pages on <origin>; to allow it, start it with: pbt serve --allow-origin <origin>" | "remote mode takes no requests from web pages" |

* Values in `details` and in the log are cut to 255 characters.
* A refused websocket is closed with code 1008 before it is accepted.
* Each distinct refused value is logged once as a warning, with `%r`, up to 100 values per
  process.

**Clients** and the headers they send:

| Client | How it calls | `Host` it sends | `Origin` it sends |
|---|---|---|---|
| Web UI served by the server | same origin: `fetch("/api/v1/cli")` with JSON (`web/src/api/transport.ts`) | what the user typed | its own, on `POST` |
| Vite dev, `npm run dev` | proxies `/api`, `/healthz`, `/docs` and `/openapi.json` with `changeOrigin` off (`web/vite.config.ts`) | `localhost:5173` or `127.0.0.1:5173` | `http://localhost:5173` or `http://127.0.0.1:5173` |
| Web end-to-end tests (Playwright) | `VT_E2E_URL`, default `http://127.0.0.1:8123` (`web/playwright.config.ts`) | `127.0.0.1:8123` | its own |
| Terminal UI | starts the CLI as a child (`apps/tui/src/backend.rs`) | no HTTP | none |
| Desktop | Tauri IPC with a CLI child per call; `serve` is refused (`apps/desktop/src-tauri/src/allowlist.rs`) | no HTTP | none |
| Phone | `expo/fetch` to `scheme://host:port` (`apps/mobile/src/api/http.ts`) | an IP address or a name | none expected; not checked on a device |
| `pbt remote status` and `pbt remote pair` | `httpx.get` of `/healthz` (`services/remote/server_json.py`) | the IP in `server.json` | none |
| `make mobile-e2e` | a real `serve --remote` on loopback, plain and `--tls`, with the app's client in Node (`scripts/mobile_e2e.py`) | `127.0.0.1` | none |
| Container | `pbt serve --host 0.0.0.0 --allow-remote` (`Dockerfile`); published on `127.0.0.1:8000`, plus the Traefik router for `vector-trading.equitysi.local` (`compose.yaml`) | `127.0.0.1:8000`, or the router name, since Traefik passes `Host` through by default | its own |
| curl, scripts, a bot's agent | direct | as typed | none |

In local mode a LAN name needs `--allow-host`, and the compose file that holds the router labels
lists the router name in `VT_ALLOWED_HOSTS`. A proxy that rewrites `Host` needs `--allow-origin`
for the public origin.

**Tests** let the `TestClient`'s Host, `testserver`, through with `VT_ALLOWED_HOSTS` in
`tests/conftest.py`, never in code: no code lists `testserver`. A function-scoped autouse fixture
sets `VT_ALLOWED_HOSTS` to `testserver` and `VT_ALLOWED_ORIGINS` to an empty string; a test of the
defaults deletes the variable first.

## 5. Services

### 5.1 Jobs

`JobManager` owns a `ThreadPoolExecutor` (default `min(4, cpu_count)`). Rust releases the GIL, so
two backtests overlap in Rust and interleave only in the user's Python alpha. A job has a
`CancelToken`, a bounded event buffer (last 500 events, replayed to a late subscriber) and a state:
`queued`, `running`, `succeeded`, `failed`, `cancelled`. Jobs live in memory; the stored result
(a run) is durable in SQLite. On start-up, runs left `running` are marked `failed` with
`interrupted`.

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

One SQLite file (`data/vt.sqlite`, WAL mode). Tables: `runs` (id, kind, alpha, source_hash,
params_json, dataset, dataset_fingerprint, profile, request_json, metrics_json, diagnostics_json,
state, created, duration_ms), `run_series` (run_id, name, payload as compressed JSON or Parquet
bytes: equity, trades, positions, weights), and the optimization tables of Spec 12. Schema changes
are versioned SQL files applied at start-up.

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
  compounded, with Sharpe (252-day year), annual and total return, maximum drawdown, days and period;
* per member: days, return, Sharpe and the mean absolute correlation with the others;
* **suggestions**: the alphas outside the pool with a backtest, least correlated first (mean and
  maximum absolute correlation with the members, and the correlation with the pool).

A pool has at most 40 alphas; an alpha without a successful backtest is listed in `missing`.
Pool figures describe the in-sample runs they are built from: they do not predict anything.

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

The guard of section 4.7 answers before any route, in both modes, with `HOST_NOT_ALLOWED` (400) and
`ORIGIN_NOT_ALLOWED` (403), in the style of the remote-mode kinds
([Spec 30](30_MOBILE_REMOTE.md) section 3.3).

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
| Server state | TanStack Query; types from `openapi-typescript` (`npm run gen:api`) and a typed `fetch` client (`openapi-fetch`) |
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

### 9.5 Directory layout

```
web/
├── package.json  vite.config.ts  tsconfig.json  index.html  tailwind.config.ts
├── src/
│   ├── main.tsx  router.tsx
│   ├── api/            # generated types (schema.d.ts), client.ts, hooks per resource, sse.ts
│   ├── editor/         # Monaco setup, completion/hover/signature providers, markers
│   ├── features/       # alphas, runs, datasets, profiles, optimize, jobs
│   ├── components/     # Chart, MetricsGrid, DataTable, ParamForm, JobProgress
│   └── styles/
└── tests/  e2e/
```

The built app (`web/dist`) is served by the FastAPI process (`StaticMount`) so a user runs one command:
`pbt serve` (or `uvicorn vector_trading.server.app:create_app --factory`). In development Vite runs on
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
* **API contract tests**: FastAPI `TestClient`; every route's success and error shape; the generated `openapi.json` is committed and a test fails when the code and the file differ.
* **Autocomplete tests**: a table of `(buffer, cursor) -> expected labels` for `df.`, `ta.`, `df["`, keyword arguments and the `@register_alpha` parameters.
* **Front end**: Vitest for providers and hooks; Playwright for the flows of section 9.4 against a server started with the sample data.

## 12. Acceptance checklist

- [ ] `uvicorn` starts one process serving `/healthz`, `/docs`, `/api/v1/*` and the built UI.
- [ ] A backtest started from the UI streams progress, can be cancelled, and is stored and listed.
- [ ] A new alpha can be created, edited with completion and diagnostics, saved and run without leaving the page.
- [ ] `openapi.json` is committed and the TypeScript types are generated from it; CI fails on a difference.
- [ ] No route contains trading logic; no TypeScript file computes a metric.
- [ ] The CLI and the server call the same `services` functions.

## 13. Tasks

| ID | Task | Size | Depends on |
|---|---|---|---|
| API-01 | `_core.ta` Series-level operators from the Rust registry; generated `ta` wrappers and `ta.pyi` | M | RS-02 |
| API-02 | `host/` registry (`register_alpha`, `register_ta`, discovery, import check) and evaluation guard on `_core` types | M | API-01 |
| API-03 | `services/data`, `profiles`, sample generator, Parquet and CSV load | M | API-02 |
| API-04 | `services/backtest` (alpha to weights to `simulate`), `store`, `jobs` | L | API-02, API-03 |
| API-05 | FastAPI app: routes, error mapping, SSE, OpenAPI file, static mount, `pbt serve` | L | API-04 |
| API-06 | `catalog`, `lint`, `completion` services and routes | M | API-01, API-02 |
| API-07 | `services/optimize` and routes | L | API-04 |
| WEB-V1 | Vite app shell, router, generated client, theme, jobs drawer | M | API-05 |
| WEB-V2 | Alpha Studio: Monaco, providers, markers, parameter form, run panel | L | WEB-V1, API-06 |
| WEB-V3 | Runs list, run detail with charts, compare | L | WEB-V1 |
| WEB-V4 | Datasets and profiles pages | M | WEB-V1 |
| WEB-V5 | Optimization page | M | WEB-V1, API-07 |
| WEB-V6 | Playwright flows, contract tests, docs | M | all |
