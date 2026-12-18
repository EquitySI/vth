import type { RunKind, RunState, RunsQuery } from "../../design/contract/runs";
import { DEFAULT_SORT, NO_FILTERS } from "./runsModel";

// The view of the Runs list in its address: /runs?alpha=mom_demo&state=failed&sort=sharpe_ratio&dir=desc&page=2.
// A column sorts smallest first; `dir=desc` turns it.

export type RunsPlace = Pick<RunsQuery, "filters" | "sort" | "page">;

const STATES: readonly string[] = ["running", "succeeded", "failed", "cancelled"] satisfies RunState[];
const KINDS: readonly string[] = ["backtest", "optimization"] satisfies RunKind[];
/** The columns `runs list --sort` takes (the others are the page's alone, and no sort of them is offered). */
const SORTS: readonly string[] = ["created", "alpha", "dataset", "profile"];

export function runsPlaceOf(query: URLSearchParams): RunsPlace {
  const state = query.get("state");
  const kind = query.get("kind");
  const sort = query.get("sort");
  const page = Number(query.get("page"));
  return {
    filters: {
      ...NO_FILTERS,
      alpha: query.get("alpha") || null,
      dataset: query.get("dataset") || null,
      profile: query.get("profile") || null,
      state: state && STATES.includes(state) ? (state as RunState) : null,
      kind: kind && KINDS.includes(kind) ? (kind as RunKind) : null,
    },
    sort: sort && SORTS.includes(sort) ? { key: sort, asc: query.get("dir") !== "desc" } : DEFAULT_SORT,
    page: Number.isInteger(page) && page > 1 ? page : 1,
  };
}

/** Only what differs from the list as it first opens is written. */
export function runsAddressOf({ filters, sort, page }: RunsPlace): string {
  const query = new URLSearchParams();
  for (const key of ["alpha", "state", "kind", "dataset", "profile"] as const) {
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
  const text = query.toString();
  return text ? `/research/runs?${text}` : "/research/runs";
}
