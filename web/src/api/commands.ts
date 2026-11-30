/** One function per `vth` command the UI uses. The shapes are the `data` of the command, which
 *  is what the REST routes used to return (types come from the generated schema for now). */
import type { Schemas } from "./client";
import { flag, opt, params, run } from "./cli";
import { type DoneHook, startJob } from "./jobs";

type Obj = Record<string, unknown>;
const json = (v: unknown) => JSON.stringify(v);
const nonEmpty = (o?: Obj) => !!o && Object.keys(o).length > 0;

export const versionInfo = () => run<{ version: string; engine: string; python: string }>(["version"]);

// -- update (`vth update check`, `vth update install`) ----------------------------------------

/** `pip_wheel` can install itself; `editable_git` is a developer checkout; `frozen_sidecar` ships with the app. */
export type InstallMode = "pip_wheel" | "editable_git" | "frozen_sidecar";

export interface UpdateCheck {
  current_version: string;
  latest_version: string | null;
  update_available: boolean;
  install_mode: InstallMode;
  release_url: string | null;
  published_at: string | null;
  notes: string;
}

export interface UpdateOutcome {
  updated: boolean;
  version: string;
  restart_required: boolean;
  install_mode: InstallMode;
  message: string;
}

/** Asks the server whether a newer release is published; `force` skips its 15-minute cache. */
export const updateCheck = (force = false) => run<UpdateCheck>(["update", "check", ...flag("force", force)]);

/** Starts `vth update install` as a job; its `result` is an `UpdateOutcome`. */
export const startUpdateInstall = (label: string, onDone?: DoneHook) =>
  startJob("update", label, ["update", "install"], { onDone });

// -- alphas, editor ---------------------------------------------------------------------------

export const alphasList = async () => (await run<{ items: Schemas["AlphaModel"][] }>(["alphas", "list"])).items;
export const alphaSource = (name: string) => run<Schemas["AlphaSource"]>(["alphas", "source", name]);
export const saveAlpha = (name: string, source: string, etag?: string) =>
  run<Schemas["SaveResult"]>(["alphas", "save", name, "-", ...opt("if-match", etag)], source);
export const deleteAlpha = (name: string) => run(["alphas", "delete", name]);
export const lintSource = (source: string) =>
  run<{ ok: boolean; diagnostics: Schemas["ValidateResponse"]["diagnostics"] }>(["alphas", "lint", "-"], source);
export const suggestName = () => run<{ name: string }>(["alphas", "suggest-name"]);
export const libraryRows = async () => (await run<{ items: Schemas["LibraryRow"][] }>(["alphas", "library"])).items;
export const poolOf = (alphas: string[]) => run<Schemas["PoolResult"]>(["alphas", "pool", ...alphas]);

// -- the weighted pool (`vth alphas pool A B --weights ...`, PORT-00) ------------------------

export type WeightMethod = "equal" | "inverse-vol" | "custom";

export interface PoolFigures {
  days: number;
  sharpe: number | null;
  annual_return: number | null;
  total_return: number;
  mdd: number;
  start: string | null;
  end: string | null;
  vol: number | null;
}

/** The `portfolio` of a weighted pool call: research output, not a tradable result. */
export interface PoolPortfolio {
  method: WeightMethod;
  weights: Record<string, number>;
  rule: string;
  in_sample: boolean;
  dates: string[];
  equity: (number | null)[];
  drawdown: (number | null)[];
  alphas_per_day: number[];
  stats: PoolFigures & { alphas: number; overlap_days: number };
  diversification: { ratio: number | null; weighted_vol: number | null; portfolio_vol: number | null; days: number; alphas: number; reason: string | null };
  table: (PoolFigures & { alpha: string; weight: number })[];
  turnover: { value: null; reason: string };
  notes: string[];
}

