import type { IsoTime } from "./common";

// The data of Schedules (S-23, Spec 16 section 18.23): the types of `bots schedules` (Spec 32 section 10),
// field for field. A field the specs lack is marked GAP and goes to the pull request as a data-contract gap.

export type Repeat = "daily" | "weekdays" | "weekly" | "monthly";

/** A time of day that comes back (Spec 32 section 7.3). `days` are 0 (Sunday) to 6, ascending, for `weekly` and `[]`
 * for the other kinds; `month_day` is 1 to 31 for `monthly` and null for the others. Names as the spec has them. */
export interface RepeatRule {
  repeat: Repeat;
  /** `08:00`, in `timezone`. */
  time: string;
  days: number[];
  month_day: number | null;
  timezone: string;
}

/** `cron` is made at the terminal or by a bot and shown read only (D-133); the form offers the other three. */
export type ScheduleTrigger =
  | { kind: "once"; at: IsoTime; timezone: string }
  | { kind: "interval"; minutes: number; anchor: IsoTime }
  | ({ kind: "repeat" } & RepeatRule)
  | { kind: "cron"; cron: string; timezone: string };

export type ScheduleStatus = "active" | "paused" | "done" | "bot-disabled" | "scheduler-paused";
export type RunStatus = "running" | "ok" | "failed" | "timeout" | "skipped";

export interface LastRun {
  run_id: string;
  status: RunStatus;
  started_at: IsoTime;
  finished_at: IsoTime | null;
}

export interface ScheduleItem {
  bot_id: string;
  /** GAP: `bots schedules list` carries the bot's id only; the table writes its name. */
  bot_name: string;
  id: string;
  name: string;
  /** The prompt a run sends; at most 8 000 characters. */
  prompt: string;
  trigger: ScheduleTrigger;
  /** `Every weekday at 08:00`, `Every 30 minutes`, `Once on 2026-12-10 at 09:00`; the time zone is the trigger's.
   * GAP: Spec 32 words it `cron 0 9 * * 1-5 (Asia/Ho_Chi_Minh)`, `every 30m`. */
  trigger_text: string;
  enabled: boolean;
  status: ScheduleStatus;
  harness: string | null;
  model: string | null;
  reasoning: string | null;
  misfire: "run-once" | "skip";
  catchup_minutes: number;
  timeout_minutes: number;
  fires_per_day: number;
  next_run_at: IsoTime | null;
  last_run: LastRun | null;
  /** GAP: the list's strip of the latest runs, oldest first, at most 8; `bots schedules list` has `last_run` only. */
  recent_runs: LastRun[];
  created_at: IsoTime;
  updated_at: IsoTime;
  created_by: string;
}

/** `bots schedules show`: the item and the next fire times, up to 5. */
export interface ScheduleDetail extends ScheduleItem {
  next_runs: IsoTime[];
}

export interface RunInfo {
  run_id: string;
  bot_id: string;
  schedule_id: string;
  trigger: "schedule" | "manual";
  /** `scheduler`, or who pressed Run now: `user`, `father`, `bot:<id>`. */
  actor: string;
  due_at: IsoTime | null;
  started_at: IsoTime;
  finished_at: IsoTime | null;
  status: RunStatus;
  /** For a skipped run: `missed` or `overlap`. */
  reason: "missed" | "overlap" | null;
  late_seconds: number;
  missed_count: number;
  session_id: string | null;
  message_id: string | null;
  error: { code: string; message: string } | null;
  duration_ms: number;
}

export interface SchedulesRuns {
  bot_id: string;
  schedule_id: string | null;
  items: RunInfo[];
  total: number;
}

/** Every run opens a chat session of its own: there is no session to reuse (GAP: Spec 32 has `session: reuse`;
 * it has to go). */
export interface SchedulesView {
  scheduler: { enabled: boolean; running: boolean };
  items: ScheduleItem[];
  total: number;
  /** GAP: the filter names bots; the real client reads `bots list` too. */
  bots: { id: string; name: string }[];
}

export interface SchedulesFilters {
  bot: string | null;
  status: ScheduleStatus | "all";
}

export const NO_SCHEDULE_FILTERS: SchedulesFilters = { bot: null, status: "all" };

export type RunRange = "24h" | "7d";

export const RANGE_HOURS: Record<RunRange, number> = { "24h": 24, "7d": 168 };

/** A run with the names a list of many schedules needs. */
export interface BoardRun extends RunInfo {
  schedule_name: string;
  bot_name: string;
}

/** The Runs view and a bot's runs read every schedule at once; `bots schedules runs` is one schedule's, and no
 * command gives the fire times to come of a window. */
