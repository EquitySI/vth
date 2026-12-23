import { formatDate } from "../shared/format";

// How the download screen words its dates.

/** A date never breaks at its hyphens: 2026-12-05 stays on one line (a non-breaking hyphen, U+2011). */
export function keepDates(text: string): string {
  return text.replace(/\b(\d{4})-(\d{2})-(\d{2})\b/g, "$1‑$2‑$3");
}

export function rangeLine(start: string, end: string): string {
  return keepDates(`${formatDate(start)} to ${formatDate(end)}`);
}
