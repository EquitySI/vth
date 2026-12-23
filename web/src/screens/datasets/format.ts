import type { DatasetKind, DatasetRow, DatasetVenue } from "../../design/contract/datasets";
import type { MarketSymbols } from "../../design/contract/universe";
import { EMPTY, formatCount, formatDate } from "../shared/format";

// How a dataset names itself, its symbols, its size and its range, in one place: the list, the dataset's page, the symbol
// list and the download form all read it.

export const KIND_LABEL: Record<DatasetKind, string> = { ohlcv: "OHLCV", panel: "Panel", sample: "Sample" };

/** What a dataset holds, from the kind the server gives: only a panel and the sample are not plain bars. */
export function kindOf(row: Pick<DatasetRow, "kind">): DatasetKind {
  return row.kind === "panel" || row.kind === "sample" ? row.kind : "ohlcv";
}

/** "OHLCV bars, 1d", or "Generated sample, 1m": what the dataset holds and its bar size. */
export function datasetTitle(row: Pick<DatasetRow, "kind" | "interval">): string {
  const kind = kindOf(row);
  return `${kind === "sample" ? SAMPLE_LABEL : kind === "panel" ? "Panel" : "OHLCV bars"}, ${row.interval}`;
}

export const SAMPLE_LABEL = "Generated sample";
export const UNKNOWN_VENUE = "Unknown venue";

/** The symbols of the list that the dataset does not hold. */
export function missingOf(row: Pick<DatasetRow, "listed" | "symbols">): string[] {
  const held = new Set(row.symbols);
  return row.listed.filter((symbol) => !held.has(symbol));
}

/** "99 of 102": how many of the list the dataset holds. */
export function heldText(row: Pick<DatasetRow, "listed" | "symbols">): string {
  return `${formatCount(row.listed.length - missingOf(row).length)} of ${formatCount(row.listed.length)}`;
}

/** "Top 100, 3 added, 1 removed"; a market with fewer than 100 says "All 4". */
export function listSummary(market: Pick<MarketSymbols, "default_count" | "added" | "removed">): string {
  const parts = [market.default_count < 100 ? `All ${market.default_count}` : `Top ${market.default_count}`];
  if (market.added.length > 0) {
    parts.push(`${market.added.length} added`);
  }
  if (market.removed.length > 0) {
    parts.push(`${market.removed.length} removed`);
  }
  return parts.join(", ");
}

const venueText = (venue: DatasetVenue): string => `${venue.source} ${venue.market}`;

/** One broker's source markets read together: "dnse hose, hnx, upcom". */
function groupedVenues(venues: readonly DatasetVenue[]): string {
  const bySource = new Map<string, string[]>();
  for (const venue of venues) {
    bySource.set(venue.source, [...(bySource.get(venue.source) ?? []), venue.market]);
  }
  return [...bySource.entries()].map(([source, markets]) => `${source} ${markets.join(", ")}`).join(", ");
}

/** The venue of a row (Spec 16 section 18.12): a venue "binance spot-usdt"; a market its source markets ("dnse hose, hnx,
 * upcom"); a panel "Panel:" and its venues, or "Panel: 3 venues" above two; a sample "Generated sample"; none "Unknown
 * venue". */
export function venueLabel(row: Pick<DatasetRow, "kind" | "venues" | "source" | "market">): string {
  if (row.kind === "sample") {
    return SAMPLE_LABEL;
  }
  if (row.kind === "panel") {
    if (row.venues.length === 0) {
      return "Panel";
    }
    return row.venues.length > 2 ? `Panel: ${row.venues.length} venues` : `Panel: ${row.venues.map(venueText).join(", ")}`;
  }
  if (row.venues.length > 0) {
    return groupedVenues(row.venues);
  }
  return row.source && row.market ? `${row.source} ${row.market}` : UNKNOWN_VENUE;
}

/** The whole text of a venue label a panel shortens. */
export const venueFull = (row: Pick<DatasetRow, "kind" | "venues">): string | undefined =>
  row.kind === "panel" && row.venues.length > 0 ? row.venues.map(venueText).join(", ") : undefined;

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

/** Memory in MB, 1 MB being 1,000,000 bytes (Spec 27 section 12.4): "0.98 MB", "146 MB". */
export function formatMegabytes(bytes: number): string {
  const value = bytes / 1_000_000;
  const places = value === 0 || value >= 100 ? 0 : value >= 10 ? 1 : 2;
  return `${value.toLocaleString("en-US", { minimumFractionDigits: places, maximumFractionDigits: places })} MB`;
}

/** "2024-01-01 to 2024-06-30". */
export function formatRange(start: string | null, end: string | null): string {
  if (!start && !end) {
    return EMPTY;
  }
  return `${formatDate(start)} to ${formatDate(end)}`;
}
