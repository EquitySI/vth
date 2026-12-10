/**
 * The words of an alert on the phone: the severity as a word with a glyph (never a colour alone),
 * and the alert's `details` as label and value lines in the formats of Spec 30 section 6.9. The
 * `subject` and `message` are the PC's own English words and are shown as they come.
 */
import type { Alert, Severity } from "../../api/types";
import type { Translations } from "../../i18n";
import { formatCount, formatMoney, formatPercent, formatRatio } from "../runs/format";

export const SEVERITY_GLYPH: Record<Severity, string> = {
  info: "ⓘ",
  warning: "⚠",
  critical: "⛔",
};

export function severityWord(t: Translations, severity: Severity): string {
  return severity === "critical"
    ? t.alerts.severityCritical
    : severity === "warning"
      ? t.alerts.severityWarning
      : t.alerts.severityInfo;
}

/** `x2` when the alert stands for more than one event, else null. */
export function countMark(alert: Alert): string | null {
  return alert.count > 1 ? `x${alert.count}` : null;
}

/** A duration in words: `800 ms`, `12.4 s`, `1m 12s`, `2h 05m`. */
export function formatDuration(ms: number): string {
  if (!Number.isFinite(ms) || ms < 0) {
    return "-";
  }
  if (ms < 1000) {
    return `${Math.round(ms)} ms`;
  }
  const seconds = ms / 1000;
  if (seconds < 10) {
    return `${seconds.toFixed(1)} s`;
  }
  const whole = Math.round(seconds);
  if (whole < 60) {
    return `${whole} s`;
  }
  const minutes = Math.floor(whole / 60);
  if (minutes < 60) {
    return `${minutes}m ${String(whole % 60).padStart(2, "0")}s`;
  }
  return `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, "0")}m`;
}

export interface DetailLine {
  key: string;
  label: string;
  value: string;
}

const LABEL_KEY: Record<string, keyof Translations["alerts"]["detailLabels"]> = {
  account: "account",
  environment: "environment",
  reason: "reason",
  session: "session",
  alpha: "alpha",
  by: "by",
  error: "error",
  equity: "equity",
  bars: "bars",
  errors: "errors",
  last_error: "lastError",
  cause: "cause",
  run_kind: "runKind",
  dataset: "dataset",
  duration_ms: "duration",
  total_return: "totalReturn",
  sharpe_ratio: "sharpeRatio",
  done: "done",
  failed: "failed",
  skipped: "skipped",
};

function labelOf(t: Translations, key: string): string {
  const known = LABEL_KEY[key];
  if (known) {
    return t.alerts.detailLabels[known];
  }
  const words = key.replace(/_/g, " ");
  return `${words.charAt(0).toUpperCase()}${words.slice(1)}`;
}

function valueOf(t: Translations, alert: Alert, key: string, value: string | number | null): string {
  if (value === null) {
    return "-";
  }
  if (typeof value === "string") {
    if (key === "cause" && value in t.alerts.causes) {
      return t.alerts.causes[value as keyof Translations["alerts"]["causes"]];
    }
    if (key === "reason" && alert.kind === "paper_stopped") {
      const reasons: Record<string, string> = {
        stopped: t.alerts.stopReasons.stopped,
        data_end: t.alerts.stopReasons.dataEnd,
        cancelled: t.alerts.stopReasons.cancelled,
        error: t.alerts.stopReasons.error,
      };
      return reasons[value] ?? value;
    }
    return value;
  }
  switch (key) {
    case "total_return":
      return formatPercent(value, true);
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
export function detailLines(t: Translations, alert: Alert): DetailLine[] {
  return Object.entries(alert.details).map(([key, value]) => ({
    key,
    label: labelOf(t, key),
    value: valueOf(t, alert, key, value),
  }));
}
