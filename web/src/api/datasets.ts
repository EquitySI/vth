/** The `vth` commands of the datasets area: one function per command the UI uses. */
import type { Schemas } from "./client";
import { ApiError as DesignError } from "../design/contract/common";
import type { MarketSymbols, SymbolEntry } from "../design/contract/universe";
import {
  SqlError,
  type BarsQuery,
  type DataBar,
  type DataBars,
  type DataQuery,
  type DataQueryRequest,
  type DataSql,
  type DataStats,
  type DatasetDetail,
  type DatasetExploreCalls,
  type DatasetRow,
  type SqlReason,
  type SqlRequest,
} from "../design/contract/datasets";
import { ApiError, flag, opt, run, stream } from "./cli";
import { cancelJob, type DoneHook, startJob } from "./jobs";
import { asScreenError, configShow, viewed } from "./settings";
import type { AnomaliesRequest, DatasetsCalls, DownloadBody, SpreadAnomalies } from "./datasets-types";

type Obj = Record<string, unknown>;
const json = (v: unknown) => JSON.stringify(v);

export * from "./datasets-types";

// -- data -------------------------------------------------------------------------------------

export const datasetsList = async () => (await run<{ items: Schemas["DatasetModel"][] }>(["data", "list"])).items;

/** `vth data list --all` (`vt.data.list.v1`): every dataset file and every broker market at `1m` and `1d` that has no dataset
 * yet, in one list (Spec 27 section 14.1). It reads no network. */
export const datasetsListAll = async (): Promise<DatasetRow[]> => (await run<{ items: DatasetRow[] }>(["data", "list", "--all"])).items;

export const makeSample = (id?: string) => run<Schemas["DatasetModel"]>(["data", "sample", ...(id ? [id] : [])]);

/** `data import - --id ID --filename F --base64`, with `--source` and `--market` when the person states the venue; left empty,
 * the dataset is listed with "Unknown venue" (Spec 27 section 10.4). */
export const importDataset = (id: string, filename: string, base64: string, venue: { source?: string; market?: string } = {}) =>
  run<Schemas["DatasetModel"]>(
    ["data", "import", "-", "--id", id, "--filename", filename, "--base64", ...opt("source", venue.source?.trim()), ...opt("market", venue.market?.trim())],
    base64,
  );

/** `vt.data.export.v1` through the gateway: the data file as base64 (the sidecar stays in a terminal's `--to`). */
export interface ExportedDataset {
  id: string;
  format: string;
  files: { name: string; bytes: number }[];
  fingerprint: string;
  content: string;
}

/** `data export ID --stdout --base64`. */
export const exportDataset = (id: string) => run<ExportedDataset>(["data", "export", id, "--stdout", "--base64"]);

export const deleteDataset = (id: string) => run(["data", "delete", id]);

export const datasetMeta = async (id: string) => (await run<{ recipe: Obj | null }>(["data", "show", id])).recipe;

export const datasetStats = (id: string) => run<Obj>(["data", "stats", id]);

export const datasetBars = (id: string, symbol: string, maxPoints = 600) =>
  run<Record<string, (string | number)[]>>(["data", "bars", id, "--symbol", symbol, "--max-points", maxPoints]);

// -- spread and anomalies of two symbols (`vth data anomalies`, CDATA-04) ----------------------

export const datasetAnomaliesArgv = (id: string, r: AnomaliesRequest): string[] => [
  "data", "anomalies", id, "--a", r.a, "--b", r.b, ...opt("from", r.from), ...opt("to", r.to),
  ...opt("threshold-pct", r.thresholdPct), ...opt("z-threshold", r.zThreshold),
  ...opt("max-points", r.maxPoints), ...opt("max-anomalies", r.maxAnomalies),
];

export const datasetAnomalies = (id: string, r: AnomaliesRequest) => run<SpreadAnomalies>(datasetAnomaliesArgv(id, r));

export const datasetQuery = (id: string, b: Obj) =>
  run<Schemas["QueryResult"]>([
    "data", "query", id, ...opt("columns", (b.columns as string[] | undefined)?.join(",")),
    ...opt("symbols", (b.symbols as string[] | undefined)?.join(",")), ...opt("from", b.start), ...opt("to", b.end),
    ...(Array.isArray(b.filters) && b.filters.length ? ["--filters", json(b.filters)] : []),
    ...opt("sort", b.sort), ...flag("desc", b.descending), ...opt("offset", b.offset), ...opt("limit", b.limit),
  ]);

