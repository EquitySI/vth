# Spec 41: Extension Interfaces (data sources, execution algorithms, brokers, JS plugins)

| | |
|---|---|
| **Status** | Ready. Contract (CCR, decision [D-136](24_DECISIONS_AND_OPEN_QUESTIONS.md)). A change needs a CCR ([Spec 21](21_TEAM_WORKFLOW.md) section 6). The types, manifests, conformance suite, discovery of `vector_trading.sources`, the folder install and the JS host are built; the five sources outside the official four are installable packages (COM-09, section 14). |
| **Milestone** | M6 |
| **Code** | `vector_trading/extensions/` (`contracts.py`, `manifest.py`, `testing.py`, `vth-plugin.schema.json`), `vector_trading/services/sources/base.py` (`Source.load`, `bars_frame`, `SOURCE_CONTRACT_REVISION`) |
| **Amends** | [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) sections 1 and 3, [Spec 36](36_PRODUCT_NAMES.md) section 4, [Spec 37](37_PLUGIN_PACKAGES.md) sections 2, 3, 4, 6, 8, 9 and 13; notes on [Spec 33](33_LIVE_CONNECTORS.md) and [Spec 35](35_EXECUTION_MODEL.md) (section 11) |
| **Related** | [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 1.3 (time), [Spec 16](16_WEB_UI.md) (the dense style, the sidebar), [Spec 34](34_SANDBOX_LIVE_SPLIT.md) (the live halves) |

vth stays a small core. A person extends it in Python (a data source, an execution algorithm, a
broker) against interfaces this spec fixes, and in JS (a read-only tab in the app). This spec
writes down the three Python contracts, the two manifests, the conformance suite and the JSON
that `vth plugins` returns, so that the cards that build discovery, install and the JS host start
from one text.

---

## 1. Scope

* **In scope.** The data contract (historical load, realtime append); the execution and broker
  contracts as they are; the `[tool.vth]` manifest of a Python package; the conformance suite;
  the `vth-plugin.json` manifest, the sandbox and host API 1 of a JS plugin; the fields of
  `vth plugins list`, `install`, `js-list` and `js-install`.
* **Not changed.** `ExecutionAlgo` (revision 1, [Spec 35](35_EXECUTION_MODEL.md) section 12) and
  `Connector` (revision 2, [Spec 33](33_LIVE_CONNECTORS.md)). No file of `connectors/` or
  `execution/` changes for this spec.
* **Out of scope.** A package store, signing, installing a JS plugin from the web page, a plugin
  that places an order or reads an account (section 8.4), and splitting a broker package into one
  folder per venue.
* **No second interface.** A data source is the `Source` of
  [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 3. A second `DataSource` protocol beside
  it would fork that spec and break every built-in source for no gain.

## 2. The contracts

`vector_trading/extensions/contracts.py` names every type below. It defines none of them: the data
types live in `services/sources/base.py`, the execution types in `services/execution/models.py`
and the broker types in `connectors/`. A package imports them from `contracts`, so it never
depends on where core keeps them.

### 2.1 Data load (historical)

```python
@dataclass
class DownloadRequest:
    source: str; market: str; symbols: list[str]; interval: str
    start: datetime; end: datetime            # aware UTC
    scale: float | None = None; extra: dict[str, Any] = {}

@dataclass(frozen=True)
class Chunk:  symbol: str; start: datetime; end: datetime
@dataclass(frozen=True)
class Bar:    end: datetime; open: float; high: float; low: float; close: float; volume: float

class Source:
    def plan(self, request: DownloadRequest) -> list[Chunk]
    def fetch(self, chunk: Chunk, request: DownloadRequest) -> list[Bar]
    def load(self, request: DownloadRequest, cancel: CancelToken | None = None) -> polars.DataFrame
```

* `Bar.end` is the bar **end** in UTC and timezone-aware ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md)
  section 1.3, [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 2). A naive `end` is a `DataError`.
* `plan` splits a request into chunks, the progress unit. `fetch` reads one chunk. The HTTP layer
  (`Http`) retries, spaces requests and checks the cancel token; a source reads the network only
  through `self.http`.
* **`load` is new.** Its default runs `check(request)`, then `plan` and `fetch` for each chunk
  (checking `cancel` before each), drops the bars still forming (`end` after the time of the call,
  Spec 27 section 4), and returns the dataset format through `bars_frame`: columns `datetime`
  (`Datetime("ns", "UTC")`, the bar end), `symbol` (`String`) and `open`, `high`, `low`, `close`,
  `volume` (`Float64`); sorted by `(symbol, datetime)`; unique `(symbol, datetime)` (the later
  bar wins); no non-positive price (that bar is dropped); `low` and `high` widened to hold
  `open` and `close`; negative volume made 0. Prices are multiplied by `request.scale`, else the
  market's `default_scale`, else 1; volume is not. `Datetime("ns", "UTC")` is the type of every
  dataset ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 10.2).
