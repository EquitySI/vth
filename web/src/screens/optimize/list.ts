import type { OptimizeState } from "../../design/contract/optimize";
import { DEFAULT_LIST_SORT, LIST_PAGE_SIZES } from "./address";
import type { OptimizeListPage, OptimizeListQuery, OptimizeRunRow } from "./types";

// The state of the list of optimizations that is not the server's: the filters, the sort and the page the person asked
// for (kept in the address), the list as it was read with the rows that changed since, and the "New optimize" question.
// The list holds the newest optimizations of the period (at most OPTIMIZE_LIST_CAP): its search, sort and page are here.

export interface ListModel {
  page: OptimizeListPage;
  /** Every alpha there is, for "New optimize". */
  alphas: string[];
  /** Rows that changed while the list was open: "new" or "updated". */
  fresh: Readonly<Record<string, "new" | "updated">>;
}

export type ListAction =
  | { type: "filter"; change: Partial<Pick<OptimizeListQuery, "alpha" | "query">> }
  | { type: "sortColumn"; key: string }
  | { type: "sortBy"; key: string; asc: boolean }
  | { type: "page"; page: number }
  | { type: "pageSize"; size: number }
  | { type: "restore"; query: OptimizeListQuery }
  | { type: "askNew" }
  | { type: "cancelNew" };

export interface ListLocal {
  query: OptimizeListQuery;
  /** The "New optimize" question is open. */
  askingNew: boolean;
}

export const initialListLocal = (query: OptimizeListQuery): ListLocal => ({ query, askingNew: false });

/** A column sorts first the way its figures read best: words and ids A to Z, the figures and the time the highest first
 * (a drawdown is negative: the highest is the shallowest). */
export const startsAscending = (key: string) => key === "id" || key === "alpha" || key === "state";

export function listReducer(local: ListLocal, action: ListAction): ListLocal {
  const { query } = local;
  switch (action.type) {
    case "filter":
      return { ...local, query: { ...query, ...action.change, page: 1 } };
    case "sortColumn":
      return {
        ...local,
        query: { ...query, sort: query.sort.key === action.key ? { key: action.key, asc: !query.sort.asc } : { key: action.key, asc: startsAscending(action.key) }, page: 1 },
      };
    case "sortBy":
      return { ...local, query: { ...query, sort: { key: action.key, asc: action.asc }, page: 1 } };
    case "page":
      return { ...local, query: { ...query, page: Math.max(1, action.page) } };
    case "pageSize":
      return { ...local, query: { ...query, page_size: (LIST_PAGE_SIZES as readonly number[]).includes(action.size) ? action.size : query.page_size, page: 1 } };
    case "restore":
      return { ...local, query: action.query };
    case "askNew":
      return { ...local, askingNew: true };
    case "cancelNew":
      return { ...local, askingNew: false };
  }
}

export const hasListFilters = (query: OptimizeListQuery) => query.alpha !== null || query.query !== null;

/** The rows of `after` that were not in `before` (New) or whose state changed (Updated). */
export function freshRows(before: readonly OptimizeRunRow[], after: readonly OptimizeRunRow[]): Record<string, "new" | "updated"> {
  const known = new Map<string, OptimizeState>(before.map((row) => [row.id, row.state]));
  const out: Record<string, "new" | "updated"> = {};
  for (const row of after) {
    const was = known.get(row.id);
    if (was === undefined) {
      out[row.id] = "new";
    } else if (was !== row.state) {
      out[row.id] = "updated";
    }
  }
  return out;
}

function sortValue(row: OptimizeRunRow, key: string): number | string | null {
  switch (key) {
    case "started":
      return row.started;
    case "id":
      return row.id;
    case "alpha":
      return row.alpha;
    case "state":
      return row.state;
    case "trials":
      return row.trials;
    case "objective_test":
      return row.best_objective.test;
    case "objective_train":
      return row.best_objective.train;
    case "train_sharpe_ratio":
      return figureOf(row, "train", "sharpe_ratio");
    case "sharpe_ratio":
    case "total_return":
    case "max_drawdown":
    case "win_rate":
      return figureOf(row, "test", key);
    default:
      return null;
  }
}

/** A figure of a row's best trial on one side. Before its trial is read, the objective the run stores stands in when
 * it is that figure (a Sharpe ratio search stores the best trial's Sharpe ratio on each side); otherwise there is none. */
export function figureOf(row: OptimizeRunRow, side: "train" | "test", key: string): number | null {
  const read = side === "test" ? row.best_test : row.best_train;
  const value = read?.[key];
  if (typeof value === "number") {
    return value;
  }
  return row.objective === key ? row.best_objective[side] : null;
}

/** The sorts by a figure of the best trial: its figures are read for the page only, so the page is sorted again once read. */
export const sortsByFigure = (query: OptimizeListQuery) => ["sharpe_ratio", "total_return", "max_drawdown", "win_rate", "train_sharpe_ratio"].includes(query.sort.key);

/** The rows the search finds (run id, alpha or a parameter), in the order asked for; an empty value goes last. */
export function shownRows(rows: readonly OptimizeRunRow[], query: OptimizeListQuery): OptimizeRunRow[] {
  const text = (query.query ?? "").trim().toLowerCase();
  const found = text
    ? rows.filter((row) => [row.id, row.alpha, ...Object.entries(row.best_params ?? {}).map(([name, value]) => `${name}=${String(value)}`)].some((part) => part.toLowerCase().includes(text)))
    : rows.slice();
  const { key, asc } = query.sort.key ? query.sort : DEFAULT_LIST_SORT;
  return found.sort((a, b) => {
    const x = sortValue(a, key);
    const y = sortValue(b, key);
    if (x === y) {
      return b.started.localeCompare(a.started);
    }
    if (x === null) {
      return 1;
    }
    if (y === null) {
      return -1;
    }
    const order = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y));
    return asc ? order : -order;
  });
}
