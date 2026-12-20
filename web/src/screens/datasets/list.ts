import type { DatasetJob, DatasetKind, DatasetRow, DatasetState } from "../../design/contract/datasets";
import { heldText, missingOf, sourcesOf, venueLabel } from "./format";

// What the list shows of the rows: the filters and the sort that the address keeps (Spec 16 section 13.2), the header's
// counts, and the running downloads laid over the rows. Pure functions with tests.

export const ALL = "all";

/** The view of the list as its address has it: a key at its default is left out. A filter holds the values picked
 * (`state=downloaded,failed`); none picked shows every row. `panel=storage` opens the Storage panel. */
export type ListView = {
  state: string[];
  venue: string[];
  interval: string[];
  kind: string[];
  source: string[];
  q: string;
  sort: string;
  dir: string;
  panel: string;
  /** The page of the list, from 1, and how many rows a page holds. */
  page: number;
  size: number;
};

/** How many rows a page of the list can hold; 50 is the default. */
export const PAGE_SIZES: readonly number[] = [20, 50, 100];

export const LIST_DEFAULTS: ListView = { state: [], venue: [], interval: [], kind: [], source: [], q: "", sort: "", dir: "asc", panel: "", page: 1, size: 50 };

export const STATES: readonly DatasetState[] = ["downloaded", "not_downloaded", "downloading", "failed"];
export const KINDS: readonly DatasetKind[] = ["market", "venue", "panel", "import", "sample"];

/** Where a dataset comes from (`tier` of its row, from the plugin that installed it): official, or community. */
export type SourceTier = "official" | "community";
export const TIERS: readonly SourceTier[] = ["official", "community"];

/** The `tier`, `owner` and `plugin` of a row of `data list` (`services/dataset_tier.py`); an older server leaves them out. */
export type Sourced = { tier?: SourceTier | null; owner?: string | null; plugin?: string | null };

export const tierOf = (row: DatasetRow & Sourced): SourceTier => (row.tier === "community" ? "community" : "official");

/** The columns a sort can name (`sort=<column>`). */
export const SORT_COLUMNS = ["dataset", "venue", "bar", "symbols", "end", "size", "memory", "state"] as const;
export type SortColumn = (typeof SORT_COLUMNS)[number];

/** The Sort menu of the toolbar: a column and its direction, as `<column>:<asc|desc>`. */
export const SORT_CHOICES: readonly { value: string; label: string }[] = [
  { value: "dataset:asc", label: "Dataset, A to Z" },
  { value: "size:desc", label: "Largest first" },
  { value: "end:desc", label: "Newest range first" },
  { value: "state:asc", label: "State" },
];

const COLUMN_WORDS: Record<SortColumn, string> = { dataset: "Dataset", venue: "Venue", bar: "Bar", symbols: "Symbols", end: "Range", size: "Size", memory: "Memory", state: "State" };

/** The Sort menu's value for the view, and its choices: a sort the menu does not offer (a column header's) is added to them. */
export function sortChoice(view: Pick<ListView, "sort" | "dir">): { value: string; options: { value: string; label: string }[] } {
  if (!isSortColumn(view.sort)) {
    return { value: "", options: [{ value: "", label: "List order" }, ...SORT_CHOICES] };
  }
  const value = `${view.sort}:${view.dir === "desc" ? "desc" : "asc"}`;
  const known = SORT_CHOICES.some((choice) => choice.value === value);
  const own = { value, label: `${COLUMN_WORDS[view.sort]}, ${view.dir === "desc" ? "largest first" : "smallest first"}` };
  return { value, options: [{ value: "", label: "List order" }, ...SORT_CHOICES, ...(known ? [] : [own])] };
}

/** The view a Sort menu value names: "" is the list's own order. */
export function sortOf(value: string): Pick<ListView, "sort" | "dir"> {
  const [column = "", dir = "asc"] = value.split(":");
  return isSortColumn(column) ? { sort: column, dir: dir === "desc" ? "desc" : "asc" } : { sort: "", dir: "asc" };
}

/** The rows of one page, and the page itself once the rows have fewer pages than the address asked for. */
export function pageOf<T>(rows: readonly T[], view: Pick<ListView, "page" | "size">): { page: number; rows: T[] } {
  const pages = Math.max(1, Math.ceil(rows.length / view.size));
  const page = Math.min(Math.max(1, view.page), pages);
  return { page, rows: rows.slice((page - 1) * view.size, page * view.size) };
}

const known = (values: readonly string[], allowed: readonly string[]): string[] => values.filter((value) => allowed.includes(value));

/** A value of the address that the list does not know is dropped: a broken link opens the whole list. */
export function cleanView(view: ListView): ListView {
  return {
    ...view,
    state: known(view.state, STATES),
    kind: known(view.kind, KINDS),
    source: known(view.source, TIERS),
    sort: isSortColumn(view.sort) ? view.sort : "",
    dir: view.dir === "desc" ? "desc" : "asc",
    panel: view.panel === "storage" ? "storage" : "",
    page: Number.isInteger(view.page) && view.page > 1 ? view.page : 1,
    size: PAGE_SIZES.includes(view.size) ? view.size : LIST_DEFAULTS.size,
  };
}