/** The argv of a weighted pool call; custom weights go as repeated `--weight alpha=value`. */
export function weightedPoolArgv(alphas: string[], method: WeightMethod, custom?: Record<string, number>): string[] {
  const extra = method === "custom" ? alphas.flatMap((a) => ["--weight", `${a}=${custom?.[a] ?? ""}`]) : ["--weights", method];
  return ["alphas", "pool", ...alphas, "--no-suggest", ...extra];
}

export const weightedPool = (alphas: string[], method: WeightMethod, custom?: Record<string, number>) =>
  run<Schemas["PoolResult"] & { portfolio: PoolPortfolio }>(weightedPoolArgv(alphas, method, custom));
export const newAlphaPreview = (b: { name?: string | null; template: string; data?: Obj | null }) =>
  run<Schemas["AlphaPreview"]>(["alphas", "new", ...(b.name ? [b.name] : []), "--template", b.template, "--show", ...opt("data", b.data ? json(b.data) : "")]);
export const createAlpha = (b: { name?: string | null; template: string; data?: Obj | null }) =>
  run<Schemas["AlphaSource"]>(["alphas", "new", ...(b.name ? [b.name] : []), "--template", b.template, ...opt("data", b.data ? json(b.data) : "")]);

export type EditorKind = "complete" | "hover" | "signature";
export const editorAsk = (kind: EditorKind, source: string, line: number, column: number, dataset?: string) =>
  run<Obj>(["editor", kind, "-", "--line", line, "--column", column, ...opt("dataset", dataset)], source);

// -- backtest, check, optimize ----------------------------------------------------------------

export interface RunBody {
  alpha?: string | null;
  source?: string | null;
  dataset?: string | null;
  profile?: string;
  params?: Obj;
  range?: { from?: string | null; to?: string | null; symbols?: string[] | null } | null;
  risk?: Obj;
  config?: Obj;
  save?: boolean;
}

function runArgv(command: string, b: RunBody): (string | number | false | null | undefined)[] {
  return [
    command,
    ...opt("alpha", b.alpha),
    ...(b.source ? ["--source", "-"] : []),
    ...opt("dataset", b.dataset),
    ...opt("profile", b.profile),
    ...params(b.params),
    ...opt("from", b.range?.from),
    ...opt("to", b.range?.to),
    ...opt("symbols", b.range?.symbols?.join(",")),
    ...(nonEmpty(b.config) ? ["--config", json(b.config)] : []),
    ...(nonEmpty(b.risk) ? ["--risk", json(b.risk)] : []),
    ...flag("no-save", b.save === false),
  ];
}

/** Off by default: an identical stored run is reused (`result.reused`); on, `--rerun` runs it again. */
export interface Rerun {
  rerun?: boolean;
}

/** The argv of a backtest job: `runArgv` plus `--rerun` when asked. */
export const backtestArgv = (b: RunBody & Rerun) => [...runArgv("backtest", b), ...flag("rerun", b.rerun)];

/** Starts a backtest job; `onDone` gets the job with `result.run_id` (and `result.reused`). */
export const startBacktest = (b: RunBody & Rerun, label: string, onDone?: DoneHook) =>
  startJob("backtest", label, backtestArgv(b), { stdin: b.source ?? undefined, onDone });

export const startCheck = (b: RunBody, label: string, onDone?: DoneHook) =>
  startJob("check", label, runArgv("check", { ...b, profile: undefined, config: undefined, risk: undefined }), {
    stdin: b.source ?? undefined, onDone,
  });

export interface OptimizeBody extends RunBody {
  grid?: Record<string, string>;
  constraint?: string | null;
  objective?: string;
  min_trades?: number;
  test_frac?: number;
  test_start?: string | null;
  no_split?: boolean;
  max_combos?: number;
  top_k_artifacts?: number;
  jobs?: number;
  /** Experiment YAML read in the browser; when set it is the whole request (`--experiment -`). */
  experiment?: string | null;
  walk_forward?: { mode: "rolling" | "expanding"; window_bars: number; step_bars: number; embargo_bars: number } | null;
}

