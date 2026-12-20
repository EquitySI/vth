import type { Alert, AlertsCounts } from "../../design/contract/alerts";
import type { ScreenState } from "../../design/contract/common";
import type { ExamplesView, JobCounts, LiveAccount, OverviewCounts, PaperSummary, RecentRun, ResearchPulse } from "../../design/contract/overview";
import { loadingState } from "../shared/state";
import type { HomeAgents, JobLine } from "./more";

// Home's state: one ScreenState per card, so a card that is slow or failed never empties the others (Spec 16
// section 18.3), and the rules that pick what the whole screen shows.

export interface OverviewCards {
  /** `alphas library`, `data list` and the runs' total: read to tell an empty home, never shown. */
  counts: ScreenState<OverviewCounts>;
  recent: ScreenState<RecentRun[]>;
  paper: ScreenState<PaperSummary>;
  live: ScreenState<LiveAccount[]>;
  jobs: ScreenState<JobCounts>;
  /** `alerts list --limit 0`: the counts of the Unread alerts figure; the shell reads the same every 15 s (18.1). */
  alerts: ScreenState<AlertsCounts>;
  /** `bots list`: who is replying now and who spoke last. */
  agents: ScreenState<HomeAgents>;
  /** The jobs of this window that run or wait, with their progress. */
  jobList: ScreenState<JobLine[]>;
  /** The week's research: the best Sharpe, the runs counted, the datasets that are old. */
  pulse: ScreenState<ResearchPulse>;
  /** The unread critical alerts, for Needs attention: never a card of its own. */
  critical: ScreenState<Alert[]>;
}

export type CardKey = keyof OverviewCards;

export const CARD_TITLE: Record<CardKey, string> = {
  counts: "Library",
  recent: "Latest runs",
  paper: "Paper",
  live: "Live accounts",
  jobs: "Jobs",
  alerts: "Alerts",
  agents: "Agents",
  jobList: "Jobs",
  pulse: "Research pulse",
  critical: "Critical alerts",
};

/** The sources of Home, in the order they load. */
export const CARDS: readonly CardKey[] = ["live", "paper", "jobs", "alerts", "recent", "counts"];
/** With the agents, the jobs, the week's research and the critical alerts, where the app gives Home their reads. */
export const ALL_CARDS: readonly CardKey[] = [...CARDS, "agents", "jobList", "pulse", "critical"];

/** The agents and the jobs are read again at the pace of the shell's list, the jobs at the design's 5 s. */
export const AGENTS_REFRESH_MS = 30_000;
export const JOBS_REFRESH_MS = 5_000;

/** The latest runs Home lists (`runs list --page-size 5`). */
export const RECENT_LIMIT = 5;

/** The paper session is read again this often while the screen is open, the runs and the accounts at the shell's pace. */
export const PAPER_REFRESH_MS = 15_000;
export const RECENT_REFRESH_MS = 30_000;
export const LIVE_REFRESH_MS = 30_000;
/** The alerts at the shell's pace (Spec 16 section 18.1); a timed re-read shows no mark. */
export const ALERTS_REFRESH_MS = 15_000;

export function loadingCards(slow = false): OverviewCards {
  return {
    counts: loadingState(slow),
    recent: loadingState(slow),
    paper: loadingState(slow),
    live: loadingState(slow),
    jobs: loadingState(slow),
    alerts: loadingState(slow),
    agents: loadingState(slow),
    jobList: loadingState(slow),
    pulse: loadingState(slow),
    critical: loadingState(slow),
  };
}

/** Nothing here yet: no alphas, no runs and no datasets. */
export function isEmptyDay(counts: OverviewCounts): boolean {
  return counts.alphas === 0 && counts.runs === 0 && counts.datasets === 0;
}

export type OverviewMode = "loading" | "error" | "empty" | "cards";

/** What the whole screen shows. The empty state needs both answers (Spec 16 section 18.3): the three counts are 0 and
 * `examples status` says `generated: false`. A read that failed claims nothing: the cards show instead. */
export function overviewMode(cards: OverviewCards, examples: ScreenState<ExamplesView>, sources: readonly CardKey[] = CARDS): OverviewMode {
  const states = sources.map((key) => cards[key]);
  if (states.every((state) => state.status === "error" && state.data === null)) {
    return "error";
  }
  if (states.every((state) => state.status === "loading")) {
    return "loading";
  }
  const counts = cards.counts.data;
  if (counts && isEmptyDay(counts)) {
    if (examples.status === "loading") {
      return "loading";
    }
    const view = examples.data;
    if (view === null || view.status === null || view.status.generated) {
      return "cards";
    }
    return view.phase === "offer" || view.phase === "confirm" || view.phase === "error" ? "empty" : "cards";
  }
  return "cards";
}

/** The error to show when every source failed: the first card's. */
export function firstError(cards: OverviewCards, sources: readonly CardKey[] = CARDS) {
  for (const key of sources) {
    const error = cards[key].error;
    if (error) {
      return error;
    }
  }
  return null;
}

/** A card is loading and has taken long: the whole screen says "Still working...". */
export function anySlow(cards: OverviewCards, sources: readonly CardKey[] = CARDS): boolean {
  return sources.some((key) => cards[key].status === "loading" && cards[key].slow);
}

export function liveCounts(live: readonly LiveAccount[]): { live: number; halted: number; needsAuth: number; ready: number } {
  const count = (status: LiveAccount["status"]) => live.filter((account) => account.status === status).length;
  return { live: count("live"), halted: count("halted"), needsAuth: count("needs_auth"), ready: count("ready") };
}
