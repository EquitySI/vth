import type { Decimal } from "../../design/contract/common";
import type { AccountDay, UnknownFigures } from "../../design/contract/connectors";
import type { TradingAccount } from "../../design/contract/trading";
import { sumByCurrency, sumDecimals } from "../../api/trading";
import { EMPTY, formatClock, formatDecimalString } from "../shared/format";

export const amount = (value: Decimal | null): string => formatDecimalString(value);

export const withCurrency = (value: Decimal | null, currency: string | null): string =>
  value === null ? EMPTY : `${formatDecimalString(value)}${currency ? ` ${currency}` : ""}`;

export const sideWord = (side: "BUY" | "SELL"): string => (side === "BUY" ? "Buy" : "Sell");

/** The sum of decimal strings, one figure for each currency ("529.32 USDT · 120,000,000 VND"): exact, and money of two
 * currencies is never added. A row with no value or no currency adds nothing; with none left the figure is a dash. */
export function sums<T>(rows: readonly T[], value: (row: T) => Decimal | null, currency: (row: T) => string | null): string {
  const totals = sumByCurrency(rows, value, currency);
  return totals.length === 0 ? EMPTY : totals.map(({ currency: unit, total }) => `${formatDecimalString(total)} ${unit}`).join(" · ");
}

// -- profit and loss (Spec 33 section 10.3) ---------------------------------------------------------------------------

/** An older vth, or a paired computer that may not ask for the day: the answer has no such field. */
export const NOT_GIVEN = "The PC did not give this figure";
/** The average price of a venue that gives no cost. */
export const NO_AVERAGE = "Not given by the venue";
/** A total over accounts of which one was not read: what that one holds is not known. */
export const NOT_ALL_READ = "Not all accounts could be read";

/** The reasons of Spec 33 section 10.3, and `not_read`, the page's own for an account that gave no answer. */
const REASONS = new Map([
  ["no_mark", "The venue gave no price"],
  ["bad_mark", "The venue gave a price that cannot be used"],
  ["stale_mark", "The price is too old"],
  ["no_average_price", "The venue gives no average price"],
  ["other_value", "The venue's value is not quantity times price"],
  ["fills_not_complete", "Not every fill of the day is known"],
  ["older_position", "The cost of a position from an earlier day is not known"],
  ["open_at_day_start", "It was already held when the day began, and the price of that moment is not known"],
  ["fee_in_asset", "A fee was paid in the asset itself"],
  ["other_currency", "An amount is in another currency than the account's"],
  ["moving", "New fills came while the account was read"],
  ["not_read", "The account was not read"],
  ["different_venues", "The accounts are of more than one venue, so there is no one price"],
]);

/** Why a figure is null, in words. */
export const reasonWords = (code: string | null | undefined): string => REASONS.get(code ?? "") ?? NOT_GIVEN;

const LOSS = /^-[\d.]*[1-9]/;
const NOTHING = /^-?[0.]+$/;

/** A profit with its sign always there: "+500", "-20.5", "0". */
export function signed(value: Decimal): string {
  return NOTHING.test(value) ? "0" : `${LOSS.test(value) ? "" : "+"}${formatDecimalString(value)}`;
}

/** The tone of a gain and of a loss; zero has neither. */
export const pnlTone = (value: Decimal): "success" | "danger" | undefined => (NOTHING.test(value) ? undefined : LOSS.test(value) ? "danger" : "success");

/** What the hint of a day figure says: the day with its zone, and that fees are not taken off when they are not. */
export const dayLines = (day: AccountDay | null | undefined): string[] =>
  day ? [`Trading day ${day.date}, ${day.timezone}`, ...(day.fees_included === false ? ["Before fees"] : [])] : [];

/** What the hint of a mark says: when it was read, or why there is none. An older vth gives no time. */
export function markLines(mark: { market_price?: Decimal | null | undefined; mark_at?: string | null | undefined; unknown?: UnknownFigures | undefined }): string[] {
  if (mark.mark_at) {
    return [`Read at ${formatClock(mark.mark_at)} UTC`];
  }
  const why = mark.unknown?.mark_at;
  return why !== undefined || mark.market_price == null ? [reasonWords(why)] : [];
}

export interface CurrencySum {
  currency: string;
  /** Null when a part is null: never a partial sum. */
  total: Decimal | null;
  /** The reason of the first null part, as the PC names it. */
  why?: string | undefined;
}

export interface Part {
  value: Decimal | null | undefined;
  why?: string | undefined;
}

/** One exact sum for each currency, of all its parts or null (`PNL-R6`). */
export function wholeSums<T>(rows: readonly T[], part: (row: T) => Part, currency: (row: T) => string | null): CurrencySum[] {
  const groups = new Map<string, Part[]>();
  for (const row of rows) {
    const unit = currency(row) ?? "";
    groups.set(unit, [...(groups.get(unit) ?? []), part(row)]);
  }
  return [...groups].map(([unit, parts]) => {
    const missing = parts.find(({ value }) => value == null);
    return missing ? { currency: unit, total: null, why: missing.why } : { currency: unit, total: trimmed(sumDecimals(parts.map(({ value }) => value ?? "0"))) };
  });
}

/** Without the zeros at the end that a sum of "0.5" and "0.5" has. */
const trimmed = (value: Decimal): Decimal => (value.includes(".") ? value.replace(/\.?0+$/, "") : value);

const sumText = ({ total, currency }: CurrencySum, write: (value: Decimal) => string): string => `${total === null ? EMPTY : write(total)}${currency ? ` ${currency}` : ""}`;

/** The sums side by side: "+500 USDT · - VND". The reasons of the dashes are `sumReason`. */
export const sumsText = (totals: readonly CurrencySum[], write: (value: Decimal) => string): string =>
  totals.length === 0 ? EMPTY : totals.map((sum) => sumText(sum, write)).join(" · ");

/** Why the first sum without a figure has none; undefined when every sum has one. */
export function sumReason(totals: readonly CurrencySum[]): string | undefined {
  const missing = totals.find((sum) => sum.total === null);
  return missing ? reasonWords(missing.why) : undefined;
}

/** Whether a total over these accounts can be shown: every one of them has said what it holds. An account that was not
 * asked, or whose read failed, may hold anything. */
export function answered(accounts: readonly TradingAccount[]): "all" | "reading" | "missing" {
  const silent = accounts.filter((account) => account.positions === null);
  return silent.length === 0 ? "all" : silent.every((account) => account.read === "reading") ? "reading" : "missing";
}
