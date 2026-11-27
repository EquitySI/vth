/** Types for `vth bots schedules` commands (Spec 32, sections 10.3 and 12.2). */

export type ScheduleSession = "new" | "reuse";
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

export interface ScheduleCronTrigger {
  kind: "cron";
  cron: string;
  timezone: string;
}

export type ScheduleTrigger =
  | ScheduleOnceTrigger
  | ScheduleIntervalTrigger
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
  prompt: string;
  trigger: ScheduleTrigger;
  trigger_text: string;
  enabled: boolean;
  status: ScheduleStatus;
  session: ScheduleSession;
  harness: string | null;
  model: string | null;
  reasoning: string | null;
  misfire: ScheduleMisfire;
  catchup_minutes: number;
  timeout_minutes: number;
  fires_per_day: number;
  next_run_at: string | null;
  last_run: ScheduleLastRun | null;
  session_id: string | null;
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
  trigger: "schedule" | "manual";
  actor: string;
  due_at: string | null;
  started_at: string;
  finished_at: string | null;
  status: RunStatus;
  reason: "missed" | "overlap" | null;
  late_seconds: number;
  missed_count: number;
  session_id: string | null;
  message_id: string | null;
  error: RunError | null;
  duration_ms: number;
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

export interface TriggerInput {
  at?: string;
  every?: string;
  cron?: string;
  tz?: string;
}

export interface ScheduleAddInput {
  bot: string;
  id: string;
  prompt: string;
  name?: string;
  trigger: TriggerInput;
  session?: ScheduleSession;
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
  name?: string;
  trigger?: TriggerInput;
  session?: ScheduleSession;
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
