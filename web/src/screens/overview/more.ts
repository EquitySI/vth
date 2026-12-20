import { alertsList } from "../../api/alerts";
import { botsList, type BotInfo } from "../../api/bots";
import { datasetsList } from "../../api/datasets";
import { viewed } from "../../api/examples";
import { cancelJob, type Job } from "../../api/jobs";
import { periodBounds, researchSummary, type ResearchSummary } from "../../api/research";
import type { Alert } from "../../design/contract/alerts";
import type { IsoTime } from "../../design/contract/common";
import type { ResearchPulse } from "../../design/contract/overview";
import type { QueueRow } from "../../design/contract/researchHome";
import { STALE_AFTER_DAYS, bestOf, queueOf } from "../research-home/client";

// Home's cards besides the figures, the accounts and the latest runs: the agents, the jobs that run or wait, the week's
// research and the critical alerts of Needs attention. Each is one read of the PC's own commands; the rules that cut
// the answers for Home are pure functions, so they are tested.

/** One agent as Home lists it: who is replying now first, then who spoke last. */
export interface HomeAgent {
  id: string;
  name: string;
  enabled: boolean;
  /** A turn of this agent runs on the PC now. */
  replying: boolean;
  /** When the agent last spoke in its chat; null for one that never has. */
  last_turn: IsoTime | null;
}

/** `bots list`, cut for Home: the counts and the first rows. */
export interface HomeAgents {
  total: number;
  replying: number;
  rows: HomeAgent[];
}

/** A job of this window that runs or waits, with its progress (0 to 100) and the page its result opens. */
export type JobLine = QueueRow;

export interface HomeMoreApi {
  /** `bots list`: who is replying now and who spoke last. */
  agents(signal?: AbortSignal): Promise<HomeAgents>;
  /** The jobs of this window that run or wait. */
  jobList(signal?: AbortSignal): Promise<JobLine[]>;
  /** Asks a job to stop. */
  cancelJob(id: string): Promise<void>;
  /** `research summary` of the last 7 days and `data list`. */
  pulse(signal?: AbortSignal): Promise<ResearchPulse>;
  /** `alerts list --unread`: the unread critical alerts, newest first. */
  critical(signal?: AbortSignal): Promise<Alert[]>;
}

/** The agents the card lists; the rest are under Agents. */
export const AGENTS_SHOWN = 5;
/** The unread alerts read to find the critical ones. */
export const CRITICAL_READ = 50;
const DAY_MS = 86_400_000;

/** The agents, replying first, then the newest to speak, then by name. */
export function agentsOf(items: readonly BotInfo[]): HomeAgents {
  const rows = items.map(
    (bot): HomeAgent => ({ id: bot.id, name: bot.name, enabled: bot.enabled, replying: bot.replying === true, last_turn: bot.last_spoke_at ?? null }),
  );
  rows.sort((a, b) => Number(b.replying) - Number(a.replying) || (b.last_turn ?? "").localeCompare(a.last_turn ?? "") || a.name.localeCompare(b.name));
  return { total: rows.length, replying: rows.filter((row) => row.replying).length, rows: rows.slice(0, AGENTS_SHOWN) };
}

interface DatasetLike {
  id: string;
  end: string | null;
  valid: boolean;
  refreshable: boolean;
}

/** The week in numbers: the best Sharpe of an alpha's latest backtest, the runs by state, and the datasets that are
 * old (a venue can refresh them and their newest bar is older than `STALE_AFTER_DAYS`) or do not read. */
export function pulseOf(summary: ResearchSummary, datasets: readonly DatasetLike[], now: number): ResearchPulse {
  const top = bestOf(summary)[0];
  const state = (name: string) => summary.runs.by_state[name] ?? 0;
  const stale = datasets.flatMap((item): ResearchPulse["stale"] => {
    if (!item.valid) {
      return [{ id: item.id, last_bar: item.end, reason: "failed" }];
    }
    const old = item.refreshable && item.end !== null && now - Date.parse(item.end) > STALE_AFTER_DAYS * DAY_MS;
    return old ? [{ id: item.id, last_bar: item.end, reason: "old" }] : [];
  });
  return {
    best: top ? { alpha: top.name, run: top.run, sharpe: top.sharpe_ratio } : null,
    week: { runs: summary.runs.in_window, succeeded: state("succeeded"), failed: state("failed"), running: state("running") },
    stale,
    datasets: datasets.filter((item) => item.valid).length,
  };
}

/** The unread critical alerts of a page of `alerts list`, newest first as the command lists them. */
export function criticalOf(items: readonly Alert[]): Alert[] {
  return items.filter((alert) => !alert.read && alert.severity === "critical");
}

/** The jobs that run or wait, in the order they started. */
export function jobLinesOf(jobs: readonly Job[]): JobLine[] {
  return queueOf(jobs);
}

/** Home's other reads. `jobs` reads the job list of this window as it is when asked, `now` the clock. */
export function createHomeMore(jobs: () => readonly Job[], now: () => number = Date.now): HomeMoreApi {
  return {
    agents: (signal) =>
      viewed(async () => {
        const listed = await botsList();
        signal?.throwIfAborted();
        return agentsOf(listed.items);
      }, "bots list"),
    jobList: async () => jobLinesOf(jobs()),
    cancelJob: async (id) => cancelJob(id),
    pulse: (signal) =>
      viewed(async () => {
        const [summary, sets] = await Promise.all([researchSummary(periodBounds({ kind: "quick", id: "7d" }, now())), datasetsList()]);
        signal?.throwIfAborted();
        return pulseOf(summary, sets, now());
      }, "research summary"),
    critical: (signal) =>
      viewed(async () => {
        const list = await alertsList({ unread: true, limit: CRITICAL_READ });
        signal?.throwIfAborted();
        return criticalOf(list.items);
      }, "alerts list"),
  };
}
