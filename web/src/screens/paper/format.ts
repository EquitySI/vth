import type { ControlState, PaperEvent, PaperPosition, PaperTable, PaperView, PendingControl } from "../../design/contract/paper";
import { EMPTY, formatDateTime } from "../shared/format";

// How Paper reads: numbers with the digits a price needs, the rows of a columnar table, and what is
// new since the last poll. Pure functions, tested in format.test.ts.

const NBSP = "\u00a0";

function grouped(value: number, min: number, max: number): string {
  return new Intl.NumberFormat("en-US", { minimumFractionDigits: min, maximumFractionDigits: max }).format(value);
}

/** A quantity: up to 8 decimals, no trailing zeros. */
export function formatQty(value: number | null | undefined): string {
  return value === null || value === undefined ? EMPTY : grouped(value, 0, 8);
}

/** A price: cents above 1, more digits below it, so 0.0291 never shows as 0.03. */
export function formatPrice(value: number | null | undefined): string {
  if (value === null || value === undefined) {
    return EMPTY;
  }
  return Math.abs(value) < 1 ? grouped(value, 4, 6) : grouped(value, 2, 2);
}

/** Money to the cent, or a dash. `sign` puts + on a gain. */
export function formatAmount(value: number | null | undefined, options: { sign?: boolean } = {}): string {
  if (value === null || value === undefined) {
    return EMPTY;
  }
  return `${options.sign && value > 0 ? "+" : ""}${grouped(value, 2, 2)}`;
}

/** A fraction as a percentage with its sign: 0.0214 is +2.14 %, -0.1709 is -17.09 %. */
export function formatSigned(value: number | null | undefined, decimals = 2): string {
  if (value === null || value === undefined) {
    return EMPTY;
  }
  const text = grouped(value * 100, decimals, decimals);
  return `${value > 0 ? "+" : ""}${text}${NBSP}%`;
}

/** Mark price of a position: its value over its quantity. */
export function markPrice(position: PaperPosition): number | null {
  return position.market_value === null || position.qty === 0 ? null : position.market_value / position.qty;
}

/** Unrealized P&L: what it is worth minus what it cost. */
export function unrealized(position: PaperPosition): number | null {
  return position.market_value === null ? null : position.market_value - position.qty * position.avg_price;
}

export function investedValue(positions: readonly PaperPosition[]): number {
  return positions.reduce((sum, position) => sum + (position.market_value ?? 0), 0);
}

export type Row = Record<string, string | number | null>;

/** The rows of a columnar table, newest first (the CLI sends oldest first). */
export function tableRows(table: PaperTable | null): Row[] {
  if (!table) {
    return [];
  }
  const names = Object.keys(table.columns);
  const length = Math.max(0, ...names.map((name) => table.columns[name]?.length ?? 0));
  const rows: Row[] = [];
  for (let index = length - 1; index >= 0; index -= 1) {
    const row: Row = {};
    for (const name of names) {
      row[name] = table.columns[name]?.[index] ?? null;
    }
    rows.push(row);
  }
  return rows;
}

export function text(row: Row, key: string): string {
  const value = row[key];
  return value === null || value === undefined ? EMPTY : String(value);
}

export function numeric(row: Row, key: string): number | null {
  const value = row[key];
  return typeof value === "number" ? value : null;
}

/** The points of the equity chart. */
export function equityPoints(table: PaperTable | null): { t: number; v: number }[] {
  if (!table) {
    return [];
  }
  const times = table.columns["datetime"] ?? [];
  const values = table.columns["equity"] ?? [];
  const points: { t: number; v: number }[] = [];
  values.forEach((value, index) => {
    const time = times[index];
    if (typeof value === "number" && typeof time === "string") {
      points.push({ t: Date.parse(time), v: value });
    }
  });
  return points;
}

/** The change over the chart: last point against the first, as a fraction. */
export function equityChange(points: readonly { v: number }[]): number | null {
  const first = points[0];
  const last = points[points.length - 1];
  return first && last && first.v !== 0 ? last.v / first.v - 1 : null;
}

export function eventKey(event: PaperEvent): string {
  return `${event.at}|${event.code}`;
}

/** The details of an event as one line: `symbol XRPUSDT, limit 2,000`. The type repeats the code, so it is left out. */
export function describeEvent(event: PaperEvent): string {
  const parts = Object.entries(event.details)
    .filter(([key]) => key !== "type")
    .map(([key, value]) => `${key.replaceAll("_", " ")} ${typeof value === "number" ? grouped(value, 0, 8) : String(value)}`);
  return parts.length > 0 ? parts.join(", ") : EMPTY;
}

export interface Fresh {
  /** `fill_id`s that arrived since the last poll. */
  fills: string[];
  /** `eventKey`s of the events that arrived since the last poll. */
  events: string[];
}

export const NO_FRESH: Fresh = { fills: [], events: [] };

/** What is new in `next` since `previous`: events not seen before, and fills past the newest one seen
 * (ids grow with the fills, so "Show more" rows, which are older, are never marked). */
export function diffFresh(previous: PaperView | null, next: PaperView): Fresh {
  if (!previous) {
    return NO_FRESH;
  }
  const seen = new Set(previous.status.events.map(eventKey));
  const events = next.status.events.map(eventKey).filter((key) => !seen.has(key));
  let fills: string[] = [];
  if (previous.table?.name === "fills" && next.table?.name === "fills") {
    const before = previous.table.columns["fill_id"] ?? [];
    const newest = String(before[before.length - 1] ?? "");
    fills = (next.table.columns["fill_id"] ?? []).map(String).filter((id) => id > newest);
  }
  return { fills, events };
}

/** The length of a bar in ms: "1m" is one minute. */
export function barLength(interval: string): number {
  const match = /^(\d+)([mhd])$/.exec(interval);
  if (!match) {
    return 3_600_000;
  }
  const unit = { m: 60_000, h: 3_600_000, d: 86_400_000 }[match[2] as "m" | "h" | "d"];
  return Number(match[1]) * unit;
}

export type Phase = "running" | "paused" | "stopped" | "pausing" | "resuming" | "stopping";

/** The state the person sees: a sent control not yet seen in the status shows as its -ing word. */
export function phaseOf(control: ControlState, pending: PendingControl | null): Phase {
  switch (pending) {
    case "pause":
      return "pausing";
    case "resume":
      return "resuming";
    case "stop":
    case "stop_flatten":
      return "stopping";
    default:
      return control;
  }
}

export function startedText(iso: string): string {
  return `${formatDateTime(iso)} UTC`;
}