export const mergeDatasets = (b: { datasets: string[]; mode?: string; how?: string; prefer?: string; save_as?: string | null } & Obj) =>
  run<Schemas["MergeResult"]>([
    "data", "merge", ...b.datasets, ...opt("mode", b.mode), ...opt("how", b.how), ...opt("prefer", b.prefer),
    ...opt("save-as", b.save_as), ...opt("symbols", (b.symbols as string[] | undefined)?.join(",")),
    ...opt("from", b.start), ...opt("to", b.end),
  ]);

export const datasetQuotes = (id: string) => run<{ items: Schemas["QuoteModel"][] }>(["data", "quotes", id]);

export function downloadArgv(b: DownloadBody) {
  const what = b.legs
    ? ["--legs", json(b.legs)]
    : ["--source", b.source, "--market", b.market, "--symbols", (b.symbols ?? []).join(",")];
  const named = b.legs ? [] : Object.entries(b.symbol_map ?? {}).flatMap(([raw, name]) => ["--symbol-map", `${raw}=${name}`]);
  return [
    "data", "download", ...what, "--id", b.dataset_id,
    ...opt("interval", b.interval), ...opt("start", b.start), ...opt("end", b.end), ...opt("mode", b.mode),
    ...(b.legs ? [] : opt("scale", b.scale)), ...named, ...(b.on ?? []),
  ];
}

export const startDownload = (b: DownloadBody, label: string, onDone?: DoneHook) =>
  startJob("download", label, downloadArgv(b), { meta: { dataset_id: b.dataset_id }, onDone });

/** The download of a broker market's list into its dataset by id (Spec 27 section 15.4): no source, market or symbols. */
export const marketDownloadArgv = (id: string, start: string): string[] => ["data", "download", "--id", id, "--start", start];

export const startMarketDownload = (id: string, start: string, onDone?: DoneHook) =>
  startJob("download", `download ${id}`, marketDownloadArgv(id, start), { meta: { dataset_id: id }, onDone });

export const startRefresh = (id: string, onDone?: DoneHook) =>
  startJob("download", `refresh ${id}`, ["data", "refresh", id], { meta: { dataset_id: id }, onDone });

export const startLive = (id: string) => startJob("live", `live ${id}`, ["data", "live", id], { meta: { dataset_id: id } });

// -- the symbol lists of the broker markets (Spec 27 section 15.6) -------------------------------------------------

/** `data markets set MARKET SYMBOLS`: the list becomes these symbols (at most 500, comma-separated); the answer is the market as it
 * now is. A symbol the list holds is kept without a read; any other makes the PC read the broker's public market data. */
export const marketsSet = (market: string, symbols: readonly string[]) =>
  run<MarketSymbols>(["data", "markets", "set", market, symbols.join(",")]);

/** `data markets reset MARKET`: the default list, ranked again from the broker's public market data. */
export const marketsReset = (market: string) => run<MarketSymbols>(["data", "markets", "reset", market]);

/** `data markets find MARKET QUERY`: at most 50 symbols the broker lists whose symbol or name holds the query. */
export const marketsFind = async (market: string, query: string) =>
  (await run<{ items: SymbolEntry[] }>(["data", "markets", "find", market, query])).items;

export const sourcesList = async () => (await run<{ items: Schemas["SourceModel"][] }>(["sources", "list"])).items;

export const sourceGroups = async (source: string, market: string) =>
  (await run<{ items: Schemas["GroupModel"][] }>(["sources", "groups", source, "--market", market])).items;

export const sourceSymbols = async (source: string, market: string, group?: string, q?: string, limit = 200) =>
  (await run<{ items: Schemas["SymbolModel"][] }>(["sources", "symbols", source, "--market", market, ...opt("group", group), ...opt("query", q), "--limit", limit])).items;

// -- the bar store ----------------------------------------------------------------------------

export const ohlcvCatalog = () => run<Schemas["OhlcvCatalog"]>(["ohlcv", "catalog"]);

export const ohlcvSync = () => run<Schemas["OhlcvSyncResult"]>(["ohlcv", "sync"]);

export const ohlcvBars = (instrument: string, interval: string, maxPoints = 600) =>
  run<Record<string, (string | number)[]>>(["ohlcv", "bars", instrument, interval, "--max-points", maxPoints]);