* A source may override `load` and must return that same frame; `check_source` (section 6) runs it
  when the package gives a mock transport. `load` keeps the signature `(self, request, cancel)`.
* One dataset per `(source, market, interval)`: the symbol list is configuration, not part of the
  identity ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 15).
* Download jobs still call `plan` and `fetch` (they report per-chunk progress and name each
  symbol); `load` is the entry for a caller that wants the frame at once, and the shape the
  conformance suite checks.

### 2.2 Realtime append

```python
@dataclass(frozen=True)
class StreamBar:  symbol: str; interval: str; bar: Bar

class Source:
    streams: bool = False
    def stream(self, market: Market, symbols: list[str], interval: str,
               cancel: CancelToken) -> Iterator[list[StreamBar]]

def append_bars(dataset_id: str, updates: Iterable[StreamBar], *,
                settings: Settings | None = None, now: datetime | None = None) -> int
```

* `stream` yields lists of updates (several together when they arrive together) until `cancel` is
  set or the link breaks. The same bar is sent again as it grows, until its period ends; prices
  are in the units of a download (the market's factor applied, not `scale`).
* **Core appends; a package never writes a dataset.** `append_bars` returns the number of rows
  written:
  1. an update whose `bar.end` is after `now` (default: the time of the call) is dropped, because
     its close would still change;
  2. an update that `clean` rejects (a non-positive price) is dropped;
  3. an update ending **before the dataset's first bar** is dropped, so a stream cannot extend a
     dataset backwards; an update ending at the first bar is kept;
  4. the rest is an **upsert on `(symbol, datetime)`: the new bar wins**; two updates of one bar in
     one call give the later one; a row identical to the stored one is not a write (the count is 0);
  5. it writes under the dataset's lock, so there is one writer at a time
     ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 11.5), replaces the Parquet file by a
     rename, and rewrites the sidecar. The Rust panel validator is the authority on the result.
  A dataset id that does not exist is a `DataError`; an id that is not a dataset id is a `ConfigError`.
* A source with `streams = False` is polled with `fetch` four times per bar
  ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 4.1), unchanged.

### 2.3 Execution fired

`ExecutionAlgo` as it is ([Spec 35](35_EXECUTION_MODEL.md) section 12):

```python
class ExecutionAlgo(Protocol):
    name: str; version: str; options_schema: Mapping[str, str]; contract_revision: int
    def validate(self, parent: ParentOrder, constraints: Constraints) -> None
    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]
    def decide(self, snapshot: Snapshot, state: ParentState) -> Send | Wait | Finish | Refuse
```

`decide` is the "execution fired" call: it is pure (no clock, I/O or connector; the AST lint of
`lint_algo` enforces it) and returns the one decision for this snapshot. The runtime, not the
algorithm, sends the child order.

### 2.4 Broker call

`Connector` as it is ([Spec 33](33_LIVE_CONNECTORS.md)), every method `async`:
`connect()`, `close()`, `auth(inputs) -> AuthStep | None`, `instruments()`, `constraints(symbol)`,
`account()`, `submit(order) -> OrderAck`, `cancel(client_order_id)`, `open_orders()`,
`fills_since(cursor) -> FillsPage`, `quote(symbol, *, at=None) -> Quote | None`, `doctor()`.
`hosts` must be declared for every environment the class serves, and the constructor enforces them
(Spec 33 C9).

## 3. Contract revisions

Every extension declares `contract_revision`; core refuses a package outside the range it supports:

| Kind | Declared in | Supported |
|---|---|---|
| `source` | `Source.contract_revision` (default 1) and `[tool.vth]` | 1 (`SOURCE_CONTRACT_REVISION`) |
| `execution` | `ExecutionAlgo.contract_revision` and `[tool.vth]` | exactly `EXEC_CONTRACT_REVISION` (1) |
| `connector` | `Connector.contract_revision` (default 1) and `[tool.vth]` | `MIN_CONTRACT_REVISION` to `CONTRACT_REVISION` (1 to 2) |

`contracts.supported_revisions(kind)` returns the pair. A newer revision is "built for a newer
core: upgrade the package"; an older one is "too old". A change to a contract raises its revision
and is a CCR.

## 4. Entry points and discovery

| Kind | Entry-point group | The value |
|---|---|---|
| `source` | `vector_trading.sources` (new) | a `Source` subclass, or a tuple or list of them, or a zero-argument callable returning those |
| `execution` | `vector_trading.execution` | as Spec 35 section 12 |
| `connector` | `vector_trading.connectors` | as Spec 33 section 7 |

