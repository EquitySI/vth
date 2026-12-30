import type { Run, RunsEvent, RunsFilters, RunsQuery, RunsSort, RunsView } from "../../design/contract/runs";
import { LIMIT_PHONE, LIMIT_WIDE } from "../compare/model";
import type { CompareBlock, RunsMark } from "./format";

// The state of the Runs list that is not the server's: the query (filters, sort, page), the runs picked
// for Compare, the delete question and the runs that just changed. Pure functions, so every transition
// has a test; the container only wires them to the API.

/** Compare takes up to 6 runs on the PC and the tablet, 3 on a phone (Spec 16 section 12.2, row 7): the
 * numbers are Compare's own, so the list and the chart cannot disagree. */
export const COMPARE_LIMIT = LIMIT_WIDE;
export const PHONE_COMPARE_LIMIT = LIMIT_PHONE;
export const MIN_COMPARE = 2;
export const PAGE_SIZE = 20;
/** The page sizes the footer of the list offers. */
export const PAGE_SIZES: readonly number[] = [10, 20, 50, 100];

export const NO_FILTERS: RunsFilters = { alpha: null, dataset: null, profile: null, kind: null, state: null, query: null };
export const DEFAULT_SORT: RunsSort = { key: "created", asc: false };

export interface RunsLocal {
  query: RunsQuery;
  /** The run ids picked for Compare, in the order they were picked. */
  selected: string[];
  /** The app's select mode: the cards are checkboxes and the Compare bar is up. */
  selecting: boolean;
  /** Picked runs that a refresh took out of the list, not yet acknowledged. */
  dropped: number;
  /** The pages of the app's list that are shown: a refresh loads them all again. */
  pages: number;
  confirmDelete: boolean;
  deleting: boolean;
  /** The run open beside the list (a tablet). */
  openId: string | null;
  loadingMore: boolean;
  /** The last "show more" did not load. */
  moreFailed: boolean;
  /** The filters of a narrow list are open. */
  filtersOpen: boolean;
  /** The one run the delete dialog asks about (its row menu); null: the picked runs. */
  deleteIds: string[] | null;
}

export function initialLocal(overrides: Partial<RunsQuery> = {}): RunsLocal {
  return {
    query: { page: 1, page_size: PAGE_SIZE, filters: NO_FILTERS, sort: DEFAULT_SORT, ...overrides },
    selected: [],
    selecting: false,
    dropped: 0,
    pages: 1,
    confirmDelete: false,
    deleting: false,
    openId: null,
    loadingMore: false,
    moreFailed: false,
    filtersOpen: false,
    deleteIds: null,
  };
}

export type RunsAction =
  | { type: "filter"; filters: Partial<RunsFilters> }
  | { type: "clearFilters" }
  | { type: "sortColumn"; key: string }
  | { type: "sortBy"; sort: RunsSort }
  | { type: "page"; page: number }
  | { type: "pageSize"; size: number }
  | { type: "askDeleteOf"; id: string }
  /** The view the address asks for: after Back, Forward or a link. */
  | { type: "restore"; place: Pick<RunsQuery, "filters" | "sort" | "page"> & Partial<Pick<RunsQuery, "page_size">> }
  | { type: "toggle"; id: string; /** How many runs Compare takes on this device; the PC's 6 when left out. */ limit?: number }
  | { type: "clearSelection" }
  | { type: "startSelect" }
  | { type: "endSelect" }
  | { type: "gone"; ids: readonly string[] }
  | { type: "dismissNote" }
  | { type: "askDelete" }
  | { type: "cancelDelete" }
  | { type: "deleting" }
  | { type: "deleted"; ids: string[] }
  | { type: "open"; id: string | null }
  | { type: "moreStarted" }
  | { type: "moreDone" }
  | { type: "moreFailed" }
  | { type: "toggleFilters" };

export function hasFilters(filters: RunsFilters): boolean {
  return Object.values(filters).some((value) => value !== null && value !== "");
}

/** The columns whose first sort runs upward: a name starts at A, a drawdown at the deepest. */
const ASCENDING_FIRST = new Set(["alpha", "dataset", "profile", "max_drawdown"]);

