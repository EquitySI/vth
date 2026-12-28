/** Types for `vth bots schedules` commands (Spec 32, sections 7.3, 10.3, 10.15, 10.17 and 12.2). */

/** What a schedule runs: a prompt as a chat turn, or a command registered for the bot, with no agent (Spec 32 section 7.2). */
export type ScheduleKind = "agent" | "command";

export type ScheduleMisfire = "run-once" | "skip";
export type ScheduleStatus = "active" | "paused" | "done" | "bot-disabled" | "scheduler-paused";
export type RunStatus = "running" | "ok" | "failed" | "timeout" | "skipped";

export interface ScheduleOnceTrigger {
  kind: "once";
  at: string;
  timezone: string;
}

export interface ScheduleIntervalTrigger {
  kind: "interval";
  minutes: number;
  anchor: string;
}

export type ScheduleRepeat = "daily" | "weekdays" | "weekly" | "monthly";

/** A time of day that comes back (Spec 32 section 7.3). `days` are 0 (Sunday) to 6, ascending, for `weekly` only;
 * `month_day` is 1 to 31 for `monthly` and null for the others. */
export interface ScheduleRepeatTrigger {
  kind: "repeat";
  repeat: ScheduleRepeat;
  time: string;
  days: number[];
  month_day: number | null;
  timezone: string;
}

/** Made at the terminal or by a bot; the screens show it and never edit its expression (D-133). */
export interface ScheduleCronTrigger {
  kind: "cron";
  cron: string;
  timezone: string;
}

export type ScheduleTrigger =
  | ScheduleOnceTrigger
  | ScheduleIntervalTrigger
  | ScheduleRepeatTrigger
  | ScheduleCronTrigger;

export interface ScheduleLastRun {
  run_id: string;
  status: RunStatus;
  started_at: string;
  finished_at: string | null;
}

export interface ScheduleInfo {
  bot_id: string;
  id: string;
  name: string;
  /** Left out for an `agent` schedule, whose answer is unchanged. */
  kind?: ScheduleKind;
  /** The name of the registered command, for a `command` schedule only. */
  command?: string;
  /** Where a `command` schedule runs: `main` or a worker's node id. */
  on?: string;
  /** Null for a `command` schedule. */
  prompt: string | null;
  trigger: ScheduleTrigger;
  trigger_text: string;
  enabled: boolean;
  status: ScheduleStatus;
  harness: string | null;
  model: string | null;
  reasoning: string | null;
  misfire: ScheduleMisfire;
  catchup_minutes: number;
  timeout_minutes: number;
  fires_per_day: number;
  next_run_at: string | null;
  last_run: ScheduleLastRun | null;
  /** The newest 8 runs, skipped ones included, oldest first (D-129). */
  recent_runs: ScheduleLastRun[];
  created_at: string;
  updated_at: string;
  created_by: string;
}

export interface ScheduleDetail extends ScheduleInfo {
  next_runs: string[];
}

export interface SchedulerBrief {
  enabled: boolean;
  running: boolean;
}

export interface SchedulesList {
  items: ScheduleInfo[];
  total: number;
  scheduler: SchedulerBrief;
}

export interface ScheduleSaveResult extends ScheduleDetail {
  saved: boolean;
}

export interface ScheduleStateOne {
  scope: "one";
  schedule: ScheduleDetail;
  scheduler_enabled: boolean;
}

export interface ScheduleStateAll {
  scope: "all";
  schedule: null;
  scheduler_enabled: boolean;
}

export type ScheduleState = ScheduleStateOne | ScheduleStateAll;

export interface ScheduleDeleteResult {
  bot_id: string;
  id: string;
  deleted: boolean;
}

export interface RunError {
  code: string;
  message: string;
}

export interface RunInfo {
  run_id: string;
  bot_id: string;
  schedule_id: string;
  /** Left out by a PC older than the command schedules: `agent`. */
  kind?: ScheduleKind;
  trigger: "schedule" | "manual";
  actor: string;
  due_at: string | null;
  started_at: string;
  finished_at: string | null;
  status: RunStatus;
  /** `placement`: the worker the schedule names was not ready; `error` says why. */
  reason: "missed" | "overlap" | "placement" | null;
  late_seconds: number;
  missed_count: number;
  session_id: string | null;
  message_id: string | null;
  error: RunError | null;
  duration_ms: number;
  /** The program's exit code when a command run ended by itself; null otherwise. */
  exit_code?: number | null;
  /** The run log of a command run that started; null otherwise. */
  log?: string | null;
  /** The worker a command run was sent to, and its job in the job registry; null on the main. */
  node_id?: string | null;
  job_id?: string | null;
}

