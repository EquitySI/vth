// How the host writes the numbers of a plugin's view (PLG-49): the plugin sends a number and a format, the host writes it. The
// words of a format are fixed here, so two plugins show the same figure the same way. Nothing here reads the viewer's locale: the
// design is deterministic, and a port decides.

export type ViewToneName = "default" | "muted" | "accent" | "up" | "down" | "warn" | "info";

export interface ViewFormatSpec {
  as: "number" | "percent" | "bytes" | "duration" | "money";
  /** Digits after the point; each format has its own default. */
  decimals?: number | undefined;
  /** A word after the figure: "req", "°C". Text, 12 characters at most. Only `number` writes it. */
  unit?: string | undefined;
  /** An ISO 4217 code for `money`. Without one the figure is written with two decimals and no symbol. */
  currency?: string | undefined;
}

const NBSP = " ";
export const NO_VALUE = "-";
const BYTE_UNITS = ["B", "KB", "MB", "GB", "TB", "PB"] as const;

// A formatter is slow to build and a table formats thousands of figures: one for each pair of digits.
const GROUPERS = new Map<string, Intl.NumberFormat>();

function grouped(value: number, decimals: number | undefined, min = 0): string {
  const low = decimals ?? min;
  const high = decimals ?? Math.max(2, min);
  const key = `${low}:${high}`;
  let format = GROUPERS.get(key);
  if (!format) {
    format = new Intl.NumberFormat("en-US", { minimumFractionDigits: low, maximumFractionDigits: high });
    GROUPERS.set(key, format);
  }
  return format.format(value);
}

/** A figure of any size: digits up to 10^12, then an exponent, so 1e15 is one short word, never a line of zeros. */
function plain(value: number, decimals: number | undefined): string {
  if (Math.abs(value) >= 1e12) {
    return value.toExponential(decimals ?? 2).replace("e+", "e");
  }
  return grouped(value, decimals);
}

function duration(seconds: number, decimals: number | undefined): string {
  const sign = seconds < 0 ? "-" : "";
  const value = Math.abs(seconds);
  const two = (n: number) => String(n).padStart(2, "0");
  if (value < 1) {
    return `${sign}${Math.round(value * 1000)}${NBSP}ms`;
  }
  if (value < 60) {
    return `${sign}${value.toFixed(decimals ?? 1)}${NBSP}s`;
  }
  const whole = Math.floor(value);
  if (whole < 3600) {
    return `${sign}${Math.floor(whole / 60)}m${NBSP}${two(whole % 60)}s`;
  }
  if (whole < 86_400) {
    return `${sign}${Math.floor(whole / 3600)}h${NBSP}${two(Math.floor((whole % 3600) / 60))}m`;
  }
  return `${sign}${Math.floor(whole / 86_400)}d${NBSP}${two(Math.floor((whole % 86_400) / 3600))}h`;
}

/** The figure as the host writes it; `null`, `undefined` and a number that is not finite are "-". */
export function formatValue(value: number | null | undefined, format?: ViewFormatSpec): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return NO_VALUE;
  }
  switch (format?.as) {
    case "percent":
      return `${grouped(value, format.decimals, 0)}${NBSP}%`;
    case "bytes": {
      let scaled = Math.abs(value);
      let at = 0;
      while (scaled >= 1024 && at < BYTE_UNITS.length - 1) {
        scaled /= 1024;
        at += 1;
      }
      const digits = at === 0 ? 0 : (format.decimals ?? 1);
      return `${value < 0 ? "-" : ""}${scaled.toFixed(digits)}${NBSP}${BYTE_UNITS[at]}`;
    }
    case "duration":
      return duration(value, format.decimals);
    case "money": {
      if (format.currency && /^[A-Za-z]{3}$/.test(format.currency)) {
        return new Intl.NumberFormat("en-US", {
          style: "currency",
          currency: format.currency.toUpperCase(),
          minimumFractionDigits: format.decimals ?? 2,
          maximumFractionDigits: format.decimals ?? 2,
        }).format(value);
      }
      return grouped(value, format.decimals ?? 2);
    }
    default:
      return `${plain(value, format?.decimals)}${format?.unit ? `${NBSP}${format.unit}` : ""}`;
  }
}