function optimizeArgv(b: OptimizeBody) {
  if (b.experiment != null) return ["optimize", "--experiment", "-"];
  return [
    ...runArgv("optimize", { ...b, params: undefined }),
    ...Object.entries(b.grid ?? {}).flatMap(([k, v]) => ["--grid", `${k}=${v}`]),
    ...opt("constraint", b.constraint),
    ...opt("objective", b.objective),
    ...opt("min-trades", b.min_trades),
    ...opt("test-frac", b.test_frac),
    ...opt("test-start", b.test_start),
    ...flag("no-split", b.no_split),
    ...opt("max-combos", b.max_combos),
    ...opt("top-k-artifacts", b.top_k_artifacts),
    ...opt("walk-forward", b.walk_forward?.mode),
    ...opt("window-bars", b.walk_forward?.window_bars),
    ...opt("step-bars", b.walk_forward?.step_bars),
    ...opt("embargo-bars", b.walk_forward?.embargo_bars),
    ...opt("jobs", b.jobs),
  ];
}

/** The argv of an optimization job: `optimizeArgv` plus `--rerun` when asked (never on the preview). */
export const optimizeJobArgv = (b: OptimizeBody & Rerun) => [...optimizeArgv(b), ...flag("rerun", b.rerun)];

export const startOptimize = (b: OptimizeBody & Rerun, label: string, onDone?: DoneHook) =>
  startJob("optimization", label, optimizeJobArgv(b), { stdin: b.experiment ?? b.source ?? undefined, onDone });

export const optimizePreview = (b: OptimizeBody) =>
  run<Schemas["OptimizePreview"]>([...optimizeArgv(b), "--preview"], b.experiment ?? b.source ?? undefined);

export const startCompare = (b: RunBody & { benchmark?: string }, label: string, onDone?: DoneHook) =>
  startJob("compare", label, [...runArgv("compare", b), ...opt("benchmark", b.benchmark)], { stdin: b.source ?? undefined, onDone });

// -- paper trading ----------------------------------------------------------------------------

export interface PaperStatus {
  session: { id: string; alpha: string; profile: string; feed: string } | null;
  control_state: string;
  stop_file: boolean;
  last_bar: string | null;
  equity: number | null;
  cash: number | null;
  drawdown: number | null;
  positions: { symbol: string; qty: number; avg_price: number; market_value: number }[];
  counts: { bars: number; fills: number; decisions: number };
  events: { at: string; code: string; details: Obj }[];
}

export const paperStatus = () => run<PaperStatus>(["paper", "status"]);
export const paperControl = (action: "pause" | "resume" | "stop", flatten = false) =>
  run<PaperStatus>(["paper", action, ...flag("flatten", flatten)]);
export const paperTable = (name: "equity" | "fills" | "decisions" | "events", limit = 500) =>
  run<{ name: string; columns: Record<string, (string | number | null)[]> }>(["paper", "table", name, "--limit", limit]);
