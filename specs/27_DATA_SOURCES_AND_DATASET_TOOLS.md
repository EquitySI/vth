# Spec 27: Data Sources, Download Jobs and Dataset Tools

| | |
|---|---|
| **Status** | Ready. Extends [Spec 14](14_DATA_LOADING_AND_INGESTION.md) (which describes a Rust fetcher for Binance) with a **Python** download layer for several markets, and adds dataset query, statistics and merge. See [D-58 to D-61](24_DECISIONS_AND_OPEN_QUESTIONS.md). Section 10: **built** ([D-117](24_DECISIONS_AND_OPEN_QUESTIONS.md), issue #597): one dataset format for every source and market, with the venue in every dataset's identity. Sections 11.5, 11.6 and 11.8: **built** (issue #602): one writer at a time across processes, and the Rust core reads the dataset files. Section 12: **built** (issue #610): a memory budget for loaded data. The rest of sections 11 and 13: **planned, not built** ([D-119](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-120](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-122](24_DECISIONS_AND_OPEN_QUESTIONS.md), issue #583): bars stay in Parquet and the app's state in SQLite, with the measurements behind that; a read-only SQL box over one dataset; one list of datasets, downloaded or not. Sections 14 and 15: **built** ([D-122](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-131](24_DECISIONS_AND_OPEN_QUESTIONS.md), issues #583, NEXT-20, NEXT-23 and NEXT-27): one dataset per broker market and bar size, holding the symbols of the market's list, `data list --all`, the commands that change a list (15.6), and an alpha that picks its symbols by filtering over several markets (15.7, `tests/python/test_alpha_universe.py`); the screens are Spec 16's. |
| **Milestone** | M3 |
| **Code** | `vector_trading/services/sources/`, `services/downloads.py`, `services/dataset_query.py`, `server/routes/sources.py`, `web/src/pages/` |
| **Depends on** | [26 Python API server and UI](26_PYTHON_API_AND_VITE_UI.md), [14 Data loading](14_DATA_LOADING_AND_INGESTION.md), [07 Market profiles](07_MARKET_PROFILES.md) |

---

## 1. Decisions

| # | Decision |
|---|---|
| D-58 | **Downloading is Python** (`httpx`), not Rust. A download is network-bound and changes with every vendor; the Rust core only ever sees a finished Parquet panel. |
| D-59 | **Sources are plug-ins** behind one small interface (`Source`): `markets`, `groups`, `symbols`, `plan`, `fetch`. Built in: `synthetic` (offline) alone. Every source of a vendor is a plugin (CCR-27-4): `binance`, `dnse`, `yahoo` (global), `tradingview`, `okx`, `bybit`, `hyperliquid`, `dex` (GeckoTerminal pools) and `vietnam`. `vth plugins install <catalog id>` installs one, and section 3.1 gives the catalog id of each. `register_source()` adds another. Changed by CCR-27-1 ([Spec 41](41_EXTENSION_INTERFACES.md), [D-136](24_DECISIONS_AND_OPEN_QUESTIONS.md)): an installed package adds sources through the entry-point group `vector_trading.sources` (planned), `Source` gains `contract_revision` and `load`, and the sources `okx`, `bybit`, `hyperliquid`, `dex` and `vietnam` left core (COM-09); the other four left with CCR-27-4. |
| D-60 | **Vietnam is first-class.** The `vietnam` source lists HOSE, HNX, UPCOM, ETFs, VN30 futures and indices, with the baskets investors actually use (VN30, VN100, HNX30, ...). Every market and symbol carries `tradable`: an index is data only, a covered warrant is excluded by default. Built-in Vietnamese market profiles are provided. |
| D-61 | **Datasets are Parquet** `{id}.parquet` plus a sidecar `{id}.meta.json` recording source, market, interval, symbols, scale and the request, so a dataset can be **refreshed** and so every number has a provenance. Every dataset's sidecar is now `vt.dataset.v2` ([D-117](24_DECISIONS_AND_OPEN_QUESTIONS.md), section 10.5). |

## 2. The panel a download writes

Columns `datetime` (bar **end**, UTC), `symbol`, `open`, `high`, `low`, `close`, `volume`, sorted by
`(symbol, datetime)` with unique `(symbol, datetime)`. Prices are floats in the quote currency.

| Source | Bar end | Price unit |
|---|---|---|
| `binance` (installable) | open time + interval (UTC) | quote asset (USDT) |
| `okx` (installable) | open time + interval (UTC); daily bars ask OKX for `1Dutc`, the day that starts 00:00 UTC | USDT |
| `bybit` (installable) | open time + interval (UTC) | USDT |
| `hyperliquid` (installable) | open time + interval (UTC) | USDC |
| `dex` (installable) | open time + interval (UTC) | USD (the price of the pool's base token) |
| `dnse` (installable) intraday | bar start + 1 minute | stocks VND (the vendor sends thousands; multiplied by 1,000); futures and indices points |
| `dnse` (installable) daily | the market's close of the trading day, 14:45 Asia/Ho_Chi_Minh (07:45 UTC); UPCOM 15:00 (08:00 UTC) | as intraday |
| `vietnam` (installable) intraday | bar start + resolution | VND (the vendor sends thousands; multiplied by 1,000) |
| `vietnam` (installable) daily | the market's close of the day, 14:45 Asia/Ho_Chi_Minh (07:45 UTC); UPCOM 15:00 (08:00 UTC) | VND |
| `yahoo` (installable) daily | 00:00 UTC of the next day (so symbols of different exchanges line up) | listing currency |
| `tradingview` (installable) intraday | bar start + interval (the latest bar only) | listing currency |
| `tradingview` (installable) daily | 00:00 UTC of the day after the trading day, read in the exchange's own time zone (the last 3 bars only) | listing currency |
| `synthetic` | open time + interval | arbitrary |

`synthetic` ships in core and works on a clean start. A source marked *installable* is a package of the
plugin catalog, not part of core: `vth plugins install <catalog id>` installs it
([Spec 41](41_EXTENSION_INTERFACES.md) section 7; the catalog ids are in section 3.1). A dataset of a
source that is not installed stays readable: it is listed, shown, queried, resampled and backtested as
before. Refreshing, following or downloading it says the install command and sends nothing.

A daily bar ends at its market's close, the end of the last session of the market's profile: a
Vietnamese daily bar ends at 07:45 UTC (14:45 Hanoi), and an UPCOM one at 08:00 UTC (15:00 Hanoi). Every
dataset stores `datetime` as `Datetime("ns", "UTC")`
([D-117](24_DECISIONS_AND_OPEN_QUESTIONS.md), section 10).

**The `synthetic` source** serves offline markets, all reproducible with no network: the same symbol, bar size
and time give the same bar in any request window, so a refresh or a second download agrees with the stored
bars. A series is anchored at 2021-01-01 (the first day of the example data) and walks to both sides of it;
bars shorter than a day are drawn inside their daily bar and open and close with it; bars sit on the clock (a
`60m` bar ends on the hour) wherever the request starts. `random-walk` is a geometric random walk with
volatility regimes: no structure, for tests and for trying the platform. `factor-sim` ("Simulated market with
structure") is calibrated for daily bars: eight symbols (`ALPHA` to `HOTEL`) share one market factor with a
calm and a stress regime, and each has its own beta and strength, a slow trend (a latent daily drift with a
half-life of about 34 bars, so momentum and trend following earn) and a fast gap (a mean-reverting term with a
half-life of about two bars, so short-term reversal earns). The demo alphas `demo_momentum`, `demo_reversion`,
`demo_trend` and `demo_blend` in `alphas/` are written for it. It is not market data.

`scale` (request field) multiplies prices: **VN30 futures are quoted in index points**; a contract is
worth `points x 100,000 VND`, and Spec 07 has no contract multiplier, so a download of a futures
market defaults to `scale = 100000` and the panel then holds the value of one contract in VND.

## 3. The Source interface

```python
class Source:
    id: str; name: str; description: str; notes: list[str]
    markets: list[Market]              # id, name, kind, currency, timezone, intervals, domestic
    def groups(self, market) -> list[Group]                      # baskets: VN30, VN100, ...
    def symbols(self, market, group=None, query=None, limit=200) -> list[SymbolInfo]
    def plan(self, request) -> list[Chunk]                        # one request each; the progress unit
    def fetch(self, chunk) -> list[Bar]                           # normalized, bar end in UTC
    def load(self, request, cancel=None) -> polars.DataFrame      # CCR-27-1: the request as one dataset frame
    contract_revision: int = 1                                    # CCR-27-1
    modes: tuple[str, ...] = ("offline", "realtime")              # CCR-27-2: what it can do
    streams: bool = False                                         # realtime: pushed (True) or polled
    def poll_seconds(self, interval) -> float | None              # CCR-27-2: the pace of a polled source
    def download_hosts(self, market_id) -> tuple[str, ...]        # CCR-27-3: the hosts a download of a market contacts
```

> Changed by CCR-27-1 ([Spec 41](41_EXTENSION_INTERFACES.md) section 2.1). `load` is new: by default
> it runs `plan` and `fetch`, drops the bars still forming and returns the columns of section 2 and
> 10.2, sorted and unique. Download jobs still call `plan` and `fetch` for their per-chunk progress.

`Chunk` = `(symbol, start, end)`. The percentage of a job is `chunks done / chunks planned`. The
HTTP layer retries 429 and 5xx with exponential back-off, honours `Retry-After`, spaces requests by a
per-source minimum delay and checks the job's `CancelToken` between requests. A symbol with no data
is **skipped** and reported; the job fails only when no symbol produced data.

> Changed by CCR-27-2 (FINAL-06). `modes` says what a source can do: `offline` loads history (every
> source does), `realtime` can also keep a dataset current. A realtime source is **pushed**
> (`streams = True`, `stream`) or **polled**, and `poll_seconds(interval)` is the wait between two
> polls. `None`, the default, is four polls per bar. Core keeps every answer between 15 s and
> 5 min (`base.poll_wait`), and a dataset with several legs is polled at the pace of its slowest
> source. A feed on a dataset of a source without `realtime` is refused with the command that
> updates it (`vth data refresh ID`).

> Changed by CCR-27-3 (FINAL-5511). `download_hosts(market_id)` is optional and gives the hosts of
> the class by default. A class that names more hosts than one market's download needs says which:
> the package `dnse` gives `api.dnse.com.vn`, `yahoo` gives `query1.finance.yahoo.com`, and `binance`
> the spot or the futures host. A dataset recipe names exactly these ([Spec 41](41_EXTENSION_INTERFACES.md)
> section 17.3). A host that is not in the class's `hosts` is refused.
>
> A push that breaks raises `StreamError` (`sources/base.py`), a `DataError`: the feed counts it as a
> failed poll whatever protocol the source speaks.

> Changed by CCR-27-4 (FINAL-5513). Core ships no source of a market-data vendor: `binance`, `dnse`,
> `yahoo` and `tradingview`, with the MQTT client of `dnse`, are packages like the five before them.
> The interface, the ids, the stored datasets and the bar ends do not change.

### 3.1 Who serves a source id (CCR-27-3, FINAL-5511)

`sources.MOVED` gives each source id that left core the catalog id of its plugin (CCR-27-4):

| Source id | Plugin |
|---|---|
| `binance` | `equitysi/binance-market-data` |
| `dnse` | `equitysi/dnse-market-data` |
| `yahoo` | `equitysi/yahoo-market-data` |
| `tradingview` | `equitysi/tradingview-market-data` |
| `okx`, `bybit`, `hyperliquid`, `dex` | `equitysi/<id>` |
| `vietnam` | `equitysi/vietnam-ssi` |

| The id | Who may serve it |
|---|---|
| has a row, core has no class for it | the package the row names, however it was installed |
| has a row, core has a class for it (no id today; an id that is leaving core) | the package the row names, when its install is proved: the files on disk are those of a reviewed release of the catalog, or a part of the Docker image or the desktop app (`install_proof`, [Spec 33](33_LIVE_CONNECTORS.md)). Until then core's class serves the id |
| has no row, core has a class for it (`synthetic`) | core, always |
| has no row, core has no class for it | the first installed package with that id |

A package that may not serve the id is named in the problems of `vth plugins list` and in the log,
and the source goes on as before; nothing else of the package is lost. The rule is asked for each
class an entry point gives, once per process.
The check of a build and of an install asks only whose package may take the id
(`sources.claim_problem`, which the loader asks too), because a stage has no proof yet; `vth plugins
list` also asks for the proof of an id core has a class for, and names a package without it as
`broken`, with the reason and the command that installs it from the catalog.

A source whose plugin is not installed is refused with the command:
`The data source 'okx' is in the plugin 'equitysi/okx'. Run: vth plugins install equitysi/okx
(datasets already downloaded from it stay readable)`. Every command, schedule, followed feed and API
route that needs the source gives this one message, and no request is made.

**The close of a market without its source.** Resampling a stored dataset, and the check that a daily
bar ends at the close of its profile (10.3), need the time zone and the close of the market.
`sources.MOVED_CLOSES` keeps them for each market of a source that left core, so a stored `dnse` stock
dataset still gives daily bars that end at 14:45 Hanoi time when its plugin is missing. A market that is
neither installed nor in the table counts as closing at 24:00 UTC, so a source never leaves core without
its rows.

**Which source needs a login.** `needs_login` of each item of `vt.sources.list.v1` says whether a
download may need one. The core's own sources need none. An installed source needs none when the
manifest it ships says `credentials = []`; the manifest is the `pyproject.toml` among the files the
package's `RECORD` lists, with the SHA-256 that `RECORD` gives. A package that ships no manifest, one
whose manifest cannot be read and a source that is not installed all count as needing a login. A
worker downloads only from a source that needs none ([Spec 42](42_DISTRIBUTED_MODE.md)); the job
names the package of an installed source, so a worker without it is not chosen.

### 3.2 The socket of a source (CCR-27-3, FINAL-5511)

A source opens a WebSocket only with `open_socket(source, url, **options)` (`sources/ws.py`, also in
`extensions.contracts`). The address must be `wss`, hold no user name and name a host of the class's
`hosts`; anything else is refused with `StreamError` before a socket opens. A redirect is not
followed. `options` are those of the `websockets` library that say how to talk (the `Origin` header,
time limits, sizes, subprotocols); one that says where the socket goes is refused. The package of
`dnse` uses it, and the checker counts a direct import of `websockets` or `websocket` in a dataset
package as `HC-NET`.

## 4. Download jobs

`POST /api/v1/downloads`

```json
{
  "source": "vietnam", "market": "hose", "symbols": ["ACB", "FPT", "VCB"],
  "interval": "1d", "start": "2022-01-01", "end": null,
  "dataset_id": "vn30_daily", "mode": "replace", "scale": null, "live": true
}
```

Returns `202 {job_id, dataset_id}`. The job emits `progress` events
`{phase: "download", percent, label: "FPT 2023-04", chunks_done, chunks_total, rows}`, `log` events for
skipped symbols and retries, and a `result` event
`{dataset_id, rows, symbols, start, end, skipped, size_bytes}`. `mode` is `replace` or `merge`
(upsert on `(symbol, datetime)`, new rows win). Cancelling discards the partial download.
`POST /api/v1/datasets/{id}/refresh` re-runs the recorded request from two days before the last stored bar
to now, in `merge` mode, so that a late correction of a recent bar is merged too. These two days are cut at
the first stored bar: a refresh never adds a bar before the first bar of its symbol, and a symbol that is
new in the dataset (a market's list, section 15.4) starts at the dataset's first bar. Only a `merge`
download that a person asks for with an earlier `start` extends a dataset backwards.

Only **closed** bars are stored: a bar whose end is after the time of the download is dropped, because
its close would still change (look-ahead). Every downloaded dataset has a realtime feed by default
(`live`, section 4.1).

### 4.1 Realtime feed

`live` (default true) starts a **feed job** when the download succeeds (`result.live_job_id`).
The feed runs on its own thread until cancelled, so it never takes a worker from the job pool, and
polls four times per bar, or as often as its source declares (section 3), always between 15 s and
5 min. Each poll

1. merges the bars that closed since the last one into `{id}.parquet`, with the request and the first-bar
   limit of a refresh (section 4; nothing is written when nothing changed), and emits `bar`
   `{new_bars, last, bars[...]}`;
2. emits `quote` `{quotes: [{symbol, price, change_pct, volume, session, at}]}` with the vendor's
   latest prices (the Vietnam market uses the exchange snapshot in VND, Binance the 24-hour ticker,
   OKX, Bybit, Hyperliquid and DEX the snapshots of section 6c, the others the close of the newest
   one-minute bar).

> Changed by CCR-27-1 ([Spec 41](41_EXTENSION_INTERFACES.md) section 2.2). A feed writes bars through
> `append_bars(dataset_id, updates)`: an upsert on `(symbol, datetime)` where the new bar wins,
> never before the dataset's first bar and never a bar that has not ended, under the dataset's
> lock (section 11.5). A package never writes a dataset.

A failed poll is logged and retried; five in a row end the feed. `POST /datasets/{id}/live` starts a
feed (one per dataset), `GET` reports it, `DELETE` stops it, `GET /datasets/{id}/quotes` returns the
latest prices once. Deleting a dataset stops its feed. A feed started by a download or by this route
does not survive a server restart; the dataset keeps its `live` flag. A followed dataset's feed does
(section 4.2).

The feed of a pushed source downloads the bars that closed while it was not connected before every
connection (at least 15 s apart), then reads the push. A bar that closes in the seconds between
that download and the connection is filled in by the next one.

### 4.2 The follow list and its supervisor (CCR-27-2, FINAL-06)

A person can **follow** a downloaded dataset: `vth serve` then keeps it current 24 hours a day, until
the person turns it off. Every follow is **off by default**. Only `vth data follow ID` or the Follow
switch in the row menu of the Datasets page turns one on. A download, a sample, an installed plugin
and a server start turn on none, and a home where nobody followed anything starts no feed.

| Command | Effect |
|---|---|
| `vth data follow ID` | Puts a downloaded dataset on the list. Refuses a dataset that is not downloaded, that has no source, or whose source has no `realtime` mode |
| `vth data unfollow ID` | Takes it off the list; its feed stops, its data stays |
| `vth data follow --list` | The list, and what each feed is doing |

All three answer `vt.data.follow.v1`: `running` (a server supervises this home now), `items`
(`dataset`, `since`, `state`, `restarts`, `error`, `next_try`), and `dataset` and `following` for the
one a command changed. `state` is `starting`, `running`, `waiting` (the feed ended and starts again
at `next_try`), `missing` (the dataset is not downloaded) or `stopped` (no server runs). The commands
change a file and need no server.

A feed is `running` only while the last question to its source was answered (`LIV-R32`,
[Spec 43](43_LOGIC_PROOF.md) section 3.11). It is `starting` while its job has no answer yet or its last
question failed; `error` holds the words of that failure until the next answer. `run_live` tells its job after
each poll (`Job.trouble`), and a source that pushes its bars after each load that comes before a connection. A push
that says nothing, as at night, is no error.

The list is `<data dir>/.follows/list.json` (`vt.follows.v1`), written by a rename under a lock.
`services/follows.py` holds it, and `FollowSupervisor` runs inside `vth serve`. It runs
with or without the scheduler, and a compute worker (`vth serve --node`) runs none. Once a second it compares the list with its feeds:

1. a followed dataset without a feed gets one, the same feed job as section 4.1, one per dataset;
2. a feed that ended starts again after 15 s, then 30 s, 60 s and so on up to 5 min. A feed that
   ran for 10 minutes was healthy, and its next failure waits 15 s again;
3. a dataset taken off the list has its feed cancelled;
4. a followed dataset whose feed a person cancelled (the jobs list, `DELETE /datasets/{id}/live`, a
   deleted dataset) leaves the list, so that nothing starts it again;
5. whether the source of a feed answers comes from `Job.trouble`, and what changed goes to `status.json`
   beside the list, which `--list` reads.

One server at a time supervises a home (`supervisor.lock`, freed by the system when the server
dies). After a restart or a kill the next server reads the list and starts the same feeds. Each feed
first loads from the last stored bar, and every write is the upsert on `(symbol, datetime)` of
section 4.1, so a restart leaves no gap and no duplicate row. The clock is injected, so the tests
drive the pauses without waiting.

**Outbound.** A followed dataset is standing traffic: every 15 s to 5 min, or one open push
connection, its own source gets the symbols, the interval and the time window of a download. It
reaches the hosts of that source only.

**A scheduled refresh of an offline dataset** is not part of the supervisor: a command schedule runs
`vth data refresh ID` at the times of a cron expression.

## 5. Dataset tools (`dataset_query.py`)

| Function | Endpoint | Result |
|---|---|---|
| **query** | `POST /datasets/{id}/query` | Rows with a column selection, symbols, time range, **filters**, sort and paging; `total` is the count before paging |
| **stats** | `GET /datasets/{id}/stats` | Overall facts, per-column description, per-symbol statistics (rows, period, first and last close, return, drawdown, volatility per bar, average value traded, gaps, zero-volume bars) and **data-quality** counters (duplicates, non-positive prices, `high < low`, price outside the bar range, nulls) |
| **values** | `GET /datasets/{id}/values?column=` | Distinct values with counts, for filter pickers |
| **merge** | `POST /datasets/merge` | `union` stacks datasets (dedupe on the keys; `prefer` first or last), `join` adds the columns of the other datasets to the first on `(datetime, symbol)` (`inner`, `left` or `outer`; colliding names get `_{dataset}`); returns a preview and stats of the result, and writes a new dataset with `save_as` |

Filter operators: `eq ne gt ge lt le in not_in between contains starts_with is_null not_null`. Column
names are checked against the dataset's schema and values are coerced to the column type, so a filter
can only reduce rows.

A union refuses a name that two venues hold unless `rename_map` separates them, so two venues never
become one price series ([D-117](24_DECISIONS_AND_OPEN_QUESTIONS.md), section 10.4).

## 6. Vietnam markets

DNSE (`dnse`, section 6b) is the preferred Vietnamese source: it has the realtime stream and a deeper
minute history. Neither it nor the `vietnam` source below is built in: they are the plugins
`equitysi/dnse-market-data` and `equitysi/vietnam-ssi`, and keep the source ids `dnse` and `vietnam`.
Datasets already downloaded from them stay readable without them.

**Hosts.** The `vietnam` source reads public market data from two SSI iBoard hosts, with no key and no
login (the plugin `equitysi/vietnam-ssi`):

| Host | Requests |
|---|---|
| `iboard-api.ssi.com.vn` | Bar history: `GET /statistics/charts/history?resolution=&symbol=&from=&to=`, with `resolution` `1` (minute) or `1D` and `from`/`to` in Unix seconds. |
| `iboard-query.ssi.com.vn` | Symbol lists: `GET /stock/exchange/{hose\|hnx\|upcom}` and `GET /stock/group/{group}` (kept for 30 minutes). Quotes: `GET /stock/{symbol}` for a stock or ETF, `GET /exchange-index/{symbol}` for an index. |

The source sends the symbol, the interval, the date range and the exchange or group name, and sets
the headers `User-Agent: vth/<version> (research; +<public repository URL>)` (`USER_AGENT` in
`vector_trading/services/sources/base.py`: the version of `vector_trading.version` and
`PUBLIC_REPOSITORY` of `vector_trading/product.py`, [Spec 36](36_PRODUCT_NAMES.md) section 3.2) and
`Accept: application/json`. No key, login or account data is sent. The HTTP library also sends
`Host`, `Accept-Encoding` and `Connection`, sends back a
cookie that a host set on the same client, and follows a redirect to the address it names. These
endpoints are **unofficial** and may change or stop answering without notice. Check SSI's terms of
use before relying on them.

| Market (`vietnam`) | Symbols | Notes |
|---|---|---|
| `hose` | stocks and ETFs of HOSE (about 410) | groups VN30, VN100, VNMID, VNSML, VNALL, VNDIAMOND, VNFINLEAD, VNX50; covered warrants excluded |
| `hnx` | HNX stocks (about 300) | group HNX30 |
| `upcom` | UPCOM stocks (about 800) | |
| `etf` | ETFs | |
| `futures` | `VN30F1M`, `VN30F2M`, `VN30F1Q`, `VN30F2Q` (continuous contracts) | `scale` 100,000, shorting allowed |
| `index` | VNINDEX, VN30, VN100, HNXIndex, HNX30 | **not tradable**, data only |

The official profile plugins ([Spec 07](07_MARKET_PROFILES.md) section 5.0) `vn_stock_hose`, `vn_stock_hnx`, `vn_stock_upcom`, `vn_futures_vn30` (VND,
`Asia/Ho_Chi_Minh`, sessions 09:00-11:30 and 13:00-14:45, Monday to Friday, lot 100 for stocks). Within
the scope of Spec 07 (D-31) they do **not** model T+2 settlement, the 0.1 % sell tax, price bands or
margin; their fees are the broker commission and a user who wants the tax raises `taker_fee_bps`.
Fees are approximations to verify against the broker's schedule.

## 6a. The OHLCV store (`vt-io`, Rust)

Datasets are one file per download. The **OHLCV store** is the other view: every bar of every market
and source, kept by the Rust crate `vt-io` on the Polars crate and reached from Python as
`_core.Store` (`vector_trading/services/ohlcv.py` only carries data across the binding; D-66).

**Two bar sizes, every venue apart.** The store keeps exactly two bar sizes, `1m` and `1d`. Bar sizes
are minutes and days everywhere in the services layer (`1m 5m 15m 30m 60m 120m 240m 1d`; an hour is
`60m`; D-67): any other size is **resampled** from `1m` when a panel is built. Each bar size is kept
time-major, sorted by `(datetime, source, market, symbol)`, and split into Parquet files by period of
the bar end. One source and market at one bar size is one dataset of the store (section 10.4):

```text
data/store/1m/2026-11-17.parquet     one file per UTC day
data/store/1d/2026.parquet           one file per UTC year
```

A subfolder of `data/`, so it is never listed as a dataset. The bar size is the folder, so a file has
no `interval` column; a read adds it back.

| Column | Meaning |
|---|---|
| `datetime` | bar end, UTC (the contract of Spec 03) |
| `source`, `market` | where the bar came from (`dnse` / `futures`) |
| `symbol` | the vendor's symbol (`BTCUSDT`) |
| `instrument` | the **panel name**: the symbol plus the market's `suffix` (`.PERP` for Binance perpetuals), so spot `BTCUSDT` and `BTCUSDT.PERP` are two instruments of one symbol |
| `open` .. `volume` | the bar, as downloaded (already multiplied by `scale`) |
| `scale` | the multiplier applied at download (100,000 for VN30 futures) |

**Append = tail dedupe.** Realtime bars repeat: a bar is re-sent while it forms and again when it is
corrected, so duplicates only ever sit in the newest minute. An append (key `source, market, symbol,
datetime`, last write wins) dedupes the new rows among themselves, finds where they start in the file
by binary search and compares only that slice; the head of the file is reused and the newest
partitions stay in memory. It returns the number of rows that were new or **changed**; an identical
repeat rewrites nothing. A backfill of an old day rewrites that day's file only. Files are replaced
atomically (write, then rename). Measured in `docs/benchmarks/dataset-append.md`: an append of a
100-symbol tick costs about the size of the batch plus one file write, whatever the history, where
rewriting one file grew from 0.4 s to 20 s between 1M and 20M rows.

**Python binding.** `store.ingest(columns, source, market, interval, suffix, scale)` takes bars as
column lists (the buffer of a download or of a live feed: a list of bars goes to Rust without a Python
table in between). A panel comes out as the Rust `DataFrame` (its columns are `Series`):
`store.panel(selection, closes) -> (DataFrame, summary)`, where `closes` maps `(source, market)` to the
`(time zone, "HH:MM")` of its close. A raw table that cannot satisfy the panel contract
(the spot and the perpetual of one symbol share a name; `1m` and `1d` coexist) comes out as a dict of
columns: `select` (sorted and paged in Rust, with the total), `catalog`. `remove`, `stamp` (changes
whenever a file changes; keys the rebuild of an alpha's `data_{alpha}`). Bars of the earlier
single-file store (`store/ohlcv.parquet`) are moved into the two datasets on first use; bars of any
other size are kept aside in `store/legacy/`.

**Merging.** Picking several instruments of one dataset merges them into one frame:
`1m` of `VN30` plus `1m` of `VN30F1M` is `panel({"instruments": ["VN30", "VN30F1M"], "interval":
"1m"})`, one `DataFrame` sorted by `(symbol, datetime)`. Add `align_to` to put them on one grid
(below). Whole datasets (downloaded files) merge with the union/join tools of section 5.

**Selection.** Fields narrow (AND), the values of one field widen (OR): `symbols` (vendor symbols:
`BTCUSDT` matches spot and perpetual), `instruments` (exact panel names), `markets`, `sources`, `interval`,
`start`, `end`, and `filters` on any column with the operators of section 5.

**Panel.** A panel has one bar size and one name per instrument, so a selection that spans intervals,
or one instrument name in two markets or sources, is an error that says how to narrow it. Markets close
at different times (Hanoi 07:45 UTC, Bitcoin 00:00 UTC), so a panel may name a **clock**
(`align_to`): its bar ends become the panel's, and every other instrument is stamped on them with its
**latest bar that had already closed** (a backward as-of join, never a later bar), no older than
`tolerance_hours` (default the larger of four bars and five days). `age_s` says how old each stamped bar is
(0 for the clock). An alpha then reads another instrument with `ta.ref(close, symbol="VN30")`.
`save_as` writes the panel as a dataset whose sidecar holds the selection (`origin.type` `panel`, section
10.5: it is not refreshable from a vendor) so any backtest, optimization or viewer can use it.

**Bar sizes.** The same instrument can be stored at several sizes (1m and 1d). A panel has one size,
`interval`, and each instrument is read at one stored size (`read_at` names it; otherwise the exact
size, else the coarsest finer size that divides the panel's, else, with a clock, the finest coarser
size):

* **Resampled** (stored finer than the panel): a bar's period is `[end - size, end)`; the bucket is the
  UTC period of the panel's size holding its start; the new bar has the first open, highest high, lowest
  low, last close and summed volume, and **ends where its last bar ended**. A **daily** bar ends at its
  market's close instead (section 10.3), or where its last bar ended when that is later, so every symbol
  of one market shares the day's time. A symbol's newest bucket is kept only once its period is over
  (a bar still forming is not data), so the last day of a market that closes before midnight UTC appears
  when the next day's first bar does. A series that starts mid-bucket gives one partial first bar.
* **Stamped** (stored coarser, needs a clock): the clock's bars carry the instrument's latest bar that
  had already closed (backward as-of, never a later one), with `age_s` the age. A daily index beside
  1-minute futures is one value per day, repeated on that day's bars and one day old.
* An instrument that is the clock must be at the panel's size or finer.

**Data recipe.** `@register_alpha(name, description, data={...})` declares what the alpha's `df` is
built from. The keys are those of a selection (`instruments`, `interval`, `read_at`, `align_to`,
`tolerance_hours`, `start`, `end`) and are validated when the file is imported (`host/recipe.py`); the
recipe is plain data, so the alpha stays pure. A run that names no dataset builds the panel into the
dataset `data_{alpha}` (rebuilt when the recipe or the store changed since, reused otherwise), so a
backtest, an optimization and a causality check read current bars. A run that names a dataset ignores
the recipe. The UI generates the recipe and pins `read_at` for every instrument not stored at the panel's
size, so the alpha keeps reading the same bars when finer data arrives later.

**New alpha.** `POST /alphas` takes `{name?, template, data?, description?}`. Without a name a readable
random one (`amber_falcon`) is chosen that no file or registered alpha uses; `GET /alphas/suggest-name`
gives one and `POST /alphas/preview` returns the source without creating it. With `data`, the templates
are `blank`, `trend`, `mean_reversion`, `spread` (the target against a reference instrument) and
`cross_sectional`; the target is the clock, or the first instrument. The source starts with the `data=`
block and a comment that says what `df` holds.

Routes: `GET /ohlcv/catalog`, `POST /ohlcv/query`, `GET /ohlcv/bars`, `POST /ohlcv/panel` (preview, or
save with `save_as`), `POST /ohlcv/delete` (refuses an empty selection), `POST /ohlcv/sync`.

Binance (the plugin `equitysi/binance-market-data`) has two markets: `spot-usdt` and `perp-usdt` (USDT-margined perpetuals, suffix `.PERP`, profile
`binance_perp`: shorting allowed, leverage 3; funding, margin calls and liquidation are not modelled).

## 6b. DNSE (`dnse`, D-68)

Public market data of the DNSE price board, **no login**. Verified against the live service. The source is
the plugin `equitysi/dnse-market-data` (CCR-27-4); what follows is what core relies on.

| What | How |
|---|---|
| History | `GET https://api.dnse.com.vn/chart-api/v2/ohlcs/{stock|derivative|index}?symbol=&resolution=&from=&to=` with `resolution` `1` (minute) or `1D`, `from`/`to` in Unix seconds. One call returns the range as arrays `t o h l c v` (`t` null when empty). `t` is the bar **start**: a minute bar ends a minute later; a daily bar is dated at the Hanoi trading day and ends at its market's close (14:45, 07:45 UTC; UPCOM 15:00, 08:00 UTC). The vendor's `60` (hour) is refused, only `1H` works, so the source serves `1m` and `1d` and the panel resamples. |
| Units | Stock prices are in thousand VND (x1,000 here); indices and futures are points (a futures contract is points x 100,000 VND, the market's `default_scale`). |
| Depth | `1m`: stocks about 3 months, `VN30F1M` since 2019, indices since 2020. `1d`: 2010-2014 onward. A minute without a trade has no bar. The planner clamps stock minutes and says so in the job log. |
| Catalog | `chart-api/symbols?type=HOSE|HNX|UPCOM|VN30|VN100|HNX30|index`; futures `VN30F1M 2M 1Q 2Q`. |
| Realtime | MQTT 5 over WebSocket, `wss://datafeed-krx.dnse.com.vn/wss`, anonymous, topic `quotes/krx/mdds/v2/ohlc/{stock|derivative|index}/{1|1D}/{symbol or +}`, protobuf: field 1 bar start, 2-5 open high low close (float32), 6 volume, 7 symbol. A bar is re-sent on every trade of its minute (open, high, low, close and volume so far); the broker replays the last bar of each topic on subscribe. |
| LightSpeed | `datafeed-lts.dnse.com.vn` and the trading API need a customer login (anonymous connect answers "not authorized", code 135), so they are **not** used; the web feed above is. |

**Live stream** (`downloads.run_stream`). Updates are buffered in a list keyed by bar (the latest
update wins). A bar whose period is over is **closed**; closed bars go to the store in one `ingest`
call and into the dataset file, and one `bar` event reports them; a bar still forming is never stored
(D-62). A late correction of an older bar replaces it in the store. `quote` events carry the latest
prices. A broken link is retried; five failures in a row end the feed. A source that pushes bars sets
`streams = True`; the others are polled as before.

## 6c. Crypto sources: OKX, Bybit, Hyperliquid and DEX pools

Four sources read public crypto market data over HTTPS, with no key and no login. They are not built in:
each is a plugin (`equitysi/okx`, `equitysi/bybit`, `equitysi/hyperliquid`, `equitysi/dex`),
installed with `vth plugins install equitysi/<name>`, and datasets already downloaded from one stay readable without it. Each serves
`1m` and `1d`; the panel resamples other sizes (section 6a).

| Source | Market | Symbols | Panel name |
|---|---|---|---|
| `okx` | `spot-usdt` | OKX spot ids, `BTC-USDT` | the id |
| `okx` | `perp-usdt` | USDT-margined linear swaps, `BTC-USDT-SWAP` | the id (it already differs from the spot id) |
| `bybit` | `spot-usdt` | `BTCUSDT` | the symbol |
| `bybit` | `perp-usdt` | USDT-margined linear perpetuals, `BTCUSDT` | `BTCUSDT.PERP` (suffix `.PERP`) |
| `hyperliquid` | `perp-usdc` | coin names, `BTC`, mixed case kept (`kPEPE`) | `BTC.PERP` (suffix `.PERP`) |
| `hyperliquid` | `spot-usdc` | USDC pairs, `HYPE/USDC`, or the vendor's `@<index>` | the symbol |
| `dex` | `pools` | `<network>:<pool_address>`, `eth:0x88e6...`; the network is lower-cased, the address keeps its case | the symbol |

Each source has a `MAJORS` group; `dex` has trending-pool groups instead (`trending` for all networks,
then `eth`, `solana`, `base`, `arbitrum`, `bsc`, `polygon_pos`).

**Units.** A bar ends at its open time plus the interval (section 2). Volume is in the base asset:
column 5 of an OKX spot candle, column 6 (`volCcy`, base coin rather than contracts) of an OKX swap
candle, column 5 of a Bybit kline, `v` of a Hyperliquid candle. GeckoTerminal sends USD volume; the
`dex` source divides it by the bar's close, an estimate in base tokens.

**OKX**, host `www.okx.com`:

| Purpose | Request |
|---|---|
| Symbol list (kept for 1 hour) | `GET /api/v5/public/instruments?instType=` with `SPOT` or `SWAP` |
| Bars | `GET /api/v5/market/history-candles?instId=&bar=&after=&limit=100`, `bar` `1m` or `1Dutc`, `after` the chunk's end in Unix milliseconds. A chunk is 100 bars. When it returns nothing, or the chunk ends within the last two days and its newest bar is older than two bars before the chunk's end (or now), the same query goes to `GET /api/v5/market/candles`. |
| Quotes | `GET /api/v5/market/tickers?instType=` |

**Bybit**, host `api.bybit.com`:

| Purpose | Request |
|---|---|
| Symbol list (kept for 1 hour) | `GET /v5/market/instruments-info?category=&limit=1000`, `category` `spot` or `linear`, then each further page with `&cursor=` |
| Bars | `GET /v5/market/kline?category=&symbol=&interval=&start=&end=&limit=1000`, `interval` `1` or `D`, `start` the chunk's start and `end` its end minus 1, in Unix milliseconds. A chunk is 1,000 bars. |
| Quotes | `GET /v5/market/tickers?category=` |

**Hyperliquid**, host `api.hyperliquid.xyz`: every request is `POST /info` with a JSON body and no
query string.

| Purpose | Body |
|---|---|
| Symbol list (kept for 1 hour) | `{"type": "meta"}` (perpetuals), `{"type": "spotMeta"}` (spot pairs and token names) |
| Bars | `{"type": "candleSnapshot", "req": {"coin", "interval", "startTime", "endTime"}}`, `interval` `1m` or `1d`, times in Unix milliseconds (`endTime` is the chunk's end minus 1). `coin` is the perpetual's name, or for spot the vendor's coin id found through `spotMeta`. The vendor keeps 5,000 candles per coin and interval, so a chunk is 5,000 bars, and a start before now minus 5,000 bars is moved there when the range ends after it (the job log says so). An answer of HTTP 500 with the body `null` means an unknown symbol and is not retried. |
| Quotes | `{"type": "metaAndAssetCtxs"}` (perpetuals: mid price, else mark, else oracle; change against the previous day; daily notional volume), `{"type": "allMids"}` (spot: mid price only; `spotMeta` first when a coin id is not known yet) |

**DEX pools**, host `api.geckoterminal.com`, every path under `/api/v2`:

| Purpose | Request |
|---|---|
| Symbol list (not kept) | `GET /networks/trending_pools`, `GET /networks/{network}/trending_pools`, or with a search text `GET /search/pools?query=` plus `&network=` when a network group is chosen; each with `include=base_token,quote_token,dex`. The search text is sent as typed. |
| Bars | `GET /networks/{network}/pools/{pool}/ohlcv/{minute\|day}?aggregate=1&before_timestamp=&limit=1000&currency=usd`, `before_timestamp` the chunk's end in Unix seconds minus 1. A chunk is 1,000 bars. The public API serves the last 180 days: an earlier start is moved to now minus 180 days (the job log says so), and a range that ends by then is refused. |
| Quotes | `GET /networks/{network}/pools/{pool}` for one pool, `GET /networks/{network}/pools/multi/{pool,pool,...}` for up to 30 pools of one network |

The network and the pool address go into the URL path, so they are checked first: a network is
lower-case letters, digits, `_` and `-`; an address is letters, digits, `_`, `.`, `-` and `:`, and
not `.` or `..`.

**What is sent.** The four sources send only the fields of the tables above: the symbol
(instrument id, coin or pool address), the interval, the time range of a chunk, the page size and
cursor, the market's category or instrument type, the network and the search text. They set the
headers `Accept: application/json` and
`User-Agent: vth/<version> (research; +<public repository URL>)` (`USER_AGENT` in
`vector_trading/services/sources/base.py`, the user agent of Spec 36 section 3.2 (D-93), which
every build sends); a Hyperliquid request adds `Content-Type: application/json` and
`Content-Length` for its JSON body. No key, login, account or wallet data is sent. As for the
`vietnam` source (section 6), the HTTP library also sends `Host`, `Accept-Encoding` and
`Connection`, sends back a cookie that a host set on the same client, and follows a redirect to the
address it names.

**Spacing.** Every request is retried up to four times on a network error and on HTTP 429, 500,
502, 503 and 504 (section 3). `dex` waits at least 2.1 s between requests and, after a 429, 5, 10,
20 and then 30 s, or longer when `Retry-After` asks (at most 30 s). OKX (0.12 s), Bybit and
Hyperliquid (0.1 s) set a minimum delay only on a client they create themselves, as for a symbol
list; a download hands every source one client without a delay (`run_download` in
`services/downloads.py`), so during a download only `dex` requests are spaced.

## 6d. Panel names of a download (CDATA-02)

A download can give its symbols other names in the panel, and take symbols of several sources
(`services/downloads.py`).

* **`symbol_map`** `{vendor symbol: name}` names single symbols; **`symbol_template`** names the
  others with the placeholders `{symbol}`, `{source}` and `{market}` (`{symbol}_{source}`); a symbol
  that neither names keeps the vendor's symbol. Another placeholder is an error.
* A new name is trimmed and upper-cased and must match `^[A-Z0-9][A-Z0-9_.-]{0,63}$`. Keeping the
  vendor symbol is allowed whatever its characters (`^GSPC`, `eth:0x88e6...`, `HYPE/USDC`), so a
  template that keeps a `:` or a `/` is refused: name such symbols with `symbol_map`.
* Symbols and map keys are spelled the source's way (`normalize_symbol`): upper case, except that
  `hyperliquid` keeps mixed-case coins and `@` ids and `dex` lower-cases only the network.
* **`legs`** is a list of `{source, market, symbols, symbol_map, symbol_template, scale, start}`
  (`source`, `market` and `symbols` required), one per source and market. A request with legs sets
  none of `source`, `market`, `symbols`, `symbol_map` or `scale` outside them; a `symbol_template`
  outside them is every leg's default. All legs share `interval` and `end`. At most 500 symbols per
  download.
* **One name, one feed.** A panel name belongs to one `(source, market, vendor symbol)`. Two feeds
  under one name are an error, also in `merge` mode against the feeds the dataset already holds. The
  API checks it before it queues the job (a 422), and `run_download` checks it again before the
  first request, so a collision costs no request.
* **Sidecar.** One leg is a `venue` dataset; several legs are a `panel` whose sidecar records each leg
  and each instrument's venue (section 10.5), listed with `source` `composite` and market `multi`. A
  dataset with several legs has one bar size. Refresh re-runs each leg under its own names from its own
  newest bar; the live feed of a dataset with several legs is always polled, even when one vendor can
  push bars. The OHLCV store gets each leg under its own source and market.
* **Merge rename.** `POST /datasets/merge` takes `rename_map` `{dataset id: prefix}` (`"BYBIT_"`) or
  `{dataset id: {symbol: name}}`; new names follow the rule above, and a name a rename gives must come
  from one symbol of one dataset.

## 7. UI

* **New alpha** (`/alphas/new`): *Select datasets* (every stored series, an instrument at a bar size, filtered by market, bar size and search; tick any), *Transform & merge* (panel bar size, clock, read-at per instrument, max age, period; the panel is previewed as it is built with a badge per instrument: as stored, resampled from, stamped from), *Alpha code* (a readable random name with a re-roll, a template, the generated source with the data block tinted). Create opens Alpha Studio on the alpha's own data.
* **OHLCV store** (`/ohlcv`): market and source chips, an interval, a symbol search and column filters over the one frame; tick instruments; *Bars* (paged rows), *Chart* (candles) and *Panel for backtests* (choose the clock, preview the aligned panel and its per-instrument row counts, save it as a dataset).
* **Datasets** lists datasets with source, interval, rows, period and actions View, Refresh, Delete.
* **Download** (`/datasets/download`): source, market (Vietnam first), a symbol picker with search, quick groups (VN30, ...) and a selected list, interval, period, dataset name, mode. A progress bar shows the percent, the current symbol and the row count; the job keeps running when the page is left.
* **Jobs tray** (all pages): running jobs with percent and Stop; a live feed shows as *realtime feed*.
* **Dataset viewer** (`/datasets/:id`): *Data* (columns, symbol, period, filter builder, sort, paging), *Stats* (overview, per-symbol table, quality), *Chart* (candles), *Merge* (choose datasets, mode, keys; preview; save), *Live* (latest prices, Go live / Stop). The Download page has a *Keep it live* option, on by default.

## 8. Tests

What core does with a source is tested on the made-up source of `tests/fake_vendor.py`, which answers
through `httpx.MockTransport` on the made-up host `vendor.example` (no network): requests in windows,
bar-end times, retry on 429 and 5xx, skipped symbols, cancellation. The parsing of a vendor's answer is
tested in the vendor's plugin. Services and routes are tested with it and with the offline `synthetic`
source. `tests/python/test_moved_source_closes.py` holds the closes of every source that left core
(section 3.1), and `tests/python/test_sources_missing.py` a home whose stored datasets have no source.
`scripts/smoke_sources.py` calls the real vendors (run by hand, not in CI); without their plugins it
prints the commands that install them and stops.

`tests/services/test_follows.py` drives the supervisor with a fake clock and fake feeds, and once with
a real `vth serve` that is killed and started again on a temporary home (section 4.2).

## 9. Tasks

| ID | Task |
|---|---|
| DATA-01 | Source interface, HTTP layer, registry, `synthetic` |
| DATA-02 | `vietnam`, `binance`, `yahoo` sources |
| DATA-03 | `downloads` service: planning, progress, Parquet + sidecar, merge mode, refresh |
| DATA-04 | `dataset_query`: query, stats, values, merge |
| DATA-05 | Routes, schemas, OpenAPI |
| DATA-06 | Vietnamese profiles |
| DATA-07 | Realtime: quotes, closed-bar rule, live feed job |
| FINAL-06 | Source `modes`, `poll_seconds`, the follow list and its supervisor (section 4.2) |
| CDATA-01 | `okx`, `bybit`, `hyperliquid` and `dex` sources (section 6c) |
| CDATA-02 | Download legs, `symbol_map`, `symbol_template` and merge `rename_map` (section 6d) |
| WEB-D1 | Download page, jobs tray |
| WEB-D2 | Dataset viewer: data, stats, chart, merge |

## 10. One dataset format for every source

> Built ([D-117](24_DECISIONS_AND_OPEN_QUESTIONS.md), issue #597).
> [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) is unchanged: its columns, types and time rule are the
> format, and the other specs and the code are brought to it.

### 10.1 What was compared, and what differed

Specs 03, 14 and 27 were read against each other and against the code on 2026-12-06: the sources in
`vector_trading/services/sources/`, `services/downloads.py`, `services/dataset_query.py`,
`services/ohlcv.py`, `services/data.py` and `crates/vt-io/src/store.rs`.

| # | Topic | What differed before the build | Fix |
|---|---|---|---|
| 1 | Columns | [Spec 14](14_DATA_LOADING_AND_INGESTION.md) section 8 says the Binance fetcher writes `quote_volume` and `trades`. That Rust fetcher and `vth data fetch` are gone, and every source of this spec writes seven columns (`Bar` in `sources/base.py`) | The seven columns of 10.2 from every source. Other numeric columns come only from an import or a merge and pass through, as Spec 03 section 1.1 says |
| 2 | Types | A download, a refresh and a live feed (`downloads._SCHEMA`), a merge (`dataset_query._TIME`) and `data sample` store `datetime` as `Datetime("us", "UTC")`. An OHLCV panel stores `Datetime("ns", "UTC")` (the Rust panel), as Spec 03 section 1.1, the store and the engine do | Every dataset file stores `Datetime("ns", "UTC")`; a reader still accepts another unit or zone and converts it, as it does today |
| 3 | Daily bar end, Vietnam | `dnse` and `vietnam` end a daily bar at 15:00 Asia/Ho_Chi_Minh (08:00 UTC, `DAILY_CLOSE`). The Vietnamese profiles end their last session at 14:45, so Spec 03 section 1.3, and a date-only import with that profile (Spec 14 section 3), give 07:45 UTC | One rule (10.3): a daily bar ends at its market's close: 14:45 Asia/Ho_Chi_Minh (07:45 UTC), and 15:00 (08:00 UTC) for UPCOM, whose profile trades until then |
| 4 | Daily bar end, resampled | A daily bar resampled from minutes ends "where its last bar ended" (section 6a). A stock whose last trade of the day was at 10:12 gets a daily bar that ends at 03:13 UTC, so the symbols of one market no longer share a daily time | The resampled daily bar ends at the market's close too, and never before its last minute bar ends |
| 5 | Daily bar end, `yahoo` | `yahoo` ends a daily bar at 00:00 UTC of the next day. Spec 03 section 1.3 asks for the profile's close, but the `global` market mixes exchanges and has no single close | Kept, as the close of the `global` market (10.3). It is never earlier than the end of any exchange's trading day of that date |
| 6 | Metadata | Four shapes, none with a `schema` field. Spec 14 section 8.3 describes `vt.dataset.v1` (a `recipe`, `created_at`, a symbol count), which no code writes. A download writes `{id, source, market, interval, symbols, scale, legs, created, updated, request, skipped, live, engine}`. A merge writes `{id, merged_from, mode, rename_map, updated}`, with `updated` ending in `+00:00` rather than `Z`. An OHLCV panel writes `{id, ohlcv, instruments, created, updated, engine}`, and an alpha's data recipe (`ohlcv.build_for_alpha`) adds `recipe_key` and `alpha` to it. `data sample` and `data import` write no sidecar, though Spec 14 says they do | One sidecar, `vt.dataset.v2` (10.5), written for every dataset by every writer |
| 7 | Bar size spelling | The example of Spec 14 section 8.3 and the mock data of [Spec 16](16_WEB_UI.md) section 18.12 store `"1h"`; D-67 spells stored sizes in minutes and days (`60m`) | The sidecar and every list use the canonical size: `1m 5m 15m 30m 60m 120m 240m 1d` |
| 8 | The venue in a dataset's identity | A union merge (section 5) dedupes a symbol that two datasets share on `(datetime, symbol)`, keeping the first or the last row. `BTCUSDT` of Binance and `BTCUSDT` of Bybit then become one price series that switches venue from bar to bar | A union refuses a name that two venues hold unless `rename_map` separates them (10.4). Two datasets of one venue still dedupe as today |
| 9 | "Dataset" in the store | Section 6a calls the store's `1m` and `1d` "one dataset per bar size", each holding every venue | Wording: the store holds one dataset per source, market and bar size, kept in files per bar size. Its keys already include `source` and `market` |
| 10 | Several venues in one file | A download with legs (section 6d) writes the bars of several sources into one dataset, recorded as `source: composite` | Such a file is a panel (`kind: "panel"`, 10.4): every instrument records its venue, and one name never holds two venues (the rule of section 6d) |
| 11 | Prices of a futures leg | A Vietnamese futures download multiplies prices by `scale` 100,000 (section 2), because a `spot` profile has no multiplier. A `future` profile ([Spec 07](07_MARKET_PROFILES.md) section 10) multiplies by `contract_multiplier`, so a scaled dataset in a futures leg would count the multiplier twice | The sidecar records `scale` per instrument; a `future` leg needs `scale` 1 and is refused otherwise ([Spec 10](10_BACKTEST_ENGINE.md) section 13.7) |
| 12 | Mock and sample data | The mock data of Spec 16 (sections 18.3, 18.12 to 18.15 and 18.25) showed `"interval": "1h"`, the market id `crypto`, an `instrument` of `spot`, a 16-digit fingerprint, lists of strings where `ohlcv catalog` returns counts, and markets counted without their venue. The output captured in [Spec 30](30_MOBILE_REMOTE.md) section 6.10.7 also has a 16-digit fingerprint and `modified` in microseconds with `+00:00`. The code writes `60m`, the market ids of this spec, `vt1:` plus 64 hex digits (`fingerprint_file`), and `Z` to the second | Corrected in Spec 16; Spec 30 gets a note, because its sample came from an older build |
| 13 | Markets in one panel | Spec 03 section 1.2 rule 5 (D-11) allows one market and one profile per panel; section 6a builds panels from several markets and sources on a clock | Not a format difference, and Spec 03 is frozen: open as [Q-26](24_DECISIONS_AND_OPEN_QUESTIONS.md) |
| 14 | Atomic writes | A download writes its Parquet file and its sidecar atomically. A merge writes its sidecar in place (`write_text`), and an OHLCV panel writes both files in place (`ohlcv.materialize`), so a crash can leave a file without a sidecar or a half-written one | Every writer writes the Parquet file, then the sidecar, each atomically (`write_parquet_atomic`, `write_text_atomic`), as Spec 14 section 8.3 asks |
| 15 | Dataset ids | Spec 14 section 8.3 allows `^[a-z0-9_]{1,64}$`; the code accepts `^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$` (`data.ID_RE`), and the datasets of section 6d use `.` and `-` | The code's rule, stated in 10.5. An id is a name only: the venue and the bar size are in the sidecar, whatever the id says |

**The same in every source:**
- the bar end of an intraday bar (its start plus its size, in UTC);
- the closed-bar rule (no bar still forming is stored);
- prices in the market's currency after the source's unit conversion, and volume as the traded quantity;
- the order and the unique key `(symbol, datetime)` of a dataset;
- the naming rule of 10.3, which every source already follows;
- the store's key `(source, market, symbol, datetime)`, which already keeps venues apart.

### 10.2 Columns and types

Every dataset file, from any source and any market, has these columns:

| Column | Polars type | Required | Rule |
|---|---|---|---|
| `datetime` | `Datetime("ns", "UTC")` | yes | The bar's end (10.3) |
| `symbol` | `String` | yes | The instrument name (10.3) |
| `open`, `high`, `low`, `close` | `Float64` | yes | In the instrument's price unit (10.3), with the checks of Spec 03 section 1.1 |
| `volume` | `Float64` | yes | The traded quantity: shares, base coins or contracts |
| `contract` | `String` | only in a futures leg's dataset | The contract each bar belongs to ([Spec 10](10_BACKTEST_ENGINE.md) section 13.4; a CCR on Spec 03 carried by that build) |
| any other numeric column | numeric | no | Only from `data import` or a merge; passed to the alpha (Spec 03 section 1.1) |

Rows are sorted by `(symbol, datetime)`, which is unique; the required columns have no nulls; `adj_factor` is
absent or `1.0` on every row (D-33). The store's files add `source`, `market`, `instrument` and `scale`
(section 6a); a panel read from the store has the columns above.

### 10.3 Time, names and units

**Time.** `datetime` is the end of the bar, in UTC ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 1.3):

- **Intraday bar:** its start plus its size.
- **Daily bar:** the close of its market on that trading day, converted to UTC. The close is the end of the
  last session of the market's profile (`Market.profile`). A market without a profile states its close
  in `Market.close` (new: a local time in `Market.timezone`).

| Markets | Close | Daily bar end (UTC) |
|---|---|---|
| Crypto spot and perpetuals (`binance`, `okx`, `bybit`, `hyperliquid`, `dex`), `synthetic` | 24:00 UTC | 00:00 of the next day |
| Vietnam: `hose`, `hnx`, `etf`, `futures`, `index` (`dnse`, `vietnam`) | 14:45 Asia/Ho_Chi_Minh | 07:45 |
| Vietnam: `upcom` (`dnse`, `vietnam`) | 15:00 Asia/Ho_Chi_Minh | 08:00 |
| `yahoo` `global` (several exchanges, no single close) | 24:00 UTC | 00:00 of the next day |

- **Closed bars only.** A bar whose end is after the time of the download is not stored (section 4).
- **Resampling** (section 6a). A daily bucket's bar ends at the market's close, or at the end of its
  last minute bar when that is later. A minute bar is never moved earlier.
- **The Vietnamese close.** UPCOM trades until 15:00. On the other markets the closing auction ends at
  14:45. Put-through deals can still be reported until
  15:00, so a vendor's daily volume that includes them is complete up to 15 minutes after the bar's end.
  No fill rule of Spec 10 can use this, because fills happen at a later bar. Only a panel whose clock
  has bars between 07:45 and 08:00 UTC could see it early.

**Names.** An instrument is named by its venue's own symbol, spelled the source's way (`normalize_symbol`,
section 6d). A market's suffix is added when the venue's own symbols do not already say what the
instrument is: every perpetual market whose ids do not mark it carries `.PERP` (`binance`, `bybit`,
`hyperliquid`), while OKX swap ids already end in `-SWAP`. A download can rename with `symbol_map` or
`symbol_template` (section 6d).

The same name at two venues is two instruments (`BTCUSDT` of `binance` and of `bybit`); the venue tells them apart (10.4).
In the store, `symbol` is the vendor's symbol and `instrument` is this name. A downloaded dataset
keeps the vendor's symbol in its `symbol` column, or the name a `symbol_map` or `symbol_template`
gives it; the market's suffix is not added. So a `binance` `perp-usdt` dataset holds `BTCUSDT`, and
its market, in the dataset's identity, tells it from the spot dataset.

| Source and market | Vendor symbol | Instrument name |
|---|---|---|
| `binance` `spot-usdt` | `BTCUSDT` | `BTCUSDT` |
| `binance` `perp-usdt` | `BTCUSDT` | `BTCUSDT.PERP` |
| `okx` `spot-usdt` | `BTC-USDT` | `BTC-USDT` |
| `okx` `perp-usdt` | `BTC-USDT-SWAP` | `BTC-USDT-SWAP` |
| `hyperliquid` `perp-usdc` | `BTC` | `BTC.PERP` |
| `dnse` `hose` | `FPT` | `FPT` |
| `dnse` `futures` | `VN30F1M` | `VN30F1M` |
| `dnse` `index` | `VN30` | `VN30` |
| `yahoo` `global` | `^GSPC` | `^GSPC` |

**Units.** A price is in the instrument's `unit`:
- the market's currency after the source's conversion: VND for Vietnamese stocks (the vendor's thousands
  times 1,000), the quote asset for crypto;
- `points` for an index;
- for a futures market that has a default scale (Vietnam), `points` when it is downloaded with `scale` 1
  and the market's currency otherwise. `scale` 100,000 gives the value of one VN30 contract in VND.

The sidecar records `unit` and `scale` per instrument (10.5).

### 10.4 Identity: the venue is part of a dataset

- **One venue.** A dataset of kind `venue` holds the bars of one source and market at one bar size:
  `(source, market, interval)`. Binance `spot-usdt` `1m` and OKX `spot-usdt` `1m` are two datasets, and so are
  `dnse` `hose` `1d` and `vietnam` `hose` `1d`. Two sources of one exchange are kept apart too, because
  their corrections and gaps differ.
- **Panel.** A dataset of kind `panel` holds instruments of one or several venues at one bar size. An OHLCV
  panel (`save_as`, section 6a), a download with legs (section 6d) and a merge (section 5) are panels. Every
  instrument keeps its venue in `instruments` (10.5), and one name is one `(source, market, vendor
  symbol)`; a join (below) lists a name once for each venue that gives it columns.
- **Import.** A dataset of kind `import` comes from `data import`. Its venue is what the person states
  (`--source` and `--market`, both or neither); without them it is `null` and the list shows
  "Unknown venue".
- **Sample.** A dataset of kind `sample` comes from `data sample`: generated bars with no venue (`source`
  and `market` null), listed as "Generated sample". Generate examples downloads from the `synthetic`
  source, so its datasets are of kind `venue`.
- **Market** (section 15). A dataset of kind `market` holds the symbols of one broker market's
  list at one bar size: one source and one or several of its markets of one type (`dnse_stock` holds
  `hose`, `hnx` and `upcom`). Every instrument keeps its venue in `instruments`, as in a panel, and the
  sidecar adds `market_id`.
- **Never one series from two venues.** A union merge refuses a name that two venues hold:
  "BTCUSDT is in binance spot-usdt (majors_1m) and in bybit spot-usdt (bybit_1m). Give each a name with
  rename_map." Two datasets of the same venue still dedupe on `(datetime, symbol)` with `prefer`, as
  today. A join keeps venues apart by column (`close_bybit_1m`) and records where each column came
  from in `columns`. The store already refuses one instrument name from two venues in one panel
  (section 6a). An unknown venue and a sample count as venues in this rule: a name they hold is not
  unioned with a named venue's, nor one with the other's, while two datasets of unknown venue (or two
  samples) dedupe. A download in `merge` mode likewise adds no bars to a name that holds another known
  venue.
- **Refresh.** A `venue` dataset refreshes from its source; a download with legs refreshes each leg; an
  OHLCV panel is rebuilt from the store; a merge and an import do not refresh, as today.

### 10.5 The sidecar: `vt.dataset.v2`

Every writer writes it as `{id}.meta.json` next to `{id}.parquet`, atomically and after the Parquet file: download, refresh, a live feed
that changed the file, merge, OHLCV panel, `data import`, `data sample` and Generate examples
([Spec 18](18_AGENT_SKILL_AND_SETUP.md) section 8). Datetimes are UTC with `Z` ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md)
section 10).

```ts
interface DatasetMeta {
  schema: "vt.dataset.v2";
  id: string;                          // the file name without .parquet: ^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$
  kind: "venue" | "panel" | "import" | "sample";
  source: string | null;               // venue: the source id; panel, sample: null; import: as stated, else null
  market: string | null;               // venue: the market id; panel, sample: null; import: as stated, else null
  interval: string | null;             // 1m 5m 15m 30m 60m 120m 240m 1d; an import or a merge records the
                                       // spacing of its bars as `data list` does, null when it has none
  timezone: "UTC";                     // of the datetime column; always UTC
  unit: string | null;                 // the price unit when every instrument shares it, else null
  instruments: { name: string; source: string | null; market: string | null;
                 vendor_symbol: string | null; unit: string | null; scale: number }[];
  columns: { name: string; type: string; from: string | null }[];   // type: the Polars dtype as `data show`
                                       // prints it; from: the dataset a joined column came from
  rows: number;
  first: string | null;                // the first and last bar end
  last: string | null;
  fingerprint: string;                 // "vt1:" + sha256 hex of the Parquet file (Spec 14 section 5)
  file_size: number;                   // the Parquet file's size in bytes and its modification time in UTC
  file_mtime_ns: string;               // nanoseconds (digits, as text) when this sidecar was written; a reader
                                       // trusts fingerprint, rows, first and last only while both match (11.6)
  origin: { type: "download"; request: { start: string; end: string | null; symbols: string[] };
            legs: { source: string; market: string; symbols: string[]; symbol_map: Record<string, string>;
                    scale: number | null; start: string | null }[];
            skipped: string[]; live: boolean }
        | { type: "merge"; inputs: string[]; mode: "union" | "join"; prefer: "first" | "last";
            rename_map: Record<string, string | Record<string, string>> | null }
        | { type: "panel"; selection: Record<string, unknown>;
            alpha: string | null; recipe_key: string | null }   // an alpha's data recipe: its alpha, and the
                                                                // key that says the panel is current
        | { type: "import"; file: string }               // the file's name, never its directory
        | { type: "sample"; generator: string; seed: number };
  created: string;
  updated: string;
  engine: string;                      // the vth version that wrote it
}
```

A venue dataset from a download:

```json
{"schema": "vt.dataset.v2", "id": "binance_btc_1m", "kind": "venue", "source": "binance", "market": "spot-usdt",
 "interval": "1m", "timezone": "UTC", "unit": "USDT",
 "instruments": [{"name": "BTCUSDT", "source": "binance", "market": "spot-usdt", "vendor_symbol": "BTCUSDT",
                  "unit": "USDT", "scale": 1}],
 "columns": [{"name": "datetime", "type": "Datetime(time_unit='ns', time_zone='UTC')", "from": null}, {"name": "symbol", "type": "String", "from": null},
             {"name": "open", "type": "Float64", "from": null}, {"name": "high", "type": "Float64", "from": null},
             {"name": "low", "type": "Float64", "from": null}, {"name": "close", "type": "Float64", "from": null},
             {"name": "volume", "type": "Float64", "from": null}],
 "rows": 525600, "first": "2025-12-06T00:01:00Z", "last": "2026-12-06T00:00:00Z",
 "fingerprint": "vt1:0c632e6881ecf70c5d1e0b7a4f3c2b19e8d7c6b5a4938271605f4e3d2c1b0a99",
 "file_size": 16084480, "file_mtime_ns": "1796544000000000000",
 "origin": {"type": "download", "request": {"start": "2025-12-06T00:00:00Z", "end": null, "symbols": ["BTCUSDT"]},
            "legs": [{"source": "binance", "market": "spot-usdt", "symbols": ["BTCUSDT"], "symbol_map": {}, "scale": null, "start": null}],
            "skipped": [], "live": true},
 "created": "2026-12-06T08:00:00Z", "updated": "2026-12-06T08:00:00Z", "engine": "0.9.0"}
```

A panel of two Vietnamese markets on one clock:

```json
{"schema": "vt.dataset.v2", "id": "vn30_basis_1m", "kind": "panel", "source": null, "market": null,
 "interval": "1m", "timezone": "UTC", "unit": null,
 "instruments": [{"name": "VN30", "source": "dnse", "market": "index", "vendor_symbol": "VN30", "unit": "points", "scale": 1},
                 {"name": "VN30F1M", "source": "dnse", "market": "futures", "vendor_symbol": "VN30F1M", "unit": "points", "scale": 1}],
 "columns": [{"name": "datetime", "type": "Datetime(time_unit='ns', time_zone='UTC')", "from": null}, {"name": "symbol", "type": "String", "from": null},
             {"name": "close", "type": "Float64", "from": null}, {"name": "age_s", "type": "Float64", "from": null}],
 "rows": 41250, "first": "2026-09-07T02:01:00Z", "last": "2026-12-05T07:45:00Z",
 "fingerprint": "vt1:a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90",
 "file_size": 1262250, "file_mtime_ns": "1796458200000000000",
 "origin": {"type": "panel", "selection": {"instruments": ["VN30", "VN30F1M"], "interval": "1m", "align_to": "VN30F1M"},
            "alpha": null, "recipe_key": null},
 "created": "2026-12-05T08:10:00Z", "updated": "2026-12-05T08:10:00Z", "engine": "0.9.0"}
```

Reading: a sidecar without `schema` is an old shape. The reader maps it (`merged_from` to a merge origin,
`ohlcv` to a panel origin with its `recipe_key` and `alpha` when present, `legs` or `source: composite` to a panel download), and the next write
replaces it with `vt.dataset.v2`. A Parquet file without a sidecar is listed as kind `import` with an
unknown venue, as today.

### 10.6 What the lists show

`vt.data.list.v1` and `vt.data.show.v1` gain two additive fields per dataset:
- `kind`;
- `venues` (`{source, market}[]`): one entry for a venue dataset, every venue of a panel, `[]` for a sample
  or when unknown.

`vt.data.show.v1` also gains `instruments`, copied from the sidecar, and its `recipe` (the sidecar as
read) is the `vt.dataset.v2` object. The screens are [Spec 16](16_WEB_UI.md) sections 18.12 and 18.13.

### 10.7 What the build changed

1. `downloads._SCHEMA`, `dataset_query._TIME` and `data sample` store `datetime` as `Datetime("ns", "UTC")`.
2. `Market` gains `close`. `dnse` and `vietnam` end daily bars at the market's close (07:45 UTC, UPCOM
   08:00 UTC) instead of a fixed 08:00 UTC; crypto, `synthetic` and `yahoo` markets state 24:00 UTC.
   A test checks that every built-in market with a profile has the same close as that profile.
3. The store's resampling ends a daily bucket at the market's close, never before its last minute bar.
4. One writer of `vt.dataset.v2` used by every path of 10.5, which writes the Parquet file and then the
   sidecar atomically (finding 14); readers accept the old shapes.
5. `dataset_query.merge` refuses a union name held by two venues (from the sidecars; an unknown venue and a
   sample each count as a venue of their own).
6. A one-time migration at the first use of the datasets by that version, logged: it re-stamps the `dnse`
   and `vietnam` daily bars from 08:00 to 07:45 UTC (every market that closes at 14:45; UPCOM keeps
   08:00) in the store's `1d` files and in the datasets whose sidecar names those sources at `1d`, and
   writes a `vt.dataset.v2` sidecar for every dataset. A merge's older sidecar names no source, so a
   merged file keeps its times. The marker `data/.dataset-v2.json` stops a second run, and a data
   directory that holds nothing gets it at once. A file that cannot be read is logged and left as it
   was, and the marker is then not written, so the next start tries again. A run made before the
   migration shows its dataset as modified, because the fingerprint changed (Spec 14 section 8.3),
   which is true.
7. `data import` gains the optional `--source` and `--market` of 10.4: lowercase ids, which need not
   be sources vth downloads from.

### 10.8 Tests

- `tests/python/test_dataset_format.py` (new):
  - every source's frame, through `httpx.MockTransport`, has the columns and types of 10.2;
  - a Vietnamese daily bar ends at 07:45 UTC (UPCOM at 08:00), and a resampled daily bar of a stock with no trade after 10:12 does too;
  - each writer's sidecar validates against `vt.dataset.v2`, and a write that fails leaves the old Parquet file
    and sidecar whole;
  - a union of two venues that share a name is refused, and one of a single venue dedupes;
  - `ohlcv.build_for_alpha` reuses a panel whose `vt.dataset.v2` sidecar holds the same `recipe_key`;
  - the migration re-stamps 08:00 rows once, leaves UPCOM rows, and a second run changes nothing.
- `tests/api/test_sources.py`: every built-in market's close equals its profile's last session end.

## 11. Storage: Parquet, SQLite and DuckDB (issue #583)

> Decided ([D-119](24_DECISIONS_AND_OPEN_QUESTIONS.md)). **Built** (issue #602): the write lock
> (11.5), the Rust core's reading of dataset files and the recorded fingerprint (11.6), and what a
> home gains with them (11.8, the lock files and the two sidecar fields); also built, the data cache
> (section 12, issue #610), export and import (11.7) and the SQL box (section 13), both issue #613.
> The owner asked on 2026-12-07 whether one DuckDB database could replace the Parquet files and the SQLite files of the app. This
> section holds the analysis, the measurements and the decision. In short: **one DuckDB file for the
> whole app does not hold**, because a DuckDB file belongs to one process at a time and vth runs many
> processes at once. Bars stay in Parquet, the app's state stays in SQLite, and DuckDB becomes the
> engine of the read-only SQL box (section 13).

### 11.1 What the app stores today

| What | Where (under the home) | Format | Written by | Read by |
|---|---|---|---|---|
| Datasets | `data/<id>.parquet` or `.csv`, and `data/<id>.meta.json` | Parquet, one file per dataset, replaced whole (write, then rename) | `data download`, `refresh`, the live feed, `merge`, `import`, `sample`, `ohlcv panel --save-as`, an alpha's data recipe | every backtest, optimization, check and paper start; the dataset screens |
| OHLCV store | `data/store/1m/<day>.parquet`, `data/store/1d/<year>.parquet` | Parquet, time-major, one file per period (section 6a) | downloads and live feeds, through `vt-io` | panels: `ohlcv panel` and alpha data recipes |
| Runs | `data/vt.sqlite` (`runs`, `run_series`; alerts are planned there) | SQLite, WAL | the runner of every process that runs a backtest or an optimization | every client; the export sources |
| Chat | `chat/chat.sqlite3` (sessions, messages, `alpha_evals`) | SQLite | the server, the `chat` commands, the schedule runner | the chat screens and the dock |
| Paper session | `data/paper.sqlite3`, archived by renaming it when a new session starts | SQLite | the paper loop | `paper status`; the drift and export sources (`mode=ro`) |
| Paired devices | `remote/remote.sqlite3`, in a 0700 folder | SQLite, WAL | the server, the `remote` commands | the gateway's token check |
| Export keys and acting | `export/keys.sqlite3`, `export/act.sqlite3`, in a 0700 folder | SQLite | the `export` commands | the export endpoints |

These processes open the files at the same time:

| Process | How long it lives | What it writes |
|---|---|---|
| `vth serve` (web UI, phone, export endpoints, schedules) | hours to days | runs, chat, devices, keys; datasets and the store (downloads, live feeds) |
| The desktop app | one `vth` process per command ([Spec 28](28_CLI_CORE_AND_CLIENTS.md) section 5.3, APP-01) | runs, chat, datasets |
| A command typed in a terminal | one command | runs, datasets, the store |
| A bot's call | one `vth` process per call, started by its harness with `VT_BOT_ID` ([Spec 31](31_BOT_MODE.md) rule E4) | runs, chat |
| `vth paper start` | the session | its paper file, runs |
| `vth data live` | the feed | the dataset and the store |

### 11.2 Measured

Throwaway scripts outside the repository, run on 2026-12-07 on Linux x86-64 with 12 cores, Python
3.12, DuckDB 2.0.1, Polars 2.2.0 (the Python package; the Rust core's Polars crate was not measured)
and SQLite 3.45.1. Bars: synthetic 1-minute bars of 50 symbols over 30 days, 2,160,000 rows of the
seven columns of section 10.2, sorted by `(symbol, datetime)`. Each read time is the median of three,
with the file in the page cache.

**One file, two processes** (DuckDB 2.0.1):

| The first process holds the file | A second process opens it | Result |
|---|---|---|
| read-write | read-write | refused: "Could not set lock on file ... Conflicting lock is held in ... (PID ...)" |
| read-write | read-only | refused, with the same error |
| read-only | read-write | refused, with the same error |
| read-only | read-only | allowed |

Inside one process, threads share one open database and see each other's commits.

**Small writes**: one row per transaction, 2,000 rows, as the run, chat, alert and device stores write.

| | SQLite (WAL) | DuckDB |
|---|---|---|
| Insert and commit, per row | 0.6 ms | 5.0 ms |
| Update and commit, per row | 0.35 ms | 2.7 ms |
| Committed rows lost after `kill -9` in the middle of the writes | 0 of 5,246 | 0 of 1,694 |

**File growth**: 3,000,000 rows, then half of them deleted.

| | SQLite | DuckDB |
|---|---|---|
| After the insert | 70.2 MB | 24.7 MB |
| After deleting half | 70.2 MB | 36.7 MB (the checkpoint wrote new blocks) |
| After `VACUUM` | 38.5 MB | 36.7 MB |
| After inserting a quarter again | - | 36.7 MB (the free blocks are reused) |
| How to shrink the file | `VACUUM`, in place | only by copying into a new file (24.4 MB, 0.3 s) |

**Bars**: the 2,160,000 rows.

| | Parquet (zstd, row groups of 100,000) | DuckDB table |
|---|---|---|
| File size | 66.0 MB | 122.4 MB |
| Write | 0.15 s | 0.40 s |
| Read all into a Polars frame | 0.05 s from the path; 0.10 s from the bytes, as `data._read` does | 0.08 s; 0.17 s sorted by `(symbol, datetime)`; 0.12 s reading the Parquet file |
| Read 5 symbols over the last 7 days (50,400 rows) | 0.011 s with the filter pushed into the scan; 0.11 s reading all, then filtering, as `read_frame` does | 0.015 s; 0.030 s reading the Parquet file |

In memory the frame takes 125.3 MB, 58 bytes per row, 1.9 times its Parquet file.

**What a backtest pays today before its Rust panel exists**: the same file, with the code's steps
run in Python.

| Step | Time |
|---|---|
| `data.dataset_info` (`backtest.py:434`): read the whole file, hash it, build a Python list of every time | 0.53 s |
| `data.to_panel`: every column into a Python list | 0.74 s (2.2 s when the times are Python `datetime` objects) |
| `_core._panel_from_columns`: parse the lists back in Rust, sort, check and index | not measured (no built extension here) |

Reading the file is the cheapest step. The time goes into turning columns into Python objects and
back, and into hashing and listing the file on every run, in every process.

**Versions**: DuckDB 2.0.1 opens a file that DuckDB 1.1.3 wrote. DuckDB 1.1.3 refuses a file that
2.0.1 wrote ("Trying to read a database file with version number 999, but we can only read version
64"), unless it was written with `STORAGE_VERSION 'v1.0.0'`. Every version of either library reads a
Parquet file, and so does the Rust core.

**The package**: `duckdb` 2.0.1 needs no other Python package (no NumPy, pandas or PyArrow), has the
MIT licence, and adds a native module of 66 MB.

### 11.3 The owner's idea, part by part

| Part | Holds? | Why |
|---|---|---|
| One DuckDB file that every process reads and writes | No | A process that writes the file locks every other process out of it, readers too (11.2). The server, a terminal command, the paper loop, a bot's call and a live feed run at once and each of them writes, so all but one would fail or wait for the holder to exit. The only way around the lock is to send every read and write through one process that owns the file: a database server that the CLI, the paper loop and every bot call would need running. That breaks the CLI working on its own ([D-69](24_DECISIONS_AND_OPEN_QUESTIONS.md)), and when that process dies, everything stops. |
| DuckDB for the app's state (runs, chat, alerts, devices, keys, paper) | No | The same lock, and each committed row costs 8 times as long. A deleted row keeps its space in the file until the file is copied. SQLite lets every process write, one at a time with a wait, while all of them read. |
| DuckDB instead of Parquet for bars | No | A writer locks the readers out, so a live feed would stop every backtest. The file is 1.85 times the Parquet size and reads are no faster (11.2). The Rust core would need DuckDB's C++ library built into the workspace ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md), [R-13](24_DECISIONS_AND_OPEN_QUESTIONS.md)) or a copy through Python. And a home written by a newer vth could not be opened by an older one. |
| SQL over the data, inside the app | Yes | DuckDB runs SQL over a Parquet file in place, and it can be closed to every other file, the network, extensions and Python objects, with a memory and a time limit (13.2). That is the SQL box. |
| Less loading and filtering on every backtest | Yes, but not by changing the storage | The cost is the Python round trip and the hashing on every run, not the file (11.2). Section 12 removes both and keeps loaded panels in memory. |
| One place to back up and move | It already is | The home folder holds the datasets, the store and every SQLite file. One dataset moves with `data export` and `data import` (11.7). |

### 11.4 Decision

1. **Bars stay in Parquet**: dataset files and the OHLCV store, as sections 6a and 10 describe them.
2. **The app's state stays in SQLite**, one file per store as in 11.1. The files stay apart where the
   split has a reason: device tokens and export keys sit in 0700 folders away from the rest, and a paper
   session's file is archived by renaming it.
3. **DuckDB is the engine of the SQL box only** (section 13): a Python dependency, opened in memory
   for one query in a child process of `data sql` (13.2). It is never a file of the home, and never a
   Rust dependency.
4. **The Rust core reads dataset files itself** (11.6): Python passes a path and a selection, never
   columns.
5. **Writes of the store and of dataset files take a lock across processes** (11.5).

### 11.5 Who may write

- **A Parquet file is replaced, never changed in place**: a writer writes a temporary file in the same
  folder, then renames it over the old one. A reader that opened the old file keeps reading it; the next
  open reads the new one. Every process may read at any time.
- **One writer at a time per dataset and per store file, across processes.** Without it, a live feed
  and a terminal `data download` that append to the same day file both read it, both merge, and the
  second rename drops the bars of the first. `vt-io` has `FileLock` (`std::fs::File::try_lock`, in the
  standard library since Rust 1.89; the toolchain is 1.98.1), exposed as `_core.FileLock(path)`. A
  process that dies frees its lock; lock files are never deleted.
  - the store takes `data/store/.lock/<bar size>-<period>.lock` around the read, the merge and the
    rename of that file;
  - every dataset writer of section 10.5 takes `data/.lock/<id>.lock` around writing the Parquet file
    and its sidecar.

  A writer waits up to 30 s, then fails with `DATA_ERROR`: "`<id>` is being written by another vth
  process. Try again when it ends." Readers take no lock. A download fetches without the lock, then
  reads the file again, merges and writes under it. An upload checks its file without the lock and
  takes it to put the file and the sidecar in place.
- **SQLite files**: WAL, a busy timeout of at least 5 s (the stores already set 5 to 60 s), and one short
  transaction per write. Unchanged.
- **Only `vth` writes the home.** The UI, the apps and the bots run commands
  ([D-69](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

### 11.6 How the Rust core reads the data

- **The store**: `vt-io` reads its Parquet files with the Polars crate, as built (section 6a).
- **A dataset file**: `vt-io` reads it: `_core.load_dataset(path, symbols, start, end, interval, cache)`
  scans the Parquet file with the symbol and time filters pushed into the scan, builds the panel and
  returns the Rust `DataFrame`. A dataset is sorted by `(symbol, datetime)`, so the row groups of other
  symbols are skipped. A CSV dataset is read whole by the same function. No column passes through
  Python, and `_panel_from_columns` stays for tests and for the paper loop's small window. One
  exception: the Rust build of Polars does not hold u8, u16, 128-bit, half-float, decimal and
  fixed-size array columns (nor a CSV integer past 64 bits), so `data.load_panel` reads such a file
  the earlier way, through Python.
- **The fingerprint** is taken from the sidecar when the file's size and modification time equal
  those the sidecar recorded: `vt.dataset.v2` (10.5) gains `file_size` and `file_mtime_ns`, written
  with it. Otherwise it is computed ([Spec 14](14_DATA_LOADING_AND_INGESTION.md) section 5), and a
  reader never rewrites the sidecar. `dataset_info` then reads the sidecar and the Parquet footer,
  not the rows, after checking that the footer's rows and columns are the sidecar's. A sidecar whose
  instruments are not exactly the file's symbols records neither field.
- **DuckDB never enters the Rust workspace.**

### 11.7 Export and import of a dataset

- **`vth data export <id> --to <folder>`** writes `<id>.parquet` and `<id>.meta.json` (the
  `vt.dataset.v2` sidecar as stored) into a folder that exists. It refuses to replace a file unless
  `--force` is given, never writes through a link found at a target, and leaves no part of a file when
  it fails. `--format csv` writes `<id>.csv` instead, with times as UTC text ending in `Z`, and the
  same sidecar; a dataset stored as CSV is exported as CSV only. `--to` writes any path, so it runs only in a terminal, like `data inspect`
  ([Spec 28](28_CLI_CORE_AND_CLIENTS.md) section 4.2). Through the gateway, `--stdout --base64` writes
  the data file (not the sidecar) to standard output for the browser to save, up to
  `VT_MAX_UPLOAD_MB`, the counterpart of `import --base64`; its envelope also carries the base64 in
  `content`. The phone and every bot are refused the command.
- **The envelope** `vt.data.export.v1`:

  ```json
  {"id": "majors_60m", "format": "parquet",
   "files": [{"name": "majors_60m.parquet", "bytes": 1840221}, {"name": "majors_60m.meta.json", "bytes": 2210}],
   "fingerprint": "vt1:0c632e6881ecf70c5d1e0b7a4f3c2b19e8d7c6b5a4938271605f4e3d2c1b0a99"}
  ```

- **`vth data import <path>`**, as built, also reads `<name>.meta.json` beside the file when it is
  there: the kind, venues and instruments of a `vt.dataset.v2` sidecar are kept, and the origin becomes
  `{"type": "import", "file": "<name>"}`. `--source` and `--market` (10.7) win over the sidecar.
  The sidecar is input from outside the home: it is read only for a path a person types on their
  terminal, and the import is refused when it is a link or not a regular file, larger than 8 MB, not a
  whole `vt.dataset.v2`, holds venues that do not agree, or names other symbols than the file (a
  download's skipped symbols aside).
- **The round trip keeps the fingerprint**: export copies the Parquet bytes, so `vt1:` of the
  exported file is the dataset's own.

### 11.8 Migration

Nothing moves. Datasets, the store and every SQLite file keep their format and their place. The build
only adds:

| Added | What an older vth does with it |
|---|---|
| `file_size` and `file_mtime_ns` in sidecars | ignores them |
| Lock files under `data/store/.lock/` and `data/.lock/` | ignores them; they are not datasets (no `.parquet` or `.csv` suffix) |
| `data/settings.json` (12.7) | ignores it |
| The status files `data/.cache/<pid>.json` (12.7) | ignores them |

So a home can go back to an older vth with nothing to undo.

For the record, moving a home into one DuckDB file would have needed: one pass that copies every dataset,
store file and SQLite table into it; a check of row counts and fingerprints, table by table; the old
files kept until that check passed; and acceptance that no older vth could open the home again (11.2).
It is not planned.

### 11.9 Tests

- `tests/python/test_store_lock.py` (new): two processes ingest different symbols into the same day
  file at once, and every bar of both is in the file; a dataset write waits for the other process's lock
  and fails after the wait with the message of 11.5.
- `tests/python/test_dataset_read.py` (new): `_core.load_dataset` gives the same panel as today's
  `to_panel(read_frame(...))` for the sample, for a cut by symbols and time, and for a CSV dataset; with a
  sidecar whose `file_size` and `file_mtime_ns` match, `dataset_info` reads no row (the row reader is
  replaced by one that fails); with a stale sidecar it hashes the file.
- `tests/python/test_dataset_export.py` (new): export, then import into another home, keeps the
  fingerprint, the venue and the rows; `--to` refuses an existing file without `--force`; the gateway
  refuses `--to` and accepts `--stdout --base64`.

## 12. The data cache (issue #610)

> Built ([D-120](24_DECISIONS_AND_OPEN_QUESTIONS.md)). The desktop app's worker of 12.6 is not built
> (APP-08, [Spec 28](28_CLI_CORE_AND_CLIENTS.md) section 5.3). The owner's words: each backtest
> loads and filters the data again, which costs CPU; add a memory budget, 500 MB by default, with the
> memory estimated.

### 12.1 What it does

A process keeps the panels it built from dataset files in memory, up to a budget (500 MB by default),
and hands every later run a copy that shares their columns. The trials of an optimization, the folds of
a walk-forward, the legs of a book, the runs of a compare and the next backtest in the same process load
a dataset once, not once per run.

### 12.2 The load path

1. The runner resolves the dataset file (`<id>.parquet` or `.csv`) and reads its size and modification
   time.
2. It looks up the key (12.3). A hit returns the caller's own copy, cut to the run's period and
   symbols; `data.load_panel` hands out `slice_time()` of it.
3. A miss reads the file through `_core.load_dataset` (11.6), keeps the panel when it fits (12.5), and
   returns a copy.
4. The run records the dataset's fingerprint as today ([Spec 14](14_DATA_LOADING_AND_INGESTION.md)
   section 5). A run's record never depends on the cache.

The cache is `vt-io`'s `DataCache`, one per process (`services/data_cache.py`). A file whose columns
only Python's Polars holds is read by the fallback of 11.6 and is not kept.

### 12.3 Key and staleness

The key is `(file, fingerprint, symbols, interval)`:

| Part | Value |
|---|---|
| `file` | the resolved absolute path of the dataset file |
| `fingerprint` | its `vt1:` fingerprint, the version of its content; a download that writes the same bytes again keeps the entries |
| `symbols` | the sorted symbols the run asked for, or `*` for all |
| `interval` | the panel's bar size |

The period is not part of the key. An entry holds the whole period of its symbols, and each run gets
its own cut of it (no rows are copied when it asks for all of them), so walk-forward folds with
different ends share one entry. A file with a bad row outside the period a run asks for cannot be held
whole; that run reads its period directly, as without a cache. A run that asks for
symbols that an entry of the same file and version holds is served from that entry by a symbol filter
(`DataFrame::restrict_symbols`, new in `vt-frame`), and that result is not kept as an entry of its own.

**Staleness.** Every lookup reads the file's size and modification time, and, so that a file rewritten
in place with both restored is still noticed, its change time and identity:

- all as the entry recorded: a hit, with no hashing;
- any different: the fingerprint is read again (11.6; the sidecar's fingerprint only when the size or
  the modification time changed, else the bytes). A different fingerprint drops the entries of that
  file and loads again; the same fingerprint (the same bytes written again) keeps the entry and records
  the new values. A file over 256 MiB is loaded again after any change, since its fingerprint covers
  only its size and its ends ([Spec 14](14_DATA_LOADING_AND_INGESTION.md) section 5).

A file that no longer exists drops its entries, and the run fails as it does today. A writer in the same
process (download, refresh, live feed, merge, import, delete, sample) drops the entries of the dataset it
writes at once (`cache.forget(file)`); other processes see the change at their next lookup. An entry that
nobody asks for again leaves by eviction (12.5).

### 12.4 Size

- **The size of an entry** is computed in Rust when its panel is built, by `DataFrame::estimated_bytes()`
  (new in `vt-frame`): the Polars frame's estimated size, plus the per-row symbol names and the panel
  index (`PanelIndex`), plus the instruments table. A buffer that the entry shares with the copies it
  handed out is counted once, in the entry.
- **Before a load**, the size is estimated from the sidecar (or the Parquet footer): `rows x (8 x (1 +
  numeric columns) + 64)`, that is 8 bytes for the time and for each number, and 64 for the symbol and the
  index of each row. For the seven columns of section 10.2 this is 112 bytes per row: the 2,160,000 rows of
  11.2 need about 242 MB. The dataset screens show this number (`memory_bytes`, section 14).
- **The total** is the sum of the entries. It estimates the cache's data only: the allocator's own
  overhead, the alpha's new columns and the run's results are not in it.
- 1 MB is 1,000,000 bytes, as `VT_MAX_UPLOAD_MB` counts it.

What 500 MB holds, at 112 bytes per row:

| Data | Rows | Memory |
|---|---|---|
| 50 symbols, 1-minute bars, 60 days | 4,320,000 | 484 MB |
| 100 symbols, 60-minute bars, 5 years | 4,383,000 | 491 MB |
| 1,700 stocks, daily bars, 10 years | 4,284,000 | 480 MB |
| The performance sample of [Spec 02](02_ARCHITECTURE.md) section 7: 8 symbols x 4,320 hourly bars | 34,560 | 4 MB |

### 12.5 Budget and eviction

- **Budget**: `cache_budget_mb`, 500 by default, from 0 to 65,536; 0 turns the cache off. The person
  sets it with `vth data cache set --budget-mb N` (12.7); a value above half of the machine's memory,
  when the operating system reports it, is kept with a warning.
- **Least recently used first**: every hit and every insert takes the next value of a counter of the
  cache, and eviction removes the entry with the smallest value. There is no clock in the order, and
  no two entries share a value.
- **An insert** of `b` bytes first evicts entries until `total + b <= budget`.
- **An entry larger than the whole budget** is built, used by the run that asked for it, and not kept.
  Nothing is evicted for it. The run's events carry a `notice` ("majors_1m needs about 812 MB; the data
  cache holds 500 MB. Raise the budget to keep it in memory."), and the status counts it in `too_large`.
  A run is never refused for its size.
- **In use**: eviction drops the cache's reference only. A run that holds a copy keeps those columns
  until it ends, so for that time the process holds more than the budget.
- **One load per key**: when two threads miss the same key (two trials of an optimization), one loads
  and the other waits for it; both then share the entry.
- **A lower budget** evicts at once until the total fits.

### 12.6 Which process holds it

The cache lives in the process that runs the backtest: one cache per process, each with the same
budget.

| Process | Its cache lasts for | What gains |
|---|---|---|
| `vth serve` | every command it runs: the web UI's and the phone's commands, and the schedules it runs | every run after the first on the same data |
| The desktop app's worker, new ([Spec 28](28_CLI_CORE_AND_CLIENTS.md) section 5.3, APP-08) | every command of the app while it is open | the same |
| A terminal command or a bot's call | that one command | the trials of an optimization (threads of one process, `optimize.py:508`), the folds of a walk-forward, the legs of a book and the runs of a compare share one load. The next command loads again, by the direct read of 11.6 instead of today's round trip |
| `vth paper start` | the session | its start; the loop keeps building its small window from its own buffer, as built ([Spec 15](15_PAPER_TRADING.md)) |

A terminal command or a bot's call does not reach the server's cache: each is its own process
([Spec 31](31_BOT_MODE.md) rule E4). Sending those commands to a running server is open as
[Q-31](24_DECISIONS_AND_OPEN_QUESTIONS.md). N processes can hold up to N times the budget; the status
lists every live process's cache, so the whole is visible (12.7).

### 12.7 Settings, commands and status

**Settings**: `data/settings.json`, written atomically by `vth data cache set`.

```ts
interface DataSettings {             // data/settings.json
  schema: "vt.data.settings.v1";
  cache_budget_mb: number;           // 0 to 65536; default 500
  sql_memory_mb: number;             // 64 to 4096; default 256 (section 13.3)
  sql_timeout_s: number;             // 1 to 300; default 10
  updated: string;                   // UTC, YYYY-MM-DDTHH:MM:SSZ
}
```

```json
{"schema": "vt.data.settings.v1", "cache_budget_mb": 2000, "sql_memory_mb": 256, "sql_timeout_s": 10,
 "updated": "2026-12-07T09:30:00Z"}
```

The environment wins over the file, and the file over the defaults: `VT_DATA_CACHE_MB`,
`VT_SQL_MEMORY_MB`, `VT_SQL_TIMEOUT_S`. A long-lived process reads the file again before a command when
its modification time changed. `vth config show` gains the three values and where each came from.

**Commands**, all through the gateway, none for the phone or the bots:

| Command | Schema | Does |
|---|---|---|
| `vth data cache status` | `vt.data.cache.status.v1` | the cache of the process that answers, and those of the other live processes |
| `vth data cache set [--budget-mb N] [--sql-memory-mb N] [--sql-timeout-s N]` | `vt.data.settings.v1` | writes the settings; a lower budget evicts at once in the process that ran it, and in the others at their next command |
| `vth data cache clear` | `vt.data.cache.status.v1` | empties the cache of the process that runs it: through the app, the server or the worker |

**Status files**: a process whose cache is not empty writes its part of the status to
`data/.cache/<pid>.json` after each change, at most once a second, atomically, and removes it at exit.
`cache status` reads its own cache and these files, and ignores and removes a file whose process is gone
(the pid is not running, or runs with another start time).

```ts
interface DataCacheStatus {          // vt.data.cache.status.v1
  budget_bytes: number;
  budget_from: "env" | "file" | "default";
  machine_bytes: number | null;      // the machine's memory as the operating system reports it (12.5), else null
  total_bytes: number;               // the sum over the processes
  processes: CacheProcess[];         // the answering process first, then the others by pid
}

interface CacheProcess {
  pid: number;
  kind: "server" | "worker" | "cli" | "paper";
  answering: boolean;                // the process that ran this command
  started: string;                   // UTC
  updated: string;                   // UTC, when these numbers were taken
  budget_bytes: number;
  used_bytes: number;
  hits: number; misses: number; evictions: number; too_large: number;
  load_ms: number;                   // total time spent loading on misses
  entries: CacheEntry[];             // the most recently used first
}

interface CacheEntry {
  dataset: string;                   // the dataset id
  fingerprint: string;
  symbols: number;                   // how many symbols it holds
  rows: number;
  bytes: number;
  first: string; last: string;       // the period it holds, UTC
  hits: number;
  last_used: string;                 // UTC, shown only; the order uses the counter of 12.5
}
```

Full: the server answers through the gateway and a terminal optimization is running.

```json
{"budget_bytes": 500000000, "budget_from": "default", "machine_bytes": 17179869184, "total_bytes": 388718400,
 "processes": [
   {"pid": 41822, "kind": "server", "answering": true, "started": "2026-12-07T07:58:02Z", "updated": "2026-12-07T09:41:10Z",
    "budget_bytes": 500000000, "used_bytes": 242760000, "hits": 37, "misses": 3, "evictions": 1, "too_large": 0, "load_ms": 910,
    "entries": [{"dataset": "majors_1m", "fingerprint": "vt1:4f0e2d1c3b5a69788796a5b4c3d2e1f00f1e2d3c4b5a69788796a5b4c3d2e1f0",
                 "symbols": 50, "rows": 2160000, "bytes": 241920000, "first": "2026-01-01T00:01:00Z",
                 "last": "2026-01-31T00:00:00Z", "hits": 31, "last_used": "2026-12-07T09:41:09Z"},
                {"dataset": "sample_panel", "fingerprint": "vt1:5d2f1c0b9a8e7d6c5b4a39281706f5e4d3c2b1a09f8e7d6c5b4a392817065f4e",
                 "symbols": 5, "rows": 7500, "bytes": 840000, "first": "2024-01-01T01:00:00Z",
                 "last": "2024-03-03T12:00:00Z", "hits": 6, "last_used": "2026-12-07T09:12:44Z"}]},
   {"pid": 43170, "kind": "cli", "answering": false, "started": "2026-12-07T09:40:51Z", "updated": "2026-12-07T09:41:02Z",
    "budget_bytes": 500000000, "used_bytes": 145958400, "hits": 19, "misses": 1, "evictions": 0, "too_large": 0, "load_ms": 420,
    "entries": [{"dataset": "bybit_alts_60m", "fingerprint": "vt1:9a8b7c6d5e4f30211203f4e5d6c7b8a99a8b7c6d5e4f30211203f4e5d6c7b8a9",
                 "symbols": 300, "rows": 1303200, "bytes": 145958400, "first": "2025-12-07T01:00:00Z",
                 "last": "2026-06-06T00:00:00Z", "hits": 19, "last_used": "2026-12-07T09:41:02Z"}]}]}
```

Empty: the answering process holds nothing and no other process has a status file.

```json
{"budget_bytes": 500000000, "budget_from": "default", "machine_bytes": 17179869184, "total_bytes": 0,
 "processes": [{"pid": 41822, "kind": "server", "answering": true, "started": "2026-12-07T07:58:02Z",
                "updated": "2026-12-07T07:58:02Z", "budget_bytes": 500000000, "used_bytes": 0, "hits": 0, "misses": 0,
                "evictions": 0, "too_large": 0, "load_ms": 0, "entries": []}]}
```

Error: a settings file that does not parse is ignored with a notice, and the command answers with the
defaults; a value out of range is refused.

```json
{"ok": false, "schema": "vt.error.v1",
 "error": {"code": "CONFIG_ERROR", "message": "--budget-mb must be from 0 to 65536, got 100000.",
           "details": {"option": "--budget-mb", "min": 0, "max": 65536}}}
```

### 12.8 Determinism

- The cache changes when data is read, never what is read: the same request gives the same panel with
  the cache off, cold, warm, or after an eviction.
- An entry never changes after it is kept. Every caller gets its own shallow copy, so a column that an
  alpha writes never reaches another run, as `load_panel` already ensures.
- The eviction order uses a counter, not a clock; the times in the status are shown only.

### 12.9 Tests

- `vt-io` (the cache module's tests, with fake panels): the least recently used entry leaves first; an
  insert evicts until it fits; an entry larger than the budget is not kept and evicts nothing; a budget of
  0 keeps nothing; two threads that miss one key load it once; `forget(file)` drops every entry of that
  file; a stat that changed with the same fingerprint keeps the entry.
- `vt-frame` (the dataframe tests): `estimated_bytes` counts a shared column once; the estimate before
  the load (12.4) is within 15 % of `estimated_bytes` for the sample panel and for a 1-minute panel of 50
  symbols; `restrict_symbols` gives the same frame as building the panel from those symbols.
- `tests/python/test_data_cache.py` (new):
  - a backtest of the sample with the cache off, cold, warm and after an eviction gives the same
    metrics, equity and trades;
  - a dataset rewritten with new bars between two runs is read again, and the second run records the new
    fingerprint; the same bytes written again keep the entry;
  - an optimization of 20 trials loads its dataset once (`misses` is 1);
  - `cache set --budget-mb 0` empties the cache, and an entry larger than the budget raises the notice;
  - `cache status` lists another live process from its status file and removes the file of a dead one.

## 13. SQL over one dataset (issues #583 and #613)

> Decided in [D-122](24_DECISIONS_AND_OPEN_QUESTIONS.md). The command is built; the screen,
> [Spec 16](16_WEB_UI.md) section 18.13, is planned. The box over a store dataset is built
> (`query_store`), and no command reaches it until the one list of section 14.

### 13.1 What it is

`vth data sql <id> "<SELECT ...>"` runs one read-only SQL query over one dataset and returns a page of
rows. The dataset is the table `data`. Nothing else can be reached: no other file, no network, no other
table of the app, no extension, no Python object and no setting.

### 13.2 The box

Each query runs in a fresh child process of `data sql`: the interpreter in isolated mode (`python -I`),
or the packaged app's `--vt-sql-child` switch. The child gets the request, with the SQL, on its standard
input, an environment that holds no credential and no variable of the home, and pipes of its own. Only
the child imports DuckDB, so no other command and not even the caller of `data sql` loads it.

**The memory bound is the operating system's.** DuckDB's `memory_limit` does not bound string and list
functions: measured with DuckDB 2.0.1 and a 256 MB limit, `repeat`, `lpad`, `replace`, `range` as a list
and `string_split` reached 0.4 to 2 GB, and `list_sort`, `list_transform` and `jaro_similarity` went past
2 GB. So the child lowers its data limit (`RLIMIT_DATA`, soft and hard) to its size once DuckDB is open (its
threads and their stacks, which depend on the machine) plus `sql_memory_mb` plus 256 MB, confirms it
with `getrlimit`, and reads no dataset and runs no query without it; the same
queries then end as out of memory. The caller reads at most 32 MB of the child's output and kills the
child past that. The bound is tested on Linux only. On Windows and macOS `data sql` is refused before
any child starts (`unsupported`), until a hard limit is tested there.

In the child, which opens one new DuckDB database in memory and ends after the query:

1. `duckdb.connect(":memory:", config=...)` with `threads` 2, `memory_limit` from `sql_memory_mb`,
   `max_temp_directory_size` `0B` and no `temp_directory` (nothing spills to disk), no persistent
   secret and no community extension, `autoinstall_known_extensions` and `autoload_known_extensions`
   false, and `python_enable_replacements` false (a query cannot name a Python variable).
2. **The data.** For a dataset file, `allowed_paths` is set to that one file and the view `data` reads it
   (`read_parquet` or `read_csv`), with `datetime` as `TIMESTAMP WITH TIME ZONE`. The path is given
   relative to the dataset's folder, so no character of the home is read as a file pattern. For a
   store dataset (section 14), the rows of its source, market and bar size are first copied into the
   table `data`, within the memory limit, and no path is allowed.
3. `enable_external_access` is set to false, then `lock_configuration` to true. From here on no setting
   can change.
4. The text is parsed with `duckdb.extract_statements`. It must be exactly one statement of type
   `SELECT`; `WITH ... SELECT`, `DESCRIBE data` and `SUMMARIZE data` parse as `SELECT`. Anything else is
   refused before it runs.
5. At most `limit + 1` rows are fetched, to tell whether there are more.

The caller kills the child after `sql_timeout_s`, counted from the moment the child reports its limit
is set, and on Cancel: killing the process stops a query whatever it is doing, which `interrupt()`
does not promise. Running out of memory, death by a signal and the output cap are `memory`.

One thing of the home a query can read is the path of its own dataset (`current_setting('allowed_paths')`
and the definition of the view): DuckDB has no list of refused functions. Error messages have the
dataset's folder removed.

Measured with DuckDB 2.0.1 on the machine of 11.2, with these settings. Refused: `read_parquet` or
`read_csv` of any other file, `glob`, an `https://` address, `ATTACH` of another database, `COPY ... TO`
a file (the dataset's own file included), `INSTALL` and `LOAD` of an extension, `SET memory_limit` and
`SET enable_external_access` after the lock, and a Python variable named in `FROM`. A query that needed
more than a 128 MB limit stopped with "Out of Memory Error" after 0.1 s; an endless query stopped at a
1 s timer. Opening a box took about 20 ms.

Polars SQL was tried for the box and rejected: `pl.SQLContext` ran `SELECT * FROM read_csv('<a file
outside the dataset>')` and returned its rows.

### 13.3 Limits

| Limit | Value | Setting |
|---|---|---|
| Time per query | 10 s by default, 1 to 300 | `sql_timeout_s` (12.7) |
| Memory per query, and for a store dataset's copied rows | 256 MB by default, 64 to 4,096 | `sql_memory_mb` (12.7) |
| Threads | 2 | - |
| Length of the text | 2,000 characters, so that the address that carries it stays short ([Spec 16](16_WEB_UI.md) section 13.2) | - |
| Rows per page | 100 by default, `--limit` up to 1,000; `--offset` pages | - |
| A text cell | cut at 1,000 characters, counted in `truncated_cells` | - |
| Queries at once | 2 per process; a third waits for one to end | - |

### 13.4 Envelope and errors

```ts
interface DataSql {                  // vt.data.sql.v1
  dataset: string;
  sql: string;                       // the text that ran
  columns: { name: string; type: string }[];      // DuckDB type names: TIMESTAMP WITH TIME ZONE, VARCHAR, DOUBLE
  rows: (string | number | boolean | null)[][];   // times as UTC text ending in Z
  offset: number;
  limit: number;
  more: boolean;                     // a next page exists
  elapsed_ms: number;
  truncated_cells: number;
  limits: { timeout_s: number; memory_mb: number; max_rows: number };
}
```

Full:

```json
{"dataset": "majors_60m", "sql": "SELECT symbol, count(*) AS bars, avg(close) AS mean_close FROM data GROUP BY symbol ORDER BY symbol",
 "columns": [{"name": "symbol", "type": "VARCHAR"}, {"name": "bars", "type": "BIGINT"}, {"name": "mean_close", "type": "DOUBLE"}],
 "rows": [["BTCUSDT", 4368, 56321.4], ["ETHUSDT", 4368, 3012.7]],
 "offset": 0, "limit": 100, "more": false, "elapsed_ms": 18, "truncated_cells": 0,
 "limits": {"timeout_s": 10, "memory_mb": 256, "max_rows": 1000}}
```

Empty: a query that matches nothing returns its columns and `"rows": []`; the screen says "No rows".

Errors use the error envelope with the new code `SQL_ERROR` (exit 1, [Spec 13](13_CLI.md) section 3.4)
and `details.reason`. The service raises `SqlError`, a `ConfigError` of the application layer mapped in
the runner's `ERROR_CODES`, as the bots' errors are, so the error tree of
[Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 9 does not change:

| `reason` | When | Message |
|---|---|---|
| `not_select` | not exactly one `SELECT` | "Only one SELECT statement can run here." |
| `syntax` | DuckDB cannot parse it | DuckDB's message, first line |
| `forbidden` | it reached a file, the network, an extension or a setting | "This query reaches outside the dataset. Only the table data can be read." |
| `timeout` | the timer stopped it | "The query ran longer than 10 s. Narrow it, or raise the limit in the data settings." |
| `memory` | it needed more than the limit | "The query needed more than 256 MB. Narrow it, or raise the limit in the data settings." |
| `too_long` | the text has more than 2,000 characters, checked before anything runs | "The query is longer than 2,000 characters." |
| `unsupported` | the system is not Linux, checked before any child starts | "SQL is not available on this system yet." |

```json
{"ok": false, "schema": "vt.error.v1",
 "error": {"code": "SQL_ERROR", "message": "Only one SELECT statement can run here.",
           "details": {"reason": "not_select", "dataset": "majors_60m"}}}
```

Who may run it: a terminal, the desktop app and the web UI (through the gateway). Not the phone or the
tablet (not in the `mobile` allow-list; [Spec 16](16_WEB_UI.md) section 12.2, row 44), and not the bot
scopes.

### 13.5 Tests

`tests/python/test_data_sql.py`: each refused case of 13.2 gives its `reason`; a second statement
after `;` is refused; the timer and the memory limit stop a query; a store dataset's box returns only
the rows of its venue; the same query gives the same rows over a dataset file and over the store dataset
holding those bars; a query leaves no file in the home or in the temporary folder; a third query waits
while two run. A test that can grow in memory runs its query below a hard data limit of its own.

## 14. One list of datasets, downloaded or not (issue #583)

> Built ([D-122](24_DECISIONS_AND_OPEN_QUESTIONS.md)); the screens are Spec 16's. The owner's rule: data has one
> concept, the dataset, and no separate OHLCV area. The screens are [Spec 16](16_WEB_UI.md) sections
> 18.12 and 18.13.

### 14.1 The rows

`vth data list --all` lists two kinds of rows in one list, in the envelope `vt.data.list.v1` with
additive fields:

- **Every dataset file**, as today, with its kind (10.4). Its `state` is `downloaded`, or `downloading`
  while a refresh or a download writes it.
- **Every broker market that has no dataset yet**, at `1m` and at `1d`, as a row in state
  `not_downloaded` with the id its dataset will have, `<market>_<bar>` (`binance_spot_1m`; section
  15.5, [D-131](24_DECISIONS_AND_OPEN_QUESTIONS.md)). A row leaves this group once its dataset exists.
  A venue that is no broker market has no row until a dataset holds it.

Without `--all` the list is the dataset files only, as today, so the phone's list does not change.

New fields of a row (and the market fields of 15.5):

| Field | Meaning |
|---|---|
| `state` | `downloaded`, `not_downloaded`, `downloading` or `failed` (the last download of this id failed; `error` holds its message) |
| `memory_bytes` | the estimate of 12.4 for the whole dataset; `null` for a row not downloaded |
| `cached` | whether the process that answered holds it in its data cache |
| `error` | the message of the failed download, else `null` |

The download writes a dataset file and the store, as today (section 4). A row not downloaded is
downloaded by its id (15.4); a venue that is no broker market is downloaded from the download form, and
its name defaults to `<source>_<market>_<bar size>` (`yahoo_global_1d`), which the person may change.

`data show` gains `memory_bytes` and `cached` too, for the dataset's page
([Spec 16](16_WEB_UI.md) section 18.13, [D-127](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

### 14.2 Explore

A dataset opens with three views over the same rows: **Table** (columns, symbols, period, the column
filters of section 5 and sort, through `data query`, as built), **Chart** (one symbol's bars through
`data bars`, as built) and **SQL** (section 13). The view and its inputs are kept in the page's address
([Spec 16](16_WEB_UI.md) section 13.2).

### 14.3 The store's screen goes

The OHLCV store screen ([Spec 16](16_WEB_UI.md) S-15) is removed. The `ohlcv` commands stay for panels,
the alpha's data step ([D-65](24_DECISIONS_AND_OPEN_QUESTIONS.md)) and the bots; the dataset list's
Combine builds its panel on one clock with `ohlcv panel` from the picked venue datasets, and its
other parts go where [Spec 16](16_WEB_UI.md) section 13.4 says. Deleting a dataset
offers "Also remove its bars from the store", off by default, which runs `ohlcv delete` for its source,
market and symbols; other datasets of the same venue keep their files.

### 14.4 Tests

`tests/python/test_data_list.py` (new): `data list --all` lists every broker market of 15.1 at `1m` and
`1d` that has no dataset as `not_downloaded`, and none that has one; without `--all` the items are those
of today with the new fields; `memory_bytes` follows 12.4; a failed download shows `failed` with its
message. Section 15.8 adds the cases of the market datasets.

## 15. Datasets by broker market (issue #583)

> Built ([D-131](24_DECISIONS_AND_OPEN_QUESTIONS.md) and
> [D-132](24_DECISIONS_AND_OPEN_QUESTIONS.md); 15.7, an alpha's universe, in NEXT-27). The owner's changes of 2026-12-07 (issue #583): a dataset is general, one per broker, market
> type and bar size, never one per symbol; each broker market has one symbol list, by default its top
> 100 by traded value, which the person changes; a download fetches only that list; an alpha picks its
> symbols by filtering over several markets and asset types at one bar size. Sections 10 to 14 stay; the
> rows not downloaded of 14.1 are the broker markets of 15.5. The screens are [Spec 16](16_WEB_UI.md)
> sections 18.7 (an alpha's universe), 18.12 (the list) and 18.44 (a market's symbols).

### 15.1 Broker markets

A broker market is the market of one type that a broker vth trades with serves through its data source.
Its id is `<source>_<type id>`. The eight are fixed, in this order (each needs the plugin of its source, section 3.1), as `MARKETS` in
`vector_trading/services/markets.py` (new):

| Id | `broker` (`broker_name`) | `type` | Source markets | Currency | Time zone | Default list (15.3) |
|---|---|---|---|---|---|---|
| `binance_spot` | `binance` (Binance) | `spot` | `spot-usdt` | USDT | UTC | the top 100 by traded value |
| `binance_perp` | `binance` (Binance) | `perpetual` | `perp-usdt` | USDT | UTC | the top 100 by traded value |
| `bybit_spot` | `bybit` (Bybit) | `spot` | `spot-usdt` | USDT | UTC | the top 100 by traded value |
| `bybit_perp` | `bybit` (Bybit) | `perpetual` | `perp-usdt` | USDT | UTC | the top 100 by traded value |
| `okx_spot` | `okx` (OKX) | `spot` | `spot-usdt` | USDT | UTC | the top 100 by traded value |
| `okx_perp` | `okx` (OKX) | `perpetual` | `perp-usdt` | USDT | UTC | the top 100 by traded value |
| `dnse_stock` | `dnse` (DNSE) | `stock` | `hose`, `hnx`, `upcom` | VND | Asia/Ho_Chi_Minh | the VN100 basket |
| `dnse_futures` | `dnse` (DNSE) | `futures` | `futures` | VND | Asia/Ho_Chi_Minh | every contract the source lists |

- The type ids are `spot`, `perp`, `stock` and `futures`. `type` takes the design's names: `spot`,
  `perpetual`, `stock` or `futures`.
- `broker` is the source id and `broker_name` the source's name; the currency and the time zone are
  those of the source markets (sections 6b and 6c), which agree within a broker market.
- `markets.get(market_id)` gives `id`, `broker`, `broker_name`, `type`, `currency`, `timezone` and
  `source_markets`; `markets.dataset_id(market_id, bar)` and `markets.parse_dataset_id(dataset_id)`
  make and read `<market>_<bar>`. An unknown market is a `ConfigError` that lists the eight (a market is offered, and usable, only where the plugin of its source is installed).
- The other sources (`yahoo`, `tradingview`, `vietnam`, `hyperliquid`, `dex` and the built-in `synthetic`) and DNSE's `index`
  market have no broker market: their datasets keep the kinds of 10.4 and are downloaded with
  `--source` and `--market`, as today. A new broker market is a row here and in `MARKETS`.

### 15.2 The dataset of a market

- **Id**: `<market>_<bar>`, with bar `1m` or `1d` (`binance_spot_1d`, `dnse_stock_1m`). It is a plain
  dataset id (10.5), so a row not downloaded and the file it becomes have one id.
- **Kind `market`** (10.4; the design's kind `broker`). It holds the bars of the market's list (15.3) at
  its bar size, and may still hold a symbol the list no longer has (15.4).
- **Sidecar**: `vt.dataset.v2` (10.5) with one more kind and one more field, which every writer writes:

  ```ts
  kind: "venue" | "panel" | "import" | "sample" | "market";
  market_id: string | null;   // market: the broker market (15.1); every other kind: null
  ```

  `source` is the broker. `market` is the broker market's one source market (`spot-usdt`), or `null` when
  it has several (`dnse_stock`). Every instrument keeps its own `source` and `market`, and its name is the
  one a download of its venue gives (6d). The origin is a download whose `legs` are one per source market
  that has symbols in the list:

  ```json
  {"schema": "vt.dataset.v2", "id": "dnse_stock_1d", "kind": "market", "market_id": "dnse_stock",
   "source": "dnse", "market": null, "interval": "1d", "timezone": "UTC", "unit": "VND",
   "instruments": [
     {"name": "FPT", "source": "dnse", "market": "hose", "vendor_symbol": "FPT", "unit": "VND", "scale": 1},
     {"name": "SHS", "source": "dnse", "market": "hnx", "vendor_symbol": "SHS", "unit": "VND", "scale": 1}],
   "origin": {"type": "download",
              "request": {"start": "2021-12-08T00:00:00Z", "end": null, "symbols": ["FPT", "SHS"]},
              "legs": [{"source": "dnse", "market": "hose", "symbols": ["FPT"], "symbol_map": {},
                        "scale": null, "start": null},
                       {"source": "dnse", "market": "hnx", "symbols": ["SHS"], "symbol_map": {},
                        "scale": null, "start": null}],
              "skipped": [], "live": false}}
  ```

  (The other fields are those of 10.5.)
- **Refresh**: by the market's list (15.4), never by the stored request.

### 15.3 The symbol list

Each broker market has one symbol list, shared by its two bar sizes: what a download of its datasets
fetches.

- **The default** is the first 100 symbols by traded value, or all of a market that has fewer
  (`default_count`), ranked once from the source's public market data. The crypto markets read two
  public calls of the source: the instrument list that `symbols()` reads today (Binance
  `exchangeInfo`, Bybit `v5/market/instruments-info`, OKX `api/v5/public/instruments`) and the
  market's 24-hour tickers that `quotes()` reads (Binance `ticker/24hr`, Bybit `v5/market/tickers`,
  OKX `api/v5/market/tickers`). They rank the symbols the instrument list marks tradable by their
  traded value in the quote currency (an OKX swap: its base volume times its last price).
  `dnse_stock` takes the VN100 basket as DNSE lists it (the source's group `VN100`, one request to
  its symbol list, in its order), so its default holds HOSE stocks only; `dnse_futures` takes every
  contract the source lists (a table in the source, no request). A symbol of the default has its
  `rank`, 1 to `default_count`.
- **The file**: `<home>/data/markets/<market>.json`, written atomically:

  ```json
  {"schema": "vt.data.market.v1", "id": "binance_spot", "ranked": "2026-12-08T09:00:00Z",
   "default": ["BTCUSDT", "ETHUSDT"],
   "symbols": [{"symbol": "BTCUSDT", "name": "BTC/USDT", "category": null, "rank": 1,
                "value_per_day": 1523000000.0, "source_market": "spot-usdt"},
               {"symbol": "ETHUSDT", "name": "ETH/USDT", "category": null, "rank": 2,
                "value_per_day": 1011000000.0, "source_market": "spot-usdt"}],
   "changed": null}
  ```

  `default` is the ranking's symbols by rank; `symbols` is the list: the default's symbols that are kept,
  by rank, then the added ones in the order they were added; `changed` is when the person last changed
  the list, `null` while it is the default.
- **`SymbolEntry`** (the design's type): `symbol`; `name`, the source's name, else the symbol;
  `category`, `null` for every symbol in this version, since no source serves a sector or a coin group;
  `rank`, `null` for an added symbol; `value_per_day`, the traded value of the 24 hours read when the
  market was ranked (for an added symbol, when it was found), in the market's currency, `null` where the
  source serves none (`dnse_stock`, `dnse_futures`); and `source_market`, the source market the symbol
  belongs to, which picks its download leg.
- **`MarketSymbols`** (the design's type), from `symbol_lists.get(settings, market_id, http=None)` and
  the commands of 15.6: `id`, `broker`, `broker_name`, `type` and `currency` (15.1); `symbols`;
  `default_count`; `added` (in `symbols`, not in `default`); `removed` (in `default`, not in
  `symbols`); `changed`; and `downloaded`, per bar size the symbols the market's dataset holds now, `[]`
  while it is not downloaded (it may hold a removed symbol). `symbol_lists.missing(settings, market_id,
  bar)` gives the symbols of the list that the dataset does not hold.
- **When it changes**: only by `data markets set` and `reset` (15.6). A download and a refresh never rank
  again, so a dataset's symbols change only when the person changes the list.
- **When it is made**: the first command that needs the list and may reach the network ranks the market
  and saves the file: `data download --id`, `data refresh`, `data markets list`, `set`, `reset` and
  `find`. A command that reads no network (`data list`, `data show`, a backtest) reads the file only;
  a market without a file has an empty list (`symbols` `[]`, `default_count` 0), and
  `symbol_lists.get` without `http` gives it so.

### 15.4 The download by list

`vth data download --id <market>_<bar>`, with none of `--source`, `--market`, `--symbols`, `--legs`,
`--scale`, `--symbol-map` and `--symbol-template`, downloads the market's list into that dataset:

- It ranks the market first when it has no list (15.3), then fetches one leg per source market with
  symbols in the list (`dnse_stock`: up to three legs), at most 500 symbols in all (6d), at the id's bar
  size: `--interval` may be left out, and when given it must be that bar size.
- The period is `--start` and `--end`, as today; `--mode replace` (the default) writes a new file and
  `merge` adds to the one there, as today.
- `vth data refresh <market>_<bar>` brings the dataset up to date by its list: each listed symbol it holds
  from its newest bar, and each listed symbol it does not hold over the dataset's whole period, from its
  first bar. A symbol the list no longer has keeps its bars and is no longer fetched; deleting the
  dataset drops them.
- A market id with any option of the first line is a usage error; an id whose market is unknown is an
  ordinary dataset id and downloads as today; an existing dataset of that id of another kind is refused,
  naming its kind.
- While the job runs the row is `downloading`; after it, `downloaded`, or `failed` with the message (14.1).

### 15.5 The one list

`vth data list --all` (14.1) lists, after every dataset file, every broker market at `1m` and `1d` that
has no dataset yet, in the order of `MARKETS` and then `1m`, `1d`: state `not_downloaded`, id
`<market>_<bar>`, the market's fields below, `listed` from its file, and `null` file facts. It replaces
the rows `<source>:<market>:<bar size>` planned before [D-131](24_DECISIONS_AND_OPEN_QUESTIONS.md).

Every item of `vt.data.list.v1` and `vt.data.show.v1` gains, beside the fields of 10.6 and 14.1:

| Field | A market dataset, or a row not downloaded | Every other kind |
|---|---|---|
| `market_id` | the broker market (15.1) | `null` |
| `broker`, `broker_name` | the broker's source id and its name | `null` |
| `type` | `spot`, `perpetual`, `stock` or `futures` | `null` |
| `listed` | the symbols of the market's list now (15.3), `[]` while it has none | `[]` |

The listed symbols the dataset does not hold are the ones a refresh fetches; `data show` of a market
dataset also gives them, as `missing`. The field `download` once planned for 14.1 is not served: a row
not downloaded is downloaded by its id (15.4). `data list` and `data show` still read no network.

### 15.6 Commands over the lists

| Command | Envelope | Answer |
|---|---|---|
| `vth data markets list` | `vt.data.markets.v1` | `{"items": [MarketSymbols]}`, in the order of `MARKETS`; a market with no list yet is ranked then and saved |
| `vth data markets set <market> <symbols>` | `vt.data.markets.market.v1` | the market as it now is (`MarketSymbols`) |
| `vth data markets reset <market>` | `vt.data.markets.market.v1` | the market as it now is, with its default ranked again |
| `vth data markets find <market> <query>` | `vt.data.markets.find.v1` | `{"items": [SymbolEntry]}`: at most 50 symbols the broker lists whose symbol or name holds the query, by traded value |

- `set` takes comma-separated symbols, at least one and at most 500 (the cap of a download, 6d), each one the broker
  lists; an unknown symbol or market is a `ConfigError` naming it, and a symbol given twice is kept once.
  A symbol that the list's `symbols` holds keeps its entry without a new read. Any other, an added
  symbol or a default symbol removed before, is looked up in the source's public market data that
  `set` reads then, as `find` reads it (the instrument list and the 24-hour tickers, or DNSE's symbol
  list), which gives its `name`, `value_per_day` and `source_market`. So a `set` that only keeps and
  removes symbols reads no network, and a market with no list yet is ranked first (15.3).
  The default's symbols kept stay by rank and the added ones follow in the order given; `changed` is now.
- `reset` ranks the market again and makes the list the new default; `changed` becomes `null`.
- `find` takes a query of at most 64 characters, which only filters the symbols the source listed; it
  is sent to no source. A market with no list yet is ranked first (15.3).
- Neither deletes bars: a market dataset keeps a removed symbol's bars until the person deletes it.
- The phone is refused all four ([Spec 30](30_MOBILE_REMOTE.md) section 4.2): `set` and `reset` change
  the PC's lists, `list` and `find` may reach the network from the PC, and the screens that use them are
  PC only. A bot reads `list` and `find` with platform access `read`; `set` and `reset` need the user's
  confirmation, as `data download` does ([Spec 31](31_BOT_MODE.md) section 5).
- Outbound data: `list` (for a market with no list yet), `set` (for a market with no list yet, or a
  symbol its list does not hold), `reset` and `find` read the source's public market data (its
  instrument list and 24-hour tickers, or DNSE's symbol list; no key, no account) from the hosts it
  uses today.

### 15.7 An alpha's universe

An alpha's data recipe (the `data=` of `@register_alpha`, [D-65](24_DECISIONS_AND_OPEN_QUESTIONS.md);
`vector_trading/host/recipe.py`) holds `instruments`, as today, or `universe`, never both:

```json
{"universe": {"bar": "1d", "markets": ["binance_spot", "bybit_spot"],
              "filter": {"search": "", "categories": [], "top": 20, "min_value": 5000000},
              "include": ["bybit_spot:TONUSDT"], "exclude": ["binance_spot:USDCUSDT"]}}
```

- `bar` is `1m` or `1d`; each market means its dataset `<market>_<bar>`; an instrument key is
  `<market>:<symbol>`.
- **Resolve** (`universe.resolve`, in `vector_trading/services/universe.py`, new): per market, the
  list's symbols whose symbol or name holds `search` (any case), whose `category` is in `categories`
  (`[]`: every one) and whose `value_per_day` is at least `min_value` (`null`: any), by `value_per_day`
  from high to low, the first `top` (`null`: all); then `include` is added and `exclude` removed. A
  `null` traded value never passes `min_value` and sorts after every value, then by `rank`, then by
  symbol. Only a symbol of a market's list can be chosen: an `include` key that is not one (or that names
  a market the universe lacks) is refused, naming it. The result is by market, in the universe's order,
  then as sorted; a symbol added by `include` that the filter did not find follows the ones it found,
  sorted the same way. An `exclude` key that is not chosen changes nothing.
- **The panel**: a run without a dataset builds `data_<alpha>` (`ohlcv.build_for_alpha`, which hands a
  universe to `universe.panel`) from the market datasets `<market>_<bar>`, cut to the chosen symbols, at
  `bar`: the rows of each symbol keep the bar ends of its dataset, and the panel is a dataset of kind
  `panel` whose origin keeps the universe. It is built again when the universe, a market's list or a
  dataset's fingerprint changed, and read as it is otherwise. A name that two markets of the universe give
  (among the chosen symbols) is `<name>_<MARKET ID>` in this panel, in capitals (`BTCUSDT_BINANCE_SPOT`,
  `BTCUSDT_BYBIT_SPOT`), which meets the rule of 6d; a name only one market gives keeps its name, and
  every instrument keeps its venue (10.5), its vendor symbol and its unit.
- **Not downloaded**: a chosen symbol that its market's dataset does not hold is refused before the run,
  with the command to run: `vth data download --id bybit_spot_1d` when the dataset does not exist,
  `vth data refresh binance_spot_1d` when it lacks the symbol.
- **Profiles** ([D-132](24_DECISIONS_AND_OPEN_QUESTIONS.md)): a profile fits a universe when every market
  of it has the profile's currency and time zone. A run with a profile that does not fit is refused,
  naming the markets that differ, before the panel is built; a run with one that fits lists the venues of
  the chosen symbols that the profile was not made for among its assumptions (one line, `Profile <id> was
  not made for <venues>`). A venue is a broker market, and for `dnse_stock` one exchange of it
  (`dnse_stock/hnx`); a built-in profile is made for its own market (`binance_spot`, `vn_stock_hose` for
  `dnse_stock/hose`, and so on), and any other profile for the broker market of its own id, if it has
  one. Markets of two currencies or time zones are traded together only in a book
  ([D-112](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
- **Commands**: `vth alphas new <name> --data '{"universe": {...}}'` writes the universe into a new alpha;
  `vth alphas save <name> --data '{"universe": {...}}'`, with no source file and with `--if-match` as
  today, rewrites only the decorator's `data=` (a file and `--data` together are a usage error). Both
  answer with the alpha, `profiles` (the profiles that fit, of kind `spot`, which a backtest takes,
  sorted by id) and `currency` (the universe's, `null` while its markets differ). `save --data` takes a
  universe only, and writes it where the alpha's `@register_alpha` has `data=` (it adds one when there is
  none); the rest of the file is kept byte for byte. A universe alpha has no named instrument, so
  `alphas new` takes `blank`, `trend`, `mean_reversion` or `cross_sectional` for it. `alphas show` and
  `alphas list` give `universe`, `null` for an alpha over `instruments`. An alpha over `instruments`
  runs as today.

### 15.8 Tests

- `tests/python/test_markets.py` (new): the eight markets and their source markets; `<market>_<bar>`
  made and read back, a colon and an unknown market refused; the default from a recorded instrument
  list and recorded tickers is the top 100 tradable symbols by traded value, `dnse_stock`'s is the
  VN100 group and `dnse_futures`'s every contract; `added`, `removed` and `missing`.
- `tests/python/test_data_list.py` (14.4): `data download --id binance_spot_1d` fetches exactly the list
  and writes kind `market`; `dnse_stock_1d` writes one leg per exchange; a refresh fetches a newly listed
  symbol over the whole period and keeps a removed one's bars; `data list` opens no socket.
- `tests/python/test_symbol_lists.py` (new): `set`, `reset` and `find` on recorded answers; 501 symbols,
  an unknown symbol and an unknown market refused; a `set` that only keeps and removes symbols sends no
  request, and one that adds a symbol reads the recorded instrument list and tickers; `set` on a
  market with no list ranks it first; `set` then a download fetches the new list; the phone is refused
  all four, and a bot reads `list` and may not run `set`.
- `tests/python/test_alpha_universe.py` (new): the resolve cases (search, categories, `top` after the
  other filters, `min_value`, `include`, `exclude`, a `null` value); the fit rule; a recipe with both
  `instruments` and `universe` refused; a run over two market datasets of one currency builds one panel
  with the shared names renamed; an alpha over `instruments` runs as before.
- Every test reads recorded answers through `httpx.MockTransport` and opens no socket.
