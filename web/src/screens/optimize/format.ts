import type { GridParam, OptimizeState, Split } from "../../design/contract/optimize";
import type { Tone } from "../../design/primitives";
import { EMPTY, formatCount, formatDate, plural } from "../shared/format";
import { countOfRow } from "./grid";

// How an optimization reads: its parameters, its split and its state, in words.

export const STATE_WORD: Record<OptimizeState, string> = {
  running: "Running",
  succeeded: "Finished",
  failed: "Failed",
  cancelled: "Cancelled",
};

export const STATE_TONE: Record<OptimizeState, Tone> = {
  running: "info",
  succeeded: "success",
  failed: "danger",
  cancelled: "muted",
};

/** A value of a parameter as written: numbers as they are, true and false, text as it is. */
export function formatValue(value: unknown): string {
  if (typeof value === "number") {
    return String(value);
  }
  if (typeof value === "boolean") {
    return value ? "true" : "false";
  }
  return value === null || value === undefined ? EMPTY : String(value);
}

/** "lookback 24, trend_span 50": the parameters of one step. */
export function formatParams(params: Record<string, unknown> | null | undefined): string {
  const entries = Object.entries(params ?? {});
  return entries.length === 0 ? "none" : entries.map(([name, value]) => `${name} ${formatValue(value)}`).join(", ");
}

/** What one row of the grid searches: "12 to 48, step 12 (4 values)", "10, 20, 30", "fixed at 50". */
export function formatGridRow(row: GridParam): string {
  const count = countOfRow(row);
  if (row.mode === "fixed") {
    return `Fixed at ${formatValue(row.values[0])}`;
  }
  if (row.mode === "list") {
    return `${row.values.map(formatValue).join(", ")} (${plural(count, "value")})`;
  }
  const [from, to, step] = row.values;
  return `${formatValue(from)} to ${formatValue(to)}, step ${formatValue(step)} (${plural(count, "value")})`;
}

/** The split in a sentence: which bars the search sees and which bars check it. */
export function formatSplit(split: Split): string {
  if (split.mode === "off") {
    return "No split: every bar is used for the search (in-sample only)";
  }
  if (split.mode === "date") {
    return `Bars before ${typeof split.value === "string" ? formatDate(split.value) : EMPTY} search, the rest test`;
  }
  const share = typeof split.value === "number" ? split.value : 0.7;
  const train = Math.round(share * 100);
  return `The first ${train} % of the bars search, the last ${100 - train} % test`;
}

/** "22 of 60 combinations". */
export function formatProgress(done: number, total: number): string {
  return `${formatCount(done)} of ${plural(total, "combination")}`;
}

/** How much lower (or higher) the out-of-sample number is than the in-sample one: "-67 %". */
export function formatShift(train: number | null, test: number | null): string | null {
  if (train === null || test === null || train === 0) {
    return null;
  }
  const change = Math.round(((test - train) / Math.abs(train)) * 100);
  return `${change > 0 ? "+" : change < 0 ? "-" : ""}${Math.abs(change)}\u00a0%`;
}

/** "sharpe_ratio" as a label: "Sharpe ratio". */
export function humanize(key: string): string {
  const words = key.replace(/_/g, " ");
  return `${words.charAt(0).toUpperCase()}${words.slice(1)}`;
}

/** The values a parameter will take, for the line under its fields: "12, 24, 36, 48 (4 values)". */
export function formatValuesPreview(values: readonly unknown[]): string {
  const long = values.length > 8;
  const shown = values.slice(0, long ? 6 : 8).map(formatValue).join(", ");
  const rest = long ? `, ... ${formatValue(values[values.length - 1])}` : "";
  return `${shown}${rest} (${plural(values.length, "value")})`;
}

/** The rank in the chart's axis: "#12". A tick between two ranks says nothing. */
export function formatRank(t: number): string {
  return Number.isInteger(t) ? `#${t}` : "";
}

/** A name that may be longer than its column ("lookback_window_for_the_momentum_signal_in_bars"): it can break
 * after an underscore, so a line ends between words and not in the middle of one. */
export function softWrap(text: string): string {
  return text.replace(/_/g, "_\u200b");
}
