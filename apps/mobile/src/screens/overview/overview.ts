import type { ScreenState } from "../../design/contract/common";
import type { AlertsCounts } from "../../design/contract/alerts";
import type { LiveAccount, PaperSummary, RecentRun } from "../../design/contract/overview";
import { emptyState, errorState, fullState, loadingState } from "../shared/state";

// Home's state: one ScreenState per source, so a source that is slow or failed never empties the others (Spec 16
// section 18.3). The phone reads three things from the PC (the accounts, paper and the five latest runs) and has the
// alerts' counts from the app's one poll; the jobs are the PC's, so there is no card for them.

export interface OverviewCards {
  live: ScreenState<LiveAccount[]>;
  paper: ScreenState<PaperSummary>;
  recent: ScreenState<RecentRun[]>;
  /** The counts of `alerts list --limit 0`, from the poll of the app (Spec 30 section 14.9). */
  alerts: ScreenState<AlertsCounts>;
}

export type CardKey = keyof OverviewCards;

export const CARD_TITLE: Record<CardKey, string> = {
  live: "Live accounts",
  paper: "Paper",
  recent: "Latest runs",
  alerts: "Alerts",
};

/** The sources of Home, in the order they load. */
export const CARDS: readonly CardKey[] = ["live", "paper", "recent", "alerts"];

/** Paper is read again this often while Home is open and the app is active, the latest runs this often (Spec 30
 * section 6.10.2). */
export const PAPER_REFRESH_MS = 15_000;
export const RECENT_REFRESH_MS = 30_000;

/** The latest runs Home lists (`runs list --page-size 5`). */
export const RECENT_LIMIT = 5;

export function loadingCards(slow = false): OverviewCards {
  return {
    live: loadingState(slow),
    paper: loadingState(slow),
    recent: loadingState(slow),
    alerts: loadingState(slow),
  };
}

export type OverviewMode = "loading" | "error" | "empty" | "cards";

/** The sources the PC answers: the alerts' counts are the app's own poll and never decide what the screen shows. */
const PC_SOURCES = ["live", "paper", "recent"] as const;

/** What the whole screen shows: the first placeholders while every source loads, one error when every source
 * failed, the empty text when the PC has no account, no paper session and no run, and the cards. */
export function overviewMode(cards: OverviewCards): OverviewMode {
  const states = PC_SOURCES.map((key) => cards[key]);
  if (states.every((state) => state.status === "error" && state.data === null)) {
    return "error";
  }
  if (states.every((state) => state.status === "loading")) {
    return "loading";
  }
  return states.every((state) => state.status === "empty") ? "empty" : "cards";
}

/** The error to show when every source failed: the first source's. */
export function firstError(cards: OverviewCards) {
  for (const key of PC_SOURCES) {
    const error = cards[key].error;
    if (error) {
      return error;
    }
  }
  return null;
}

/** A source is loading and has taken long: the whole screen says "Still working...". */
export function anySlow(cards: OverviewCards): boolean {
  return CARDS.some((key) => cards[key].status === "loading" && cards[key].slow);
}

export function liveCounts(live: readonly LiveAccount[]): { live: number; halted: number; needsAuth: number; ready: number } {
  const count = (status: LiveAccount["status"]) => live.filter((account) => account.status === status).length;
  return { live: count("live"), halted: count("halted"), needsAuth: count("needs_auth"), ready: count("ready") };
}

/** The alerts' counts of the app's one poll as a source of Home (Spec 30 section 14.9): nothing unread is an empty
 * answer, a failed poll keeps the last counts, and a PC without alerts is the error FORBIDDEN_COMMAND. */
export function alertsStateOf(
  counts: AlertsCounts | null,
  status: "loading" | "ready" | "error" | "forbidden",
  at: string,
): ScreenState<AlertsCounts> {
  if (status === "forbidden") {
    return errorState({ code: "FORBIDDEN_COMMAND", message: "Not available from the phone.", problems: [], retryable: false, command: "alerts list" });
  }
  if (status === "error") {
    return errorState({ code: "NETWORK", message: "The alerts could not be read.", problems: [], retryable: true, command: "alerts list" }, counts ? fullState(counts, at) : undefined);
  }
  if (!counts) {
    return loadingState();
  }
  return counts.unread === 0 ? emptyState(counts, at) : fullState(counts, at);
}
