import type { IsoTime } from "./common";

// The data of the Bots list (S-21, Spec 16 section 18.21) and of the bot workspace and the bot view
// (S-22, section 18.22). Field names and types are the schemas' (Spec 31 section 7, Spec 39 section 5).
// A field the specs lack is marked GAP and goes to the pull request as a data-contract gap.

export interface BotHarness {
  /** A key of the harness list, or null: the chat default. */
  name: string | null;
  model: string | null;
}

export interface BotListItem {
  id: string;
  name: string;
  /** What the bot is for, one line. */
  description: string;
  kind: "father" | "bot";
  enabled: boolean;
  department: string | null;
  is_head: boolean;
  harness: BotHarness;
  latest_session: { id: string; title: string; updated_at: IsoTime } | null;
}

export interface DepartmentRow {
  id: string;
  name: string;
  /** The bot id of the head, or null. */
  head: string | null;
}

/** `bots list` and `departments list`; items are in display order (the chief, each department's members, the rest). */
export interface BotsView {
  items: BotListItem[];
  departments: DepartmentRow[];
}

export interface BotSession {
  id: string;
  title: string;
  /** The bot's Home session: always kept, renewed instead of deleted (Spec 39 section 8.1). */
  home: boolean;
  updated_at: IsoTime;
  message_count: number;
  /** The schedule that started the session: it gets a Scheduled badge (Spec 32 section 12.6). */
  schedule_id: string | null;
}

export interface MemoryRow {
  name: string;
  bytes: number;
  updated_at: IsoTime;
}

export interface BotView {
  bot: {
    id: string;
    name: string;
    description: string;
    kind: "father" | "bot";
    enabled: boolean;
    department: string | null;
    /** GAP: `bots show` gives the department id only; the screen writes its name (from `departments list`). */
    department_name: string | null;
    is_head: boolean;
    harness: { name: string | null; model: string | null; reasoning: string | null };
    /** The template the bot was made from (Spec 39 section 1.3), or null. */
    template: string | null;
  };
  /** GAP: 18.22 has skills, memory_files, files and over_limit; `memory_bytes` (how full the 1 MiB is) is the sum of `memory` and is assumed. */
  stats: { skills: number; memory_files: number; files: number; over_limit: boolean; memory_bytes: number };
  sessions: BotSession[];
  memory: MemoryRow[];
}

/** The most memory a bot may hold: 1 MiB (Spec 31 section 2.8). */
export const MEMORY_LIMIT_BYTES = 1_048_576;

export interface ProfileFile {
  text: string;
  bytes: number;
  sha256: string;
  /** The text is the default one (Spec 39 section 5). */
  default: boolean;
}

export type ProfileFileName = "AGENTS.md" | "SOUL.md" | "MEMORY.md";

export interface SkillRow {
  name: string;
  description: string;
  source: "own" | "shared" | "builtin";
  /** Relative to the bot's folder. */
  path: string;
  /** A skill whose SKILL.md does not parse is listed with `valid: false` and its problem. */
  valid: boolean;
  problem: string | null;
}

/** `bots profile show`: the three profile files with their digests, and the skills the bot sees. */
export interface BotProfile {
  bot: string;
  template: string | null;
  files: Record<ProfileFileName, ProfileFile>;
  skills: SkillRow[];
}

/** `bots memory show`. */
export interface MemoryText {
  file: string;
  text: string;
  bytes: number;
  sha256: string;
  updated_at: IsoTime;
}

export interface BotFileRow {
  name: string;
  /** Relative to the bot's files/ folder. */
  path: string;
  type: "file" | "dir" | "symlink" | "other";
  bytes: number | null;
  updated_at: IsoTime;
}

/** `bots files list`: one level of the bot's files/ folder, folders first. */
export interface BotFilesView {
  bot_id: string;
  path: string;
  items: BotFileRow[];
  total_bytes: number;
  limit_bytes: number;
}

/** `bots templates list` (Spec 39 section 6.4). */
export interface BotTemplate {
  id: string;
  version: number;
  name: string;
  description: string;
  skills: string[];
}

export interface HarnessOption {
  name: string;
  ready: boolean;
}

export interface NewBotInput {
  template: string;
  // No id (D-130, Spec 16 section 13.4): `bots create` makes it from the name, and names may repeat.
  /** Empty keeps the template's name. */
  name: string;
  department: string | null;
  /** Empty: the platform default. */
  harness: string | null;
}

/** What the settings popup saves: only what changed (Spec 39 section 8.1). */
export interface BotChanges {
  general?: { name?: string; description?: string; harness?: string | null; model?: string | null; reasoning?: string | null };
  /** A file's new text and the digest it was loaded with (`--if-match`); `overwrite` writes without it. */
  files?: Partial<Record<ProfileFileName, { text: string; sha256: string; overwrite?: boolean }>>;
}

export interface SaveResult {
  saved: string[];
  /** Files that changed on disk since they were loaded (`BOT_CONFLICT`); the others were still written. */
  conflicts: ProfileFileName[];
}

export type BotsEvent = { type: "session"; id: string; session: BotSession };

export interface BotsApi {
  list(signal?: AbortSignal): Promise<BotsView>;
  show(id: string, signal?: AbortSignal): Promise<BotView>;
  /** PC: the profile files and skills (`bots profile show`). */
  profile(id: string, signal?: AbortSignal): Promise<BotProfile>;
  memoryShow(id: string, file: string, signal?: AbortSignal): Promise<MemoryText>;
  /** PC: one level of the bot's files. */
  files(id: string, path: string, signal?: AbortSignal): Promise<BotFilesView>;
  templates(signal?: AbortSignal): Promise<BotTemplate[]>;
  harnesses(signal?: AbortSignal): Promise<HarnessOption[]>;
  create(input: NewBotInput, signal?: AbortSignal): Promise<BotListItem>;
  saveProfile(id: string, changes: BotChanges, signal?: AbortSignal): Promise<SaveResult>;
  /** Live changes: a chat is added to a bot. Returns the way to stop. */
  subscribe(onEvent: (event: BotsEvent) => void): () => void;
}
