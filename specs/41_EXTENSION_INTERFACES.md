# Spec 41: Extension Interfaces (data sources, execution algorithms, brokers, chat harnesses, JS plugins)

| | |
|---|---|
| **Status** | Ready. Contract (CCR, decision [D-136](24_DECISIONS_AND_OPEN_QUESTIONS.md)). A change needs a CCR ([Spec 21](21_TEAM_WORKFLOW.md) section 6). The types, manifests, conformance suite, discovery of `vector_trading.sources`, the folder install and the JS host are built; the five sources outside the official four are installable packages (COM-09, section 14). Amended by CCR-41-1 to CCR-41-5 (section 11, PLG-01): host API 2, the version store, one catalog for JS plugins and Python packages, `PluginSource`, and the one-click change API (section 16); the parts that change code other than the parsers are built by PLG-02, PLG-03, PLG-13, PLG-14 and PLG-15 (section 14). CCR-41-7 (PLG-27, [D-139](24_DECISIONS_AND_OPEN_QUESTIONS.md)): one community repository and one catalog with six kinds (adds `profile` and `dataset`), a `tier` derived from the owner, the entry template (section 17). CCR-41-8 (PLG-33, PLG-35, [D-139](24_DECISIONS_AND_OPEN_QUESTIONS.md)): the official owner `equitysi` in the JS plugin id, the data-frame rules and `to_frame` (sections 2.1 and 2.2), `adjusted`, `native` and `languages` in `[tool.vth]` (section 5), the community checker as the conformance suite (section 6) and its rules (section 17.5). CCR-41-9 (PLG-39): `wss://` origins in a JS plugin line's `hosts`, the rule `CON-PLUGIN` and the public stage check `plugin_stage.check_stage` (section 17.6). CCR-41-10 (PLG-36): the prebuilt-wheel install of a native package (sections 5.1, 10, 15.2 and 15.5, with CCR-37-16) and the native rules `NAT-LOCK`, `NAT-DEPS`, `NAT-BUILD`, `HC-BUILDNET` and `HC-NATIVE-NET` (section 17.7). CCR-41-11 (PLG-42): the UI-session credential, a page paired by a code the server shows on its own terminal, which lets a Python package, a profile and a dataset change by click (sections 16.3, 16.5 and 16.6). CCR-41-12 (PLG-50): the manifest field `runtime` (`iframe` or `worker`), host API 4 and the view contract `vth.view.v1` of a worker plugin (section 8.8), the runtime gate of `system.read` and `usage.read` (sections 8.6 and 8.7), the closed vocabulary of `market.history` and `market.subscribe` (section 8.4) and the catalog `runtime` (section 15.2). CCR-41-13 (UX-09d): the change job's `percent`, `log` and `cancel`, the route `POST .../jobs/{job_id}/cancel`, `kind=connector` on the catalog listing and `vth plugins catalog` (section 16). CCR-41-14 (UX11-07): the catalog entry's `adds`, `icon` and `restart_pending`, the venue row's `plugin` and `restart_pending`, and the review's `distribution`, `imports_as` and `contract_revision` (section 16.1). CCR-41-16 (FINAL-02): **one list of five plugin kinds** (`profile`, `connector`, `dataset`, `execution`, `page`, section 1.1), the catalog index v2 with every entry at `<kind>/<owner>/<name>/<version>/` and its listing in README front matter (section 15.6), `profile.yaml` v2 (section 17.3), and Python only: the prebuilt-wheel install and the native rules of CCR-41-10 are withdrawn and the rule `PY-ONLY` refuses compiled code (section 17.7). CCR-41-17 (FINAL-06): `modes` and `poll_seconds` of a data source and the rule `CON-POLL` (sections 2.2, 5.1 and 17.5). CCR-41-18 (FINAL-5101): **a version is a release, one commit**, for all five kinds: the catalog version 3 with the code in `src/` (section 15.7), and installs, updates and the recheck of a reviewed change at that commit (sections 8.2 and 16.3). CCR-41-32 (FINAL-6702): when a version was released (sections 15.4, 15.5 and 16.1). CCR-41-33 (FINAL-6705): the file of a profile and the recipe of a dataset in their review (sections 16.1 and 16.2). CCR-41-34 (FINAL-6706): the counts of a dataset's download in its job (section 16.1). CCR-41-35 (FINAL-6707): what a removal stops, by name, in its review (section 16.1). CCR-41-37 (FINAL-7602, FINAL-7603): **the sixth plugin kind, `harness`**, a chat harness (sections 1.1, 2.5, 5.4 and 6), and the catalog version 4, in which a kind that a vth does not know no longer refuses the catalog (section 15.7). CCR-41-39 (FINAL-7610): **the seventh plugin kind, `execution-profile`** (sections 1.1, 8.2.1, 15.6, 15.7, 17.1 and 17.3, [Spec 44](44_EXECUTION_PROFILES.md)). CCR-41-42 (FINAL-7607): what the core still serves itself, with no chat harness (section 1.2). |
| **Milestone** | M6 |
| **Code** | `vector_trading/extensions/` (`contracts.py`, `manifest.py`, `catalog.py`, `entry.py`, `ids.py`, `testing.py`, `view.py`, `vth-plugin.schema.json`, `vth-view.schema.json`), `vector_trading/services/sources/base.py` (`Source.load`, `bars_frame`, `SOURCE_CONTRACT_REVISION`) |
| **Amends** | [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) sections 1 and 3, [Spec 36](36_PRODUCT_NAMES.md) section 4, [Spec 37](37_PLUGIN_PACKAGES.md) sections 2, 3, 4, 5, 6, 8, 9, 12, 13 and 15; notes on [Spec 33](33_LIVE_CONNECTORS.md) and [Spec 35](35_EXECUTION_MODEL.md) (section 11) |
| **Related** | [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 1.3 (time), [Spec 16](16_WEB_UI.md) (the dense style, the sidebar), [Spec 34](34_SANDBOX_LIVE_SPLIT.md) (the live halves) |

vth stays a small core. A person extends it in Python (a data source, an execution algorithm, a
broker, a chat harness) against interfaces this spec fixes, and in JS (a sandboxed tab in the web UI and the desktop app on a PC). This spec
writes down the Python contracts, the two manifests, the conformance suite and the JSON
that `vth plugins` returns, so that the cards that build discovery, install and the JS host start
from one text.

---

## 1. Scope

* **In scope.** The data contract (historical load, realtime append); the execution and broker
  contracts as they are; the `[tool.vth]` manifest of a Python package; the conformance suite;
  the `vth-plugin.json` manifest, the sandbox, host API 1 and host API 2 of a JS plugin; the
  version store of a JS plugin (section 8.2); the one catalog of JS plugins and Python packages
  and the plugin source seam (section 15); the one-click change API (section 16); the fields of
  `vth plugins list`, `install`, `js-list`, `js-install` and the commands of section 9.
* **Not changed.** `ExecutionAlgo` (revision 1, [Spec 35](35_EXECUTION_MODEL.md) section 12) and
  `Connector` (revision 2, [Spec 33](33_LIVE_CONNECTORS.md)). No file of `connectors/` or
  `execution/` changes for this spec.
* **Out of scope.** A package store, signing, installing a JS plugin from the web page, a plugin
  that places an order or reads an account (section 8.4), and splitting a broker package into one
  folder per venue.
* **No second interface.** A data source is the `Source` of
  [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 3. A second `DataSource` protocol beside
  it would fork that spec and break every built-in source for no gain.

### 1.1 The seven plugin kinds (CCR-41-16, CCR-41-37, CCR-41-39)

The core knows exactly seven plugin kinds, `contracts.PLUGIN_KINDS`. Every other kind name the core
used before is a **former name** of one of them (`contracts.FORMER_KINDS`, read by
`contracts.plugin_kind`), so an installed package, a record, a journal or a command written with
the former name keeps working.

| Kind | What it is | Form | Former names | Entry-point group |
|---|---|---|---|---|
| `profile` | a market profile of [Spec 07](07_MARKET_PROFILES.md) | `profile.yaml` (section 17.3) | none | none |
| `connector` | a broker connection | a Python package | `broker` (the folder), `connectors` (a list item) | `vector_trading.connectors` |
| `dataset` | a data source package, or a dataset recipe | a Python package, or `dataset.json` (section 17.3) | `source`, `data` (the folder) | `vector_trading.sources` |
| `execution` | an execution algorithm | a Python package | none | `vector_trading.execution` |
| `page` | a tab of the web UI and the desktop app | HTML and JS (section 8), with a Python package only when it needs a server | `js`, `plugin` (the checker's type) | none |
| `harness` (CCR-41-37) | a chat harness: how the program of a coding agent is called and what its output means ([Spec 29](29_CHAT_HARNESSES.md) section 10) | a Python package | none | `vector_trading.harnesses` |
| `execution-profile` (CCR-41-39) | an execution profile: how an order is worked ([Spec 44](44_EXECUTION_PROFILES.md)) | `execution-profile.yaml` (section 17.3) | none | none |

`bot-template` is a **reserved name** (`contracts.RESERVED_KINDS`): it is no kind, and nothing of that name
is installed, listed or checked until its own card builds it. A text for a person says "market profile" for the
kind `profile` and "execution profile" for the kind `execution-profile`, never "profile" alone where it could
mean either.

* **Names that stay.** The entry-point groups, connector ids, source ids, algorithm names, package
  names and import paths do not change; `[tool.vth] kind = "source"` still reads, as `dataset`.
* **Python only.** `connector`, `dataset`, `execution` and `harness` packages are Python
  (`contracts.PACKAGE_PLUGIN_KINDS`); a `page` is HTML and JS. No kind ships compiled code: the
  checker's `PY-ONLY` refuses it (section 17.7) and the installer builds every package from its
  source with setuptools alone.
* **The catalog kind of version 1.** A version 1 catalog line names `js`, `source`, `execution`,
  `connector`, `profile` or `dataset` (`contracts.CATALOG_KINDS`); `CatalogEntry.kind` keeps that
  name, which the change API and the Plugins page read, and `CatalogEntry.plugin_kind` gives the
  kind of section 1.1 (`contracts.V1_KIND_OF`). `harness` and `execution-profile` have one name in both.
* **The checker's form.** `vector_trading.extensions.check --type` takes a kind or a former
  name; the checker judges an entry by its form (`rules.FORMS`: `execution`, `data`, `broker`,
  `plugin`, `profile`, `dataset`, `harness`, `execution-profile`), `dataset` meaning a package when the entry holds a
  `pyproject.toml` and a recipe otherwise.

### 1.2 What the core still serves itself (CCR-41-42)

With the chat harnesses gone (FINAL-7607), this is everything of a kind that the core serves without a
plugin. `tests/python/test_core_builtins.py` holds the table: a name that is added to the core, or
missing from it, fails there.

| Kind | Names in the core | Why they stay |
|---|---|---|
| `profile` | `binance_spot` | the template of every other market profile ([Spec 07](07_MARKET_PROFILES.md)) |
| `connector` | `fake`, `fake-otp`, `fake-shared` | the made-up brokers of the tests and of the demo account; they open no connection |
| `dataset` | `synthetic` | made-up bars, so that a new home has data without the network |
| `execution` | `market`, `limit` | one order as it is, which every other algorithm is measured against |
| `page` | none | |
| `harness` | none | a program that somebody installs; no name is special in the code ([Spec 29](29_CHAT_HARNESSES.md) section 10) |
| `execution-profile` | none | |

Beside them the core holds *data* about plugins: the list `plugin_starter.json` ([Spec 37](37_PLUGIN_PACKAGES.md)
section 16), the harness in the bot templates, and the texts of old built-in bots that are compared with the
files of an old home. `tests/python/test_no_harness_in_core.py` names each such place by file and key, and
refuses the name of a harness anywhere else in `vector_trading/`.

## 2. The contracts

`vector_trading/extensions/contracts.py` names every type below. It defines none of them: the data
types live in `services/sources/base.py`, the execution types in `services/execution/models.py`,
the broker types in `connectors/` and the harness types in `services/chat/harness_contract.py`. A package imports them from `contracts`, so it never
depends on where core keeps them. The one exception is a harness package (section 2.5).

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

> Changed by CCR-41-8 (PLG-33). **The data contract is a polars `DataFrame`, always**, of
> `contracts.DATASET_SCHEMA`; pandas is not a dependency, and a community source that imports it
> fails (`HC-PANDAS`, section 17.5). `testing.check_frame(frame)` is the one check of a frame and
> lists every way it breaks the format: a polars `DataFrame` with exactly the columns and types of
> `DATASET_SCHEMA`; 1 to 2,000,000 rows (`testing.FRAME_MAX_ROWS`); **no null in any column, no
> NaN and no infinity**; `symbol` not empty, trimmed and without a space; `datetime` (the bar end,
> UTC) **strictly increasing within each symbol**; sorted by `(symbol, datetime)` and unique on it;
> positive prices; `low <= open, close <= high`; `volume >= 0`. The interval and the market are
> the dataset's identity, not columns. **Adjusted prices are not a column:** a source's manifest
> declares `adjusted = true` (prices adjusted for splits and dividends) or `false` (section 5.1),
> and the checker requires the declaration of every community source (`MAN-ADJUSTED`).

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
  3. an update ending **before the first bar of its symbol** is dropped, so a stream cannot extend a
     symbol backwards; an update ending at the first bar is kept. A symbol that the dataset does not
     have yet starts no earlier than the first bar of the dataset;
  4. the rest is an **upsert on `(symbol, datetime)`: the new bar wins**; two updates of one bar in
     one call give the later one; a row identical to the stored one is not a write (the count is 0);
  5. it writes under the dataset's lock, so there is one writer at a time
     ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 11.5), replaces the Parquet file by a
     rename, and rewrites the sidecar. The Rust panel validator is the authority on the result.
  A dataset id that does not exist is a `DataError`; an id that is not a dataset id is a `ConfigError`.
* A source with `streams = False` is polled with `fetch`, four times per bar unless it declares
  its own pace ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) sections 3 and 4.1).

> Changed by CCR-41-17 (FINAL-06). `Source.modes` is `("offline", "realtime")` by default; a source
> that only loads history sets `("offline",)`, and no feed starts on its datasets.
> `Source.poll_seconds(interval) -> float | None` is the wait between two polls, kept between 15 s
> and 5 min; `None` is four polls per bar. Both have defaults, so a released package keeps working
> and `contract_revision` stays 1. A package that declares `modes` in its manifest (section 5.1)
> and is polled must give the pace of every interval of its markets (`CON-POLL`, section 17.5).

> Changed by CCR-41-8 (PLG-33). `testing.to_frame(updates: Iterable[StreamBar]) -> pl.DataFrame`
> turns realtime updates into the **same frame** as `load`: one row per `(symbol, bar end)` with
> the later update of a bar winning, sorted; a bar with a non-positive price, a NaN or an infinity
> is dropped, as `append_bars` drops it. `check_frame` accepts what it returns. The community
> checker replays a fixture stream through `append_bars` into a temporary dataset (`CON-STREAM`,
> section 17.5, `extensions/check_stream.py`).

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

An algorithm that prices from the touch adds `needs_touch = True` (optional, absent means `False`; Spec 35
section 4). Without it a plan with a touch price is refused. It is no member of the protocol, and the
revision stays 1. An algorithm imports the models and the slicing helpers from
`vector_trading.services.execution` and nothing private of the core (CCR-35-4).

Revision 2 adds the pure method `next_step(view)` for a run by an execution profile ([Spec 44](44_EXECUTION_PROFILES.md)
section 11, CCR-35-8). The other methods stay, and a package of revision 1 loads and runs as before.

### 2.4 Broker call

`Connector` as it is ([Spec 33](33_LIVE_CONNECTORS.md)), every method `async`:
`connect()`, `close()`, `auth(inputs) -> AuthStep | None`, `instruments()`, `constraints(symbol)`,
`account()`, `submit(order) -> OrderAck`, `cancel(client_order_id)`, `open_orders()`,
`fills_since(cursor) -> FillsPage`, `quote(symbol, *, at=None) -> Quote | None`, `doctor()`.
`hosts` must be declared for every environment the class serves, and the constructor enforces them
(Spec 33 C9).

### 2.5 Chat harness (CCR-41-37)

`ChatHarness` of [Spec 29](29_CHAT_HARNESSES.md) section 10: one class that declares a program and
translates a turn into words and a line of output into events. It starts nothing, reads nothing and
never sees a key; the core finds the program, runs it and ends it. A harness package imports its types from
`vector_trading.services.chat.harness_contract`, the one module of the core its source may name. The
contract is not in `contracts.py`: a connector or a source package is checked without the chat.
Of the program's own files it gets declared fields only, never a file, its text or its path (CCR-41-38).

## 3. Contract revisions

Every extension declares `contract_revision`; core refuses a package outside the range it supports:

| Kind | Declared in | Supported |
|---|---|---|
| `source` | `Source.contract_revision` (default 1) and `[tool.vth]` | 1 (`SOURCE_CONTRACT_REVISION`) |
| `execution` | `ExecutionAlgo.contract_revision` and `[tool.vth]` | `EXEC_CONTRACT_REVISION` to `EXEC_MAX_CONTRACT_REVISION` (1 to 2) |
| `connector` | `Connector.contract_revision` (default 1) and `[tool.vth]` | `MIN_CONTRACT_REVISION` to `CONTRACT_REVISION` (1 to 2) |
| `harness` | `ChatHarness.contract_revision` (default 1) and `[tool.vth]` | exactly `harness_contract.CONTRACT_REVISION` (1) |

`contracts.supported_revisions(kind)` returns the pair. A newer revision is "built for a newer
core: upgrade the package"; an older one is "too old". A change to a contract raises its revision
and is a CCR. A new optional field, whose default keeps the meaning of a class without it, is a CCR and raises
nothing (CCR-41-38): the packages of before go on to load and run as they did.

## 4. Entry points and discovery

| Kind | Entry-point group | The value |
|---|---|---|
| `dataset` (former `source`, CCR-41-16) | `vector_trading.sources` (new) | a `Source` subclass, or a tuple or list of them, or a zero-argument callable returning those |
| `execution` | `vector_trading.execution` | as Spec 35 section 12 |
| `connector` | `vector_trading.connectors` | as Spec 33 section 7 |
| `harness` (CCR-41-37) | `vector_trading.harnesses` | the **name** of the entry point is the harness name, the value a `ChatHarness` subclass; a package has one |

* `discover_sources()` (built by COM-02, in `services/sources/__init__.py`) reads the group once per
  process. A broken package is reported with its name and never crashes the list; a source whose id
  is already served (a built-in or another package) is refused, naming both. The official plugin of a
  source core still has takes its id over ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section
  3.1, CCR-41-26).
* Which package serves a harness name is decided from the entry-point names, before any import: a turn
  imports the plugin of its own harness and no other ([Spec 29](29_CHAT_HARNESSES.md) section 10.5).
* Core imports a source package only to read the group; the check child of
  [Spec 37](37_PLUGIN_PACKAGES.md) section 8 does it in a new process for an install.

## 5. The Python manifest

A package's own `pyproject.toml` carries:

```toml
[tool.vth]
kind = "dataset"                     # "dataset" | "execution" | "connector" | "harness" ("source" reads as dataset)
contract_revision = 1
hosts = ["api.example.com"]          # the hosts it contacts
sends = "The symbol list, to api.example.com."
credentials = ["API_KEY"]            # the fields it asks for
adjusted = false                     # dataset only: are the prices adjusted? (CCR-41-8)
modes = ["offline", "realtime"]      # dataset only: history, and new bars pushed or polled (CCR-41-17)
origins = ["https://www.example.com"] # dataset only: sent as an Origin header, never contacted (CCR-41-26)
```

### 5.1 Fields and rules

| Field | Type | Rule |
|---|---|---|
| `kind` | string | `dataset`, `execution`, `connector` (CCR-41-16) or `harness` (CCR-41-37); `source`, the former name, reads as `dataset` |
| `contract_revision` | integer | in the range of section 3 for `kind` |
| `hosts` | list of strings | lower-case host names, optional `:port`, no scheme, path or wildcard, no repeat, at most 32. `source` and `connector`: at least one. `execution` and `harness`: empty |
| `sends` | string | one line, at most 300 characters: what data leaves and where. Required for `source`, `connector` and `harness` (what the program sends, and to whom); `execution` defaults to `Nothing.` |
| `credentials` | list of strings | upper-case field names (`[A-Z][A-Z0-9_]*`), no repeat. `execution` and `harness`: none: a person signs in to the program itself |
| `adjusted` (CCR-41-8) | boolean | optional; `true` when the prices are adjusted for splits and dividends, `false` when they are as traded. Only a `source` may declare it. The parser accepts a source without it, so installed packages keep working; the checker of section 6 requires it of every community source (`MAN-ADJUSTED`) |
| `modes` (CCR-41-17) | list of strings | optional, a `dataset` only: `offline` (required in the list: every dataset package loads history) and `realtime` when its source is pushed or polled. The same modes as the source class. `to_dict()` writes it only when declared |
| `origins` (CCR-41-26) | list of strings | optional, a `dataset` only: the addresses the source sends as an `Origin` header and never contacts, `https://` with a host name and an optional port, no path, no repeat, at most 32. The install shows them as such, and `HC-URL` accepts them. `to_dict()` writes it only when declared |
| `harness` (CCR-41-37) | table | required for a `harness`, refused for every other kind: section 5.4 |
| `native`, `languages` | refused | CCR-41-16: a package is Python only. Either key is refused with "compiled code is not installed; a package is Python only", and the checker adds `PY-ONLY` |

Any other key in `[tool.vth]` is refused, naming it. `manifest.parse_package_manifest(text)`
reads a `pyproject.toml` text and returns a `PackageManifest` (`to_dict()` gives the JSON of
`vth plugins install`); every refusal is a `ConfigError` that names the field. `to_dict()` writes
`adjusted` only when it is declared, so the JSON of a package that does not declare it is
unchanged, and gives `kind` as one of section 1.1 (`dataset` for a former `source`).

> Added by CCR-41-26 (FINAL-5511). `pip` keeps no `[tool.vth]` table of an installed package, so a
> dataset package with `credentials = []` ships its `pyproject.toml` with its metadata: the setuptools
> line `license-files = ["LICENSE", "pyproject.toml"]` in `[project]` (or, the former place, in
> `[tool.setuptools]`). Without it the installed source counts as one that may need a login, and its
> downloads stay on the main ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 3.1). The checker
> prints a `note:` for such a package; a note is no finding and fails nothing.

> Withdrawn by CCR-41-16 (FINAL-02): there is no native package, no prebuilt wheel and no wheel
> install; the text below is the record of CCR-41-10.
>
> Changed by CCR-41-10 (PLG-36). A native package is **never built on the person's machine**. The
> community checker builds and tests its native code (section 17.7); the community repository's
> workflow builds its wheels from the reviewed commit and lists them in the catalog line
> (`wheels`, section 15.2); `vth plugins install` installs the one wheel for this machine, checked
> against the line, with `pip install --no-deps --no-index` and no build
> ([Spec 37](37_PLUGIN_PACKAGES.md) section 6, CCR-37-16). A version whose line lists wheels but
> none for this machine is refused; a version whose line lists none keeps the git build of
> Spec 37, whose build rule (setuptools only, section 7.4 there) admits no native build.

### 5.2 What `hosts` means

Python cannot be sandboxed: a package is arbitrary code with the person's rights. `hosts` is a
**declaration the person reviews**, not a wall. For `source` and `connector` core's `Http` and the
connector host check refuse a request to a host the class does not name, which stops honest
mistakes; for `execution` the AST lint forbids network imports. Neither stops malice.

A source class names its hosts in the class attribute `hosts` (lower-case host names, no scheme or
port), the same list as the manifest's. `Source.__init__` binds `self.http` to the class: the client
refuses a request to a host the class does not name before it is sent, and follows a redirect only
to a host the class names. A class that names no hosts (`hosts = None`) reaches none, like
`synthetic` (`hosts = ()`). Every built-in source names its hosts. A client `vth` builds with no
source is bound to the hosts of its job, kept as data in the code: the release check reaches
`api.github.com` only, and the market lists and `rank` of a source reach only that source's hosts.
No redirect is followed from https to plain http. Bound clients of one download share one connection, and each spaces its own requests by its class's `min_delay`, so
each leg of a download keeps its source's pace. `Http` lives in
`vector_trading/services/sources/http.py`; `sources.base` and `extensions.contracts` still name it.

### 5.3 The names of a kind

| `kind` (manifest) | `kind` of a `vth plugins list` item | Group | Folder in a version 1 repository | Folder in a version 2 repository, and in a version 3 one for a release with a version folder | Package prefix ([Spec 36](36_PRODUCT_NAMES.md) section 4) |
|---|---|---|---|---|---|
| `dataset` (former `source`) | `dataset` | `vector_trading.sources` | `data/<name>` | `dataset/<owner>/<name>/<version>` | `vth_data_` |
| `execution` | `execution` | `vector_trading.execution` | `execution/<name>` | `execution/<owner>/<name>/<version>` | `vth_exec_` |
| `connector` | `connector` | `vector_trading.connectors` | `broker/<name>` | `connector/<owner>/<name>/<version>` | `vth_broker_` |
| `harness` (CCR-41-37) | `harness` | `vector_trading.harnesses` | none | `harness/<owner>/<name>/<version>` | none |

> Changed by CCR-41-16 (FINAL-02). A list item's `kind` is one of the kinds of section 1.1: `connector`
> (was `connectors`) and `dataset` (was `source`); `profile` and `dataset` items keep theirs. The
> package prefixes, groups and names do not change. `--folder` also takes the version folder of a
> version 2 repository, `contracts.KIND_FOLDER_PATTERN`.
>
> Changed by CCR-41-18 (FINAL-5101). `contracts.KIND_FOLDER_PATTERN` takes
> `<kind>/<owner>/<name>` with or without `/<version>`: a release of a version 3 catalog (section
> 15.7) has its package in the entry's folder itself, with `pyproject.toml` beside `src/`.

The `--folder` rule is `^(data|execution|broker)/[a-z0-9][a-z0-9-]*$`.

> Changed by CCR-41-6 (names), CCR-36-2 and CCR-37-14. A package has an **owner** and a **slug**;
> its id is `<owner>.<slug>`, listed as `<owner>/<slug>`. The rules are in
> `vector_trading/extensions/ids.py` and are not repeated anywhere else: `owner` is the author's
> GitHub login, lower-cased, 1 to 39 characters of `[a-z0-9-]` with no leading, trailing or doubled
> hyphen; `slug` is `[a-z][a-z0-9]*(-[a-z0-9]+)*`, 1 to 40 characters, starting with a letter; the
> reserved owners (`equitysi` for the maintainers only; `vth` itself is reserved and nobody may claim it) are listed in
> [Spec 37](37_PLUGIN_PACKAGES.md) section 2.
>
> | Item | Rule |
> |---|---|
> | Distribution | `[project].name` equals the id (`kimnt93.ppo`; pip reads it as `kimnt93-ppo`). Two ids with one PEP 503 form (`my-user.ppo`, `my.user-ppo`) collide and are refused |
> | Import path | `vth.community_<owner_>.<slug_>`, each `-` turned into `_` (`vth.community_kimnt93.ppo`), an implicit namespace package: the package ships `vth/community_<owner_>/<slug_>/__init__.py` and no `__init__.py` above that folder. Core never ships a top-level `vth` ([Spec 36](36_PRODUCT_NAMES.md) section 4) |
> | Entry point | the group of the kind, value `vth.community_kimnt93.ppo:PpoAlgo` |
> | Folder | `data/<id>`, `execution/<id>`, `broker/<id>`: one real folder with `pyproject.toml`, `src/vth/community_<owner_>/<slug_>/` and `tests/`; `^(data|execution|broker)/[a-z0-9][a-z0-9.-]*$` (`contracts.NAMESPACED_FOLDER_PATTERN`) |
> | Versions | catalog only: the `commit` of a catalog line, never a folder per version; `kimnt93.ppo/<version>` is the display and the `--version` of an install |
> | Legacy | the seven packages of the table above and of [Spec 37](37_PLUGIN_PACKAGES.md) section 2 (`LEGACY` in `ids.py`) keep their names, modules and versions, with owner `equitysi` and the folder name as slug |
>
> Who may publish under an owner is a repository rule, not a signature: the CI of the packages
> repository fails a pull request that touches `<kind>/<owner>.*` unless the author's GitHub login,
> lower-cased, is the owner; `vth` and the reserved names need a maintainer. A person with write
> access could still push as another owner until signing exists (UPD-07, UPD-10).

