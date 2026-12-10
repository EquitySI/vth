import type {
  BotInfo,
  BotsList,
  Department,
  DepartmentsList,
  MemoryList,
  MemoryFile,
  ChatSession,
  SchedulesList,
  ScheduleDetail,
  SchedulesRuns,
} from "../../../api/types";
import type { Envelope } from "../../../api/transport";

export const mockFatherBot: BotInfo = {
  id: "father",
  name: "Chief of staff",
  description: "Manages every bot, department and schedule and can run the platform.",
  kind: "father",
  enabled: true,
  department: null,
  is_head: false,
  harness: { name: null, model: null, reasoning: null, extra_args: [] },
  platform_access: "read",
  dir: "bots/father",
  created_at: "2026-11-22T05:00:00Z",
  updated_at: "2026-11-22T05:00:00Z",
  stats: {
    skills: 2,
    memory_files: 1,
    memory_bytes: 9,
    files: 0,
    files_bytes: 0,
    over_limit: false,
  },
};

export const mockAnalystBot: BotInfo = {
  id: "analyst",
  name: "Analyst",
  description: "Reads the runs and writes weekly notes.",
  kind: "bot",
  enabled: true,
  department: "research",
  is_head: true,
  harness: { name: "claude", model: "sonnet", reasoning: null, extra_args: [] },
  platform_access: "read",
  dir: "bots/analyst",
  created_at: "2026-11-22T05:00:00Z",
  updated_at: "2026-11-22T05:00:00Z",
  stats: {
    skills: 2,
    memory_files: 3,
    memory_bytes: 4096,
    files: 5,
    files_bytes: 123456,
    over_limit: false,
  },
};

export const mockScoutBot: BotInfo = {
  id: "scout",
  name: "Scout",
  description: "Scouts new ideas and market signals.",
  kind: "bot",
  enabled: true,
  department: "research",
  is_head: false,
  harness: { name: "claude", model: "haiku", reasoning: null, extra_args: [] },
  platform_access: "read",
  dir: "bots/scout",
  created_at: "2026-11-22T05:00:00Z",
  updated_at: "2026-11-22T05:00:00Z",
  stats: {
    skills: 1,
    memory_files: 1,
    memory_bytes: 1024,
    files: 0,
    files_bytes: 0,
    over_limit: false,
  },
};

export const mockHelperBot: BotInfo = {
  id: "helper",
  name: "Helper",
  description: "Unassigned utility bot.",
  kind: "bot",
  enabled: false,
  department: null,
  is_head: false,
  harness: { name: null, model: null, reasoning: null, extra_args: [] },
  platform_access: "none",
  dir: "bots/helper",
  created_at: "2026-11-22T05:00:00Z",
  updated_at: "2026-11-22T05:00:00Z",
  stats: {
    skills: 0,
    memory_files: 1,
    memory_bytes: 100,
    files: 0,
    files_bytes: 0,
    over_limit: false,
  },
};

export const mockBotsList: BotsList = {
  items: [mockFatherBot, mockAnalystBot, mockScoutBot, mockHelperBot],
  total: 4,
};

export const mockResearchDept: Department = {
  id: "research",
  name: "Research",
  description: "Ideas and backtests.",
  head: "analyst",
  members: ["analyst", "scout"],
  position: 0,
  created_at: "2026-11-22T05:00:00Z",
  updated_at: "2026-11-22T05:10:00Z",
};

export const mockOpsDept: Department = {
  id: "ops",
  name: "Operations",
  description: "Execution and live trading.",
  head: null,
  members: [],
  position: 1,
  created_at: "2026-11-22T05:01:00Z",
  updated_at: "2026-11-22T05:01:00Z",
};

export const mockDepartmentsList: DepartmentsList = {
  items: [mockResearchDept, mockOpsDept],
  unassigned: ["helper"],
};

export const mockMemoryList: MemoryList = {
  bot_id: "analyst",
  items: [
    {
      file: "MEMORY.md",
      bytes: 256,
      sha256: "abcdef123456",
      updated_at: "2026-11-22T05:00:00Z",
    },
    {
      file: "weekly-notes.md",
      bytes: 512,
      sha256: "123456abcdef",
      updated_at: "2026-11-22T05:10:00Z",
    },
  ],
  total_bytes: 768,
  limit_bytes: 1048576,
  over_limit: false,
};

export const mockMemoryFile: MemoryFile = {
  bot_id: "analyst",
  file: "MEMORY.md",
  text: "# Memory\n- 2026-11-22: Researched momentum factors.\n",
  bytes: 50,
  sha256: "abcdef123456",
  updated_at: "2026-11-22T05:00:00Z",
};

export const mockBotSession: ChatSession = {
  id: "s_bot_1",
  harness: "claude",
  model: "sonnet",
  reasoning: null,
  conversation_id: "fe6b9bcc-1ae4-4259-bc31-f2bf1d4860c5",
  title: "Weekly Alpha review",
  created_at: "2026-11-22T05:01:42.162184+00:00",
  updated_at: "2026-11-22T05:01:57.165271+00:00",
  message_count: 4,
  bot_id: "analyst",
  schedule_id: null,
};