/** `vt.live.drift.v1` (`vth live drift`, read only). Every `null` metric is unknown, never zero. */
export interface DriftSlippage { measured: number; mean_bps: number | null; weighted_bps: number | null; worst_bps: number | null }
export interface LiveDrift {
  account: string;
  since: string | null;
  threshold_bps: number;
  audit_found: boolean;
  paper_found: boolean;
  alert: { state: "ok" | "alert" | "unknown"; threshold_bps: number; symbols: string[] };
  summary: { orders: number; sent: number; arrival_slippage_bps: DriftSlippage; latency: { median_ms: number | null; p95_ms: number | null; max_ms: number | null } };
  outcomes: { submits: number; dry_run: number; sent: number; not_sent: number; duplicate: number; statuses: Record<string, number>; errors: Record<string, number> };
  /** Without a fill journal (or from an older server) only the first six keys are present. A `null`
   *  metric is unknown with its reason in `reasons`, even while `state` is "read" or "stale". */
  fills: {
    state: "unknown" | "stale" | "read";
    reason: string | null;
    implementation_shortfall_bps: number | null;
    /** 0..1; a real 0 is a value. */
    fill_rate: number | null;
    /** bps. */
    fee_delta: number | null;
    tracking_error_bps: number | null;
    reasons?: { implementation_shortfall_bps: string | null; fill_rate: string | null; fee_delta: string | null; tracking_error_bps: string | null };
    read_through?: string | null;
    since?: string | null;
    cursor?: string | null;
    stored?: number;
    unreadable_lines?: number;
    unmatched?: number;
    orders_read?: number;
    orders_not_read?: number;
    profile?: string | null;
    /** A command for the person to run; the card only shows it. */
    next?: string | null;
  };
  /** `shortfall_bps` and `fill_rate` are null without a fill journal and absent from an older server. */
  symbols: (DriftSlippage & {
    symbol: string; orders: number; sent: number; latency_median_ms: number | null; alert: boolean | null;
    shortfall_bps?: number | null; fill_rate?: number | null;
  })[];
  orders: { at: string; client_order_id: string; symbol: string; side: string; arrival_slippage_bps: number | null; unknown_reason: string | null }[];
  notes: string[];
  at: string;
}

export const liveDrift = (account: string, thresholdBps: number) =>
  run<LiveDrift>(["live", "drift", account, "--threshold-bps", thresholdBps]);

export const startPaper = (
  b: { alpha: string; dataset: string; profile: string; maxOrderValue: number; follow: boolean; newSession: boolean; risk?: Obj },
  onDone?: DoneHook,
) =>
  startJob(
    "paper",
    `paper ${b.alpha}`,
    [
      "paper", "start", "--alpha", b.alpha, "--feed", `dataset:${b.dataset}${b.follow ? ":follow" : ""}`,
      "--profile", b.profile, "--max-order-value", b.maxOrderValue, ...flag("new-session", b.newSession),
      ...(nonEmpty(b.risk) ? ["--risk", json(b.risk)] : []),
    ],
    { meta: { dataset_id: b.dataset }, onDone },
  );

// -- runs -------------------------------------------------------------------------------------

export interface RunsFilter {
  alpha?: string;
  dataset?: string;
  state?: string;
  kind?: string;
  sort?: string;
  desc?: boolean;
  page?: number;
  page_size?: number;
}

export const runsList = async (f: RunsFilter) => {
  const out = await run<{ total: number; page: number; page_size: number; items: Schemas["RunModel"][] }>([
    "runs", "list", ...opt("alpha", f.alpha), ...opt("dataset", f.dataset), ...opt("state", f.state), ...opt("kind", f.kind),
    ...opt("sort", f.sort), ...flag("asc", f.desc === false), ...opt("page", f.page), ...opt("page-size", f.page_size),
  ]);
  return { total: out.total, page: out.page, page_size: out.page_size, runs: out.items };
};
export const getRun = async (id: string) => (await run<{ run: Schemas["RunModel"] }>(["runs", "show", id])).run;
export const runSeries = <T = Record<string, (string | number | null)[]>>(id: string, what: string, extra: (string | number)[] = []) =>
  run<T>(["runs", "series", id, "--what", what, ...extra]);
export const equityOf = (id: string, maxPoints = 2000) => runSeries(id, "equity", ["--max-points", maxPoints]);
export const tradesOf = (id: string, page: number, pageSize: number) =>
  runSeries<{ total: number; page: number; page_size: number; columns: string[]; rows: unknown[][] }>(id, "trades", ["--page", page, "--page-size", pageSize]);
export const compareRuns = (ids: string[], maxPoints = 1500) =>
  run<{ equity: Record<string, (string | number | null)[]>; metrics: Record<string, Obj> }>(["runs", "compare", ...ids, "--max-points", maxPoints]);
export const optimizationSteps = (id: string, sort: string, pageSize: number) =>
  run<Schemas["OptimizationResults"]>(["runs", "steps", id, "--sort", sort, "--page-size", pageSize]);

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

