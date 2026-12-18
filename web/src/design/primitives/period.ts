import type { Period, QuickPeriod } from "../contract/researchHome";

// The time filter of the Research pages as pure functions: its address (`?period=30d`, `?period=custom&from=2026-11-12&to=2026-12-05`),
// the words for it, the window it covers and the check of a typed range. Days are UTC days `YYYY-MM-DD`; the mock clock gives "today".

export const DEFAULT_PERIOD: Period = { kind: "quick", id: "7d" };

export const QUICK_PERIODS: readonly { id: QuickPeriod; label: string; words: string; days: number | null }[] = [
  { id: "7d", label: "Last 7 days", words: "last 7 days", days: 7 },
  { id: "30d", label: "Last 30 days", words: "last 30 days", days: 30 },
  { id: "90d", label: "Last 90 days", words: "last 90 days", days: 90 },
  { id: "180d", label: "Last 180 days", words: "last 180 days", days: 180 },
  { id: "all", label: "All time", words: "all time", days: null },
];

export const DAY_MS = 24 * 60 * 60 * 1000;
const DAY_FORMAT = /^(\d{4})-(\d{2})-(\d{2})$/;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** The time of the start of a day, or null when the text is not a real day. */
export function dayStart(day: string): number | null {
  const found = DAY_FORMAT.exec(day);
  if (!found) {
    return null;
  }
  const [year, month, date] = [Number(found[1]), Number(found[2]), Number(found[3])];
  const time = Date.UTC(year, month - 1, date);
  const back = new Date(time);
  return back.getUTCFullYear() === year && back.getUTCMonth() === month - 1 && back.getUTCDate() === date ? time : null;
}

export function dayOf(time: number | Date): string {
  return new Date(time).toISOString().slice(0, 10);
}

export const addDays = (day: string, days: number): string => dayOf((dayStart(day) ?? 0) + days * DAY_MS);

/** "12 Nov 2026". */
export function dayWords(day: string): string {
  const found = DAY_FORMAT.exec(day);
  return found ? `${Number(found[3])} ${MONTHS[Number(found[2]) - 1] ?? ""} ${found[1]}` : day;
}

export function monthWords(year: number, month: number): string {
  return `${MONTHS[month] ?? ""} ${year}`;
}

/** The period of an address's query; a value that is not one reads as the default. */
export function periodOf(query: URLSearchParams): Period {
  const value = query.get("period");
  const quick = QUICK_PERIODS.find((entry) => entry.id === value);
  if (quick) {
    return { kind: "quick", id: quick.id };
  }
  if (value === "custom") {
    const from = query.get("from") ?? "";
    const to = query.get("to") ?? "";
    if (dayStart(from) !== null && dayStart(to) !== null && from <= to) {
      return { kind: "custom", from, to };
    }
  }
  return DEFAULT_PERIOD;
}

export const isDefaultPeriod = (period: Period): boolean => period.kind === "quick" && period.id === "7d";

/** The query a period writes: nothing for the default (it is what an address without it means). */
export function periodParams(period: Period): [string, string][] {
  if (period.kind === "custom") {
    return [
      ["period", "custom"],
      ["from", period.from],
      ["to", period.to],
    ];
  }
  return isDefaultPeriod(period) ? [] : [["period", period.id]];
}

/** An address with its period set (or taken off, for the default); every other part of it stays, except the `drop` keys (a
 * page number does not mean the same in another period). */
export function withPeriod(address: string, period: Period, drop: readonly string[] = []): string {
  const hash = address.indexOf("#");
  const fragment = hash === -1 ? "" : address.slice(hash);
  const body = hash === -1 ? address : address.slice(0, hash);
  const end = body.indexOf("?");
  const path = end === -1 ? body : body.slice(0, end);
  const query = new URLSearchParams(end === -1 ? "" : body.slice(end));
  for (const key of ["period", "from", "to", ...drop]) {
    query.delete(key);
  }
  for (const [key, value] of periodParams(period)) {
    query.set(key, value);
  }
  const text = query.toString();
  return `${path}${text ? `?${text}` : ""}${fragment}`;
}

/** The period an address carries, as written (the default when it has none). */
export function periodOfAddress(address: string): Period {
  const hash = address.indexOf("#");
  const body = hash === -1 ? address : address.slice(0, hash);
  const end = body.indexOf("?");
  return periodOf(new URLSearchParams(end === -1 ? "" : body.slice(end)));
}

export const samePeriod = (a: Period, b: Period): boolean =>
  a.kind === "quick" ? b.kind === "quick" && a.id === b.id : b.kind === "custom" && a.from === b.from && a.to === b.to;

