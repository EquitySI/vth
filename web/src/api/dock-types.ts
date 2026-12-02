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