/** `bots schedules log` (`vt.bots.schedules.log.v1`): the last lines of one command run, secrets already removed. */
export interface ScheduleRunLog {
  bot_id: string;
  run_id: string;
  schedule_id: string;
  status: RunStatus;
  exit_code: number | null;
  lines: string[];
  tail: number | null;
}

export interface SchedulesRuns {
  bot_id: string;
  schedule_id: string | null;
  items: RunInfo[];
  total: number;
}

export interface SchedulePreview {
  trigger: ScheduleTrigger;
  trigger_text: string;
  fires_per_day: number;
  next_runs: string[];
}

export interface SchedulerHolder {
  pid: number;
  host: string;
  started_at: string;
  heartbeat_at: string;
  version: string;
}

export interface ActiveScheduleRun {
  bot_id: string;
  schedule_id: string;
  run_id: string;
  started_at: string;
}

export interface SchedulerCounts {
  schedules: number;
  active: number;
  paused: number;
  done: number;
}

export interface SchedulerStatus {
  enabled: boolean;
  running: boolean;
  holder: SchedulerHolder | null;
  max_concurrent_runs: number;
  default_timezone: string;
  active_runs: ActiveScheduleRun[];
  counts: SchedulerCounts;
}

export interface SchedulerConfig {
  schema: string;
  enabled: boolean;
  max_concurrent_runs: number;
  default_timezone: string;
  updated_at: string | null;
}

/** What the form says about when: one of `at`, `every`, `repeat` (with `time` and `days` or `monthDay`) or `cron`.
 * `days` is the `--days` list: `mon,wed` (any case) or `0` to `6`. */
export interface TriggerInput {
  at?: string;
  every?: string;
  repeat?: ScheduleRepeat;
  time?: string;
  days?: string;
  monthDay?: number;
  cron?: string;
  tz?: string;
}

export interface ScheduleAddInput {
  bot: string;
  /** Left out: the command makes the id from the name (D-130). */
  id?: string;
  /** What the agent does; left out with `command`, which refuses it. */
  prompt?: string;
  /** The registered command to run: makes a `command` schedule. */
  command?: string;
  /** `main` or a worker, by its node id or name (`--on`); only with `command`. */
  on?: string;
  name?: string;
  trigger: TriggerInput;
  harness?: string;
  model?: string;
  reasoning?: string;
  misfire?: ScheduleMisfire;
  catchup?: string;
  timeout?: string;
  paused?: boolean;
  dryRun?: boolean;
}

export interface ScheduleEditInput {
  prompt?: string;
  /** Another registered command, for a `command` schedule only. */
  command?: string;
  /** Another place for a `command` schedule: `main` or a worker (`--on`). */
  on?: string;
  name?: string;
  trigger?: TriggerInput;
  harness?: string;
  model?: string;
  reasoning?: string;
  misfire?: ScheduleMisfire;
  catchup?: string;
  timeout?: string;
  clearHarness?: boolean;
  clearModel?: boolean;
  clearReasoning?: boolean;
  dryRun?: boolean;
}

/** A run with the names a list of many schedules needs (Spec 32 section 10.15). */
export interface BoardRun extends RunInfo {
  bot_name: string;
  schedule_name: string;
}

export interface BoardSchedule {
  bot_id: string;
  bot_name: string;
  id: string;
  name: string;
  status: ScheduleStatus;
  trigger_text: string;
  next_run_at: string | null;
}

export interface BoardUpcoming {
  bot_id: string;
  schedule_id: string;
  due_at: string;
}

export type BoardRange = "24h" | "7d";

/** `bots schedules board` (`vt.bots.schedules.board.v1`). */
export interface SchedulesBoard {
  range: BoardRange;
  from: string;
  to: string;
  now: string;
  schedules: BoardSchedule[];
  /** Newest first, at most 1 000; `more` is true when more matched. */
  runs: BoardRun[];
  upcoming: BoardUpcoming[];
  more: boolean;
}