export const mockScheduledSession: ChatSession = {
  id: "s_8f2a1c3d",
  harness: "claude",
  model: "sonnet",
  reasoning: null,
  conversation_id: "3f7f2b9e-2c41-4a0e-9d8b-6a1d4f3e2c11",
  title: "Morning report",
  created_at: "2026-11-22T02:00:04Z",
  updated_at: "2026-11-22T02:02:41Z",
  message_count: 2,
  bot_id: "analyst",
  schedule_id: "morning-report",
};

/** The envelope of `chat sessions list` as the server sends it (`vt.chat.sessions.list.v1`). */
export function sessionsListEnvelope(
  items: ChatSession[],
): Envelope<{ items: ChatSession[] }> {
  return { ok: true, schema: "vt.chat.sessions.list.v1", data: { items } };
}

// Spec 32 Section 10.3 (ScheduleInfo) and 10.13 (list and runs envelopes).
export const mockMorningSchedule: ScheduleDetail = {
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
  last_run: {
    run_id: "morning-report.20261122T020003Z",
    status: "ok",
    started_at: "2026-11-22T02:00:03Z",
    finished_at: "2026-11-22T02:02:41Z",
  },
  recent_runs: [
    {
      run_id: "morning-report.20261122T020003Z",
      status: "ok",
      started_at: "2026-11-22T02:00:03Z",
      finished_at: "2026-11-22T02:02:41Z",
    },
  ],
  created_at: "2026-11-21T05:00:00Z",
  updated_at: "2026-11-21T05:00:00Z",
  created_by: "user",
  next_runs: [
    "2026-11-23T02:00:00Z",
    "2026-11-24T02:00:00Z",
    "2026-11-25T02:00:00Z",
    "2026-11-26T02:00:00Z",
    "2026-11-27T02:00:00Z",
  ],
};

export const mockHourlySchedule: ScheduleDetail = {
  bot_id: "scout",
  id: "hourly-scan",
  name: "Hourly scan",
  prompt: "Scan the new runs.",
  trigger: {
    kind: "interval",
    minutes: 60,
    anchor: "2026-11-22T05:00:00Z",
  },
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
  next_runs: [],
};

/** A time of day that comes back (Spec 32 Section 7.3): every Monday and Wednesday, with a skipped run in its strip. */
export const mockRepeatSchedule: ScheduleDetail = {
  bot_id: "analyst",
  id: "weekly-digest",
  name: "Weekly digest",
  prompt: "Write the digest of the week.",
  trigger: {
    kind: "repeat",
    repeat: "weekly",
    time: "09:00",
    days: [1, 3],
    month_day: null,
    timezone: "Asia/Ho_Chi_Minh",
  },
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
  last_run: {
    run_id: "weekly-digest.20261123T020001Z",
    status: "ok",
    started_at: "2026-11-23T02:00:01Z",
    finished_at: "2026-11-23T02:03:10Z",
  },
  recent_runs: [
    {
      run_id: "weekly-digest.20261116T020001Z",
      status: "failed",
      started_at: "2026-11-16T02:00:01Z",
      finished_at: "2026-11-16T02:00:09Z",
    },
    {
      run_id: "weekly-digest.20261118T020000Z",
      status: "skipped",
      started_at: "2026-11-18T02:00:00Z",
      finished_at: "2026-11-18T02:00:00Z",
    },
    {
      run_id: "weekly-digest.20261123T020001Z",
      status: "ok",
      started_at: "2026-11-23T02:00:01Z",
      finished_at: "2026-11-23T02:03:10Z",
    },
  ],
  created_at: "2026-11-15T05:00:00Z",
  updated_at: "2026-11-15T05:00:00Z",
  created_by: "user",
  next_runs: [
    "2026-11-25T02:00:00Z",
    "2026-11-30T02:00:00Z",
    "2026-12-02T02:00:00Z",
  ],
};

export const mockSchedulesList: SchedulesList = {
  items: [mockMorningSchedule, mockHourlySchedule],
  total: 2,
  scheduler: { enabled: true, running: false },
};

export const mockMorningRuns: SchedulesRuns = {
  bot_id: "analyst",
  schedule_id: "morning-report",
  items: [
    {
      run_id: "morning-report.20261122T020003Z",
      bot_id: "analyst",
      schedule_id: "morning-report",
      trigger: "schedule",
      actor: "scheduler",
      due_at: "2026-11-22T02:00:00Z",
      started_at: "2026-11-22T02:00:03Z",
      finished_at: "2026-11-22T02:02:41Z",
      status: "ok",
      reason: null,
      late_seconds: 3,
      missed_count: 0,
      session_id: "s_8f2a1c3d",
      message_id: "m_51c0aa27",
      error: null,
      duration_ms: 158000,
    },
  ],
  total: 1,
};

export const mockSchedulesRuns: SchedulesRuns = {
  bot_id: "scout",
  schedule_id: "hourly-scan",
  items: [
    {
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
      error: {
        code: "CONFIG_ERROR",
        message: "Harness 'claude' is disabled in configuration.",
      },
      duration_ms: 7000,
    },
  ],
  total: 1,
};
