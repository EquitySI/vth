import type { Alert, Severity } from "../../design/contract/alerts";
import type { IconName, Tone } from "../../design/primitives";
import { EMPTY, formatAgo, formatCount, formatDuration, formatMoney, formatPercent, formatRatio } from "../shared/format";

// The words of the Alerts screen (Spec 30 section 14, Spec 16 section 18.34): the severity in a word with its
// icon, never a colour alone; the time as the local time of the device; the details as label and value lines.

export const SEVERITY_WORD: Record<Severity, string> = { info: "Info", warning: "Warning", critical: "Critical" };

/** Three icons, so the severity is told by shape and word as well as by colour. */
export const SEVERITY_ICON: Record<Severity, IconName> = { info: "info", warning: "alert", critical: "halt" };

export const SEVERITY_TONE: Record<Severity, Tone> = { info: "info", warning: "warning", critical: "danger" };

/** `x2` when the alert stands for more than one event. */
export function countMark(alert: Alert): string | null {
  return alert.count > 1 ? `x${alert.count}` : null;
}

/** "5 unread, 8 alerts": the header under the title. With the Unread filter every alert shown is unread. */
export function countLine(unread: number, total: number, filter: "all" | "unread"): string {
  return filter === "unread" ? `${formatCount(unread)} unread` : `${formatCount(unread)} unread, ${formatCount(total)} ${total === 1 ? "alert" : "alerts"}`;
}

/** The local time of the device, `yyyy-MM-dd HH:mm` (Spec 30 section 6.9). `timeZone` is for tests; leave it out to
 * read the device's own. */
export function localTime(iso: string, timeZone?: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return EMPTY;
  }
  const format = new Intl.DateTimeFormat("en-CA", {
    ...(timeZone ? { timeZone } : {}),
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
  const part = (type: Intl.DateTimeFormatPartTypes) => format.formatToParts(date).find((entry) => entry.type === type)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")} ${part("hour")}:${part("minute")}`;
}

/** The time of an alert: the local time shown, and how long ago it was as the tooltip and the hidden text. */
export function timeWords(alert: Alert, now: Date, timeZone?: string): { text: string; exact: string } {
  return { text: localTime(alert.time, timeZone), exact: formatAgo(alert.time, now) };
}

const LABEL: Record<string, string> = {
  account: "Account",
  environment: "Environment",
  reason: "Reason",
  session: "Session",
  alpha: "Alpha",
  by: "Stopped by",
  error: "Error",
  equity: "Equity",
  bars: "Bars",
  errors: "Errors in a row",
  last_error: "Last error",
  cause: "Cause",
  run_kind: "Run kind",
  dataset: "Dataset",
  duration_ms: "Duration",
  total_return: "Total return",
  sharpe_ratio: "Sharpe ratio",
  done: "Steps done",
  failed: "Steps failed",
  skipped: "Steps skipped",
  code: "Code",
  bar: "Last bar",
};

const CAUSE: Record<string, string> = {
  required: "A sign-in step is pending",
  failed: "The stored credentials were refused",
  expired: "The stored session expired",
};

const STOP_REASON: Record<string, string> = {
  stopped: "Stopped by its controls",
  data_end: "The feed ran out of bars",
  cancelled: "Cancelled",
  error: "Ended on an error",
};

/** Why a live session waited (`wait.reason`): an alert tells of a wait that lasted, or that is over. */
const WAIT_REASON: Record<string, string> = {
  VENUE: "The venue did not answer",
  SETTLING: "An order was not settled",
  FEED: "No new bar came",
  SIGN_IN: "The account needed a sign-in",
  RESTART: "The process of the session was gone",
};

/** Why a live session ended, by its code (Spec 33 sections 14.8 and 14.9); the code itself stands behind the words. */
const STOP_CODE: Record<string, string> = {
  LIVE_SESSION_HALTED: "The account is halted",
  LIVE_SESSION_STOPPED: "Its process was ended, or its request cannot be read",
  LIVE_SESSION_DEMO_ONLY: "The account is not proved to be a demo account",
  LIVE_SESSION_CLOCK: "The clock of the PC does not fit the bars",
  LIVE_SESSION_UNSETTLED: "The result of an order is not known",
  LIVE_SESSION_CRASHING: "It crashed five times within an hour",
  LIVE_SESSION_FAILING: "Bars failed in a row, or the venue gave no good answer",
  LIVE_SESSION_ERROR: "An error the session does not go on after",
};

/** The reasons of the kinds that have words for them. */
const REASON_OF_KIND: Partial<Record<Alert["kind"], Record<string, string>>> = {
  paper_stopped: STOP_REASON,
  live_session_waiting: WAIT_REASON,
  live_session_back: WAIT_REASON,
};

export interface DetailLine {
  label: string;
  value: string;
}

function labelOf(key: string): string {
  const known = LABEL[key];
  if (known) {
    return known;
  }
  const words = key.replace(/_/g, " ");
  return `${words.charAt(0).toUpperCase()}${words.slice(1)}`;
}

function valueOf(alert: Alert, key: string, value: string | number | null): string {
  if (value === null) {
    return EMPTY;
  }
  if (typeof value === "string") {
    if (key === "cause") {
      return CAUSE[value] ?? value;
    }
    if (key === "reason") {
      return REASON_OF_KIND[alert.kind]?.[value] ?? value;
    }
    if (key === "code") {
      const words = STOP_CODE[value];
      return words ? `${words} (${value})` : value;
    }
    if (key === "bar") {
      return localTime(value);
    }
    return value;
  }
  switch (key) {
    case "total_return":
      return formatPercent(value, { sign: true });
    case "sharpe_ratio":
      return formatRatio(value);
    case "duration_ms":
      return formatDuration(value);
    case "equity":
      return formatMoney(value);
    default:
      return formatCount(value);
  }
}

/** The `details` of an alert as label and value lines, in the order the PC sent them. */
export function detailLines(alert: Alert): DetailLine[] {
  return Object.entries(alert.details).map(([key, value]) => ({ label: labelOf(key), value: valueOf(alert, key, value) }));
}