### 5.4 The table of a chat harness, `[tool.vth.harness]` (CCR-41-37)

A harness starts a program on the person's computer with the person's rights. So its manifest states
which program, which variables it sets for it and which files of it are read, and a person reads this
before the yes:

```toml
[tool.vth]
kind = "harness"
contract_revision = 1
hosts = []
sends = "Your message and the files you name, to the model service that the program is signed in to."
credentials = []

[tool.vth.harness]
programs = ["demo-agent"]
environment = ["DEMO_NO_COLOR"]
settings = { folder = ".demo", file = "settings.json", fields = ["model"] }
models_file = { folder = ".demo", file = "cache/models.json", fields = ["models.*.id"] }
```

| Field | Rule |
|---|---|
| `programs` | required: 1 to 8 different plain file names (`[A-Za-z0-9][A-Za-z0-9._-]{0,63}`), never a path |
| `environment` | optional: at most 16 different variable names. Refused: a name that starts with `VT_`, `LD_`, `DYLD_` or `PYTHON`, and `PATH` and `HOME` |
| `settings` | optional, a table of exactly three keys. `folder`: the program's own folder in the person's home, starting with a dot. `file`: a `.json` or `.toml` file below it, with no `..`. `fields`: 1 to 32 paths of names with dots; a name that says its value is a secret (`token`, `secret`, `password`, `api_key`, `auth`, ...) is refused |
| `models_file` (CCR-41-38) | optional, a table with the keys and rules of `settings`, in the same folder: where the program keeps its own list of models |
| any other key | refused, naming it |

`harness_manifest.parse_harness_table` reads it with the rules of the contract itself, so a manifest
and a class are judged alike. `to_dict()` of the manifest gains `harness` for this kind only. A class
that asks for more than its table states is refused by the checker (`PKG-HAR-R3`, [Spec
43](43_LOGIC_PROOF.md) section 5.8), and a package ships its `pyproject.toml` with its metadata
(`license-files = ["LICENSE", "pyproject.toml"]`), so that the two can be compared after the install too.

The review says it in words, in the terminal and in `--dry-run`: `starts: the program demo-agent on
this PC, with your rights: it can do there what you can do`, `reads: ~/.demo/settings.json, only the
fields model`, a second line of that kind for a `models_file`, or `reads: no settings file of that program`, and `sets for that program:
DEMO_NO_COLOR` when there is one. The JSON of a review has the table.

## 6. The conformance suite

`vector_trading/extensions/testing.py`: one function per kind. A package's own tests call it, and
the install check child runs it. Each runs **offline**: a source gets a transport that refuses
every request unless the caller passes its own mock. Each raises `ExtensionCheckError`
(a `ConfigError`) whose `problems` list every finding, or returns `None`.

| Function | Checks |
|---|---|
| `check_source(cls, *, http=None, request=None)` | `id` (`[a-z0-9]+(-[a-z0-9]+)*`), `name`, `description`, `notes`; `contract_revision`; `markets` (not empty, unique ids; each market: id, kind, currency, an IANA `timezone`, `close` as `HH:MM` or `24:00`, `intervals` in `INTERVAL_SECONDS`); `plan` and `fetch` implemented; `stream` implemented when `streams` is true; `modes` holds `offline`, optionally `realtime`, and holds `realtime` when `streams` is true (CCR-41-17); `load` keeps its signature; the class builds with an `Http`; `plan` returns `Chunk`s with aware UTC `start < end`. With `http`: `load(request)` returns the dataset format of section 2.1 (columns and types, sorted, unique, positive prices, `low <= open, close <= high`, no negative volume, not empty) |
| `check_algo(algo, *, lint=True)` | the checks of Spec 35 section 12 (name, a built-in name passes only for its official package, `version`, `contract_revision`, `options_schema`, `needs_touch` when it is there, the three methods), and with `lint` the `lint_algo` review of the files of its class and methods. It runs no `decide`: the package's own tests do, with `run_algo` |
| `check_connector(cls)` | the registration rules of the registry (id, `fields`, `auth_steps`, `capabilities`, halves, `contract_revision`); every coroutine of section 2.4 is `async`; `hosts` declared in lower case for every environment the class serves; `base_urls` on those hosts. The behaviours of Spec 33 section 9 stay in `ConnectorContract`, which the package's tests subclass |

| `check_harness(cls, answers)` (CCR-41-37) | the class (`contract_problems`), and that it gives the saved answers of `answers`, a `vt.harness.answers.v1` document or its path ([Spec 29](29_CHAT_HARNESSES.md) section 10.7): the same words, variables and conversations for every turn, the same events for every recorded output, and the same models and efforts for every saved list (CCR-41-38). It starts no program |

A source folder cannot merge into a community repository without passing `check_source`, an
execution folder without `check_algo`, a broker folder without `check_connector` and
`ConnectorContract`, a harness folder without `check_harness`.

> Changed by CCR-41-8 (PLG-33). `check_source` checks the frame of `load` with
> `testing.check_frame` (section 2.1). **The community checker is the conformance suite of an
> entry**, one runner in core for all entry types, so the rules exist once and run the same in
> the community repository's CI, on a developer's machine and for an agent:
>
> ```text
> python -m vector_trading.extensions.check --type <type> --entry <dir> [--static] [--base <git ref>] [--only <step>]
> ```
>
> `<type>` is `execution`, `data`, `broker`, `plugin`, `profile`, `dataset` or `harness`; since
> CCR-41-16 it is also a kind (`connector`, `page`) or a former name (`source`, `js`), read as
> the form of section 1.1. The steps run in
> this order: **entry** (the template of section 17 and the owner), **manifest** (section 5.1 or
> the manifest of the copy kind), **syntax**, **contract** (the function of the table above, or the
> core validator of a profile or a dataset, offline: a source gets the entry's own fixture
> transport or one that refuses every request), **hard-code** and **secret** (section 17.5).
> `--static` skips the contract step and **never imports or runs the entry's code**: the mode for
> an untrusted contribution. `--base` also scans every line added in `<base>..HEAD` for secrets.
> It prints one line per finding, `RULE-ID path:line message`, then `<n> failed, <m> warnings.`; a
> secret is printed only as its first 4 characters and its length. Exit codes: 0 pass (warnings
> allowed), 1 a rule failed, 2 usage. The contract step runs the entry's code with the person's
> rights, as `testing.check_*` does: run untrusted entries with `--static`, or in a sandbox.

## 7. Where packages live

A community repository is a Git repository the person names with a URL; core names none
([Spec 37](37_PLUGIN_PACKAGES.md) section 2). The two **default repositories**, one of JS plugins
and one of Python packages, are the exception of CCR-37-9: they are a line of shipped data
(section 15.4), not code, and install from them is by name and version.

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

> Changed by CCR-41-7. There is **one community repository** and one catalog. Its top-level folders
> are the kinds: `plugins/<owner>/<name>/<version>/` (a JS plugin), `profiles/<owner>/<name>/
> <version>/` (a market profile), `datasets/<owner>/<name>/<version>/` (a dataset recipe), and the
> packages `data/`, `execution/`, `broker/` (`<owner>.<slug>`, a version is a commit). Every entry
> folder also holds the files of the entry template (section 17). A JS plugin is no longer in a
> repository of its own.

## 8. JS plugins

A JS plugin is a folder of static files shown in one tab of the app, in a sandbox with one door:
`postMessage` to the host. It is read-only.

### 8.1 The manifest `vth-plugin.json`

```json
{"schema": "vth.plugin.v1", "name": "example-chart", "title": "Example chart", "version": "1.0.0",
 "entry": "index.html", "icon": "chart", "host_api": 1, "permissions": ["market.read"],
 "connect": ["wss://stream.example.com"], "sends": "The symbols you chart, to the quote stream."}
```

A plugin that reads data of this machine declares host API 2, holds `system.read` or `usage.read`
and connects nowhere:

```json
{"schema": "vth.plugin.v1", "name": "system-monitor", "title": "System monitor", "version": "1.0.0",
 "entry": "index.html", "icon": "chart", "host_api": 2, "permissions": ["system.read"],
 "connect": [], "sends": "Nothing leaves the machine."}
```

A worker plugin (CCR-41-12, section 8.8) declares `runtime` `worker`, host API 4 and a `.js` entry:

```json
{"schema": "vth.plugin.v1", "name": "system-monitor", "title": "System monitor", "version": "2.0.0",
 "entry": "main.js", "runtime": "worker", "icon": "chart", "host_api": 4,
 "permissions": ["system.read"], "connect": [], "sends": "Nothing leaves the machine."}
```

| Field | Rule |
|---|---|
| `schema` | exactly `vth.plugin.v1` |
| `name` | `^[a-z0-9][a-z0-9-]*$`, at most 48; also the folder name and the id in the URL (CCR-41-6: the last segment of the **plugin id** `<owner>/<name>`; the manifest has **no `owner` field**, the owner comes from the path and the catalog, so a released folder is never edited) |
| `title` | one line, 1 to 80 characters |
| `version` | `major.minor.patch`, with an optional `-` or `+` suffix |
| `entry` | a relative path to one file in the folder: an `.html` file for runtime `iframe`, a `.js` file for runtime `worker`; no leading `/`, no `.` or `..` segment, only `[A-Za-z0-9._-]` and `/`. A worker's entry is the plugin's whole code, a single file of at most 1 MB (`manifest.WORKER_ENTRY_MAX_BYTES`): the host serves no larger one |
| `runtime` | optional (CCR-41-12): `iframe`, the default, or `worker`. `iframe` needs an `.html` entry and `host_api` 1, 2 or 3; `worker` needs a `.js` entry and `host_api` 4 (section 8.8). `to_dict` writes it only when it is `worker` |
| `icon` | optional, one word, default `plugin` |
| `host_api` | `1`, `2` or `3` for runtime `iframe`; `4` for runtime `worker`, and only there. Host API 2 adds the local-data methods of section 8.6, 3 the account of section 8.7, and 4 is 1, 2 and 3 plus the view of section 8.8; a plugin that declares `1` sees none of the later methods |
| `permissions` | optional, no repeat, a subset of `["market.read", "system.read", "usage.read", "broker.read"]`. `system.read` and `usage.read` need `host_api` 2 or later, `broker.read` 3 or later |
| `connect` | optional list of exact origins `wss://host[:port]` or `https://host[:port]`: lower case, no wildcard, no path, no `http:` or `ws:`, port 1 to 65535, no repeat, at most 32. **Empty when `permissions` holds `system.read` or `usage.read`** |
| `sends` | one line, at most 300 characters: what data leaves the browser and where. Required |

Any other key is refused. `vector_trading/extensions/vth-plugin.schema.json` is the JSON Schema of
this manifest (the top level), of the host API messages and of the catalog index (`$defs`);
`manifest.parse_js_manifest` is the parser, and a test keeps the two in agreement on a table of
valid and invalid manifests. The port range is the one rule only the parser checks.

**The local-data rule.** A manifest that names `system.read` or `usage.read` has an empty
`connect`, so its Content-Security-Policy is `connect-src 'none'` with `default-src 'none'`, and
what the plugin reads cannot leave the browser. The parser refuses the manifest otherwise, at
install and when the folder is read, and the JSON Schema refuses it too. A plugin that needs both
local data and the internet is refused until the owner decides otherwise. A plugin that declares
`host_api` 1 holds only `market.read`: the parser refuses the two new permissions for it. The rule
holds for both runtimes: a worker plugin that holds only `market.read` may list `connect`.

**The runtime rule (CCR-41-12).** `runtime`, `host_api` and the suffix of `entry` agree: `iframe`
with `.html` and 1, 2 or 3; `worker` with `.js` and 4. Any other mix (a worker with an `.html`
entry or host API 1 to 3, an iframe with a `.js` entry or host API 4, an unknown `runtime`) is
refused by the parser, at install and when the folder is read, and by the JSON Schema (an
`if`/`then`/`else` at the top of `allOf`). `manifest.HOST_API_VERSIONS` stays `(1, 2, 3)`, the
versions of an iframe plugin; `manifest.WORKER_HOST_API` is `4`.

### 8.2 Install, update and versions

> Changed by CCR-41-2 and CCR-41-5. The store layout, the update commands and the catalog install
> are built (PLG-02, PLG-03, PLG-14).

```text
vth plugins js-install <name> (--url <https git URL> --folder <name> [--commit <SHA>] | --path <DIR>) [--dry-run]
vth plugins js-remove <name>
vth plugins js-list
vth plugins js-install <name> [--version <X.Y.Z|latest>] [--allow-yanked]     # from the default repository (section 15.4)
vth plugins js-update  <name> [--to <X.Y.Z>] [--accept-changes]               # default: latest; refuses a pinned plugin unless --to
vth plugins js-update  --all [--accept-changes]                               # skips pinned plugins
vth plugins js-pin <name> [<version>]                                         # pinned: never moved by --all or the check
vth plugins js-unpin <name>
vth plugins js-use <name> <version>                                           # switch to an installed version (rollback)
vth plugins js-prune <name>                                                   # delete installed versions except current and the previous one
vth plugins js-versions <name>                                                # read-only: remote versions, latest, yanked, installed, current
vth plugins js-outdated                                                       # read-only update check
vth plugins source list                                                       # read-only: the default repositories
```

**Who may change a plugin.** There are two ways in, and one rule for each.

* **From the default repository, by name and version**: `js-install <name> [--version V]` and the
  other commands above that name no `--url` and no `--path`, and the one-click calls of section 16.
  They are allowed to a person on their own machine: a terminal the person types in, or the
  Plugins page of the web or desktop app on the machine that runs the server, through the
  two-step API of section 16 with its guard. Nothing is installed without the review of section
  16.2.
* **From anywhere else** (`--url`, `--folder`, `--path`): terminal-only, with the guard of
  [Spec 37](37_PLUGIN_PACKAGES.md) section 5 unchanged. It is the path of a developer who tests
  their own plugin.

`js-list`, `js-versions`, `js-outdated` and `source list` run everywhere and are read-only. No
command, route or file adds a source: the list of repositories is shipped data (section 15.4). A
JS change needs no restart.

`js-install` from a URL or a path clones with the git settings of
[Spec 37](37_PLUGIN_PACKAGES.md) section 7.3, reads and checks the manifest, allows only the
extensions `.html .js .css .json .svg .png .woff2 .txt`, refuses symbolic links, submodules and a
total over 5 MB, and copies the files to the version folder below. An install from the default
repository takes the same checks on the staged folder (section 15.3). No code runs on the host at
install.

> Changed by CCR-41-22 (FINAL-5103). A page from an address or a local folder is found, named and
> versioned by the rule of every kind ([Spec 37](37_PLUGIN_PACKAGES.md) section 4.1): its releases are
> the tags `v<version>`, its files are in `src/`, or in a version folder or the folder itself for an
> older one, `--folder` may be left out and may have any name, and the manifest alone says the page's
> name. `vth plugins install [NAME] --url|--path` does it for every kind; `js-install` keeps its
> options, needs the full id and refuses a plugin that is no page. `js-update <name>` of such a page
> goes to the highest release above the installed one, or to `--to`, which may be lower; a tag that
> was moved is refused, and `--accept-changes` is asked for as below. `install.json` records
> `{"kind": "git", "url", "folder"}` with the folder of the plugin, `""` for the root.

**The store.** The root stays `~/.vector-trading/plugins-js/` (the folder `VT_PLUGINS_JS_DIR`
names, when set):

```text
plugins-js/<name>/<version>/...            the files; <version> is the manifest's version, never a commit
plugins-js/<name>/<version>/install.json   {"source": {"id", "url", "index_commit"}, "commit", "folder"}
plugins-js/<name>/current.json             {"version", "pinned": bool, "installed_at"}: what the tab loads
```

> Changed by CCR-41-6 (built by PLG-02 and PLG-20). A JS plugin has an **owner** and its **plugin
> id** is `<owner>/<name>` (`kimnt93/yahoo`; `equitysi` is the official owner). The id is the one string
> of the CLI, the change API, pins, the audit and every cache key (`plugin_id`); `vth/<name>` (the
> former official owner) is read as `equitysi/<name>` (CCR-41-8). What a bare `<name>` means is the
> rule of section 8.6.1 (CCR-41-23): it is `equitysi/<name>` only for a store folder written before
> the owner folders. The store is
>
> ```text
> plugins-js/<owner>/<name>/<version>/...            install.json also records "owner"
> plugins-js/<owner>/<name>/current.json
> ```
>
> One join helper builds every path, from two segments that `ids.py` has checked. The first
> `js-install`, `js-update`, `js-use` or `js-pin` of a legacy folder `plugins-js/<name>/`, or of a
> folder `plugins-js/vth/<name>/` of the former official owner, moves it to
> `plugins-js/equitysi/<name>/`; reads work before that, and when both `vth/<name>/` and
> `equitysi/<name>/` exist the `equitysi` folder is the plugin. The catalog folder of a version is
> `plugins/<owner>/<name>/<version>` (section 15).

* **`latest` is a remote fact**, a field of the catalog (section 15), not a folder. Locally the
  active version is `current.json`. The URL `/plugins-static/<name>/<version>/` already carries
  the version, so the iframe `src` does not change.
* **A version number is immutable.** Installing a version number that exists with a different
  commit is refused (`bump the version`). A yanked version installs only when it is named
  (`--version`, with `--allow-yanked`, or `allow_yanked` in section 16), never as `latest`; an
  installed yanked version shows a warning.
* **Update never runs by itself.** `js-update` prints the diff of the manifest (`permissions`,
  `connect`, `sends`, `host_api`) before it changes anything. When the new version **adds a
  permission or a `connect` origin** it exits 2 and changes nothing until `--accept-changes` is
  typed; the page asks for the same with a second checkbox (section 16.2). The old version folder
  stays, so `js-use <name> <version>` rolls back. Nothing polls: a catalog is read only on
  `js-versions`, `js-outdated`, `js-update`, a one-click call and the Plugins page.
* **A plugin installed from a catalog** (its `install.json` source is `{"kind": "catalog", ...}`)
  is updated from that catalog (PLG-46): `js-update <name>` and `vth plugins update <id>` read the
  catalog's latest, or the version `--to` or `--version` names, through the stage of an install by
  id: the same folder read, extension list, link and Git LFS refusals, 5 MB cap and the rule that a
  released version never changes. A version already installed from the same files is only made
  current. A version that names a `commit` (section 15.7) is read at that commit, from the folder
  the release keeps its files in, and `install.json` records that commit; when its manifest states
  another version the install stops with `<id> <version>: the release at <commit> states <other>;
  nothing was changed` (CCR-41-18). `js-update --all` returns one document per plugin, each with its
  own `error` when that plugin could not be updated (a catalog that cannot be read, a plugin it no
  longer holds).
* **A pin protects.** `js-pin` records `"pinned": true`; `js-update --all` and the update check
  skip the plugin, and `js-update <name>` refuses it unless `--to` is typed.
* **`js-prune`** deletes every installed version except the current one and the previous one (the
  other installed version with the newest `installed_at`).
* **Legacy folders stay readable.** A folder named by a 40-hex commit or by `folder` (the layout
  before this section) is found when `current.json` is absent: the host takes the newest one. The
  first `js-install`, `js-update` or `js-use` of that plugin writes `current.json`; there is no
  bulk migration.
* **Re-installing the version that is current** with the same commit is `unchanged`.

#### 8.2.1 The README that is kept with a plugin (CCR-41-27)

An install or an update of a plugin of any of the seven kinds, from the catalog, an address or a
local folder, keeps the `README.md` of that release, the pictures it names and its manifest, so its
page needs no network. The code is `services/plugin_readme_store.py`.

```text
~/.vector-trading/plugins/readme/<kind>/<owner>/<name>/<version>/README.md
                                                                 assets/<file>     the pictures of section 15.6
                                                                 src/vth-plugin.json, src/dataset.json or pyproject.toml     the manifest
                                                                 kept.json         {"commit": "<40 hex>"} or {"token": "<40 hex>"}
```

* **Where the files come from.** The clone that the install makes anyway, at the commit of the
  release (`plugin_sources._clone`), by the object the commit names, or the local folder, where no
  link is followed. No other request is made. The limits are those of the reader (section 15.6) and
  of a picture of a README (section 17.2). A dry run and a review read and keep nothing.
* **`token`** stands in place of a commit for a local folder: the first 40 hex digits of the SHA-256
  over the names and the SHA-256 of the kept files, so other files have another address.
* **The manifest** (CCR-41-29) is what `needs` of section 15.6 is read from: `src/vth-plugin.json` of
  a page, `src/dataset.json` of a recipe, `pyproject.toml` of a package. Of a release with a version
  folder it is kept without `src/`. A profile of either kind has none: it is a file of settings. A copy without its
  manifest, as one kept before this rule, gives `needs` null and still asks no host.
* **It never makes a change fail.** The copy is written to a temporary folder and moved into place
  after the change. A README or a picture that breaks a rule is left out, with one notice.
* **It is no part of the plugin.** It is outside the version folder of a page, whose content id
  stays the same. A package whose name says no owner has the owner folder `-`.
* **Its life.** A page has a copy for each installed version, and `js-prune` removes that of a
  version it deletes. An execution profile has one for each stored version (CCR-41-39), and the removal of a
  version removes its copy. The other kinds hold one version, and so one copy. Removing the plugin removes
  all its copies. A plugin installed before this section has none, and its page reads the release.
* **The answer.** For an installed version with a copy, `vt.plugins.entry.v1` (section 15.6) comes
  from the copy, with `readme.from` = `installed`, and asks no host. Without a `version` that is the
  latest one the local copy of the catalog lists, or, when no local copy lists the plugin, the
  version in use. `commit` and `readme.commit` are null for a local folder. A plugin that no local
  catalog lists is answered with `source` = `installed` and no cover. When the version asked for
  cannot be read and another installed version has a copy, that copy is given, with its own version
  in `readme.version`.

### 8.3 Serving and the sandbox

* `GET /plugins-static/<name>/<version>/<path>` serves the installed files read-only, with no token
  in the URL, only for an installed plugin, with the headers
  `Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src <the connect list>; base-uri 'none'; form-action 'none'; frame-ancestors 'self'`,
  `Permissions-Policy: ()` and `X-Content-Type-Options: nosniff`. An empty `connect` gives
  `connect-src 'none'`, which a plugin with `system.read` or `usage.read` always has (section 8.1).
  The served version is the folder `current.json` names (section 8.2).
* **CCR-41-6:** the path is `GET /plugins-static/<owner>/<name>/<version>/<path>`; the one-segment
  form `/plugins-static/<name>/...` is read only for a legacy store folder, until the first change
  migrates it (section 8.2). Files are read only under `plugins-js/<owner>/<name>/<version>/`,
  after the traversal checks, with the two segments validated by `ids.py`. The CSP, the opaque
  origin and the storage are unchanged: the plugin has no `localStorage`, cookie or token, so the
  owner adds no storage origin.
* The tab renders `<iframe sandbox="allow-scripts" srcdoc="...">`: never
  `allow-same-origin`, `allow-top-navigation`, `allow-popups`, `allow-forms` or `allow-modals`.
  The plugin has an opaque origin, so it cannot read the app's `localStorage`, its cookies or the
  gateway token, and cannot call `/api/v1`. The host reads the plugin's files from
  `/plugins-static/` and writes one document with the scripts, styles and images inline
  (`web/src/plugins/document.ts`) and two policies in `<meta>` tags: the header above with `'self'`
  replaced by the inline code and `data:` (its `script-src 'unsafe-inline'` allows no script
  address), and a `script-src` of the SHA-256 of each script the host wrote, each of which starts
  with the WebRTC guard of section 8.6. The app page has `frame-src 'none'`, so the frame cannot
  navigate (section 8.6). A plugin's script runs only from its files: an inline `on...` attribute,
  a `javascript:` address, `eval` and `new Function` run nowhere.

### 8.4 Host API 1 and the wire protocol

Wire protocol `vth.plugin.v1`, shared by host API 1 to 4: JSON messages through `postMessage`, at most 1 MB each, at most 50
messages per second per plugin. The host drops a message whose `event.source` is not that
plugin's iframe. A small shim (about 3 KB) the host serves with the plugin exposes `window.vth`.

| Method | Params | Result |
|---|---|---|
| `vth.hello()` | none | `{host_api, theme: "light" or "dark", owner, name, version, runtime?}`; `host_api` is the value the manifest declares, `1` to `4`; `runtime` is `worker` for a worker plugin (CCR-41-12) and absent otherwise; `owner` and `name` make the plugin id (CCR-41-6) |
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
`INVALID`, `RATE_LIMITED`, `TOO_LARGE`, `INTERNAL`, `UNAVAILABLE` (a host that cannot serve the call, such
as a build without the system sampler, section 8.6), and an event is `{protocol, event, subscription?,
data}`. `market.*` needs `market.read` in the manifest. **There is no method to place or cancel an
order, read a token or a file, use the clipboard, or reach the gateway**, and an account is read
only through host API 3 (section 8.7). The `hostRequest` schema has exactly these eight methods of
host API 1, the six of host API 2 (section 8.6) and the five of host API 3 (section 8.7), nineteen
in all, so a message with another name is invalid. The host serves the six
of host API 2 only to a plugin whose manifest declares `host_api` 2; to a plugin that declares 1 the
shim defines no `vth.system` or `vth.usage`, and the host answers a raw `system.*` or `usage.*`
request with `NOT_FOUND`, so that plugin sees nothing new.

**The closed vocabulary (CCR-41-12).** The `dataset` of `market.history` and `market.subscribe`
is an id that `market.datasets()` lists, and every one of its `symbols` is one that dataset lists.
Any other word is refused with `INVALID` before a read starts: the host checks it
(`checkMarketWords` in `web/src/plugins/protocol.ts`), and the route
`/plugins-js/<owner>/<name>/history` checks it again (`js_plugins.check_words`): a dataset id that
is not of the form `^[A-Za-z0-9][A-Za-z0-9_.-]*$` answers `INVALID`, a well-formed id that is not
listed answers `NOT_FOUND`, and a symbol that is not listed answers `INVALID` (it used to read as
empty columns). So a plugin cannot put a word of its own (a host name, a path, a URL) into a read.
The read itself (`services.data.read_frame`) opens only a file under the data folder of this
machine (`<data_dir>/<id>.parquet` or `.csv`) and uses a symbol only as a filter value: no path
leads from a plugin's string to a remote read, and
`tests/python/test_js_plugins_runtime.py` proves, with an audit hook and a blocked socket, that a
leak name gives `INVALID` with no outbound request and no name resolved.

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
opens `/plugins/<owner>/<name>?<query>` in the tab bar (CCR-41-6, below); the URL and its query are
the view, so a reload or a pasted address restores it. Dense style ([Spec 16](16_WEB_UI.md)).

