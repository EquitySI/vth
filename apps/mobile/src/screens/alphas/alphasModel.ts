import type { AlphaLibrary, AlphaRow } from "../../api/research";
import { metric } from "./format";

// What the Alpha library keeps besides the data: the search and the sort, how many rows are drawn and the alpha that
// is open beside the list (a tablet). Every change is an action of one pure reducer. The PC's pool, its ticks and the
// auto-evaluation switch are not on the phone (Spec 16 section 12.2).

export type SortKey = "name" | "sharpe_ratio" | "total_return" | "max_drawdown" | "runs" | "modified";
export interface AlphasSort {
  key: SortKey;
  asc: boolean;
}

/** The app's page: a row is taller than a table line, and a phone shows one column of them. */
export const APP_PAGE = 20;

export const SORT_CHOICES: { value: string; label: string; sort: AlphasSort }[] = [
  { value: "name", label: "Name, A to Z", sort: { key: "name", asc: true } },
  { value: "sharpe_ratio", label: "Sharpe, best first", sort: { key: "sharpe_ratio", asc: false } },
  { value: "total_return", label: "Return, best first", sort: { key: "total_return", asc: false } },
  { value: "max_drawdown", label: "MDD, smallest first", sort: { key: "max_drawdown", asc: false } },
  { value: "runs", label: "Most runs", sort: { key: "runs", asc: false } },
  { value: "modified", label: "Changed lately", sort: { key: "modified", asc: false } },
];

export interface AlphasModel {
  query: string;
  sort: AlphasSort;
  /** How many pages of matching rows are drawn. */
  pages: number;
  /** The alpha shown beside the list (tablet). */
  open: string | null;
}

export type AlphasAction =
  | { type: "query"; value: string }
  | { type: "sortBy"; sort: AlphasSort }
  | { type: "more" }
  | { type: "open"; name: string }
  | { type: "close" };

export const DEFAULT_SORT: AlphasSort = { key: "name", asc: true };

export function initialAlphasModel(open: string | null = null): AlphasModel {
  return { query: "", sort: DEFAULT_SORT, pages: 1, open };
}

export function alphasReducer(model: AlphasModel, action: AlphasAction): AlphasModel {
  switch (action.type) {
    case "query":
      return { ...model, query: action.value, pages: 1 };
    case "sortBy":
      return { ...model, sort: action.sort, pages: 1 };
    case "more":
      return { ...model, pages: model.pages + 1 };
    case "open":
      return { ...model, open: action.name };
    case "close":
      return { ...model, open: null };
  }
}

// ------------------------------------------------------------------------------------------ rows

/** Name and description, all lower case: the words the search looks in. */
export function matchesQuery(row: AlphaRow, query: string): boolean {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) {
    return true;
  }
  const haystack = `${row.name} ${row.description}`.toLowerCase();
  return words.every((word) => haystack.includes(word));
}

function valueOf(row: AlphaRow, key: SortKey): number | string | null {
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
export function comparator(sort: AlphasSort): (a: AlphaRow, b: AlphaRow) => number {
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
  rows: AlphaRow[];
  matching: number;
  total: number;
}

export function visibleRows(items: readonly AlphaRow[], model: Pick<AlphasModel, "query" | "sort" | "pages">, pageSize: number = APP_PAGE): Rows {
  const matching = items.filter((row) => matchesQuery(row, model.query)).sort(comparator(model.sort));
  return { rows: matching.slice(0, model.pages * pageSize), matching: matching.length, total: items.length };
}

export function sortChoiceOf(sort: AlphasSort): string {
  return SORT_CHOICES.find((choice) => choice.sort.key === sort.key && choice.sort.asc === sort.asc)?.value ?? "name";
}

/** The alphas that do not load, for the notice at the top of the library. */
export function loadErrors(items: readonly AlphaRow[]): AlphaRow[] {
  return items.filter((row) => row.error !== null);
}

/** How the library counts itself in its subtitle: "7 alphas, 6 with a backtest". */
export function counts(items: readonly AlphaRow[]): { alphas: number; withRuns: number; broken: number } {
  return {
    alphas: items.length,
    withRuns: items.filter((row) => row.runs > 0 && row.error === null).length,
    broken: items.filter((row) => row.error !== null).length,
  };
}

export function hasQuery(model: Pick<AlphasModel, "query">): boolean {
  return model.query.trim() !== "";
}

export type { AlphaLibrary };
