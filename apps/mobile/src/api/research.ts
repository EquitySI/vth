/**
 * The reads of the Research tab (Spec 16 sections 18.4, 18.5, 18.8 to 18.10, 18.12 and 18.13; Spec 30 sections 6.10.3 to
 * 6.10.7): the alpha library and an alpha, the runs with a run and Compare, and the datasets with a dataset's preview.
 * Every call is one of the reads of the phone's allow-list (`alphas library|show|source|list`, `runs list|show|series|
 * steps|compare`, `data list|show|preview|stats`), built by `argv.ts` as it is. The answers take the shapes of the design's
 * contract; a failure rejects with an `ApiError`, which the screen shows verbatim. Nothing is computed here but the
 * shape: the figures are the ones the commands answer.
 */
import { ApiError } from "../design/contract/common";
import type { CompareCandidate, CompareRun, CompareView } from "../design/contract/compare";
import type { AlphaParam, AlphaRunRow, MetricMap } from "../design/contract/alphas";
import type {
  Run as RunRow,
  RunDetailView,
  RunEvent,
  RunKind,
  RunState,
  RunsPage as RunsPageView,
  RunsQuery,
  SeriesPoint,
  StepsPage as StepsView,
  TradeRow,
  TradesPage as TradesView,
  BookResult,
} from "../design/contract/runs";
import { argv } from "./argv";
import { errorViewOf } from "./home";
import { unwrap } from "./errors";
import type { Envelope, Transport } from "./transport";
import type {
  AlphaShow,
  AlphaSource,
  Columns,
  DataStats,
  Dataset,
  DatasetShow,
  LibraryRow,
  Preview,
  Run,
  RunCompare,
  RunsPage,
  StepsPage,
  TradesPage,
} from "./types";

// ------------------------------------------------------------------------------------------------ shapes

/** A row of the library as the screens draw it: the CLI's row with the names of the alpha's lookback. */
export interface AlphaRow extends LibraryRow {
  lookback: number | null;
}

export interface AlphaLibrary {
  items: AlphaRow[];
}

export interface AlphaDetail {
  name: string;
  description: string;
  lookback: number | null;
  params: AlphaParam[];
  /** The file's name only, never its path (Spec 30 section 6.10.6). */
  source: { source: string; path: string; etag: string };
  latest: { run_id: string; metrics: MetricMap } | null;
  equity: SeriesPoint[];
  /** The datasets the runs of this alpha used, in the order of the runs. */
  datasets: string[];
  runs: AlphaRunRow[];
  runs_total: number;
}

export type { Dataset, DatasetShow, Preview, DataStats };

export interface ResearchApi {
  library(signal?: AbortSignal): Promise<AlphaLibrary>;
  alpha(name: string, signal?: AbortSignal): Promise<AlphaDetail>;
  runs(query: RunsQuery, signal?: AbortSignal): Promise<RunsPageView>;
  runAlphas(signal?: AbortSignal): Promise<string[]>;
  run(id: string, signal?: AbortSignal): Promise<RunDetailView>;
  trades(id: string, page: number, signal?: AbortSignal): Promise<TradesView>;
  compare(ids: readonly string[], maxPoints: number, signal?: AbortSignal): Promise<CompareView>;
  candidates(signal?: AbortSignal): Promise<CompareCandidate[]>;
  datasets(signal?: AbortSignal): Promise<Dataset[]>;
  dataset(id: string, signal?: AbortSignal): Promise<DatasetShow>;
  preview(id: string, symbol: string | null, signal?: AbortSignal): Promise<Preview>;
  stats(id: string, signal?: AbortSignal): Promise<DataStats>;
}

/** The runs of an alpha its detail lists, and the points of a curve it draws (Spec 16 section 18.5). */
export const ALPHA_RUNS = 20;
export const ALPHA_POINTS = 300;
/** Compare's points per curve: 400 on the phone (Spec 30 section 6.10.5). */
export const COMPARE_POINTS = 400;
export const STATS_TIMEOUT_MS = 30_000;
export const PREVIEW_ROWS = 50;
export const CANDIDATES = 50;

// ------------------------------------------------------------------------------------------------ reading

async function read<T>(transport: Transport, args: string[], signal: AbortSignal | undefined, timeoutMs?: number): Promise<T> {
  try {
    const options = { ...(signal ? { signal } : {}), ...(timeoutMs ? { timeoutMs } : {}) };
    const envelope = await transport.run(args, Object.keys(options).length > 0 ? options : undefined);
    return unwrap<T>(envelope as Envelope<T>);
  } catch (error) {
    throw error instanceof ApiError ? error : new ApiError(errorViewOf(error, args));
  }
}

