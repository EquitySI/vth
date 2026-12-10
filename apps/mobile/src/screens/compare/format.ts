import type { CompareCurve } from "../../design/contract/compare";
import { LINE_DASHES, type LineDash, type SeriesColor } from "../../design/primitives";
import { EMPTY, formatCount, formatPercent, formatRatio } from "../shared/format";
import { formatReturn } from "../runs/format";

// How the compared runs read: which colour and pattern each line has, and the metrics as text.

const COLORS: readonly SeriesColor[] = ["s1", "s2", "s3", "s4", "s5", "s6"];

export function colorOf(slot: number): SeriesColor {
  return COLORS[slot % COLORS.length] ?? "s1";
}

export function dashOf(slot: number): LineDash {
  return LINE_DASHES[slot % LINE_DASHES.length] ?? "solid";
}

/** The pattern in words, so a line is told apart by more than its colour. */
export const DASH_WORD: Record<LineDash, string> = {
  solid: "solid line",
  dash: "dashed line",
  dot: "dotted line",
  dashdot: "dash-dot line",
  long: "long-dash line",
  fine: "fine-dash line",
};

export interface MetricRow {
  key: string;
  label: string;
  format: (metrics: Readonly<Record<string, number | null>>) => string;
}

const one =
  (key: string, format: (value: number | null) => string): MetricRow["format"] =>
  (metrics) =>
    format(metrics[key] ?? null);

/** The rows of the table under the key: what the metrics line of each run does not say (Spec 10 section 5). */
export const METRIC_ROWS: readonly MetricRow[] = [
  { key: "cagr", label: "CAGR", format: one("cagr", formatReturn) },
  { key: "sortino_ratio", label: "Sortino ratio", format: one("sortino_ratio", formatRatio) },
  { key: "calmar_ratio", label: "Calmar ratio", format: one("calmar_ratio", formatRatio) },
  { key: "annual_volatility", label: "Annual volatility", format: one("annual_volatility", (value) => formatPercent(value)) },
  { key: "trades", label: "Trades", format: one("trades", formatCount) },
];

/** Where a rebased curve ends: 1.18 means the run gained 18 %. */
export function endOf(curve: CompareCurve | null): number | null {
  const last = curve?.points[curve.points.length - 1];
  return last ? last.v : null;
}

export function formatRebased(value: number | null): string {
  return value === null ? EMPTY : value.toFixed(2);
}
