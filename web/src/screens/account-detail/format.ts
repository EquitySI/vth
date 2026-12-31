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

/** A price or a fee the venue gave none of says so; a dash would read as "nothing to pay". */
export const UNKNOWN = "unknown";

export function priceText(fill: Pick<AccountFill, "price">): string {
  return fill.price === null ? UNKNOWN : amount(fill.price);
}

export function feeText(fill: Pick<AccountFill, "fee" | "fee_currency">): string {
  return fill.fee === null ? UNKNOWN : `${formatDecimalString(fill.fee)} ${fill.fee_currency}`;
}

/** Under the fills, as the command line says it: some were taken from the order, and some have no price. */
export function fillNotes(fills: readonly Pick<AccountFill, "price" | "source">[]): string[] {
  return [
    ...(fills.some((fill) => fill.source === "order")
      ? ["From the order: the venue lists no executions, so the fill was taken from the order itself: its filled quantity at its average price."]
      : []),
    ...(fills.some((fill) => fill.price === null) ? ["Price unknown: the venue gave no price for that fill."] : []),
  ];
}

const CHECK_LABEL: Record<string, string> = {
  auth: "Sign-in session",
  clock: "Clock",
  caps: "Limits",
  halt_file: "Halt file",
  venue: "Venue connection",
};

/** The checks a health check runs, in their order, before the PC has named them. */
export const CHECK_NAMES: readonly string[] = Object.keys(CHECK_LABEL);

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

/** The sum of the positions' market values, exact: each value is a decimal string and the sum is one, never a float. Null
 * when the venue gave no value for one of them: a partial sum would read as the whole. */
export function marketValue(positions: readonly { market_value: string | null }[]): string | null {
  if (positions.some((position) => position.market_value === null)) {
    return null;
  }
  const parts = positions.map((position) => {
    const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec((position.market_value ?? "").trim());
    return match ? { negative: match[1] === "-", whole: match[2] ?? "0", fraction: match[3] ?? "" } : null;
  });
  const places = Math.max(0, ...parts.map((part) => part?.fraction.length ?? 0));
  let total = 0n;
  for (const part of parts) {
    if (part) {
      const scaled = BigInt(part.whole + part.fraction.padEnd(places, "0"));
      total += part.negative ? -scaled : scaled;
    }
  }
  const digits = (total < 0n ? -total : total).toString().padStart(places + 1, "0");
  const text = places === 0 ? digits : `${digits.slice(0, -places)}.${digits.slice(-places)}`;
  return total < 0n ? `-${text}` : text;
}
