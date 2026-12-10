import type { DatasetRow } from "../../design/contract/datasets";

// The start a download of a market's dataset asks for (Spec 16 section 18.12, Spec 27 section 15.4): `--start DAY`.

const DAY = /^\d{4}-\d{2}-\d{2}$/;
const DAY_MS = 86_400_000;

/** How far back a download starts when the person does not say: a year of daily bars is a few thousand rows a symbol, a
 * week of minute bars about ten thousand. */
export const DEFAULT_DAYS: Record<string, number> = { "1d": 3 * 365, "1m": 7 };

export function defaultStart(interval: DatasetRow["interval"], now: string): string {
  const days = DEFAULT_DAYS[interval] ?? DEFAULT_DAYS["1d"] ?? 365;
  return new Date(Date.parse(now) - days * DAY_MS).toISOString().slice(0, 10);
}

/** What is wrong with the start, before anything is sent; null when it can be sent. */
export function startError(text: string, now: string): string | null {
  const day = text.trim();
  if (day === "") {
    return "Write the first day as YYYY-MM-DD.";
  }
  if (!DAY.test(day) || Number.isNaN(Date.parse(day)) || new Date(Date.parse(day)).toISOString().slice(0, 10) !== day) {
    return "Write the day as YYYY-MM-DD.";
  }
  if (day > now.slice(0, 10)) {
    return "The start is in the future.";
  }
  return null;
}
