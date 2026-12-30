/** Types for the Bot mode API (Spec 31, section 7). */

export type BotKind = "father" | "bot";
export type PlatformAccess = "read" | "none";

export interface BotHarness {
  name: string | null;
  model: string | null;
  reasoning: string | null;
  extra_args: string[];
}

export interface BotStats {
  skills: number;
  memory_files: number;
  memory_bytes: number;
  files: number;
  files_bytes: number;
  over_limit: boolean;
}

/** The mark of an agent (`avatar` of `bots list` and `bots show`): the picture without its content, or null for a drawn mark. */
export interface BotAvatar {
  style: number;
  tint: number | null;
  /** A colour of one's own, `#rrggbb`; an older PC does not send it. */
  custom?: string | null;
  picture: { mime: string; bytes: number; sha256: string; path: string } | null;
}

export interface BotInfo {
  id: string;
  name: string;
  description: string;
  kind: BotKind;
  enabled: boolean;
  department: string | null;
  is_head: boolean;
  harness: BotHarness;
  platform_access: PlatformAccess;
  /** The template the bot was made from (`bots show` and `bots list` answer it, Spec 39 section 1.3), or null. */
  template?: string | null;
  dir: string;
  created_at: string;
  updated_at: string;
  stats: BotStats;
  /** Its mark; an older PC does not send it. */
  avatar?: BotAvatar | null;
  /** `bots list` only: a turn of the agent runs on the PC. */
  replying?: boolean;
  /** `bots list` only: the agent has schedules and every one of them is paused. */
  paused?: boolean;
  /** `bots list` only: the time of its newest answer in the chat, or null. */
  last_spoke_at?: string | null;
}

export interface BotsListResponse {
  items: BotInfo[];
  total: number;
}

export interface Department {
  id: string;
  name: string;
  description: string;
  head: string | null;
  members: string[];
  position: number;
  created_at: string;
  updated_at: string;
}

export interface DepartmentsListResponse {
  items: Department[];
  unassigned: string[];
}

export interface BotDeleteResponse {
  id: string;
  deleted: boolean;
  purged: boolean;
  trash: string | null;
}

export interface BotMoveResponse {
  bot: BotInfo;
  from: string | null;
  to: string | null;
  position: number | null;
}

export interface AgentShowResponse {
  bot_id: string;
  text: string;
  bytes: number;
  sha256: string;
  updated_at: string;
}

export interface AgentSetResponse {
  bot_id: string;
  bytes: number;
  sha256: string;
  updated_at: string;
}

export interface SkillListItem {
  name: string;
  description: string;
  bytes: number;
  sha256: string;
  updated_at: string;
  valid: boolean;
  problem: string | null;
}

export interface SkillsListResponse {
  bot_id: string;
  items: SkillListItem[];
}

export interface SkillShowResponse {
  bot_id: string;
  name: string;
  description: string;
  text: string;
  bytes: number;
  sha256: string;
  updated_at: string;
}

export interface SkillSetResponse {
  bot_id: string;
  name: string;
  description: string;
  bytes: number;
  sha256: string;
  updated_at: string;
  created: boolean;
}

export interface SkillDeleteResponse {
  bot_id: string;
  name: string;
  deleted: boolean;
}

export interface MemoryListItem {
  file: string;
  bytes: number;
  sha256: string;
  updated_at: string;
}

export interface MemoryListResponse {
  bot_id: string;
  items: MemoryListItem[];
  total_bytes: number;
  limit_bytes: number;
  over_limit: boolean;
}

export interface MemoryShowResponse {
  bot_id: string;
  file: string;
  text: string;
  bytes: number;
  sha256: string;
  updated_at: string;
}

export interface MemorySetResponse {
  bot_id: string;
  file: string;
  bytes: number;
  sha256: string;
  updated_at: string;
  created: boolean;
}

export interface MemoryAppendResponse {
  bot_id: string;
  file: string;
  line: string;
  bytes: number;
  sha256: string;
  updated_at: string;
}

export interface MemoryDeleteResponse {
  bot_id: string;
  file: string;
  deleted: boolean;
}

export interface FileListItem {
  name: string;
  path: string;
  type: "file" | "dir" | "symlink" | "other";
  bytes: number | null;
  updated_at: string;
}

export interface FilesListResponse {
  bot_id: string;
  path: string;
  items: FileListItem[];
  total_bytes: number;
  limit_bytes: number;
}

export interface FileReadResponse {
  bot_id: string;
  path: string;
  encoding: "utf-8" | "base64";
  content: string;
  bytes: number;
  sha256: string;
  updated_at: string;
}

export interface FileWriteResponse {
  bot_id: string;
  path: string;
  bytes: number;
  sha256: string;
  updated_at: string;
  created: boolean;
}

export interface FileDeleteResponse {
  bot_id: string;
  path: string;
  deleted: boolean;
}

export interface AuditLine {
  ts: string;
  kind: "mutation" | "command" | "refused";
  actor: string;
  origin: "local" | "remote";
  command: string | null;
  target: string | null;
  ok: boolean;
  code: string | null;
  exit: number | null;
  duration_ms: number;
}

export interface BotsAuditResponse {
  items: AuditLine[];
  total: number;
}

export interface DepartmentDeleteResponse {
  id: string;
  deleted: boolean;
  moved_to: string | null;
  unassigned: string[];
}

export interface BotCreateInput {
  /** Left out, the command makes the id from the name (D-130). */
  id?: string;
  name?: string;
  description?: string;
  department?: string;
  harness?: string;
  model?: string;
  reasoning?: string;
  platformAccess?: PlatformAccess;
  args?: string[];
}

export interface BotEditInput {
  name?: string;
  description?: string;
  harness?: string;
  model?: string;
  clearModel?: boolean;
  reasoning?: string;
  clearReasoning?: boolean;
  platformAccess?: PlatformAccess;
  args?: string[];
  clearArgs?: boolean;
}

export interface DepartmentCreateInput {
  id: string;
  name?: string;
  description?: string;
  position?: number;
}

export interface DepartmentEditInput {
  name?: string;
  description?: string;
  head?: string;
  clearHead?: boolean;
  position?: number;
}
