import type { RawTrial } from "../../api/research";
import { EMPTY, formatCount, formatPercent, formatRatio } from "../shared/format";
import { formatValue } from "./format";
import type { Trial, TrialMetrics } from "./types";

// The trials list of an optimization (/research/optimize/:id): which trials are shown (Top 5, Top 20, All), the search
// over their parameters, the sort by any figure and the page. Pure functions, so each is tested.

export type TrialShow = "top5" | "top20" | "all";

export const TRIAL_PAGE_SIZES = [20, 50] as const;

export interface TrialSort {
  key: string;
  asc: boolean;
}

export interface TrialsQuery {
  show: TrialShow;
  /** Text to find in a trial's parameters (`lookback=24`) or its id. */
  search: string;
  sort: TrialSort;
  page: number;
  pageSize: number;
}

export const initialTrialsQuery: TrialsQuery = { show: "all", search: "", sort: { key: "rank", asc: true }, page: 1, pageSize: 20 };

/** A run that is going shows its newest trial first: nothing is ranked yet. */
export const RUNNING_SORT: TrialSort = { key: "id", asc: false };

/** The order the table has before the person picks one: newest first while the run goes, by rank once it is done. */
export const sortFor = (running: boolean): TrialSort => (running ? RUNNING_SORT : initialTrialsQuery.sort);

/** The figures of a trial's two sides, in the order the columns draw them: the test side first. */
export const FIGURES = [
  { key: "total_return", label: "Return" },
  { key: "sharpe_ratio", label: "Sharpe ratio" },
  { key: "max_drawdown", label: "MDD" },
  { key: "win_rate", label: "Win rate" },
  { key: "trades", label: "Trades" },
] as const;

export type Side = "test" | "train";

export const SIDE_WORD: Record<Side, string> = { test: "Test", train: "Train" };

export const columnKey = (side: Side, figure: string) => `${side}_${figure}`;

const figures = (metrics: Record<string, number | null> | null | undefined): TrialMetrics | null => {
  if (!metrics) {
    return null;
  }
  return Object.fromEntries(Object.entries(metrics).map(([key, value]) => [key, typeof value === "number" && Number.isFinite(value) ? value : null]));
};

/** A step of `runs steps` as a trial: its id `<run>#<index>`, its two sides and whether it keeps a curve. */
export function trialOf(raw: RawTrial, run: string): Trial {
  const error = raw.error ?? null;
  return {
    id: raw.id || `${run}#${raw.index}`,
    run,
    index: raw.index,
    params: raw.params,
    train: figures(raw.train_metrics) ?? (raw.trades === null ? {} : { trades: raw.trades }),
    test: figures(raw.test_metrics),
    objective: { train: raw.train, test: raw.test },
    rank: raw.rank,
    status: error !== null ? "failed" : raw.eligible ? "done" : "few-trades",
    error,
    curve_run: raw.curve_run,
  };
}

export function figureOf(trial: Trial, side: Side, key: string): number | null {
  const metrics: TrialMetrics | null = side === "test" ? trial.test : trial.train;
  const value = metrics?.[key];
  return typeof value === "number" ? value : null;
}

/** A figure as the table writes it. */
export function figureText(value: number | null, key: string): string {
  if (value === null) {
    return EMPTY;
  }
  switch (key) {
    case "total_return":
      return formatPercent(value, { sign: true, decimals: 1 });
    case "max_drawdown":
    case "win_rate":
      return formatPercent(value, { decimals: key === "win_rate" ? 0 : 1 });
    case "trades":
      return formatCount(value);
    default:
      return formatRatio(value);
  }
}

/** `lookback=24`: one parameter as a chip. */
export function paramTexts(params: Record<string, unknown>): string[] {
  return Object.entries(params).map(([name, value]) => `${name}=${formatValue(value)}`);
}

/** Whether any trial has a test side: with no split there are no test columns. */
export function hasTest(trials: readonly Trial[]): boolean {
  return trials.some((trial) => trial.test !== null);
}

/** The best trial: the one ranked first. */
export function bestOf(trials: readonly Trial[]): Trial | null {
  return trials.find((trial) => trial.rank === 1) ?? null;
}

/** The trials that keep a curve, best first. */
export function curvedTrials(trials: readonly Trial[], most: number): Trial[] {
  return trials
    .filter((trial) => trial.curve_run !== null && trial.rank !== null)
    .sort((a, b) => (a.rank ?? 0) - (b.rank ?? 0))
    .slice(0, most);
}

function sortValue(trial: Trial, key: string): number | string | null {
  switch (key) {
    case "id":
      return trial.index;
    case "rank":
      return trial.rank;
    case "status":
      return trial.status;
    default: {
      const side: Side = key.startsWith("train_") ? "train" : "test";
      return figureOf(trial, side, key.replace(/^(test|train)_/, ""));
    }
  }
}

export function sortTrials(trials: readonly Trial[], sort: TrialSort): Trial[] {
  return trials.slice().sort((a, b) => {
    const x = sortValue(a, sort.key);
    const y = sortValue(b, sort.key);
    if (x === y) {
      return a.index - b.index;
    }
    // A trial with no value (not ranked, no test side) goes last whichever way the list is sorted.
    if (x === null) {
      return 1;
    }
    if (y === null) {
      return -1;
    }
    const order = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y));
    return sort.asc ? order : -order;
  });
}

/** The trials of `now` that were not in `before`: the ones to mark New. */
export function newTrials(before: readonly Trial[], now: readonly Trial[]): Set<string> {
  const known = new Set(before.map((trial) => trial.id));
  return new Set(now.filter((trial) => !known.has(trial.id)).map((trial) => trial.id));
}

export function showLimit(show: TrialShow): number {
  return show === "top5" ? 5 : show === "top20" ? 20 : Number.POSITIVE_INFINITY;
}

export interface TrialsView {
  /** The trials of the page. */
  rows: Trial[];
  /** The trials that match, before the page. */
  total: number;
}

/** What the table shows: Top N by rank, the search, the sort, then the page. */
export function viewOfTrials(trials: readonly Trial[], query: TrialsQuery): TrialsView {
  const limit = showLimit(query.show);
  const top = query.show === "all" ? trials : trials.filter((trial) => trial.rank !== null && trial.rank <= limit);
  const text = query.search.trim().toLowerCase();
  const found = text ? top.filter((trial) => [trial.id, ...paramTexts(trial.params)].some((part) => part.toLowerCase().includes(text))) : top;
  const sorted = sortTrials(found, query.sort);
  const first = (Math.max(1, query.page) - 1) * query.pageSize;
  return { rows: sorted.slice(first, first + query.pageSize), total: sorted.length };
}

/** Which header was pressed: the same one flips the order, another starts ascending (a rank, an id) or descending (a figure). */
export function sortedBy(sort: TrialSort, key: string): TrialSort {
  if (sort.key === key) {
    return { key, asc: !sort.asc };
  }
  return { key, asc: key === "rank" || key === "id" || key === "status" };
}

export function trialsReducer(query: TrialsQuery, action: Partial<TrialsQuery> | { sortBy: string }): TrialsQuery {
  if ("sortBy" in action) {
    return { ...query, sort: sortedBy(query.sort, action.sortBy), page: 1 };
  }
  const resets = "show" in action || "search" in action || "pageSize" in action || "sort" in action;
  return { ...query, ...action, ...(resets ? { page: 1 } : {}) };
}
