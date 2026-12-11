import type { AccountFill, DoctorCheck, DriftReport, OpenOrder } from "../../design/contract/connectors";
import { EMPTY, formatCount, formatDecimalString, formatPercent } from "../shared/format";

// How an account reads: amounts as the venue sent them (a decimal string keeps its digits, only the
// thousands separators are added), the words for an order's status, and the drift with its reason.

export function amount(value: string | null | undefined, currency?: string): string {
  if (value === null || value === undefined) {
    return EMPTY;
  }
  return currency ? `${formatDecimalString(value)} ${currency}` : formatDecimalString(value);
}

export function sideWord(side: "BUY" | "SELL"): string {
  return side === "BUY" ? "Buy" : "Sell";
}

/** The venue's order status in words: NEW is an order waiting on the book. */
export function orderStatusWords(status: string): string {
  switch (status) {
    case "NEW":
      return "Open";
    case "PARTIALLY_FILLED":
      return "Partly filled";
    case "PENDING_CANCEL":
      return "Cancelling";
    default:
      return status.charAt(0) + status.slice(1).toLowerCase().replaceAll("_", " ");
  }
}

/** "0 of 0.00050": what has filled of what was asked. */
export function filledOf(order: Pick<OpenOrder, "filled_qty" | "qty">): string {
  return `${formatDecimalString(order.filled_qty)} of ${formatDecimalString(order.qty)}`;
}

export function feeText(fill: Pick<AccountFill, "fee" | "fee_currency">): string {
  return `${formatDecimalString(fill.fee)} ${fill.fee_currency}`;
}

const CHECK_LABEL: Record<string, string> = {
  auth: "Sign-in session",
  clock: "Clock",
  caps: "Limits",
  halt_file: "Halt file",
  venue: "Venue connection",
};

export function checkLabel(check: Pick<DoctorCheck, "name">): string {
  return CHECK_LABEL[check.name] ?? check.name;
}

export function failedChecks(checks: readonly DoctorCheck[]): number {
  return checks.filter((check) => !check.ok).length;
}

export function bps(value: number | null): string {
  return value === null ? EMPTY : `${new Intl.NumberFormat("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(value)} bps`;
}

export function fillRate(value: number | null): string {
  return value === null ? EMPTY : formatPercent(value, { decimals: 0 });
}

export function sentOf(drift: Pick<DriftReport, "sent" | "orders">): string {
  return `${formatCount(drift.sent)} of ${formatCount(drift.orders)}`;
}

/** Whether a drift value is missing: the screen then says why, under the dash. */
export function hasGap(drift: DriftReport): boolean {
  return drift.weighted_bps === null || drift.fill_rate === null;
}

export const DRIFT_WORDS: Record<DriftReport["alert"], string> = {
  ok: "Within range",
  alert: "Drifting",
  unknown: "Not computed",
};

