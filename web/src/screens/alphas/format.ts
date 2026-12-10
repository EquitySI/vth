import type { AlphaParam, LibraryRow, MetricMap } from "../../design/contract/alphas";
import type { Tone } from "../../design/primitives";
import { EMPTY, formatCount, formatPercent, formatRatio } from "../shared/format";
import { signTone } from "../runs/format";

// The words and numbers of the alpha screens, shared by the library, the detail, the pool and the studio.
// A metric the engine could not compute is null and shows as a dash, never as 0.

export { signTone };

export const METRIC_LABEL: Record<string, string> = {
  sharpe_ratio: "Sharpe",
  total_return: "Total return",
  cagr: "CAGR",
  max_drawdown: "Max drawdown",
  turnover: "Turnover",
  trades: "Trades",
};

export function metric(metrics: MetricMap | null | undefined, key: string): number | null {
  const value = metrics?.[key];
  return typeof value === "number" ? value : null;
}

/** A gain has a plus sign: the sign is in the text as well as in the colour. */
export function formatReturn(value: number | null): string {
  return formatPercent(value, { sign: true });
}

export function formatSharpe(value: number | null): string {
  return value === null ? EMPTY : formatRatio(value);
}

export function formatTurnover(value: number | null): string {
  return value === null ? EMPTY : `${formatRatio(value)}${" "}x`;
}

export function formatTrades(value: number | null): string {
  return formatCount(value);
}

/** The value of a parameter as Python writes it: a string in quotes, a float with its point. */
export function formatDefault(param: Pick<AlphaParam, "type" | "default">): string {
  const value = param.default;
  if (typeof value === "string") {
    return `"${value}"`;
  }
  if (typeof value === "boolean") {
    return value ? "True" : "False";
  }
  return param.type === "float" && typeof value === "number" && Number.isInteger(value) ? value.toFixed(1) : String(value);
}

/** "lookback 24, trend_span 50": what an alpha can be tuned by, at a glance. */
export function paramsLine(params: readonly AlphaParam[]): string {
  return params.length === 0 ? "No parameters" : params.map((param) => `${param.name} ${formatDefault(param)}`).join(", ");
}

/** The app shows the file name only, never the path (Spec 30 section 6.10.6). */
export function fileName(path: string | null | undefined): string {
  if (!path) {
    return EMPTY;
  }
  const parts = path.split("/");
  return parts[parts.length - 1] ?? path;
}

export function sharpeTone(value: number | null): Tone {
  return signTone(value);
}

export function hasBacktest(row: Pick<LibraryRow, "metrics">): boolean {
  return row.metrics !== null;
}
