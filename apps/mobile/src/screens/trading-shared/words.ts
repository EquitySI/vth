import type { Decimal } from "../../design/contract/common";
import type { AccountRow } from "../../design/contract/connectors";
import { EMPTY, formatCount, formatDecimalString } from "../shared/format";

// The words and the sums of the live trading views. Money is a decimal string and stays one: it is shown as given,
// and added exactly (never as a float, never across two currencies).

export const withCurrency = (value: Decimal | null, currency: string | null): string =>
  value === null ? EMPTY : `${formatDecimalString(value)}${currency ? ` ${currency}` : ""}`;

/** "Order 500 USDT" and "Day 5,000 USDT, 20 orders": the two lines of an account's limits. */
export function limitLines(account: Pick<AccountRow, "caps_currency" | "max_order_value" | "max_notional_per_day" | "max_orders_per_day">): string[] {
  const { caps_currency: currency } = account;
  if (account.max_order_value === null && account.max_notional_per_day === null && account.max_orders_per_day === null) {
    return ["No limits set"];
  }
  const day = [
    account.max_notional_per_day === null ? null : withCurrency(account.max_notional_per_day, currency),
    account.max_orders_per_day === null ? null : `${formatCount(account.max_orders_per_day)} orders`,
  ].filter((part): part is string => part !== null);
  return [
    account.max_order_value === null ? "No order limit" : `Order ${withCurrency(account.max_order_value, currency)}`,
    day.length === 0 ? "No daily limit" : `Day ${day.join(", ")}`,
  ];
}

/** What an account does, as a badge or a dot says it. */
export const ACCOUNT_STATUS = {
  live: { label: "Trading", tone: "success", dot: true },
  ready: { label: "Ready", tone: "info", dot: true },
  halted: { label: "Halted", tone: "danger", dot: false },
  needs_auth: { label: "Needs authorization", tone: "warning", dot: false },
} as const;

export const sideWord = (side: "BUY" | "SELL"): string => (side === "BUY" ? "Buy" : "Sell");

const DECIMAL = /^(-?)(\d+)(?:\.(\d+))?$/;

interface Parsed {
  /** The value times 10 to the power of `scale`. */
  units: bigint;
  scale: number;
}

function parseDecimal(text: string): Parsed | null {
  const match = DECIMAL.exec(text);
  if (!match) {
    return null;
  }
  const [, sign, whole = "0", fraction = ""] = match;
  const units = BigInt(`${whole}${fraction}`);
  return { units: sign === "-" ? -units : units, scale: fraction.length };
}

function formatUnits(units: bigint, scale: number): string {
  const negative = units < 0n;
  const digits = (negative ? -units : units).toString().padStart(scale + 1, "0");
  const text = scale === 0 ? digits : `${digits.slice(0, -scale)}.${digits.slice(-scale)}`;
  return negative ? `-${text}` : text;
}

/** The sum of decimal strings, exact, with the largest scale of its inputs: `["0.1", "0.2"]` is `"0.3"`. A value that is
 * not a plain decimal makes the sum null: money is never guessed. */
export function sumDecimals(values: readonly string[]): string | null {
  const parsed = values.map(parseDecimal);
  if (parsed.some((value) => value === null)) {
    return null;
  }
  const numbers = parsed as Parsed[];
  const scale = Math.max(0, ...numbers.map((value) => value.scale));
  return formatUnits(
    numbers.reduce((sum, value) => sum + value.units * 10n ** BigInt(scale - value.scale), 0n),
    scale,
  );
}

/** One exact sum for each currency, in the order the currencies first appear: "529.32 USDT · 120,000,000 VND". A row
 * with no value or no currency adds nothing, and two currencies are never added. "-" when nothing is known. */
export function sums<T>(rows: readonly T[], value: (row: T) => Decimal | null, currency: (row: T) => string | null): string {
  const groups = new Map<string, string[]>();
  for (const row of rows) {
    const amount = value(row);
    const unit = currency(row);
    if (amount !== null && unit !== null) {
      groups.set(unit, [...(groups.get(unit) ?? []), amount]);
    }
  }
  const parts = [...groups].flatMap(([unit, amounts]) => {
    const total = sumDecimals(amounts);
    return total === null ? [] : [`${formatDecimalString(total)} ${unit}`];
  });
  return parts.length === 0 ? EMPTY : parts.join(" · ");
}