export const ohlcvQuery = (b: Obj) =>
  run<Schemas["QueryResult"]>(["ohlcv", "query", ...selectionArgs(b), ...opt("columns", (b.columns as string[] | undefined)?.join(",")), ...opt("sort", b.sort), ...flag("desc", b.descending), ...opt("offset", b.offset), ...opt("limit", b.limit)]);

export const ohlcvPanel = (b: Obj & { save_as?: string | null; limit?: number }) =>
  run<Schemas["OhlcvPanelResult"]>(["ohlcv", "panel", ...selectionArgs(b), ...opt("save-as", b.save_as), ...opt("limit", b.limit)]);

/** A selection travels as one JSON argument: it has nested parts (filters, read_at). */
function selectionArgs(b: Obj): string[] {
  const { sort: _s, descending: _d, offset: _o, limit: _l, save_as: _a, columns: _c, ...selection } = b;
  void [_s, _d, _o, _l, _a, _c];
  return ["--selection", json(selection)];
}

// -- the datasets list (S-12) -----------------------------------------------------------------

/** The bytes of a base64 text. */
function bytesOf(base64: string): Uint8Array<ArrayBuffer> {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let at = 0; at < binary.length; at += 1) {
    bytes[at] = binary.charCodeAt(at);
  }
  return bytes;
}

