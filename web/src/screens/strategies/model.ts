import type { Period } from "../../design/contract/researchHome";
import type { StrategyRow } from "../../design/contract/strategies";
import { DEFAULT_PERIOD, periodOf, periodParams } from "../../design/primitives/period";
import { plural } from "../shared/format";
import type { ListedRow, StrategyHead } from "../strategy-shared/client";
import { methodName } from "../strategy-shared/words";

// The list of strategies (Spec 16 section 18.36): the page filters, sorts and pages the rows, with `q`, `sort`, `flag`,
// `page`, `size` and the period in the address.

export type StrategySort = "newest" | "name" | "sharpe" | "return" | "drawdown";

export const SORT_CHOICES: readonly { value: StrategySort; label: string }[] = [
  { value: "newest", label: "Newest version" },
  { value: "name", label: "Name" },
  { value: "sharpe", label: "Sharpe, out of sample" },
  { value: "return", label: "Return, out of sample" },
  { value: "drawdown", label: "Smallest drawdown" },
];

export const DEFAULT_SORT: StrategySort = "newest";

/** What the Filter menu can say about a strategy. */
export type StrategyFlag = "warnings" | "due" | "running";
export const FLAG_CHOICES: readonly { value: StrategyFlag; label: string }[] = [
  { value: "warnings", label: "Has warnings" },
  { value: "due", label: "Refit due" },
  { value: "running", label: "Runs on an account or paper" },
];

export const PAGE_SIZES: readonly number[] = [10, 20, 50, 100];
export const DEFAULT_SIZE = 20;

export interface ListPlace {
  q: string;
  sort: StrategySort;
  flag: StrategyFlag | null;
  page: number;
  size: number;
  /** The time filter of the Research pages; the picker of the tab row writes it in the address. */
  period: Period;
}

export function listPlaceOf(query: URLSearchParams): ListPlace {
  const sort = SORT_CHOICES.find((choice) => choice.value === query.get("sort"))?.value;
  const flag = FLAG_CHOICES.find((choice) => choice.value === query.get("flag"))?.value;
  const page = Number(query.get("page"));
  const size = Number(query.get("size"));
  return {
    q: query.get("q") ?? "",
    sort: sort ?? DEFAULT_SORT,
    flag: flag ?? null,
    page: Number.isInteger(page) && page > 1 ? page : 1,
    size: PAGE_SIZES.includes(size) ? size : DEFAULT_SIZE,
    period: periodOf(query),
  };
}

/** Only what differs from the list as it first opens is written. */
export function listAddressOf({ q, sort, flag, page, size, period = DEFAULT_PERIOD }: ListPlace): string {
  const query = new URLSearchParams();
  for (const [key, value] of periodParams(period)) {
    query.set(key, value);
  }
  if (q) {
    query.set("q", q);
  }
  if (sort !== DEFAULT_SORT) {
    query.set("sort", sort);
  }
  if (flag) {
    query.set("flag", flag);
  }
  if (page > 1) {
    query.set("page", String(page));
  }
  if (size !== DEFAULT_SIZE) {
    query.set("size", String(size));
  }
  const text = query.toString();
  return text ? `/research/strategies?${text}` : "/research/strategies";
}

/** A strategy as the list shows it in a period: the latest fit that was saved inside it, or none. */
export interface PeriodRow extends StrategyRow {
  fit: StrategyHead | null;
}

/** The fit the server found inside the period; a row read without a period has its newest one. */
export const rowsInPeriod = (items: readonly ListedRow[]): PeriodRow[] =>
  items.map((row) => ({ ...row, fit: row.fit_in_window === undefined ? row.newest : row.fit_in_window }));

/** What the search reads: the name and the words of the version line. */
const searched = (row: PeriodRow) => {
  const head = row.fit ?? row.newest;
  return `${row.name} ${head.dataset} ${head.profile} ${methodName(head.method)}`.toLowerCase();
};

/** Larger first; a figure that is not there goes last. */
const down = (a: number | null, b: number | null) => (b ?? -Infinity) - (a ?? -Infinity);
const figure = (row: PeriodRow, key: "sharpe_ratio" | "total_return" | "max_drawdown") => row.fit?.metrics[key] ?? null;

const ORDER: Record<StrategySort, (a: PeriodRow, b: PeriodRow) => number> = {
  // A strategy with no fit in the period goes last.
  newest: (a, b) => (b.fit?.created ?? "").localeCompare(a.fit?.created ?? ""),
  name: (a, b) => a.name.localeCompare(b.name),
  sharpe: (a, b) => down(figure(a, "sharpe_ratio"), figure(b, "sharpe_ratio")),
  return: (a, b) => down(figure(a, "total_return"), figure(b, "total_return")),
  // A drawdown is a negative fraction: the smallest fall is the largest number.
  drawdown: (a, b) => down(figure(a, "max_drawdown"), figure(b, "max_drawdown")),
};

const FLAGGED: Record<StrategyFlag, (row: PeriodRow) => boolean> = {
  warnings: (row) => (row.fit?.warnings ?? 0) > 0,
  due: (row) => row.newest.due,
  running: (row) => row.accounts.length + row.paper.length > 0,
};

export function shownRows(items: readonly PeriodRow[], { q, sort, flag }: Pick<ListPlace, "q" | "sort"> & { flag?: StrategyFlag | null }): PeriodRow[] {
  const needle = q.trim().toLowerCase();
  const found = items.filter((row) => (needle === "" || searched(row).includes(needle)) && (!flag || FLAGGED[flag](row)));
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