export interface RunsBoard {
  range: RunRange;
  /** The window: the range back from now, and a quarter of it ahead. */
  from: IsoTime;
  to: IsoTime;
  now: IsoTime;
  schedules: { bot_id: string; bot_name: string; id: string; name: string }[];
  /** Newest first, at most 1 000. */
  runs: BoardRun[];
  upcoming: { bot_id: string; schedule_id: string; due_at: IsoTime }[];
  /** True when more than 1 000 runs matched (Spec 32 section 10.15). */
  more: boolean;
  bots: { id: string; name: string }[];
}

/** The item after a run started or ended: its last run and its strip. */
export function withRun<T extends ScheduleItem>(item: T, run: LastRun): T {
  const last: LastRun = { run_id: run.run_id, status: run.status, started_at: run.started_at, finished_at: run.finished_at };
  return { ...item, last_run: last, recent_runs: [...item.recent_runs.filter((entry) => entry.run_id !== last.run_id), last].slice(-8) };
}

/** What the form sends for a trigger (`--at`, `--every`, `--repeat` with `--time`, `--days` or `--month-day`, and `--tz`).
 * A `cron` trigger is never sent: the form keeps it as it is. */
export type TriggerInput =
  | { kind: "once"; at: string; timezone: string }
  | { kind: "interval"; every: string }
  | ({ kind: "repeat" } & RepeatRule);

export interface SchedulePreview {
  trigger_text: string;
  fires_per_day: number;
  next_runs: IsoTime[];
}

export interface ScheduleInput {
  bot: string;
  /** The schedule being edited; null for a new one, whose id the command makes from the name (D-130). */
  id: string | null;
  name: string;
  prompt: string;
  /** Null keeps the trigger a schedule has: a cron trigger, which the form does not offer. */
  trigger: TriggerInput | null;
  harness: string | null;
  misfire: "run-once" | "skip";
  /** `6h`, `30m`. */
  catchup: string;
  timeout: string;
  paused: boolean;
}

export interface SchedulerStatus {
  enabled: boolean;
  running: boolean;
  holder: { pid: number; host: string; started_at: IsoTime; heartbeat_at: IsoTime; version: string } | null;
  max_concurrent_runs: number;
  default_timezone: string;
  active_runs: { bot_id: string; schedule_id: string; run_id: string; started_at: IsoTime }[];
  counts: { schedules: number; active: number; paused: number; done: number };
}

export type SchedulesEvent =
  | { type: "run-started"; bot_id: string; schedule_id: string; run: RunInfo; next_run_at: IsoTime | null }
  | { type: "run-finished"; bot_id: string; schedule_id: string; run: RunInfo; next_run_at: IsoTime | null };

export interface SchedulesApi {
  list(filters: SchedulesFilters, signal?: AbortSignal): Promise<SchedulesView>;
  show(botId: string, id: string, signal?: AbortSignal): Promise<ScheduleDetail>;
  runs(botId: string, id: string, signal?: AbortSignal): Promise<SchedulesRuns>;
  /** The runs and the fire times to come of every schedule, or of one bot's; `status` keeps one run status of `runs`. */
  board(range: RunRange, botId: string | null, status: RunStatus | null, signal?: AbortSignal): Promise<RunsBoard>;
  pause(botId: string, id: string, signal?: AbortSignal): Promise<ScheduleDetail>;
  resume(botId: string, id: string, signal?: AbortSignal): Promise<ScheduleDetail>;
  /** PC: every schedule stops firing, or fires again. Runs in flight finish. */
  pauseAll(signal?: AbortSignal): Promise<{ scheduler_enabled: boolean }>;
  resumeAll(signal?: AbortSignal): Promise<{ scheduler_enabled: boolean }>;
  /** Run now: resolves with the finished run; rejects with SCHEDULE_BUSY when the bot already runs or no slot is free. */
  run(botId: string, id: string, signal?: AbortSignal): Promise<RunInfo>;
  /** PC. */
  remove(botId: string, id: string, signal?: AbortSignal): Promise<{ bot_id: string; id: string; deleted: true }>;
  /** PC: `add`, or `edit` with only what changed from `base`, the input the form was opened with (null for a new one). */
  save(input: ScheduleInput, base: ScheduleInput | null, signal?: AbortSignal): Promise<ScheduleDetail>;
  /** PC: the next fire times of a trigger, for the form. A trigger the specs refuse rejects with SCHEDULE_INVALID. */
  preview(trigger: TriggerInput, signal?: AbortSignal): Promise<SchedulePreview>;
  status(signal?: AbortSignal): Promise<SchedulerStatus>;
  /** PC: the harnesses a schedule can name (`chat harnesses list`, status ready). GAP: the form needs them; no schedules command lists them. */
  harnesses(signal?: AbortSignal): Promise<string[]>;
  subscribe(onEvent: (event: SchedulesEvent) => void): () => void;
}
