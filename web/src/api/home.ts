/** The reads of Home (Spec 16 section 18.3), one `vth` command each: the accounts, paper, the jobs, the five latest runs,
 *  and the three counts that tell an empty home. Each is its own source, so one that fails never empties the others. */
import type { JobCounts, LiveAccount, OverviewApi, OverviewCounts, PaperSummary, RecentRun } from "../design/contract/overview";
import { libraryRows } from "./alphas";
import { ApiError } from "./cli";
import { listAccounts } from "./connectors";
import { datasetsList } from "./datasets";
import { examplesApi, viewed } from "./examples";
import { paperStatus, paperTable } from "./paper";
import { runsList } from "./runs";
import { liveAccounts } from "./shell";

type Row = Awaited<ReturnType<typeof runsList>>["runs"][number];

/** The latest runs Home lists: `runs list --page-size 5`. */
export const RECENT_RUNS = 5;

/** One call at a time for the same read: the latest runs and the count of runs ask `runs list` together. */
function once<T>(read: () => Promise<T>): () => Promise<T> {
  let pending: Promise<T> | null = null;
  return () => {
    pending ??= read().finally(() => {
      pending = null;
    });
    return pending;
  };
}

const number = (value: unknown): number | null => (typeof value === "number" && Number.isFinite(value) ? value : null);

/** A row of `runs list` as the card shows it: the seven keys of the metrics line as the command answers them. */
export function recentRunOf(row: Row): RecentRun {
  const metrics = (row.metrics ?? {}) as Record<string, unknown>;
  return {
    id: row.id,
    kind: row.kind.startsWith("optim") ? "optimization" : "backtest",
    alpha: row.alpha ?? "",
    state: row.state,
    created: row.created,
    total_return: number(metrics.total_return),
    sharpe_ratio: number(metrics.sharpe_ratio),
    max_drawdown: number(metrics.max_drawdown),
    fee_rate: number(metrics.fee_rate),
    turnover: number(metrics.turnover),
    win_rate: number(metrics.win_rate),
    round_trips: number(metrics.round_trips),
  };
}

/** `paper status`: a home with no paper state says so as an error, which is `none` here and not a failure. */
export async function readPaperSummary(): Promise<PaperSummary> {
  const none: PaperSummary = { state: "none", session_id: null, equity: null, drawdown: null, last_bar: null, alpha: null };
  let status: Awaited<ReturnType<typeof paperStatus>>;
  try {
    status = await paperStatus();
  } catch (error) {
    if (error instanceof ApiError && /no paper state/i.test(error.message)) {
      return none;
    }
    throw error;
  }
  if (!status.session) {
    return none;
  }
  const state = status.control_state === "paused" || status.control_state === "stopped" ? status.control_state : "running";
  return { state, session_id: status.session.id, equity: status.equity, drawdown: status.drawdown, last_bar: status.last_bar, alpha: status.session.alpha };
}

/** The points of the equity line of a paper session: the newest bars of `paper table equity`. */
export const PAPER_POINTS = 120;

/** The Paper card of Live: `paper status`, and the equity of its newest bars. A curve that does not read is left out: the
 * session's own figures still show. */
export async function readPaperCard(): Promise<PaperSummary> {
  const paper = await readPaperSummary();
  if (paper.state === "none") {
    return paper;
  }
  try {
    const { columns } = await paperTable("equity", PAPER_POINTS);
    return { ...paper, curve: (columns.equity ?? []).map(number) };
  } catch {
    return paper;
  }
}

/** The jobs of the shell, counted: `jobs` gives the list as it is now. */
export function countJobs(jobs: readonly { state: string }[]): JobCounts {
  return { running: jobs.filter((job) => job.state === "running").length, queued: jobs.filter((job) => job.state === "queued").length };
}

/** Home's reads. `jobs` reads the job list of this window as it is when asked. */
export function createHomeApi(jobs: () => readonly { state: string }[]): OverviewApi {
  const runs = once(() => runsList({ page_size: RECENT_RUNS }));
  return {
    counts: (): Promise<OverviewCounts> =>
      viewed(async () => {
        const [alphas, datasets, latest] = await Promise.all([libraryRows(), datasetsList(), runs()]);
        return { alphas: alphas.length, datasets: datasets.length, runs: latest.total };
      }, "alphas library"),
    recentRuns: (): Promise<RecentRun[]> => viewed(async () => (await runs()).runs.map(recentRunOf), "runs list"),
    paper: (): Promise<PaperSummary> => viewed(readPaperSummary, "paper status"),
    live: (): Promise<LiveAccount[]> => viewed(async () => liveAccounts(await listAccounts()).accounts, "connectors accounts"),
    jobs: async () => countJobs(jobs()),
    examples: examplesApi,
  };
}