Plugins is a PC feature. A phone and a tablet do not show it: the mobile app has no Plugins item,
and the web UI below the desktop width (1 024 px) has no sidebar item, no System menu item, no
palette entry and no JS plugin tab. A link to `/plugins`, `/plugins/<owner>/<name>` or the old
`/plugins/js/<name>` there opens Home
and reads no plugin list. The desktop app keeps Plugins at any window width.

> Changed by PLG-46. The width is not the only test: a **touch-only device** is a phone or a tablet
> at any width, so an iPad at 1 024 px or a tablet in landscape shows no Plugins item and no
> install control either. The web UI treats a browser as touch-only when its primary pointer is
> coarse (`(pointer: coarse)`) and it has no fine pointer (`(any-pointer: fine)`) and nothing that
> hovers (`(any-hover: hover)`); it reads them again when they change. A PC with a touch screen and
> a mouse or a trackpad has a fine pointer, so it keeps Plugins from 1 024 px. A browser that cannot
> tell (no `matchMedia`) is not taken for touch-only. The desktop app keeps Plugins at any width.

> Changed by CCR-41-6. The page is `/plugins/<owner>/<name>?<query>` (the query is still the view)
> and the sidebar child reads `<owner>/<name>`. The API is `/api/v1/plugins-js/<owner>/<name>/...`.
> `/plugins/js/<name>` stays as a client redirect to `/plugins/<owner>/<name>`, looked up from the
> installed list and done with `replace`, never a history push; `js` is a reserved owner, so
> `/plugins/js/x` can never be an owner's page.

### 8.6 Host API 2: local data (CCR-41-1)

> Added by CCR-41-1. Built: the schema and the parser (PLG-01), the host, the routes and the shim
> (PLG-04), and the closing of WebRTC and navigation in the plugin's frame (PLG-38, below). PLG-44
> measured the names the frame can still make a browser resolve and tried every page-side way to
> stop them (below): the open paths below keep local data with the official owner's plugins.

Host API 2 adds two namespaces and two permissions, `system.read` and `usage.read`. Every method
below is a `hostRequest` of the wire protocol of section 8.4; the six names on the wire are
`system.sample`, `system.subscribe`, `system.unsubscribe`, `usage.summary`, `usage.subscribe` and
`usage.unsubscribe`. A call without the permission answers `PERMISSION`.

| Method | Params | Result | Rate and limits |
|---|---|---|---|
| `vth.system.sample()` | `{metrics?}`, a non-empty subset of `cpu`, `memory`, `disk`, `network`, `process` (default: all five) | one `SystemSample` | 1 call per second |
| `vth.system.subscribe({metrics, interval_ms})` | `metrics` as above, required; `interval_ms` 1000 to 60000, default 2000 | a subscription id; `system` events with a `SystemSample` | one host-side sampler shared by all tabs; one event per interval; paused while the tab is hidden |
| `vth.usage.summary({since?, until?, group_by})` | `group_by` is `day`, `model` or `harness`; `since` and `until` are ISO-8601 UTC | `{rows: [{key, turns, input_tokens, output_tokens, cache_tokens, cost_usd, cost_known}], revision}`, at most 400 rows | 1 call per 2 seconds |
| `vth.usage.subscribe({group_by, since?})` | nothing else | a subscription id; `usage` events `{rows, revision}` when a new turn is stored | the host polls at most every 5 seconds; one event per change |
| `vth.system.unsubscribe({subscription})` | `{subscription}` | null | |
| `vth.usage.unsubscribe({subscription})` | `{subscription}` | null | |

`SystemSample` is `{at, cpu: {percent, cores: number[]}, memory: {used, total, percent, swap_used,
swap_total}, disk: [{mount, fs, used, total}], network: {rx_bytes_per_s, tx_bytes_per_s}, process:
{pid, cpu_percent, rss, threads, uptime_s}}`. `at` is the sample time in UTC; a key besides `at` is
present only when its metric was asked for. Network is the totals of all interfaces only: no
address and no connection list. Disk lists real filesystems only (no `/proc`, `/sys` or tmpfs).
`process` is the vth server process only; no other process is ever listed. The numbers describe the
machine that runs the vth server, and the tab says "this server".