/** "Last 7 days", "All time", "12 Nov 2026 - 16 Dec 2026": what the button shows. */
export function periodLabel(period: Period): string {
  if (period.kind === "quick") {
    return QUICK_PERIODS.find((entry) => entry.id === period.id)?.label ?? "";
  }
  return `${dayWords(period.from)} - ${dayWords(period.to)}`;
}

/** The same in a heading or a note: "last 7 days", "12 Nov 2026 - 16 Dec 2026". */
export function periodWords(period: Period): string {
  if (period.kind === "quick") {
    return QUICK_PERIODS.find((entry) => entry.id === period.id)?.words ?? "";
  }
  return `${dayWords(period.from)} - ${dayWords(period.to)}`;
}

/** What follows "in the" in a sentence: "last 7 days", "range 12 Nov 2026 - 16 Dec 2026". */
export function periodSentence(period: Period): string {
  return period.kind === "quick" ? periodWords(period) : `range ${periodWords(period)}`;
}

export interface PeriodWindow {
  /** The first instant inside it; null for all time. */
  from: number | null;
  /** The last instant inside it. */
  to: number;
}

/** The instants a period covers. A quick range counts back from `now`; a custom one holds its two days whole. */
export function periodWindow(period: Period, now: Date | number): PeriodWindow {
  const at = typeof now === "number" ? now : now.getTime();
  if (period.kind === "custom") {
    return { from: dayStart(period.from) ?? 0, to: (dayStart(period.to) ?? at) + DAY_MS - 1 };
  }
  const days = QUICK_PERIODS.find((entry) => entry.id === period.id)?.days ?? null;
  return { from: days === null ? null : at - days * DAY_MS, to: at };
}

export function inPeriod(period: Period, time: string | number, now: Date | number): boolean {
  const at = typeof time === "string" ? Date.parse(time) : time;
  const window = periodWindow(period, now);
  return at <= window.to && (window.from === null || at >= window.from);
}

/** The next wider range: 7 days, 30, 90, 180, all time; a custom range widens to the first quick range that holds it. */
export function widerPeriod(period: Period, now: Date | number): Period | null {
  const at = typeof now === "number" ? now : now.getTime();
  if (period.kind === "quick") {
    const next = QUICK_PERIODS[QUICK_PERIODS.findIndex((entry) => entry.id === period.id) + 1];
    return next ? { kind: "quick", id: next.id } : null;
  }
  const start = dayStart(period.from) ?? at;
  const next = QUICK_PERIODS.find((entry) => entry.days !== null && at - entry.days * DAY_MS <= start);
  return next ? { kind: "quick", id: next.id } : { kind: "quick", id: "all" };
}

// --- A typed range ------------------------------------------------------------------------------

export interface RangeLimits {
  /** The latest day that can be picked (the mock clock's today). */
  today: string;
  /** The day of the first run the app holds; a range cannot start before it. null: no limit. */
  earliest: string | null;
}

export interface RangeProblems {
  from: string | null;
  to: string | null;
}

/** What is wrong with a typed range, per field; both null when it can be applied. */
export function rangeProblems(from: string, to: string, limits: RangeLimits): RangeProblems {
  const problems: RangeProblems = { from: null, to: null };
  const start = dayStart(from);
  const end = dayStart(to);
  if (start === null) {
    problems.from = "Write From as YYYY-MM-DD, a real day.";
  }
  if (end === null) {
    problems.to = "Write To as YYYY-MM-DD, a real day.";
  }
  if (start !== null && limits.earliest !== null && from < limits.earliest) {
    problems.from = "From is before the first run. Pick a later day.";
  }
  if (start !== null && from > limits.today) {
    problems.from = "From is in the future. Pick a day up to today.";
  }
  if (end !== null && to > limits.today) {
    problems.to = "To is in the future. Pick a day up to today.";
  }
  if (start !== null && end !== null && to < from) {
    problems.to = "To is before From. Pick a later day.";
  }
  return problems;
}

// --- The month grid -----------------------------------------------------------------------------

/** The weeks of a month, Monday first, as days; a day outside the month is still given (the grid is whole weeks). */
export function monthWeeks(year: number, month: number): string[][] {
  const first = Date.UTC(year, month, 1);
  const offset = (new Date(first).getUTCDay() + 6) % 7;
  const total = Math.ceil((offset + new Date(Date.UTC(year, month + 1, 0)).getUTCDate()) / 7) * 7;
  const days = Array.from({ length: total }, (_, index) => dayOf(first + (index - offset) * DAY_MS));
  return Array.from({ length: total / 7 }, (_, week) => days.slice(week * 7, week * 7 + 7));
}

/** The month before or after (`by` is -1 or 1). */
export function shiftMonth(year: number, month: number, by: number): { year: number; month: number } {
  const date = new Date(Date.UTC(year, month + by, 1));
  return { year: date.getUTCFullYear(), month: date.getUTCMonth() };
}
