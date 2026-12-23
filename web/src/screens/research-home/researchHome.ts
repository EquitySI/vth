import type { ScreenState } from "../../design/contract/common";
import type { RecentRun } from "../../design/contract/overview";
import type { BestAlpha, QueueRow, ResearchAlphas, ResearchData, ResearchRuns, ResearchStrategies, RunsDay } from "../../design/contract/researchHome";
import type { ProfileKind } from "../../design/contract/profiles";
import { DAY_MS, addDays, dayOf, dayStart } from "../../design/primitives/period";
import { emptyState, fullState, loadingState } from "../shared/state";

// The Research summary's state: one ScreenState per card, so a card that is slow or failed never empties the others, and the
// rules that pick what the whole page shows. Pure functions, so each is tested.

/** A profile the runs of the period used: `research summary` counts its runs inside the period and the strategies whose
 * versions name it. */
export interface ProfileUse {
  id: string;
  /** What it trades, as `profiles list` says; null when that list does not name the profile. */
  kind: ProfileKind | null;
  runs: number;
  strategies: number;
}

export interface ResearchCards {
  alphas: ScreenState<ResearchAlphas>;
  strategies: ScreenState<ResearchStrategies>;
  runs: ScreenState<ResearchRuns>;
  queue: ScreenState<QueueRow[]>;
  data: ScreenState<ResearchData>;
  profiles: ScreenState<ProfileUse[]>;
}

export type ResearchKey = keyof ResearchCards;

export const RESEARCH_KEYS: readonly ResearchKey[] = ["alphas", "strategies", "runs", "queue", "data", "profiles"];

export const RESEARCH_TITLE: Record<ResearchKey, string> = {
  alphas: "Best alphas",
  strategies: "Strategies",
  runs: "Latest runs",
  queue: "Running and queued",
  data: "Data coverage",
  profiles: "Profiles in use",
};

export function loadingResearch(slow = false): ResearchCards {
  return {
    alphas: loadingState(slow),
    strategies: loadingState(slow),
    runs: loadingState(slow),
    queue: loadingState(slow),
    data: loadingState(slow),
    profiles: loadingState(slow),
  };
}

export interface ResearchAnswers {
  alphas: ResearchAlphas;
  strategies: ResearchStrategies;
  runs: ResearchRuns;
  queue: QueueRow[];
  data: ResearchData;
  profiles: ProfileUse[];
}

/** Every card full, or empty where the answer holds nothing. */
export function researchCardsOf(answers: ResearchAnswers, at: string): ResearchCards {
  const state = <T>(data: T, empty: boolean): ScreenState<T> => (empty ? emptyState(data, at) : fullState(data, at));
  return {
    alphas: state(answers.alphas, answers.alphas.total === 0),
    strategies: state(answers.strategies, answers.strategies.total === 0),
    runs: state(answers.runs, answers.runs.total === 0),
    queue: state(answers.queue, answers.queue.length === 0),
    data: state(answers.data, answers.data.total === 0 && answers.data.rows.length === 0),
    profiles: state(answers.profiles, answers.profiles.length === 0),
  };
}

export type ResearchMode = "loading" | "error" | "empty" | "cards";

/** What the whole page shows: nothing yet is the empty page that offers the first alpha and the first download. */
export function researchMode(cards: ResearchCards): ResearchMode {
  const states = RESEARCH_KEYS.map((key) => cards[key]);
  // The queue is this window's own list and never fails: the page has failed when every source of the PC has.
  const read = RESEARCH_KEYS.filter((key) => key !== "queue").map((key) => cards[key]);
  if (read.every((state) => state.status === "error" && state.data === null)) {
    return "error";
  }
  if (states.every((state) => state.status === "loading")) {
    return "loading";
  }
  const nothing = cards.alphas.status === "empty" && cards.runs.status === "empty" && cards.data.status === "empty" && cards.strategies.status === "empty";
  return nothing ? "empty" : "cards";
}

export const firstResearchError = (cards: ResearchCards) => RESEARCH_KEYS.map((key) => cards[key].error).find((error) => error !== null) ?? null;

export const anyResearchSlow = (cards: ResearchCards) => RESEARCH_KEYS.some((key) => cards[key].status === "loading" && cards[key].slow);

/** The best alpha by Sharpe ratio, for the strip. */
export const topAlpha = (alphas: ResearchAlphas | null): BestAlpha | null => alphas?.best[0] ?? null;

/** The latest runs card shows this many. */
export const RUNS_SHOWN = 5;
/** The Runs per day chart draws at most this many days: the last ones of the period. */
export const MOST_DAYS = 180;

/** One entry per day from `from` to `to` (both UTC days, both included), at most the last `MOST_DAYS`; a day with no run
 * is 0. `counted` holds only the days that had a run, as `research summary` gives them. */
export function everyDay(counted: readonly RunsDay[], from: string, to: string): RunsDay[] {
  const end = dayStart(to);
  const start = dayStart(from);
  if (end === null || start === null || start > end) {
    return [];
  }
  const first = Math.max(start, end - (MOST_DAYS - 1) * DAY_MS);
  const known = new Map(counted.map((entry) => [entry.day, entry]));
  const days: RunsDay[] = [];
  for (let day = dayOf(first); day <= to; day = addDays(day, 1)) {
    days.push(known.get(day) ?? { day, runs: 0, failed: 0 });
  }
  return days;
}

/** The days the chart covers for a period: a quick range back from today, a custom one as written, all time from the
 * first day with a run. */
export function chartSpan(since: string | null, until: string | null, counted: readonly RunsDay[], today: string): { from: string; to: string } {
  const to = until ?? today;
  const from = since?.slice(0, 10) ?? counted[0]?.day ?? to;
  return { from, to };
}

// --- Live changes -----------------------------------------------------------------------------

export function withJob(queue: QueueRow[], job: QueueRow): QueueRow[] {
  return queue.some((entry) => entry.id === job.id) ? queue.map((entry) => (entry.id === job.id ? job : entry)) : [job, ...queue];
}

/** The newest runs with one more at the top, the same run never twice. */
export function withNewRun(runs: RecentRun[], run: RecentRun): RecentRun[] {
  return [run, ...runs.filter((entry) => entry.id !== run.id)].slice(0, RUNS_SHOWN);
}

/** The ids of the runs in `now` that were not in `before`: the rows marked New after a read caused by a finished job. */
export function newRunIds(before: readonly string[], now: readonly RecentRun[]): string[] {
  const known = new Set(before);
  return now.filter((run) => !known.has(run.id)).map((run) => run.id);
}

/** Whether a job started, waits, runs or ended since the last look: the queue card is marked Updated. Progress alone is not. */
export function jobsMoved(before: Readonly<Record<string, string>>, now: Readonly<Record<string, string>>): boolean {
  const ids = new Set([...Object.keys(before), ...Object.keys(now)]);
  return [...ids].some((id) => before[id] !== now[id]);
}
