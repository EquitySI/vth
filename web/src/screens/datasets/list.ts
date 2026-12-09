import type { DatasetJob, DatasetKind, DatasetRow, DatasetState } from "../../design/contract/datasets";
import { heldText, missingOf, sourcesOf, venueLabel } from "./format";

// What the list shows of the rows: the filters and the sort that the address keeps (Spec 16 section 13.2), the header's
// counts, and the running downloads laid over the rows. Pure functions with tests.

export const ALL = "all";

/** The view of the list as its address has it: a key at its default is left out. */
export type ListView = {
  state: string;
  venue: string;
  interval: string;
  kind: string;
  q: string;
  sort: string;
  dir: string;
};

export const LIST_DEFAULTS: ListView = { state: ALL, venue: ALL, interval: ALL, kind: ALL, q: "", sort: "", dir: "asc" };

export const STATES: readonly DatasetState[] = ["downloaded", "not_downloaded", "downloading", "failed"];
export const KINDS: readonly DatasetKind[] = ["market", "venue", "panel", "import", "sample"];

/** The columns a sort can name (`sort=<column>`). */
export const SORT_COLUMNS = ["dataset", "venue", "bar", "symbols", "end", "size", "memory", "state"] as const;
export type SortColumn = (typeof SORT_COLUMNS)[number];

/** A value of the address that the list does not know counts as its default: a broken link opens the whole list. */
export function cleanView(view: ListView): ListView {
  return {
    ...view,
    state: view.state === ALL || (STATES as readonly string[]).includes(view.state) ? view.state : ALL,
    kind: view.kind === ALL || (KINDS as readonly string[]).includes(view.kind) ? view.kind : ALL,
    sort: isSortColumn(view.sort) ? view.sort : "",
    dir: view.dir === "desc" ? "desc" : "asc",
  };
}

const isSortColumn = (name: string): name is SortColumn => (SORT_COLUMNS as readonly string[]).includes(name);

const STATE_ORDER: Record<DatasetState, number> = { downloading: 0, failed: 1, downloaded: 2, not_downloaded: 3 };

/** The part of the text a search can find a row by. */
function searchable(row: DatasetRow): string {
  return [row.id, venueLabel(row), row.broker_name ?? "", row.broker ?? "", row.market_id ?? "", ...row.symbols].join("\n").toLowerCase();
}

export function matches(row: DatasetRow, view: ListView): boolean {
  if (view.state !== ALL && row.state !== view.state) {
    return false;
  }
  if (view.kind !== ALL && row.kind !== view.kind) {
    return false;
  }
  if (view.interval !== ALL && row.interval !== view.interval) {
    return false;
  }
  if (view.venue !== ALL && !sourcesOf(row).includes(view.venue)) {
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
  view.state !== ALL || view.venue !== ALL || view.interval !== ALL || view.kind !== ALL || view.q.trim() !== "";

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
  return view.state === "downloaded" && view.venue === ALL && view.interval === ALL && view.kind === ALL && view.q.trim() === ""
    ? "No dataset is downloaded yet. Pick one below and Download it."
    : "No dataset matches these filters.";
}
