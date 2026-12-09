/** Typed fixtures copied from Spec 32 sections 7.3, 7.6, 10.3, 10.11, 10.13 and 10.15. Synthetic data only. */

import type {
  BoardRun,
  RunInfo,
  ScheduleDeleteResult,
  ScheduleDetail,
  ScheduleInfo,
  SchedulePreview,
  ScheduleSaveResult,
  ScheduleState,
  SchedulesBoard,
  SchedulesList,
  SchedulesRuns,
  SchedulerConfig,
  SchedulerStatus,
} from "../../src/api/schedules-types";

export const FIXTURE_SCHEDULE_MORNING: ScheduleInfo = {
  bot_id: "analyst",
  id: "morning-report",
  name: "Morning report",
  prompt: "Write the morning report of yesterday's runs into files/reports/.",
  trigger: { kind: "cron", cron: "0 9 * * 1-5", timezone: "Asia/Ho_Chi_Minh" },
  trigger_text: "Cron 0 9 * * 1-5 (Asia/Ho_Chi_Minh)",
  enabled: true,
  status: "active",
  harness: null,
  model: null,
  reasoning: null,
  misfire: "run-once",
  catchup_minutes: 360,
  timeout_minutes: 30,
  fires_per_day: 1,
  next_run_at: "2026-11-23T02:00:00Z",
  last_run: null,
  recent_runs: [],
  created_at: "2026-11-22T05:00:00Z",
  updated_at: "2026-11-22T05:00:00Z",
  created_by: "bot:lead",
};

export const FIXTURE_SCHEDULE_HOURLY: ScheduleInfo = {
  bot_id: "scout",
  id: "hourly-scan",
  name: "Hourly scan",
  prompt: "Scan the new runs.",
  trigger: { kind: "interval", minutes: 60, anchor: "2026-11-22T05:00:00Z" },
  trigger_text: "Every hour",
  enabled: false,
  status: "paused",
  harness: "claude",
  model: "sonnet",
  reasoning: null,
  misfire: "skip",
  catchup_minutes: 360,
  timeout_minutes: 10,
  fires_per_day: 24,
  next_run_at: null,
  last_run: {
    run_id: "hourly-scan.20261122T060002Z",
    status: "failed",
    started_at: "2026-11-22T06:00:02Z",
    finished_at: "2026-11-22T06:00:09Z",
  },
  recent_runs: [
    {
      run_id: "hourly-scan.20261122T060002Z",
      status: "failed",
      started_at: "2026-11-22T06:00:02Z",
      finished_at: "2026-11-22T06:00:09Z",
    },
  ],
  created_at: "2026-11-22T05:00:00Z",
  updated_at: "2026-11-22T06:30:00Z",
  created_by: "user",
};

/** A repeat trigger made on the screens: every Monday and Wednesday, with a strip of 3 runs, one of them skipped. */
export const FIXTURE_SCHEDULE_REPEAT: ScheduleInfo = {
  bot_id: "analyst",
  id: "weekly-digest",
  name: "Weekly digest",
  prompt: "Write the digest of the week.",
  trigger: { kind: "repeat", repeat: "weekly", time: "09:00", days: [1, 3], month_day: null, timezone: "Asia/Ho_Chi_Minh" },
  trigger_text: "Every Monday and Wednesday at 09:00 (Asia/Ho_Chi_Minh)",
  enabled: true,
  status: "active",
  harness: null,
  model: null,
  reasoning: null,
  misfire: "run-once",
  catchup_minutes: 360,
  timeout_minutes: 30,
  fires_per_day: 1,
  next_run_at: "2026-11-25T02:00:00Z",
  last_run: { run_id: "weekly-digest.20261123T020001Z", status: "ok", started_at: "2026-11-23T02:00:01Z", finished_at: "2026-11-23T02:03:10Z" },
  recent_runs: [
    { run_id: "weekly-digest.20261118T020002Z", status: "failed", started_at: "2026-11-18T02:00:02Z", finished_at: "2026-11-18T02:00:30Z" },
    { run_id: "weekly-digest.20261120T020000Z", status: "skipped", started_at: "2026-11-20T02:00:00Z", finished_at: "2026-11-20T02:00:00Z" },
    { run_id: "weekly-digest.20261123T020001Z", status: "ok", started_at: "2026-11-23T02:00:01Z", finished_at: "2026-11-23T02:03:10Z" },
  ],
  created_at: "2026-11-17T05:00:00Z",
  updated_at: "2026-11-17T05:00:00Z",
  created_by: "user",
};

export const FIXTURE_SCHEDULES_LIST: SchedulesList = {
  items: [FIXTURE_SCHEDULE_MORNING, FIXTURE_SCHEDULE_HOURLY],
  total: 2,
  scheduler: { enabled: true, running: false },
};

export const FIXTURE_SCHEDULE_DETAIL: ScheduleDetail = {
  ...FIXTURE_SCHEDULE_MORNING,
  next_runs: [
    "2026-11-23T02:00:00Z",
    "2026-11-24T02:00:00Z",
    "2026-11-25T02:00:00Z",
    "2026-11-26T02:00:00Z",
    "2026-11-27T02:00:00Z",
  ],
};