`vth usage summary --by harness|model|day` (`vt.usage.summary.v1`) gives a person the same rows, from the
same `services/usage_summary.py`. The command adds `unknown_turns`, the stored answers of the same time
whose harness reported no use at all; the plugin's answer above does not have it. Neither asks a harness
for a limit or a balance ([D-99](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

A usage row's `key` is a day (`YYYY-MM-DD`, UTC), a model or a harness name. A figure the harness
did not report is `null` and `cost_known` is `false`: it is never 0, and a plugin shows "unknown".
The rows read only token and cost figures and the `harness` and `model` of a stored turn: **never
message text, a session title or an id.** `revision` changes when a turn is stored.

**How it keeps the sandbox.** The host page, not the iframe, calls the authenticated gateway
(`GET /api/v1/system/sample`, `GET /api/v1/usage/summary`), as it does for `market.history`, and
forwards the answer by `postMessage`; the iframe keeps its opaque origin, no token and no
`/api/v1`. The routes check the plugin's manifest permission, as `/plugins-js/{name}/datasets`
does, and the runtime gate (CCR-41-12): `system.read` and `usage.read` are served to a plugin of
the official owner `equitysi` (owner decision item 763, 2026-12-14) and to a **worker plugin** of
any owner (owner decision of 2026-12-16), because a worker has no document and so none of the open
paths below (section 8.8). An iframe plugin of another owner keeps the limit, and the host page
refuses it too (`grantsLocalData` in `protocol.ts`). The gate is
`routes/system_metrics.require_runtime(plugin, permission)`: it reads the manifest of the version
that `current.json` names in the store, never the request, so a header, a query word or a body
that claims `runtime: worker` changes nothing. Owner equality is exact (`equitysi`, no case or
Unicode folding). A host-side cache (1 second for the system, 5 seconds for usage) means ten tabs sample once.
A build that cannot sample (no `psutil`) answers `UNAVAILABLE`, and the plugin shows that. The
limits of section 8.4 (1 MB, 50 messages per second per plugin) are unchanged.

**What the frame can reach (PLG-38).** `connect-src` governs `fetch`, XHR, WebSocket,
EventSource, `sendBeacon`, `fetchLater` and WebTransport, but not WebRTC (`RTCPeerConnection`
sends STUN and TURN over UDP to any host, vth#811) and not a navigation. Three browser rules close
those:

1. **The guard.** Every script the host writes into the frame's document starts with one statement
   (`GUARD` in `web/src/plugins/document.ts`) that deletes every WebRTC interface
   (`RTCPeerConnection`, `webkitRTCPeerConnection`, `RTCDataChannel` and every other `RTC` name)
   from the window it runs in, and stops the script when one is left.
2. **Scripts by hash.** The document's second policy allows a script only by the SHA-256 of its
   text, and every text the host hashes starts with the guard. A child frame the plugin makes
   (`srcdoc`, `about:blank`) inherits both policies, so code runs in no window of the frame before
   the guard: a `srcdoc` child runs only a copy of one of these scripts, guard first, and an
   `on...` attribute, a `javascript:` address, `eval` and `new Function` run nowhere. The first
   policy allows no script address, so a hash never lets `<script src integrity>` fetch. A `data:`
   or `blob:` child, a worker and a module import are refused by `default-src 'none'`; an
   `about:blank` child has an opaque origin of its own, so the plugin cannot reach into its window;
   the sandbox refuses `window.open` and top navigation.
3. **No navigation.** The app page has `frame-src 'none'` (`web/index.html`). The browser checks
   it before a navigation of the plugin's frame starts, so `location=`, a link, a
   `<meta http-equiv=refresh>` or a `data:` or `blob:` address sends no request. The frame itself
   is `srcdoc`, which `frame-src` does not govern.
4. **No DNS prefetch (PLG-44).** The frame's document has
   `<meta http-equiv="x-dns-prefetch-control" content="off">` after the two policies, before any
   element of the plugin. Firefox then resolves no name for an `<a href>`, a
   `<link rel=dns-prefetch>` or a document the frame rewrites with `document.write`, and a later
   `on` does not undo it. Chromium ignores it in this frame.

**The proof.** `web/e2e/plugins-network.spec.ts` installs a probe plugin with `system.read` and an
empty `connect` in a temporary store, opens it through `/plugins/<owner>/<name>`, and runs each
path twice against a UDP and a TCP listener on 127.0.0.1: in a page with no policy (the control,
which shows the browser really sends it) and in the plugin's frame, where no packet, no request and
no connection may arrive. A second pass (PLG-44) runs every path again with a name made of data as
its only address (`aGVsbG8.<path>.<page>.leak.plg44.test`, mapped to 127.0.0.1) and counts, in the
browser's own record, how often that name reached its network stack: Chromium's network log and
Firefox's resolver log, read after the browser has closed, so the probe's own report plays no part.
The frame must name nothing. Chromium 158 runs as a person runs it (the full browser, network
prediction on). Firefox 159 runs at its own defaults with loopback ICE on: Playwright sets
`network.http.speculative-parallel-limit` to 0, which turns Firefox's preconnect off, so the
harness sets it back to Firefox's 6 (PLG-38 ran with 0 and saw no Firefox preconnect). A path still
open is marked in the harness as expected to fail, so the run is green while it is open and fails the
day a browser closes it. Before PLG-38 Chromium's frame sent 3 to 6 UDP packets for every WebRTC
path below and requests for the navigation paths. Now:

| Path | Control (Chromium) | Plugin's frame (Chromium and Firefox) |
|---|---|---|
| `RTCPeerConnection` with a STUN or TURN server, its `webkit` name, a data channel | 3 to 6 UDP packets | none: the interface is gone |
| WebRTC from a child: `about:blank` (by `contentWindow` and by `window[0]`, also with `allow-same-origin`), `document.write` into it, `srcdoc` (plain, a copy of the plugin's script, nested twice), `data:`, `blob:`, `javascript:`, an `onerror` attribute | UDP packets | none |
| WebRTC after `document.write` into the frame, or after it navigates itself to `data:` or `blob:` | UDP packets (a top window may not navigate to `data:`) | none |
| `window.open` (`about:blank` and an address) | packets or a request | none: no `allow-popups` |
| A worker (`blob:`, `data:`, shared) with `fetch` and `importScripts`; `eval`; `import()` of `blob:` and of an address | requests or packets | none |
| `<script src integrity>` with an allowed hash; speculation rules | a request | none |
| `fetch`, XHR, WebSocket, EventSource, `sendBeacon`, `fetchLater`, WebTransport | a request or QUIC packets | none |
| `<img>`, CSS `url()`, `@import`, `@font-face`, `<video>`, `<object>`, `<embed>`, SVG `<image>`, `<link rel=prefetch, preload, modulepreload>` | a request | none |
| A form submit, `<a ping>`, top navigation | a request | none |
| `postMessage` to the host with a method it does not have | nothing (no host) | nothing: the host answers its own methods only and fetches no address a plugin gives |
| A `<meta>` policy with `report-uri` | nothing: a meta policy has no report address | nothing |
| `<link rel=preconnect>` | a connection, the name resolved | **open in Chromium and Firefox:** one TCP connection, no request; the name is resolved |
| `location=`, a link (`<a ping>` clicked), a refresh or `<iframe src>` to an address | a request | **open in Chromium:** one TCP connection, no request; the name is resolved. Firefox: nothing |
| `<link rel=dns-prefetch>`; a link and a DNS prefetch after `document.write` | the name is resolved | **open in Chromium:** the name is resolved. Firefox: nothing (rule 4) |
| A link and a DNS prefetch in a `srcdoc` child | the name is resolved | **open in Chromium and Firefox:** the name is resolved (the child has no rule 4) |

Every other path of the table names nothing in either browser's record.

**Open paths.** With network prediction on (its default), Chromium resolves the host of a
`<link rel=preconnect>` or `rel=dns-prefetch` hint, and of a navigation a policy refuses, and
preconnects to it, apart from the policy check. At its defaults Firefox preconnects to the host of a
`<link rel=preconnect>`, and resolves the hosts of the links and DNS prefetches of a `srcdoc` child.
Nothing is sent on a connection, so no path or query leaves, but the host name reaches the
resolver: a plugin can spell data into host names, one name per lookup, as often as it likes (a
refused navigation leaves the frame where it is). Until a browser rule closes them, an iframe
plugin holds `system.read`, `usage.read` and `broker.read` only when its owner is the official
one (above, and section 8.7); a worker plugin, which runs in no document, may hold `system.read`
and `usage.read` whatever its owner (CCR-41-12).

**What PLG-44 tried.** Each was run against the open paths in Chromium 158 and, where it could
matter, Firefox 159:

| Option | Result |
|---|---|
| `X-DNS-Prefetch-Control: off` as a header of the app page | no change in either browser: a header of the app page does not reach the `srcdoc` frame |
| `<meta http-equiv="x-dns-prefetch-control" content="off">` in the frame | kept (rule 4): closes Firefox's link and DNS-prefetch lookups in the frame; Chromium ignores it |
| A header policy on the app page with `frame-src`, `prefetch-src` and `navigate-to` `'none'`, `Permissions-Policy: ()`, `Referrer-Policy: no-referrer` | no change: `prefetch-src` and `navigate-to` are not implemented, and `frame-src` is checked after the preconnect |
| The frame's policy with `prefetch-src`, `navigate-to`, `frame-src`, `child-src`, `worker-src`, `object-src`, `media-src`, `manifest-src` `'none'` | no change |
| `Cross-Origin-Embedder-Policy`, `Cross-Origin-Opener-Policy`, `Cross-Origin-Resource-Policy`, `Document-Policy` on the app page | no change |
| `credentialless`, `csp="…"` (embedded enforcement), `allow=""`, `referrerpolicy` on the frame | no change |
| A Navigation API guard (`navigate` event, `preventDefault`) as the frame's first script | no change: a document with an opaque origin gets no `navigate` events |
| A script shim on navigation | cannot be built: `location.href`, `assign`, `replace`, `window.location` and `document.location` are unforgeable (not configurable) in both browsers |
| A script shim on element creation (`createElement`, the HTML string sinks under Trusted Types, `customElements.define`, cloning), and hints stripped from the plugin's HTML | not built: it could close the link hints, but not the navigation path above, so the limit could not be lifted; it would add a layer a plugin may find a way around, for no gain |
| A fenced frame with `window.fence.disableUntrustedNetwork()` | not usable: `FencedFrameConfig` has no public constructor in Chromium 158, a fenced frame cannot `postMessage` its host, and it needs a secure context (the app is also served over plain HTTP on a LAN) |
| Network prediction off in Chromium's settings; `network.http.speculative-parallel-limit` 0 in Firefox | every path closed, but these are settings of the person's browser: **not a fix** |

WebKit (the desktop app's view on Linux and macOS) was not tested: Playwright's WebKit needs
system libraries the test machine does not have. The step most likely to close the paths is to run a
plugin's code where there is no document: in a worker, which has no `location`, no elements and no
hints, with the host drawing the plugin's view from data the worker posts. The desktop app can
also turn prediction off in its own view, which closes them there but not in a browser.

#### 8.6.1 The names of plugins, and which plugin is official (CCR-41-23)

> Added by CCR-41-23 (FINAL-5102). `extensions/names.py` holds the whole rule and is pure;
> `services/plugin_sources/lookup.py` gives it the catalog and the installed plugins.

**What a person reads.** `display_name` is the name alone for an official plugin (`period-stats`)
and `<owner>/<name>` for any other (`kimnt93/trading-stats`); a package whose name has no owner
(`my-feed`) is shown by its own name, has the owner `""` and is community. The id `<owner>/<name>`
stays the internal id, and a command to copy always has the full id.

**Official** means that the files came from EquitySI. An installed plugin is official when its owner
is `equitysi` **and** its install record has the kind `catalog` (only an install from the shipped
catalog writes it) or names one of the shipped sources or `https://github.com/EquitySI/<repository>`
(the host exact, the login without regard to case). A folder, any other address and no record are
not official. `tier` says it, and there is no second flag. A line of the catalog, a part of vth
itself, a dataset or profile that no plugin installed and a venue whose package is not installed
keep the tier of their owner. A name or a mark gives no right to order.

**What a typed name means**, for `install`, `update`, `remove`, `pin`, `unpin`, `entry` and every
`js-` command, over all kinds. The candidates are the installed plugins, or for `install`, `entry`
and `js-versions` the lines of the catalog. The first step that matches decides:

1. a full id, `<owner>/<name>` or `<owner>.<name>`;
2. an exact package name (`vth-data-bybit`);
3. a bare name that exactly one plugin has. Two or more are refused: the answer lists each full id,
   sorted, prefers none, reads nothing from a repository and exits 1;
4. a former name (`former_names` of a line, section 15.7), as `<owner>/<former>` or, for an
   installed plugin, bare, with the notice `<former> is now <id>`. A bare former name chooses no
   plugin of the catalog: the answer is the command with the full id. A bare word that is the present
   name of a line is never read as a former name, for any command.

**Where nobody can answer a question** no bare and no former name is read: the change API
(section 16), `GET /api/v1/plugins/entry` and the routes of a page take a full id or an exact package
name. `js-install <id> --url` and `--path` take the full id.

**A former repository address.** An address whose host and login are those of a line's `repository`,
and whose last part is one of its `former_names` (without regard to case), is replaced by that
`repository`, from the local copy of the catalog and before any git call; a typed one prints both.
The record is written with it at the next change. Any other address is used as it is, and a redirect
stays refused. A pin of `pins.json` under a former id counts for the present one.

**A plugin with a new id is another plugin.** When the id of an installed plugin is a former id of a
line, `update` changes nothing and says: `<old> is now <new>. Run: vth plugins remove <old>, then:
vth plugins install <new>.`, and for a connector that the accounts are kept and that its page says
whether to add them again. The installed plugin keeps running until the person removes it.

**Local data of an official page.** `system.read`, `usage.read` and `broker.read` are not granted as
the official owner's to a page `equitysi/...` whose install record names a git address that is not
official: the answer is `PERMISSION` and says to install the page from the catalog. A worker page
keeps `system.read` and `usage.read`, which a worker page of any owner may hold. A page from a local
folder keeps its access: a person typed the owner and tests their own page.

### 8.7 Host API 3: the connected account, read only (CCR-41-6)

> Added by CCR-41-6. Built by PLG-21.

A plugin that declares `host_api` 3 and holds the permission **`broker.read`** can read the state of
a broker account the person has already connected. A manifest with `broker.read` **has an empty
`connect`**, as for `system.read` (section 8.1), so what it reads cannot leave the browser; the
parser and the JSON Schema refuse it otherwise. The plugin never holds a credential, a token or an
account secret: the host page asks the gateway, and core holds the credentials. The routes take the
plugin as the query parameter `plugin=<owner>/<name>` and look it up with the plugin id of
section 8.2: `GET /api/v1/broker-read/accounts`, `/snapshot?account_id=` and
`/quote?account_id=&symbol=`. They serve only a plugin of the official owner `equitysi` and answer
any other owner with `PERMISSION`, while the open paths of section 8.6 are open. **This holds for a
worker plugin too** (owner decision of 2026-12-16, CCR-41-12): `broker.read` stays with the
official owner until one release after the worker runtime ships, when the owner decides whether a
worker of another owner may hold it. A worker plugin of `equitysi` may hold all three. A page with an
`equitysi` id that was installed from an address which is not EquitySI's is refused `broker.read`,
worker or not (section 8.6.1, CCR-41-23).

| Method | Result |
|---|---|
| `vth.broker.accounts()` | `[{account_id, connector, environment: "SANDBOX"\|"LIVE", name}]`; `account_id` is an opaque alias |
| `vth.broker.snapshot({account_id})` | `{at, cash, positions[{symbol, qty, avg_price}], open_orders[{client_order_id, symbol, side, type, qty, filled, price, status, at}], fills[<=200 newest]}`; decimals are strings |
| `vth.broker.quote({account_id, symbol})` | `{bid, ask, bid_size, ask_size, at}`, or `null` when the connector cannot prove a touch |
| `vth.broker.subscribe({account_id, interval_ms})` | `{subscription}`, then `broker` events with the full snapshot; `interval_ms` is 2000 to 60000 |
| `vth.broker.unsubscribe(id)` | null |

Limits: one call per second per plugin; a hidden tab pauses; the tab shows the banner "LIVE account,
read only" for `LIVE`. There is **no** method that submits, cancels or amends an order or reads a
credential: the `hostRequest` schema has none, and the route module may not import a connector's
`submit` or `cancel` (an AST test proves it). Reading a LIVE account is local and read only: no
order is sent and no money moves. Order placing from a plugin is not part of this contract.

### 8.8 Host API 4: the worker runtime and the view (CCR-41-12)

> Added by CCR-41-12 (PLG-50: the contract). The worker host, the view renderer and the Plugins
> page label are built by later cards; this section is what they build against.

A plugin whose manifest says `runtime` `worker` runs its one `.js` entry in a dedicated Web Worker
of the host page, not in a frame. A worker has no document: no `location`, no elements, no
`<link>` hints and no navigation, so none of the open paths of section 8.6 exists for it. It draws
nothing itself: it sends the host a **view**, a tree of data, and the host draws it with its own
components. That is why the runtime gate of sections 8.6 and 8.7 serves `system.read` and
`usage.read` to a worker plugin of any owner.

**Host API 4** is host API 1, 2 and 3 plus the view: every method of sections 8.4, 8.6 and 8.7,
with the same permissions, and two methods only a worker plugin may call:

| Method | Params | Result |
|---|---|---|
| `vth.view.render(tree)` | `{tree}`: a `vth.view.v1` tree (below), at most 512 KB as compact UTF-8 JSON | null; the host draws the tree and keeps it until the next accepted one. A tree that breaks a rule answers `INVALID` with the rule and its place (`view.render: <rule> at <path>: <message>`) and the last good view stays. At most 10 trees per second; one more answers `RATE_LIMITED` |
| `vth.ui.getQuery()` | none | the query of the address, an object of at most 20 keys with string values, as `vth.ui.setQuery` writes it (a worker has no `location`) |

and one event: **`view.event`** `{key, value}`, sent when the person uses a control of the last
accepted tree. `key` is that control's node key; `value` is `true` for a `Button`, the new boolean
for a `Toggle`, and one of the option values the plugin sent for a `Select`. The host drops any
other event (a key that is not a control of that tree, a value of the wrong type, a `Select` value
that is not an option). Controls are controlled: the host shows the value of the tree, not the
click, until the plugin sends a new tree; when no tree comes within 3 seconds the control shows it
had no answer.

On the wire a worker sends `workerRequest` (`vth-plugin.schema.json`): `hostRequest` with its
nineteen methods, plus `view.render` and `ui.getQuery`. An iframe plugin sends `hostRequest` only:
to it the host answers `view.render` and `ui.getQuery` with "unknown method", as before, so host
API 1 to 3 do not change. `hello` answers `host_api` 4 and `runtime` `worker`. The helpers of the
host are in `web/src/plugins/protocol.ts`: `checkRequest(data, {hostApi})`, `checkView`,
`checkViewEvent`, `viewControls`, `grantsLocalData` and `checkMarketWords`.

**The view contract `vth.view.v1`.** One JSON Schema is the source of truth:
`vector_trading/extensions/vth-view.schema.json`. `web/src/plugins/vth-view.schema.json` is a
byte-for-byte copy (the web build reads only `web/`), and a test in each language fails on any
difference. Two validators interpret that one file: `vector_trading.extensions.view.validate_view`
(Python) and `validateView` in `web/src/plugins/viewSchema.ts`. A shared corpus
(`web/src/plugins/viewSchema.corpus.json`, every cap just under and just over, every rule) proves
both give the same rules on every case, and the standard JSON Schema validator accepts every tree
both accept. An issue is `{rule, path, message}`, at most 50 of them.

A node is `{t, key?, props?, children?}` and nothing else. `t` is one of **20 components**:

| Group | Components |
|---|---|
| layout | `Stack`, `Row`, `Grid`, `Tabs` (only these four take `children`) |
| text | `Text`, `Heading`, `Badge`, `Alert` |
| data | `Metric`, `Table`, `Progress`, `Gauge` |
| charts | `LineChart`, `BarChart`, `AreaChart`, `CandleChart`, `Sparkline` |
| controls | `Button`, `Select`, `Toggle` (each needs a `key`, unique in the whole tree) |

An unknown component, an unknown prop and an unknown node key are `INVALID`. **No key anywhere may
carry a URL**: a prop, a node key, a column key or a row key that contains `src`, `href`, `url`,
`style` or `class`, or is the word `uri`, `action`, `poster`, `link`, `image`, `img` or `icon`, is
refused, and no prop takes an address. Free text (labels, titles, notes, messages, captions, table
cells) is drawn as a text node only, never HTML and never a link; every other string is an
identifier (`^[A-Za-z0-9_.-]{1,64}$`), a closed value or a time. A time is UTC ISO 8601 with
seconds and `Z` (`2026-12-16T09:30:00Z`, fractions allowed); a number is finite.

| Cap | Value | Rule |
|---|---|---|
| depth | 12 levels (the root is 1) | `depth` |
| nodes | 2000 | `nodes` |
| a string | 2000 UTF-16 units | `string` |
| points of a series, times of a chart | 5000 | `points` |
| series of a chart | 16 | `series` |
| options of a `Select` | 40 | `options` |
| rows of a `Table` | 1000 | `rows` |
| columns of a `Table` | 12 | `columns` |
| tabs | 16 | `tabs` |
| zones of a `Gauge` | 8 | `zones` |
| one `view.render` | 512 KB | `bytes` |
| nesting of any JSON value | 64, checked before anything else | `depth` |
| view updates | 10 per second | `RATE_LIMITED` |

**Tones** are `default`, `muted`, `accent`, `up`, `down`, `warn` and `info` (a table column also
takes `sign`). A data or chart component may carry **`status`** (`loading`, `error`, `stale`),
**`message`** (text) and **`asOf`** (a UTC time). **`format`** is `{as, decimals?, unit?,
currency?}` with `as` one of `number`, `percent` (percent points: 24 is 24 %), `bytes`,
`duration`, `money`; `decimals` 0 to 8, `unit` at most 12 characters, `currency` three capital
letters. The props of each component, the times of the frame (`x-vth-timing-ms`: ping 5 s,
watchdog 10 s, slow start 6 s, stale 40 s, no answer 3 s) and the caps (`x-vth-caps`) are in the
schema file; this section does not repeat them. The watchdog's 10 s count only from a ping
that was really sent: in a hidden tab, whose timers a browser runs late, it sends a ping and waits
for its answer once before it ends the worker.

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
`status`, `error` and `provides`, with the meaning of Spec 37 section 3, `display_name`, how a person
reads the name (section 8.6.1, CCR-41-23), `included`, whether it came with the program (Spec 37
section 16.6, CCR-37-24), and:

| Field | For a distribution that is not a catalog row |
|---|---|
| `name` | the distribution name, PEP 503-normalized |
| `kind` | `dataset`, `execution` or `connector`, the kind of section 1.1 (CCR-37-17; before it `source` and `connectors`); a catalog row is `connector` or `execution`. A profile record is `profile` |
| `group` | the entry-point group of the kind; the first value may be `vector_trading.sources` |
| `package` | the top-level import package of the entry point's value |
| `installed` | always true |
| `provides` | `dataset`: the sorted source ids; `connector`: the sorted `"<id>:<ENVIRONMENT>"`; `execution`: the sorted algorithm names |
| `source` | as Spec 37, and a `git` source gains `folder` (string, or null when the package was built from the repository root); a package recorded as installed from a catalog wheel before CCR-41-16 is `other` |

`status` is `ok`, `broken` or `not_installed`. A distribution whose entry point does not load, or
whose `contract_revision` is outside the range of section 3, is `broken` with its `error`. Nothing
else is added to an item: the manifest is shown by `install` before pip runs (section 9.2), and
`list` never imports plugin code in its own process.

### 9.2 `vth plugins install` (`vt.plugins.change.v1`)

The fields of Spec 37 section 9 (`action`, `name`, `before`, `after`, `status`, `error`,
`restart_required`) and `manifest`: the `PackageManifest.to_dict()` the person reviewed (`kind`,
`contract_revision`, `hosts`, `sends`, `credentials`), or null for a catalog name installed
without a manifest. `display_name` is how a person reads the plugin (section 8.6.1, CCR-41-23);
`name` stays the id. `status` gains `dry_run`: `install ... --dry-run` clones and inspects, prints
the notice and the manifest, installs nothing and exits 0; `after` then holds the `version` and
`commit` an install would give, and `restart_required` is false.

### 9.3 `vth plugins js-list` (`vt.plugins.js.list.v1`)

`{changes, cli, items, installed, reviews}`. `changes` and `cli` have the meaning of Spec 37
section 3. The three lists hold the installed plugins twice and the kept dry runs once; a person
or a page reads `installed` and `reviews`, and `items` stays for the readers of the first form.
The command and the server's `GET /api/v1/plugins-js` (which adds `schema`) return this one
document, built by one reader: the plugins are the folders `<name>/<version>/` under
`~/.vector-trading/plugins-js` (the folder `VT_PLUGINS_JS_DIR` names, when set) that the host
serves, `<version>` being the commit or `folder` for the layout built today and the manifest's
version for the layout of section 8.2 (CCR-41-2), so a plugin that is `ok` here is served and a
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

> Changed by CCR-41-3 (built by PLG-02). Each entry of `items` and of `installed` gains
> three fields: `current` (the version `current.json` names, or the legacy folder's name),
> `pinned` (bool, false when there is no `current.json`) and `versions` (the installed versions,
> newest `installed_at` first, each `{version, commit, installed_at}`). `source` may also be
> `{kind: "catalog", id, url, index_commit}` for an install from a source (section 15). A plugin
> whose manifest declares `host_api` 2 is `ok` when this host serves host API 2, and `broken`
> with `host_api must be 1 or 2` otherwise. No existing field changes.

> Changed by CCR-41-23. Each entry of `items` gains `display_name` and `tier` (`official` or
> `community`), both by the source of its install record (section 8.6.1), and each review gains
> `plugin_id`, the full id of the dry run.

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

`{action, name, before, after, status, error, manifest, display_name}` (`display_name` as in section
9.2) with `action` `js-install` or `js-remove`; `before` and `after` are `{version, commit}` or null; `status` is `changed`,
`unchanged` (the same url and commit is installed) or `dry_run`; `manifest` is the
`JsPluginManifest.to_dict()`. A JS change needs no restart. Exit codes as Spec 37 section 9.

`js-install ... --dry-run` has the guard and the git settings of `js-install`. It clones and
checks, installs nothing and takes no lock. It prints the notice and the manifest (with a
`checks:` line), keeps the review of `reviews` as one file,
`plugins-js/.reviews/<owner>.<name>.json` under the vth home (CCR-41-23: two owners may use one name;
a file `<name>.json` of an older core is ignored), and replaces it at the next dry run of the id. It holds no
cloned file. A successful real `js-install` of the name deletes the file. When every check
passes it exits 0 with `status` `dry_run` and `after` as `{version, commit}` of what an install
would give. When a check fails it keeps the review with the `problems`, exits 1 and the error
reads `the dry run failed: <problems joined by "; ">`, so it names each failed check. A manifest
that is missing, not valid, or names another plugin, a refused commit (a submodule, `.gitmodules`
or Git LFS) and a git failure exit 1 and keep no review, because a review holds a manifest. The
file is read back with the same rules as the manifest of an installed plugin; a file that is not
a valid review is left out of `reviews`.

### 9.5 `js-update`, `js-use`, `js-pin`, `js-unpin`, `js-prune` (`vt.plugins.js.change.v1`)

> CCR-41-3 (built by PLG-02).

The document of section 9.4 with `action` one of `js-install`, `js-remove`, `js-update`, `js-use`,
`js-pin`, `js-unpin` or `js-prune`, and two more fields: `diff` (null, or the change of the
manifest `{permissions: {added, removed}, connect: {added, removed}, sends: {before, after},
host_api: {before, after}}`) and `pruned` (the removed versions, `[]` unless `js-prune`). `status`
gains `needs_accept`: `js-update` found a new permission or `connect` origin and `--accept-changes`
was not typed; nothing changed, `after` is what the update would give, and the exit code is 2.
`js-pin`, `js-unpin` and `js-use` return `changed` or `unchanged` with `before` and `after` of the
current version. `--all` returns one such document per plugin, as NDJSON lines with `--ndjson` and
a list under `items` with `--json`. Exit codes: 0 for `changed`, `unchanged` and `dry_run`, 1 for
a refusal, 2 for `needs_accept`.

### 9.6 `js-versions` (`vt.plugins.js.versions.v1`)

> CCR-41-3 (built by PLG-03).

`{name, source, revision, latest, versions, display_name}`: `source` is the source id, `revision` the catalog
revision it was read at, `latest` the catalog's latest version, `versions` the released versions,
newest first, each `{version, yanked, installed, current}` (all but `version` booleans).

### 9.7 `js-outdated` (`vt.plugins.js.outdated.v1`)

> CCR-41-3 (built by PLG-03).

`{checked_at, sources, items}`: `checked_at` is a UTC time; `sources` is one `{id, revision, status,
error}` per default source, `status` `ok` or `failed`; `items` is one row per
installed plugin `{name, current, latest, pinned, yanked, update_available, adds_permission,
adds_host, display_name}` (`latest` is null when the source does not hold the plugin; `update_available` is
false for a pinned plugin). The Plugins page reads the same facts from `GET /api/v1/plugins/catalog`
(section 16.1). A catalog read is cached for 10 minutes and makes at most one network call per
source per 60 seconds.

## 10. Trust and outbound data

* **A Python package is arbitrary code** that runs with the person's rights and, for a connector,
  receives that account's credentials. Before pip runs, the host prints the source URL, the exact
  commit, the folder and the manifest (`kind`, `hosts`, `sends`, `credentials`). Install pins that
  commit; nothing updates by itself. The host check on `hosts` stops honest mistakes, not malice.
  **Install only from a repository you trust**: `vth plugins install` prints this sentence, and the
  docs start with it. There is no signing yet.
* **A JS plugin is not trusted code**: the sandbox of section 8.3 is the boundary, and the
  manifest's `connect` and `sends` are what the person reviews. An install from a **free** URL
  or path stays terminal-only; an install from a default repository is by name and version, from
  a terminal or by one click (section 16).
* **Sections 1 to 8.5 add no outbound path.** They change types, a manifest parser and text. The
  folder install uses the git and pip settings and the one outbound sentence of
  [Spec 37](37_PLUGIN_PACKAGES.md) section 12; `js-install` uses the git settings of section 7.3
  of that spec and runs no pip. The first JS plugin that connects anywhere, and the first
  source or connector that moves into a community repository, each carry their own review of the
  data they send.
* **The namespace adds no outbound path (CCR-41-6).** An owner, a slug, an id, the root catalog
  path, the `revision` and `generated_at` fields and host API 3 are names, types and text: the
  catalog read is still git over https to the host of a default repository (section 15.4), a
  plugin's `connect` is still the only list its CSP allows, and `broker.read` forces an empty one.
* **Local data stays in the browser (section 8.6).** A plugin with `system.read` or `usage.read`
  has no `connect`, no token and no gateway, and its frame has no WebRTC and cannot navigate
  (PLG-38). The host page reads the numbers of this machine's vth server and hands them to the
  iframe by `postMessage`; nothing is sent anywhere. A plugin that needs local data and the
  internet is refused until the owner decides otherwise. The frame can still make Chromium and
  Firefox resolve a host name it chooses (a preconnect hint, and in Chromium a refused navigation;
  section 8.6, PLG-44), so local and account data go to plugins of the official owner only.
* **A plugin source is one outbound path (section 15).** A catalog read or an install contacts the
  host of a default repository, and only when a person asks for it (a command, the Plugins page, a
  click). The sentence for [Spec 37](37_PLUGIN_PACKAGES.md) section 12 is **proposed** by CCR-41-4
  and waits for the owner's words; until the owner approves it, no card builds the read. Updates
  never run by themselves, and an update that widens a permission or a host, or what a chat harness
  starts, sets, reads or says is sent, needs a second, separate consent (`--accept-changes`, or the second checkbox).
* **One click replaces a typed command for the default repositories (section 16).** A JS plugin is
  bounded by its sandbox. **A Python package is arbitrary code** that the build, the check and
  every later load run with the person's rights; a click starts it, not a command typed in a
  terminal. The safeguards are the review before the install, a confirmation that is a separate
  call bound to the session, a guard that accepts only the person's own UI session on the machine
  that runs the server, the one default repository, the commit shown and pinned, yanking, and
  the audit line. **What is left over:** (a) a malicious or compromised commit in a default
  repository, run by a person who clicks without reading; there is no signing yet. (b) A program
  that holds the person's UI-session credential and forges the headers can call the routes; the
  origin and header checks stop web pages and honest mistakes, not that program, as
  [Spec 37](37_PLUGIN_PACKAGES.md) section 5 already says of its terminal check (a guard rail,
  not a wall). (c) A malicious JS plugin is bounded by the sandbox, not by this guard. A
  **free `--url`, `--folder` or `--path` is never reachable by a click.**
* **A prebuilt wheel (CCR-41-10, withdrawn by CCR-41-16).** No package installs from a wheel any
  more; every package is built from its reviewed source with setuptools alone. The record of
  CCR-41-10 follows. The community
  repository's workflow builds it from the commit the catalog line names, after the checker of
  section 17.5 passed on that commit; vth installs it only when its size and SHA-256 equal the
  catalog line and its file list passes the stage rule. Nothing but that workflow and the
  repository's review shows the binary was built from that source: there is no signing yet, as for
  every other install. The install adds one read and nothing else (section 15.5): no toolchain,
  build script or build backend runs on the person's machine, and pip reads no index.

## 11. CCR record

Each row is a change of a contract, decided with [D-136](24_DECISIONS_AND_OPEN_QUESTIONS.md). Where
a spec is not edited by this change, the row is the whole record and the spec carries a one-line
pointer when its owner next edits it.

| CCR | Change | Where |
|---|---|---|
| CCR-27-1 | Source ids come from a second place: the entry-point group `vector_trading.sources` ([section 4](#4-entry-points-and-discovery)). `Source` gains `contract_revision` and `load(request, cancel)`; the realtime write is `append_bars`. Sources outside the official four leave core for community packages once install by folder works. | [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) sections 1 (D-59), 3, 4.1 |
| CCR-33-8 | No change to the contract. `Connector` revision 2 is an extension contract (section 2.4); a broker package declares `[tool.vth] kind = "connector"` and passes `check_connector`. | [Spec 33](33_LIVE_CONNECTORS.md) section 7 |
| CCR-35-3 | No change to the contract. `ExecutionAlgo` revision 1 is an extension contract (section 2.3); an execution package declares `[tool.vth] kind = "execution"` and passes `check_algo`. | [Spec 35](35_EXECUTION_MODEL.md) section 12 |
| CCR-35-4 | Section 2.3: `ExecutionAlgo` gains the optional `needs_touch`; its revision stays 1. Section 6: `check_algo` lets the official packages `equitysi.twap`, `equitysi.vwap` and `equitysi.best-bid-ask` declare their names. | [Spec 35](35_EXECUTION_MODEL.md) sections 4 and 12 |
| CCR-36-1 | Community packages are named `vth_data_<name>`, `vth_exec_<name>` and `vth_broker_<name>` (distribution `vth-data-<name>` and so on); the group `vector_trading.sources` joins `vector_trading.connectors` and `vector_trading.execution` as a name that stays. | [Spec 36](36_PRODUCT_NAMES.md) section 4 |
| CCR-37-1 | Section 2: the catalog is no longer exactly two rows. The two rows stay valid; any other name is accepted only with `--folder` and a valid `[tool.vth]` manifest. "Unknown name" is refused when neither holds. | [Spec 37](37_PLUGIN_PACKAGES.md) sections 2 and 10 |
| CCR-37-2 | Section 4: `--folder` (URL source only) and `--dry-run`; the pip requirement is `"<name> @ git+<url>@<commit>^0#subdirectory=<folder>"`. | Spec 37 section 4 |
| CCR-37-3 | Section 6 step 3: inspect reads `pyproject.toml` and the file list under `<folder>`; the build rule applies to `<folder>/pyproject.toml`; the whole-commit checks stay. The manifest is read here and printed before pip runs. | Spec 37 sections 6, 7.4 |
| CCR-37-4 | Section 6 step 5: the stage holds exactly the one package the manifest names and its dist-info, never `vector_trading/`. | Spec 37 section 6 |
| CCR-37-5 | Sections 6 step 6 and 8: the check child imports the entry points of the group the `kind` names and runs the conformance function offline; `provides` for `source` lists source ids. | Spec 37 sections 6, 8 |
| CCR-37-6 | Sections 3 and 9: `list` returns every installed distribution that registers one of the three groups plus the two catalog names; `kind` gains `source`, `group` gains `vector_trading.sources`, a git `source` gains `folder`; the change result gains `manifest` and the status `dry_run` (sections 9.1 and 9.2 here). | Spec 37 sections 3, 9 |
| CCR-37-7 | Sections 5, 7 and 12 do not change: terminal only, the same environment rule, the same git settings, the same locking. | Spec 37 |
| CCR-37-8 | Section 1 and a new section 15: `vth plugins js-install`, `js-remove` and `js-list` ([section 8.2](#82-install-update-and-versions) here). | Spec 37 |
| CCR-37-9 | Section 2: the core ships the **default plugin repositories as data** (`vector_trading/data/plugin_sources.default.json`: one for JS plugins and one for Python packages). The code names no repository. A catalog name installs from there without `--folder`. No person, command or file adds a source. | Spec 37 section 2 |
| CCR-37-10 | Section 5: install, update, remove, use and pin **from the default repositories, by name and version**, are allowed from the person's own terminal and from the Plugins page of the web or desktop app on the machine that runs the server, through the two-step API and the guard of [section 16](#16-the-one-click-change-api-ccr-41-5). A free `--url`, `--folder` or `--path` stays terminal-only. | Spec 37 sections 5, 15 |
| CCR-37-11 | Section 12: the outbound sentence of a catalog read and an install from a default repository, **proposed**, not in force until the owner approves its words. | Spec 37 section 12 |
| CCR-37-12 | Section 15: the JS version folder is `<name>/<version>/` with `current.json`; `js-install` gains `--version` and `--allow-yanked`; the commit is no longer the folder name. | Spec 37 section 15 |
| CCR-37-13 | Sections 3, 4 and 6: Python packages have versions. `install <name> [--version V] [--allow-yanked]` from the default repository, `update`, `pin`, `unpin`; `list` items gain `latest`, `update_available`, `pinned`, `yanked`; `pins.json` holds the pins of both kinds. | Spec 37 sections 3, 4, 6 |
| CCR-41-1 | Sections 8.1, 8.4 and the new 8.6: `host_api` is 1 or 2; permissions `system.read` and `usage.read` (host API 2 only, empty `connect`); six methods (`system.sample`, `system.subscribe`, `system.unsubscribe`, `usage.summary`, `usage.subscribe`, `usage.unsubscribe`), the events `system` and `usage`, the error code `UNAVAILABLE`; the `hostRequest` schema has fourteen methods. | this spec, `vth-plugin.schema.json`, `manifest.py` |
| CCR-41-2 | Sections 8.2 and 8.3: the version store, `current.json`, `install.json`, the update, pin, rollback and prune commands, `--accept-changes`, the legacy fallback. | this spec |
| CCR-41-3 | Section 9: `current`, `pinned` and `versions` on `js-list`; the documents of sections 9.5 to 9.7. | this spec |
| CCR-41-4 | Sections 10 and 15: one catalog document for JS plugins and Python packages with a version locator (a `folder` for JS, a `commit` for Python), immutable versions, `latest` computed, yank, the `PluginSource` seam, the shipped list of default sources; the proposed outbound sentence. User-added sources are not allowed. | this spec, `catalog.py` |
| CCR-36-2 | `vth` is a reserved implicit namespace package; a package that is not one of the legacy seven is `vth.community_<owner_>.<slug_>`; core never ships a top-level `vth`. CCR-36-1 stays for the legacy seven. | [Spec 36](36_PRODUCT_NAMES.md) section 4 |
| CCR-37-14 | Sections 2, 3, 4 and 6 step 5: ids `<owner>.<slug>`, the reserved owners and the legacy list, `list` gains `owner`, `slug` and `display`, install by id, the dotted `--folder` rule and name equality, the stage rule for a namespaced package. | [Spec 37](37_PLUGIN_PACKAGES.md) |
| CCR-36-3 | One community repository with one catalog and six kinds; no second repository for JS plugins; a repository name is data, not code. | [Spec 36](36_PRODUCT_NAMES.md) section 4 |
| CCR-37-15 | Sections 2, 3 and 12: one default source; one `vth plugins install <id>` front that dispatches on the kind (`profile` is a copy, `dataset` the download job); `list` shows profile and dataset items; the outbound sentence is unchanged for the catalog and a dataset install uses the source hosts the core already has, named in its recipe. | [Spec 37](37_PLUGIN_PACKAGES.md) |
| CCR-41-5 | Section 16 and the guard of sections 8.2 and 10: the two-step change API `vt.plugins.change.prepare.v1` (catalog, prepare, apply, jobs, pin), its guard, the review, the audit line. | this spec, `vth-plugin.schema.json` |
| CCR-41-6 | Sections 5.3, 8.1 to 8.5, 10, 15 and 16 and the new 8.7: the owner and the ids of both families (`vector_trading/extensions/ids.py`), the JS plugin id `<owner>/<name>` and its store, routes and folder, the catalog fields `owner`, `slug`, `id`, `revision` and `generated_at`, the root `index.json` (`contracts.CATALOG_PATH`), `plugin_id` in the change API and the audit, host API 3 with `broker.read`. | this spec |
| CCR-41-8 | Sections 2.1, 2.2, 5.1, 6, 8.2, 16.1 and 17 (the new 17.5): the official owner `equitysi` in the JS plugin id (a bare name and `vth/<name>` are `equitysi/<name>`, and the store moves a `vth/` folder on its first change); the frame rules of `testing.check_frame` (no null, NaN or infinity, strictly increasing `datetime` per symbol, a trimmed `symbol`, at most 2,000,000 rows) and `testing.to_frame`; `adjusted`, `native` and `languages` in `[tool.vth]`; the community checker `python -m vector_trading.extensions.check` as the conformance suite of an entry, its six steps, its 42 rules (`rules.py`), its fixtures and `ENT-TAG`. No new outbound path: the checker opens no connection. | this spec, `manifest.py`, `testing.py`, `check.py`, `rules.py`, `scan.py` |
| CCR-41-9 | Sections 15.2, 15.4 and 17 (the new 17.6): a JS plugin line's `hosts` may hold the `wss://` origins of its `connect`; section 15.4 describes the raw HTTPS catalog read (PLG-03); the rule `CON-PLUGIN` (a plugin version calls `vth.ui.setStatus` with a valid state), the 43rd rule; the public stage check `vector_trading.services.plugin_stage.check_stage` for the community repository's build. No new outbound path. | this spec, `vth-plugin.schema.json`, `entry.py`, `rules.py`, `check_contract.py`, `plugin_stage.py` |
| CCR-41-10 | Sections 5.1, 10, 12, 14, 15.2, 15.4, 15.5 and 17 (the new 17.7): a native package is never built on the person's machine; the install of the prebuilt wheel a catalog line lists (chosen by its PEP 425 platform tag, read from `raw.githubusercontent.com`, checked by size, SHA-256, file name and the stage rule on its file list, then `pip install --no-deps --no-index`); only the community repository's workflow writes the wheels of a line, at most 15 MB each, for the two newest versions of an entry; the five native rules `NAT-LOCK`, `NAT-DEPS`, `NAT-BUILD`, `HC-BUILDNET` and `HC-NATIVE-NET` (48 rules in all). One new read, on the host the catalog read already uses (CCR-37-16). | this spec, `plugin_wheel.py`, `plugin_packages.py`, `raw_source.py`, `check_native.py`, `check.py`, `rules.py`, `scan.py` |
| CCR-41-11 | Sections 16.3, 16.5 and 16.6: the UI-session credential (a page paired by a one-time code the server writes to its own controlling terminal, a rotated `HttpOnly` `SameSite=Strict` session granted 900 seconds, memory only), the routes `session/pair` and `session/confirm`, their reasons, `ui_session` in `vt.plugins.changes.v1`, the `session` audit step, and click changes of a Python package, a profile and a dataset for a paired session. No new outbound path. | this spec, `plugin_ui_session.py`, `plugin_change_items.py`, `plugin_changes.py`, `plugin_change_rules.py`, `plugins_changes.py` |
| CCR-41-12 | Sections 8.1, 8.4, 8.6, 8.7, 15.2 and the new 8.8: the manifest field `runtime` (`iframe` by default, or `worker`) and its rule with `host_api` and `entry`; host API 4 (`view.render`, `ui.getQuery`, the event `view.event`, the `workerRequest` schema, at most 10 views per second); the view contract `vth.view.v1` (`vth-view.schema.json`, its Python and TypeScript validators and their shared corpus); the runtime gate of `system.read` and `usage.read` (`require_runtime`: the official owner or a worker plugin), `broker.read` official-only until one release after the worker runtime ships (owner decision of 2026-12-16); the closed vocabulary of `market.history` and `market.subscribe`; the catalog `runtime`. No new outbound path. | this spec, [Spec 37](37_PLUGIN_PACKAGES.md) section 15, `manifest.py`, `view.py`, `catalog.py`, `vth-plugin.schema.json`, `vth-view.schema.json`, `protocol.ts`, `viewSchema.ts`, `system_metrics.py`, `js_plugins.py` |
| CCR-41-13 | Section 16 (UX-09d): `changeJob` gains `percent` (0 to 100, null before the first stage, 100 once it succeeded), `log` (the last 200 lines of at most 500 characters: the stage labels, the notices of the install front and the lines of pip as pip writes them) and `cancel` (`open`, `requested`, `closed`), and the state `cancelled`; the route `POST /api/v1/plugins/changes/jobs/{job_id}/cancel` (body `{}`, the guard of a change call, only the job's session) stops a job at its next stage until it reaches `install`, the step that changes what is installed, and removes its stage folder (a dataset's download stops at its next request and writes nothing); once it ended `BUSY` `job_done`, once it is installing `BUSY` `too_late`; a cancelled job's `apply` audit line is `failed` with the reason `cancelled`. A cancel of a Python package waits for the pip step that runs, at most `PIP_TIMEOUT` (900 s). `GET /api/v1/plugins/catalog?kind=connector` lists the broker packages alone, and `vth plugins catalog [--kind]` prints the same listing (`vt.plugins.catalog.v1`). No new outbound path: the lines of pip stay in the server's memory. | this spec, `vth-plugin.schema.json`, `plugin_change_rules.py`, `plugin_changes.py`, `plugin_change_items.py`, `plugin_lines.py`, `plugin_manager.py`, `plugin_datasets.py`, `plugins_changes.py`, `views.py`, `plugins_catalog.py` |
| CCR-41-14 | Section 16.1 (UX11-07, install in place): each `catalogListing` entry gains `adds` (what the install adds to its place's list: the dataset id a dataset installs into, the market id of a built-in or installed profile, the one venue a connector package ships; null when this machine cannot tell without reading a file of the source, or the package ships several venues), `icon` (the installed JS manifest's icon, else the icon of the kind: `puzzle`, `database`, `layers`, `plug`, `sliders`, `grid`) and `restart_pending` (a package installed or updated after the answering process started, or removed while its module is loaded: it loads only after a restart). The rows of `connectors venues` (`GET /api/v1/connectors/venues`, [Spec 33](33_LIVE_CONNECTORS.md) section 15) gain `plugin` (the catalog id of the package that ships the venue's live connector, `equitysi.connectors`; null for a planned venue) and `restart_pending`. `changeReview` gains `distribution`, `imports_as` and `contract_revision`, set for a package and null for a JS plugin, a profile and a dataset. The fields are additive and optional in the schema. No new outbound path: everything is read from this machine, and the catalog is still read from `raw.githubusercontent.com`. | this spec, `vth-plugin.schema.json`, `views.py`, `connector_venues.py`, `plugin_review_facts.py`, `plugin_changes.py` |
| CCR-41-15 | Section 16.1 (BACK-51, owner answer Q7 of 2026-12-19): each `catalogListing` entry gains `installed_from`, how the installed package came onto this machine: the `source` object of its `vt.plugins.list.v1` item ([Spec 37](37_PLUGIN_PACKAGES.md) section 3), `git`, `folder`, `other` or, for a package installed from a catalog wheel, `{kind: "wheel", id, name, version, source, repo, file, sha256}`; null for a JS plugin, a profile, a dataset, a package that is not installed and a package with no `direct_url.json`. The entry's own `source` stays the id of the catalog source. The field is additive and optional in the schema. No new outbound path: it is read from the installed distribution and the wheel record on this machine. | this spec, `vth-plugin.schema.json`, `views.py` |
| CCR-37-16 | Sections 6 and 12: the wheel path of a catalog install or update (select, fetch, verify, stage with `pip install --no-deps --no-index --target`, the stage rule, the check child, install, verify); the one new read, a `GET` of the wheel from `raw.githubusercontent.com`. | [Spec 37](37_PLUGIN_PACKAGES.md) sections 6 and 12 |
| CCR-41-16 | Sections 1.1, 4, 5, 5.1, 5.3, 6, 10, 12, 14, 15.2 to 15.5, 17.3 to 17.5 and the new 15.6 and 17.7 (FINAL-02): **one list of five plugin kinds**, `profile`, `connector`, `dataset`, `execution` and `page` (`contracts.PLUGIN_KINDS`); the former names are read as these (`js` and `plugin` as `page`, `source` and `data` as `dataset`, `broker` and `connectors` as `connector`), and connector ids, source ids, algorithm names and package names stay as they were. Catalog index v2 (`vth.plugin.catalog.v2`, every version in `<kind>/<owner>/<name>/<version>/`, the listing from the front matter of `README.md`), read beside v1. `profile.yaml` v2 (`vth.profile.v1`: the `MarketProfile` setup object of kind `spot`, `stock` or `future`, a markdown description, a change log, optional assets). The wheel path of CCR-41-10 is withdrawn: a plugin is Python only, every package is built from its source, the checker's native rules are replaced by `PY-ONLY` | 2026-12-21 |
| CCR-37-17 | [Spec 37](37_PLUGIN_PACKAGES.md) (FINAL-02): `vth plugins migrate` moves the installed records to the folders of the five kinds and `pins.json` to `vt.plugins.pins.v2`, once and again with the same result; the `kind` of a `vt.plugins.list.v1` item is `connector`, `execution`, `dataset` or `profile`; the catalog listing adds `plugin_kind`, and `wheels` is always empty | 2026-12-21 |
| CCR-41-17 | Sections 2.2, 5, 5.1, 6, 12, 14, 15.5 and 17.5 (FINAL-06): `Source.modes` and `Source.poll_seconds(interval)`, both with defaults, `modes` in `[tool.vth]` of a `dataset`, and the checker rule `CON-POLL`. Additive: a package without them installs and runs as before, and revision 1 stays | 2026-12-22 |
| CCR-41-18 | Sections 5.3, 8.2, 16.1, 16.3 and 17.3 and the new 15.7 (FINAL-5101): **a version is a release: one commit, for all five kinds.** The catalog version 3 (`vth.plugin.catalog.v3`) names the `commit` of every version, with a `folder` only for a release that has a version folder; else the code is in `src/`, and `vth.profile.v2` and `vth.dataset.v2` state the version there. A line may name its `repository` and `former_names`. An unknown `schema` is refused by its name. Installs, updates and listed pictures are read at the release commit; a reviewed change of a version with a commit needs the reviewed line, not the reviewed head. Versions 1 and 2 are read as before | 2026-12-24 |
| CCR-41-20 | Section 17 and the new 17.8 (FINAL-5104): **the checker reads one version, in `src/`.** An entry of any kind has its code in `src/` and one version, the one its manifest states; a folder named like a version is refused (`ENT-VERSION-FOLDER`), and an entry that states a released version must hold the files of that release (`ENT-RELEASED`), read from the local git clone. `check.run` gains `repository` and `place`, the command `--repository` and `--place`; a yanked version is read by the secret scan alone, for every kind. The README front matter may have `repository` and `former_names`, and the pictures of its body have limits. 53 rules | 2026-12-24 |
| CCR-41-21 | Sections 12, 15.4, 15.5, 15.6 and 17.2 (FINAL-5111): **the core reads the `README.md` of an entry and the pictures it names, at the release.** `vt.plugins.entry.v1` gains `version`, `commit` and `readme`, and its route and command take a `version`; `description` is the body of the README and `changelog` the notes of its front matter. The asset route takes the commit of a release and serves the pictures the README of that release names, within limits. A README is returned as text, never as HTML. A file the host does not have is not asked for again for ten minutes. The fields are additive; an entry of a version 1 catalog reads as before | 2026-12-25 |
| CCR-37-21 | [Spec 37](37_PLUGIN_PACKAGES.md) section 12 (FINAL-5111): the read of a README and its pictures at the release commit or on `main`, in the words the owner confirmed | 2026-12-25 |
| CCR-41-23 | Sections 8.2, 8.7, 9, 15.3, 16.1 and the new 8.6.1 (FINAL-5102): **one rule for the names of plugins.** `display_name` in every document of `vth plugins`, `tier` in `vt.plugins.js.list.v1`, `repository` and `former_names` in `catalogListing`. The tier of what is installed follows its recorded source; a typed bare name works when it means one plugin and is refused when it can mean two; a former name or repository address leads to the present one; a page with an `equitysi` id from another address holds no local data as the official owner's; the change API, the entry route and the page routes read no bare name. Dry runs are kept by owner and name. The fields are additive; no new outbound path | 2026-12-25 |
| CCR-41-22 | Section 8.2 (FINAL-5103): **a page from an address is a release too.** Its releases are the tags of the address, its code is in `src/`, its folder may have any name or be the root, and it is updated and rolled back from there. No change of the manifest, the store layout or a JSON field | 2026-12-25 |
| CCR-41-24 | Section 15.6 (FINAL-5118): **the front matter of a `README.md` has a maximum size and a maximum nesting**, 32 000 characters and 5 levels, for the entry checker and for the reader of the catalog alike, checked before the document is composed. The checker refuses a README outside them; the reader shows its body without a change log. A README inside them reads as before; no field changes | 2026-12-26 |
| CCR-41-25 | Section 17.5 (FINAL-5501, [D-148](24_DECISIONS_AND_OPEN_QUESTIONS.md)): the checker rule `CON-OWN-CLIENT`, the 54th: a connector opens no connection, thread or process of its own. A connector whose published version opens one fails the check until its next release | 2026-12-26 |
| CCR-41-26 | Sections 4, 5, 5.1, 17.3 and 17.5 (FINAL-5511): **the official plugins of what core still ships.** `origins` in `[tool.vth]` of a `dataset`; a recipe names any installed source, with the hosts `Source.download_hosts` gives; `HC-NET` counts a direct WebSocket import; an official profile entry with its own file is no built-in entry; a note for a package without a login that does not ship its manifest. Additive: a package without the new fields installs and runs as before, and revision 1 stays | 2026-12-27 |
| CCR-41-27 | Section 17.2 and the new 8.2.1 (FINAL-5115): **the README of an installed plugin is kept with it and shown offline.** `readme.from` of `vt.plugins.entry.v1` gains `installed`; the asset route gains the source `installed`. The git session of an install also reads the `README.md` and at most 12 pictures of the same commit; no new host. Additive: a plugin installed before has no copy and reads its release as before | 2026-12-28 |
| CCR-41-28 | Section 16.1 (FINAL-23): **the review of a removal names the accounts it makes unavailable**, as `vth plugins remove` does. `changeReview` of the remove of a package gains `accounts` and `accounts_error`. Additive: no field changes and nothing is sent for any other change | 2026-12-28 |
| CCR-41-29 | Sections 8.2.1, 15.5 and 15.6 (FINAL-6703): **the page of a plugin says what changed by version and what the version needs.** `vt.plugins.entry.v1` gains `changes` (the notes of the change log, each with its version) and `needs` (the hosts, permissions, credentials and the sentence of the manifest of that version, or null). An install keeps that manifest beside the README. One more read of the raw host: the manifest of a version that this machine has no copy of. Additive: `changelog` stays one text, and a copy that was kept before has no manifest and gives `needs` null | 2026-12-30 |
| CCR-37-25 | [Spec 37](37_PLUGIN_PACKAGES.md) section 12 (FINAL-6703): the read of the manifest of a version this machine has no copy of, one more GET of the raw host, named by issue #1314 | 2026-12-30 |
| CCR-41-30 | Section 15.6 (FINAL-6704): **the page of a dataset recipe says what it downloads.** `vt.plugins.entry.v1` gains `recipe`: the requests of the recipe of that version, its hosts and the limits of a recipe, or null for every other kind and for a recipe that cannot be read here. It comes from the file that `needs` already reads, so nothing more is sent. Additive | 2026-12-30 |
| CCR-41-31 | Sections 16.1 and 16.2 (FINAL-7402): **"widened" names only what is new, for every kind.** The review of a package or a dataset compares with the manifest kept with the installed version (section 15.5) and no longer lists every host and credential. `changeReview` gains `compared`, false when the manifest of the installed version cannot be read: `widened` then lists all, and the page says that vth cannot compare. A new host, permission or credential, and a review without a comparison whose version asks for anything, still need the second checkbox. Additive: one optional field | 2026-12-30 |
| CCR-41-32 | Sections 15.3, 15.4, 15.5 and 16.1 (FINAL-6702): **the marketplace says when a version was released.** The catalog source also reads `releases.json`, the time of every release that the workflow of the repository writes, whenever it reads `index.json`. The times are a map beside the lines (`SourceCatalog.released`), so the fingerprint of a reviewed line does not change; each version of `catalogListing` gains `released_at`, null when the repository does not say. Additive: one optional field, and one more GET to the same host | 2026-12-30 |
| CCR-41-33 | Sections 16.1 and 16.2 (FINAL-6705): **the review of a profile shows its file, and that of a dataset its downloads.** `review.manifest` of a profile gains `path` and `text`, the bytes that `apply` writes, comment line included; a profile whose text would be over the 20 000 bytes of a `profile.yaml` is refused. That of a dataset gains `recipe` (section 15.6) and `symbols`, null when a request names a group. They are in the dry run only, not in the result of a change, and in no audit line. Additive: no field changes, nothing more is sent, and the review asks no data vendor | 2026-12-30 |
| CCR-41-34 | Section 16.1 (FINAL-6706): **the job of a dataset counts its download.** `changeJob` gains `download`, null for every change but the install or update of a dataset, else `{requests_done, requests_total, rows, symbol, symbols, skipped}` from the progress and the result of the download job. The result is the point of no return of a dataset's job: a cancel that arrives once the file is written ends in an install with its record, not in a dataset without one. `vt.plugins.change.v1` keeps its fields. Additive: no new request, and the page reads the job as often as before | 2026-12-30 |
| CCR-41-35 | Section 16.1 (FINAL-6707): **the review of a removal names what stops working.** `changeReview` of a `remove` gains `stops: [{kind, name}]`, sorted by kind, then name, at most 50: `tab` (the title of a page's installed manifest), `connector`, `source` and `execution` (the entry points of the package's distribution, which is not imported), `market` (a profile's `market_id`) or `dataset`. Empty when nothing is found: the removal goes on. Any other review has no such field. `plugin_review_facts.stops_of_removal(settings, kind, plugin_id)` makes it, for a command too. Additive: `accounts` and the audit lines keep their form, and nothing is sent | 2026-12-30 |
| CCR-41-36 | Section 16.1 (FINAL-7403): **the review of a removal also names what this home uses of the plugin.** `stops` gains the kinds `account` (`<connector>:<account>`), `profile` (a market profile that extends it), `download` (a dataset that came from its data source), `follow` (a followed dataset), `alpha`, `strategy`, `bot` (a command of a bot), `schedule` and `unread` (a store or a file that could not be checked, never cut by the limit of 50; more than ten are counted together). Names only: no credential, no path and no text of an error. `plugin_review_facts.uses_of_removal` makes them for the page and for `vth plugins remove` alike, and imports no plugin. Who may ask for a review stays as section 16.3 says. Additive: the kinds before keep their meaning, and nothing is sent | 2026-12-30 |
| CCR-41-37 | Sections 1.1, 3 to 7, 15.7, 16.1, 17.1 and 17.5 and the new 2.5 and 5.4 (FINAL-7602, FINAL-7603): **a chat harness is a plugin.** The sixth kind `harness`, the group `vector_trading.harnesses`, the contract of [Spec 29](29_CHAT_HARNESSES.md) section 10 at revision 1, the table `[tool.vth.harness]`, `check_harness` and the rule `CON-HARNESS`. The catalog version 4: a line of a kind this vth does not know is left out and counted (`left_out` of `catalogListing`), and a fault in a known kind refuses the catalog as before. `stops` of a removal gains `harness`, `agent`, `chat` and `default`. `execution-profile` is a reserved name. The document schema gains only values, the optional `left_out` and the closed table `harness` of a package manifest. Additive: the other five kinds install, list and check as before, a version 1, 2 or 3 catalog reads as before, and nothing more is sent. A person says yes to every install, also after an update of vth | 2026-12-31 |
| CCR-41-38 | Sections 2.5, 3, 5.4 and 6 (FINAL-7621): **a harness plugin lists models and runs turns as the drivers of the core do.** New optional fields of the contract of [Spec 29](29_CHAT_HARNESSES.md) section 10: `Settings.models`, `Answer.conversation`, `Model.is_default`, `models_limit`, `models_file`, `lists_efforts` and `no_models`; `Model.efforts` may be `None`, its new default, with the meaning that an empty tuple had. An empty tuple now says that a model takes none. The table `[tool.vth.harness]` gains the optional `models_file`, which the review shows as a second `reads:` line. A chat's own provider reaches a plugin and its program only in a turn on a model of that provider (`HAR-R3`). `check_harness` also plays saved `lists` and compares `opened` of every turn. The revision stays 1: a field that is optional, and whose default keeps the meaning of a class without it, does not raise one. The plugins and manifests of before load, check and run unchanged | 2026-12-31 |
| CCR-41-39 | Sections 1.1, 8.2.1, 15.6, 15.7, 16.1, 17.1, 17.3, 17.5 and 17.8 (FINAL-7610): **an execution profile is a plugin.** The seventh kind `execution-profile` takes the reserved name: one file, `src/execution-profile.yaml` ([Spec 44](44_EXECUTION_PROFILES.md)), no code, no host and no credential. Its versions are stored side by side and never change; an update adds one and changes no choice; a pin holds one. A line of it is in a catalog of version 4 only. `vt.plugins.entry.v1` gains the key `execution_profile` (`{file, rules}`, or null), always there; `stops` of a removal names the accounts and strategies that follow it, with the kinds of CCR-41-36; the document schema gains only values and that key. Additive: the other six kinds install, list and check as before, every catalog reads as before, and one file of the same host is read as for a market profile | 2026-12-31 |
| CCR-41-40 | Sections 2.3 and 3 (FINAL-7611): **an execution algorithm may be of contract revision 2,** which adds the pure method `next_step` (CCR-35-8). `supported_revisions("execution")` is 1 to 2. The packages and manifests of revision 1 load, check and run unchanged, and the check of a package asks them what it asked before | 2027-01-01 |
| CCR-41-41 | Sections 16.1 and 16.2 (FINAL-7623): **the update of a chat harness names what is new and needs a second yes.** `changeWidened` gains the optional `programs`, `environment` and `reads` (each file with its field, as `~/.codex/config.toml: model`, of `settings` and `models_file`), and `sends`, `{old, new}` when the words on what is sent are others, else null. The lists are empty and `sends` is null for every other kind. An update of a harness with one of them needs the second checkbox, and in the terminal `vth plugins update --accept-changes`, as does one with a new host, permission or credential and one without a comparison; `vth plugins install` over an installed harness stops in the same cases ([Spec 37](37_PLUGIN_PACKAGES.md) section 4.1). Additive: optional fields; an older server sends none of them, and the page then says that vth does not say what is new | 2027-01-01 |
| CCR-41-42 | The new section 1.2 (FINAL-7607): **the core has no chat harness.** The nine drivers are gone, so `harness` is a kind with nothing built in, and the list of what stays in the core is written down and held by a test: the algorithms `market` and `limit`, the market profile `binance_spot`, the data source `synthetic` and the made-up connectors. The contract of a harness package does not change | 2027-01-01 |
| CCR-37-30 | [Spec 37](37_PLUGIN_PACKAGES.md) sections 16.1, 16.5 and 16.6 (FINAL-7607): **a home without a harness says what to run.** The group `chat` is where every harness comes from, and its order decides the harness of a turn that names none; `vth examples setup` offers it in its one question; `vth update install` ends with the line about `vth doctor`; the nine harnesses are in the Docker image and the desktop app. `vt.chat.harnesses.v1` gains `default_harness` and `default_hint` beside `items` ([Spec 29](29_CHAT_HARNESSES.md) section 3.2). Additive: no field changes, and nothing more is sent | 2027-01-01 |
| CCR-37-26 | [Spec 37](37_PLUGIN_PACKAGES.md) section 12 (FINAL-6702): the read of `releases.json`, one more GET of the raw host with each read of the catalog, named by issue #1316 | 2026-12-30 |
| CCR-27-3 | [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 3 and the new 3.1 and 3.2 (FINAL-5511): the official plugin of `binance`, `dnse`, `yahoo` or `tradingview` takes its source id over; `Source.download_hosts`, `StreamError` and `open_socket`; `needs_login` in `vt.sources.list.v1` | 2026-12-27 |
| CCR-07-1 | [Spec 07](07_MARKET_PROFILES.md) (FINAL-5511): an official catalog profile may take the id of a built-in when its name says it; a file vth did not install is never written over | 2026-12-27 |
| CCR-37-22 | [Spec 37](37_PLUGIN_PACKAGES.md) sections 3, 6, 10 and 12 and the new 4.1 (FINAL-5103): **install, update and roll back a plugin of any of the five kinds from an address or a local folder.** A release is a tag `v<version>` and `yanked/v<version>` takes it back; the manifest decides the kind, the name and the version; the address or the folder in it says the owner, and `equitysi` only at EquitySI; the source is recorded for every kind and read again by `update`; a moved tag is refused. The reads of the tags and of the plugin's own files at the typed host are the new outbound data, in the owner's words. Terminal only, as before | 2026-12-25 |
| CCR-37-24 | [Spec 37](37_PLUGIN_PACKAGES.md) sections 3 and 5 and the new 16 (FINAL-5505): **the starter plugins, the ones a home misses and the ones a program includes.** `vth plugins install --starter [group]` and `--missing` (`vt.plugins.install.set.v1`); one message with `details.plugin` for an id whose plugin is not installed; `included` of an item and `starter` of `vt.plugins.list.v1`; plugins at fixed commits in the Docker image and the desktop app. The fields are additive; no new outbound path and no new right | 2026-12-28 |
| CCR-37-23 | [Spec 37](37_PLUGIN_PACKAGES.md) section 3 (FINAL-5102): `display_name` of an item of `vt.plugins.list.v1`; `tier` by the recorded source; a package whose name has no owner has the owner `""` | 2026-12-25 |
| CCR-37-18 | [Spec 37](37_PLUGIN_PACKAGES.md) sections 3.1, 4, 6, 10 and 12 (FINAL-5101): a commit must be on a branch or a tag of its repository, also when the host serves it (`git for-each-ref --contains`); the files of an install are read at the release commit the catalog names; `--folder` takes an entry folder without a version; the refusal of a release that states another version | 2026-12-24 |
| CCR-27-2 | [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) sections 3, 4.1 and the new 4.2 (FINAL-06): `modes` and `poll_seconds` of a source, the follow list, its supervisor in `vth serve`, `vth data follow`, `vth data unfollow` and `vt.data.follow.v1`; a pushed feed loads the bars it missed before every connection | 2026-12-22 |
| CCR-41-7 | Sections 7, 15 and 16 and the new 17: one community repository and one catalog with the kinds `js`, `source`, `execution`, `connector`, `profile` and `dataset` (`bot-template` reserved); no `family`; `tier` derived from the owner; the entry fields and the repo-relative assets of a catalog line; the `built_in` locator of a profile; one default source with no `kind`; the entry template and the validator rules (`entry.py`); `kind` in the change API gains `profile` and `dataset`. | this spec, `catalog.py`, `entry.py`, `contracts.py`, `plugin_sources.default.json` |

## 12. Tests

`tests/python/test_extensions_contracts.py`:

* The types are the sources' own; the fields of `DownloadRequest`, `Chunk`, `Bar` and `StreamBar`;
  the three groups equal the ones core reads; the revision ranges equal the constants.
* `Source.load`: the dataset format, the later of two bars wins, forming and placeholder bars are
  dropped, scale and default scale, the cancel token, a naive `end`, an override.
* `append_bars`: upsert with the new bar winning, an identical update is 0, nothing before the first
  bar, nothing after `now`, the dataset lock, a missing dataset.
* `parse_package_manifest`: the good manifest and one case per rule of section 5.1.
* `parse_js_manifest` and the JSON Schema agree on a table of valid and invalid manifests, including
  `host_api` 1 and 2, the two local-data permissions and the empty-`connect` rule; every host API
  message of sections 8.4, 8.6 and 8.7 is valid or invalid as stated; no method places an order; the
  nineteen methods of the schema are the nineteen of this spec.
* `tests/python/test_js_plugins_runtime.py` (CCR-41-12): the runtime rule of the manifest, in the
  parser and the schema, at install and when the folder is read; the 1 MB worker entry; the catalog
  `runtime`; the runtime gate and the attacker probes (a `runtime` claimed in a header, the query or
  the body, two versions of one plugin, look-alikes of `equitysi`, a linked or missing manifest);
  the closed vocabulary with no outbound request and no name resolved.
  `tests/python/test_view_schema.py` and `web/src/plugins/viewSchema.test.ts`: the shared corpus
  of `vth.view.v1` in both languages; `web/src/plugins/protocol.test.ts`: host API 4 on the wire.
* The documents of the change API (section 16): every field and refusal of `changePrepareRequest`,
  `changePrepareResponse`, `changeApplyRequest`, `changeJob`, `changePinRequest`, `changeRefusal`,
  `catalogListing` and `auditLine` is valid or invalid as stated, and no request can carry a URL or
  a path.
* `tests/python/test_entry_template.py` (CCR-41-7): a 1280x720 WebP, PNG and JPEG pass; an SVG, an
  animated WebP, an APNG, a PNG renamed `.webp`, a 1281x720 file and a cover over 300 KB are refused;
  every rule of `entry.json`, the text files, the profile and the dataset recipe (section 17).
* `tests/python/test_plugin_catalog.py`: `parse_catalog` reads a good JS and a good Python catalog,
  a profile, a built-in profile and a dataset, refuses a `tier` that disagrees with the owner and a
  built-in profile with a `folder`, reads the seven legacy packages and `yahoo-chart`, and refuses a yanked `latest`, a `latest` that is not the highest release, a missing folder, a
  folder whose manifest names another plugin or version, a Python version with both or neither of
  `folder` and `commit`, a Python `commit` that is not 40 hex, and every other rule of section
  15.2; the JSON Schema agrees on the structure; `parse_source_list` reads the shipped list and
  refuses a URL that is not `https://`; a fake source satisfies `PluginSource`.
* `check_source` on the built-in `binance` source (static, and with a mock transport), on every
  built-in source, and on broken sources; `check_algo` on an iceberg algorithm and broken ones;
  `check_connector` on the fake connectors and broken ones; no check opens a socket.
* This spec and the constants of section 9 agree.
* `tests/python/test_package_manifest_fields.py` (CCR-41-8, CCR-41-16): `adjusted` is read,
  written by `to_dict` only when declared, and refused when it breaks a rule of section 5.1;
  `native` and `languages` are refused, and the checker adds `PY-ONLY`.
* `tests/python/test_check_rules.py` and `tests/python/test_check_types.py` (CCR-41-8): every rule
  of `rules.py` has a failing and a passing fixture and the failing one trips only that rule; each
  entry type, `--static`, `--base`, the exit codes, the redaction of a secret, the allow-list, and
  `check_frame` and `to_frame` on good and broken frames.
* `tests/python/test_extensions_contracts.py` (CCR-41-17): `modes` read, refused and written by
  `to_dict` only when declared; the pace of a poll and its bounds; every way `CON-POLL` fails.
* `web/e2e/plugins-network.spec.ts` (PLG-38, PLG-44): every path of section 8.6, tried in Chromium
  and Firefox through the real host and the real frame, against a UDP and a TCP listener on
  127.0.0.1, each beside a control page with no policy, then again with a name made of data that
  the browser's own record (Chromium's network log, Firefox's resolver log) must never name; the
  open paths are marked as expected to fail. `web/src/plugins/document.test.ts` and
  `sha256.test.ts`: the guard, the hash policy, the DNS prefetch setting and the hash.
* `tests/python/test_plugin_stage.py` (CCR-41-9): `check_stage` passes a good namespaced stage
  through the stage rule and the check child, and refuses an extra entry, an entry point the child
  cannot load, a normalized name over a namespaced stage and an unknown kind.
* `tests/python/test_plugin_readme.py` (CCR-41-21): the README of a version 2 and a version 3 entry,
  at a commit and on `main`, with the exact paths and headers; every refusal of a README and of a
  picture; hostile front matter; the change log and the first 12 pictures; `missing`, `offline` with
  and without a copy; a second read at a commit sends nothing, and a `404` is not asked again within
  ten minutes.
* CCR-41-37: `tests/python/test_plugin_catalog_v4.py`, an unknown kind left out and counted beside a
  known kind with a fault, which refuses; `tests/python/test_plugin_harness_kind.py`, the install, the
  review, the removal and the refusals of a harness package; `tests/python/test_check_rules.py`, the
  fixtures of `CON-HARNESS`; `tests/python/test_extensions_contracts.py`, real documents against the schema.
* CCR-41-38: `tests/python/test_harness_models.py`, the list, its mark, efforts and reasons, and what is read
  of a file; `tests/python/test_harness_as_today.py`, small classes against the saved turns and lists of the
  core's drivers; `tests/python/test_harness_contract.py`, a class without the new fields.
* CCR-41-39: `tests/python/test_plugin_exec_profiles.py`, the install, the versions side by side, the pin, the update
  and the removal of an execution profile; `tests/python/test_plugin_entry_facts.py`, the key `execution_profile`;
  `tests/python/test_check_rules.py`, the fixture of its file under `MAN-PARSE`.
* CCR-41-41: `tests/python/test_plugin_review_widened.py`, each thing that is new, less, another order, no
  comparison and the other kinds; `tests/python/test_plugin_changes_paired.py`, the review and the install from the
  page; `tests/cli/test_plugins.py`, the stop in the terminal; `tests/logic/test_widened_rules.py`, `WID-R1` to `WID-R4`.
* `tests/python/test_plugin_catalog.py` (CCR-41-16): a v2 index of the five kinds, a v1 and a
  v2 index read alike, a v2 built-in profile, and one refusal per rule of section 15.6; a v1 line's
  `wheels` read as nothing. `tests/python/test_plugin_profiles.py`: a v2 `profile.yaml` of each
  kind (a futures profile with its margin, price step and lot), the `overnight` keys refused as
  unknown, an asset the file does not name refused. `tests/python/test_check_rules.py`: the
  `PY-ONLY` fixtures. `tests/python/test_plugin_migrate.py` ([Spec 37](37_PLUGIN_PACKAGES.md)):
  records and pins moved, a second run changes nothing, the same ids listed under the new kinds.

## 13. Checklist

- [ ] `import vector_trading.extensions.contracts` and `testing` work with no network.
- [ ] `ExecutionAlgo` and `Connector` are unchanged; no file of `connectors/` or `execution/` changed.
- [ ] `append_bars` upserts, drops open and early bars, and writes under the dataset lock.
- [ ] `check_source`, `check_algo` and `check_connector` accept the built-ins and refuse a broken class with every problem listed.
- [ ] The JSON Schema and the Python parser agree on the JS manifest.
- [ ] The JS host API has no method that orders, reads an account or reaches the gateway.
- [ ] A manifest with `system.read` or `usage.read` has no `connect` and declares `host_api` 2 or later; a plugin that declares 1 sees no local-data method.
- [ ] `runtime`, `host_api` and the entry agree (`iframe`: `.html`, 1 to 3; `worker`: `.js`, 4); the gate reads the installed manifest, never the request.
- [ ] Python and TypeScript give the same rules on the whole `vth.view.v1` corpus.
- [ ] The plugin's frame reaches no listener by WebRTC, a child frame, a worker, a script address or a navigation request (`plugins-network.spec.ts`).
- [ ] `parse_catalog` refuses a yanked `latest`, a `latest` that is not the highest release and a missing folder.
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
| PLG-01 | CCRs of sections 8, 9, 10, 15 and 16, `host_api` 2 in the manifest and the schema, `catalog.py` | COM-05 | built |
| PLG-02 | The version store: `<name>/<version>/`, `current.json`, `js-update`, `js-use`, `js-pin`, `js-unpin`, `js-prune`, the `--accept-changes` diff, the legacy fallback, `js-list` fields | PLG-01 | built |
| PLG-03 | `PluginSource`, the `github` source for both families, the default source data, `source list`, `js-install --version`, `js-versions`, `js-outdated`, `GET /api/v1/plugins/catalog` | PLG-01, PLG-02 | built |
| PLG-04 | Host API 2: the sampler, the usage summary, the routes, the host page and the shim | PLG-01 | built |
| PLG-38 | Close WebRTC and navigation in the plugin's frame: the guard, the hash policy, `frame-src 'none'` on the app page, the browser harness (section 8.6) | PLG-04 | built |
| PLG-44 | The names the plugin's frame can make a browser resolve: the pass of names in the harness, DNS prefetch off in the frame, every page-side option tried (section 8.6); the official-only limit kept | PLG-38 | built |
| PLG-27 | Catalog kinds `profile` and `dataset`, `tier`, the entry template and image checks (`entry.py`), the `built_in` locator, no `family`, one default source; the specs of CCR-41-7 | PLG-16 | built |
| PLG-33 | The community checker (`check.py`, `check_syntax.py`, `check_contract.py`, `rules.py`, `scan.py`, `check_fixtures/`), `check_frame` and `to_frame`; the specs of CCR-41-8 | PLG-27 | built |
| PLG-35 | The official owner `equitysi` in `ids.py` and the `vth/` store alias | PLG-16 | built |
| PLG-36 | The prebuilt-wheel install (`plugin_wheel.py`, `RawSource.fetch_wheel`) and the native rules of the checker (`check_native.py`); the specs of CCR-41-10 and CCR-37-16 | PLG-33 | withdrawn by FINAL-02 |
| FINAL-02 | The five plugin kinds, catalog index v2, `profile.yaml` v2, the Python-only rule, `vth plugins migrate`; the specs of CCR-41-16 and CCR-37-17 | PLG-36 | built |
| FINAL-06 | Dataset modes: `modes`, `poll_seconds`, `CON-POLL`; the follow list and its supervisor ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 4.2) | FINAL-02 | built |
| PLG-12 | The catalog `index.json` of the Python community repository, `0.1.0` for each package, and its CI | PLG-01 | not built |
| PLG-13 | Package versions in core: `install --version`, `update`, `pin`, `list` fields, `pins.json`, the yank rule | PLG-01, PLG-12 | built |
| PLG-14 | The change API of section 16: prepare, apply, jobs, pin, the guard, the audit line | PLG-02, PLG-03, PLG-13 | built |
| PLG-15 | The Plugins page: install, remove, version choice, review, update, roll back, pin | PLG-14 | built |

## 15. The plugin catalog and sources (CCR-41-4)

> Added by CCR-41-4, rewritten by CCR-41-7. `catalog.py` (the types, `parse_catalog`),
> `contracts.py` (`parse_source_list`, `PluginSource`, the kinds) and `entry.py` (the entry template,
> section 17) are built (PLG-01, PLG-16, PLG-27) with the shipped list
> `vector_trading/data/plugin_sources.default.json`; the `github` source reads the catalog over raw
> HTTPS and stages the files of an install with git (PLG-03, section 15.4).

An entry (a JS plugin, a Python package, a market profile or a dataset recipe) has released
versions and one of them is `latest`. **One catalog document, `vth.plugin.catalog.v1`, lists every
entry** of the community repository, each with a **kind**: `js`, `source`, `execution`,
`connector`, `profile` or `dataset` (`contracts.CATALOG_KINDS`; `bot-template` is reserved and
refused). There is no `family`: the parser no longer splits a catalog into JS plugins and
packages. A **source** publishes a catalog. The core installer takes only a folder of plain files
from a copy kind (`js`, `profile`, `dataset`), or a `url`, a `folder` and a `commit` from a
package kind, so a later service is another entry of the shipped list and needs no change of the
installer.

### 15.1 Versions in a repository

```text
community repository/
  index.json                           the one catalog, at the repository root
  plugins/equitysi/yahoo-chart/1.0.0/       vth-plugin.json  index.html  main.js  style.css
  plugins/kimnt93/yahoo/1.2.0/
  profiles/kimnt93/my-spot/1.0.0/      profile.yaml
  datasets/equitysi/vn30-1d/1.0.0/          dataset.json
  execution/kimnt93.ppo/  broker/connectors/  data/okx/ ...   the packages, each with its own pyproject.toml
```

Each entry folder (`plugins/<owner>/<name>`, `profiles/<owner>/<name>`, `datasets/<owner>/<name>`,
`<kind folder>/<owner>.<slug>`) also holds the files of the entry template (section 17).

> Changed by CCR-41-6 and CCR-41-7. The community repository keeps
> **`index.json` at the repository root**, one name and one schema, `vth.plugin.catalog.v1`; `contracts.CATALOG_PATH` is that one
> constant.
> A JS version folder is `plugins/<owner>/<name>/<version>`. A catalog written before owners
> (`plugins/<name>/<version>` and no `owner`) is read as owner `equitysi` for one release. The catalog
> is written by a generator, never by hand: a pull request may change `index.json` only to flip a
> `yanked` flag, and a stale or hand-edited file is a failed build of the repository.

* **Copy kinds** (`js`, `profile`, `dataset`): one folder per released version, **immutable once on the default branch**: a released
  folder is never edited. Marking a release `latest` is adding its folder and its catalog line in
  one commit; there is no pointer to move.
* **Packages** (`source`, `execution`, `connector`): a package keeps its one folder. Releasing a version is bumping `[project].version`
  in its `pyproject.toml`, merging, and adding one catalog line `{"version", "commit"}` in the next
  commit, where `commit` is the merge commit that holds that version. A package is built by pip
  from its folder at a commit (Spec 37 section 6), so a copy of the folder per version would only
  duplicate source and tests. A catalog line is never edited except `yanked`.
* **A bad release is yanked, never deleted**, so an older version stays reachable for a rollback.

### 15.2 The catalog document

```json
{"schema": "vth.plugin.catalog.v1", "plugins": [
  {"name": "yahoo-chart", "title": "Yahoo chart", "latest": "1.1.0", "versions": [
    {"version": "1.0.0", "folder": "plugins/yahoo-chart/1.0.0", "yanked": false},
    {"version": "1.1.0", "folder": "plugins/yahoo-chart/1.1.0", "yanked": false}]}]}
```

```json
{"schema": "vth.plugin.catalog.v1", "plugins": [
  {"name": "vector-trading-exec", "kind": "execution", "folder": "execution/exec",
   "title": "Exec algorithms", "latest": "0.1.0", "versions": [
    {"version": "0.1.0", "commit": "0123456789abcdef0123456789abcdef01234567", "yanked": false}]}]}
```

> Changed by CCR-41-6. A plugin line may carry `owner`, `id` and (Python) `slug`, and the document
> may carry `revision` (an integer that rises by one at every regeneration) and `generated_at`
> (UTC, `YYYY-MM-DDTHH:MM:SSZ`):
>
> ```json
> {"schema": "vth.plugin.catalog.v1", "revision": 42, "generated_at": "2026-12-14T09:30:00Z", "plugins": [
>   {"id": "kimnt93/yahoo", "owner": "kimnt93", "name": "yahoo", "title": "Yahoo chart", "latest": "1.2.0",
>    "versions": [{"version": "1.2.0", "folder": "plugins/kimnt93/yahoo/1.2.0", "yanked": false}]},
>   {"id": "kimnt93.ppo", "owner": "kimnt93", "slug": "ppo", "name": "kimnt93.ppo", "title": "PPO",
>    "kind": "execution", "folder": "execution/kimnt93.ppo", "latest": "0.2.0",
>    "versions": [{"version": "0.2.0", "commit": "0123456789abcdef0123456789abcdef01234567", "yanked": false}]}]}
> ```
>
> `owner` absent means owner `equitysi` with the name rules above, and `revision` and `generated_at` are
> optional for one release, so the merged catalogs stay valid; after the migration they are
> required. `id` is derived (JS `<owner>/<name>`, Python `<owner>.<slug>`), written by the
> generator and checked by the parser. The rules of an owner, a slug and an id are those of
> section 5.3. A newer `revision` than the cached one is the only catalog a source accepts; a lower
> one is refused as a rollback.

> Changed by CCR-41-7. A line of any kind may carry **`tier`** and the **entry fields**; a profile
> or a dataset is a copy kind with an owner; a built-in profile has a `built_in` locator:
>
> ```json
> {"id": "equitysi/binance-spot", "owner": "equitysi", "name": "binance-spot", "title": "Binance spot", "kind": "profile",
>  "tier": "official", "latest": "1.0.0", "versions": [{"version": "1.0.0", "built_in": "binance_spot", "yanked": false}],
>  "summary": "Binance spot with the default fee tier, long only.", "tags": ["binance", "spot", "crypto"],
>  "license": "Proprietary", "support_url": "https://example.test/issues",
>  "cover": {"path": "profiles/equitysi/binance-spot/assets/cover.webp", "sha256": "<64 hex>", "bytes": 120345},
>  "screenshots": [{"path": "profiles/equitysi/binance-spot/assets/shot-1.webp", "sha256": "<64 hex>", "bytes": 90211,
>                   "alt": "The profile's fees and trading hours in the Profiles page"},
>                  {"path": "profiles/equitysi/binance-spot/assets/shot-2.webp", "sha256": "<64 hex>", "bytes": 88120,
>                   "alt": "A backtest report that names the profile"}],
>  "hosts": [], "permissions": []}
> ```
>
> The **`tier`** is derived: `official` exactly when `owner` is `equitysi` (`ids.MAINTAINER_OWNER`), else `community`. It is never
> a field an author sets, and the parser refuses a line whose `tier` disagrees with its owner. The
> page shows Official or Community and a kind chip (Plugin for `js`, Data for `source`, Execution,
> Broker for `connector`, Profile, Dataset). Only the maintainers can add a path under `equitysi`
> (repository rule). The entry fields come from `entry.json` (section 17) and are checked by
> `entry.parse_listing`; every path is **repo-relative** and a file of the entry's own `assets/`
> folder, never a URL. The whole file stays under the parser's 1 MB cap.

> Changed by CCR-41-12. A JS plugin line may carry **`runtime`**, `iframe` (the default when absent)
> or `worker`. The generator writes it from the manifest of the `latest` version, and the parser refuses
> a value that disagrees with that manifest, and the field on a line of another kind. A reader that
> does not know `runtime` refuses the line (unknown keys are refused), so the generator writes it only
> once the readers in use know it; a catalog that holds a worker plugin is unreadable by such a
> reader in any case, since its manifest is.

`catalog.parse_catalog(text, *, source_id, revision, manifest_of=None)` is the parser, and the CI of
the repository enforces the same rules. A catalog that breaks a rule is refused whole with a
`ConfigError` that names the plugin and the rule. For a `js` entry, `manifest_of(folder)` is
required and gives the `vth-plugin.json` text of a folder at that revision, or `None` when the
folder is missing, so the parser opens no file or network itself. The files of a profile or dataset
version and the commits of a package are checked by the CI (`entry.check_entry`, and the rule that
at each `commit` the folder's `pyproject.toml` has that name and version and that every catalog
commit is reachable from the default branch).

| Rule | |
|---|---|
| kind (CCR-41-7) | one of `js`, `source`, `execution`, `connector`, `profile`, `dataset`; absent means `js`. `bot-template` is reserved and refused. A package kind needs `kind`, as before. There is **no `family`** |
| owner (CCR-41-6) | optional for a JS entry and for the seven legacy packages (absent is `equitysi` with the old name rules); **required** for a `profile` and a `dataset`. With an owner: a copy-kind `name` is the entry name (the JS name rule of section 8.1) and the folder of a version is `<plugins\|profiles\|datasets>/<owner>/<name>/<version>`; a package has `slug` too, `name` is `<owner>.<slug>` (the legacy seven keep their name, folder and kind and give their folder name as slug) and `folder` is `<kind folder>/<name>`. Two package names with one PEP 503 form are refused. `id` and the top-level `revision` and `generated_at` are optional |
| tier (CCR-41-7) | optional, derived: `official` when the owner is `equitysi`, else `community`; a line whose `tier` disagrees is refused |
| ids | `id` is unique, and so is the display form `<owner>/<slug>`: a plugin and a package cannot share `kimnt93/ppo`, so `vth plugins install kimnt93/ppo` names one entry of one kind |
| keys | `schema` and `plugins`. A copy-kind line has `name`, `title`, `latest`, `versions` (`kind` too for `profile` and `dataset`); a package line has `name`, `title`, `kind`, `folder`, `latest`, `versions`; both may add `owner`, `id`, `tier`, the entry fields and (a package) `slug`. A `js`, `dataset` version has `version`, `folder` and optionally `yanked`; a `profile` version has `version` and `folder` or `built_in`, and optionally `yanked`; a package version has `version`, `commit` and optionally `yanked`. Any other key, and any repeated key, is refused |
| entry fields (CCR-41-7) | `summary`, `tags`, `license`, `support_url`, `cover`, `screenshots` come together or not at all (a catalog written before the template still reads; the generator and the CI of the repository require them); `hosts` and `permissions` are optional advisory copies of the latest version's manifest: `hosts` holds `https://` URLs, and on a JS plugin line also the `wss://` origins of its `connect` (PLG-39). Their rules are those of section 17.1 and `entry.parse_listing` |
| wheels (CCR-41-7) | **read as nothing since CCR-41-16**: a version 1 package line may still list them, the parser accepts and drops the list, and no wheel is fetched. The record: optional, a package line only: a list of at most 16 `{file, platform, sha256, bytes}`, the prebuilt wheels the repository's workflow wrote. `file` is `wheels/<id>/<version>/<name>.whl` for a released `version` of the entry (`<id>` is `<owner>.<slug>`); `platform` is 1 to 64 characters of `[A-Za-z0-9_.-]`; `sha256` is 64 lower-case hex characters; `bytes` is at most 15 MB. A file, and a platform of one version, appear once. The parser only reads the list; fetching a wheel and the stage rule on its file list are the installer's (CCR-41-10, [Spec 37](37_PLUGIN_PACKAGES.md) section 6). Only the community repository's workflow commits a file under `wheels/` (a pull request that changes one is refused) and writes this list. `platform` is the file's PEP 425 platform tag (`manylinux_2_28_x86_64`, `manylinux_2_28_aarch64`, `macosx_11_0_arm64`, `win_amd64`; `any` for a pure wheel), and the file name carries that tag, the distribution `<owner>_<slug>` and the version. The repository keeps the wheels of the **two newest versions** of an entry, so an older version lists none |
| size | the text is at most 1 MB; at most 200 plugins and 200 versions per plugin |
| `name` | JS, profile and dataset: as in section 8.1. Package: the PEP 503 name, `^[a-z0-9]+(-[a-z0-9]+)*$`, at most 64. Unique in the catalog. `title`: one line, 1 to 80 characters |
| `kind` (package) | `source`, `execution` or `connector`; `folder` is `data/<name>`, `execution/<name>` or `broker/<name>` to match, by the folder rule of section 7 |
| `version` | `major.minor.patch` with an optional `-prerelease`, unique per plugin. Order is semver precedence |
| locator | **Copy kinds: a `folder`, exactly `<plugins\|profiles\|datasets>/<owner>/<name>/<version>`** (`plugins/<name>/<version>` for a JS entry with no `owner`); for a JS entry it exists at the revision and its `vth-plugin.json` is valid and has the same `name` and `version`. **A built-in profile** (owner `equitysi` only) has **one** version with `built_in`, the `market_id` of a profile that ships with the core (`^[a-z0-9_]{1,48}$`), and **no `folder`**: a line with both is refused, and the CI refuses a `profile.yaml` in its folder so a copy cannot drift from the core. **Packages: a `commit`, 40 lower-case hex characters, and never a `folder`**; two versions never name one commit. A package version with both a `folder` and a `commit`, or with neither, is refused. A yanked version's locator must be valid too |
| `latest` | one of the versions, **not yanked**, and **the highest version that is neither a prerelease nor yanked**: it is computed, never chosen. A plugin with no such version is refused, except a plugin whose every version is yanked: its `latest` is its highest version, which installs only when named with `--allow-yanked` |
| runtime (CCR-41-12) | optional, a `js` line only: `iframe` or `worker`, absent means `iframe`; it equals the `runtime` of the manifest of `latest` |
| yank | `"yanked": true` keeps the version installable when it is named and hides it from `latest`; an installed yanked version shows a warning |

### 15.3 `PluginSource`

```python
@dataclass(frozen=True)
class CatalogVersion: version: str; folder: str | None; commit: str | None; yanked: bool; built_in: str | None = None
@dataclass(frozen=True)
class CatalogEntry:  # + properties id, display, tier, label, built_in, plugin_kind, package
    name: str; title: str; kind: str; folder: str | None; latest: str; versions: tuple[CatalogVersion, ...]
    owner: str = "equitysi"; slug: str = ""; listing: Listing | None = None
@dataclass(frozen=True)
class Catalog: source_id: str; revision: str; plugins: tuple[CatalogEntry, ...]; serial: int | None; generated_at: str | None
@dataclass(frozen=True)
class Staged: path: Path; revision: str

class PluginSource(Protocol):
    id: str            # ^[a-z0-9-]+$, such as "github"
    url: str           # the https repository
    hosts: tuple[str, ...]   # what the source connects to, shown to the person
    sends: str         # one sentence on what leaves the machine, shown in the review
    def catalog(self) -> Catalog: ...      # read-only, no side effect
    def stage(self, name: str, version: str, revision: str, into: Path) -> Staged: ...
```

`Catalog.find` takes a name by the rule of section 8.6.1 over its own lines (CCR-41-23): the id
(`kimnt93/yahoo`, `kimnt93.ppo`), the display form, a package's distribution name, or a bare name that
one line has. `PluginSource` and `Staged` live in
`contracts.py` and are re-exported by `catalog.py`.

`SourceCatalog`, the read-only catalog a built source gives (`plugin_sources/base.py`), also has
`released` (CCR-41-32): `{id: {version: time}}` in UTC, of what the source knows. It is no field of
a version: `CatalogVersion` and the fingerprint of a reviewed line are the same with and without it.

`revision` is a commit SHA or any opaque pin: everything of one install is read at the revision of
its catalog, so the install is reproducible and pins the commit as Spec 37 requires. For a copy kind
the installer takes `Staged.path`, runs the install checks of section 8.2 (the manifest,
the extension allow-list, no symbolic link or submodule, 5 MB), copies the files to
`<name>/<version>/` and writes `install.json`; it reads nothing else of a source. A package kind
never stages: pip builds the package from `url`, the entry's `folder` and the version's `commit`
under the steps of [Spec 37](37_PLUGIN_PACKAGES.md) section 6. The only source built is `github`
(the catalog over raw HTTPS, the files of an install over git, section 15.4); a later service is
another `PluginSource` added to the shipped list by a Spec 37 CCR and a release. **There is no entry-point group for sources**: nothing a person installs can
register one.

### 15.4 The shipped list of default sources

The default repositories are **data, not code**: `vector_trading/data/plugin_sources.default.json`,
read by `catalog.parse_source_list`:

```json
[{"id": "github", "url": "https://github.com/<owner>/<community repository>", "title": "Community"}]
```

> Changed by CCR-41-7. One entry: the community repository, the only default source. The `kind` key
> of a source line is dropped and refused. The shipped file holds that one line: id `github`, the URL
> of the community repository and the title "EquitySI community".

`id` is unique; `url` follows the URL rule of Spec 37 section 4 (`https://`, no user,
password, query, fragment or dot segment). The file ships with the release; **no command, route
or file edits it at run time, and there is no user sources file**, so no program that can write a
file can point the page at its own repository. No screen lists a pending, unreviewed or
user-added repository. `vth plugins source list` prints the list and is read-only; there is no
`source add` and no `source remove`.

The `github` source reads the **catalog over raw HTTPS** (PLG-03, `plugin_sources/raw_http.py`
and `raw_source.py`): one HTTPS `GET` of `/<owner>/<repository>/main/index.json` from
`raw.githubusercontent.com`, and the same `GET` of the repository-relative entry texts, images and
asset paths that file lists (CCR-41-16: no wheel is read), of an entry's `README.md` and of the
pictures it names (section 15.6; at the commit of a release the commit takes the place of `main`).
`raw_path` derives the path from the shipped
`https://github.com/<owner>/<repository>` URL of the source entry; a source on any other host is
refused, and no repository URL is written in the code. A request sends the request line, `Host`,
`User-Agent`, `Accept-Encoding`, `Connection` and, when a copy is cached, `If-None-Match` with its
ETag (a `304` costs no body): no cookie, credential or identifier of the machine, the person or the
installed items. TLS is verified, the host is pinned and a redirect is refused, never followed. The
caps are 1 MB for the catalog and 1 MB for `releases.json`, 400 KB for an image, 128 KB (128 000 bytes) for a `README.md` and
20 KB for any other text, with a 10 s timeout per request. The copy and its ETag are kept in the plugins cache folder
(`~/.vector-trading/plugins/cache`); a copy checked less than 10 minutes ago is used without a
request, a source reads its catalog at most once a minute, and when the host cannot be read the last
good copy is served **marked offline**; a catalog whose `revision` is lower than the copy's is
refused. A file read at a commit is kept under a key made from the commit and the path, is asked for
without an ETag and is never asked for again; a file read on `main` follows the ten minutes and the
ETag of the catalog. A `404` of a file is remembered for 10 minutes, but for an image the catalog
lists with its SHA-256. `raw` serves `main` through a cache of a few minutes, so a hash that does not match a
listed asset means "try again", never trust. **No git command reads the catalog**, and
`vth plugins list` reads only the local copy. **git over https to `github.com`** runs only to stage
the files of an install, anonymously, under the settings and the environment rule of
[Spec 37](37_PLUGIN_PACKAGES.md) section 7 (no redirect, no LFS, no bundle URI,
`GIT_TERMINAL_PROMPT=0`): it reads the head commit of the default branch, then a blobless
no-checkout clone and `cat-file` of a JS version folder, a `profile.yaml` or a `dataset.json` at
that commit. The source names the hosts `raw.githubusercontent.com` and `github.com` and **no
repository**.

**When a version was released (CCR-41-32).** `releases.json`, at the root of the repository, is
written by its workflow: `{"schema": "vth.plugin.releases.v1", "released": {"<id>": {"<version>":
"YYYY-MM-DDTHH:MM:SSZ"}}}`. A built-in profile has no entry. Each read of `index.json` that the host
answers, also with a `304`, is followed by one `GET` of this file with its own ETag
(`plugin_sources/release_times.py`). It never fails a read of the catalog: a file that is missing, is
over the cap, is no JSON or has another `schema` gives no times, and a value that is no such time is
left out alone. When the host does not answer for this file, the times of the last read stay.

### 15.5 What a catalog read and an install send

A catalog read sends one HTTPS `GET` to `raw.githubusercontent.com` for the path of the default
repository's `index.json` (the path, the ETag of the copy, vth's fixed User-Agent and the machine's
IP address), and one more to the same host for the path of its `releases.json`, with the same
headers (CCR-41-32, [Spec 37](37_PLUGIN_PACKAGES.md) section 12, CCR-37-26). When a person opens a plugin's detail page or runs `vth plugins entry`, the same `GET`
to the same host reads that plugin's `README.md` and the pictures it names, at the release commit or
on `main` ([Spec 37](37_PLUGIN_PACKAGES.md) section 12, CCR-37-21); at a commit it carries no ETag.
One `GET` more reads the manifest of that version (section 15.6, CCR-41-29, CCR-37-25):
`vth-plugin.json`, `dataset.json` or `pyproject.toml`, and nothing for a profile. It is sent only
when this machine has no copy of that version, so not for an installed one that was kept (section
8.2.1), and carries the path and the standard headers: nothing about the machine, the person or the
installed plugins. An install adds anonymous git smart-HTTP requests to `github.com` for the same
repository to stage its files; for a Python package it adds what [Spec 37](37_PLUGIN_PACKAGES.md)
section 12 already allows for a build, and for a dataset the download job to the hosts of section
17.3. No wheel is read (CCR-41-16). It sends nothing about the machine, the installed plugins, the
usage or the datasets. It runs only on a command, on the Plugins page's own request or on a click;
the catalog is never polled in the background and nothing of this section runs at start-up. Spec 37
section 12 holds the same rule.

The one background polling is of **followed datasets**, and it is off by default: `vth serve` polls,
or holds the push connection of, only the datasets a person followed, at the hosts of each one's own
source ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 4.2). A dataset package that can be
followed says in `sends` that this goes on while the dataset is followed.

### 15.6 Catalog index v2 (CCR-41-16)

> Added by CCR-41-16 (FINAL-02). The core reads both versions of `index.json`; a source moves to
> v2 when it is ready, and a v1 index keeps working.

```json
{"schema": "vth.plugin.catalog.v2", "revision": 12, "generated_at": "2026-12-21T00:00:00Z",
 "entries": [
  {"kind": "execution", "owner": "equitysi", "name": "twap", "package": "equitysi.twap",
   "title": "TWAP", "latest": "1.0.0",
   "versions": [{"version": "1.0.0", "folder": "execution/equitysi/twap/1.0.0",
                 "commit": "<40 hex>"}]},
  {"kind": "profile", "owner": "equitysi", "name": "binance-spot", "title": "Binance spot",
   "latest": "1.0.0", "versions": [{"version": "1.0.0", "built_in": "binance_spot"}]}]}
```

| Key | Rule |
|---|---|
| `schema` | `vth.plugin.catalog.v2` (`catalog.CATALOG_SCHEMA_V2`) |
| `revision`, `generated_at` | required, as in section 15.2 |
| `entries` | the lines, at most as many as `plugins` of v1 |
| `kind` | `profile`, `connector`, `dataset`, `execution` or `page`; `bot-template` stays reserved. A version 2 or 3 catalog has no `harness` and no `execution-profile` line: those kinds came with version 4 (section 15.7) |
| `owner`, `name` | required; `name` is a slug of a package, the name of any other entry |
| `package` | a Python package line: `<owner>.<name>`, or the name of a legacy package whose owner, name and kind the line repeats. A `connector` or `execution` line needs it; a `page` or `profile` line has none; a `dataset` line has it for a source package and not for a recipe |
| `title`, `latest`, `versions`, `id`, `tier`, `runtime` | as in section 15.2 |
| `summary`, `tags`, `license`, `support_url` | together or not at all; `cover` and `screenshots` are optional |
| a version | `version`, `folder` (`<kind>/<owner>/<name>/<version>`), `yanked`, and `commit` (40 hex) for a package; an official profile may have one version with `built_in` and no folder |
| any other key | refused |

Every entry, package or copy, has its versions at `<kind>/<owner>/<name>/<version>/`; a package
version folder holds its `pyproject.toml` and `src/`, and the install builds it from the source at
`commit` (section 15.5). The listing comes from the entry's `README.md`: YAML front matter between
two `---` lines with `kind` (the folder's), `title`, `summary`, `tags`, `license`, `support_url`,
`changelog` (each released version, quoted, to its note) and optionally `cover` and 0 to 6
`screenshots` (`{file, alt}` of `assets/`); any other key is refused. The body is the description:
markdown of at most 8000 characters with no HTML tag, an image only from the entry's own `assets/`
and a link only to an `https://` URL or one of those files (`entry.parse_readme`,
`entry.check_markdown`). A v1 entry keeps `entry.json`, `DESCRIPTION.txt` and `CHANGELOG.md`
(section 17.1).

**The limits of the front matter (CCR-41-24).** The text between the two `---` lines has at most
**32 000 characters** (`FRONT_CHARS`; a Windows line end counts as one), and its mappings and lists
are nested at most **5 levels** deep (`FRONT_LEVELS`), the outermost mapping being the first. A
listing needs three levels (`screenshots`: the mapping, the list, one image), and the longest one,
with 20 000 characters of change log, stays below the length. Both numbers are in
`extensions/readme.py`, and the checker and the reader below use the same ones. They are checked
before the document is composed: the length first, then the levels. The checker refuses a README
outside them and names the limit.

**How the core reads it (CCR-41-21).** The rules above are those of the checker, which refuses a
file that breaks one. The reader (`plugin_sources/readme.py`) cannot count on them: the README is
**untrusted text** of the version a person looks at (`version`, else the latest), and it must be
shown, or refused, whatever it holds.

* **Where.** `<entry folder>/README.md` of the source's repository, at the `commit` of the version,
  or on `main` for a version without a commit.
* **Text.** At most 128 000 bytes of UTF-8. A byte-order mark and Windows line ends are read as
  normal text; a control character other than a tab and a newline refuses the file; the direction
  characters U+202A to U+202E and U+2066 to U+2069 are left out. The front matter is taken off,
  also when it is not YAML; one that is never closed is part of the body. A body over 8000
  characters is cut there, and `cut` says so. The answer is this text, never HTML.
* **Change log.** `## <version>`, the note and an empty line for each entry of `changelog`, newest
  first; a key that is no version and a note that is not plain text are left out; at most 200
  versions, cut at 20 000 characters. `changes` has the same notes as a list, `{version, text}`,
  under the same limits, for a reader that draws one block for each version. Front matter that YAML cannot read, or that is outside the
  limits above, gives no change log, and the README is still shown. The YAML is read as nodes only:
  no value is made from it, so an alias, a merge key or a long number costs nothing.
* **Pictures.** The first 12 different files that the body names as `assets/<file>` or
  `./assets/<file>`, inline or by reference: directly in `assets/`, a name of letters, digits, `.`,
  `_` and `-` that starts with a letter or a digit, and `.png`, `.jpg`, `.jpeg` or `.webp` in lower
  case. At a commit each has the address of the asset route with that commit in place of the
  catalog revision (section 17.2). On `main` only a picture the catalog line lists is given, with
  the address it has there.

`GET /api/v1/plugins/entry?id=<id>&version=<version>` and `vth plugins entry <id> --version
<version>` answer `vt.plugins.entry.v1` with `version`, `commit` (null without one) and `readme`:

```json
{"version": "1.0.1", "commit": "<40 hex>",
 "readme": {"state": "ready", "from": "release", "version": "1.0.1", "commit": "<40 hex>",
            "cut": false, "pictures": [{"file": "assets/shot.png", "url": "/api/v1/plugins/assets/<source>/<40 hex>/<kind>/<owner>/<name>/assets/shot.png"}]}}
```

`changes` and `needs` (CCR-41-29) stand beside them:

```json
{"changes": [{"version": "1.0.1", "text": "Faster."}],
 "needs": {"hosts": ["wss://stream.example"], "permissions": ["market.read"], "credentials": [], "sends": "The symbols you chart."}}
```

`changes` is empty without a change log, and for an entry of a version 1 catalog, whose change log is
one text. `needs` is what the manifest of **that version** says, at the commit of its release and in
the folder an install reads (section 15.7); the hosts and permissions of the catalog line are those of
the latest version.

| Kind | File | From it |
|---|---|---|
| `page` | `src/vth-plugin.json` | `connect` as `hosts`, `permissions`, `sends` |
| `connector`, `execution`, package of a `dataset` | `pyproject.toml` | `hosts`, `credentials`, `sends` |
| recipe of a `dataset` | `src/dataset.json` | `hosts`, `sends` |
| `profile` | none | nothing: every field is empty |
| `execution-profile` (CCR-41-39) | none | nothing: every field is empty. What it does is in `execution_profile` below |

A field that the manifest of the kind does not have is empty. `needs` is null when the manifest is
missing, is larger than 128 000 bytes, does not parse (a recipe whose data source is not installed
here does not) or cannot be read now; the rest of the document answers. When the copy of another
installed version is shown (section 8.2.1), `needs` stays that of the version asked for. The lists of a
Python package are its author's statement (section 5.2).

`recipe` (CCR-41-30) is the content of the same `dataset.json`, null for every kind but a dataset
recipe and whenever its `needs` is null:

```json
{"requests": [{"source": "binance", "market": "spot-usdt", "interval": "1d", "symbols": ["BTCUSDT"], "group": null, "start": "2020-01-01"}],
 "hosts": ["https://data.example"], "limits": {"requests": 4, "symbols": 200}}
```

A request has its `symbols`, or its `group` with `symbols` empty: only the source lists a group, when
the recipe runs, and nobody is asked before. `limits` are those of every recipe (section 17.3). A
recipe that breaks a rule of section 17.3 or whose source is not installed here is null.

`execution_profile` (CCR-41-39) is the content and the rules of an execution profile, `{file, rules}`
([Spec 44](44_EXECUTION_PROFILES.md) sections 5 and 8), as `vth exec profiles show` gives them. It is always
there: null for every other kind, and when the file `src/execution-profile.yaml` is missing, is larger than 128 000
bytes, breaks a rule or cannot be read now; the rest of the document answers. It is read at the commit of the
version asked for, never at that of another one. An installed version answers from what is stored on this
machine and asks no host. The catalog line has no copy of it.

`state` is `ready`; `missing` when the release has no README; or `offline` when the host cannot be
read and this machine has no copy. The last two are normal answers (200, exit code 0) with
`description`, `changelog`, `from`, `version` and `commit` of `readme` null and no pictures. `from`
is `release` for a README read at a commit and `branch` for one read on `main`. `readme` is null for
an entry of a version 1 catalog, whose two text files are read as before. A version the catalog does
not list is not found.

`CatalogEntry.kind` stays the v1 kind of section 15.2 for the readers of a v1 catalog;
`CatalogEntry.plugin_kind` is the kind of section 1.1 for both versions, and the listing of section
16.1 sends it as `plugin_kind`.

### 15.7 Catalog versions 3 and 4: a version is a release (CCR-41-18, CCR-41-37, CCR-41-39)

> Added by CCR-41-18 (FINAL-5101). The core reads versions 1 to 4 of `index.json`; versions 1
> and 2 give the same result as before. This section is not on the money path: it changes where
> the files of a plugin are read, and no order, fill or P&L.

A version of a plugin is a **release**: one commit of its repository, for every kind. The code
of an entry is in one place that every release reuses, and the commit says which state of it was
released:

| Shape | Kinds | The folder an install reads | Manifest |
|---|---|---|---|
| page | `page` | `<kind>/<owner>/<name>/src` | `src/vth-plugin.json` |
| profile | `profile` | `<kind>/<owner>/<name>/src` | `src/profile.yaml` (`vth.profile.v2`) |
| recipe | `dataset` without `package` | `<kind>/<owner>/<name>/src` | `src/dataset.json` (`vth.dataset.v2`) |
| execution profile | `execution-profile` | `<kind>/<owner>/<name>/src` | `src/execution-profile.yaml` (`vt.exec.profile.v1`) |
| package | `connector`, `execution`, `harness`, `dataset` with `package` | `<kind>/<owner>/<name>` | `pyproject.toml`, beside `src/` |

A release made before that rule has a **version folder**, `<kind>/<owner>/<name>/<version>`, and is
read there, at its commit, also when the folder is gone from the head of the repository. The one
module that knows both layouts is `extensions/release.py` (`payload_folder`, `manifest_path`,
`stated_version`); it also names the tag of a release, `<kind>/<owner>/<name>/v<version>`
(`release_tag`). In a plugin's own repository the entry's folder is the root and the tag is
`v<version>`.

```json
{"schema": "vth.plugin.catalog.v3", "revision": 13, "generated_at": "2026-12-24T00:00:00Z",
 "entries": [
  {"kind": "page", "owner": "equitysi", "name": "demo", "title": "Demo", "latest": "1.0.1",
   "versions": [
    {"version": "1.0.0", "commit": "<40 hex>", "folder": "page/equitysi/demo/1.0.0"},
    {"version": "1.0.1", "commit": "<40 hex>"}]},
  {"kind": "profile", "owner": "equitysi", "name": "binance-spot", "title": "Binance spot",
   "latest": "1.0.0", "versions": [{"version": "1.0.0", "built_in": "binance_spot"}]}]}
```

The top-level keys are those of version 2, and a line is a version 2 line (section 15.6) but for:

| Key | Rule |
|---|---|
| `schema` | `vth.plugin.catalog.v3` (`catalog.CATALOG_SCHEMA_V3`) |
| `commit` of a version | required for every kind: 40 lower-case hex characters, the commit of the release |
| `folder` of a version | only for a release with a version folder, and then exactly `<kind>/<owner>/<name>/<version>`. Left out, the code is in `src/`. `CatalogVersion.folder` is the folder an install reads, in both cases |
| the commits of a line | two versions name the same commit only when both name a `folder` |
| a built-in profile | `version`, `built_in` and optionally `yanked`; neither `commit` nor `folder` |
| `repository` | optional: `https://github.com/<login>/<name>`, where the login is the line's `owner` and the last part its `name`, both without regard to case |
| `former_names` | optional: 1 to 10 names under the name rule of the line's kind. Within one owner, over all kinds, no name and no former name appears twice |
| any other key | refused |

`CatalogEntry.repository` and `CatalogEntry.former_names` carry the two optional keys; nothing in
the core uses them yet.

**The manifests.** `parse_catalog(..., manifest_at=...)` takes a function `(commit, path) -> text or
None`. A caller that gives one, such as the check of a community repository, has every release
refused whose manifest does not exist at its commit, names another plugin (a page, a package), states
another version, or, for a page, whose `runtime` is not the one of `latest`. A profile or a recipe
in a version folder states no version: there the file must exist and parse. The core gives no
function: it reads no file for a catalog, takes `runtime` from the line, and checks the manifest of
the one version it installs.

**A later catalog.** A document whose `schema` the core does not know is refused before any other
rule: `catalog: schema <x> needs a newer vth; this one reads vth.plugin.catalog.v1, v2, v3 and v4.`

**Version 4 (CCR-41-37).** `"schema": "vth.plugin.catalog.v4"` (`catalog.CATALOG_SCHEMA_V4`) is version 3
with the kinds `harness` and `execution-profile` (CCR-41-39), and with one rule more, `REL-R7`: a line whose `kind` has the form of a kind
(`[a-z][a-z0-9-]{0,39}`) and is none that this vth knows is **left out and counted**. Nothing else of
that line is read. So a kind of a later vth never takes the whole catalog away from an older one:

* `Catalog.left_out` is the count, `left_out` of `vt.plugins.catalog.v1` carries it, and `vth plugins
  catalog` says `2 more plugins are of a kind that this vth does not know yet: an update of vth would
  show them.`
* A former name (`js`, `source`) and a `kind` that is no such text are not later kinds: they are
  faults. A fault in any line of a known kind, such as a wrong commit, refuses the whole catalog, as in
  version 3, also when other lines of the document are left out.
* A `harness` or an `execution-profile` line in a version 2 or 3 catalog refuses it, as any unknown kind does
  there.
* An `execution-profile` line is one of plain files: each version has a `commit` and no `folder`, and the line has
  no `package`. A vth from before CCR-41-39 reads version 4, leaves these lines out and counts them.

**What an older vth sees.** A vth from before this section refuses a version 3 `index.json`, and one
from before CCR-41-37 a version 4 one, as it refuses any catalog that breaks a rule: it shows the last copy it read, marked offline, or "catalog
unavailable" when it has none. Its installed plugins keep working; it finds no update until it is
upgraded.

**What is read where.** The catalog itself is read at the head of the default branch. An install, an
update and the images a line lists are read at the commit of the release (the images at the commit of
`latest`); a file read at a commit is kept and never asked for again. The hosts, the request and the
caps are those of sections 15.4 and 15.5: the commit takes the place of `main` in the path.

## 16. The one-click change API (CCR-41-5)

> Added by CCR-41-5. The documents are fixed in `vth-plugin.schema.json` (`$defs`, built by
> PLG-01); the routes, the guard and the page are built (PLG-14, PLG-15). The owner asked
> for one-click install and remove from the default repositories on 2026-12-14, for plugins and
> packages.

One contract serves JS plugins and Python packages: **`vt.plugins.change.prepare.v1`**. A change
is two calls. `prepare` resolves the version in the catalog, stages and inspects (the git clone,
the manifest, the inspect and the build rule of Spec 37 section 6; **no pip install, nothing
copied**), keeps the exact plan on the server and returns what the person must read. `apply` runs
only that plan.

```text
GET  /api/v1/plugins/catalog?kind=js|python|connector|profile|dataset|execution|harness|execution-profile|all -> catalogListing
POST /api/v1/plugins/changes/prepare             changePrepareRequest  -> changePrepareResponse
POST /api/v1/plugins/changes/apply               changeApplyRequest    -> changeApplyResponse
GET  /api/v1/plugins/changes/jobs/{job_id}       -> changeJob
POST /api/v1/plugins/changes/jobs/{job_id}/cancel  {}                  -> changeJob
POST /api/v1/plugins/pin                         changePinRequest      -> changePinResponse
```

> Changed by CCR-41-7. `kind` in the change API is the **catalog kind**: it gains `profile` and
> `dataset` (`js`, `source`, `execution`, `connector`, `profile`, `dataset`), and one front,
> `vth plugins install <id> [--version V]` (also `update`, `remove`, `pin`), looks the id up in the
> catalog and dispatches on `kind`: `js` to the JS store, a package kind to the pip path, `profile`
> to a copy and `dataset` to the existing download job. `prepare` is that command's `--dry-run` and
> `apply` is the same call, so a click and the typed command cannot differ. A profile install reads
> one YAML at the pinned commit, runs the core's own profile validation, writes
> `<profiles dir>/<market_id>.yaml` and nothing else, and refuses the `market_id` of a built-in
> profile and an existing file of another origin; `remove` deletes only a file vth installed. A
> dataset install shows the requests and the hosts of its recipe (`dataset.json`, section 17.3) and
> runs them as a download job; the core refuses a recipe whose hosts are not those it knows for the
> named sources. A built-in profile has no install. `catalogListing.kind` and `entries[]` gain
> `tier`, the kind and the entry fields; the schema file and the routes carry them (PLG-28,
> PLG-14), and this section is their text.

### 16.1 The documents

| `$defs` name | Fields |
|---|---|
| `catalogListing` | `{schema: "vt.plugins.catalog.v1", kind, revision, checked_at, changes, reason, entries}`. `entries` is one `{name, title, kind, latest, versions: [{version, yanked}], installed, current, pinned, update_available}` per plugin of the default catalog; `changes` and `reason` are those of `vt.plugins.list.v1` (Spec 37 section 3): the page offers a click only when `changes` is `terminal`. CCR-41-14: an entry also carries `adds`, `icon` and `restart_pending`. CCR-41-15: an entry also carries `installed_from`, the `source` object of the package's `vt.plugins.list.v1` item (Spec 37 section 3), whose URL holds scheme, host and path only, null for a JS plugin, a profile, a dataset and a package that is not installed. CCR-41-23: an entry also carries `display_name` (section 8.6.1), `repository` (the plugin's own repository, or null) and `former_names`. CCR-41-32: each version also carries `released_at`, when it was released (UTC, `YYYY-MM-DDTHH:MM:SSZ`), or null when the repository does not say (section 15.4). CCR-41-37: the document has `left_out`, the number of lines of a kind this vth does not know (section 15.7); a document without it means 0 |
| `changePrepareRequest` | `{kind: "js"\|"python", action: "install"\|"update"\|"remove"\|"use", name, version?: "latest"\|X.Y.Z, allow_yanked?: bool}`. `version` defaults to `latest`. `use` is JS only and names an installed version (a rollback needs no download); a Python rollback is `install` of an older catalog version. **There is no `url`, no `path` and no `commit`: any other field is invalid** |
| `changePrepareResponse` | `{confirm_id, expires_at, review}` |
| `changeReview` (`review`) | `{kind, name, from_version, to_version, commit, source_url, manifest, widened, yanked, runs_code, files, size_bytes}`: `commit` is the full 40-hex commit the install is pinned to (a JS plugin: the commit of its release, or the catalog revision it is read at when the version names none, CCR-41-18); `source_url` the default repository; `manifest` is the JS manifest (`permissions`, `connect`, `sends`, `host_api`) or the Python `[tool.vth]` (`kind`, `contract_revision`, `hosts`, `sends`, `credentials`), null for a remove; `widened` is `changeWidened`, `{permissions, hosts, credentials}`, what the new version asks for that the installed one does not (all of it for a first install), and of a `harness` also `programs`, `environment`, `reads` and `sends` (CCR-41-41); `compared` (CCR-41-31) is false when a version is installed whose manifest cannot be read here, and `widened` then lists all; `yanked` says the chosen version is yanked; `runs_code` is true for a Python package; `files` and `size_bytes` count what would be installed. CCR-41-14: `distribution`, `imports_as` and `contract_revision` of a package, null for any other kind. CCR-41-28: the remove of a package also has `accounts`, the `<connector>:<account>` keys it makes unavailable, and `accounts_error`, why they are not known (a package that does not load), else null. CCR-41-33: `manifest` of a profile is `{kind, market_id, file, path, text}`, the full path of the file it writes and all that is written there; that of an execution profile (CCR-41-39) is `{kind, file, path, text}` in the same sense; that of a dataset is `{kind, dataset_id, hosts, sends, requests, recipe, symbols}`, `recipe` as in `vt.plugins.entry.v1` (section 15.6) and `symbols` the number of symbols its requests list, or null when one names a group. CCR-41-35: a `remove` of any kind also has `stops`, `[{kind, name}]`: what stops working, by name, at most 50 and empty when nothing is found; `kind` is `tab`, `connector`, `source`, `execution`, `harness`, `market`, `dataset` or one of CCR-41-36; CCR-41-37 adds `agent` (a bot that chats with the harness), `chat` (a chat, by its title) and `default` (the harness is the saved chat default). An execution profile adds nothing that runs, so its removal names only the `account` and the `strategy` items that follow it (CCR-41-39). A `harness` review has the table of section 5.4 as `manifest.harness` |
| `changeApplyRequest` | `{confirm_id}` and nothing else |
| `plugin_id` (CCR-41-6) | in the requests, the responses and the audit, `name` is the plugin id: `<owner>/<name>` for a JS plugin (a bare `<name>` is refused, CCR-41-23) and `<owner>.<slug>` or the legacy distribution name for a Python package; every pin, subscription and audit key uses the full id |
| `changeApplyResponse` | `{job_id}` |
| `changeJob` | `{state: "running"\|"succeeded"\|"failed"\|"cancelled", stage, percent, log, cancel, download, result, error}`; `stage` is `resolve`, `inspect`, `stage`, `check`, `install`, `verify` or null; `result` is `vt.plugins.change.v1` (Spec 37 section 9) for `python` and `vt.plugins.js.change.v1` (section 9.4) for `js`, null until the job ends. CCR-41-13: `percent` is 0 to 100 (null before the first stage; the stage percents of the install front, a dataset's download from 20 to 95; 100 only once it succeeded); `log` is the last 200 lines (stage labels, notices, the lines of pip), each at most 500 characters with no control character and no URL user or password; `cancel` is `open` (a cancel stops it at its next stage), `requested` or `closed` (it ended, or it is installing). CCR-41-34: `download` is null for every change but the install or update of a dataset, else `{requests_done, requests_total, rows, symbol, symbols, skipped}`: the requests (null until the download starts), the rows so far, the symbol asked for now (null at the end), and once it ended the rows of the dataset with the number of its symbols and of those without data (null before) |
| `changePinRequest`, `changePinResponse` | `{kind, name, version}` (`version` null unpins) and `{kind, name, pinned, version}`. A pin changes no code, takes the same guard and no `confirm_id` |
| `changeRefusal` | `{code, reason, message}`: `code` is `FORBIDDEN`, `NOT_FOUND`, `INVALID`, `RATE_LIMITED`, `BUSY` or `UNAVAILABLE`; `reason` is one of section 16.3 |
| `auditLine` | one line of `~/.vector-trading/plugins/audit.jsonl`, section 16.5 |

### 16.2 What the person sees before anything is installed

One screen, the review: kind, name, `from_version -> to_version`, the full commit and the
repository, the manifest, and the `widened` block that highlights a new permission, host or
credential on an update, and of a chat harness each new program, variable, and file with its field, and
the old and the new words on what is sent (CCR-41-41). When `compared` is false the block says that vth cannot compare with the
installed version and lists all that the new version asks for. A review that goes to an older
version than the installed one is titled `Roll back`. A chosen yanked version shows "yanked version,
chosen on purpose". A Python package shows the banner "This runs code on this computer with your
rights" and a required checkbox. The button reads `Install <name> <version> (<commit7>)`, and only a
click on it calls `apply`. A widened update, and one without a comparison unless the version asks
for nothing at all, needs its own second checkbox (what `--accept-changes` is in the terminal).
The review of a profile says that no code runs and shows the path and the text of the one file it
writes; what `apply` writes is that text (CCR-41-33). The review of a dataset lists its requests and
says how much of the limits of a recipe they use; a group is counted when the recipe runs.
`prepare` takes `version: "latest"` by default; the page offers a version dropdown (the non-yanked
versions with `latest` marked; **Show yanked** reveals the others behind the "chosen on purpose"
checkbox, which sets `allow_yanked`) beside **Install**, **Update**, **Roll back** and **Pin**.

`apply` runs only the kept plan: if the commit it resolves now differs from the reviewed one it
refuses with `commit_moved`. The plan runs as a background job with the stages of Spec 37 section
6 (`resolve`, `inspect`, `stage`, `check`, `install`, `verify`) and the same functions as the
terminal: the build rule, the stage rule, the check child, the environment rule that drops the
`VT_*` credentials from a build, and the plugins lock. One change runs at a time.

### 16.3 Who may click

Checked on `prepare`, `apply` and `pin`; every refusal is `FORBIDDEN` with one `reason` and
**nothing changes**:

1. The request's `extra["origin"]` is `local` (the flag `alphas._person_turns_on` already reads):
   the web or desktop app on the machine that runs the server. Never a phone, a tablet or any
   remote or paired device, a bot, a worker, the Father, or a chat turn's harness, which reach vth
   as programs. Reason `not_local`.
2. The credential is the UI session's, not a bot's or a worker's, and `VT_BOT_ID` is unset. Reason
   `not_ui_session`.
3. Request integrity: `Origin` equals the server's own origin (`bad_origin`); `Sec-Fetch-Site:
   same-origin` (`bad_fetch_site`); the header `X-Requested-By: vth-ui` (`missing_requested_by`);
   `Content-Type: application/json` (`bad_content_type`). `apply` also needs a `confirm_id` that
   only the session that called `prepare` received: it is single use, bound to the session id,
   valid for 120 seconds and void when the server restarts (`confirm_unknown`, `confirm_expired`,
   `confirm_used`, `confirm_other_session`).
4. The commit is the reviewed one (`commit_moved`) and a yanked version needs `allow_yanked`
   (`yanked_not_allowed`). A version that names a `commit` (a release, section 15.7) is the
   reviewed one when its line in the newest catalog is: the head of the repository is not asked, so
   a later commit of another plugin does not void a review. For a version without a commit the head
   must be the reviewed one (CCR-41-18).
5. Rate limit: one change at a time (`BUSY`, reason `change_running`), `prepare` 6 per minute and
   `apply` 10 per hour (`RATE_LIMITED`, reason `rate_limited`).

The other reasons: `NOT_FOUND` with `unknown_plugin`, `unknown_version` or `unknown_job`;
`INVALID` with `bad_request`; `BUSY` with `job_done` or `too_late` for a cancel of a job that ended
or is installing (CCR-41-13); `UNAVAILABLE` with `frozen_bundle` (the desktop bundle cannot run pip: Python
changes are not offered and the page says so, with `changes: "none"`), `no_git` (JS needs git 2.43
or newer: the page says so and shows the command) or `windows_python` (Python stays `by_hand` on
Windows).

**Hard stop.** If the gateway has no credential kind that tells the UI session apart from a bot, a
worker or a harness credential, `not_ui_session` cannot be checked, and then Python changes are
**not offered**: only JS changes ship, and Python stays terminal-only. The guard is never weakened
to ship Python.

> Changed by CCR-41-11 (PLG-42). **The UI-session credential.** A JS plugin changes from any
> session of the local page (check 2 is the bot environment and a presented credential). A Python
> package, a profile and a dataset (`prepare`, `apply` and `pin`) also need a **paired session**,
> else `not_ui_session`:
>
> * `POST /api/v1/plugins/session/pair` (`{}`, the guard of checks 1 to 3) writes a one-time code
>   of 8 Crockford base-32 characters to the **controlling terminal of the server process**
>   (`/dev/tty`; never the answer, stdout, stderr, a log or a file). It is offered only when that
>   process has no `VT_BOT_ID`, `VT_BOT_DIR` or `VT_BOT_ORIGIN` and leads the foreground process
>   group of its terminal (`runner._leads_terminal`, the check of a command typed on a terminal);
>   otherwise `UNAVAILABLE` `no_terminal` and those kinds stay terminal-only (the desktop sidecar,
>   a server in the background, `--reload`, Windows). One code waits at a time (`BUSY`
>   `pairing_pending` for another session); 3 `pair` and 10 `confirm` calls a minute.
> * `POST /api/v1/plugins/session/confirm` (`{code}`) from the session that asked, within 120
>   seconds, once (`code_unknown`, `code_expired`, `code_wrong`; the fifth wrong code voids it,
>   `code_void`). It **replaces the session id** by a new one (`vth_ui_session`, `HttpOnly`,
>   `SameSite=Strict`, path `/api/v1/plugins`, `Max-Age=900`) granted for 900 seconds, absolute;
>   the old id and its `confirm_id`s are void. `apply` checks the grant again.
> * The codes and the grants live only in the server's memory, as SHA-256 digests: no file, no
>   environment, so no child process receives them; a restart voids them.
> * `vt.plugins.changes.v1` gains `ui_session: {paired, expires_at, can_pair}`; a package,
>   profile or dataset kind says `click` (paired), `pair` (a code can be shown, reason
>   `not_ui_session`) or `terminal` (reason `no_terminal`).
> * `prepare` of a package, profile or dataset is the install front's dry run; `apply` installs
>   the reviewed **catalog line** only (its digest: commit and yank flag; else
>   `commit_moved`) and, for a profile or dataset whose version names no commit, at the reviewed
>   head commit (CCR-41-18). `use` is JS only.
>   The review's `runs_code` is true for a package.
>
> What it does not cover is what the terminal path does not cover either: a program running as
> the person that reads another program's memory or files (the browser's cookie store, a
> terminal multiplexer's screen, a process it may trace) or that starts `vth serve` under a
> terminal it controls. The pairing gives no caller more than typing `vth plugins install` does.

### 16.4 The terminal

`vth plugins install <name> [--version V]` and `js-install <name> [--version V]` with no `--url`
and no `--path` resolve from the default repository and run the same service functions. A free
`--url`, `--folder` or `--path` stays terminal-only under the guard of Spec 37 section 5.

### 16.5 The audit line

Every refused `prepare`, every `apply` and every `pin` appends one JSON line (`auditLine`) to
`~/.vector-trading/plugins/audit.jsonl`: `time`, `step` (`prepare`, `apply`, `pin`, and
`session` for a pairing, CCR-41-11, with `action` `pair` or `confirm`), `action`,
`kind`, `name`, `from`, `to`, `commit`, `source_url`, `origin`, `session` (the first 16 hex
characters of the SHA-256 of the session id), `result` (`prepared`, `changed`, `unchanged`,
`failed`, `refused`) and `reason`. No secret and no file content.

### 16.6 Tests

`test_extensions_contracts.py` checks every document of 16.1 and this section's routes, reasons
and guard words against the schema. The tests of the routes (PLG-14) must show a refusal for a bot
credential, a worker credential, a harness turn, an origin that is not local, a wrong `Origin`, a
missing `X-Requested-By`, a reused, expired or foreign `confirm_id`, a commit that moved and a
yanked version without `allow_yanked`, and an allowed `prepare` then `apply` of a fixture JS
plugin and a fixture Python package. CCR-41-11: `test_plugin_ui_session.py` refuses a bot token,
a worker credential, a harness turn (guessing codes too), a plugin in the sandbox frame, a page of
another origin (another port of `127.0.0.1` included), a session id from before the pairing, an
expired grant, a used code and a restart, and shows the code and the session in no file and no
environment; `test_plugin_changes_paired.py` installs a fixture Python package, profile and
dataset from a paired page. CCR-41-13: `test_plugin_change_progress.py` checks the job record
(the 200-line log, the percent that only rises, the cancel before and after `install`), the cancel
route and its refusals, that a cancelled package never reaches `pip install` and leaves no stage,
and the lines of a real `pip --version` in the sink; `test_plugin_change_progress_paired.py`
shows the stages and pip's lines of a package, a dataset and a profile installed by click, and
cancels a package while pip stages it and a dataset between two requests of its download;
`tests/cli/test_plugins_catalog.py` checks `vth plugins catalog` and `kind=connector`.

## 17. The entry template and the validator rules (CCR-41-7)

> Added by CCR-41-7. `vector_trading/extensions/entry.py` and `contracts.py` (`parse_dataset`, the
> limits) are built (PLG-27). The repository's generator and validator, the asset route and the page
> are not (PLG-17, PLG-03, PLG-30). Changed by CCR-41-8: the checker of section 6 runs these rules
> and those of section 17.5 (PLG-33).

Every entry has a cover photo, screenshots and a description. The rules are written once in
`entry.py`, which the generator and the validator of the community repository call; the page never
reads an entry's text as markup or an image as anything but a checked file.

### 17.1 The files of an entry

`<entry>` is `<kind>/<owner>/<name>`, one folder for every kind (CCR-41-20). A package may also
be in the package folder `<kind folder>/<owner>.<slug>` of a version 1 repository.

```text
<entry>/
  README.md             the listing (front matter) and the description, section 17.2
  src/                  the code of the one version:
                          page: vth-plugin.json and the files of the page
                          profile: profile.yaml (vth.profile.v2) and nothing else
                          execution profile: execution-profile.yaml (vt.exec.profile.v1) and nothing else
                          dataset recipe: dataset.json (vth.dataset.v2) and nothing else
                          package: the import package
  pyproject.toml        a package only, beside src/ ([tool.vth] unchanged)
  assets/  docs/  tests/  LICENSE       optional
```

The version is stated once, in the manifest (`release.stated_version`): `version` of
`vth-plugin.json`, `profile.yaml`, `execution-profile.yaml` or `dataset.json`, `[project].version` of
`pyproject.toml`. A
manifest that states none, or a `dynamic` version, fails `MAN-PARSE`. The change log has a note for
that version. No folder is a version (section 17.8).

An entry without a `README.md` has the three files of the first template instead, with the fields
below: `entry.json` (schema `vth.entry.v1`), `DESCRIPTION.txt` (plain text, at most 8000 characters)
and `CHANGELOG.md` (plain text, at most 20000 characters, a section `## <version>`). Its cover,
`assets/cover.webp`, and 2 to 6 screenshots, `assets/shot-1.webp` and so on, are WebP, PNG or JPEG.

```json
{"schema": "vth.entry.v1", "kind": "js", "title": "DNSE data",
 "summary": "OHLCV explorer for DNSE datasets (140 characters at most).",
 "tags": ["dnse", "vietnam", "ohlcv"], "license": "MIT",
 "support_url": "https://github.com/<owner>/<repository>/issues",
 "cover": {"file": "assets/cover.webp", "alt": "DNSE data plugin showing candles and volume"},
 "screenshots": [{"file": "assets/shot-1.webp", "alt": "Candle chart of VN30F1M with volume"},
                 {"file": "assets/shot-2.webp", "alt": "Dataset list with last bar and feed state"}]}
```

| Field | Rule |
|---|---|
| `schema` | `vth.entry.v1` |
| `kind` | equals the kind of the folder |
| `title` | 1 to 60 characters, plain text |
| `summary` | 1 to 140 characters, plain text |
| `tags` | 1 to 8 distinct tags of `[a-z0-9-]`, 2 to 24 characters |
| `license` | an SPDX id of `contracts.LICENSES`: `MIT`, `Apache-2.0`, `BSD-3-Clause`, `GPL-3.0-only`, `MPL-2.0`, and `Proprietary` for official entries |
| `support_url` | an `https://` URL; the page shows it as text and opens it with `rel="noopener noreferrer"` |
| `cover`, `screenshots[]` | `{file, alt}`: a `.webp`, `.png` or `.jpg` file directly in `assets/`; `alt` is 10 to 140 characters |
| any other key | refused. **An install command is not a field**: the page builds the command from the catalog id and version, so an author cannot plant one to copy |

What an item sends and needs comes from its **own manifest**: a plugin from `vth-plugin.json`
(`connect`, `sends`, `permissions`, `host_api`), a package from `[tool.vth]` (`hosts`, `sends`,
`credentials`, `contract_revision`), a dataset from `dataset.json` (`requests`, `hosts`, `sends`); a
profile of either kind has none (no host, no credential, no code). The generator copies `hosts`, `permissions` and
`version` of the latest version into the catalog line for fast listing; the install review always
re-reads the manifest at the pinned commit, so the catalog is advisory.

### 17.2 Images and text

* **Types** by the file header, never decoded (`images.image_header`, no imaging dependency):
  `.webp`, `.png`, `.jpg`; the **magic bytes must match the extension** (a PNG renamed `.webp` is
  refused). **No SVG** (an SVG can carry script), **no animated WebP** (a `VP8X` animation flag, or
  an `ANIM` or `ANMF` chunk), **no APNG** (an `acTL` chunk before the first `IDAT`), no GIF.
* **Size**: exactly 1280x720; at most 300 KB for a cover and 400 KB for a screenshot (decimal KB,
  300 000 and 400 000 bytes); at most 3 MB of images in one entry; any file anywhere at most 5 MB.
* **Pictures of the README** (CCR-41-20): the images its body shows, which are neither its cover
  nor a screenshot, need no exact size. Each is a file directly in `assets/` whose name starts with
  a letter or a digit, of the types above, at most 400 KB, 4,096 pixels a side and 9,000,000 pixels;
  a README shows at most 12, and all pictures of an entry together are at most 3 MB. The numbers
  are in `images.py` (`check_pictures`).
* **Front matter** (section 15.6): two optional keys (CCR-41-20). `repository` is
  `https://github.com/<owner>/<name>` of this owner and this name, and `former_names` is a list of 1
  to 10 names under the name rule of the kind, by the functions the catalog uses
  (`ids.check_repository`, `ids.check_former_names`). A front matter YAML cannot read, one nested
  too deep included, is refused.
* **No remote image**: an asset field is a file of `assets/`, never an `http` URL or an image host;
  every file of `assets/` is named by `entry.json`, and every named file exists.
* **Text**: `DESCRIPTION.txt`, `CHANGELOG.md` and every string of `entry.json` are UTF-8 plain text
  with no HTML tag and no control character (a newline and a tab are allowed in the two files). The
  page draws the description, the body of a `README.md` (section 15.6) or `DESCRIPTION.txt`, as
  safe markdown, and never as HTML: a tag in it is not run.
* **Serving** (PLG-03): `GET /api/v1/plugins/assets/<source>/<catalog revision>/<path>` answers
  only for a path listed in the cached catalog, reads the blob of the pinned revision, **checks its
  sha256, size and magic bytes against the catalog**, and serves it as `image/webp|png|jpeg` with
  `X-Content-Type-Options: nosniff`, `Content-Security-Policy: default-src 'none'`,
  `Cross-Origin-Resource-Policy: same-origin` and `Cache-Control: immutable`.
* **Serving a picture of a README** (CCR-41-21): with the 40 hex commit of a release in place of the
  catalog revision, the same route checks in this order, and answers `404` for the first three: the
  path is `<kind>/<owner>/<name>/assets/<file>`; the source is known, and the local copy of its
  catalog has that entry with a version of that commit; the `README.md` of that commit names the
  file among its first 12 (section 15.6). Then the bytes come from the cache or from one `GET` of at
  most 400 000 bytes, and are refused with `422` when the magic bytes do not match the extension,
  when the image is animated, or when its header says more than 4,096 pixels a side or 9,000,000
  pixels. The media types and the four headers are the same.
* **Serving a kept picture** (CCR-41-27): with the source `installed` and the commit or the token of
  `kept.json` (section 8.2.1) as revision, the same route serves a picture of the copy of a README,
  when that README names the file. It checks the bytes as above, sends the same headers and asks no
  host. Everything else is `404`.

### 17.3 Profile and dataset files

* **`profile.yaml`** (CCR-41-16) is one market profile of [Spec 07](07_MARKET_PROFILES.md):

  ```yaml
  schema: vth.profile.v1
  profile:            # the MarketProfile setup object of Spec 07, self-contained (no extends)
    market_id: vn30_future
    kind: future      # spot, stock or future
    # ... the fields of that kind: fees, sessions, tick and lot, margin, expiry ...
  description: |
    Markdown of at most 8000 characters; images only from assets/.
  changelog:
    "1.0.0": First release.
  assets:             # optional
    - {file: assets/sessions.png, alt: The two sessions of the trading day}
  ```

  Any other top-level key is refused. The setup object is checked by the core's own loader
  (`vth profiles validate`) before anything is installed, so a field it does not know (an
  `overnight` key among them) is refused there. A version folder holds `profile.yaml` and
  `assets/` only; each asset is a WebP, PNG or JPEG of at most 400 KB that the file names, and
  `assets/` holds nothing it does not name (`profile_file.parse_profile_file`,
  `profile_file.check_profile_version`). A file with no `schema` is version 1: the simplest
  self-contained `kind: spot` profile with no `extends`, no `stock` or `future` field and no other
  file (`entry.check_profile_text`). A **built-in profile** has the locator `built_in` and **no
  `profile.yaml`**, so a copy cannot drift from the core.
* **`dataset.json`** (`vth.dataset.v1`) is a recipe the core runs as its existing download job:
  `{"schema", "requests": [{"source", "market", "interval", "symbols" or "group", "start"}],
  "hosts": [...], "sends": "..."}`. At most 4 requests and 200 symbols in all; `source` is one that is
  installed, core's own or a plugin's (CCR-41-26); `interval` is an interval of the core; `start` is a
  date; `hosts` is **exactly** the hosts those requests reach, each as `https://<host>`: what
  `Source.download_hosts(market)` of each request's source gives, such as `https://api.dnse.com.vn`
  for `dnse` and `https://fapi.binance.com` for a Binance perpetual market. So a recipe cannot name
  another URL. A recipe with a source that is not installed is refused with the command that installs
  its plugin. A live feed is never started by a recipe (`contracts.parse_dataset`).
* **`execution-profile.yaml`** (`vt.exec.profile.v1`, CCR-41-39) is one execution profile, whole, with every
  field written ([Spec 44](44_EXECUTION_PROFILES.md) sections 2 to 4). It is only in `src/`, it states its `version`, and its
  `id` is the name of the entry. The core's reader and the checker are the same function
  (`execution_profile_file.parse_execution_profile_file`).

> Changed by CCR-41-18 (FINAL-5101). The two schemas above are those of a **version folder**, whose
> name is the version. In the `src/` of a release the file states its version:
>
> * `vth.profile.v2` has exactly `schema`, `version` and `profile` (the same setup object). The
>   description, the change log and the images of the entry are in its `README.md`
>   (section 15.6).
> * `vth.dataset.v2` has exactly `schema`, `version`, `requests`, `hosts` and `sends`, under the
>   rules above.
>
> `version` is `major.minor.patch` with an optional `-pre`, and is the one the catalog lists. A
> former schema in `src/` is refused: `src/profile.yaml must state its version: use schema
> vth.profile.v2` (`src/dataset.json`: `vth.dataset.v2`).

### 17.4 What the validator refuses

> Changed by CCR-41-20. In an entry of today the version is the one the manifest in `src/` states,
> the README takes the place of the three text files, and the screenshots are optional; the size of
> a picture of the body is that of section 17.2. A file beside the manifest in the `src/` of a
> profile or a recipe is refused.

The CI of the community repository calls `entry.check_entry` and fails on: a missing or unreadable
`entry.json`, `DESCRIPTION.txt` or `CHANGELOG.md`; a changelog without the section of a released
version; a missing cover; a cover or screenshot that is not exactly 1280x720, or over its size cap;
fewer than 2 or more than 6 screenshots; a missing or too short `alt`; a file in `assets/` that is
not referenced, or any other extension; magic bytes that do not match; an SVG, an animated WebP or
an APNG; more than 3 MB of images in an entry or any file over 5 MB; a URL in an asset field; a
built-in profile with a `profile.yaml`; a version 1 profile that is not the simplest `spot` one, or a version 2 one that breaks section 17.3; a dataset
whose hosts differ from its requests'; a text file with an HTML tag or a control character. It also
fails a reserved or foreign owner and a pull request whose author does not own every changed
`<owner>` path (repository rules, not in `entry.py`). The catalog parser enforces the catalog-line
side of these rules (section 15.2) without reading a file.

### 17.5 The rules of the checker (CCR-41-8)

> Added by CCR-41-8 (PLG-33). The rules are written once in `vector_trading/extensions/rules.py`
> (an id, a step, a level, the entry types and one line); `scan.py` holds the hard-code and secret
> scans. Every rule has a fixture that breaks only it, `check_fixtures/<rule id>/bad/`, and one that
> passes, `check_fixtures/<rule id>/good/`, built on the entry of its type in
> `check_fixtures/_base/<type>/`; a test fails a rule without both. The fixtures ship in the wheel,
> so the checker can show and test them outside a source checkout.

| Step | Rules |
|---|---|
| entry | `ENT-FILE` (the template of sections 17.1 to 17.4), `ENT-OWNER` (a reserved or foreign owner), **`ENT-TAG`** (an entry whose owner is not `equitysi` lacks the tag `vth-community` in `entry.json`), `ENT-LICENSE`, `ENT-PLACEHOLDER` (a file that still holds the template's placeholder mark, outside `_template`), **`ENT-VERSION-FOLDER`** and **`ENT-RELEASED`** (CCR-41-20, section 17.8) |
| manifest | `MAN-PARSE` (section 5.1, or the manifest of a copy kind), `MAN-KIND`, `MAN-ADJUSTED` (a source without `adjusted`), `MAN-NAME` (the id, the import path and its folders, section 5.3), `MAN-ENTRYPOINT`, **`PY-ONLY`** (CCR-41-16, section 17.7: compiled code) |
| syntax | `SYN-PYTHON`, `SYN-JSON`, `SYN-YAML`, `SYN-JS` (`node --check`, which parses and runs nothing), `SYN-HTML` (the content security policy of section 8.3), `SYN-LINT` (the AST lint of an algorithm, or `lint_harness` for a chat harness: [Spec 29](29_CHAT_HARNESSES.md) section 10.6), `JS-API` (a `vth` namespace the permissions of the manifest do not name), `JS-NET` (a network call without a `connect` origin) |
| contract | `CON-SOURCE`, `CON-FRAME` (section 2.1), `CON-STREAM` (a source's recorded stream, replayed through `append_bars` into a temporary dataset, is refused, writes no row or breaks the DataFrame contract; section 2.2), **`CON-POLL`** (CCR-41-17: a package that declares the mode `realtime` and is polled gives no `poll_seconds` from 15 to 300 for an interval of its markets, or its manifest and its class name different modes; section 2.2), `CON-ALGO`, `CON-CONNECTOR`, `CON-PROFILE`, `CON-DATASET`, **`CON-HARNESS`** (CCR-41-37: `check_harness` refuses the class or one of the answers in `tests/harness_answers.json`, the package names several harnesses or does not ship its `pyproject.toml`, or a rule `PKG-HAR-R1` to `PKG-HAR-R3` of [Spec 43](43_LOGIC_PROOF.md) section 5.8 is broken or not shown; code that `SYN-LINT` refuses is not run), **`CON-PLUGIN`** (CCR-41-9: a plugin version never calls `vth.ui.setStatus` in its code, outside `tests/`, or calls it with a string or a literal `state` other than `running` and `disconnected`, section 8.4), **`HC-VIEW`** (CCR-41-12: a worker plugin renders a tree `vth.view.v1` refuses, section 8.8) |
| hard-code | `HC-PATH`, `HC-HOST`, `HC-IP`, `HC-URL` (a host not in the manifest; an address of `origins` passes), `HC-ENV` (a secret-like variable not in `credentials`), `HC-USER`, `HC-PROC`, `HC-NET` (an HTTP client in a source: use `self.http`; a direct import of `websockets` or `websocket` in a source: use `open_socket`, CCR-41-26; in a worker plugin `importScripts`, `import(`, `new Worker`, `SharedWorker`, `sendBeacon`, or a network call with an empty `connect`), `HC-PANDAS`, `HC-ORDER` (an order call in a plugin), **`HC-WORKER-DOM`** (a worker plugin names `document`, `window`, `localStorage`, `location.` or `innerHTML`), **`HC-WORKER-BUNDLE`** (a worker plugin's entry is over 1 MB or has an `import` or `export` statement, or its `src/` holds another script, page or style file), **`HC-WORKER-BROKER`** (a worker plugin of an owner other than `equitysi` holds `broker.read`, section 8.7), **`HC-IFRAME-READ`** (an iframe plugin of an owner other than `equitysi` lists `system.read`, `usage.read` or `broker.read`, sections 8.6 and 8.7), **`CON-OWN-CLIENT`** (CCR-41-25: a connector package opens an HTTP client, a socket, a thread or a process of its own, uses `requests`, `urllib.request`, `subprocess` or `ctypes`, imports a private name of the core, or imports a test file); warnings `W-BUILTIN-SOURCE` and `W-BUILTIN-ALGO` (prefer the built-in) |
| secret | `SEC-FILE`, `SEC-PATTERN`, `SEC-URL`, `SEC-ASSIGN`, `SEC-ENTROPY`, `SEC-HISTORY` (every line added in `--base..HEAD`) |

How four rules read their input (PLG-41):

* **A built-in profile entry** (`profiles/equitysi/<name>` whose name, `-` read as `_`, is a
  profile the core ships) is checked with its one version `1.0.0` and no `src/`: the entry step
  refuses a `profile.yaml` in it (`ENT-FILE`), the manifest step has nothing to parse, and
  `CON-PROFILE` loads the core's own profile of that `market_id`. Only the official owner has
  built-ins: any other profile entry with no `src/profile.yaml` fails `MAN-PARSE`. An official entry
  that has a `src/profile.yaml` of its own is not a built-in entry (CCR-41-26): it is checked as every
  other profile, and its install takes the built-in's id ([Spec 07](07_MARKET_PROFILES.md)).
* **`CON-CONNECTOR` and `CON-ALGO`** read an entry point as the core's loaders do: a class (an
  algorithm instance too), a zero-argument callable that returns one or a list, tuple or set of
  them, or, for a connector, such a collection itself. Each item is checked; an entry point that
  names none, or whose callable raises, fails.
* **`CON-OWN-CLIENT`** reads the syntax tree of each file in `src/` and runs nothing, so `--static`
  has it too. `testing.py` and `test_*.py` are not read, and no other file may import them. `httpx`
  may be imported for its types and errors; its clients may only be named as a type, in an annotation
  or in `isinstance`. A connector sends on the client the core gives it
  ([Spec 33](33_LIVE_CONNECTORS.md) section 14.11).
* **`HC-NET`** does not count an import in the body (never the `else`) of `if TYPE_CHECKING:`
  (`from typing import TYPE_CHECKING`) or `if typing.TYPE_CHECKING:` (`import typing`), which only
  a type checker runs. It still counts it when the file binds that name or module any other way,
  or can set a name it computes: it refers to `globals`, `vars`, `locals`, `setattr`, `delattr`,
  `exec`, `eval`, `compile`, `__import__` or the builtins, touches `__dict__`, `__setattr__` or
  `__delattr__`, sets an attribute `TYPE_CHECKING`, or names it in a string, a dict key or a
  keyword argument. The other import rules (`HC-PROC`, `HC-PANDAS`) count it as before. `HC-NET`
  stays a heuristic, as every `HC-*` rule: `__import__`, `importlib` and `http.client` evade it,
  with or without this skip.
* **`CON-FRAME`**: the `start` and `end` of `tests/fixtures/check.json` are an ISO date or datetime
  (UTC when it names no zone), `today`, or `-<N>d` (N days before today, N from 1 to 3650), both
  relative forms at 00:00 UTC of the day the check runs. The recorded `responses` are served as
  they are: a relative date moves the request, never the vendor's rows, so a source that drops rows
  outside the window still needs fixed dates.

`HC-ORDER` applies to plugins only and stays strict: a call whose name starts with `submit`,
`cancel` or `order`, or holds `Order` after a letter or digit, fails on any object, a plain function
of the plugin's own included; only `cancelAnimationFrame` and `cancelIdleCallback` pass.

A warning never fails a build. The secret allow-list is the checker's, not an entry's: only a
file under `tests/fixtures/` or `tests/data/`, and only a value marked `vth-fixture-secret` on its
line or listed in `scan.KNOWN_FAKES`. There is no allow-list for hosts and no `noqa` for these
rules. A secret finding says the value must be treated as leaked and rotated. The scans are
heuristics: they miss an encoded secret and the history scan reads only `git log -p` of the range.
The core reads a plugin's code for `CON-PLUGIN` and runs none of it; the community repository's
mock host (PLG-34, `jsdom`, offline) loads each version and reports what the run does (an uncaught
error, no valid status within 2 s, a host method its permissions do not open) under the same rule
id. The Python-only rule is in section 17.7 (CCR-41-16). The replay of a stream through `append_bars`
(`CON-STREAM`) is in `extensions/check_stream.py`.

### 17.6 The stage check (CCR-41-9)

> Added by CCR-41-9 (PLG-39). The community repository's build judges a package with the
> installer's own rules through a public function, not the installer's private ones.

```python
from vector_trading.services.plugin_stage import StageReport, check_stage

report: StageReport = check_stage(name, stage, kind="execution")  # or "dataset", "connector"
report.ok        # True when the stage would install
report.error     # None, or why it would not
report.version   # the staged version (its dist-info), None when the stage rule refused it
report.package   # the import package, e.g. vth.community_kimnt93.demo
```

`stage` is the folder `pip install --no-deps --target <stage> <entry>` wrote; `name` is the
package's `[project].name` as written (`<owner>.<slug>`, or a legacy name) and `kind` its
`[tool.vth].kind`. `check_stage` applies the stage rule of [Spec 37](37_PLUGIN_PACKAGES.md)
section 6 step 5 (one dist-info and the one import package, and for an id only
`vth/community_<owner_>/<slug_>/` with no `__init__.py` above it, CCR-37-4 and CCR-37-14), then
runs the check child in a new Python process, which loads every entry point of the kind from the
stage, and compares the version it loaded with the staged one. A name normalized to dashes cannot
skip the namespace rule: a stage that holds `vth/` under a name that is not an id is refused. A
kind that is not one of the three is a `ConfigError`. It builds nothing and opens no connection,
and the check child imports the staged code, so it runs only on code the caller trusts. The
installer runs the same two checks (`plugin_check`), so each rule exists once.

### 17.7 The Python-only rule (CCR-41-16)

> Added by CCR-41-16 (FINAL-02); it replaces the native rules of CCR-41-10. A plugin is Python,
> or HTML and JS for a page. Nothing compiled is checked, built or installed.

`PY-ONLY` (step manifest, every entry type; `scan.compiled_findings`) refuses, in every file of the
entry:

* a native library, object, archive or executable by its suffix (`.so` and `.so.<n>`, `.pyd`,
  `.dll`, `.dylib`, `.o`, `.obj`, `.a`, `.lib`, `.exe`), a wheel or egg, WebAssembly, a `.node`
  addon, a `.jar` or `.class` (`contracts.COMPILED_SUFFIXES`);
* a file of any name whose first bytes are an ELF, Mach-O, PE or WebAssembly header;
* the source of a compiled language (`.rs`, `.c`, `.cc`, `.cpp`, `.cxx`, `.h`, `.hh`, `.hpp`,
  `.hxx`, `.pyx`, `.pxd`, `.cu`, `.go`, `.zig`, `.f90`) and a build file (`Cargo.toml`,
  `Cargo.lock`, `build.rs`, `CMakeLists.txt`, `*.cmake`, `meson.build`, `binding.gyp`,
  `setup.py`);
* a `pyproject.toml` with `native` or `languages` in `[tool.vth]`, `ext-modules` in
  `[tool.setuptools]`, a `[tool.maturin]`, `[tool.scikit-build]`, `[tool.cibuildwheel]` or
  `[tool.setuptools-rust]` table, or a `build-backend` other than `setuptools.build_meta`.

The manifest parser refuses `native` and `languages` too (section 5.1), and the installer builds a
package from its source with pip at its commit (section 15.5), so a compiled package is refused
both when it is checked and when it is installed. `rules.py` lists 54 rules; `PY-ONLY` has its
`bad` and `good` fixtures under `check_fixtures/PY-ONLY/`. The checker builds nothing and runs no
author code for this rule.

**Withdrawn (CCR-41-10).** The native packages, the prebuilt wheels of section 15.2, the wheel GET
of section 15.5 and the rules `NAT-LOCK`, `NAT-DEPS`, `NAT-BUILD`, `HC-BUILDNET` and
`HC-NATIVE-NET` (`check_native.py`) are removed. A v1 catalog line that still lists `wheels` is
read, and its wheels are ignored.

### 17.8 One version, and the release it is compared with (CCR-41-20)

> Added by CCR-41-20 (FINAL-5104). A version is a release, one commit (section 15.7). The checker
> refuses the folder a version once was, and a change of code that keeps a released version. Both
> rules are of the step entry, at level fail, for every kind; `check_release.py` holds them.

**`ENT-VERSION-FOLDER`.** A folder at any depth of the entry whose name is `<major>.<minor>.<patch>`, with
or without a leading `v` and a `-...` or `+...` at the end, is refused: one finding for each
topmost folder, which names the manifest that states the version.

**`ENT-RELEASED`.** When the version the manifest states is released, what an install writes must be
what the release writes. That is the payload of the entry, `release.payload(shape, files)`, and two
payloads are compared by `release.payload_digest`:

| Shape | Payload |
|---|---|
| page | every file of `src/` |
| profile | the setup object, `profile` of `src/profile.yaml` |
| execution profile | `src/execution-profile.yaml`, byte for byte: that is what is stored and hashed |
| recipe | `requests`, `hosts` and `sends` of `src/dataset.json` |
| package | every file of `src/`, and `[build-system]`, `[project]`, `[tool.setuptools]` and `[tool.vth]` of `pyproject.toml` |

A setup object, a recipe and the tables are compared as values, so a comment or the order of the
keys changes nothing. `__pycache__` and `*.egg-info` are left out. The README, `assets/`, `docs/`
and `tests/` may change without a new version, and moving the unchanged code of a version folder to
`src/` needs none either. A finding names the commit by its first 12 characters and at most five
files: `src/main.js: 1.0.0 is released at <commit> and ... differs from it`.

The files of the release are read from a git clone with no transport, so nothing is fetched:

1. **The clone** is the one that holds the entry, and the entry's folder in it is its place. A
   caller that checks a copy names both: `check.run(..., repository=DIR, place=PATH)`,
   `--repository DIR --place PATH`; an empty `PATH` is the root of a plugin's own repository.
2. **The commit** is the one the catalog lists for the version (`--catalog index.json`, versions 1
   to 3), else that of the tag `release.release_tag(version, place)`. The commit the catalog lists
   counts, wherever a tag points.
3. **The folder** is the one the catalog names with the commit. With a tag, or with a commit and no
   folder, it is `src/` (for a package also `pyproject.toml`) and then, with a tag, the version
   folder of an older release.

Three outcomes besides a finding and none: a version with no release, an entry in no clone and a
built-in profile have nothing to compare with, and the report says so (`not compared with a release:
<why>`, `Report.not_compared`); a commit the clone does not have, and a missing tag in a shallow
clone, end the check with exit code 2 and `fetch the full history and the tags`; so does a release
that cannot be read. The rule never reports a pass it did not check.

**A yanked version.** When the version the manifest states is yanked in the catalog, or named with
`--yanked <version>`, only the secret scan reads the entry, whatever its kind, and the summary says
so. A yank is the way to stop using a version that breaks a rule and must not change.
