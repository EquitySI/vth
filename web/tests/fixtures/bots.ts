/** Typed fixtures copied from Spec 31 section 7 for testing. */

import type {
  AgentShowResponse,
  AuditLine,
  BotInfo,
  BotsAuditResponse,
  BotsListResponse,
  Department,
  DepartmentsListResponse,
  FilesListResponse,
  MemoryListResponse,
  SkillsListResponse,
} from "../../src/api/bots-types";

export const FIXTURE_FATHER: BotInfo = {
  id: "father",
  name: "Father",
  description: "Manages every bot and department and can run the platform.",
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

export const FIXTURE_BOT_ANALYST: BotInfo = {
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

export const FIXTURE_BOT_SCOUT: BotInfo = {
  id: "scout",
  name: "Scout",
  description: "Finds alpha ideas.",
  kind: "bot",
  enabled: true,
  department: "research",
  is_head: false,
  harness: { name: "claude", model: "haiku", reasoning: null, extra_args: [] },
  platform_access: "read",
  dir: "bots/scout",
  created_at: "2026-11-22T05:01:00Z",
  updated_at: "2026-11-22T05:01:00Z",
  stats: {
    skills: 1,
    memory_files: 1,
    memory_bytes: 500,
    files: 1,
    files_bytes: 1000,
    over_limit: false,
  },
};

export const FIXTURE_BOT_HELPER: BotInfo = {
  id: "helper",
  name: "Helper",
  description: "General assistant.",
  kind: "bot",
  enabled: false,
  department: null,
  is_head: false,
  harness: { name: "agy", model: "flash", reasoning: null, extra_args: [] },
  platform_access: "none",
  dir: "bots/helper",
  created_at: "2026-11-22T05:02:00Z",
  updated_at: "2026-11-22T05:02:00Z",
  stats: {
    skills: 0,
    memory_files: 1,
    memory_bytes: 10,
    files: 0,
    files_bytes: 0,
    over_limit: false,
  },
};

export const FIXTURE_DEPT_RESEARCH: Department = {
  id: "research",
  name: "Research",
  description: "Ideas and backtests.",
  head: "analyst",
  members: ["analyst", "scout"],
  position: 0,
  created_at: "2026-11-22T05:00:00Z",
  updated_at: "2026-11-22T05:10:00Z",
};

export const FIXTURE_DEPT_OPS: Department = {
  id: "ops",
  name: "Operations",
  description: "Execution and live trading.",
  head: null,
  members: [],
  position: 1,
  created_at: "2026-11-22T05:05:00Z",
  updated_at: "2026-11-22T05:05:00Z",
};

export const FIXTURE_BOTS_LIST: BotsListResponse = {
  items: [FIXTURE_FATHER, FIXTURE_BOT_ANALYST, FIXTURE_BOT_SCOUT, FIXTURE_BOT_HELPER],
  total: 4,
};

export const FIXTURE_DEPARTMENTS_LIST: DepartmentsListResponse = {
  items: [FIXTURE_DEPT_RESEARCH, FIXTURE_DEPT_OPS],
  unassigned: ["helper"],
};

export const FIXTURE_BOTS_LIST_ONLY_FATHER: BotsListResponse = {
  items: [FIXTURE_FATHER],
  total: 1,
};

export const FIXTURE_DEPARTMENTS_LIST_EMPTY: DepartmentsListResponse = {
  items: [],
  unassigned: [],
};

export const FIXTURE_AGENT_SHOW: AgentShowResponse = {
  bot_id: "analyst",
  text: "# Analyst instructions\nReads runs.",
  bytes: 35,
  sha256: "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
  updated_at: "2026-11-22T05:00:00Z",
};

export const FIXTURE_SKILLS_LIST: SkillsListResponse = {
  bot_id: "analyst",
  items: [
    {
      name: "weekly-report",
      description: "Write the weekly report of the research runs into files/reports/.",
      bytes: 128,
      sha256: "abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789",
      updated_at: "2026-11-22T05:00:00Z",
      valid: true,
      problem: null,
    },
  ],
};

export const FIXTURE_MEMORY_LIST: MemoryListResponse = {
  bot_id: "analyst",
  items: [
    {
      file: "MEMORY.md",
      bytes: 18,
      sha256: "fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210",
      updated_at: "2026-11-22T05:00:00Z",
    },
  ],
  total_bytes: 18,
  limit_bytes: 1048576,
  over_limit: false,
};

export const FIXTURE_FILES_LIST: FilesListResponse = {
  bot_id: "analyst",
  path: "",
  items: [
    {
      name: "notes.txt",
      path: "notes.txt",
      type: "file",
      bytes: 42,
      updated_at: "2026-11-22T05:00:00Z",
    },
  ],
  total_bytes: 42,
  limit_bytes: 209715200,
};

export const FIXTURE_AUDIT_LINE: AuditLine = {
  ts: "2026-11-22T05:00:00.000Z",
  kind: "mutation",
  actor: "user",
  origin: "local",
  command: "bots create",
  target: "analyst",
  ok: true,
  code: null,
  exit: null,
  duration_ms: 15,
};

export const FIXTURE_AUDIT_LIST: BotsAuditResponse = {
  items: [FIXTURE_AUDIT_LINE],
  total: 1,
};
