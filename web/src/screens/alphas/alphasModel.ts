import type { AlphasEvent, LibraryRow, LibraryView } from "../../design/contract/alphas";
import { metric } from "./format";

// What the Alpha library keeps besides the data: the search and the sort, how many rows are drawn, the
// alphas ticked for the pool, the tab, the alpha that is open, and the auto-eval switch. Every change is
// an action of one pure reducer, so the gallery builds each state from the same code the screen runs.

export type SortKey = "name" | "sharpe_ratio" | "total_return" | "max_drawdown" | "runs" | "modified";
export interface AlphasSort {
  key: SortKey;
  asc: boolean;
}
export type AlphasTab = "library" | "pool";

/** Rows drawn at first on the PC, and added by each "Show more": the DOM stays small however long the library is. */
export const PAGE = 50;

/** The app's page is shorter: a card is taller than a row, and a phone shows one column of them. */
export const APP_PAGE = 20;

export function pageSizeOf(platform: "pc" | "app"): number {
  return platform === "pc" ? PAGE : APP_PAGE;
}

/** The most alphas one pool takes (GAP: the specs name no maximum; `alphas pool` takes any number). */
export const POOL_LIMIT = 40;

export const SORT_CHOICES: { value: string; label: string; sort: AlphasSort }[] = [
  { value: "name", label: "Name, A to Z", sort: { key: "name", asc: true } },
  { value: "sharpe_ratio", label: "Sharpe, best first", sort: { key: "sharpe_ratio", asc: false } },
  { value: "total_return", label: "Return, best first", sort: { key: "total_return", asc: false } },
  { value: "max_drawdown", label: "MDD, smallest first", sort: { key: "max_drawdown", asc: false } },
  { value: "runs", label: "Most runs", sort: { key: "runs", asc: false } },
  { value: "modified", label: "Changed lately", sort: { key: "modified", asc: false } },
];

export interface AutoEval {
  busy: boolean;
  error: string | null;
}

export interface AlphasModel {
  query: string;
  sort: AlphasSort;
  /** How many pages of matching rows are drawn. */
  pages: number;
  /** The alphas ticked for the pool, in the order they were ticked. */
  pool: string[];
  tab: AlphasTab;
  /** The alpha shown in the dialog (PC) or beside the list (tablet). */
  open: string | null;
  autoEval: AutoEval;
}

export type AlphasAction =
  | { type: "query"; value: string }
  | { type: "sortColumn"; key: string }
  | { type: "sortBy"; sort: AlphasSort }
  | { type: "more" }
  | { type: "togglePool"; name: string }
  | { type: "addToPool"; name: string }
  | { type: "removeFromPool"; name: string }
  | { type: "clearPool" }
  | { type: "tab"; tab: AlphasTab }
  | { type: "open"; name: string }
  | { type: "close" }
  | { type: "autoEvalStarted" }
  | { type: "autoEvalDone" }
  | { type: "autoEvalFailed"; message: string }
  /** The address changed under the screen (Back, a link): show what it says. */
  | { type: "restore"; place: Pick<AlphasModel, "query" | "sort" | "tab" | "open" | "pool"> };

export const DEFAULT_SORT: AlphasSort = { key: "name", asc: true };

export function initialAlphasModel(start: Partial<Pick<AlphasModel, "pool" | "tab" | "open" | "query" | "sort">> = {}): AlphasModel {
  return {
    query: start.query ?? "",
    sort: start.sort ?? DEFAULT_SORT,
    pages: 1,
    pool: start.pool ?? [],
    tab: start.tab ?? "library",
    open: start.open ?? null,
    autoEval: { busy: false, error: null },
  };
}

export const SORT_KEYS: ReadonlySet<string> = new Set<string>(["name", "sharpe_ratio", "total_return", "max_drawdown", "runs", "modified"]);

export function alphasReducer(model: AlphasModel, action: AlphasAction): AlphasModel {
  switch (action.type) {
    case "query":
      return { ...model, query: action.value, pages: 1 };
    case "sortColumn": {
      if (!SORT_KEYS.has(action.key)) {
        return model;
      }
      const key = action.key as SortKey;
      // A second press on the same column turns the order round; a first press starts with the useful end.
      const asc = model.sort.key === key ? !model.sort.asc : key === "name";
      return { ...model, sort: { key, asc }, pages: 1 };
    }
    case "sortBy":
      return { ...model, sort: action.sort, pages: 1 };
    case "more":
      return { ...model, pages: model.pages + 1 };
    case "togglePool":
      return model.pool.includes(action.name)
        ? { ...model, pool: model.pool.filter((name) => name !== action.name) }
        : { ...model, pool: [...model.pool, action.name] };
    case "addToPool":
      return model.pool.includes(action.name) ? model : { ...model, pool: [...model.pool, action.name] };
    case "removeFromPool":
      return { ...model, pool: model.pool.filter((name) => name !== action.name) };
    case "clearPool":
      return { ...model, pool: [] };
    case "tab":
      return { ...model, tab: action.tab };
    case "open":
      return { ...model, open: action.name };
    case "close":
      return { ...model, open: null };
    case "autoEvalStarted":
      return { ...model, autoEval: { busy: true, error: null } };
    case "autoEvalDone":
      return { ...model, autoEval: { busy: false, error: null } };
    case "autoEvalFailed":
      return { ...model, autoEval: { busy: false, error: action.message } };
    case "restore": {
      const { place } = action;
      const sameRows = place.query === model.query && place.sort.key === model.sort.key && place.sort.asc === model.sort.asc;
      return { ...model, ...place, pages: sameRows ? model.pages : 1 };
    }
  }
}

