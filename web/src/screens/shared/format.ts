// How numbers, money and times read, in one place (Spec 30 section 6.9). All in English and in UTC, so
// a screenshot never depends on the machine; the port swaps the locale and the zone for the person's.

const NBSP = " ";

function grouped(value: number, decimals: number): string {
  return new Intl.NumberFormat("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(value);
}

/** null shows as a dash, never as 0 (Spec 16 section 18.19). */
export const EMPTY = "-";

export function formatCount(value: number | null | undefined): string {
  return value === null || value === undefined ? EMPTY : grouped(value, 0);
}

export function formatRatio(value: number | null | undefined): string {
  return value === null || value === undefined ? EMPTY : grouped(value, 2);
}

/** A fraction as a percentage: 0.1834 is 18.34 %. `sign` puts + on a gain. */
export function formatPercent(value: number | null | undefined, options: { sign?: boolean; decimals?: number } = {}): string {
  if (value === null || value === undefined) {
    return EMPTY;
  }
  const text = grouped(value * 100, options.decimals ?? 2);
  return `${options.sign && value > 0 ? "+" : ""}${text}${NBSP}%`;
}

/** Money as the engine sends it (a decimal string keeps its digits) or as a number: two decimals. */
export function formatMoney(value: number | string | null | undefined, currency?: string): string {
  if (value === null || value === undefined) {
    return EMPTY;
  }
  const number = typeof value === "number" ? value : Number(value);
  if (Number.isNaN(number)) {
    return String(value);
  }
  const text = grouped(number, Math.abs(number) >= 1_000_000 ? 0 : 2);
  return currency ? `${text}${NBSP}${currency}` : text;
}

/** A decimal string as given: no rounding, only thousands separators on the integer part. */
export function formatDecimalString(value: string | null | undefined): string {
  if (value === null || value === undefined) {
    return EMPTY;
  }
  const [integer = "", fraction] = value.split(".");
  const sign = integer.startsWith("-") ? "-" : "";
  const digits = integer.replace("-", "");
  const withCommas = digits.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${sign}${withCommas}${fraction === undefined ? "" : `.${fraction}`}`;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function parts(iso: string): { y: number; mo: number; d: number; h: number; mi: number; s: number } {
  const date = new Date(iso);
  return {
    y: date.getUTCFullYear(),
    mo: date.getUTCMonth(),
    d: date.getUTCDate(),
    h: date.getUTCHours(),
    mi: date.getUTCMinutes(),
    s: date.getUTCSeconds(),
  };
}

const two = (n: number) => String(n).padStart(2, "0");

/** 2026-11-22 04:59 (UTC). */
export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) {
    return EMPTY;
  }
  const p = parts(iso);
  return `${p.y}-${two(p.mo + 1)}-${two(p.d)} ${two(p.h)}:${two(p.mi)}`;
}

/** 2026-11-22 */
export function formatDate(iso: string | null | undefined): string {
  if (!iso) {
    return EMPTY;
  }
  const p = parts(iso);
  return `${p.y}-${two(p.mo + 1)}-${two(p.d)}`;
}

/** 04:59:14 */
export function formatClock(iso: string): string {
  const p = parts(iso);
  return `${two(p.h)}:${two(p.mi)}:${two(p.s)}`;
}

/** Nov 22 */
export function formatDay(iso: string): string {
  const p = parts(iso);
  return `${MONTHS[p.mo] ?? ""} ${p.d}`;
}

/** Nov 2024 */
export function formatMonth(ms: number): string {
  const date = new Date(ms);
  return `${MONTHS[date.getUTCMonth()] ?? ""} ${date.getUTCFullYear()}`;
}

/** "3 min ago", "2 h ago", "5 days ago", "just now": how long before `now` the time was. */
export function formatAgo(iso: string | null | undefined, now: Date): string {
  if (!iso) {
    return EMPTY;
  }
  const seconds = Math.round((now.getTime() - new Date(iso).getTime()) / 1000);
  if (seconds < 45) {
    return "just now";
  }
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) {
    return `${minutes} min ago`;
  }
  const hours = Math.round(minutes / 60);
  if (hours < 48) {
    return `${hours} h ago`;
  }
  return `${Math.round(hours / 24)} days ago`;
}

/** 160 ms, 3.2 s, 4 min 12 s. */
export function formatDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) {
    return EMPTY;
  }
  if (ms < 1000) {
    return `${Math.round(ms)} ms`;
  }
  const seconds = ms / 1000;
  if (seconds < 60) {
    return `${grouped(seconds, 1)} s`;
  }
  const whole = Math.round(seconds);
  return `${Math.floor(whole / 60)} min ${whole % 60} s`;
}

/** 4:23, for a countdown. */
export function formatCountdown(seconds: number): string {
  const safe = Math.max(0, Math.round(seconds));
  return `${Math.floor(safe / 60)}:${two(safe % 60)}`;
}

/** "1 run", "3 runs". */
export function plural(count: number, one: string, many = `${one}s`): string {
  return `${formatCount(count)} ${count === 1 ? one : many}`;
}