export type AnomalyKind = "spike" | "wick" | "zero_volume" | "flat" | "spread_z";

export interface SymbolHealth {
  bars: number;
  duplicate_bars: number;
  invalid_price_bars: number;
  zero_volume_bars: number;
  null_volume_bars: number;
  negative_volume_bars: number;
  flat_bars: number;
}

/** The `data` of `vth data anomalies`: a number is `null` with a `reason` when it cannot be computed. */
export interface SpreadAnomalies {
  dataset: string;
  a: string;
  b: string;
  interval: { a: string | null; b: string | null };
  thresholds: { pct: number; z: number };
  coverage: { a_bars: number; b_bars: number; both: number; only_a: number; only_b: number; first_shared: string | null; last_shared: string | null };
  spread: {
    bars: number; excluded: { invalid_price: number; non_finite: number };
    mean: number | null; std: number | null; min: number | null; p05: number | null; median: number | null;
    p95: number | null; max: number | null; mean_abs: number | null; reason: string | null; std_reason: string | null;
  };
  volume: { bars: number; a_total: number | null; b_total: number | null; share_a: number | null; ratio_a_to_b: number | null; reason: string | null };
  health: { a: SymbolHealth; b: SymbolHealth };
  zscore: { available: boolean; look_ahead: true; note: string; reason: string | null };
  anomalies: {
    total: number; by_kind: Record<AnomalyKind, number>; truncated: boolean;
    items: { datetime: string; symbol: string | null; kind: AnomalyKind; value: number | null; threshold: number | null; known_at_bar: boolean }[];
  };
  series: { total: number; step: number; datetime: string[]; close: (number | null)[]; low: (number | null)[]; high: (number | null)[] };
}

export interface AnomaliesRequest { a: string; b: string; from?: string; to?: string; thresholdPct?: number; zThreshold?: number; maxPoints?: number; maxAnomalies?: number }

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

/** One source and market of a download; `symbol_map` names vendor symbols in the dataset. */
export interface DownloadLeg {
  source: string;
  market: string;
  symbols: string[];
  symbol_map?: Record<string, string>;
  scale?: number | null;
}

/** A download of one source (`source`, `market`, `symbols`) or of several `legs`. */
export interface DownloadBody extends Partial<DownloadLeg> {
  dataset_id: string;
  legs?: DownloadLeg[];
  interval?: string;
  start?: string | null;
  end?: string | null;
  mode?: string;
  live?: boolean;
}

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

// -- profiles ---------------------------------------------------------------------------------

export const profilesList = async () => (await run<{ items: Schemas["ProfileRow"][] }>(["profiles", "list"])).items;
export const validateProfile = (yaml: string) =>
  run<{ valid: boolean; problems: string[]; profile: Obj | null }>(["profiles", "validate", "-"], yaml);

// -- chat harnesses, sessions, search ---------------------------------------------------------

export interface HarnessInfo {
  name: string;
  display_name: string;
  status: "ready" | "not_detected" | "disabled" | "planned";
  detected: boolean;
  path: string | null;
  version: string | null;
  enabled: boolean;
  default_model: string;
  extra_args: string[];
  login_hint?: string | null;
  last_turn?: { ok: boolean; at: string; code: string | null; message: string | null } | null;
}

export interface ModelInfo {
  id: string;
  name: string;
  description?: string;
  is_default: boolean;
  reasoning_levels?: string[];
  source?: string;
}

export interface ChatModelsResult {
  harness: string;
  items: ModelInfo[];
  source: string;
  note?: string | null;
}

export interface ChatReasoningResult {
  harness: string;
  model?: string | null;
  items: string[];
  source: string;
  note?: string | null;
}

export interface ChatSession {
  id: string;
  harness: string;
  model: string;
  reasoning?: string | null;
  conversation_id: string | null;
  title: string;
  created_at: string;
  updated_at: string;
  message_count: number;
  bot_id: string | null;
  schedule_id: string | null;
}

