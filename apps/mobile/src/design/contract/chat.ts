import type { AvatarArt } from "./agents";
import type { IsoTime } from "./common";

// The data of an open chat (S-24, Spec 16 section 18.24): `chat sessions show`, `chat search` and what `chat send` says at
// the end. Field names and types are the schemas' (Spec 29, Spec 31 section 6).

export interface ChatSession {
  id: string;
  title: string;
  harness: string;
  model: string;
  /** null: the harness's own. */
  reasoning: string | null;
  /** The agent the chat is with, or null for a plain chat. */
  bot_id: string | null;
  updated_at: IsoTime;
  message_count: number;
  /** `Session.to_dict` has `home` (Spec 29 section 5.1); a session row has `schedule_id` (Spec 32 section 12.6). */
  home: boolean;
  schedule_id: string | null;
}

export interface ChatMessageRow {
  id: string;
  role: "user" | "assistant";
  content: string;
  created_at: IsoTime;
  /** `Message.to_dict` carries these two beside what 18.24 lists (Spec 29 section 5.1). */
  harness: string | null;
  model: string | null;
}

/** The `usage` of a turn's `result` (Spec 30 section 6.10.9): whatever the harness reports. The client shows it with
 * the time it counted from `start`; nothing else of a turn is stored. */
export interface TurnUsage {
  input_tokens?: number | undefined;
  output_tokens?: number | undefined;
  total_cost_usd?: number | undefined;
}

/** The `result` of `chat send`, as far as the screens read it. */
export interface SendResult {
  message: ChatMessageRow;
  usage: TurnUsage | null;
}

export interface ChatBotChoice {
  id: string;
  name: string;
  enabled: boolean;
  /** null or left out: the computer sends none, so the mark is drawn from the name. */
  avatar?: AvatarArt | null | undefined;
}

/** One hit of `chat search`. */
export interface ChatSearchHit {
  session_id: string;
  title: string;
  /** The line of the matching message, cut around the words. */
  snippet: string;
}
