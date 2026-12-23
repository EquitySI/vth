import { ApiError, type IsoTime } from "./common";
import type { MarketId, MarketType } from "./universe";

// The data of Datasets (S-12) and of one dataset (S-13). A dataset is general, never per symbol: one per
// broker, market type and bar size (the owner's review of 2026-12-07, contract/universe.ts), holding the
// symbols of the market's list. The generated sample is the one dataset that is no broker's. The shapes of
// `data show`, `query`, `sql`, `bars` and `stats` are those of Spec 16 section 18.13 and Spec 27 sections 5, 12
// to 14. What is assumed beyond the specs is marked GAP.

/** What a dataset holds, as the screens say it: bars of a symbol each (ohlcv), one table over several venues (panel), or
 * the generated sample. */
export type DatasetKind = "ohlcv" | "panel" | "sample";

/** The kinds the server writes in a dataset's sidecar (Spec 27 section 10.4): how it was made and who may update it. A
 * screen names a dataset by its `DatasetKind` (`kindOf`, screens/datasets/format.ts), never by this. */
export type ServedKind = "venue" | "panel" | "import" | "sample" | "market";

/** One venue of a dataset: a source and one of its markets (`binance` and `spot-usdt`). */
export interface DatasetVenue {
  source: string;
  market: string;
}

/** A running data job of this dataset (PC): its percent and what it is working on now. */
export interface DatasetJob {
  id: string;
  /** 0 to 100. */
  percent: number;
  label: string;
}

/** `vt.data.list.v1` item: Dataset of Spec 30 section 6.10.7. */
export interface Dataset {
  /** "<market>_<bar size>" ("binance_spot_1d"), or "sample_panel". */
  id: string;
  /** The symbols whose bars the dataset holds. It can hold one the list no longer has. */
  symbols: string[];
  /** The bar size as the dataset has it ("1m", "1d", "60m"): a market dataset has 1m or 1d. */
  interval: string;
  start: IsoTime | null;
  end: IsoTime | null;
  valid: boolean;
  problems: string[];
  refreshable: boolean;
  /** Kept up to date by the live feed. */
  live: boolean;
  kind: ServedKind;
  /** The source and market of a dataset of one venue; null for a panel, a sample and an unknown venue (Spec 27 10.4). */
  source: string | null;
  market: string | null;
  /** The venues of the dataset: one for a venue, each of a panel, the source markets of a market; [] for a sample or
   * an unknown venue (Spec 16 section 18.12). */
  venues: DatasetVenue[];
  /** The broker's market and its symbol list; null for every kind but market. */
  market_id: MarketId | null;
  /** GAP: the broker, its name and the market type; null for the sample. */
  broker: string | null;
  broker_name: string | null;
  type: MarketType | null;
  /** GAP: the symbols of the market's list. What is listed and not held is missing. */
  listed: string[];
}

export type DatasetState = "downloaded" | "not_downloaded" | "downloading" | "failed";

/** A row of `data list`: one per market and bar size. The file facts are null while nothing is downloaded. */
export interface DatasetRow extends Dataset {
  file: string | null;
  size_bytes: number | null;
  modified: IsoTime | null;
  fingerprint: string | null;
  rows: number | null;
  /** PC: a running data job of this id. */
  job: DatasetJob | null;
  state: DatasetState;
  /** The memory estimate of the whole dataset (Spec 27 section 12.4); null when not downloaded. */
  memory_bytes: number | null;
  /** Held by the data cache of the process that answered. */
  cached: boolean;
  /** The message of the last download of this id, when it failed. */
  error: string | null;
}

export interface ColumnInfo {
  name: string;
  dtype: string;
}

export interface DatasetList {
  items: DatasetRow[];
}

export interface Instrument {
  name: string;
  /** The venue of the instrument (Spec 27 section 10.5); null for a sample or a file imported without one. */
  source?: string | null;
  market?: string | null;
  vendor_symbol: string | null;
  unit: string | null;
  scale?: number | null;
}

/** One leg of a download recipe: a source and market with the symbols it gave and the names they got. */
export interface RecipeLeg {
  source: string;
  market: string;
  symbols: string[];
  symbol_map?: Record<string, string>;
  scale?: number | null;
}

/** How a dataset was made (`recipe.origin` of the `vt.dataset.v2` sidecar, Spec 27 section 10.5). */
export interface DatasetOrigin {
  type: string;
  request?: { start?: string | null; end?: string | null; symbols?: string[] } | null;
  legs?: RecipeLeg[];
  skipped?: unknown[];
  live?: boolean;
  [key: string]: unknown;
}

