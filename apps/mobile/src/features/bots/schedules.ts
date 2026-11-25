// Pure helpers for the schedule screens (Spec 32 Section 11.2).

import type {
  RunStatus,
  ScheduleStatus,
} from "../../api/types";
import type { Translations } from "../../i18n";

const STATUS_LABELS: Record<ScheduleStatus, string> = {
  active: "Active",
  paused: "Paused",
  done: "Done",
  "bot-disabled": "Bot disabled",
  "scheduler-paused": "All paused",
};

const RUN_STATUS_LABELS: Record<RunStatus, string> = {
  running: "Running",
  ok: "OK",
  failed: "Failed",
  timeout: "Timed out",
  skipped: "Skipped",
};

export function statusLabel(status: ScheduleStatus, t?: Translations): string {
  if (t) {
    switch (status) {
      case "active":
        return t.bots.scheduleStatusActive;
      case "paused":
        return t.bots.scheduleStatusPaused;
      case "done":
        return t.bots.scheduleStatusDone;
      case "bot-disabled":
        return t.bots.scheduleStatusBotDisabled;
      case "scheduler-paused":
        return t.bots.scheduleStatusAllPaused;
    }
  }
  return STATUS_LABELS[status] ?? status;
}

export function runStatusLabel(status: RunStatus, t?: Translations): string {
  if (t) {
    switch (status) {
      case "running":
        return t.bots.runStatusRunning;
      case "ok":
        return t.bots.runStatusOk;
      case "failed":
        return t.bots.runStatusFailed;
      case "timeout":
        return t.bots.runStatusTimeout;
      case "skipped":
        return t.bots.runStatusSkipped;
    }
  }
  return RUN_STATUS_LABELS[status] ?? status;
}

export type BadgeColor = "neutral" | "green" | "amber" | "red";

export function statusColor(status: ScheduleStatus): BadgeColor {
  switch (status) {
    case "active":
      return "green";
    case "scheduler-paused":
      return "amber";
    case "paused":
    case "bot-disabled":
      return "neutral";
    case "done":
    default:
      return "neutral";
  }
}

export function runStatusColor(status: RunStatus): BadgeColor {
  switch (status) {
    case "ok":
      return "green";
    case "running":
      return "amber";
    case "failed":
    case "timeout":
      return "red";
    case "skipped":
    default:
      return "neutral";
  }
}

export function formatDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || isNaN(Number(ms))) return "-";
  const totalSeconds = Math.max(0, Math.round(Number(ms) / 1000));
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;

  if (hours > 0) {
    return minutes > 0 ? `${hours} h ${minutes} min` : `${hours} h`;
  }
  if (minutes > 0) {
    return seconds > 0 ? `${minutes} min ${seconds} s` : `${minutes} min`;
  }
  return `${seconds} s`;
}

/** Local time of the phone, `2026-11-23 09:00`; `-` for a null or invalid value. */
export function localTime(utc: string | null | undefined): string {
  if (!utc) return "-";
  const date = new Date(utc);
  if (isNaN(date.getTime())) return "-";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(
    date.getDate()
  )} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}