* `discover_sources()` (built by COM-02, in `services/sources/__init__.py`) reads the group once per
  process. A broken package is reported with its name and never crashes the list; a source whose id
  is already served (a built-in or another package) is refused, naming both.
* Core imports a source package only to read the group; the check child of
  [Spec 37](37_PLUGIN_PACKAGES.md) section 8 does it in a new process for an install.

## 5. The Python manifest

A package's own `pyproject.toml` carries:

```toml
[tool.vth]
kind = "source"                      # "source" | "execution" | "connector"
contract_revision = 1
hosts = ["api.example.com"]          # the hosts it contacts
sends = "The symbol list, to api.example.com."
credentials = ["API_KEY"]            # the fields it asks for
```

### 5.1 Fields and rules

| Field | Type | Rule |
|---|---|---|
| `kind` | string | `source`, `execution` or `connector` |
| `contract_revision` | integer | in the range of section 3 for `kind` |
| `hosts` | list of strings | lower-case host names, optional `:port`, no scheme, path or wildcard, no repeat, at most 32. `source` and `connector`: at least one. `execution`: empty |
| `sends` | string | one line, at most 300 characters: what data leaves and where. Required for `source` and `connector`; `execution` defaults to `Nothing.` |
| `credentials` | list of strings | upper-case field names (`[A-Z][A-Z0-9_]*`), no repeat. `execution`: none |

Any other key in `[tool.vth]` is refused, naming it. `manifest.parse_package_manifest(text)`
reads a `pyproject.toml` text and returns a `PackageManifest` (`to_dict()` gives the JSON of
`vth plugins install`); every refusal is a `ConfigError` that names the field.

### 5.2 What `hosts` means

Python cannot be sandboxed: a package is arbitrary code with the person's rights. `hosts` is a
**declaration the person reviews**, not a wall. For `source` and `connector` core's `Http` and the
connector host check refuse a request to a host the class does not name, which stops honest
mistakes; for `execution` the AST lint forbids network imports. Neither stops malice.

### 5.3 The names of a kind

| `kind` (manifest) | `kind` of a `vth plugins list` item | Group | Folder in a community repository | Package prefix ([Spec 36](36_PRODUCT_NAMES.md) section 4) |
|---|---|---|---|---|
| `source` | `source` | `vector_trading.sources` | `data/<name>` | `vth_data_` |
| `execution` | `execution` | `vector_trading.execution` | `execution/<name>` | `vth_exec_` |
| `connector` | `connectors` | `vector_trading.connectors` | `broker/<name>` | `vth_broker_` |

The `--folder` rule is `^(data|execution|broker)/[a-z0-9][a-z0-9-]*$`.

## 6. The conformance suite

`vector_trading/extensions/testing.py`: one function per kind. A package's own tests call it, and
the install check child runs it. Each runs **offline**: a source gets a transport that refuses
every request unless the caller passes its own mock. Each raises `ExtensionCheckError`
(a `ConfigError`) whose `problems` list every finding, or returns `None`.

| Function | Checks |
|---|---|
| `check_source(cls, *, http=None, request=None)` | `id` (`[a-z0-9]+(-[a-z0-9]+)*`), `name`, `description`, `notes`; `contract_revision`; `markets` (not empty, unique ids; each market: id, kind, currency, an IANA `timezone`, `close` as `HH:MM` or `24:00`, `intervals` in `INTERVAL_SECONDS`); `plan` and `fetch` implemented; `stream` implemented when `streams` is true; `load` keeps its signature; the class builds with an `Http`; `plan` returns `Chunk`s with aware UTC `start < end`. With `http`: `load(request)` returns the dataset format of section 2.1 (columns and types, sorted, unique, positive prices, `low <= open, close <= high`, no negative volume, not empty) |
| `check_algo(algo, *, lint=True)` | the checks of Spec 35 section 12 (name, a built-in name is reserved, `version`, `contract_revision`, `options_schema`, the three methods), and with `lint` the `lint_algo` review of the files of its class and methods. It runs no `decide`: the package's own tests do, with `run_algo` |
| `check_connector(cls)` | the registration rules of the registry (id, `fields`, `auth_steps`, `capabilities`, halves, `contract_revision`); every coroutine of section 2.4 is `async`; `hosts` declared in lower case for every environment the class serves; `base_urls` on those hosts. The behaviours of Spec 33 section 9 stay in `ConnectorContract`, which the package's tests subclass |

A source folder cannot merge into a community repository without passing `check_source`, an
execution folder without `check_algo`, a broker folder without `check_connector` and
`ConnectorContract`.

