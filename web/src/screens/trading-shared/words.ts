import type { Decimal } from "../../design/contract/common";
import type { LogKind, TradingAccount } from "../../design/contract/trading";
import { sumByCurrency } from "../../api/trading";
import { EMPTY, formatDecimalString } from "../shared/format";

export const amount = (value: Decimal | null): string => formatDecimalString(value);

/** What a profit, a mark per symbol or a total across accounts reads: no command gives it (Spec 16 section 18.42). */
export const NOT_YET = "Not available yet";
export const NOT_YET_WHY = "No command of the PC gives this figure yet.";

export const withCurrency = (value: Decimal | null, currency: string | null): string =>
  value === null ? EMPTY : `${formatDecimalString(value)}${currency ? ` ${currency}` : ""}`;

export const sideWord = (side: "BUY" | "SELL"): string => (side === "BUY" ? "Buy" : "Sell");

export const KIND_WORD: Record<LogKind, string> = {
  sent: "Order sent",
  dry_run: "Dry run",
  refused: "Refused",
  cancel: "Cancel",
  halt: "Halt",
  resume: "Resume",
  switch: "Version switch",
  sign_in: "Sign-in",
};

/** The sum of decimal strings, one figure for each currency ("529.32 USDT · 120,000,000 VND"): exact, and money of two
 * currencies is never added. A row with no value or no currency adds nothing; with none left the figure is a dash. */
export function sums<T>(rows: readonly T[], value: (row: T) => Decimal | null, currency: (row: T) => string | null): string {
  const totals = sumByCurrency(rows, value, currency);
  return totals.length === 0 ? EMPTY : totals.map(({ currency: unit, total }) => `${formatDecimalString(total)} ${unit}`).join(" · ");
}

export const accountOptions = (accounts: readonly TradingAccount[]) => [
  { value: "", label: "All accounts" },
  ...accounts.map((account) => ({ value: account.key, label: account.key, hint: account.environment === "LIVE" ? "Live" : "Sandbox" })),
];
