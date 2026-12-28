import type { Decimal } from "../../design/contract/common";
import { EMPTY, formatDecimalString } from "../shared/format";

export const amount = (value: Decimal | null): string => formatDecimalString(value);

/** What a profit, a mark per symbol or a total across accounts reads: no command gives it (Spec 16 section 18.42). */
export const NOT_YET = "Not available yet";
export const NOT_YET_WHY = "No command of the PC gives this figure yet.";

export const withCurrency = (value: Decimal | null, currency: string | null): string =>
  value === null ? EMPTY : `${formatDecimalString(value)}${currency ? ` ${currency}` : ""}`;

export const sideWord = (side: "BUY" | "SELL"): string => (side === "BUY" ? "Buy" : "Sell");