/** A change: the figure with its sign always written ("+1.2", "-0.4", "0"); the sign is the signal, not the colour. */
export function formatSigned(value: number | null | undefined, format?: ViewFormatSpec): string {
  const text = formatValue(value, format);
  if (value === null || value === undefined || !Number.isFinite(value) || value === 0 || text.startsWith("-")) {
    return text;
  }
  return `+${text}`;
}

/** Which way a change goes: for the arrow beside it. */
export function wayOf(value: number | null | undefined): "up" | "down" | "flat" {
  return value === null || value === undefined || value === 0 || !Number.isFinite(value) ? "flat" : value > 0 ? "up" : "down";
}

/** A short figure for an axis: no unit, no currency symbol. `span` is the distance between the lowest and the highest tick: when it is small beside the
 * figures (1270 to 1290) the digits that tell the ticks apart are kept, never "1.3K" five times. */
export function formatAxis(value: number, format?: ViewFormatSpec, span?: number): string {
  const clean = (text: string) => (/^-0(\.0+)?$/.test(text) ? text.slice(1) : text);
  const plainNumber = format === undefined || format.as === "number" || (format.as === "money" && format.currency === undefined);
  if (plainNumber) {
    if (Math.abs(value) >= 1e12) {
      return plain(value, 1);
    }
    if (span !== undefined && span > 0 && span < 1000) {
      const digits = span < 1 ? 3 : span < 10 ? 2 : span < 100 ? 1 : 0;
      return clean(new Intl.NumberFormat("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value));
    }
    return clean(new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(value));
  }
  return clean(formatValue(value, { ...format, decimals: format.as === "bytes" ? 0 : Math.min(format.decimals ?? 1, 1) }));
}

export interface Bucketed {
  /** The place in the original series. */
  index: number;
  value: number | null;
}

/** At most about `2 * buckets + 2` points that stand for a long series: the first, the last, and the lowest and the highest of
 * every bucket in the order they came, so a spike of one sample is never lost. A gap (a null) breaks the line as before. */
export function decimate(values: readonly (number | null)[], buckets: number): Bucketed[] {
  if (values.length <= buckets * 2) {
    return values.map((value, index) => ({ index, value }));
  }
  const size = values.length / buckets;
  const out: Bucketed[] = [];
  for (let bucket = 0; bucket < buckets; bucket += 1) {
    const from = Math.floor(bucket * size);
    const to = Math.min(values.length, Math.floor((bucket + 1) * size));
    let low = -1;
    let high = -1;
    let gap = -1;
    for (let index = from; index < to; index += 1) {
      const value = values[index];
      if (value === null || value === undefined) {
        gap = gap < 0 ? index : gap;
        continue;
      }
      if (low < 0 || value < (values[low] ?? value)) {
        low = index;
      }
      if (high < 0 || value > (values[high] ?? value)) {
        high = index;
      }
    }
    const keep = [...new Set([low, high].filter((index) => index >= 0))].sort((a, b) => a - b);
    if (gap >= 0 && keep.length === 0) {
      out.push({ index: gap, value: null });
    } else {
      keep.forEach((index) => out.push({ index, value: values[index] ?? null }));
      if (gap >= 0) {
        out.push({ index: Math.max(gap, keep[keep.length - 1] ?? gap), value: null });
      }
    }
  }
  const last = values.length - 1;
  if (out[out.length - 1]?.index !== last) {
    out.push({ index: last, value: values[last] ?? null });
  }
  if (out[0]?.index !== 0) {
    out.unshift({ index: 0, value: values[0] ?? null });
  }
  return out;
}

/** The bounds and the end of a series, for the one line that says what a chart holds. */
export function summarize(values: readonly (number | null | undefined)[]): { last: number | null; min: number | null; max: number | null; count: number } {
  let min: number | null = null;
  let max: number | null = null;
  let last: number | null = null;
  let count = 0;
  for (const value of values) {
    if (value === null || value === undefined || !Number.isFinite(value)) {
      continue;
    }
    count += 1;
    last = value;
    min = min === null || value < min ? value : min;
    max = max === null || value > max ? value : max;
  }
  return { last, min, max, count };
}

/** An ISO time as ms since the epoch; `NaN` for text that is no time (the validator refuses it first). */
export const timeOf = (iso: string): number => Date.parse(iso);