/** Hands a file to the browser to save. */
function saveFile(name: string, base64: string): void {
  const url = URL.createObjectURL(new Blob([bytesOf(base64)], { type: "application/octet-stream" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

/** The text of a file as base64, in chunks the call stack takes. */
async function base64Of(file: File): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  for (let at = 0; at < bytes.length; at += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(at, at + 0x8000));
  }
  return btoa(binary);
}

export const datasetsApi: DatasetsCalls = {
  list: () => viewed(datasetsListAll, "data list"),
  download: async (id, start, onDone) => {
    startMarketDownload(id, start, onDone);
  },
  refresh: async (id, onDone) => {
    startRefresh(id, onDone);
  },
  cancel: (jobId) => cancelJob(jobId),
  remove: (id) => viewed(() => deleteDataset(id), "data delete"),
  save: (id) =>
    viewed(async () => {
      const exported = await exportDataset(id);
      saveFile(exported.files[0]?.name ?? `${id}.${exported.format}`, exported.content);
    }, "data export"),
  importFile: (file, id, venue) =>
    viewed(async () => importDataset(id, file.name, await base64Of(file), venue), "data import"),
  sample: () => viewed(() => makeSample(), "data sample"),
};

// -- the dataset page (S-13, Spec 16 section 18.13) --------------------------------------------

/** `data show`: the facts of one dataset with its columns, instruments and recipe (`vt.data.show.v1`). */
export const datasetShow = (id: string) => run<DatasetDetail>(["data", "show", id]);

/** The argv of `data query` for a page of the Table view. */
export function dataQueryArgv(id: string, request: DataQueryRequest): string[] {
  return [
    "data", "query", id,
    ...opt("columns", request.columns.join(",")), ...opt("symbols", request.symbols.join(",")),
    ...opt("from", request.from), ...opt("to", request.to),
    ...(request.filters.length > 0 ? ["--filters", json(request.filters)] : []),
    ...opt("sort", request.sort?.column), ...flag("desc", request.sort?.desc),
    "--offset", String(request.offset), "--limit", String(request.limit),
  ];
}

/** The argv of `data bars` for the Chart view. */
export const dataBarsArgv = (id: string, query: BarsQuery): string[] => [
  "data", "bars", id, "--symbol", query.symbol, ...opt("from", query.from), ...opt("to", query.to), "--max-points", String(query.max_points),
];

/** The argv of `data sql`: the text is one argument, never joined to anything. */
export const dataSqlArgv = (id: string, request: SqlRequest): string[] => [
  "data", "sql", id, request.sql, "--offset", String(request.offset), "--limit", String(request.limit),
];

/** What `data bars` answers: one entry per bucket of bars, in these series. */
export type RawBars = Record<"datetime" | "open" | "high" | "low" | "close" | "volume", (string | number | null)[]>;

/** The seconds of a bar size: "1m", "60m", "1h", "1d". */
export function barSeconds(interval: string | null): number | null {
  const found = /^(\d+)\s*([mhdw])$/.exec(interval ?? "");
  if (!found) {
    return null;
  }
  const unit = { m: 60, h: 3600, d: 86_400, w: 604_800 }[found[2] as "m" | "h" | "d" | "w"];
  return Number(found[1]) * unit;
}

const num = (value: string | number | null | undefined): number | null => (typeof value === "number" ? value : null);

/** The candles of `data bars`. The command thins n bars to buckets of `ceil(n / max(10, max_points))` bars and gives each
 * bucket's last time; the first time and the count are worked out from `rows` and the bar size, which is exact where the
 * market has no gaps (Spec 16 section 17.4). */
export function barsOf(raw: RawBars, rows: number, maxPoints: number, symbol: string, dataset: string, interval: string | null, unit: string | null): DataBars {
  const count = raw.datetime.length;
  const step = Math.max(1, Math.ceil(rows / Math.max(10, maxPoints)));
  const seconds = barSeconds(interval);
  const points: DataBar[] = raw.datetime.map((time, at) => {
    const last = String(time);
    const held = at < count - 1 ? step : Math.max(1, Math.min(step, rows - step * at));
    const first = seconds === null || held === 1 ? last : new Date(Date.parse(last) - (held - 1) * seconds * 1000).toISOString().replace(".000Z", "Z");
    return { t: first, t_last: last, bars: held, open: num(raw.open[at]), high: num(raw.high[at]), low: num(raw.low[at]), close: num(raw.close[at]), volume: num(raw.volume[at]) };
  });
  return { dataset, symbol, interval, unit, volume_unit: null, rows, points };
}

/** The error of a read of the dataset page: a dataset that is not there is not worth a retry. */
function readError(error: unknown, command: string): DesignError {
  const shown = asScreenError(error, command);
  return shown.view.code === "DATA_ERROR" ? new DesignError({ ...shown.view, retryable: false }) : shown;
}

const REASONS: readonly SqlReason[] = ["not_select", "syntax", "forbidden", "timeout", "memory", "too_long", "unsupported"];

/** `data sql` as a call that can be cancelled: the signal asks the server to kill the query that runs. A refusal is a
 * `SqlError` with the reason of Spec 27 section 13.4. */
async function runSql(id: string, request: SqlRequest, signal?: AbortSignal): Promise<DataSql> {
  const handle = await stream(dataSqlArgv(id, request), () => undefined);
  if (signal?.aborted) {
    handle.cancel();
  } else {
    signal?.addEventListener("abort", () => handle.cancel(), { once: true });
  }
  let envelope;
  try {
    envelope = await handle.done;
  } catch (error) {
    throw readError(error, "data sql");
  }
  if (!envelope.ok) {
    const failure = envelope.error;
    const reason = REASONS.find((item) => item === failure?.details?.reason);
    if (failure?.code === "SQL_ERROR" && reason) {
      throw new SqlError(reason, failure.message);
    }
    throw readError(new ApiError(failure?.code ?? "ERROR", failure?.message ?? "the query failed", failure?.details?.problems ?? []), "data sql");
  }
  return envelope.data as DataSql;
}

/** The reads of the dataset page. Each call rejects with an error the screen shows verbatim. */
export const datasetExploreApi: DatasetExploreCalls = {
  list: () => viewed(datasetsListAll, "data list"),
  show: (id) => run<DatasetDetail>(["data", "show", id]).catch((error: unknown) => Promise.reject(readError(error, "data show"))),
  query: (id, request) => viewed(() => run<DataQuery>(dataQueryArgv(id, request)), "data query"),
  sql: runSql,
  sqlLimits: () =>
    viewed(async () => {
      const config = await configShow();
      return { timeout_s: config.sql_timeout_s, memory_mb: config.sql_memory_mb, max_rows: 1000 };
    }, "config show"),
  bars: (id, query) =>
    viewed(async () => {
      // The period's bar count tells how the command bucketed them: one `data query` page of one row counts them.
      const [raw, count] = await Promise.all([
        run<RawBars>(dataBarsArgv(id, query)),
        run<DataQuery>(dataQueryArgv(id, { columns: [], symbols: [query.symbol], from: query.from, to: query.to, filters: [], sort: null, offset: 0, limit: 1 })),
      ]);
      return barsOf(raw, count.total, query.max_points, query.symbol, id, query.interval ?? null, query.unit ?? null);
    }, "data bars"),
  stats: (id) => viewed(() => run<DataStats>(["data", "stats", id]), "data stats"),
};
