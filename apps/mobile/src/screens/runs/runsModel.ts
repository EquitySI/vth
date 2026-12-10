import type { Run, RunsFilters, RunsQuery, RunsSort } from "../../design/contract/runs";
import { LIMIT_PHONE, LIMIT_WIDE } from "../compare/model";
import type { CompareBlock } from "./format";

// The state of the Runs list that is not the server's: the query (filters, sort, page), the runs picked for Compare,
// the run open beside the list and the sheet of filters. Pure functions, so every transition has a test. The PC's
// delete, its search by run id and its sort by a metric are not on the phone: `runs list` has no option for them
// (Spec 16 section 18.8, Spec 30 section 4.1).

/** Compare takes up to 6 runs on the tablet, 3 on a phone (Spec 16 section 12.2, row 7): the numbers are Compare's own,
 * so the list and the chart cannot disagree. */
export const COMPARE_LIMIT = LIMIT_WIDE;
export const PHONE_COMPARE_LIMIT = LIMIT_PHONE;
export const MIN_COMPARE = 2;
export const PAGE_SIZE = 20;
/** A run that is going shows its progress: the first page is read again this often while the screen is open. */
export const RUNNING_REFRESH_MS = 10_000;

export const NO_FILTERS: RunsFilters = { alpha: null, dataset: null, profile: null, kind: null, state: null, query: null };
export const DEFAULT_SORT: RunsSort = { key: "created", asc: false };

export interface RunsLocal {
  query: RunsQuery;
  /** The run ids picked for Compare, in the order they were picked. */
  selected: string[];
  /** The select mode: the rows are checkboxes and the Compare card is up. */
  selecting: boolean;
  /** The pages of the list that are shown: a refresh loads them all again. */
  pages: number;
  /** The run open beside the list (a tablet). */
  openId: string | null;
  loadingMore: boolean;
  /** The last "show more" did not load. */
  moreFailed: boolean;
  /** The sheet of filters and sort is open. */
  filtersOpen: boolean;
}

export function initialLocal(filters: Partial<RunsFilters> = {}): RunsLocal {
  return {
    query: { page: 1, page_size: PAGE_SIZE, filters: { ...NO_FILTERS, ...filters }, sort: DEFAULT_SORT },
    selected: [],
    selecting: false,
    pages: 1,
    openId: null,
    loadingMore: false,
    moreFailed: false,
    filtersOpen: false,
  };
}

export type RunsAction =
  | { type: "filter"; filters: Partial<RunsFilters> }
  | { type: "clearFilters" }
  | { type: "sortBy"; sort: RunsSort }
  | { type: "toggle"; id: string; limit?: number }
  | { type: "startSelect" }
  | { type: "endSelect" }
  | { type: "open"; id: string | null }
  | { type: "moreStarted" }
  | { type: "moreDone" }
  | { type: "moreFailed" }
  | { type: "toggleFilters" };

export function hasFilters(filters: RunsFilters): boolean {
  return Object.values(filters).some((value) => value !== null && value !== "");
}

export function runsReducer(local: RunsLocal, action: RunsAction): RunsLocal {
  switch (action.type) {
    case "filter":
      return { ...local, pages: 1, query: { ...local.query, page: 1, filters: { ...local.query.filters, ...action.filters } } };
    case "clearFilters":
      return { ...local, pages: 1, query: { ...local.query, page: 1, filters: NO_FILTERS } };
    case "sortBy":
      return { ...local, pages: 1, query: { ...local.query, page: 1, sort: action.sort } };
    case "toggle": {
      // Past the limit is refused, in words on the screen and here. A device that takes fewer runs than were picked
      // (a tablet turned into a phone width) holds the first ones.
      const limit = action.limit ?? COMPARE_LIMIT;
      const held = local.selected.slice(0, limit);
      if (held.includes(action.id)) {
        return { ...local, selected: held.filter((id) => id !== action.id) };
      }
      return held.length >= limit ? local : { ...local, selected: [...held, action.id] };
    }
    case "startSelect":
      return local.selecting ? local : { ...local, selecting: true, selected: [] };
    case "endSelect":
      return { ...local, selecting: false, selected: [] };
    case "open":
      return { ...local, openId: action.id };
    case "moreStarted":
      return { ...local, loadingMore: true, moreFailed: false };
    case "moreDone":
      return { ...local, loadingMore: false, pages: local.pages + 1 };
    case "moreFailed":
      return { ...local, loadingMore: false, moreFailed: true };
    case "toggleFilters":
      return { ...local, filtersOpen: !local.filtersOpen };
  }
}

/** The sort choices of the app's list: `runs list` sorts by the day of the run and nothing else the phone shows. */
export const SORT_CHOICES: { value: string; label: string; sort: RunsSort }[] = [
  { value: "created:desc", label: "Newest first", sort: { key: "created", asc: false } },
  { value: "created:asc", label: "Oldest first", sort: { key: "created", asc: true } },
];

export function sortChoiceOf(sort: RunsSort): string {
  return `${sort.key}:${sort.asc ? "asc" : "desc"}`;
}

// ------------------------------------------------------------------------------------------------ pick for Compare

/** Why a run cannot be picked for Compare, or null when it can: a finished backtest with a result, which is what
 * Compare's Add run list offers. */
export function compareBlock(run: Pick<Run, "state" | "kind" | "book" | "metrics">): CompareBlock | null {
  if (run.state !== "succeeded") {
    return run.state;
  }
  if (run.kind === "optimization") {
    return "optimization";
  }
  if (run.book !== null) {
    return "book";
  }
  return run.metrics === null ? "no-result" : null;
}

export function canCompare(run: Pick<Run, "state" | "kind" | "book" | "metrics">): boolean {
  return compareBlock(run) === null;
}

/** How many of the runs shown can be picked. */
export function pickableCount(runs: readonly Pick<Run, "state" | "kind" | "book" | "metrics">[]): number {
  return runs.filter(canCompare).length;
}

/** The runs picked, as far as this device takes them (see `toggle`). */
export function heldSelection(selected: readonly string[], limit: number): string[] {
  return selected.slice(0, limit);
}

/** A page of the list is added under the rows already shown. */
export function appendPage<T extends { items: Run[] }>(shown: T, page: T): T {
  const known = new Set(shown.items.map((run) => run.id));
  return { ...page, items: [...shown.items, ...page.items.filter((run) => !known.has(run.id))] };
}