## 7. Where packages live

A community repository is a Git repository the person names with a URL; core names none
([Spec 37](37_PLUGIN_PACKAGES.md) section 2).

```text
data/<name>/        pyproject.toml  src/vth_data_<name>/__init__.py   tests/    # kind source
execution/<name>/   pyproject.toml  src/vth_exec_<name>/...           tests/    # kind execution
broker/<name>/      pyproject.toml  src/vth_broker_<name>/...         tests/    # kind connector
<name>/             vth-plugin.json  index.html  main.js  style.css   tests/    # a JS plugin, in its own repository
```

Packages that already exist keep their distribution names, so every install and
[Spec 36](36_PRODUCT_NAMES.md) stay true: `vector-trading-exec` (package `vector_trading_exec`)
sits in `execution/exec`, and `vector-trading-connectors` (package `vector_trading_connectors`) in
`broker/connectors`. A folder installs by the distribution name of its `pyproject.toml`
(`[project].name`, PEP 503), and builds under the rules of [Spec 37](37_PLUGIN_PACKAGES.md)
section 7.4 applied to `<folder>/pyproject.toml`.

## 8. JS plugins

A JS plugin is a folder of static files shown in one tab of the app, in a sandbox with one door:
`postMessage` to the host. It is read-only.

### 8.1 The manifest `vth-plugin.json`

```json
{"schema": "vth.plugin.v1", "name": "example-chart", "title": "Example chart", "version": "1.0.0",
 "entry": "index.html", "icon": "chart", "host_api": 1, "permissions": ["market.read"],
 "connect": ["wss://stream.example.com"], "sends": "The symbols you chart, to the quote stream."}
```

| Field | Rule |
|---|---|
| `schema` | exactly `vth.plugin.v1` |
| `name` | `^[a-z0-9][a-z0-9-]*$`, at most 48; also the folder name and the id in the URL |
| `title` | one line, 1 to 80 characters |
| `version` | `major.minor.patch`, with an optional `-` or `+` suffix |
| `entry` | a relative path to an `.html` file in the folder: no leading `/`, no `.` or `..` segment, only `[A-Za-z0-9._-]` and `/` |
| `icon` | optional, one word, default `plugin` |
| `host_api` | exactly `1` |
| `permissions` | optional, a subset of `["market.read"]`, no repeat |
| `connect` | optional list of exact origins `wss://host[:port]` or `https://host[:port]`: lower case, no wildcard, no path, no `http:` or `ws:`, port 1 to 65535, no repeat, at most 32 |
| `sends` | one line, at most 300 characters: what data leaves the browser and where. Required |

Any other key is refused. `vector_trading/extensions/vth-plugin.schema.json` is the JSON Schema of
this manifest (the top level) and of the host API messages (`$defs`); `manifest.parse_js_manifest`
is the parser, and a test keeps the two in agreement on a table of valid and invalid manifests. The
port range is the one rule only the parser checks.

### 8.2 Install (terminal only)

```text
vth plugins js-install <name> (--url <https git URL> --folder <name> [--commit <SHA>] | --path <DIR>) [--dry-run]
vth plugins js-remove <name>
vth plugins js-list
```

`js-install` clones with the git settings of [Spec 37](37_PLUGIN_PACKAGES.md) section 7.3, reads and
checks the manifest, allows only the extensions `.html .js .css .json .svg .png .woff2 .txt`,
refuses symbolic links, submodules and a total over 5 MB, and copies the files to
`~/.vector-trading/plugins-js/<name>/<commit>/` (`<commit>` is `folder` for a `--path`). No code
runs on the host at install. The same terminal-only guard as Spec 37 section 5 applies to
`js-install` and `js-remove`; `js-list` runs everywhere and is read-only. The web page builds the
command to copy, as it does for Python packages. A JS change needs no restart.

### 8.3 Serving and the sandbox

* `GET /plugins-static/<name>/<version>/<path>` serves the installed files read-only, with no token
  in the URL, only for an installed plugin, with the headers
  `Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src <the connect list>; base-uri 'none'; form-action 'none'; frame-ancestors 'self'`,
  `Permissions-Policy: ()` and `X-Content-Type-Options: nosniff`.
* The tab renders `<iframe sandbox="allow-scripts" src="/plugins-static/...">`: never
  `allow-same-origin`, `allow-top-navigation`, `allow-popups`, `allow-forms` or `allow-modals`.
  The plugin has an opaque origin, so it cannot read the app's `localStorage`, its cookies or the
  gateway token, and cannot call `/api/v1`.

### 8.4 Host API 1

