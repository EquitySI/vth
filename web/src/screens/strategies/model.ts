import type { StrategyRow } from "../../design/contract/strategies";
import { plural } from "../shared/format";
import { methodName } from "../strategy-shared/words";

// The list of strategies (Spec 16 section 18.36): the page filters and sorts the rows, with `q` and `sort` in
// the address.

export type StrategySort = "newest" | "name" | "sharpe" | "return" | "drawdown";

export const SORT_CHOICES: readonly { value: StrategySort; label: string }[] = [
  { value: "newest", label: "Newest version" },
  { value: "name", label: "Name" },
  { value: "sharpe", label: "Sharpe, out of sample" },
  { value: "return", label: "Return, out of sample" },
  { value: "drawdown", label: "Smallest drawdown" },
];

export const DEFAULT_SORT: StrategySort = "newest";

export interface ListPlace {
  q: string;
  sort: StrategySort;
}

export function listPlaceOf(query: URLSearchParams): ListPlace {
  const sort = SORT_CHOICES.find((choice) => choice.value === query.get("sort"))?.value;
  return { q: query.get("q") ?? "", sort: sort ?? DEFAULT_SORT };
}

/** Only what differs from the list as it first opens is written. */
export function listAddressOf({ q, sort }: ListPlace): string {
  const query = new URLSearchParams();
  if (q) {
    query.set("q", q);
  }
  if (sort !== DEFAULT_SORT) {
    query.set("sort", sort);
  }
  const text = query.toString();
  return text ? `/research/strategies?${text}` : "/research/strategies";
}

/** What the search reads: the name and the words of the version line. */
const searched = (row: StrategyRow) =>
  `${row.name} ${row.newest.dataset} ${row.newest.profile} ${methodName(row.newest.method)}`.toLowerCase();

/** Larger first; a figure that is not there goes last. */
const down = (a: number | null, b: number | null) => (b ?? -Infinity) - (a ?? -Infinity);

const ORDER: Record<StrategySort, (a: StrategyRow, b: StrategyRow) => number> = {
  newest: (a, b) => b.newest.created.localeCompare(a.newest.created),
  name: (a, b) => a.name.localeCompare(b.name),
  sharpe: (a, b) => down(a.newest.metrics.sharpe_ratio, b.newest.metrics.sharpe_ratio),
  return: (a, b) => down(a.newest.metrics.total_return, b.newest.metrics.total_return),
  // A drawdown is a negative fraction: the smallest fall is the largest number.
  drawdown: (a, b) => down(a.newest.metrics.max_drawdown, b.newest.metrics.max_drawdown),
};

export function shownRows(items: readonly StrategyRow[], { q, sort }: ListPlace): StrategyRow[] {
  const needle = q.trim().toLowerCase();
  const found = needle ? items.filter((row) => searched(row).includes(needle)) : [...items];
  return found.sort((a, b) => ORDER[sort](a, b) || a.name.localeCompare(b.name));
}

export type RowMark = "new" | "updated";

/** What a refresh brought: a strategy that was not there, or a newer version of one that was. */
export function changedRows(before: readonly StrategyRow[], after: readonly StrategyRow[]): Record<string, RowMark> {
  const known = new Map(before.map((row) => [row.name, row.newest.version]));
  return Object.fromEntries(
    after.flatMap((row): [string, RowMark][] => {
      const version = known.get(row.name);
      return version === undefined ? [[row.name, "new"]] : version < row.newest.version ? [[row.name, "updated"]] : [];
    }),
  );
}

export const warningsText = (count: number) => (count === 0 ? "No warnings" : plural(count, "warning"));
