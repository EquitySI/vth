import { DEFAULT_PERIOD, periodOf, periodParams } from "../../design/primitives/period";
import { DEFAULT_SORT, SORT_KEYS, STATE_KEYS, TABLE_PAGE, TABLE_PAGE_SIZES, type AlphaState, type AlphasModel, type SortKey } from "./alphasModel";

// The view of the Alpha library in its address: /research/alphas?q=momentum&sort=sharpe_ratio&dir=desc&alpha=mom_demo,
// /research/alphas?view=pool&pool=mom_demo,rev_demo. The search, the order, the view, the ticks and the open alpha.
// A column sorts smallest first; `dir=desc` turns it.

export type AlphasPlace = Pick<AlphasModel, "query" | "sort" | "tab" | "open" | "pool" | "state" | "tags" | "page" | "size" | "period">;

export function alphasPlaceOf(query: URLSearchParams): AlphasPlace {
  const sort = query.get("sort");
  const page = Number(query.get("page"));
  const size = query.has("size") ? Number(query.get("size")) : TABLE_PAGE;
  return {
    period: periodOf(query),
    query: query.get("q") ?? "",
    sort: sort && SORT_KEYS.has(sort) ? { key: sort as SortKey, asc: query.get("dir") !== "desc" } : DEFAULT_SORT,
    tab: query.get("view") === "pool" ? "pool" : "library",
    state: STATE_KEYS.has(query.get("state") ?? "") ? (query.get("state") as AlphaState) : null,
    tags: (query.get("tag") ?? "")
      .split(",")
      .map((tag) => tag.trim())
      .filter(Boolean),
    page: Number.isInteger(page) && page > 1 ? page : 1,
    size: TABLE_PAGE_SIZES.includes(size) ? size : TABLE_PAGE,
    open: query.get("alpha") || null,
    pool: (query.get("pool") ?? "")
      .split(",")
      .map((name) => name.trim())
      .filter(Boolean),
  };
}

/** Only what differs from the library as it first opens is written. The Pool tab always names its ticks, so
 * an address with none stays a pool with none. */
export function alphasAddressOf({ query, sort, tab, open, pool, state, tags, page, size, period = DEFAULT_PERIOD }: AlphasPlace): string {
  const params = new URLSearchParams();
  for (const [key, value] of periodParams(period)) {
    params.set(key, value);
  }
  if (query) {
    params.set("q", query);
  }
  if (sort.key !== DEFAULT_SORT.key || sort.asc !== DEFAULT_SORT.asc) {
    params.set("sort", sort.key);
    if (!sort.asc) {
      params.set("dir", "desc");
    }
  }
  if (state) {
    params.set("state", state);
  }
  if (tags.length > 0) {
    params.set("tag", tags.join(","));
  }
  if (page > 1) {
    params.set("page", String(page));
  }
  if (size !== TABLE_PAGE) {
    params.set("size", String(size));
  }
  if (tab === "pool") {
    params.set("view", "pool");
  }
  if (pool.length > 0 || tab === "pool") {
    params.set("pool", pool.join(","));
  }
  if (open) {
    params.set("alpha", open);
  }
  const text = params.toString().replaceAll("%2C", ",");
  return text ? `/research/alphas?${text}` : "/research/alphas";
}