Wire protocol `vth.plugin.v1`: JSON messages through `postMessage`, at most 1 MB each, at most 50
messages per second per plugin. The host drops a message whose `event.source` is not that
plugin's iframe. A small shim (about 3 KB) the host serves with the plugin exposes `window.vth`.

| Method | Params | Result |
|---|---|---|
| `vth.hello()` | none | `{host_api: 1, theme: "light" or "dark", name, version}` |
| `vth.market.datasets()` | none | list of `{id, source, market, interval, symbols}` |
| `vth.market.history(...)` | `{dataset, symbols?, start?, end?, limit?}`, `limit` at most 5000, times ISO-8601 UTC | columnar `{datetime[], symbol[], open[], high[], low[], close[], volume[]}` |
| `vth.market.subscribe(...)` | `{dataset, symbols}` | a subscription id; `bar` events with the fields of a `StreamBar` |
| `vth.market.unsubscribe(id)` | `{subscription}` | null |
| `vth.ui.setTitle(text)` | `{text}`, at most 80 characters | null |
| `vth.ui.onTheme(cb)` | none (client side) | a `theme` event, `"light"` or `"dark"` |
| `vth.ui.setStatus({state, detail?})` | `{state, detail?}`, `state` is `"running"` or `"disconnected"`, `detail` at most 200 characters | null; the tab shows the state |
| `vth.ui.setQuery(params)` | `{params}`: an object of at most 20 keys (`[A-Za-z0-9_-]`, 1 to 40) with string values of at most 200 characters | null; the host replaces the query of the address with it |
| `vth.ui.onRetry(cb)` | none (client side) | a `retry` event: the person pressed **Retry now**, so the plugin tries its connection again at once |

On the wire a request is `{protocol, id, method, params?}`, a response is `{protocol, id, result}`
or `{protocol, id, error: {code, message}}` with `code` one of `PERMISSION`, `NOT_FOUND`,
`INVALID`, `RATE_LIMITED`, `TOO_LARGE`, `INTERNAL`, and an event is `{protocol, event, subscription?,
data}`. `market.*` needs `market.read` in the manifest. **There is no method to place or cancel an
order, read an account, a token or a file, use the clipboard, or reach the gateway.** The
`hostRequest` schema has exactly these eight methods, so a message with another name is invalid.

**The state of a tab.** The tab shows one of `loading`, `running`, `disconnected`, `blocked` and `crashed`.
`running` and `disconnected` come from `vth.ui.setStatus`; the host derives the other two itself.
`blocked`: the frame's content security policy stopped a load or a connection (the shim reports the
`securitypolicyviolation` event). `crashed`: an uncaught error or rejected promise in the frame, a
message the host dropped (one with no usable `id`, over 1 MB or over the rate; a request with an `id` that is invalid gets an `INVALID` error and is no crash), or no message for 30 seconds (the
shim sends an `alive` message every 10 seconds). `blocked` and `crashed` stay until **Retry now**,
which starts the frame again; from `disconnected` it sends the `retry` event. `vth.ui.setQuery`
replaces the address with `replace`, never `push`, so a call adds no history entry. The shim reports
to the host with a `pluginEvent` message (`alive`, `violation`, `error`): it has no id and no answer.

### 8.5 The app

One sidebar item, **Plugins** (`/plugins`), opens the Python packages page with a second tab,
**JS plugins** (the install command and the list). Each installed JS plugin is a child item that
opens `/plugins/js/<name>?<query>` in the tab bar; the URL and its query are the view, so a reload
or a pasted address restores it. Dense style ([Spec 16](16_WEB_UI.md)).

## 9. The JSON of `vth plugins`

The constants of these fields are in `contracts.py` (`PLUGINS_LIST_FIELDS` and the others); a test
keeps this section and the constants in step. COM-04 builds them; COM-05 reads them. Fields are
added to the existing `vt.*.v1` documents and none is removed or renamed.

### 9.1 `vth plugins list` (`vt.plugins.list.v1`)

The top level keeps `install_mode`, `changes`, `cli`, `items` ([Spec 37](37_PLUGIN_PACKAGES.md)
section 3). `items` holds every installed distribution that registers one of the three groups,
plus the two catalog names even when they are not installed. Catalog rows come first in catalog
order, then the other distributions sorted by `name`. A distribution that registers two groups
gives one item per group.

Each item has the fields `name`, `kind`, `group`, `package`, `installed`, `version`, `source`,
`status`, `error` and `provides`, with the meaning of Spec 37 section 3, and:

