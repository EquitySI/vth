# Spec 27: Data Sources, Download Jobs and Dataset Tools

| | |
|---|---|
| **Status** | Ready. Extends [Spec 14](14_DATA_LOADING_AND_INGESTION.md) (which describes a Rust fetcher for Binance) with a **Python** download layer for several markets, and adds dataset query, statistics and merge. See [D-58 to D-61](24_DECISIONS_AND_OPEN_QUESTIONS.md). Section 10: **planned, not built** ([D-117](24_DECISIONS_AND_OPEN_QUESTIONS.md), issue #583): one dataset format for every source and market, with the venue in every dataset's identity. |
| **Milestone** | M3 |
| **Code** | `vector_trading/services/sources/`, `services/downloads.py`, `services/dataset_query.py`, `server/routes/sources.py`, `web/src/pages/` |
| **Depends on** | [26 Python API server and UI](26_PYTHON_API_AND_VITE_UI.md), [14 Data loading](14_DATA_LOADING_AND_INGESTION.md), [07 Market profiles](07_MARKET_PROFILES.md) |

---

## 1. Decisions

| # | Decision |
|---|---|
| D-58 | **Downloading is Python** (`httpx`), not Rust. A download is network-bound and changes with every vendor; the Rust core only ever sees a finished Parquet panel. |
| D-59 | **Sources are plug-ins** behind one small interface (`Source`): `markets`, `groups`, `symbols`, `plan`, `fetch`. Built in: `dnse`, `vietnam`, `binance`, `okx`, `bybit`, `hyperliquid`, `dex` (GeckoTerminal pools), `yahoo` (global), `synthetic` (offline). `register_source()` adds another. |
| D-60 | **Vietnam is first-class.** The `vietnam` source lists HOSE, HNX, UPCOM, ETFs, VN30 futures and indices, with the baskets investors actually use (VN30, VN100, HNX30, ...). Every market and symbol carries `tradable`: an index is data only, a covered warrant is excluded by default. Built-in Vietnamese market profiles are provided. |
| D-61 | **Datasets are Parquet** `{id}.parquet` plus a sidecar `{id}.meta.json` recording source, market, interval, symbols, scale and the request, so a dataset can be **refreshed** and so every number has a provenance. |

## 2. The panel a download writes

Columns `datetime` (bar **end**, UTC), `symbol`, `open`, `high`, `low`, `close`, `volume`, sorted by
`(symbol, datetime)` with unique `(symbol, datetime)`. Prices are floats in the quote currency.

| Source | Bar end | Price unit |
|---|---|---|
| `binance` | open time + interval (UTC) | quote asset (USDT) |
| `okx` | open time + interval (UTC); daily bars ask OKX for `1Dutc`, the day that starts 00:00 UTC | USDT |
| `bybit` | open time + interval (UTC) | USDT |
| `hyperliquid` | open time + interval (UTC) | USDC |
| `dex` | open time + interval (UTC) | USD (the price of the pool's base token) |
| `dnse` intraday | bar start + 1 minute | stocks VND (the vendor sends thousands; multiplied by 1,000); futures and indices points |
| `dnse` daily | the trading day's close, 15:00 Asia/Ho_Chi_Minh (08:00 UTC) | as intraday |
| `vietnam` intraday | bar start + resolution | VND (the vendor sends thousands; multiplied by 1,000) |
| `vietnam` daily | the day's close, 15:00 Asia/Ho_Chi_Minh (08:00 UTC) | VND |
| `yahoo` daily | 00:00 UTC of the next day (so symbols of different exchanges line up) | listing currency |
| `synthetic` | open time + interval | arbitrary |

> Planned ([D-117](24_DECISIONS_AND_OPEN_QUESTIONS.md)): one daily close per market, so the Vietnamese daily
> bars end at 07:45 UTC like the profiles' last session, and one stored datetime type; section 10.

**The `synthetic` source** serves two offline markets, both reproducible (the same request gives the same
bars, with no network). `random-walk` is a geometric random walk with volatility regimes: no structure, for
tests and for trying the platform. `factor-sim` ("Simulated market with structure") is calibrated for daily
bars: eight symbols (`ALPHA` to `HOTEL`) share one market factor with a calm and a stress regime, and each
has its own beta and strength, a slow trend (a latent daily drift with a half-life of about 34 bars, so
momentum and trend following earn) and a fast gap (a mean-reverting term with a half-life of about two
bars, so short-term reversal earns). The demo alphas `demo_momentum`, `demo_reversion`, `demo_trend` and
`demo_blend` in `alphas/` are written for it. It is not market data.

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
```

`Chunk` = `(symbol, start, end)`. The percentage of a job is `chunks done / chunks planned`. The
HTTP layer retries 429 and 5xx with exponential back-off, honours `Retry-After`, spaces requests by a
per-source minimum delay and checks the job's `CancelToken` between requests. A symbol with no data
is **skipped** and reported; the job fails only when no symbol produced data.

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
`POST /api/v1/datasets/{id}/refresh` re-runs the recorded request from the last stored bar to now, in
`merge` mode.

Only **closed** bars are stored: a bar whose end is after the time of the download is dropped, because
its close would still change (look-ahead). Every downloaded dataset has a realtime feed by default
(`live`, section 4.1).

### 4.1 Realtime feed

`live` (default true) starts a **feed job** when the download succeeds (`result.live_job_id`).
The feed runs on its own thread until cancelled, so it never takes a worker from the job pool, and
polls four times per bar (between 15 s and 5 min). Each poll

1. merges the bars that closed since the last one into `{id}.parquet` (nothing is written when nothing
   changed) and emits `bar` `{new_bars, last, bars[...]}`;
2. emits `quote` `{quotes: [{symbol, price, change_pct, volume, session, at}]}` with the vendor's
   latest prices (the Vietnam market uses the exchange snapshot in VND, Binance the 24-hour ticker,
   OKX, Bybit, Hyperliquid and DEX the snapshots of section 6c, the others the close of the newest
   one-minute bar).

A failed poll is logged and retried; five in a row end the feed. `POST /datasets/{id}/live` starts a
feed (one per dataset), `GET` reports it, `DELETE` stops it, `GET /datasets/{id}/quotes` returns the
latest prices once. Deleting a dataset stops its feed. A feed does not survive a server restart; the
dataset keeps its `live` flag and the UI offers **Go live**.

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

Planned ([D-117](24_DECISIONS_AND_OPEN_QUESTIONS.md)): a union refuses a name that two venues hold
unless `rename_map` separates them, so two venues never become one price series (section 10.4).

## 6. Vietnam markets

DNSE (`dnse`, section 6b) is the preferred Vietnamese source: it has the realtime stream and a deeper
minute history. The `vietnam` source below stays available.

**Hosts.** The `vietnam` source reads public market data from two SSI iBoard hosts, with no key and no
login (`vector_trading/services/sources/vietnam.py`):

| Host | Requests |
|---|---|
| `iboard-api.ssi.com.vn` | Bar history: `GET /statistics/charts/history?resolution=&symbol=&from=&to=`, with `resolution` `1` (minute) or `1D` and `from`/`to` in Unix seconds. |
| `iboard-query.ssi.com.vn` | Symbol lists: `GET /stock/exchange/{hose\|hnx\|upcom}` and `GET /stock/group/{group}` (kept for 30 minutes). Quotes: `GET /stock/{symbol}` for a stock or ETF, `GET /exchange-index/{symbol}` for an index. |

The source sends the symbol, the interval, the date range and the exchange or group name, and sets
the headers `User-Agent: vector-trading/0.1 (research; +<project repository URL>)` (`USER_AGENT` in
`vector_trading/services/sources/base.py`) and `Accept: application/json`. No key, login or account
data is sent. The HTTP library also sends `Host`, `Accept-Encoding` and `Connection`, sends back a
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

Built-in profiles `vn_stock_hose`, `vn_stock_hnx`, `vn_stock_upcom`, `vn_futures_vn30` (VND,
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
`store.panel(selection) -> (DataFrame, summary)`. A raw table that cannot satisfy the panel contract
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
at different times (Hanoi 08:00 UTC, Bitcoin 00:00 UTC), so a panel may name a **clock**
(`align_to`): its bar ends become the panel's, and every other instrument is stamped on them with its
**latest bar that had already closed** (a backward as-of join, never a later bar), no older than
`tolerance_hours` (default the larger of four bars and five days). `age_s` says how old each stamped bar is
(0 for the clock). An alpha then reads another instrument with `ta.ref(close, symbol="VN30")`.
`save_as` writes the panel as a dataset whose sidecar holds the selection (`ohlcv`, no `source`: it is
not refreshable from a vendor) so any backtest, optimization or viewer can use it.

**Bar sizes.** The same instrument can be stored at several sizes (1m and 1d). A panel has one size,
`interval`, and each instrument is read at one stored size (`read_at` names it; otherwise the exact
size, else the coarsest finer size that divides the panel's, else, with a clock, the finest coarser
size):

* **Resampled** (stored finer than the panel): a bar's period is `[end - size, end)`; the bucket is the
  UTC period of the panel's size holding its start; the new bar has the first open, highest high, lowest
  low, last close and summed volume, and **ends where its last bar ended** (a market that closes at
  07:45 UTC has daily bars ending 07:45). A symbol's newest bucket is kept only once its period is over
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

Binance has two markets: `spot-usdt` and `perp-usdt` (USDT-margined perpetuals, suffix `.PERP`, profile
`binance_perp`: shorting allowed, leverage 3; funding, margin calls and liquidation are not modelled).

## 6b. DNSE (`dnse`, D-68)

Public market data of the DNSE price board, **no login**. Verified against the live service.

| What | How |
|---|---|
| History | `GET https://api.dnse.com.vn/chart-api/v2/ohlcs/{stock|derivative|index}?symbol=&resolution=&from=&to=` with `resolution` `1` (minute) or `1D`, `from`/`to` in Unix seconds. One call returns the range as arrays `t o h l c v` (`t` null when empty). `t` is the bar **start**: a minute bar ends a minute later; a daily bar is dated at the Hanoi trading day and ends at its 15:00 close (08:00 UTC). The vendor's `60` (hour) is refused, only `1H` works, so the source serves `1m` and `1d` and the panel resamples. |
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

Four sources read public crypto market data over HTTPS, with no key and no login
(`vector_trading/services/sources/okx.py`, `bybit.py`, `hyperliquid.py`, `dex.py`). Each serves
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
`User-Agent: vector-trading/0.1 (research; +<project repository URL>)` (`USER_AGENT` in
`vector_trading/services/sources/base.py`); a Hyperliquid request adds
`Content-Type: application/json` and `Content-Length` for its JSON body. No key, login, account or
wallet data is sent. Spec 36 section 3.2 (D-93) gives a published build the user agent
`vth/<version> (research; +<public repository URL>)`; the code does not send it yet. As for the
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
* **Sidecar.** One leg keeps the single-source sidecar, with `symbol_map` when a name changed. Several
  legs are recorded as `source` `composite`, market `multi`, `symbols` the panel names and `legs` the
  records, each with its vendor `symbols`, `symbol_map` and `assigned_symbols`. A dataset with several
  legs has one bar size. Refresh re-runs each leg under its own names from its own newest bar; the
  live feed of a dataset with several legs is always polled, even when one vendor can push bars. The
  OHLCV store gets each leg under its own source and market. Planned
  ([D-117](24_DECISIONS_AND_OPEN_QUESTIONS.md)): a dataset with several legs is a panel, and its
  sidecar records each instrument's venue (section 10.5).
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

Sources are tested with `httpx.MockTransport` (no network): pagination, units and bar-end times,
retry on 429 and 5xx, skipped symbols, cancellation. Services and routes are tested with the offline
`synthetic` source. `scripts/smoke_sources.py` calls the real vendors (run by hand, not in CI).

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
| CDATA-01 | `okx`, `bybit`, `hyperliquid` and `dex` sources (section 6c) |
| CDATA-02 | Download legs, `symbol_map`, `symbol_template` and merge `rename_map` (section 6d) |
| WEB-D1 | Download page, jobs tray |
| WEB-D2 | Dataset viewer: data, stats, chart, merge |

## 10. One dataset format for every source (planned, issue #583)

> Planned ([D-117](24_DECISIONS_AND_OPEN_QUESTIONS.md)), not built. Sections 2 to 7 describe what runs
> today; the build card brings the code to this section and updates them in the same pull request.
> [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) is unchanged: its columns, types and time rule are the
> format, and the other specs and the code are brought to it.

### 10.1 What was compared, and what differed

Specs 03, 14 and 27 were read against each other and against the code on 2026-12-06: the sources in
`vector_trading/services/sources/`, `services/downloads.py`, `services/dataset_query.py`,
`services/ohlcv.py`, `services/data.py` and `crates/vt-io/src/store.rs`.

| # | Topic | What differs today | Fix |
|---|---|---|---|
| 1 | Columns | [Spec 14](14_DATA_LOADING_AND_INGESTION.md) section 8 says the Binance fetcher writes `quote_volume` and `trades`. That Rust fetcher and `vth data fetch` are gone, and every source of this spec writes seven columns (`Bar` in `sources/base.py`) | The seven columns of 10.2 from every source. Other numeric columns come only from an import or a merge and pass through, as Spec 03 section 1.1 says |
| 2 | Types | A download, a refresh and a live feed (`downloads._SCHEMA`), a merge (`dataset_query._TIME`) and `data sample` store `datetime` as `Datetime("us", "UTC")`. An OHLCV panel stores `Datetime("ns", "UTC")` (the Rust panel), as Spec 03 section 1.1, the store and the engine do | Every dataset file stores `Datetime("ns", "UTC")`; a reader still accepts another unit or zone and converts it, as it does today |
| 3 | Daily bar end, Vietnam | `dnse` and `vietnam` end a daily bar at 15:00 Asia/Ho_Chi_Minh (08:00 UTC, `DAILY_CLOSE`). The Vietnamese profiles end their last session at 14:45, so Spec 03 section 1.3, and a date-only import with that profile (Spec 14 section 3), give 07:45 UTC | One rule (10.3): a daily bar ends at its market's close, 14:45 Asia/Ho_Chi_Minh (07:45 UTC) for every Vietnamese market |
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
| Vietnam: `hose`, `hnx`, `upcom`, `etf`, `futures`, `index` (`dnse`, `vietnam`) | 14:45 Asia/Ho_Chi_Minh | 07:45 |
| `yahoo` `global` (several exchanges, no single close) | 24:00 UTC | 00:00 of the next day |

- **Closed bars only.** A bar whose end is after the time of the download is not stored (section 4).
- **Resampling** (section 6a). A daily bucket's bar ends at the market's close, or at the end of its
  last minute bar when that is later. A minute bar is never moved earlier.
- **The Vietnamese close.** The closing auction ends at 14:45. Put-through deals can still be reported until
  15:00, so a vendor's daily volume that includes them is complete up to 15 minutes after the bar's end.
  No fill rule of Spec 10 can use this, because fills happen at a later bar. Only a panel whose clock
  has bars between 07:45 and 08:00 UTC could see it early.

**Names.** An instrument is named by its venue's own symbol, spelled the source's way (`normalize_symbol`,
section 6d). A market's suffix is added when the venue's own symbols do not already say what the
instrument is: every perpetual market whose ids do not mark it carries `.PERP` (`binance`, `bybit`,
`hyperliquid`), while OKX swap ids already end in `-SWAP`. A download can rename with `symbol_map` or
`symbol_template` (section 6d).

The same name at two venues is two instruments (`BTCUSDT` of `binance` and of `bybit`); the venue tells them apart (10.4).
In the store, `symbol` is the vendor's symbol and `instrument` is this name; in a dataset, the
`symbol` column holds this name.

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
  symbol)`.
- **Import.** A dataset of kind `import` comes from `data import`. Its venue is what the person states
  (`--source`, `--market`); without them it is `null` and the list shows "Unknown venue".
- **Sample.** A dataset of kind `sample` comes from `data sample`: generated bars with no venue (`source`
  and `market` null), listed as "Generated sample". Generate examples downloads from the `synthetic`
  source, so its datasets are of kind `venue`.
- **Never one series from two venues.** A union merge refuses a name that two venues hold:
  "BTCUSDT is in binance spot-usdt (majors_1m) and in bybit spot-usdt (bybit_1m). Give each a name with
  rename_map." Two datasets of the same venue still dedupe on `(datetime, symbol)` with `prefer`, as
  today. A join keeps venues apart by column (`close_bybit_1m`) and records where each column came
  from in `columns`. The store already refuses one instrument name from two venues in one panel
  (section 6a).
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
  interval: string;                    // 1m 5m 15m 30m 60m 120m 240m 1d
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

### 10.7 What the build changes

1. `downloads._SCHEMA`, `dataset_query._TIME` and `data sample` store `datetime` as `Datetime("ns", "UTC")`.
2. `Market` gains `close`. `dnse` and `vietnam` end daily bars at the market's close (07:45 UTC) instead of
   `DAILY_CLOSE`; crypto, `synthetic` and `yahoo` markets state 24:00 UTC. A test checks that every
   built-in market with a profile has the same close as that profile.
3. The store's resampling ends a daily bucket at the market's close, never before its last minute bar.
4. One writer of `vt.dataset.v2` used by every path of 10.5, which writes the Parquet file and then the
   sidecar atomically (finding 14); readers accept the old shapes.
5. `dataset_query.merge` refuses a union name held by two venues (from the sidecars; an unknown venue and a
   sample each count as a venue of their own).
6. A one-time migration at the first start of that version, logged: it re-stamps the `dnse` and
   `vietnam` daily bars from 08:00 to 07:45 UTC in the store's `1d` files and in the datasets whose
   sidecar names those sources at `1d`, and writes a `vt.dataset.v2` sidecar for every dataset. A run made
   before it shows its dataset as modified, because the fingerprint changed (Spec 14 section 8.3), which
   is true.
7. `data import` gains the optional `--source` and `--market` of 10.4: lowercase ids, which need not
   be sources vth downloads from.

### 10.8 Tests

- `tests/python/test_dataset_format.py` (new):
  - every source's frame, through `httpx.MockTransport`, has the columns and types of 10.2;
  - a Vietnamese daily bar ends at 07:45 UTC, and a resampled daily bar of a stock with no trade after 10:12 does too;
  - each writer's sidecar validates against `vt.dataset.v2`, and a write that fails leaves the old Parquet file
    and sidecar whole;
  - a union of two venues that share a name is refused, and one of a single venue dedupes;
  - `ohlcv.build_for_alpha` reuses a panel whose `vt.dataset.v2` sidecar holds the same `recipe_key`;
  - the migration re-stamps 08:00 rows once, and a second run changes nothing.
- `tests/api/test_sources.py`: every built-in market's close equals its profile's last session end.
