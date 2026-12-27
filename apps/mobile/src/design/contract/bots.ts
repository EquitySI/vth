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

export type ProfileFileName = "AGENTS.md" | "SOUL.md" | "MEMORY.md";

export interface SaveResult {
  saved: string[];
  /** Files that changed on disk since they were loaded (`BOT_CONFLICT`); the others were still written. */
  conflicts: ProfileFileName[];
}
