import type { OptimizeListQuery } from "./types";

// The addresses of Optimize: the list at /research/optimize with its filters (the period is Research's, `?period=`, and
// stays as it is) and one run at /research/optimize/:id. An optimization starts in its alpha's Optimize tab; the old form
// address /research/optimize/new leads there.

export const LIST_SORT_KEYS = [
  "started", "id", "alpha", "trials", "state", "objective_test", "objective_train",
  "sharpe_ratio", "total_return", "max_drawdown", "win_rate", "train_sharpe_ratio",
] as const;
export const LIST_PAGE_SIZES = [20, 50, 100] as const;
/** The list opens with the best test Sharpe ratio first: the run that held up best on bars its search did not see. */
export const DEFAULT_LIST_SORT = { key: "sharpe_ratio", asc: false } as const;

/** The keys of the list in the address; the period's own keys (`period`, `from`, `to`) are left as they are. */
export const LIST_KEYS = ["alpha", "q", "sort", "dir", "page", "size"] as const;

export function listQueryOf(query: URLSearchParams): OptimizeListQuery {
  const sort = query.get("sort");
  const page = Number(query.get("page"));
  const size = Number(query.get("size"));
  return {
    alpha: query.get("alpha") || null,
    query: query.get("q") || null,
    sort: sort && (LIST_SORT_KEYS as readonly string[]).includes(sort) ? { key: sort, asc: query.get("dir") === "asc" } : { ...DEFAULT_LIST_SORT },
    page: Number.isInteger(page) && page > 1 ? page : 1,
    page_size: (LIST_PAGE_SIZES as readonly number[]).includes(size) ? size : LIST_PAGE_SIZES[0],
  };
}

/** The address of the list for `query`, keeping the period of `current` (its search string). Only what differs from the
 * list as it first opens is written. */
export function listAddressOf(query: OptimizeListQuery, current = ""): string {
  const out = new URLSearchParams(current);
  for (const key of LIST_KEYS) {
    out.delete(key);
  }
  if (query.alpha) {
    out.set("alpha", query.alpha);
  }
  if (query.query) {
    out.set("q", query.query);
  }
  if (query.sort.key !== DEFAULT_LIST_SORT.key || query.sort.asc !== DEFAULT_LIST_SORT.asc) {
    out.set("sort", query.sort.key);
    out.set("dir", query.sort.asc ? "asc" : "desc");
  }
  if (query.page > 1) {
    out.set("page", String(query.page));
  }
  if (query.page_size !== LIST_PAGE_SIZES[0]) {
    out.set("size", String(query.page_size));
  }
  const text = out.toString();
  return text ? `/research/optimize?${text}` : "/research/optimize";
}

/** The Optimize tab of an alpha, with the settings of an earlier optimization when `from` names one. */
export function alphaOptimizeAddress(alpha: string, from?: string | null): string {
  return `/research/alphas/${encodeURIComponent(alpha)}?tab=optimize${from ? `&from=${encodeURIComponent(from)}` : ""}`;
}

/** Where a new optimization of `alpha` starts: its Optimize tab (the settings of `from` when it names one). With no alpha,
 * an earlier optimization is read for its alpha at /research/optimize/new?from=, and with neither the list asks which. */
export function newOptimizeAddress(alpha?: string | null, from?: string | null): string {
  if (alpha) {
    return alphaOptimizeAddress(alpha, from);
  }
  return from ? `/research/optimize/new?from=${encodeURIComponent(from)}` : "/research/optimize";
}

export const runAddress = (id: string) => `/research/optimize/${encodeURIComponent(id)}`;
