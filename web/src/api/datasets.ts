/** The `vth` commands of the datasets area: one function per command the UI uses. */
import type { Schemas } from "./client";
import { flag, opt, run } from "./cli";
import { type DoneHook, startJob } from "./jobs";
import type { AnomaliesRequest, DownloadBody, SpreadAnomalies } from "./datasets-types";

type Obj = Record<string, unknown>;
const json = (v: unknown) => JSON.stringify(v);

export * from "./datasets-types";

// -- data -------------------------------------------------------------------------------------

export const datasetsList = async () => (await run<{ items: Schemas["DatasetModel"][] }>(["data", "list"])).items;

export const makeSample = (id?: string) => run<Schemas["DatasetModel"]>(["data", "sample", ...(id ? [id] : [])]);

export const importDataset = (id: string, filename: string, base64: string) =>
  run<Schemas["DatasetModel"]>(["data", "import", "-", "--id", id, "--filename", filename, "--base64"], base64);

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
    ...(b.legs ? [] : opt("scale", b.scale)), ...named,
  ];
}

export const startDownload = (b: DownloadBody, label: string, onDone?: DoneHook) =>
  startJob("download", label, downloadArgv(b), { meta: { dataset_id: b.dataset_id }, onDone });

export const startRefresh = (id: string, onDone?: DoneHook) =>
  startJob("download", `refresh ${id}`, ["data", "refresh", id], { meta: { dataset_id: id }, onDone });

export const startLive = (id: string) => startJob("live", `live ${id}`, ["data", "live", id], { meta: { dataset_id: id } });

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