/** The part of the sidecar the page shows: the recipe. Older sidecars keep `legs` and `symbol_map` at the top. */
export interface DatasetRecipe {
  origin?: DatasetOrigin | null;
  legs?: RecipeLeg[];
  symbol_map?: Record<string, string>;
  created?: string;
  updated?: string;
  [key: string]: unknown;
}

/** `vt.data.show.v1`: DatasetShow of Spec 30 section 6.10.7. A dataset not downloaded has none. */
export interface DatasetDetail extends Dataset {
  file: string;
  size_bytes: number;
  modified: IsoTime;
  /** "vt1:" and the SHA-256 of the Parquet file. */
  fingerprint: string;
  rows: number;
  columns: ColumnInfo[];
  instruments: Instrument[];
  memory_bytes: number;
  cached: boolean;
  /** The sidecar of the file; null for a file without one (an import, a copy). */
  recipe?: DatasetRecipe | null | undefined;
}

export type Cell = string | number | boolean | null;

/** The operators of Spec 27 section 5. */
export type FilterOp =
  | "eq"
  | "ne"
  | "gt"
  | "ge"
  | "lt"
  | "le"
  | "in"
  | "not_in"
  | "between"
  | "contains"
  | "starts_with"
  | "is_null"
  | "not_null";

/** One entry of `--filters`: `in` and `not_in` take a list, `between` two values, `is_null` and `not_null`
 * null. Values are coerced to the column's type. */
export interface DataFilter {
  column: string;
  op: FilterOp;
  value: string | string[] | null;
}

export interface DataSort {
  column: string;
  desc: boolean;
}

/** `data query ID --symbols --from --to --filters --sort C [--desc] --offset O --limit 50`, with the column
 * selection of Spec 27 section 5. All filters must hold. */
export interface DataQueryRequest {
  /** [] is every column. */
  columns: string[];
  /** [] is every symbol. */
  symbols: string[];
  /** Days, "2024-03-01"; null: from the first bar, to the last. */
  from: string | null;
  to: string | null;
  filters: DataFilter[];
  /** Null: the file's own order, by symbol and then time. */
  sort: DataSort | null;
  offset: number;
  limit: number;
}

/** `vt.data.query.v1`. */
export interface DataQuery {
  columns: string[];
  dtypes: string[];
  rows: Cell[][];
  /** The rows that hold every filter, before paging. The dataset's own count is `rows` of `data show`. */
  total: number;
}

/** `data sql ID TEXT --offset O --limit 100`: one SELECT over the table `data`. */
export interface SqlRequest {
  sql: string;
  offset: number;
  limit: number;
}

export interface SqlLimits {
  timeout_s: number;
  memory_mb: number;
  max_rows: number;
}

/** `vt.data.sql.v1` (Spec 27 section 13.4). The types are the engine's: VARCHAR, DOUBLE, BIGINT. */
export interface DataSql {
  dataset: string;
  sql: string;
  columns: { name: string; type: string }[];
  rows: Cell[][];
  offset: number;
  limit: number;
  /** The query has rows after these. */
  more: boolean;
  elapsed_ms: number;
  truncated_cells: number;
  limits: SqlLimits;
}

/** The seven reasons of Spec 27 section 13.4; `unsupported` is the system that is not Linux. */
export type SqlReason = "not_select" | "syntax" | "forbidden" | "timeout" | "memory" | "too_long" | "unsupported";

/** The error of `data sql`: one code, `SQL_ERROR`, with `details.reason`. */
export class SqlError extends ApiError {
  readonly reason: SqlReason;
  constructor(reason: SqlReason, message: string) {
    super({ code: "SQL_ERROR", message, problems: [], retryable: false, command: "data sql" });
    this.reason = reason;
  }
}

export interface ColumnStats {
  name: string;
  dtype: string;
  nulls: number;
  unique?: number;
  mean?: number | null;
  std?: number | null;
  min?: number | string | null;
  p25?: number | null;
  median?: number | null;
  p75?: number | null;
  max?: number | string | null;
}

export interface SymbolStats {
  symbol: string;
  rows: number;
  start: IsoTime;
  end: IsoTime;
  first_close: number | null;
  last_close: number | null;
  min_close: number | null;
  max_close: number | null;
  mean_volume: number | null;
  avg_value_traded: number | null;
  zero_volume_bars: number;
  volatility_per_bar: number | null;
  max_drawdown: number | null;
  gaps: number;
  largest_gap_seconds: number | null;
  total_return: number | null;
}

/** `vt.data.stats.v1`: it can take 30 s. */
export interface DataStats {
  dataset: string;
  rows: number;
  columns: ColumnStats[];
  per_symbol: SymbolStats[];
}

