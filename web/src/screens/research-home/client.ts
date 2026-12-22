import { libraryRows } from "../../api/alphas";
import { datasetsList } from "../../api/datasets";
import { recentRunOf } from "../../api/home";
import type { Job } from "../../api/jobs";
import { type PeriodBounds, type ResearchSummary, periodBounds, researchSummary, runsInPeriod } from "../../api/research";
import { profilesList, rowOf } from "../../api/profiles";
import { equityOf } from "../../api/runs";
import { strategiesList } from "../../api/strategies";
import type { ProfileKind } from "../../design/contract/profiles";
import type {
  BestAlpha,
  DataCoverage,
  Period,
  QueueRow,
  ResearchAlphas,
  ResearchData,
  ResearchRuns,
  ResearchStrategies,
  StrategyLine,
  StrategyPlace,
} from "../../design/contract/researchHome";
import type { StrategyRow } from "../../design/contract/strategies";
import { dayOf } from "../../design/primitives/period";
import { guard } from "../runs/client";
import { RUNS_SHOWN, chartSpan, everyDay, type ProfileUse } from "./researchHome";

// The Research summary's sources over the PC's own commands. The period's counts and each alpha's latest run are
// `research summary --since --until`; the latest runs are `runs list --since --until`; strategies, datasets and the
// alphas' total are their lists; the queue is the jobs of this window. Nothing is made up: a figure the commands do
// not give is not drawn.

export interface ResearchHomeSources {
  alphas(period: Period, signal?: AbortSignal): Promise<ResearchAlphas>;
  strategies(signal?: AbortSignal): Promise<ResearchStrategies>;
  runs(period: Period, signal?: AbortSignal): Promise<ResearchRuns>;
  queue(signal?: AbortSignal): Promise<QueueRow[]>;
  data(signal?: AbortSignal): Promise<ResearchData>;
  /** `research summary --since --until`: the profiles the runs of the period used. */
  profiles(period: Period, signal?: AbortSignal): Promise<ProfileUse[]>;
}

/** What each profile trades, by id; no answer leaves the rows without the badge, never without the card. */
async function profileKinds(): Promise<Map<string, ProfileKind>> {
  try {
    return new Map((await profilesList()).map(rowOf).map((row) => [row.id, row.kind]));
  } catch {
    return new Map();
  }
}

/** The profiles of `research summary`, most runs first; a row that is not one is left out. */
export function profilesOf(summary: ResearchSummary, kinds: ReadonlyMap<string, ProfileKind> = new Map()): ProfileUse[] {
  const rows = (summary as ResearchSummary & { profiles?: unknown }).profiles;
  if (!Array.isArray(rows)) {
    return [];
  }
  return rows
    .flatMap((row: unknown) => {
      const entry = row as { id?: unknown; runs?: unknown; strategies?: unknown } | null;
      return typeof entry?.id === "string" ? [{ id: entry.id, kind: kinds.get(entry.id) ?? null, runs: number(entry.runs) ?? 0, strategies: number(entry.strategies) ?? 0 }] : [];
    })
    .sort((a, b) => b.runs - a.runs || b.strategies - a.strategies || a.id.localeCompare(b.id));
}

/** The points of an alpha's spark line: the equity of its run, thinned to this many. */
export const SPARK_POINTS = 60;
/** The best alphas the card lists. */
export const BEST_SHOWN = 5;
/** A dataset a venue can refresh whose newest bar is older than this is listed as stale. */
export const STALE_AFTER_DAYS = 3;

const number = (value: unknown): number | null => (typeof value === "number" && Number.isFinite(value) ? value : null);

/** The alphas that ran in the period, best Sharpe ratio of their latest backtest first; one without one is left out. */
export function bestOf(summary: ResearchSummary): Omit<BestAlpha, "equity">[] {
  return summary.alphas.items
    .flatMap((item) => {
      const metrics = item.latest?.metrics ?? null;
      const sharpe = number(metrics?.sharpe_ratio);
      if (item.latest === null || sharpe === null) {
        return [];
      }
      return [
        {
          name: item.alpha,
          run: item.latest.id,
          sharpe_ratio: sharpe,
          total_return: number(metrics?.total_return),
          max_drawdown: number(metrics?.max_drawdown),
          fee_rate: number(metrics?.fee_rate),
          turnover: number(metrics?.turnover),
          win_rate: number(metrics?.win_rate),
        },
      ];
    })
    .sort((a, b) => b.sharpe_ratio - a.sharpe_ratio || a.name.localeCompare(b.name))
    .slice(0, BEST_SHOWN);
}

/** The period's runs, counted as the strip and the Runs per day chart show them. */
export function runsOf(summary: ResearchSummary, latest: ResearchRuns["latest"], today: string): ResearchRuns {
  const state = (name: string) => summary.runs.by_state[name] ?? 0;
  const span = chartSpan(summary.since, summary.until, summary.days, today);
  return {
    total: summary.runs.total,
    week: { runs: summary.runs.in_window, succeeded: state("succeeded"), failed: state("failed"), running: state("running") },
    latest,
    alphas_ran: summary.alphas.ran,
    days: everyDay(summary.days, span.from, span.to),
  };
}

/** Where a strategy runs: a live account first, then a sandbox, then paper; nowhere is a draft. */
export function strategyLineOf(row: StrategyRow): StrategyLine {
  const live = row.accounts.filter((entry) => entry.environment === "LIVE");
  const sandbox = row.accounts.filter((entry) => entry.environment === "SANDBOX");
  const place: StrategyPlace = live.length > 0 ? "live" : sandbox.length > 0 ? "sandbox" : row.paper.length > 0 ? "paper" : "draft";
  return {
    name: row.name,
    version: row.newest.version,
    place,
    where: [...row.accounts.map((entry) => entry.account), ...row.paper.map((entry) => entry.session)],
    due: row.newest.due,
  };
}