export const FIXTURE_SCHEDULE_SAVE: ScheduleSaveResult = {
  ...FIXTURE_SCHEDULE_DETAIL,
  saved: true,
};

export const FIXTURE_SCHEDULE_STATE: ScheduleState = {
  scope: "one",
  schedule: FIXTURE_SCHEDULE_DETAIL,
  scheduler_enabled: true,
};

export const FIXTURE_SCHEDULE_STATE_ALL: ScheduleState = {
  scope: "all",
  schedule: null,
  scheduler_enabled: true,
};

export const FIXTURE_SCHEDULE_DELETE: ScheduleDeleteResult = {
  bot_id: "analyst",
  id: "morning-report",
  deleted: true,
};

export const FIXTURE_RUN: RunInfo = {
  run_id: "hourly-scan.20261122T060002Z",
  bot_id: "scout",
  schedule_id: "hourly-scan",
  trigger: "schedule",
  actor: "scheduler",
  due_at: "2026-11-22T06:00:00Z",
  started_at: "2026-11-22T06:00:02Z",
  finished_at: "2026-11-22T06:00:09Z",
  status: "failed",
  reason: null,
  late_seconds: 2,
  missed_count: 0,
  session_id: "s_1b2c3d4e",
  message_id: null,
  error: { code: "CONFIG_ERROR", message: "Harness 'claude' is disabled in configuration." },
  duration_ms: 7000,
};

export const FIXTURE_SCHEDULES_RUNS: SchedulesRuns = {
  bot_id: "scout",
  schedule_id: "hourly-scan",
  items: [FIXTURE_RUN],
  total: 1,
};

export const FIXTURE_SCHEDULE_PREVIEW: SchedulePreview = {
  trigger: { kind: "repeat", repeat: "weekdays", time: "09:00", days: [], month_day: null, timezone: "Asia/Ho_Chi_Minh" },
  trigger_text: "Every weekday at 09:00 (Asia/Ho_Chi_Minh)",
  fires_per_day: 1,
  next_runs: [
    "2026-11-23T02:00:00Z",
    "2026-11-24T02:00:00Z",
    "2026-11-25T02:00:00Z",
    "2026-11-26T02:00:00Z",
    "2026-11-27T02:00:00Z",
  ],
};

export const FIXTURE_SCHEDULER_STATUS: SchedulerStatus = {
  enabled: true,
  running: true,
  holder: {
    pid: 12345,
    host: "serve",
    started_at: "2026-11-22T05:00:00Z",
    heartbeat_at: "2026-11-22T05:10:30Z",
    version: "0.4.0",
  },
  max_concurrent_runs: 2,
  default_timezone: "UTC",
  active_runs: [
    {
      bot_id: "analyst",
      schedule_id: "morning-report",
      run_id: "morning-report.20261123T020004Z",
      started_at: "2026-11-23T02:00:04Z",
    },
  ],
  counts: { schedules: 3, active: 2, paused: 1, done: 0 },
};

export const FIXTURE_SCHEDULER_CONFIG: SchedulerConfig = {
  schema: "vt.schedules.settings.v1",
  enabled: true,
  max_concurrent_runs: 2,
  default_timezone: "UTC",
  updated_at: "2026-11-22T05:00:00Z",
};

const BOARD_RUN_OK: BoardRun = {
  run_id: "weekly-digest.20261123T020001Z",
  bot_id: "analyst",
  schedule_id: "weekly-digest",
  trigger: "schedule",
  actor: "scheduler",
  due_at: "2026-11-23T02:00:00Z",
  started_at: "2026-11-23T02:00:01Z",
  finished_at: "2026-11-23T02:03:10Z",
  status: "ok",
  reason: null,
  late_seconds: 1,
  missed_count: 0,
  session_id: "s_5d6e7f80",
  message_id: "m_7a8b9c0d",
  error: null,
  duration_ms: 189000,
  bot_name: "Analyst",
  schedule_name: "Weekly digest",
};

const BOARD_RUN_FAILED: BoardRun = {
  ...FIXTURE_RUN,
  bot_name: "Scout",
  schedule_name: "Hourly scan",
};

/** The runs board over 24 hours: two runs, newest first, and one fire time to come. */
export const FIXTURE_SCHEDULES_BOARD: SchedulesBoard = {
  range: "24h",
  from: "2026-11-22T02:00:00Z",
  to: "2026-11-23T08:00:00Z",
  now: "2026-11-23T02:10:00Z",
  schedules: [
    { bot_id: "analyst", bot_name: "Analyst", id: "weekly-digest", name: "Weekly digest", status: "active", trigger_text: "Every Monday and Wednesday at 09:00 (Asia/Ho_Chi_Minh)", next_run_at: "2026-11-25T02:00:00Z" },
    { bot_id: "scout", bot_name: "Scout", id: "hourly-scan", name: "Hourly scan", status: "paused", trigger_text: "Every hour", next_run_at: null },
  ],
  runs: [BOARD_RUN_OK, BOARD_RUN_FAILED],
  upcoming: [{ bot_id: "analyst", schedule_id: "weekly-digest", due_at: "2026-11-25T02:00:00Z" }],
  more: false,
};
