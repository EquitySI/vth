import type { SetupSpec } from "../../../api/alphas";

// The Period of the Setup tab: a few ranges that end on the data's last day, all the data, or the dates as typed. A range
// never starts before the first day the code's warmup leaves (`time.start`, the engine's); "All the data" leaves both
// dates to the engine, so a run at another bar starts where its own warmup allows.

export type PeriodKey = "30d" | "90d" | "180d" | "all" | "custom";

export const PERIODS: { value: PeriodKey; label: string }[] = [
  { value: "30d", label: "Last 30 days" },
  { value: "90d", label: "Last 90 days" },
  { value: "180d", label: "Last 180 days" },
  { value: "all", label: "All the data" },
  { value: "custom", label: "Custom" },
];

const DAYS: Partial<Record<PeriodKey, number>> = { "30d": 30, "90d": 90, "180d": 180 };
const DAY_MS = 86_400_000;

function dayOf(text: string | null): number {
  return text && /^\d{4}-\d{2}-\d{2}$/.test(text) ? Date.parse(`${text}T00:00:00Z`) : Number.NaN;
}

const dateText = (time: number) => new Date(time).toISOString().slice(0, 10);

/** The start and end a period sets; null for Custom, which keeps the dates as typed. */
export function periodRange(time: SetupSpec["time"], key: PeriodKey): { start: string; end: string } | null {
  if (key === "custom") {
    return null;
  }
  if (key === "all") {
    return { start: "", end: "" };
  }
  const last = time.end ?? time.data_end;
  const end = dayOf(last);
  if (last === null || Number.isNaN(end)) {
    return { start: "", end: "" };
  }
  const wanted = dateText(end - (DAYS[key] ?? 0) * DAY_MS);
  const first = time.start;
  return { start: first !== null && wanted < first ? first : wanted, end: last };
}

/** The period the dates are: the first range that sets them, else Custom. */
export function periodOf(time: SetupSpec["time"], start: string, end: string): PeriodKey {
  if ((start === "" && end === "") || (start === (time.start ?? "") && end === (time.end ?? ""))) {
    return "all";
  }
  const found = PERIODS.find(({ value }) => {
    const range = value === "all" || value === "custom" ? null : periodRange(time, value);
    return range !== null && range.start === start && range.end === end;
  });
  return found?.value ?? "custom";
}