/** What the server tells an open screen: a data job moved, a dataset appeared or changed, a job failed. */
export type DatasetEvent =
  | { type: "progress"; id: string; job: DatasetJob }
  | { type: "finished"; dataset: DatasetRow }
  | { type: "failed"; id: string; message: string };

/** One candle of the Chart view: a bar, or a bucket of bars (Spec 16 section 17.4): the first open, the highest
 * high, the lowest low, the last close and the summed volume. Null where the bucket has no bar. */
export interface DataBar {
  /** The first and the last bar's time in the bucket. */
  t: IsoTime;
  t_last: IsoTime;
  bars: number;
  open: number | null;
  high: number | null;
  low: number | null;
  close: number | null;
  volume: number | null;
}

export interface BarsQuery {
  symbol: string;
  /** Days, "2024-03-01"; null: from the first bar, to the last. */
  from: string | null;
  to: string | null;
  /** The most candles to answer with. */
  max_points: number;
  /** The dataset's bar size and the symbol's price unit, for the labels of the chart. */
  interval?: string | null;
  unit?: string | null;
}

// GAP: Spec 16 section 18.13 names `data bars` (`vt.data.bars.v1`) and section 17.4 how it buckets, but gives no
// shape for the answer and no flag for the number of points. This is what the Chart view needs.
export interface DataBars {
  dataset: string;
  symbol: string;
  interval: string | null;
  /** The unit of a price, from the instrument; null when the dataset does not say. */
  unit: string | null;
  /** GAP: the unit of the volume (the traded asset, shares); the dataset's instruments do not carry it. */
  volume_unit: string | null;
  /** How many bars of the symbol the period holds. */
  rows: number;
  points: DataBar[];
}

export interface DatasetsApi {
  /** `data list --all`: one row per market and bar size, and the sample. */
  list(signal?: AbortSignal): Promise<DatasetList>;
  /** `data show`. Rejects for a dataset that is not downloaded. */
  show(id: string, signal?: AbortSignal): Promise<DatasetDetail>;
  /** `data query`. */
  query(id: string, request: DataQueryRequest, signal?: AbortSignal): Promise<DataQuery>;
  /** `data sql`. Rejects with a SqlError; the signal cancels a running query. */
  sql(id: string, request: SqlRequest, signal?: AbortSignal): Promise<DataSql>;
  /** The limits the settings give a query (Spec 27 section 12.7), said above the SQL box. */
  sqlLimits(signal?: AbortSignal): Promise<SqlLimits>;
  /** `data bars`: one symbol's bars of a period, thinned to `max_points`. */
  bars(id: string, query: BarsQuery, signal?: AbortSignal): Promise<DataBars>;
  /** `data stats`: 30 s at most. */
  stats(id: string, signal?: AbortSignal): Promise<DataStats>;
  /** Update: fetch the new bars of the list, and the missing symbols. PC only. */
  refresh(id: string, signal?: AbortSignal): Promise<DatasetJob>;
  /** Cancel a data job: a download that is cancelled writes nothing. */
  cancel(jobId: string, signal?: AbortSignal): Promise<void>;
  /** Delete data: the file goes, the dataset stays as not downloaded. */
  remove(id: string, signal?: AbortSignal): Promise<{ deleted: string }>;
  /** Live changes of the data jobs while a screen is open; returns the function that stops them. */
  subscribe(onEvent: (event: DatasetEvent) => void): () => void;
}

/** The reads of the dataset page (S-13), as the web app has them: the page's calls over `vth` commands. A running
 * data job is the app's own (its job list), not a call of this page. A failed call rejects with an `ApiError`. */
export interface DatasetExploreCalls {
  /** `data list --all`: the page reads its row first, and a row with no file is "Not downloaded yet". */
  list(signal?: AbortSignal): Promise<DatasetRow[]>;
  /** `data show`. */
  show(id: string, signal?: AbortSignal): Promise<DatasetDetail>;
  /** `data query`. */
  query(id: string, request: DataQueryRequest, signal?: AbortSignal): Promise<DataQuery>;
  /** `data sql`: a refusal rejects with a `SqlError`; the signal cancels the call that runs. */
  sql(id: string, request: SqlRequest, signal?: AbortSignal): Promise<DataSql>;
  /** The limits of the SQL box (`config show`), said above the text. */
  sqlLimits(signal?: AbortSignal): Promise<SqlLimits>;
  /** `data bars`: one symbol's bars of a period, thinned to `max_points`. */
  bars(id: string, query: BarsQuery, signal?: AbortSignal): Promise<DataBars>;
  /** `data stats`: it can take 30 s. */
  stats(id: string, signal?: AbortSignal): Promise<DataStats>;
}
