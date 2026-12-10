import type { LastRun, RunInfo, RunStatus, ScheduleItem, ScheduleStatus, ScheduleTrigger } from "../../design/contract/schedules";
import { EMPTY, formatDateTime, formatDuration } from "../shared/format";

// How schedules read: the words of Spec 32 section 11.2 for statuses and run statuses, times in UTC, and the
// local time of a trigger in its own zone.

export const STATUS_LABEL: Record<ScheduleStatus, string> = {
  active: "Active",
  paused: "Paused",
  done: "Done",
  "bot-disabled": "Bot disabled",
  "scheduler-paused": "All paused",
};

export const STATUS_TONE: Record<ScheduleStatus, "success" | "muted" | "default" | "warning"> = {
  active: "success",
  paused: "muted",
  done: "default",
  "bot-disabled": "warning",
  "scheduler-paused": "warning",
};

export const RUN_LABEL: Record<RunStatus, string> = {
  running: "Running",
  ok: "OK",
  failed: "Failed",
  timeout: "Timed out",
  skipped: "Skipped",
};

export const RUN_TONE: Record<RunStatus, "info" | "success" | "danger" | "warning" | "muted"> = {
  running: "info",
  ok: "success",
  failed: "danger",
  timeout: "warning",
  skipped: "muted",
};

/** 2026-12-07 01:00 UTC. */
export function utcText(iso: string | null | undefined): string {
  return iso ? `${formatDateTime(iso)} UTC` : EMPTY;
}

/** "Not scheduled" for a schedule that will not fire: paused, done, or its bot is off. */
export function nextText(item: Pick<ScheduleItem, "next_run_at">): string {
  return item.next_run_at ? utcText(item.next_run_at) : "Not scheduled";
}

export function lastRunText(last: LastRun | null): string {
  return last ? `${RUN_LABEL[last.status]}, ${utcText(last.started_at)}` : "Never run";
}

export function durationText(run: Pick<RunInfo, "status" | "duration_ms">): string {
  return run.status === "skipped" || run.status === "running" ? EMPTY : formatDuration(run.duration_ms);
}

export function triggerKindText(run: Pick<RunInfo, "trigger">): string {
  return run.trigger === "manual" ? "By hand" : "Schedule";
}

/** What went wrong, or why it did not run. */
export function problemText(run: Pick<RunInfo, "status" | "reason" | "error">): string | null {
  if (run.status === "skipped") {
    return run.reason === "overlap" ? "The one before was still running" : "Missed while the PC was off";
  }
  return run.error?.message ?? null;
}

export function misfireText(item: Pick<ScheduleItem, "misfire" | "catchup_minutes">): string {
  const window = item.catchup_minutes % 60 === 0 ? `${item.catchup_minutes / 60} h` : `${item.catchup_minutes} min`;
  return item.misfire === "skip" ? "Skip missed runs" : `Run once when the PC is back, within ${window}`;
}

export function harnessText(item: Pick<ScheduleItem, "harness" | "model">): string {
  if (!item.harness) {
    return "The bot's own";
  }
  return item.model ? `${item.harness} · ${item.model}` : item.harness;
}

/** The time of a UTC instant in a zone, as the form takes it: 2026-12-10 09:00. */
export function localInZone(iso: string, timezone: string): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: timezone,
    hourCycle: "h23",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).formatToParts(new Date(iso));
  const get = (type: string) => parts.find((part) => part.type === type)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")} ${get("hour")}:${get("minute")}`;
}

/** The trigger's own time zone, or null for an interval. */
export function zoneOf(trigger: ScheduleTrigger): string | null {
  return trigger.kind === "interval" ? null : trigger.timezone;
}