function numberOf(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function metricOf(metrics: Record<string, unknown> | null | undefined, key: string): number | null {
  return numberOf(metrics?.[key]);
}

/** The file's name: the last part of its path. */
export function fileNameOf(path: string): string {
  const parts = path.split(/[\\/]/);
  return parts[parts.length - 1] || path;
}

function lookbackOf(params: readonly AlphaParam[]): number | null {
  const param = params.find((item) => item.name === "lookback");
  return param && typeof param.default === "number" ? param.default : null;
}

export function alphaRowOf(row: LibraryRow): AlphaRow {
  return { ...row, params: row.params ?? [], datasets: row.datasets ?? [], profiles: row.profiles ?? [], lookback: lookbackOf(row.params ?? []) };
}

export function runOf(run: Run): RunRow {
  const raw = run as Run & { book?: { name?: unknown; legs?: unknown } | null; progress?: unknown };
  const book = raw.book && typeof raw.book.name === "string" && typeof raw.book.legs === "number" ? { name: raw.book.name, legs: raw.book.legs } : null;
  return {
    ...run,
    alpha: run.alpha ?? "",
    dataset: run.dataset ?? "",
    profile: run.profile ?? "",
    metrics: run.metrics ?? null,
    events: Array.isArray(run.events) ? (run.events as RunEvent[]) : null,
    progress: numberOf(raw.progress),
    book,
  };
}

function curveOf(columns: Columns, key: string): SeriesPoint[] {
  const times = columns.datetime ?? [];
  const values = columns[key] ?? [];
  const points: SeriesPoint[] = [];
  times.forEach((time, index) => {
    const value = values[index];
    if (typeof time === "string" && typeof value === "number") {
      points.push({ t: time, v: value });
    }
  });
  return points;
}

function tradesOf(page: TradesPage): TradesView {
  const at = (name: string) => page.columns.indexOf(name);
  const rows: TradeRow[] = page.rows.map((row) => {
    const cell = (name: string) => row[at(name)] ?? null;
    return {
      datetime: String(cell("datetime") ?? ""),
      symbol: String(cell("symbol") ?? ""),
      side: cell("side") === "SELL" ? "SELL" : "BUY",
      qty: numberOf(cell("qty")) ?? 0,
      price: numberOf(cell("price")) ?? 0,
      value: numberOf(cell("value")) ?? 0,
      fee: numberOf(cell("fee")) ?? 0,
      pnl: numberOf(cell("pnl")),
      reason: String(cell("reason") ?? ""),
      fill_id: String(cell("fill_id") ?? `${cell("datetime")}:${cell("symbol")}`),
    };
  });
  return { total: page.total, page: page.page, page_size: page.page_size, rows };
}

function stepsOf(page: StepsPage): StepsView {
  return {
    total: page.total,
    page: page.page,
    page_size: page.page_size,
    objective: page.objective,
    steps: page.steps.map((step) => ({ ...step, test_metrics: step.test === null ? null : step.test_metrics })),
  };
}

function valueOf(run: RunRow, key: string): number | null {
  return metricOf(run.metrics, key);
}

// ------------------------------------------------------------------------------------------------ the api

export function createResearchApi(transport: Transport): ResearchApi {
  const runList = (options: Parameters<typeof argv.runsList>[0], extra: string[], signal: AbortSignal | undefined) =>
    read<RunsPage>(transport, [...argv.runsList(options), ...extra], signal);
  const showRun = (id: string, signal: AbortSignal | undefined) => read<{ run: Run; book?: BookResult | null }>(transport, argv.runsShow(id), signal);

  return {
    async library(signal) {
      const data = await read<{ items: LibraryRow[] }>(transport, argv.alphasLibrary(), signal);
      return { items: data.items.map(alphaRowOf) };
    },

    async alpha(name, signal) {
      const [shown, source, listed] = await Promise.all([
        read<AlphaShow>(transport, argv.alphasShow(name), signal),
        read<AlphaSource>(transport, argv.alphasSource(name), signal),
        runList({ pageSize: ALPHA_RUNS, alpha: name }, [], signal),
      ]);
      const runs = listed.items.map(runOf);
      const latest = runs.find((run) => run.state === "succeeded" && run.kind === "backtest" && run.metrics !== null) ?? null;
      const equity = latest ? curveOf(await read<Columns>(transport, argv.runsSeriesEquity(latest.id, ALPHA_POINTS), signal), "equity") : [];
      return {
        name: shown.name,
        description: shown.description,
        lookback: lookbackOf(shown.params),
        params: shown.params,
        source: { source: source.source, path: fileNameOf(shown.file || shown.path), etag: shown.etag ?? shown.source_hash ?? "" },
        latest: latest ? { run_id: latest.id, metrics: Object.fromEntries(Object.entries(latest.metrics ?? {}).map(([key, value]) => [key, numberOf(value)])) } : null,
        equity,
        datasets: [...new Set(runs.map((run) => run.dataset).filter((dataset) => dataset !== ""))],
        runs: runs.map((run) => ({
          id: run.id,
          created: run.created,
          dataset: run.dataset,
          profile: run.profile,
          state: run.state,
          sharpe_ratio: valueOf(run, "sharpe_ratio"),
          total_return: valueOf(run, "total_return"),
        })),
        runs_total: listed.total,
      };
    },

    async runs(query, signal) {
      const { filters, sort } = query;
      const page = await runList(
        {
          page: query.page,
          pageSize: query.page_size,
          ...(filters.alpha ? { alpha: filters.alpha } : {}),
          ...(filters.state ? { state: filters.state } : {}),
          ...(filters.kind ? { kind: filters.kind } : {}),
        },
        // Only the order of `created` is asked for: the PC sorts by no metric.
        sort.asc ? ["--asc"] : [],
        signal,
      );
      return { total: page.total, page: page.page, page_size: page.page_size, items: page.items.map(runOf) };
    },

    async runAlphas(signal) {
      const data = await read<{ items: { name: string }[] }>(transport, argv.alphasList(), signal);
      return data.items.map((item) => item.name).filter(Boolean);
    },

    async run(id, signal) {
      const shown = await showRun(id, signal);
      const run = runOf(shown.run);
      const diagnostics = run.diagnostics;
      const bars = numberOf(diagnostics?.bars);
      let equity: SeriesPoint[] | null = null;
      let drawdown: SeriesPoint[] | null = null;
      let trades: TradesView | null = null;
      let steps: StepsView | null = null;
      if (run.state === "succeeded" && run.kind === "optimization") {
        steps = stepsOf(await read<StepsPage>(transport, argv.runsSteps(id), signal));
      } else if (run.state === "succeeded") {
        const [columns, page] = await Promise.all([
          read<Columns>(transport, argv.runsSeriesEquity(id), signal),
          read<TradesPage>(transport, argv.runsSeriesTrades(id), signal),
        ]);
        equity = curveOf(columns, "equity");
        drawdown = curveOf(columns, "drawdown");
        trades = tradesOf(page);
      }
      return {
        run,
        equity,
        drawdown,
        bars,
        steps,
        trades,
        book: shown.book ? { book: shown.book, leg_equity: {}, leg_errors: {} } : null,
        assumptions: [],
      };
    },

    async trades(id, page, signal) {
      return tradesOf(await read<TradesPage>(transport, argv.runsSeriesTrades(id, page), signal));
    },

    async compare(ids, maxPoints, signal) {
      const [first, second, ...rest] = ids;
      if (first === undefined || second === undefined) {
        return { runs: [], curves: [], missing: [] };
      }
      // The builder takes two runs; the others are positionals after the `--`, as the allow-list takes 2 to 12.
      const args = [...argv.runsCompare(first, second, maxPoints), ...rest];
      const [compared, ...shown] = await Promise.all([read<RunCompare>(transport, args, signal), ...ids.map((id) => showRun(id, signal))]);
      const runs: CompareRun[] = ids.map((id, index) => {
        const run = shown[index]?.run;
        return {
          id,
          alpha: run?.alpha ?? "",
          dataset: run?.dataset ?? "",
          profile: run?.profile ?? "",
          metrics: compared.metrics[id] ?? {},
        };
      });
      const times = compared.equity.datetime as string[];
      const curves = ids.map((id) => {
        const values = (compared.equity[id] ?? []) as (number | null)[];
        const start = values.find((value): value is number => typeof value === "number" && value !== 0);
        const points: SeriesPoint[] = [];
        times.forEach((time, index) => {
          const value = values[index];
          if (typeof value === "number" && start !== undefined) {
            // Each curve starts at 1 on its own first bar (Spec 16 section 18.10).
            points.push({ t: time, v: value / start });
          }
        });
        return { id, points };
      });
      return { runs, curves, missing: [] };
    },

    async candidates(signal) {
      const page = await runList({ pageSize: CANDIDATES, state: "succeeded", kind: "backtest" }, [], signal);
      return page.items.map(runOf).map((run) => ({ id: run.id, alpha: run.alpha, created: run.created, dataset: run.dataset, profile: run.profile, metrics: run.metrics }));
    },

    async datasets(signal) {
      const data = await read<{ items: Dataset[] }>(transport, argv.dataList(), signal);
      return data.items;
    },

    dataset(id, signal) {
      return read<DatasetShow>(transport, argv.dataShow(id), signal);
    },

    preview(id, symbol, signal) {
      return read<Preview>(transport, argv.dataPreview(id, PREVIEW_ROWS, symbol ?? undefined), signal);
    },

    stats(id, signal) {
      return read<DataStats>(transport, argv.dataStats(id), signal, STATS_TIMEOUT_MS);
    },
  };
}

export type { RunKind, RunState };