export interface ChatMessage {
  id: string;
  session_id: string;
  role: "user" | "assistant";
  content: string;
  created_at: string;
  usage?: Record<string, unknown> | null;
}

export interface ChatSearchResult {
  message_id: string;
  session_id: string;
  session_title: string;
  harness: string;
  model: string;
  role: string;
  content: string;
  created_at: string;
}

export const chatHarnessesList = async () =>
  (await run<{ items: HarnessInfo[] }>(["chat", "harnesses"])).items;

export const chatHarnessSet = (
  name: string,
  opts: {
    path?: string | null;
    model?: string | null;
    enabled?: boolean | null;
    extra_args?: string[] | null;
  },
) =>
  run<HarnessInfo>([
    "chat",
    "harnesses",
    "set",
    name,
    ...opt("path", opts.path),
    ...opt("model", opts.model),
    ...(opts.enabled === true ? ["--enable"] : opts.enabled === false ? ["--disable"] : []),
    ...(opts.extra_args ?? []).flatMap((a) => ["--arg", a]),
  ]);

export const chatModels = (harness: string, refresh = false) =>
  run<ChatModelsResult>(["chat", "models", harness, ...flag("refresh", refresh)]);

export const chatReasoning = (harness: string, model?: string, refresh = false) =>
  run<ChatReasoningResult>([
    "chat",
    "reasoning",
    harness,
    ...opt("model", model),
    ...flag("refresh", refresh),
  ]);

export const chatSessionsList = async (limit = 100, bot?: string) =>
  (await run<{ items: ChatSession[] }>(["chat", "sessions", "list", ...opt("limit", limit), ...opt("bot", bot)])).items;

export const chatSessionShow = (sessionId: string) =>
  run<{ session: ChatSession; messages: ChatMessage[] }>(["chat", "sessions", "show", sessionId]);

export const chatSessionNew = (b?: {
  harness?: string;
  model?: string;
  reasoning?: string;
  title?: string;
  bot?: string;
}) =>
  run<ChatSession>([
    "chat",
    "sessions",
    "new",
    ...opt("bot", b?.bot),
    ...opt("harness", b?.harness),
    ...opt("model", b?.model),
    ...opt("reasoning", b?.reasoning),
    ...opt("title", b?.title),
  ]);

export const chatSessionRename = (sessionId: string, title: string) =>
  run<ChatSession>(["chat", "sessions", "rename", sessionId, title]);

export const chatSessionDelete = (sessionId: string) =>
  run<{ id: string; deleted: boolean }>(["chat", "sessions", "delete", sessionId]);

export const chatSearch = async (query: string, limit = 50) =>
  (await run<{ query: string; items: ChatSearchResult[] }>(["chat", "search", query, ...opt("limit", limit)])).items;

export interface ChatSendBody {
  sessionId?: string | null;
  prompt: string;
  harness?: string;
  model?: string;
  reasoning?: string;
  isNew?: boolean;
  bot?: string;
}

/**
 * The Spec 30 send forms without an output flag: the gateway stream carries `delta` events anyway, and the
 * desktop app refuses `--ndjson` from the page. `--` comes before the positionals, so any text is sent as is.
 */
export function chatSendArgv(b: ChatSendBody): string[] {
  const isNew = Boolean(b.isNew || !b.sessionId);
  return [
    "chat",
    "send",
    ...(isNew ? ["--new"] : []),
    ...(isNew ? opt("bot", b.bot) : []),
    ...opt("harness", b.harness),
    ...opt("model", b.model),
    ...opt("reasoning", b.reasoning),
    "--",
    isNew ? "new" : (b.sessionId as string),
    b.prompt,
  ];
}

export const startChatSend = (b: ChatSendBody, onDone?: DoneHook) => {
  return startJob("chat", `Chat: ${b.prompt.slice(0, 30)}`, chatSendArgv(b), { onDone });
};

