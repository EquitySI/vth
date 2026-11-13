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

## 7. UI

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
