import type { BotCommand, LastRun, RunInfo, RunStatus, ScheduleItem, ScheduleKind, ScheduleStatus, ScheduleTrigger } from "../../design/contract/schedules";
import { EMPTY, formatDateTime, formatDuration } from "../shared/format";

// How schedules read: the words of Spec 32 section 11.2 for statuses and run statuses, times in UTC, and the
// local time of a trigger in its own zone.

export const STATUS_LABEL: Record<ScheduleStatus, string> = {
  active: "Active",
  paused: "Paused",
  done: "Done",
  "bot-disabled": "Agent disabled",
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

/** What runs, as the form and the settings say it. */
export const WHAT_RUNS: Record<ScheduleKind, string> = { agent: "Agent task", command: "Command" };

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
    if (run.reason === "placement") {
      return run.error?.message ?? "The worker was not ready";
    }
    return run.reason === "overlap" ? "The one before was still running" : "Missed while the PC was off";
  }
  return run.error?.message ?? null;
}

/** The codes a run says beside its message: its program never started, or its worker went silent. */
const CODED = ["LOST", "COMMAND_CHANGED", "COMMAND_NOT_FOUND", "COMMAND_INVALID", "SECRET_MISSING"];

export function problemCode(run: Pick<RunInfo, "error">): string | null {
  return run.error && CODED.includes(run.error.code) ? run.error.code : null;
}

/** How a command run ended: its exit code, `killed` at its time limit, null for an agent run and one with no exit. */
export function exitOf(run: Pick<RunInfo, "kind" | "status" | "exit_code">): { label: string; tone: "success" | "danger" } | null {
  if (run.kind !== "command") {
    return null;
  }
  if (run.status === "timeout") {
    return { label: "killed", tone: "danger" };
  }
  return run.exit_code === null ? null : { label: String(run.exit_code), tone: run.exit_code === 0 ? "success" : "danger" };
}

/** What the log of a run says when its time limit stopped it, by how long it ran: whole minutes, or seconds when it ran for
 * less than one. */
export function limitReached(ms: number): string {
  return ms < 60_000 ? `Timed out after ${Math.max(1, Math.floor(ms / 1000))} s.` : `Timed out after ${Math.round(ms / 60_000)} min.`;
}

/** When a run was due; a person started it when it had no due time. */
export function dueText(run: Pick<RunInfo, "trigger" | "due_at">): string {
  return run.trigger === "manual" ? "By hand" : utcText(run.due_at);
}

/** A command's own time limit: 90 s, 5 min, 2 h. */
export function limitText(seconds: number): string {
  if (seconds % 3600 === 0) {
    return `${seconds / 3600} h`;
  }
  return seconds % 60 === 0 ? `${seconds / 60} min` : `${seconds} s`;
}

/** `/usr/bin/python3 /srv/login.py`. */
export function programLine(command: Pick<BotCommand, "program" | "args">): string {
  return [command.program, ...command.args].join(" ");
}

/** A word as a POSIX shell takes it. */
const quoted = (word: string): string => (/^[\w@%+=:,./-]+$/.test(word) ? word : `'${word.replace(/'/g, `'"'"'`)}'`);

/** The line that registers a command again with its files as they are now, to type on the terminal. */
export function registerLine(bot: string, command: BotCommand): string {
  const each = (option: string, values: readonly string[]) => values.flatMap((value) => [option, value]);
  const words = [
    "vth", "bots", "commands", "add", bot, command.name,
    "--program", command.program,
    ...command.args.map((arg) => `--arg=${arg}`),
    ...(command.cwd === null ? [] : ["--cwd", command.cwd]),
    // The program is pinned without being named.
    ...each("--file", command.files.slice(1)),
    "--timeout-seconds", String(command.timeout_seconds),
    ...each("--env", command.env),
    ...each("--secret-env", command.secret_env.map((secret) => secret.name)),
    ...each("--secret-out", command.secret_out.map((secret) => secret.name)),
    "--replace",
  ];
  return words.map(quoted).join(" ");
}

/** The line that stores a secret: the value is asked at the prompt, never written in the line. */
export function secretLine(bot: string, name: string): string {
  return `vth bots secrets set ${bot} ${name}`;
}

/** An example of the line that registers a first command. */
export function exampleRegisterLine(bot: string): string {
  return `vth bots commands add ${bot} my-script --program python3 --arg /path/to/my_script.py --file /path/to/my_script.py`;
}

export function misfireText(item: Pick<ScheduleItem, "misfire" | "catchup_minutes">): string {
  const window = item.catchup_minutes % 60 === 0 ? `${item.catchup_minutes / 60} h` : `${item.catchup_minutes} min`;
  return item.misfire === "skip" ? "Skip missed runs" : `Run once when the PC is back, within ${window}`;
}

export function harnessText(item: Pick<ScheduleItem, "harness" | "model">): string {
  if (!item.harness) {
    return "The agent's own";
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
