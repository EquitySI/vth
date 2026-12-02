/** Types of the Bot Dock (spec 26 section 9.2): the Home session, renew, harness change and page context. */
import type { ChatMessage, ChatSession } from "./commands";

/** A chat session with the Home fields of `vt.chat.sessions.*`. */
export interface DockSession extends ChatSession {
  /** True for the one current Home session of a bot. */
  home: boolean;
  /** UTC time a renewed Home ended; null for every other session. */
  home_until: string | null;
}

/**
 * What the `start` event and the result of `chat send --context-url` say about the page block:
 * the facts, never the text.
 */
export interface DockContextEvent {
  url: string;
  kind: string;
  summary: string[];
  bytes: number;
  truncated: boolean;
  redacted: number;
  /** The harness that got the block. */
  sent_to: string | null;
}

/** What a stored user message keeps: the facts and the exact block that was sent. */
export interface DockContextRecord extends DockContextEvent {
  ids?: Record<string, string>;
  text: string;
}

/** A stored message with the fields the Home change added. */
export interface DockMessage extends ChatMessage {
  harness?: string | null;
  model?: string | null;
  /** Null when no page context was sent with the message. */
  context?: DockContextRecord | null;
}

export interface SessionHome {
  session: DockSession;
  created: boolean;
}

export interface SessionRenew {
  home: DockSession;
  previous: DockSession | null;
}

export interface SessionHarnessChange {
  session: DockSession;
  /** True when the harness changed: the new one does not see the earlier messages. */
  conversation_reset: boolean;
}

export interface DockSessionDetail {
  session: DockSession;
  messages: DockMessage[];
}

/** The state of the dock, kept in `localStorage` under `vt-dock`. */
export interface DockState {
  open: boolean;
  width: number;
  /** The bot the dock shows. */
  bot: string;
  /** The session last open for each bot; a bot without an entry opens on its Home. */
  sessionByBot: Record<string, string>;
  /** Whether the page context goes with each prompt. */
  sendContext: boolean;
}

/** One file of a bot profile as `bots profile show` and `bots soul` return it (spec 39 sections 5.1 and 5.2). */
export interface ProfileFile {
  text: string;
  bytes: number;
  sha256: string;
  /** True when the bytes are the default text of the file. */
  default: boolean;
}

export type ProfileFileName = "AGENTS.md" | "SOUL.md" | "MEMORY.md";

export type SkillSource = "own" | "shared" | "builtin";

export interface ProfileSkill {
  name: string;
  description: string;
  source: SkillSource;
  /** Relative to the bot directory. */
  path: string;
}

/** `vt.bots.profile.v1`: everything the config popup needs in one call. */
export interface BotProfile {
  bot: string;
  /** The template the bot was made from, or null. */
  template: string | null;
  files: Record<ProfileFileName, ProfileFile>;
  skills: ProfileSkill[];
}

/** `vt.bots.soul.v1`. */
export interface SoulResponse extends ProfileFile {
  bot: string;
  file: "SOUL.md";
}

/** An item of `bots skills list` with the fields layout 2 adds (spec 39 section 7.3). */
export interface DockSkillItem {
  name: string;
  description: string;
  bytes: number;
  sha256: string;
  updated_at: string;
  valid: boolean;
  problem: string | null;
  source: SkillSource;
  path: string;
}

export interface BotTemplateItem {
  id: string;
  version: number;
  name: string;
  description: string;
  skills: string[];
}

/** `vt.bots.templates.show.v1`. */
export interface BotTemplateDetail extends BotTemplateItem {
  agents_md: string;
  soul_md: string;
  memory_md: string;
}

export interface SharedSkillItem {
  name: string;
  description: string;
  bytes: number;
  sha256: string;
  updated_at: string;
  valid: boolean;
  problem: string | null;
  source: "shared";
  path: string;
}

export interface SharedSkillDetail {
  name: string;
  description: string;
  text: string;
  bytes: number;
  sha256: string;
  updated_at: string;
  source: "shared";
  path: string;
}

export interface SharedSkillSetResponse {
  name: string;
  description: string;
  bytes: number;
  sha256: string;
  updated_at: string;
  created: boolean;
  source: "shared";
  path: string;
}

export interface BotFromTemplateInput {
  id: string;
  template: string;
  name?: string;
  description?: string;
  department?: string;
  harness?: string;
  model?: string;
  reasoning?: string;
}