| Field | For a distribution that is not a catalog row |
|---|---|
| `name` | the distribution name, PEP 503-normalized |
| `kind` | `source`, `execution` or `connectors` (section 5.3); a catalog row keeps `connectors` or `execution` |
| `group` | the entry-point group of the kind; the first value may be `vector_trading.sources` |
| `package` | the top-level import package of the entry point's value |
| `installed` | always true |
| `provides` | `source`: the sorted source ids; `connectors`: the sorted `"<id>:<ENVIRONMENT>"`; `execution`: the sorted algorithm names |
| `source` | as Spec 37, and a `git` source gains `folder` (string, or null when the package was built from the repository root) |

`status` is `ok`, `broken` or `not_installed`. A distribution whose entry point does not load, or
whose `contract_revision` is outside the range of section 3, is `broken` with its `error`. Nothing
else is added to an item: the manifest is shown by `install` before pip runs (section 9.2), and
`list` never imports plugin code in its own process.

### 9.2 `vth plugins install` (`vt.plugins.change.v1`)

The fields of Spec 37 section 9 (`action`, `name`, `before`, `after`, `status`, `error`,
`restart_required`) and `manifest`: the `PackageManifest.to_dict()` the person reviewed (`kind`,
`contract_revision`, `hosts`, `sends`, `credentials`), or null for a catalog name installed
without a manifest. `status` gains `dry_run`: `install ... --dry-run` clones and inspects, prints
the notice and the manifest, installs nothing and exits 0; `after` then holds the `version` and
`commit` an install would give, and `restart_required` is false.

### 9.3 `vth plugins js-list` (`vt.plugins.js.list.v1`)

`{changes, cli, items, installed, reviews}`. `changes` and `cli` have the meaning of Spec 37
section 3. The three lists hold the installed plugins twice and the kept dry runs once; a person
or a page reads `installed` and `reviews`, and `items` stays for the readers of the first form.
The command and the server's `GET /api/v1/plugins-js` (which adds `schema`) return this one
document, built by one reader: the plugins are the folders `<name>/<version>/` under
`~/.vector-trading/plugins-js` (the folder `VT_PLUGINS_JS_DIR` names, when set) that the host
serves, `<version>` being the commit or `folder`, so a plugin that is `ok` here is served and a
plugin that is `broken` is not. `js-install` writes that layout and nothing else a host reads:
`install.json` beside the version folder is a note about the source, and `.reviews/` is not a
plugin name, so neither is listed or served.

`items`: each item has `name`, `title`, `version`, `commit` (the version folder; null for a
`--path`), `source` (`{kind: "git", url, commit, folder}` or `{kind: "folder", path}`; a user and
password are removed from every URL; null when the folder has no valid `install.json`, as one put
there by hand), `entry`, `icon`, `host_api`, `permissions`, `connect`, `sends`, `status` (`ok` or
`broken`) and `error` (null, or `"<ExceptionClass>: <message>"` cut to 500 characters). A plugin
whose manifest no longer validates, whose entry file is gone, or whose `host_api` this host does
not serve is `broken`, with the name as `title`, an empty `version`, `entry` and `sends`, `icon`
`"plugin"`, `host_api` 1 and no `permissions` or `connect`.

`installed`: the same plugins, sorted by name, each as `JsPlugin`:

| Field | Meaning |
|---|---|
| `manifest` | the `JsPluginManifest.to_dict()` read from the installed files; a `broken` plugin has the placeholder of `items` (its fields with `schema`) |
| `source` | `{kind: "git", url, folder}` or `{kind: "path", path}`; the commit is not part of it |
| `commit` | the version folder, the 40-character commit that was installed; null for a `--path` |
| `installed_at` | UTC time of the install, `YYYY-MM-DDTHH:MM:SSZ`; `1970-01-01T00:00:00Z` when the record has none |
| `checks` | the `checks` below, as counted when it was installed |
| `status` | `ok` or `broken` |
| `error` | as in `items` |

`checks` (`JsPluginChecks`), the result of the install checks of section 8.2:
`{files, bytes, limit_bytes, types_allowed, symlinks, submodules}`. `files` is the number of
files in the folder, `bytes` their total size, `limit_bytes` the size limit (5 MB, 5242880),
`types_allowed` is false when a file has an extension outside the allowed list, `symlinks` and
`submodules` count those entries of the folder. A git commit that holds a submodule anywhere, a
`.gitmodules` file or a file under Git LFS is refused as a whole before the folder is read, so a
git dry run never has `submodules` above 0: it fails instead and keeps no review.

`reviews`: the dry runs kept for a decision, newest `staged_at` first (then by name), each as
`JsPluginReview`:

