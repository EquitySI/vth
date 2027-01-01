/** The types of the `chat` calls (`chat.ts`). */
export interface HarnessInfo {
  name: string;
  display_name: string;
  /** `no_plugin`: nothing on this PC serves the harness; a chat, an agent, a schedule or the default still names it. A vth
   * from before the harness plugins sends no such row. */
  status: "ready" | "not_detected" | "disabled" | "planned" | "no_plugin";
  detected: boolean;
  path: string | null;
  version: string | null;
  enabled: boolean;
  default_model: string;
  extra_args: string[];
  login_hint?: string | null;
  last_turn?: { ok: boolean; at: string; code: string | null; message: string | null } | null;
}

export interface ModelInfo {
  id: string;
  name: string;
  description?: string;
  is_default: boolean;
  reasoning_levels?: string[];
  source?: string;
}

export interface ChatModelsResult {
  harness: string;
  items: ModelInfo[];
  source: string;
  note?: string | null;
}

export interface ChatReasoningResult {
  harness: string;
  model?: string | null;
  items: string[];
  source: string;
  note?: string | null;
}

export interface ChatSession {
  id: string;
  harness: string;
  model: string;
  reasoning?: string | null;
  conversation_id: string | null;
  title: string;
  created_at: string;
  updated_at: string;
  message_count: number;
  bot_id: string | null;
  schedule_id: string | null;
  /** What the chat is doing; null before its first turn, absent from an older server. */
  work?: { state: "working" | "waiting" | "done" | "failed"; activity: string | null; since: string; needs: unknown } | null;
}

export interface ChatSessionsResult {
  items: ChatSession[];
  /** Three sentences by what the home has; absent from an older server. */
  suggestions?: { basis: string; items: string[] } | null;
}

export interface ChatMessage {
  id: string;
  session_id: string;
  role: "user" | "assistant";
  content: string;
  created_at: string;
  usage?: Record<string, unknown> | null;
  /** The files of a question; null for an answer, absent from an older server. */
  attachments?: { name: string; kind: string; mime: string; bytes: number; sha256: string; present: boolean }[] | null;
  /** The agent that sent the question and the chat it sent from; null otherwise, absent from an older server. */
  from_agent?: { bot_id: string | null; session_id: string | null } | null;
}

/** A picture of a session, `img:<id>` in an answer: its bytes only when it was asked for by its id. */
export interface ChatPicture {
  id: string;
  ref: string;
  state: "ready" | "too_large" | "not_picture";
  mime?: string;
  bytes?: number;
  width?: number | null;
  height?: number | null;
  base64?: string;
}

export interface ChatSearchResult {
  message_id: string;
  session_id: string;
  session_title: string;
  harness: string;
  model: string;
  role: string;
  content: string;
  created_at: string;
}

export interface ChatSendBody {
  sessionId?: string | null;
  prompt: string;
  harness?: string;
  model?: string;
  reasoning?: string;
  isNew?: boolean;
  bot?: string;
}
