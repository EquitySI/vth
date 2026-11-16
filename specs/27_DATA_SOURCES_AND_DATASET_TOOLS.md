# Spec 27: Data Sources, Download Jobs and Dataset Tools

| | |
|---|---|
| **Status** | Ready. Extends [Spec 14](14_DATA_LOADING_AND_INGESTION.md) (which describes a Rust fetcher for Binance) with a **Python** download layer for several markets, and adds dataset query, statistics and merge. See [D-58 to D-61](24_DECISIONS_AND_OPEN_QUESTIONS.md). |
| **Milestone** | M3 |
| **Code** | `vector_trading/services/sources/`, `services/downloads.py`, `services/dataset_query.py`, `server/routes/sources.py`, `web/src/pages/` |
| **Depends on** | [26 Python API server and UI](26_PYTHON_API_AND_VITE_UI.md), [14 Data loading](14_DATA_LOADING_AND_INGESTION.md), [07 Market profiles](07_MARKET_PROFILES.md) |

---

## 1. Decisions

| # | Decision |
|---|---|
| D-58 | **Downloading is Python** (`httpx`), not Rust. A download is network-bound and changes with every vendor; the Rust core only ever sees a finished Parquet panel. |
| D-59 | **Sources are plug-ins** behind one small interface (`Source`): `markets`, `groups`, `symbols`, `plan`, `fetch`. Built in: `vietnam`, `binance`, `yahoo` (global), `synthetic` (offline). `register_source()` adds another. |
| D-60 | **Vietnam is first-class.** The `vietnam` source lists HOSE, HNX, UPCOM, ETFs, VN30 futures and indices, with the baskets investors actually use (VN30, VN100, HNX30, ...). Every market and symbol carries `tradable`: an index is data only, a covered warrant is excluded by default. Built-in Vietnamese market profiles are provided. |
| D-61 | **Datasets are Parquet** `{id}.parquet` plus a sidecar `{id}.meta.json` recording source, market, interval, symbols, scale and the request, so a dataset can be **refreshed** and so every number has a provenance. |

## 2. The panel a download writes

Columns `datetime` (bar **end**, UTC), `symbol`, `open`, `high`, `low`, `close`, `volume`, sorted by
`(symbol, datetime)` with unique `(symbol, datetime)`. Prices are floats in the quote currency.

| Source | Bar end | Price unit |
|---|---|---|
| `binance` | open time + interval (UTC) | quote asset (USDT) |
| `vietnam` intraday | bar start + resolution | VND (the vendor sends thousands; multiplied by 1,000) |
| `vietnam` daily | the day's close, 15:00 Asia/Ho_Chi_Minh (08:00 UTC) | VND |
| `yahoo` daily | 00:00 UTC of the next day (so symbols of different exchanges line up) | listing currency |
| `synthetic` | open time + interval | arbitrary |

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
   latest prices (the Vietnam market uses the exchange snapshot in VND, Binance the 24-hour ticker, the
   others the close of the newest one-minute bar).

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

## 6. Vietnam markets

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

## 6a. The OHLCV store (`ohlcv.py`)

Datasets are one file per download. The **OHLCV store** is the other view: every bar of every
market in **one Polars frame**, `data/store/ohlcv.parquet` (a subfolder, so it is never listed as a
dataset), sorted by `(source, market, symbol, interval, datetime)`.

| Column | Meaning |
|---|---|
| `datetime` | bar end, UTC (the contract of Spec 03) |
| `source`, `market`, `interval` | where the bar came from (`vietnam` / `futures` / `1d`) |
| `symbol` | the vendor's symbol (`BTCUSDT`) |
| `instrument` | the **panel name**: the symbol plus the market's `suffix` (`.PERP` for Binance perpetuals), so spot `BTCUSDT` and `BTCUSDT.PERP` are two instruments of one symbol |
| `open` .. `volume` | the bar, as downloaded (already multiplied by `scale`) |
| `scale` | the multiplier applied at download (100,000 for VN30 futures) |

Every download upserts its bars (key `source, market, symbol, interval, datetime`; a repeat is a
no-op and rewrites nothing), including each bar a live feed adds. `sync` puts datasets that predate the
store into it.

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
| WEB-D1 | Download page, jobs tray |
| WEB-D2 | Dataset viewer: data, stats, chart, merge |