| Field | Meaning |
|---|---|
| `manifest` | the `JsPluginManifest.to_dict()` of the plugin that was cloned |
| `source` | as in `installed` |
| `commit` | the exact commit that was cloned (a moving ref is resolved first); `""` for a `--path`, which has none |
| `staged_at` | UTC time of the dry run |
| `checks` | the `checks` above, counted on the cloned folder |
| `problems` | what stopped the install, one string per failed check, `"<check>: <message>"` with `<check>` one of `submodules`, `symlinks`, `files` (a name or a special file that is not allowed), `types`, `size` (more than 500 files or more than 5 MB) or `entry` (the entry file is not in the folder); empty when the plugin can be installed |
| `installed_version` | the version of the plugin of this name that is installed now, or null |

### 9.4 `vth plugins js-install` and `js-remove` (`vt.plugins.js.change.v1`)

`{action, name, before, after, status, error, manifest}` with `action` `js-install` or
`js-remove`; `before` and `after` are `{version, commit}` or null; `status` is `changed`,
`unchanged` (the same url and commit is installed) or `dry_run`; `manifest` is the
`JsPluginManifest.to_dict()`. A JS change needs no restart. Exit codes as Spec 37 section 9.

`js-install ... --dry-run` has the guard and the git settings of `js-install`. It clones and
checks, installs nothing and takes no lock. It prints the notice and the manifest (with a
`checks:` line), keeps the review of `reviews` as one file, `plugins-js/.reviews/<name>.json`
under the vth home, and replaces the file of the same name at the next dry run. It holds no
cloned file. A successful real `js-install` of the name deletes the file. When every check
passes it exits 0 with `status` `dry_run` and `after` as `{version, commit}` of what an install
would give. When a check fails it keeps the review with the `problems`, exits 1 and the error
reads `the dry run failed: <problems joined by "; ">`, so it names each failed check. A manifest
that is missing, not valid, or names another plugin, a refused commit (a submodule, `.gitmodules`
or Git LFS) and a git failure exit 1 and keep no review, because a review holds a manifest. The
file is read back with the same rules as the manifest of an installed plugin; a file that is not
a valid review is left out of `reviews`.

## 10. Trust and outbound data

* **A Python package is arbitrary code** that runs with the person's rights and, for a connector,
  receives that account's credentials. Before pip runs, the host prints the source URL, the exact
  commit, the folder and the manifest (`kind`, `hosts`, `sends`, `credentials`). Install pins that
  commit; nothing updates by itself. The host check on `hosts` stops honest mistakes, not malice.
  **Install only from a repository you trust**: `vth plugins install` prints this sentence, and the
  docs start with it. There is no signing yet.
* **A JS plugin is not trusted code**: the sandbox of section 8.3 is the boundary, and the
  manifest's `connect` and `sends` are what the person reviews. Python and JS installs stay
  terminal-only.
* **This spec adds no outbound path.** It changes types, a manifest parser and text. The folder
  install uses the git and pip settings and the one outbound sentence of
  [Spec 37](37_PLUGIN_PACKAGES.md) section 12; `js-install` uses the git settings of section 7.3
  of that spec and runs no pip. The first JS plugin that connects anywhere, and the first
  source or connector that moves into a community repository, each carry their own review of the
  data they send.

## 11. CCR record

Each row is a change of a contract, decided with [D-136](24_DECISIONS_AND_OPEN_QUESTIONS.md). Where
a spec is not edited by this change, the row is the whole record and the spec carries a one-line
pointer when its owner next edits it.

