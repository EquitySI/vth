import type { Dataset } from "../../api/types";
import { EMPTY, formatCount, formatDate } from "../shared/format";

// How a dataset names itself, its size and its range, for the list and the dataset's own screen.

export function formatBytes(bytes: number): string {
  if (bytes < 1000) {
    return `${bytes} B`;
  }
  const units = ["kB", "MB", "GB", "TB"];
  let value = bytes / 1000;
  let unit = 0;
  while (value >= 1000 && unit < units.length - 1) {
    value /= 1000;
    unit += 1;
  }
  return `${value >= 100 ? Math.round(value) : value.toFixed(1)} ${units[unit] ?? "TB"}`;
}

/** "2024-01-01 to 2024-06-30". */
export function formatRange(start: string | null, end: string | null): string {
  if (!start && !end) {
    return EMPTY;
  }
  return `${formatDate(start)} to ${formatDate(end)}`;
}

export const OTHER_SOURCE = "Other";

/** The name a group of datasets goes by: the broker or feed it came from. */
export function sourceOf(dataset: Pick<Dataset, "source">): string {
  return dataset.source && dataset.source !== "" ? dataset.source : OTHER_SOURCE;
}

/** Datasets by source, the sources in the order of their first dataset, and "Other" last. */
export function bySource(items: readonly Dataset[]): { source: string; items: Dataset[] }[] {
  const groups = new Map<string, Dataset[]>();
  for (const item of items) {
    const key = sourceOf(item);
    groups.set(key, [...(groups.get(key) ?? []), item]);
  }
  return [...groups.entries()]
    .map(([source, own]) => ({ source, items: own }))
    .sort((a, b) => Number(a.source === OTHER_SOURCE) - Number(b.source === OTHER_SOURCE));
}

export const symbolsText = (dataset: Pick<Dataset, "symbols">): string => `${formatCount(dataset.symbols.length)} symbols`;