export function runsReducer(local: RunsLocal, action: RunsAction): RunsLocal {
  switch (action.type) {
    case "filter": {
      const merged = { ...local.query.filters, ...action.filters };
      const filters: RunsFilters = { ...merged, query: merged.query === "" ? null : merged.query };
      return { ...local, pages: 1, query: { ...local.query, page: 1, filters } };
    }
    case "clearFilters":
      return { ...local, pages: 1, query: { ...local.query, page: 1, filters: NO_FILTERS } };
    case "sortColumn": {
      const same = local.query.sort.key === action.key;
      const sort: RunsSort = same ? { key: action.key, asc: !local.query.sort.asc } : { key: action.key, asc: ASCENDING_FIRST.has(action.key) };
      return { ...local, pages: 1, query: { ...local.query, page: 1, sort } };
    }
    case "sortBy":
      return { ...local, pages: 1, query: { ...local.query, page: 1, sort: action.sort } };
    case "page":
      return { ...local, pages: 1, query: { ...local.query, page: Math.max(1, action.page) } };
    case "pageSize":
      return { ...local, pages: 1, query: { ...local.query, page: 1, page_size: action.size } };
    case "restore":
      return { ...local, pages: 1, query: { ...local.query, ...action.place } };
    case "toggle": {
      // Past the limit is refused, in words on the screen and here. A device that takes fewer runs than
      // were picked (a tablet turned into a phone width) holds the first ones; the others come back with it.
      const limit = action.limit ?? COMPARE_LIMIT;
      const held = local.selected.slice(0, limit);
      if (held.includes(action.id)) {
        return { ...local, selected: held.filter((id) => id !== action.id) };
      }
      return held.length >= limit ? local : { ...local, selected: [...held, action.id] };
    }
    case "clearSelection":
      return { ...local, selected: [] };
    case "startSelect":
      return local.selecting ? local : { ...local, selecting: true, selected: [], dropped: 0 };
    case "endSelect":
      return { ...local, selecting: false, selected: [], dropped: 0 };
    case "gone": {
      const hit = local.selected.filter((id) => action.ids.includes(id));
      return hit.length === 0
        ? local
        : { ...local, selected: local.selected.filter((id) => !hit.includes(id)), dropped: local.dropped + hit.length };
    }
    case "dismissNote":
      return { ...local, dropped: 0 };
    case "askDelete":
      return local.selected.length === 0 ? local : { ...local, confirmDelete: true, deleteIds: null };
    case "askDeleteOf":
      return { ...local, confirmDelete: true, deleteIds: [action.id] };
    case "cancelDelete":
      return { ...local, confirmDelete: false, deleting: false, deleteIds: null };
    case "deleting":
      return { ...local, deleting: true };
    case "deleted":
      return {
        ...local,
        confirmDelete: false,
        deleting: false,
        deleteIds: null,
        selected: local.selected.filter((id) => !action.ids.includes(id)),
        openId: action.ids.includes(local.openId ?? "") ? null : local.openId,
      };
    case "open":
      return { ...local, openId: action.id };
    case "moreStarted":
      return { ...local, loadingMore: true, moreFailed: false };
    case "moreDone":
      return { ...local, loadingMore: false, pages: local.pages + 1 };
    case "toggleFilters":
      return { ...local, filtersOpen: !local.filtersOpen };
    case "moreFailed":
      return { ...local, loadingMore: false, moreFailed: true };
  }
}

/** The list with the marks of the runs that changed while it was open. */
export interface RunsModel {
  view: RunsView;
  fresh: Record<string, RunsMark>;
}

export function modelOf(view: RunsView): RunsModel {
  return { view, fresh: {} };
}

export function pageCount(view: Pick<RunsView, "page">): number {
  return Math.max(1, Math.ceil(view.page.total / view.page.page_size));
}

/** A new run belongs on the page being shown only when it is the newest, on page 1, and fits the filters. */
function belongsAtTop(view: RunsView, run: Run): boolean {
  const { filters, sort, page } = view;
  if (page.page !== 1 || sort.key !== "created" || sort.asc) {
    return false;
  }
  const query = filters.query?.trim().toLowerCase() ?? "";
  return (
    (filters.alpha === null || filters.alpha === run.alpha) &&
    (filters.dataset === null || filters.dataset === run.dataset) &&
    (filters.profile === null || filters.profile === run.profile) &&
    (filters.kind === null || filters.kind === run.kind) &&
    (filters.state === null || filters.state === run.state) &&
    (query === "" || run.id.toLowerCase().includes(query) || run.alpha.toLowerCase().includes(query))
  );
}

/** Apply one message of the live feed: a new run, a running run's progress, a run that finished. */
export function applyRunsEvent(model: RunsModel, event: RunsEvent): RunsModel {
  const { view, fresh } = model;
  const items = view.page.items;
  switch (event.type) {
    case "created": {
      if (items.some((run) => run.id === event.run.id)) {
        return model;
      }
      const total = view.page.total + 1;
      if (!belongsAtTop(view, event.run)) {
        return { view: { ...view, page: { ...view.page, total } }, fresh };
      }
      const shown = [event.run, ...items].slice(0, Math.max(items.length, view.page.page_size));
      return { view: { ...view, page: { ...view.page, total, items: shown } }, fresh: { ...fresh, [event.run.id]: "new" } };
    }
    case "progress": {
      if (!items.some((run) => run.id === event.id)) {
        return model;
      }
      const next = items.map((run) => (run.id === event.id ? { ...run, progress: event.progress } : run));
      return { view: { ...view, page: { ...view.page, items: next } }, fresh };
    }
    case "finished": {
      if (!items.some((run) => run.id === event.run.id)) {
        return model;
      }
      const next = items.map((run) => (run.id === event.run.id ? event.run : run));
      const mark: RunsMark = fresh[event.run.id] === "new" ? "new" : "updated";
      return { view: { ...view, page: { ...view.page, items: next } }, fresh: { ...fresh, [event.run.id]: mark } };
    }
  }
}