| CCR | Change | Where |
|---|---|---|
| CCR-27-1 | Source ids come from a second place: the entry-point group `vector_trading.sources` ([section 4](#4-entry-points-and-discovery)). `Source` gains `contract_revision` and `load(request, cancel)`; the realtime write is `append_bars`. Sources outside the official four leave core for community packages once install by folder works. | [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) sections 1 (D-59), 3, 4.1 |
| CCR-33-8 | No change to the contract. `Connector` revision 2 is an extension contract (section 2.4); a broker package declares `[tool.vth] kind = "connector"` and passes `check_connector`. | [Spec 33](33_LIVE_CONNECTORS.md) section 7 |
| CCR-35-3 | No change to the contract. `ExecutionAlgo` revision 1 is an extension contract (section 2.3); an execution package declares `[tool.vth] kind = "execution"` and passes `check_algo`. | [Spec 35](35_EXECUTION_MODEL.md) section 12 |
| CCR-36-1 | Community packages are named `vth_data_<name>`, `vth_exec_<name>` and `vth_broker_<name>` (distribution `vth-data-<name>` and so on); the group `vector_trading.sources` joins `vector_trading.connectors` and `vector_trading.execution` as a name that stays. | [Spec 36](36_PRODUCT_NAMES.md) section 4 |
| CCR-37-1 | Section 2: the catalog is no longer exactly two rows. The two rows stay valid; any other name is accepted only with `--folder` and a valid `[tool.vth]` manifest. "Unknown name" is refused when neither holds. | [Spec 37](37_PLUGIN_PACKAGES.md) sections 2 and 10 |
| CCR-37-2 | Section 4: `--folder` (URL source only) and `--dry-run`; the pip requirement is `"<name> @ git+<url>@<commit>^0#subdirectory=<folder>"`. | Spec 37 section 4 |
| CCR-37-3 | Section 6 step 3: inspect reads `pyproject.toml` and the file list under `<folder>`; the build rule applies to `<folder>/pyproject.toml`; the whole-commit checks stay. The manifest is read here and printed before pip runs. | Spec 37 sections 6, 7.4 |
| CCR-37-4 | Section 6 step 5: the stage holds exactly the one package the manifest names and its dist-info, never `vector_trading/`. | Spec 37 section 6 |
| CCR-37-5 | Sections 6 step 6 and 8: the check child imports the entry points of the group the `kind` names and runs the conformance function offline; `provides` for `source` lists source ids. | Spec 37 sections 6, 8 |
| CCR-37-6 | Sections 3 and 9: `list` returns every installed distribution that registers one of the three groups plus the two catalog names; `kind` gains `source`, `group` gains `vector_trading.sources`, a git `source` gains `folder`; the change result gains `manifest` and the status `dry_run` (sections 9.1 and 9.2 here). | Spec 37 sections 3, 9 |
| CCR-37-7 | Sections 5, 7 and 12 do not change: terminal only, the same environment rule, the same git settings, the same locking. | Spec 37 |
| CCR-37-8 | Section 1 and a new section 15: `vth plugins js-install`, `js-remove` and `js-list` ([section 8.2](#82-install-terminal-only) here). | Spec 37 |

## 12. Tests

`tests/python/test_extensions_contracts.py`:

* The types are the sources' own; the fields of `DownloadRequest`, `Chunk`, `Bar` and `StreamBar`;
  the three groups equal the ones core reads; the revision ranges equal the constants.
* `Source.load`: the dataset format, the later of two bars wins, forming and placeholder bars are
  dropped, scale and default scale, the cancel token, a naive `end`, an override.
* `append_bars`: upsert with the new bar winning, an identical update is 0, nothing before the first
  bar, nothing after `now`, the dataset lock, a missing dataset.
* `parse_package_manifest`: the good manifest and one case per rule of section 5.1.
* `parse_js_manifest` and the JSON Schema agree on a table of valid and invalid manifests; every
  host API message of section 8.4 is valid or invalid as stated; no method places an order.
* `check_source` on the built-in `binance` source (static, and with a mock transport), on every
  built-in source, and on broken sources; `check_algo` on an iceberg algorithm and broken ones;
  `check_connector` on the fake connectors and broken ones; no check opens a socket.
* This spec and the constants of section 9 agree.

## 13. Checklist

- [ ] `import vector_trading.extensions.contracts` and `testing` work with no network.
- [ ] `ExecutionAlgo` and `Connector` are unchanged; no file of `connectors/` or `execution/` changed.
- [ ] `append_bars` upserts, drops open and early bars, and writes under the dataset lock.
- [ ] `check_source`, `check_algo` and `check_connector` accept the built-ins and refuse a broken class with every problem listed.
- [ ] The JSON Schema and the Python parser agree on the JS manifest.
- [ ] The JS host API has no method that orders, reads an account or reaches the gateway.
- [ ] The fields of `vth plugins list`, `install`, `js-list` and `js-install` are the ones of section 9.

## 14. Tasks

| Id | What | After | State |
|---|---|---|---|
| COM-01 | This spec, `vector_trading/extensions/`, `Source.load`, `append_bars`, the CCR record | nothing | built |
| COM-02 | `discover_sources()`, the contract checks of the built-in sources, `append_bars` in the live feed, a new unofficial source | COM-01 | built |
| COM-03 | A community repository with the existing connector and execution packages moved | COM-01 | built |
| COM-04 | The Spec 37 changes: `--folder`, the open catalog, the manifest notice, `--dry-run`, the check child, `list`, and `js-install`, `js-remove`, `js-list` | COM-01 | built |
| COM-05 | The JS host: `/plugins-static/`, the iframe tab, the host API, the sidebar, the page tab | COM-01 | built |
| COM-06 | The JS plugins repository and its first plugin | COM-05 | not built |
| COM-08 | `docs/extending/` and the templates | COM-02, COM-04, COM-05 | not built |
| COM-09 | The sources outside the official four leave core | COM-02, COM-04 | built |
