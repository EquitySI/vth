import type {
  BotInfo,
  BotsList,
  Department,
  DepartmentsList,
  MemoryList,
  MemoryFile,
  ChatSession,
} from "../../../api/types";

export const mockFatherBot: BotInfo = {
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
};
