import { DEFAULT_SORT, SORT_KEYS, type AlphasModel, type SortKey } from "./alphasModel";

// The view of the Alpha library in its address: /alphas?q=momentum&sort=sharpe_ratio&dir=desc&alpha=mom_demo,
// /alphas?view=pool&pool=mom_demo,rev_demo. The search, the order, the view, the ticks and the open alpha.
// A column sorts smallest first; `dir=desc` turns it.

export type AlphasPlace = Pick<AlphasModel, "query" | "sort" | "tab" | "open" | "pool">;

export function alphasPlaceOf(query: URLSearchParams): AlphasPlace {
  const sort = query.get("sort");
  return {
    query: query.get("q") ?? "",
    sort: sort && SORT_KEYS.has(sort) ? { key: sort as SortKey, asc: query.get("dir") !== "desc" } : DEFAULT_SORT,
    tab: query.get("view") === "pool" ? "pool" : "library",
    open: query.get("alpha") || null,
    pool: (query.get("pool") ?? "")
      .split(",")
      .map((name) => name.trim())
      .filter(Boolean),
  };
}

/** Only what differs from the library as it first opens is written. The Pool tab always names its ticks, so
 * an address with none stays a pool with none. */
export function alphasAddressOf({ query, sort, tab, open, pool }: AlphasPlace): string {
  const params = new URLSearchParams();
  if (query) {
    params.set("q", query);
  }
  if (sort.key !== DEFAULT_SORT.key || sort.asc !== DEFAULT_SORT.asc) {
    params.set("sort", sort.key);
    if (!sort.asc) {
      params.set("dir", "desc");
    }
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
