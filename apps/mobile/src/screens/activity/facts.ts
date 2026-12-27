import type { ActivityAlert } from "../../design/contract/activity";
import type { Severity } from "../../design/contract/alerts";
import { isPlainLine } from "../../design/contract/chatList";
import type { IconName, Tone } from "../../design/primitives";
import { EMPTY, formatCount, formatDuration, formatMoney, formatPercent, formatRatio } from "../shared/format";

// The words of an alert: its severity in a word with its icon, never a colour alone, its time on this device, and its facts as
// label and value lines.

export const SEVERITY_WORD: Record<Severity, string> = { info: "Info", warning: "Warning", critical: "Critical" };

/** Three icons, so the severity is told by shape and word as well as by colour. */
export const SEVERITY_ICON: Record<Severity, IconName> = { info: "info", warning: "alert", critical: "halt" };

export const SEVERITY_TONE: Record<Severity, Tone> = { info: "info", warning: "warning", critical: "danger" };

/** The local time of the device with its zone, `yyyy-MM-dd HH:mm UTC+7` (Spec 30 section 6.9): Live says its times in UTC.
 * `timeZone` is for tests. */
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
  const day = `${part("year")}-${part("month")}-${part("day")}`;
  const time = `${part("hour")}:${part("minute")}`;
  return `${day} ${time} ${zoneOf(Date.parse(`${day}T${time}:00Z`) - Math.floor(date.getTime() / MINUTE_MS) * MINUTE_MS)}`;
}

const MINUTE_MS = 60_000;

/** How far a clock is ahead of UTC: "UTC", "UTC+7", "UTC-3:30". */
function zoneOf(aheadMs: number): string {
  const minutes = Math.abs(aheadMs) / MINUTE_MS;
  if (minutes === 0) {
    return "UTC";
  }
  const rest = minutes % 60;
  return `UTC${aheadMs > 0 ? "+" : "-"}${Math.floor(minutes / 60)}${rest === 0 ? "" : `:${String(rest).padStart(2, "0")}`}`;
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
  bot: "Agent",
  schedule: "Schedule",
  bar: "Newest bar",
};

/** The words of a fact whose value is a word of the computer's own. */
const WORDS: Record<string, Record<string, string>> = {
  environment: { LIVE: "Live", SANDBOX: "Sandbox" },
  cause: { required: "A sign-in step is pending", failed: "The stored credentials were refused", expired: "The stored session expired" },
  run_kind: { backtest: "Backtest", optimization: "Optimization", compare: "Compare", schedule: "Schedule" },
};

/** Why a live session waited. An order without a result is settled by asking the venue, so both are one wait for it. */
const WAITED: Record<string, string> = {
  VENUE: "The venue does not answer",
  SETTLING: "The venue does not answer",
  FEED: "No new bar",
  SIGN_IN: "The account needed a sign-in",
  RESTART: "It came back after a crash or a restart",
};

const STOPPED: Record<string, string> = {
  stopped: "Stopped by its controls",
  data_end: "The feed ran out of bars",
  cancelled: "Cancelled",
  error: "Ended on an error",
};

function valueOf(alert: ActivityAlert, key: string, value: unknown): string | null {
  if (typeof value === "number") {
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
  if (typeof value !== "string") {
    return null;
  }
  if (key === "bar") {
    return localTime(value);
  }
  const ofKind = { paper_stopped: STOPPED, live_session_waiting: WAITED, live_session_back: WAITED }[alert.kind as string];
  const word = key === "reason" && ofKind ? ofKind[value] : WORDS[key]?.[value];
  return word ?? (isPlainLine(value) ? value : null);
}

export interface Fact {
  label: string;
  value: string;
}

/** The facts of an alert in the order the computer sent them. One without a name here, without a value, or that is no plain
 * line (an error's code, a command, a path) is left out: the computer has it. */
export function factsOf(alert: ActivityAlert): Fact[] {
  return Object.entries(alert.details).flatMap(([key, given]) => {
    const label = LABEL[key];
    const value = valueOf(alert, key, given);
    return label === undefined || value === null ? [] : [{ label, value }];
  });
}