// ------------------------------------------------------------------------------------------ rows

/** Name, description and tags, all lower case: the words the search looks in. */
export function matchesQuery(row: LibraryRow, query: string): boolean {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) {
    return true;
  }
  const haystack = `${row.name} ${row.description} ${row.tags.join(" ")}`.toLowerCase();
  return words.every((word) => haystack.includes(word));
}

function valueOf(row: LibraryRow, key: SortKey): number | string | null {
  switch (key) {
    case "name":
      return row.name;
    case "runs":
      return row.runs;
    case "modified":
      return row.modified === null ? null : Date.parse(row.modified);
    default:
      return metric(row.metrics, key);
  }
}

/** Nulls last in either direction: an alpha with no backtest is never "the best" nor "the worst". */
export function comparator(sort: AlphasSort): (a: LibraryRow, b: LibraryRow) => number {
  return (a, b) => {
    const left = valueOf(a, sort.key);
    const right = valueOf(b, sort.key);
    if (left === null || right === null) {
      return left === right ? a.name.localeCompare(b.name) : left === null ? 1 : -1;
    }
    const order = typeof left === "string" && typeof right === "string" ? left.localeCompare(right) : Number(left) - Number(right);
    return (sort.asc ? order : -order) || a.name.localeCompare(b.name);
  };
}

export interface Rows {
  /** The rows drawn: the matching ones, sorted, cut at the limit. */
  rows: LibraryRow[];
  matching: number;
  total: number;
}

export function visibleRows(items: readonly LibraryRow[], model: Pick<AlphasModel, "query" | "sort" | "pages">, pageSize: number = PAGE): Rows {
  const matching = items.filter((row) => matchesQuery(row, model.query)).sort(comparator(model.sort));
  return { rows: matching.slice(0, model.pages * pageSize), matching: matching.length, total: items.length };
}

export function sortChoiceOf(sort: AlphasSort): string {
  return SORT_CHOICES.find((choice) => choice.sort.key === sort.key && choice.sort.asc === sort.asc)?.value ?? "name";
}

/** The alphas that do not load, for the notice at the top of the library. */
export function loadErrors(items: readonly LibraryRow[]): LibraryRow[] {
  return items.filter((row) => row.error !== null);
}

// ------------------------------------------------------------------------------------------ live data

export type AlphasMark = "new" | "updated" | "error";

export const MARK_WORD: Record<AlphasMark, string> = { new: "New", updated: "Updated", error: "Stopped loading" };

export interface LibraryModel {
  view: LibraryView;
  /** Alphas that changed while the list was open. */
  fresh: Record<string, AlphasMark>;
}

export function modelOf(view: LibraryView): LibraryModel {
  return { view, fresh: {} };
}

function insertSorted(items: readonly LibraryRow[], row: LibraryRow): LibraryRow[] {
  return [...items.filter((item) => item.name !== row.name), row].sort((a, b) => a.name.localeCompare(b.name));
}

/** A message of the live feed applied to the list: the change is marked, the rest stays as it was. */
export function applyAlphasEvent(model: LibraryModel, event: AlphasEvent): LibraryModel {
  const { view, fresh } = model;
  switch (event.type) {
    case "added":
      return { view: { ...view, items: insertSorted(view.items, event.row) }, fresh: { ...fresh, [event.row.name]: "new" } };
    case "run-finished": {
      const known = view.items.some((item) => item.name === event.row.name);
      return {
        view: { ...view, items: insertSorted(view.items, event.row) },
        fresh: { ...fresh, [event.row.name]: known && fresh[event.row.name] !== "new" ? "updated" : (fresh[event.row.name] ?? "new") },
      };
    }
    case "failed":
      return {
        view: {
          ...view,
          items: view.items.map((item) =>
            item.name === event.name ? { ...item, error: event.error, metrics: null, metrics_run: null, best_sharpe: null } : item,
          ),
        },
        fresh: { ...fresh, [event.name]: "error" },
      };
  }
}

export function withAutoEval(model: LibraryModel, enabled: boolean): LibraryModel {
  return { ...model, view: { ...model.view, auto_eval: enabled } };
}

/** How the library counts itself in its subtitle: "7 alphas, 6 with a backtest". */
export function counts(items: readonly LibraryRow[]): { alphas: number; withRuns: number; broken: number } {
  return {
    alphas: items.length,
    withRuns: items.filter((row) => row.runs > 0 && row.error === null).length,
    broken: items.filter((row) => row.error !== null).length,
  };
}

export function hasQuery(model: Pick<AlphasModel, "query">): boolean {
  return model.query.trim() !== "";
}
