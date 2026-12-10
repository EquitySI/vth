import type { DatasetRow } from "../../design/contract/datasets";
import { venueLabel } from "../datasets/format";
import { EMPTY, formatDateTime, formatPercent } from "../shared/format";

/** What the header names (Spec 16 section 18.13): the venue and the bar size, "binance spot-usdt, 60m"; a dataset of no
 * venue says "Unknown venue", a panel "Panel", a sample "Generated sample". */
export function datasetTitle(dataset: Pick<DatasetRow, "kind" | "venues" | "source" | "market" | "interval">): string {
  return `${venueLabel(dataset)}, ${dataset.interval}`;
}

// How the figures of a dataset's rows and statistics read. A bar's price keeps the digits the file
// has, up to four decimals; nothing is rounded to look tidier.

export function formatFigure(value: number | string | null | undefined): string {
  if (value === null || value === undefined) {
    return EMPTY;
  }
  if (typeof value === "string") {
    return value;
  }
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: 4 }).format(value);
}

/** A cell of a result: a time as 2024-01-01 01:00, a number with its digits, a null as a dash. A count
 * (an Int column) has no decimals. */
export function formatCell(value: string | number | boolean | null, dtype: string): string {
  if (value === null) {
    return EMPTY;
  }
  if ((dtype.startsWith("Date") || dtype.startsWith("TIMESTAMP")) && typeof value === "string") {
    return formatDateTime(value);
  }
  if (typeof value === "number") {
    const decimals = /^(U?Int|BIGINT)/.test(dtype) ? 0 : 2;
    return new Intl.NumberFormat("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: 6 }).format(value);
  }
  return String(value);
}

/** 3600 is "1 h", 28800 is "8 h", 90000 is "1 d 1 h". */
export function formatGap(seconds: number): string {
  if (seconds < 60) {
    return `${seconds} s`;
  }
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) {
    return `${minutes} min`;
  }
  const hours = Math.floor(minutes / 60);
  if (hours < 24) {
    return minutes % 60 === 0 ? `${hours} h` : `${hours} h ${minutes % 60} min`;
  }
  const days = Math.floor(hours / 24);
  return hours % 24 === 0 ? `${days} d` : `${days} d ${hours % 24} h`;
}

export function formatReturn(value: number | null): string {
  return formatPercent(value, { sign: true });
}
