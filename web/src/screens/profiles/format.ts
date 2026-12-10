import type { ProfileRow } from "../../design/contract/profiles";
import { EMPTY } from "../shared/format";

// How the numbers of a profile read: a number and its unit stay on one line (a non-breaking space between them).

export const NBSP = " ";

/** 0.00001 and 100 and 3, never 1e-5 and never a trailing zero. */
export function formatPlain(value: number): string {
  if (!Number.isFinite(value)) {
    return EMPTY;
  }
  const text = Math.abs(value) !== 0 && Math.abs(value) < 0.0001 ? value.toFixed(10) : String(value);
  const trimmed = text.includes(".") ? text.replace(/0+$/, "").replace(/\.$/, "") : text;
  const [integer = "", fraction] = trimmed.split(".");
  const grouped = integer.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return fraction === undefined ? grouped : `${grouped}.${fraction}`;
}

/** Basis points as a share of the traded value: 10 bps is 0.10 %, 0.5 bps is 0.005 %. */
export function formatBpsAsPercent(bps: number): string {
  const percent = (bps / 100).toFixed(4);
  const [integer = "0", fraction = ""] = percent.split(".");
  const trimmed = fraction.replace(/0+$/, "").padEnd(2, "0");
  return `${integer}.${trimmed}${NBSP}%`;
}

export function formatBps(bps: number): string {
  return `${formatPlain(bps)}${NBSP}bps`;
}

/** "5 USDT", with the unit held to its number. */
export function withUnit(value: number, unit: string): string {
  return `${formatPlain(value)}${NBSP}${unit}`;
}

/** "3 problems": the line under the id of a profile whose file does not load. */
export function problemCount(row: Pick<ProfileRow, "problems">): string {
  const count = row.problems.length;
  return `${count} ${count === 1 ? "problem" : "problems"}`;
}
