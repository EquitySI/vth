import type { Run, RunDetailView as RunDetailContent, SeriesPoint } from "../../design/contract/runs";
import type { ChartPoint } from "../../design/primitives";
import { EMPTY, formatDate, formatMoney, formatPercent } from "../shared/format";

// How a run's numbers and events read on the detail screen.

/** An axis value that stays short: 10,000, 1.2 M, 1.08 B. */
export function formatCompact(value: number): string {
  const abs = Math.abs(value);
  if (abs >= 1_000_000_000) {
    return `${(value / 1_000_000_000).toFixed(2)} B`;
  }
  if (abs >= 1_000_000) {
    return `${(value / 1_000_000).toFixed(1)} M`;
  }
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }).format(value);
}

/** A price or a quantity: more decimals for a small value. */
export function formatPrice(value: number | null): string {
  if (value === null) {
    return EMPTY;
  }
  const decimals = Math.abs(value) >= 100 ? 2 : Math.abs(value) >= 1 ? 3 : 5;
  return new Intl.NumberFormat("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals }).format(value);
}

export function formatQty(value: number): string {
  return new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 5 }).format(value);
}

/** "lookback 24, trend_span 50" */
export function paramsText(params: Record<string, unknown> | null | undefined): string {
  const entries = Object.entries(params ?? {});
  return entries.length === 0 ? "none" : entries.map(([key, value]) => `${key} ${Array.isArray(value) ? value.join(" to ") : String(value)}`).join(", ");
}

/** "sharpe_ratio" reads "Sharpe ratio". */
export function humanize(key: string): string {
  const words = key.replace(/_/g, " ");
  return `${words.charAt(0).toUpperCase()}${words.slice(1)}`;
}

function numberOf(value: unknown): number {
  return typeof value === "number" ? value : Number(value);
}

/** One line for an event of the engine, in words. */
export function describeEvent(event: { kind: string; detail: Record<string, unknown> }): string {
  const { kind, detail } = event;
  if (typeof detail.message === "string") {
    return detail.message;
  }
  if (kind === "ROLL") {
    const qty = numberOf(detail.qty);
    return `Rolled ${String(detail.from)} to ${String(detail.to)}: ${Math.abs(qty)} ${Math.abs(qty) === 1 ? "lot" : "lots"} ${qty < 0 ? "short" : "long"}`;
  }
  if (kind === "SHORTFALL") {
    return `Margin shortfall: equity ${formatMoney(numberOf(detail.equity))} is below the ${formatMoney(numberOf(detail.required))} required, so nothing opens until it is cured`;
  }
  const rest = Object.entries(detail).map(([key, value]) => `${key} ${String(value)}`);
  return rest.length === 0 ? humanize(kind.toLowerCase()) : `${humanize(kind.toLowerCase())}: ${rest.join(", ")}`;
}

function configOf(run: Run): Record<string, unknown> {
  const config = run.request.config;
  return typeof config === "object" && config !== null ? (config as Record<string, unknown>) : {};
}

/** "2024-01-01 to 2024-03-03": the request's period, else the curve's. A book's is always the curve's: its legs set it. */
export function periodOf(data: RunDetailContent): string {
  const config = data.book ? {} : configOf(data.run);
  const start = typeof config.start === "string" ? config.start : data.equity?.[0]?.t;
  const last = data.equity?.[data.equity.length - 1];
  const end = typeof config.end === "string" ? config.end : (last?.t_last ?? last?.t);
  if (!start || !end) {
    return EMPTY;
  }
  return `${formatDate(start)} to ${formatDate(end)}`;
}

export function configValue(run: Run, key: string): string {
  const value = configOf(run)[key];
  return value === undefined || value === null ? EMPTY : String(value);
}

/** The words a screen reader gets for a chart (Spec 30 section 6.10.4). */
export function equityLabel(name: string, series: readonly SeriesPoint[], lowest: number | null, format: (v: number) => string): string {
  const first = series[0];
  const last = series[series.length - 1];
  if (!first || !last) {
    return `${name}: no points`;
  }
  const dd = lowest === null ? "" : `, lowest drawdown ${formatPercent(lowest, { decimals: 1 })}`;
  return `${name} from ${formatDate(first.t)} to ${formatDate(last.t_last ?? last.t)}, start ${format(first.v)}, end ${format(last.v)}${dd}`;
}

/** The points of a chart, with what a thinned point stands for. */
export function pointsFor(series: readonly SeriesPoint[]): ChartPoint[] {
  return series.map((point) => ({
    t: Date.parse(point.t),
    v: point.v,
    ...(point.bars === undefined ? {} : { bars: point.bars, last: Date.parse(point.t_last ?? point.t) }),
  }));
}