/** The marks after the list was read again: a run that was not there and is newer than all that were is New, one that was
 * running and has ended is Updated. The PC pushes no run events, so two reads of the same page are compared; another
 * query or another page has nothing to compare with and keeps the marks it had. */
export function freshAfter(before: RunsView | null, after: RunsView, held: Readonly<Record<string, RunsMark>>): Record<string, RunsMark> {
  const fresh = { ...held };
  if (before === null || !sameQuery(before, after) || before.page.page !== after.page.page || before.page.page_size !== after.page.page_size) {
    return fresh;
  }
  const was = new Map(before.page.items.map((run) => [run.id, run]));
  const newest = before.page.items.reduce((last, run) => (run.created > last ? run.created : last), "");
  for (const run of after.page.items) {
    const known = was.get(run.id);
    if (known === undefined) {
      // On another page or in another order a row only moved into view.
      if (belongsAtTop(after, run) && run.created > newest) {
        fresh[run.id] = "new";
      }
    } else if (known.state === "running" && run.state !== "running" && fresh[run.id] !== "new") {
      fresh[run.id] = "updated";
    }
  }
  return fresh;
}

/** A page of the app's infinite list is added under the rows already shown. */
export function appendPage(model: RunsModel, page: RunsView["page"]): RunsModel {
  const known = new Set(model.view.page.items.map((run) => run.id));
  const added = page.items.filter((run) => !known.has(run.id));
  return { ...model, view: { ...model.view, page: { ...page, items: [...model.view.page.items, ...added] } } };
}

export function withoutRuns(model: RunsModel, ids: readonly string[]): RunsModel {
  const items = model.view.page.items.filter((run) => !ids.includes(run.id));
  const removed = model.view.page.items.length - items.length;
  return {
    view: { ...model.view, page: { ...model.view.page, total: Math.max(0, model.view.page.total - removed), items } },
    fresh: model.fresh,
  };
}

/** The sort choices of the app's list, which has no column headers to press, and of the PC's Sort menu. A run without the
 * figure is last in every one of them (`runs list --sort`). */
export const SORT_CHOICES: { value: string; label: string; sort: RunsSort }[] = [
  { value: "created:desc", label: "Newest first", sort: { key: "created", asc: false } },
  { value: "created:asc", label: "Oldest first", sort: { key: "created", asc: true } },
  { value: "total_return:desc", label: "Best total return", sort: { key: "total_return", asc: false } },
  { value: "total_return:asc", label: "Worst total return", sort: { key: "total_return", asc: true } },
  { value: "sharpe_ratio:desc", label: "Best Sharpe", sort: { key: "sharpe_ratio", asc: false } },
  { value: "max_drawdown:asc", label: "Deepest drawdown", sort: { key: "max_drawdown", asc: true } },
  { value: "alpha:asc", label: "Alpha A to Z", sort: { key: "alpha", asc: true } },
  { value: "alpha:desc", label: "Alpha Z to A", sort: { key: "alpha", asc: false } },
];

export function sortChoiceOf(sort: RunsSort): string {
  return `${sort.key}:${sort.asc ? "asc" : "desc"}`;
}

// ------------------------------------------------------------------------------------------------ pick for Compare

/** Why a run cannot be picked for Compare, or null when it can: a finished backtest with a result, which is
 * what Compare's Add run list offers. */
export function compareBlock(run: Pick<Run, "state" | "kind" | "book" | "metrics">): CompareBlock | null {
  if (run.state !== "succeeded") {
    return run.state;
  }
  if (run.kind !== "backtest") {
    return run.kind;
  }
  if (run.book !== null) {
    return "book";
  }
  // A finished backtest with no metrics has no result to draw.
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

// ------------------------------------------------------------------------------------------------ a refresh of the list

function sameQuery(a: Pick<RunsView, "filters" | "sort">, b: Pick<RunsView, "filters" | "sort">): boolean {
  return JSON.stringify([a.filters, a.sort]) === JSON.stringify([b.filters, b.sort]);
}

/** The picked runs a refresh of the same list took out of it. The server sends no message for a run that was
 * deleted elsewhere, so this reads the list: a run that was shown, is not in the answer, while the total
 * went down and the answer re-read as many rows as it could. A new run pushing a row out of the page grows
 * the total, so it never counts as gone. */
export function goneIds(selected: readonly string[], before: RunsView | null, after: RunsView): string[] {
  if (before === null || selected.length === 0 || !sameQuery(before, after) || after.page.total >= before.page.total) {
    return [];
  }
  const rereadAll = after.page.items.length >= Math.min(before.page.items.length, after.page.total);
  if (!rereadAll) {
    return [];
  }
  const now = new Set(after.page.items.map((run) => run.id));
  const was = new Set(before.page.items.map((run) => run.id));
  return selected.filter((id) => was.has(id) && !now.has(id));
}
