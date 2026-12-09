import type { ScheduleTrigger } from "../../api/schedules-types";

// The times of a schedule as the tab and the details show them (Spec 32 section 12.4): in the browser's zone, or in the
// zone of a trigger.

/** The browser's IANA zone. */
export function browserTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

function partsInZone(date: Date, timeZone: string) {
  const fmt = new Intl.DateTimeFormat("en-US", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  });
  const parts = fmt.formatToParts(date);
  const value = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  return {
    year: value("year"),
    month: value("month"),
    day: value("day"),
    hour: value("hour"),
    minute: value("minute"),
    second: value("second"),
  };
}

const pad = (n: number) => String(n).padStart(2, "0");

/** A UTC instant as `YYYY-MM-DD HH:mm` in the browser's zone. */
export function formatLocalTime(iso: string | null, withSeconds = false): string {
  if (!iso) return "-";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "-";
  const text = `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
  return withSeconds ? `${text}:${pad(date.getSeconds())}` : text;
}

/** A UTC instant as `YYYY-MM-DD HH:mm` in a chosen IANA zone. */
export function formatInZone(iso: string | null, timeZone?: string): string {
  if (!iso) return "-";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "-";
  if (!timeZone) return formatLocalTime(iso);
  try {
    const p = partsInZone(date, timeZone);
    return `${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute}`;
  } catch {
    return formatLocalTime(iso);
  }
}

/** The zone used to show the times of a trigger. Intervals have no zone. */
export function triggerZone(trigger: ScheduleTrigger): string {
  return trigger.kind === "interval" ? browserTimeZone() : trigger.timezone;
}

/** Minutes as the compact duration the commands accept (`30m`, `2h`, `1d`). */
export function formatMinutes(minutes: number): string {
  if (minutes > 0 && minutes % 1440 === 0) return `${minutes / 1440}d`;
  if (minutes > 0 && minutes % 60 === 0) return `${minutes / 60}h`;
  return `${minutes}m`;
}