export function strategiesOf(rows: readonly StrategyRow[]): ResearchStrategies {
  const lines = rows.map(strategyLineOf);
  return {
    total: lines.length,
    live: lines.filter((line) => line.place === "live").length,
    draft: lines.filter((line) => line.place === "draft").length,
    rows: lines.slice(0, 5),
  };
}

interface DatasetLike {
  id: string;
  interval: string | null;
  symbols: string[];
  start: string | null;
  end: string | null;
  valid: boolean;
  refreshable: boolean;
}

/** The datasets with their span as a share of the span of them all, newest bar first. A dataset a venue refreshes is
 * stale when its newest bar is older than `STALE_AFTER_DAYS`; one that does not read is listed as failed. */
export function dataOf(items: readonly DatasetLike[], now: number): ResearchData {
  const times = items.flatMap((item) => [item.start, item.end]).flatMap((time) => (time ? [Date.parse(time)] : []));
  const low = times.length > 0 ? Math.min(...times) : 0;
  const high = times.length > 0 ? Math.max(...times) : 0;
  const share = (time: string | null) => (time === null || high === low ? 0 : (Date.parse(time) - low) / (high - low));
  const rows = items.map((item): DataCoverage => {
    const old = item.refreshable && item.end !== null && now - Date.parse(item.end) > STALE_AFTER_DAYS * 86_400_000;
    return {
      id: item.id,
      interval: item.interval === "1m" ? "1m" : "1d",
      symbols: item.symbols.length,
      from: share(item.start),
      to: high === low ? 1 : share(item.end),
      start: item.start,
      last_bar: item.end,
      state: item.valid ? "downloaded" : "failed",
      stale: !item.valid || old,
    };
  });
  rows.sort((a, b) => Number(b.stale) - Number(a.stale) || (b.last_bar ?? "").localeCompare(a.last_bar ?? "") || a.id.localeCompare(b.id));
  return { total: items.filter((item) => item.valid).length, stale: rows.filter((row) => row.stale).length, rows: rows.slice(0, 5) };
}

const JOB_LINK: Record<string, string> = { backtest: "/research/runs", optimization: "/research/optimize", compare: "/research/runs", check: "/research/alphas" };

/** The jobs of this window that run or wait, newest first. */
export function queueOf(jobs: readonly Job[]): QueueRow[] {
  return jobs
    .filter((job) => job.state === "running" || job.state === "queued")
    .map((job) => {
      const runId = typeof job.meta.run_id === "string" ? job.meta.run_id : null;
      const base = JOB_LINK[job.kind] ?? null;
      return {
        id: job.id,
        kind: job.kind,
        label: job.label,
        state: job.state,
        progress: Math.round(job.progress),
        started: job.started,
        link: runId && base ? `${base}/${runId}` : base,
      };
    })
    .reverse();
}

/** One `research summary` for the period at a time: the alphas and the runs cards read the same answer. */
function shared(read: (bounds: PeriodBounds) => Promise<ResearchSummary>) {
  const pending = new Map<string, Promise<ResearchSummary>>();
  return (bounds: PeriodBounds) => {
    const key = `${bounds.since ?? ""}|${bounds.until ?? ""}`;
    let found = pending.get(key);
    if (!found) {
      found = read(bounds).finally(() => pending.delete(key));
      pending.set(key, found);
    }
    return found;
  };
}

/** The sources of the page; `jobs` reads the job list of this window as it is when asked, `now` the clock. */
export function createResearchHomeApi(jobs: () => readonly Job[], now: () => number = Date.now): ResearchHomeSources {
  const summaryOf = shared(researchSummary);
  return {
    alphas: (period, signal) =>
      guard(async () => {
        const bounds = periodBounds(period, now());
        const [summary, library] = await Promise.all([summaryOf(bounds), libraryRows()]);
        signal?.throwIfAborted();
        const picked = bestOf(summary);
        const curves = await Promise.all(
          picked.map((alpha) =>
            equityOf(alpha.run, SPARK_POINTS).then(
              (table) => (Array.isArray(table.equity) ? table.equity.flatMap((value) => (typeof value === "number" ? [value] : [])) : []),
              () => [],
            ),
          ),
        );
        return {
          total: library.length,
          with_backtest: library.filter((row) => row.succeeded > 0).length,
          best: picked.map((alpha, index) => ({ ...alpha, equity: curves[index] ?? [] })),
        };
      }, "research summary"),

    runs: (period, signal) =>
      guard(async () => {
        const bounds = periodBounds(period, now());
        const [summary, latest] = await Promise.all([summaryOf(bounds), runsInPeriod({ page_size: RUNS_SHOWN }, bounds)]);
        signal?.throwIfAborted();
        return runsOf(summary, latest.items.map(recentRunOf), dayOf(now()));
      }, "research summary"),

    strategies: (signal) =>
      guard(async () => {
        const listed = await strategiesList();
        signal?.throwIfAborted();
        return strategiesOf(listed.items);
      }, "strategies list"),

    queue: async () => queueOf(jobs()),

    profiles: (period, signal) =>
      guard(async () => {
        const [summary, kinds] = await Promise.all([summaryOf(periodBounds(period, now())), profileKinds()]);
        signal?.throwIfAborted();
        return profilesOf(summary, kinds);
      }, "research summary"),

    data: (signal) =>
      guard(async () => {
        const items = await datasetsList();
        signal?.throwIfAborted();
        return dataOf(items, now());
      }, "data list"),
  };
}