const isSortColumn = (name: string): name is SortColumn => (SORT_COLUMNS as readonly string[]).includes(name);

const STATE_ORDER: Record<DatasetState, number> = { downloading: 0, failed: 1, downloaded: 2, not_downloaded: 3 };

/** The part of the text a search can find a row by. */
function searchable(row: DatasetRow): string {
  return [row.id, venueLabel(row), row.broker_name ?? "", row.broker ?? "", row.market_id ?? "", ...row.symbols].join("\n").toLowerCase();
}

export function matches(row: DatasetRow, view: ListView): boolean {
  if (view.state.length > 0 && !view.state.includes(row.state)) {
    return false;
  }
  if (view.kind.length > 0 && !view.kind.includes(row.kind)) {
    return false;
  }
  if (view.interval.length > 0 && !view.interval.includes(row.interval)) {
    return false;
  }
  if (view.venue.length > 0 && !sourcesOf(row).some((source) => view.venue.includes(source))) {
    return false;
  }
  if (view.source.length > 0 && !view.source.includes(tierOf(row))) {
    return false;
  }
  const query = view.q.trim().toLowerCase();
  return query === "" || searchable(row).includes(query);
}

function keyOf(row: DatasetRow, column: SortColumn): string | number | null {
  switch (column) {
    case "dataset":
      return row.id;
    case "venue":
      return venueLabel(row);
    case "bar":
      return row.interval;
    case "symbols":
      return row.kind === "market" ? row.listed.length - missingOf(row).length : row.symbols.length;
    case "end":
      return row.end;
    case "size":
      return row.size_bytes;
    case "memory":
      return row.memory_bytes;
    case "state":
      return STATE_ORDER[row.state];
  }
}

/** Sorted by a column, smallest first, `dir=desc` the other way; a row without a value goes last either way. The list's own
 * order (files, then the markets) stays where no sort is named. */
export function sorted(rows: readonly DatasetRow[], view: ListView): DatasetRow[] {
  if (!isSortColumn(view.sort)) {
    return [...rows];
  }
  const column = view.sort;
  const sign = view.dir === "desc" ? -1 : 1;
  return rows
    .map((row, at) => ({ row, at, key: keyOf(row, column) }))
    .sort((a, b) => {
      if (a.key === null || b.key === null) {
        return a.key === b.key ? a.at - b.at : a.key === null ? 1 : -1;
      }
      const order = typeof a.key === "number" && typeof b.key === "number" ? a.key - b.key : String(a.key).localeCompare(String(b.key));
      return order === 0 ? a.at - b.at : order * sign;
    })
    .map((entry) => entry.row);
}

export const shown = (rows: readonly DatasetRow[], view: ListView): DatasetRow[] => sorted(rows.filter((row) => matches(row, view)), view);

/** Whether any filter is on (a sort is not one). */
export const filtered = (view: ListView): boolean =>
  view.state.length + view.venue.length + view.interval.length + view.kind.length + view.source.length > 0 || view.q.trim() !== "";

/** Every filter off, the search empty, back to the first page: the sort and the panel stay. */
export const NO_FILTERS: Partial<ListView> = { state: [], venue: [], interval: [], kind: [], source: [], q: "", page: 1 };

export interface Counts {
  downloaded: number;
  notDownloaded: number;
  bytes: number;
}

/** The header: datasets downloaded and not, and the size on disk (Spec 16 section 18.12). A failed row has no file: it
 * counts as not downloaded; a row downloading counts as it was. */
export function countsOf(rows: readonly DatasetRow[]): Counts {
  const held = rows.filter((row) => row.file !== null);
  return {
    downloaded: held.length,
    notDownloaded: rows.length - held.length,
    bytes: held.reduce((sum, row) => sum + (row.size_bytes ?? 0), 0),
  };
}

/** The values a filter can take, from the rows. */
export function optionsOf(rows: readonly DatasetRow[]): { venues: string[]; intervals: string[] } {
  const venues = new Set<string>();
  const intervals = new Set<string>();
  for (const row of rows) {
    sourcesOf(row).forEach((source) => venues.add(source));
    intervals.add(row.interval);
  }
  return { venues: [...venues].sort(), intervals: [...intervals].sort() };
}

/** A row with the download that runs for it: the progress and Cancel replace its action. */
export function withJob(row: DatasetRow, job: DatasetJob | null): DatasetRow {
  if (!job) {
    return row;
  }
  return { ...row, job, state: "downloading", error: null };
}

/** The "x of y" of a row's symbols. */
export const symbolsText = (row: DatasetRow): string => (row.kind === "market" ? heldText(row) : `${row.symbols.length}`);

/** The empty text of a filtered list: "Downloaded" has its own (Spec 16 section 18.12). */
export function emptyText(view: ListView): string {
  return view.state.length === 1 && view.state[0] === "downloaded" && !filtered({ ...view, state: [] })
    ? "No dataset is downloaded yet. Pick one below and Download it."
    : "No dataset matches these filters.";
}
