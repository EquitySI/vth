import type { RunKind, RunState, RunsQuery } from "../../design/contract/runs";
import { DEFAULT_SORT, NO_FILTERS, PAGE_SIZE, PAGE_SIZES } from "./runsModel";

// The view of the Runs list in its address: /research/runs?query=mom&alpha=mom_demo&state=failed&sort=alpha&dir=desc&page=2&size=50.
// A column sorts smallest first; `dir=desc` turns it.

export type RunsPlace = Pick<RunsQuery, "filters" | "sort" | "page"> & Partial<Pick<RunsQuery, "page_size">>;

const STATES: readonly string[] = ["running", "succeeded", "failed", "cancelled"] satisfies RunState[];
const KINDS: readonly string[] = ["backtest", "optimization", "paper"] satisfies RunKind[];
/** The columns `runs list --sort` takes (the others are the page's alone, and no sort of them is offered). */
const SORTS: readonly string[] = ["created", "alpha", "dataset", "profile", "total_return", "sharpe_ratio", "max_drawdown", "trades"];

export function runsPlaceOf(query: URLSearchParams): RunsPlace {
  const state = query.get("state");
  const kind = query.get("kind");
  const sort = query.get("sort");
  const page = Number(query.get("page"));
  const size = Number(query.get("size"));
  return {
    filters: {
      ...NO_FILTERS,
      alpha: query.get("alpha") || null,
      dataset: query.get("dataset") || null,
      profile: query.get("profile") || null,
      query: query.get("query") || null,
      state: state && STATES.includes(state) ? (state as RunState) : null,
      kind: kind && KINDS.includes(kind) ? (kind as RunKind) : null,
    },
    sort: sort && SORTS.includes(sort) ? { key: sort, asc: query.get("dir") !== "desc" } : DEFAULT_SORT,
    page: Number.isInteger(page) && page > 1 ? page : 1,
    page_size: PAGE_SIZES.includes(size) ? size : PAGE_SIZE,
  };
}

/** Only what differs from the list as it first opens is written. */
export function runsAddressOf({ filters, sort, page, page_size = PAGE_SIZE }: RunsPlace): string {
  const query = new URLSearchParams();
  for (const key of ["query", "alpha", "state", "kind", "dataset", "profile"] as const) {
    const value = filters[key];
    if (value) {
      query.set(key, value);
    }
  }
  if (sort.key !== DEFAULT_SORT.key || sort.asc !== DEFAULT_SORT.asc) {
    query.set("sort", sort.key);
    if (!sort.asc) {
      query.set("dir", "desc");
    }
  }
  if (page > 1) {
    query.set("page", String(page));
  }
  if (page_size !== PAGE_SIZE) {
    query.set("size", String(page_size));
  }
  const text = query.toString();
  return text ? `/research/runs?${text}` : "/research/runs";
}
