# 05. Data: `vth data`

Sources: [Spec 14](../../specs/14_DATA_LOADING_AND_INGESTION.md) (all sections);
[Spec 03](../../specs/03_DATA_MODEL_AND_CONTRACTS.md) §1, §2, §5.1; [Spec 13](../../specs/13_CLI.md) §3.5, §5.
Common rules: [01_conventions.md](01_conventions.md). Tags: **[spec]** / **[proposed]**
([legend](README.md#2-legend)). Numbers are illustrative.

## 1. Background

### 1.1 The panel

All market data is a long table, one row per `(symbol, datetime)`:

| Column | Type | Rule |
|---|---|---|
| `datetime` | `Datetime("ns","UTC")` | **End time of the bar**, UTC. A 1-hour bar opening at 12:00 UTC is stamped `13:00:00Z`; a `binance_spot` daily bar for 2026-03-02 is stamped `2026-03-03T00:00:00Z`. |
| `symbol` | String | Non-empty, case-sensitive |
| `open`, `high`, `low`, `close` | Float64 | `> 0`; `high >= max(open, close)`; `low <= min(open, close)` |
| `volume` | Float64 | `>= 0` |
| `adj_factor` | Float64 | Optional, reserved; must be `1.0` on every row if present |
| other numeric columns | numeric | Passed through (`quote_volume`, `trades`) |

Accepted input: Parquet (preferred), CSV, or a directory of Parquet files (one per symbol; the symbol
comes from a `symbol` column or the file name). Column aliases are matched case-insensitively:
`date`/`time`/`timestamp`/`ts` -> `datetime`, `ticker`/`code` -> `symbol`, `vol` -> `volume`. An
`adj_close` column is ignored with a notice. Naive datetimes are assumed UTC (notice on stderr);
date-only values need a profile (the session close of that day is used).

### 1.2 Datasets and sidecars

A **dataset** is a Parquet panel in the data directory (default `./data`) with an optional sidecar
`<name>.meta.json`. `<name>` is the file name without `.parquet`; datasets created by the tool match
`^[a-z0-9_]{1,64}$`. The sidecar is written atomically **after** the Parquet file:

```json
{"schema": "vt.dataset.v1", "name": "binance_1h", "source": "binance",
 "created_at": "2026-03-01T10:00:00Z", "updated_at": "2026-03-05T08:30:00Z",
 "recipe": {"command": "fetch", "symbols": ["BTCUSDT", "ETHUSDT"], "interval": "1h",
            "start": "2025-01-01T00:00:00Z", "end": null, "base_url": "https://api.binance.com"},
 "rows": 17280, "symbols": 2, "interval": "1h",
 "first_datetime": "2025-01-01T01:00:00Z", "last_datetime": "2026-03-05T08:00:00Z",
 "fingerprint": "vt1:...", "size_bytes": 912345}
```

- `source` is `binance`, `sample` or `import`. A Parquet file without a sidecar is still listed with
  `source: unknown` and statistics from the Parquet metadata.
- If the file's fingerprint differs from the sidecar's, `data list` marks the dataset `modified` and
  recomputes the statistics.
- `recipe.end: null` means "up to the latest closed bar at download time".
- A dataset name containing a path separator or `..` is a `DataError`.

### 1.2.1 Where bars come from

vth has one built-in source, `synthetic`: made-up bars, with no network. Every source of a vendor is
a plugin, so install the one you need before you download from it:

| Source | Plugin |
|---|---|
| `binance` | `vth plugins install equitysi/binance-market-data` |
| `dnse` | `vth plugins install equitysi/dnse-market-data` |
| `yahoo` | `vth plugins install equitysi/yahoo-market-data` |
| `tradingview` | `vth plugins install equitysi/tradingview-market-data` |
| `okx`, `bybit`, `hyperliquid`, `dex` | `vth plugins install equitysi/<source>` |
| `vietnam` | `vth plugins install equitysi/vietnam-ssi` |

The Docker image and the desktop app include the first four. Without its plugin a dataset you already
have stays as it is: `data list`, `data show`, `data query`, resampling and backtests work.
`data download`, `data refresh` and `data follow` stop before any request:

```text
The data source 'binance' is in the plugin 'equitysi/binance-market-data'. Run: vth plugins install equitysi/binance-market-data (datasets already downloaded from it stay readable)
```

### 1.3 Fingerprint

`vt1:<sha256 hex>` of the file content (files up to 256 MB) or of size plus the first and last 64 MB
(larger files); a directory hashes the sorted list of `(relative path, file fingerprint)`. It identifies
the **file**, so the same bars with a different compression give a different value (accepted).

### 1.4 Command summary

| Command | Milestone | Network | `--ndjson` |
|---|---|---|---|
| `data inspect FILE` | M1 | no | no |
| `data validate FILE` | M1 | no | no |
| `data convert FILE` | M1 | no | no |
| `data sample` | M1 | no | no |
| `data fetch binance` | M2 | **yes**, public data only | yes |
| `data list` | M2 | no | no |
| `data show NAME` | M2 | no | no |
| `data preview NAME` | M2 | no | no |
| `data refresh NAME` | M2 | **yes** | yes |
| `data anomalies NAME --a A --b B` | CDATA-04 | no | no |
| `data follow ID`, `data follow --list`, `data unfollow ID` | FINAL-06 | no; `vth serve` then fetches | no |

Extra flag for the dataset commands (not a global option) **[proposed]**: `--data-dir DIR` (default
`./data`) on `list`, `show`, `preview`, `refresh`.

### 1.5 Vietnam market data hosts

The `vietnam` source is the plugin `equitysi/vietnam-ssi`, not part of core: `vth plugins install
equitysi/vietnam-ssi` ([Spec 27](../../specs/27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 3). Without it the
commands below name the plugin and this command; a dataset it made stays readable. The hosts are the ones in
the plugin's manifest.

A command that fetches from the `vietnam` source calls one or both of two SSI iBoard hosts
([Spec 27](../../specs/27_DATA_SOURCES_AND_DATASET_TOOLS.md) §6): `vth data download` with that
source (`--source vietnam`, or a `--legs` entry that names it), `vth sources symbols vietnam` on the
`hose`, `hnx` or `upcom` market, `vth paper start --feed live:vietnam:MARKET:SYMBOLS[:INTERVAL]`,
and `data refresh`, `data live` or `data quotes` on a dataset it made. The server's source and
download routes call them the same way.

| Host | Used for |
|---|---|
| `iboard-api.ssi.com.vn` | bar history (`/statistics/charts/history`) |
| `iboard-query.ssi.com.vn` | symbol lists of an exchange or group, and the latest stock, ETF and index quotes |

It requests public market data only: the symbol, the interval and the date range (plus the exchange
or group name for a symbol list). The source sets the headers `User-Agent: vector-trading/0.1
(research; +<project repository URL>)` and `Accept: application/json`; no key, login or account data
is sent. The HTTP library also sends `Host`, `Accept-Encoding` and `Connection`, sends back a cookie
that a host set on the same client, and follows a redirect to the address it names.
The endpoints are **unofficial**, and they may change or stop answering without notice.

---

## 2. `vth data inspect FILE`

**Purpose.** Fast facts about a data file. It reads Parquet metadata and summary statistics, not every
row (a 1 GB file returns in under 2 seconds).

| Argument / flag | Default | Meaning |
|---|---|---|
| `FILE` | required | Parquet file, CSV file or directory. |
| `--profile ID\|PATH` | none | Needed only for date-only input **[proposed]**. |
| `--interval STR` | inferred | Force the interval. |

The interval is inferred from the most common gap between consecutive rows of a symbol.

Markdown:

````markdown
## Data: data/my_panel.parquet

| Field | Value |
|---|---|
| Rows | 34504 |
| Symbols | 8 |
| First bar | 2025-01-01T01:00:00Z |
| Last bar | 2025-06-30T00:00:00Z |
| Interval | 1h |
| Fingerprint | vt1:9c1f0e5ab27d... |

### Columns

| Column | Type | Nulls |
|---|---|---:|
| datetime | Datetime(time_unit='ns', time_zone='UTC') | 0 |
| symbol | String | 0 |
| open | Float64 | 0 |
| high | Float64 | 0 |
| low | Float64 | 0 |
| close | Float64 | 0 |
| volume | Float64 | 0 |
| quote_volume | Float64 | 0 |
| trades | Float64 | 0 |

### Symbols

```text
ADAUSDT, BNBUSDT, BTCUSDT, DOGEUSDT, ETHUSDT, LTCUSDT, SOLUSDT, XRPUSDT
```
````

(The Symbols block lists the first 50 symbols; add `... and N more` after the list when there are more.)

JSON (`vt.data.inspect.v1`):

```json
{"ok": true, "schema": "vt.data.inspect.v1",
 "data": {"path": "data/my_panel.parquet", "rows": 34504, "symbols": 8,
          "symbol_list": ["ADAUSDT", "BNBUSDT"], "start": "2025-01-01T01:00:00Z",
          "end": "2025-06-30T00:00:00Z", "interval": "1h",
          "columns": [{"name": "datetime", "dtype": "Datetime(time_unit='ns', time_zone='UTC')", "nulls": 0}],
          "fingerprint": "vt1:9c1f0e5ab27d..."}}
```

Errors: missing file or unreadable schema -> `DATA_ERROR`.

---

## 3. `vth data validate FILE`

**Purpose.** Full panel validation with a problem report.

| Argument / flag | Default | Meaning |
|---|---|---|
| `FILE` | required | Panel file or directory. |
| `--profile ID\|PATH` | none | Enables the session checks (`outside_session`, `non_trading_day`) and date-only input. |

Exit code: **0** when there is no `error`-severity problem (warnings allowed); **1** with
`DATA_ERROR` when any error exists ([01 §7](01_conventions.md#7-report-commands-check-validate-lint-proposed)).

### 3.1 Rules ([Spec 14](../../specs/14_DATA_LOADING_AND_INGESTION.md) §4)

| Rule id | Severity | Check |
|---|---|---|
| `missing_column` | error | A required column is absent |
| `wrong_type` | error | A column cannot be cast to its type |
| `null_value` | error | Null in a required column |
| `duplicate_key` | error | `(symbol, datetime)` appears twice |
| `non_positive_price` | error | `open`, `high`, `low` or `close` `<= 0` |
| `high_low_order` | error | `high < max(open, close)` or `low > min(open, close)` |
| `negative_volume` | error | `volume < 0` |
| `unsupported_adj_factor` | error | `adj_factor` present and not `1.0` on every row |
| `empty_panel` | error | No rows |
| `mixed_interval` | warning | More than 5% of gaps differ from the inferred interval |
| `outside_session` | warning | An intraday bar ends outside the profile's sessions |
| `non_trading_day` | warning | A bar on a weekday excluded by the weekmask or on a holiday |
| `price_jump` | warning | Close changes by more than 50% in one bar |
| `stale_symbol` | warning | A symbol's last bar is more than 20 bars before the panel end |
| `short_history` | warning | A symbol with fewer than 60 bars |

### 3.2 Markdown (passing, with warnings)

```markdown
## Data validation: data/my_panel.parquet

| Field | Value |
|---|---|
| Valid | true |
| Problems | 2 (0 errors, 2 warnings) |

| Severity | Rule | Symbol | Time | Message |
|---|---|---|---|---|
| warning | short_history | LTCUSDT | - | symbol has 48 bars; fewer than 60 |
| warning | mixed_interval | - | - | 0.3% of gaps differ from 1h |
```

The table lists at most the first **100** problems; when there are more, the line
`Showing 100 of 412 problems.` follows it.

### 3.3 JSON (`vt.data.validate.v1`)

```json
{"ok": true, "schema": "vt.data.validate.v1",
 "data": {"valid": true, "problem_count": 2,
          "problems": [{"rule": "short_history", "severity": "warning", "symbol": "LTCUSDT",
                        "datetime": null, "message": "symbol has 48 bars; fewer than 60"}]}}
```

`severity` is an additive field **[proposed]** (the `Problem` type has it; the schema summary of Spec 13
§5 lists `rule, symbol, datetime, message`). When errors exist, stdout carries the error envelope with
`code: DATA_ERROR`, `message: "panel is invalid (3 problems)"` and `details` equal to this `data` with
`valid: false`.

---

## 4. `vth data convert FILE`

**Purpose.** Normalize a CSV or Parquet file to the panel format and save it as Parquet.

| Argument / flag | Default | Meaning |
|---|---|---|
| `FILE` | required | Input file or directory. |
| `-o, --output FILE` | required | Parquet file to write. |
| `--profile ID\|PATH` | `binance_spot` | Needed for date-only input and session checks. |
| `--overwrite` | off | Replace an existing output file **[proposed]**. |

Behaviour: `load_data(FILE, profile=...)` (aliases renamed, datetimes converted to UTC, types cast,
sorted by `(symbol, datetime)`, interval inferred, validated), then write the Parquet file atomically
(temporary file in the target directory, rename) and its sidecar with `source: import`. An existing
output without `--overwrite` is `CONFIG_ERROR`. Validation warnings are summarized once on stderr;
validation errors are `DATA_ERROR`.

Markdown: a `## Converted data/panel.parquet` record table (`Input`, `Output`, `Rows`, `Symbols`,
`Interval`, `First bar`, `Last bar`, `Fingerprint`). JSON (`vt.data.convert.v1`, **[proposed schema]**):

```json
{"ok": true, "schema": "vt.data.convert.v1",
 "data": {"input": "input.csv", "output": "data/panel.parquet", "rows": 17280, "symbols": 2,
          "interval": "1h", "start": "2025-01-01T01:00:00Z", "end": "2025-06-30T00:00:00Z",
          "fingerprint": "vt1:..."}}
```

Example: `vth data convert input.csv -o data/panel.parquet --profile binance_spot`.

---

## 5. `vth data sample`

**Purpose.** Generate a synthetic sample dataset so everything works offline from the first minute.

```text
vth data sample [ID] [--symbols N] [--bars N] [--interval SIZE] [--seed N]
```

| Argument or flag | Default | Meaning |
|---|---|---|
| `ID` | `sample_panel` | Dataset id (`data.ID_RE`); the dataset is `<data>/<ID>.parquet` with its sidecar. |
| `--symbols N` | `5` | The first N, 1 to 8, of `BTCUSDT`, `ETHUSDT`, `SOLUSDT`, `BNBUSDT`, `XRPUSDT`, `ADAUSDT`, `DOGEUSDT`, `LTCUSDT`. |
| `--bars N` | `1500` | Bars per symbol, 20 to 200,000. |
| `--interval SIZE` | `60m` | A stored bar size: `1m`, `5m`, `15m`, `30m`, `60m`, `120m`, `240m` or `1d`. |
| `--seed N` | `7` | Seed of the generator. |

Properties ([Spec 14](../../specs/14_DATA_LOADING_AND_INGESTION.md) §7): real tickers with synthetic
prices; 24x7 UTC bars stamped at their end, the first ending one bar after 2024-01-01 00:00 UTC, the
same bars for every symbol and no gap; a geometric random walk per symbol with its volatility drawn
again every 200 bars; OHLC rules hold; the columns `datetime symbol open high low close volume`. The
same arguments give the same table. The sidecar says `kind: sample`, with the generator and the seed
as its origin, so the bars are never taken for market history. A bad argument is `CONFIG_ERROR`.

Text: `Wrote <ID>: <rows> rows, <n> symbols`. JSON (`vt.data.sample.v1`): the new dataset's facts.

```json
{"ok": true, "schema": "vt.data.sample.v1",
 "data": {"id": "sample_panel", "file": "sample_panel.parquet", "rows": 7500,
          "symbols": ["ADAUSDT", "BNBUSDT", "BTCUSDT", "ETHUSDT", "SOLUSDT"], "interval": "60m",
          "start": "2024-01-01T01:00:00Z", "end": "2024-03-03T12:00:00Z", "fingerprint": "...", "...": "..."}}
```

Example: `vth data sample --symbols 8 --seed 7`.

---

### 5.1 A simulated market with structure

`vth data sample` makes a plain panel. For a worked example that shows results, download the simulated
market `factor-sim` of the offline `synthetic` source (no network; the same request gives the same bars):

```bash
vth data download --id example_sim -s synthetic -m factor-sim \
    --symbols ALPHA,BRAVO,CHARLIE,DELTA,ECHO,FOXTROT,GOLF,HOTEL --interval 1d \
    --start 2021-01-01 --end 2024-12-31
vth backtest -a demo_momentum -d example_sim -p sim_perp_example
vth optimize -a demo_momentum -d example_sim -p sim_perp_example -g 'lookback=[10,20,40,60]'
```

`sim_perp_example` is a made-up profile that allows shorts; `vth examples generate` puts it into the
profiles folder.

Every symbol shares one market factor and has a slow trend and a fast reverting gap, so the four demo
alphas (`demo_momentum`, `demo_reversion`, `demo_trend`, `demo_blend`) earn, and the optimization shows a
short momentum lookback failing. See [Spec 27](../../specs/27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 2.

---

## 6. `vth data fetch binance`

**Purpose.** Download **public** Binance klines and symbol filters into a Parquet panel with progress
and cancel. Only public market-data endpoints are used: no API key, no account endpoint, nothing
signed. Built into the wheel (cargo feature `binance`; a build without it gives `CONFIG_ERROR` with that
install hint **[proposed]**).

### 6.1 Flags

| Flag | Default | Meaning |
|---|---|---|
| `--symbols A,B,C` | required | Comma-separated symbols (`BTCUSDT,ETHUSDT`). Each is checked against the exchange's symbol list first; an unknown or non-trading symbol is `DATA_ERROR` naming it with the closest match. |
| `--interval I` | required | One of `1m 3m 5m 15m 30m 1h 2h 4h 6h 8h 12h 1d`. |
| `--from DATE` | required (not with `--append`) | Start of the range. |
| `--to DATE` | latest closed bar | End of the range. Omit it to keep "up to the latest closed bar" in the recipe (`end: null`). |
| `-o, --output FILE` | required **[proposed]** | Parquet file to write (the dataset name is the file stem). |
| `--instruments-out FILE` | none | Also write the instruments table (`symbol, lot_size, min_qty, min_notional, tick_size`) from the exchange filters. |
| `--append` | off | Fetch only closed bars newer than the last bar of the existing output; `--symbols` and `--interval` must match it; `--from` is ignored **[proposed]**. |
| `--overwrite` | off | Replace an existing output. |
| `--base-url URL` | `https://api.binance.com` | `https://data-api.binance.vision` is an accepted value **[proposed flag, from Spec 15 §5]**. |
| (global) `--ndjson` | off | Progress events. |

An existing output without `--append` or `--overwrite` is refused (`CONFIG_ERROR`); `--append` with
`--overwrite` is `CONFIG_ERROR` **[proposed]**.

### 6.2 Behaviour ([Spec 14](../../specs/14_DATA_LOADING_AND_INGESTION.md) §8)

1. Validate flags and load the exchange symbol list (`BinanceClient.exchange_info`).
2. For each symbol **in sorted order**, page through `klines` (at most 1,000 rows per request;
   advance the start time past the last row; remove duplicates at page borders).
3. Output follows the panel schema; `datetime` is the bar **end** (open time plus the interval) in UTC;
   columns `open high low close volume` plus `quote_volume` and `trades`. A bar whose end is later than
   the current time is **dropped**: a file never contains an unfinished bar. No adjustment.
4. Rate limiting (`429`, `418`): wait for `Retry-After`, then back off exponentially with a cap, and
   print a notice. A network failure after the retry budget is `DATA_ERROR` carrying the last HTTP status.
5. Write to a **temporary file in the target directory**, rename on success, then write the sidecar
   (`source: binance`, with the recipe). Write the instruments table the same way.
6. Validate the file (rules in section 3.1); gaps are reported, **not filled**; print the summary.

Cancel (`Ctrl-C`, `SIGTERM`, the web cancel button) is checked before each page request and while
waiting; a request in flight is abandoned; cancelling completes **within 2 seconds**; temporary files are
deleted; **an existing dataset is exactly as it was** (a cancelled `--append` adds nothing); exit
code 4 with `CANCELLED`.

### 6.3 Progress ([Spec 14](../../specs/14_DATA_LOADING_AND_INGESTION.md) §8.1)

- Expected bars of a symbol: `ceil((end - start) / interval)`, `end` clamped to the latest closed bar.
  If a symbol's first page shows it started trading later, its total shrinks and `percent` is clamped
  so it never decreases.
- Overall `percent` weights: instruments **0 to 2**, downloading bars **2 to 95** (in proportion to
  bars received), writing the file **95 to 99**, validating and writing the sidecar **99 to 100**.
  `100.0` is reported only with the final result.
- Events are emitted at most 10 times per second and at least once per received page.

### 6.4 Markdown output

stderr shows the bar (terminal only): `[#####---------------]  26.4%  BTCUSDT`. stdout, at the end:

```markdown
## Fetched binance data

| Field | Value |
|---|---|
| Source | binance |
| Symbols | BTCUSDT, ETHUSDT |
| Interval | 1h |
| First bar | 2025-01-01T01:00:00Z |
| Last bar | 2025-07-01T00:00:00Z |
| Rows | 8688 |
| Output | data/binance_1h.parquet |
| Instruments | data/binance_instruments.parquet |
| Appended | false |
| Validation problems | 0 |

Refresh later with: vth data refresh binance_1h
```

### 6.5 JSON and NDJSON

JSON (`vt.data.fetch.v1`):

```json
{"ok": true, "schema": "vt.data.fetch.v1",
 "data": {"source": "binance", "symbols": ["BTCUSDT", "ETHUSDT"], "interval": "1h",
          "start": "2025-01-01T01:00:00Z", "end": "2025-07-01T00:00:00Z", "rows": 8688,
          "output": "data/binance_1h.parquet", "instruments_output": "data/binance_instruments.parquet",
          "appended": false, "problem_count": 0}}
```

`start` and `end` are the first and last bar of the output **[proposed meaning]**;
`instruments_output` is `null` without `--instruments-out`.

NDJSON (`--ndjson`):

```json
{"event": "start", "command": "data.fetch", "total": 8640}
{"event": "progress", "stage": "instruments", "label": null, "done": 1, "total": 1, "percent": 2.0}
{"event": "progress", "stage": "download", "label": "BTCUSDT", "done": 2400, "total": 4320, "percent": 28.3}
{"event": "progress", "stage": "write", "label": null, "done": 1, "total": 1, "percent": 95.0}
{"event": "result", "ok": true, "schema": "vt.data.fetch.v1", "data": {}}
```

### 6.6 Examples

The source `binance` is a plugin: `vth plugins install equitysi/binance-market-data` (section 1.2.1).

```bash
vth data fetch binance --symbols BTCUSDT,ETHUSDT --interval 1h \
    --from 2025-01-01 --to 2025-07-01 -o data/binance_1h.parquet \
    --instruments-out data/binance_instruments.parquet --ndjson
vth data fetch binance --symbols BTCUSDT,ETHUSDT --interval 1h -o data/binance_1h.parquet --append
```

---

## 7. `vth data list`

**Purpose.** The datasets in the data directory with their metadata. Reads only the top level of the
directory; every `*.parquet` file is listed, with or without a sidecar.

| Flag | Default | Meaning |
|---|---|---|
| `--data-dir DIR` | `./data` | Directory to list **[proposed flag]**. |

Markdown:

```markdown
## Datasets

| Name | Source | Symbols | Interval | First bar | Last bar | Rows | Size | Updated |
|---|---|---:|---|---|---|---:|---:|---|
| binance_1h | binance | 2 | 1h | 2025-01-01T01:00:00Z | 2025-07-01T00:00:00Z | 8688 | 912,345 | 2026-03-05T08:30:00Z |
| sample_panel | sample | 5 | 60m | 2024-01-01T01:00:00Z | 2024-03-03T12:00:00Z | 7500 | 312,118 | 2026-03-01T10:00:00Z |
```

`Size` is in bytes with thousands separators. A dataset whose fingerprint no longer matches its
sidecar shows `(modified)` after its name. No datasets: the heading and `No datasets in ./data.`

JSON (`vt.data.list.v1`):

```json
{"ok": true, "schema": "vt.data.list.v1",
 "data": {"items": [{"name": "binance_1h", "path": "data/binance_1h.parquet", "source": "binance",
                     "symbols": 2, "interval": "1h", "start": "2025-01-01T01:00:00Z",
                     "end": "2025-07-01T00:00:00Z", "rows": 8688, "size_bytes": 912345,
                     "updated_at": "2026-03-05T08:30:00Z", "refreshable": true, "modified": false}]}}
```

`refreshable` is true when the dataset has a recipe. `modified` is an additive field **[proposed]**.

## 8. `vth data show NAME`

**Purpose.** One dataset: metadata, columns, how it was downloaded.

Markdown: the list row as a `| Field | Value |` table, `### Columns` (`Column | Type`), `### Recipe` (the
exact command that recreates it, in a `text` code block such as
`vth data fetch binance --symbols BTCUSDT,ETHUSDT --interval 1h --from 2025-01-01 -o data/binance_1h.parquet`)
and `### Symbols`. A dataset without a recipe prints `Recipe: none (source: sample)`.

JSON (`vt.data.show.v1`): the `vt.data.list.v1` item plus `columns [{name, dtype}]`, `recipe` (the sidecar's
recipe object, or `null`), `fingerprint` and `symbol_list`.

Errors: unknown name or a name containing a separator or `..` -> `DATA_ERROR`.

## 9. `vth data preview NAME`

**Purpose.** The first rows of a dataset, paged.

| Flag | Default | Meaning |
|---|---|---|
| `--limit N` | `20` | Rows to show; maximum 1,000 (more is `CONFIG_ERROR` **[proposed]**). |
| `--offset N` | `0` | Rows to skip. |
| `--symbol S` | none | Only rows of this symbol (`total` counts matching rows). |

Markdown: heading `## Preview: binance_1h`, a table with the dataset's columns, and the footer
`Showing rows 1 to 20 of 8688. Next page: vth data preview binance_1h --offset 20`.

JSON (`vt.data.preview.v1`): rows are arrays in column order; datetimes are ISO strings; NaN is `null`.

```json
{"ok": true, "schema": "vt.data.preview.v1",
 "data": {"name": "binance_1h", "columns": ["datetime", "symbol", "open", "high", "low", "close", "volume"],
          "rows": [["2025-01-01T01:00:00Z", "BTCUSDT", 93576.0, 93805.1, 93521.4, 93754.9, 412.7]],
          "limit": 20, "offset": 0, "total": 8688}}
```

## 10. `vth data refresh NAME`

**Purpose.** **Download the dataset's snapshot again** using the recipe in its sidecar (`end: null`
means the new latest closed bar) and replace the dataset atomically on success.

| Flag | Default | Meaning |
|---|---|---|
| `--append` | off | Fetch only newer bars instead of the whole recipe. |
| `--data-dir DIR` | `./data` | **[proposed flag]** |
| (global) `--ndjson` | off | Progress events as in section 6. |

A dataset without a recipe (`sample`, `import`, `unknown`) is refused with `DATA_ERROR` whose message
says how to create one: `vth data fetch binance ... -o data/NAME.parquet`. Progress, cancel and
atomic replacement behave exactly as in sections 6.2 and 6.3: after a cancel or failure the existing
dataset is untouched. The result document is `vt.data.fetch.v1` with `appended` reflecting `--append`
and the output path of the dataset.

Examples: `vth data refresh binance_1h`, `vth data refresh binance_1h --append --ndjson`.

## 11. `vth data anomalies NAME --a A --b B`

**Purpose.** Compare two symbols of one stored dataset, for example the same coin named per venue
(`BTC_BINANCE` and `BTC_HL`, see `data merge --rename` and the download symbol map): the close spread
in basis points, which bars each side has, the volume share and bars worth a second look. It only
reads the dataset: no file is written, rewritten or deleted, and nothing is fetched.

| Flag | Default | Meaning |
|---|---|---|
| `--a A` | required | Symbol A, matched exactly (case sensitive). |
| `--b B` | required | Symbol B, the reference of the spread; must differ from A. |
| `--from DATE`, `--to DATE` | whole dataset | Period, a date or an ISO datetime in UTC, both ends included. |
| `--threshold-pct P` | `10` | Spike and wick threshold in percent; a finite number above 0. |
| `--z-threshold Z` | `4` | Spread z-score threshold; a finite number above 0. |
| `--max-points N` | `500` | Spread series points, 10 to 5,000; the series is thinned beyond that. |
| `--max-anomalies N` | `200` | Flagged bars listed, 1 to 1,000; `total` and `by_kind` count them all. |

**Definitions.**

- Spread: `spread_bps = (A - B) / B * 10000` on the close, on bars of A and B with exactly the same
  UTC timestamp (inner join). A shared bar whose close is missing, NaN, zero or negative on either
  side is left out and counted in `spread.excluded.invalid_price`; a spread too large to represent is
  counted in `spread.excluded.non_finite`. Statistics: mean, sample standard deviation, min, 5th
  percentile, median, 95th percentile, max and mean absolute spread.
- Coverage: a full join on the timestamp gives the bars only in A, only in B and in both.
- Volume: over shared bars with a valid volume (present, finite, not negative) on both sides,
  `share_a = sum(A) / (sum(A) + sum(B))` and `ratio_a_to_b = sum(A) / sum(B)`. Venues count volume in
  their own units, so compare volumes only when both use the same unit.
- Flags, each with its timestamp, symbol and value:
  `spike` when `|close / previous close - 1| * 100 > P`; `wick` when the longer wick beyond the
  open-close body, as a percent of the body edge, is `> P`; `zero_volume` when the volume is 0; `flat`
  when open, high, low and close are equal. These use only that bar and the one before, so they were
  known when the bar closed (`known_at_bar: true`).
- `spread_z`: `z = (spread - mean) / std` with the mean and standard deviation of the **whole selected
  period**, flagged when `|z| > Z`. It uses later bars: it was not known at that bar's time
  (`known_at_bar: false`, `zscore.look_ahead: true`). With fewer than two shared bars, or a spread
  whose standard deviation is below `1e-9 * max(|mean|, 1)` (a constant spread plus float rounding
  noise), there is no z-score and `zscore.reason` says why.

A flag marks a bar to check, not proof of wrong data. A spread is not a tradable arbitrage: it ignores
fees, funding, latency, order book depth and different quote currencies.

**Edges.** A repeated timestamp within a symbol keeps its first row in file order (joins stay one to
one) and is counted in `health.<side>.duplicate_bars`. Two symbols with different bar lengths are a
`CONFIG_ERROR`; a symbol with a single bar has no bar length (`interval` is `null`). A number that
cannot be computed is `null` next to a `reason`, never NaN or infinity.

**Size.** The scan keeps only the two symbols and the period, pushed down into a Parquet file, so
memory grows with the rows of A and B, not with the dataset (a CSV dataset is read whole first, as
every dataset read does). Measured on the sample generator at 8 symbols of 200,000 one-hour bars
(1.6 million rows, a 66 MB file): peak RSS 294 MB in 0.8 s, where `data stats` on the same dataset
peaks at 806 MB; at 20,000 bars per symbol, 152 MB. The list of flagged bars and the series are
capped as above; the series keeps, per bucket of `step` bars, the last spread and the lowest and
highest, so a spike stays visible.

Example, on two sample datasets named as two venues (run on a temporary home with no network):

```console
$ vth data sample ven_a --symbols 1 --bars 2000 --seed 7
$ vth data sample ven_b --symbols 1 --bars 2000 --seed 8
$ vth data merge ven_a ven_b --rename ven_a:BTCUSDT=BTC_BINANCE --rename ven_b:BTCUSDT=BTC_HL --save-as venues
$ vth data anomalies venues --a BTC_BINANCE --b BTC_HL --threshold-pct 3 --max-anomalies 3
## Spread of BTC_BINANCE against BTC_HL (venues)

- Bars: 2000 shared, 0 only in BTC_BINANCE, 0 only in BTC_HL
- Spread bps: mean 5,421.70, std 3,165.06, min -3,698.93, median 5,302.41, max 18,468.98 over 2000 bars
- Volume share of BTC_BINANCE: 0.4994
- Flagged bars: 174 (spike 168, wick 1, zero_volume 0, flat 0, spread_z 5)

| Time (UTC) | Symbol | Flag | Value | Known at the bar |
|---|---|---|---:|---|
| 2024-01-02T14:00:00Z | BTC_BINANCE | spike | 3.0510 | yes |
| 2024-01-02T19:00:00Z | BTC_BINANCE | spike | -3.2646 | yes |
| 2024-01-04T05:00:00Z | BTC_BINANCE | spike | 3.0429 | yes |

Showing 3 of 174 flagged bars.
...
$ vth data anomalies venues --a BTC_BINANCE --b BTC_OKX
Error [CONFIG_ERROR]: dataset 'venues' has no symbol 'BTC_OKX'. It has: BTC_BINANCE, BTC_HL.
```

The two sample symbols are independent random walks, so their large spread is the generator's, not a
market's. JSON (`vt.data.anomalies.v1`): `coverage`, `spread`, `volume`, `health.a`/`health.b`,
`zscore`, `anomalies` (`total`, `by_kind`, `truncated`, `items`) and `series` (`total`, `step`,
`datetime`, `close`, `low`, `high`), with the definitions above in `method`. The server route
`GET /api/v1/datasets/{id}/anomalies?a=A&b=B` takes the same values as query parameters (`from`, `to`,
`threshold_pct`, `z_threshold`, `max_points`, `max_anomalies`) and returns the same document. Who may
run it is the same as for `data query`: the desktop app, the web app and the Father may; a paired
phone and ordinary bots may not (in remote mode the route is a 404, like `/stats`).

## 11a. `vth data follow ID`, `vth data unfollow ID`

**Purpose.** Keep a downloaded dataset current all the time. `vth serve` starts a feed for every
followed dataset, starts it again when it ends, and starts the same feeds after a restart. New bars
are merged into the dataset, so a bar is never stored twice.

Every follow is **off** until you run this command or turn on Follow in the row menu of the Datasets
page. While a dataset is followed and the server runs, its source is asked for new bars every 15 s
to 5 min, or holds one push connection: it gets the symbols, the interval and the time window, as in
a download.

| Command | Meaning |
|---|---|
| `vth data follow ID` | Follow a dataset. It must be downloaded, from a source that can keep it current. |
| `vth data follow --list` | The followed datasets and the state of each feed. |
| `vth data unfollow ID` | Stop following it. Its data stays. |

The example needs the plugin of `binance` (section 1.2.1).

```console
$ vth data download --id btc_1h --source binance --market spot-usdt --symbols BTCUSDT --interval 1h
$ vth data follow btc_1h
$ vth serve
$ vth data follow --list --json
{"ok": true, "schema": "vt.data.follow.v1",
 "data": {"running": true,
          "items": [{"dataset": "btc_1h", "since": "2026-12-22T08:00:00Z", "state": "running",
                     "restarts": 0, "error": null, "next_try": null}],
          "dataset": null, "following": null}}
```

| `state` | Meaning |
|---|---|
| `running` | Its feed runs. |
| `starting` | The server starts its feed within a second. |
| `waiting` | The feed ended (`error`); it starts again at `next_try`: after 15 s, then twice as long each time, up to 5 min. |
| `missing` | The dataset is not downloaded. |
| `stopped` | No `vth serve` runs on this home (`running` is false), so no new bars arrive. |

Cancelling the feed's job or deleting the dataset also stops following it. To update a dataset only
at set times, do not follow it: schedule `vth data refresh ID` instead.

---

## 12. Errors in this group

| Situation | `error.code` | Exit |
|---|---|---|
| File missing, schema violation, empty panel, unknown dataset, dataset without a recipe, unknown exchange symbol, network failure after retries | `DATA_ERROR` | 1 |
| Existing output without `--append`/`--overwrite`, bad flag combination, `--limit` over 1,000, build without the `binance` feature | `CONFIG_ERROR` | 1 |
| Bad profile for `--profile` | `PROFILE_INVALID` | 1 |
| Cancelled | `CANCELLED` | 4 |

## 13. Tests

Recorded responses only; **no network in CI** (`tests/fixtures/binance/`; a `network`-marked test may
call the real service by hand). Required: pagination, closed-bar filter, bar-end stamping, filters to
instruments table, retry after a rate-limit response; `--append` equals a single full fetch; percent
never decreases and stays below 100 until the result; cancel completes within 2 s, leaves no temporary
file and leaves an existing dataset byte for byte unchanged (exit 4); `data list` shows files with and
without a sidecar and marks a mismatching one; `refresh` replaces atomically and fails on a dataset
without a recipe naming `data fetch`; names with a separator or `..` are rejected; a grep test proves
no order or account endpoint path appears anywhere under `vector_trading/`. Every command has a
Markdown golden test and a `--json` test validated against its schema.
