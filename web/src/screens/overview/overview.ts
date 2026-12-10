import type { AlertsCounts } from "../../design/contract/alerts";
import type { ScreenState } from "../../design/contract/common";
import type { ExamplesView, JobCounts, LiveAccount, OverviewCounts, PaperSummary, RecentRun } from "../../design/contract/overview";
import { loadingState } from "../shared/state";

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
}

export type CardKey = keyof OverviewCards;

export const CARD_TITLE: Record<CardKey, string> = {
  counts: "Library",
  recent: "Latest runs",
  paper: "Paper",
  live: "Live accounts",
  jobs: "Jobs",
  alerts: "Alerts",
};

/** The sources of Home, in the order they load. */
export const CARDS: readonly CardKey[] = ["live", "paper", "jobs", "alerts", "recent", "counts"];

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
  };
}

/** Nothing here yet: no alphas, no runs and no datasets. */
export function isEmptyDay(counts: OverviewCounts): boolean {
  return counts.alphas === 0 && counts.runs === 0 && counts.datasets === 0;
}

export type OverviewMode = "loading" | "error" | "empty" | "cards";

/** What the whole screen shows. The empty state needs both answers (Spec 16 section 18.3): the three counts are 0 and
 * `examples status` says `generated: false`. A read that failed claims nothing: the cards show instead. */
export function overviewMode(cards: OverviewCards, examples: ScreenState<ExamplesView>): OverviewMode {
  const states = CARDS.map((key) => cards[key]);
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
export function firstError(cards: OverviewCards) {
  for (const key of CARDS) {
    const error = cards[key].error;
    if (error) {
      return error;
    }
  }
  return null;
}

/** A card is loading and has taken long: the whole screen says "Still working...". */
export function anySlow(cards: OverviewCards): boolean {
  return CARDS.some((key) => cards[key].status === "loading" && cards[key].slow);
}

export function liveCounts(live: readonly LiveAccount[]): { live: number; halted: number; needsAuth: number; ready: number } {
  const count = (status: LiveAccount["status"]) => live.filter((account) => account.status === status).length;
  return { live: count("live"), halted: count("halted"), needsAuth: count("needs_auth"), ready: count("ready") };
}
