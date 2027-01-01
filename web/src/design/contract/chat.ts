import type { AvatarArt } from "./agents";
import type { IsoTime } from "./common";

// The data of Chat (S-24, Spec 16 section 18.24): `chat sessions list`, `chat sessions show`, the streamed
// `chat send` and `chat harnesses list`. Field names and types are the schemas' (Spec 29, Spec 31 section 6).
// A field the specs lack is marked GAP and goes to the pull request as a data-contract gap.

export interface ChatSession {
  id: string;
  title: string;
  harness: string;
  model: string;
  /** The bot the session talks to, or null for a plain chat. */
  bot_id: string | null;
  updated_at: IsoTime;
  message_count: number;
  /** `Session.to_dict` has `home` (Spec 29 section 5.1); a session row has `schedule_id` (Spec 32 section 12.6). */
  home: boolean;
  schedule_id: string | null;
  /** GAP: the run that opened the session, for the line at the top of the chat; a session row has the id only. */
  schedule_run?: { schedule_name: string; started_at: IsoTime; trigger: "schedule" | "manual" } | null | undefined;
}

/** What was sent along with a message from a page (Spec 39 section 9.4); only the PC sends it. */
export interface ChatContext {
  /** The page's address in the app: its path and query string. */
  url: string;
  kind: string;
  summary: string[];
  bytes: number;
  truncated: boolean;
  redacted: number;
  sent_to: string | null;
}

/** Who sent a question that an agent sent (`from_agent` of `chat sessions show`): the agent and the chat it sent from,
 * both null for a question from before they were kept; the chat is null too once it is deleted. */
export interface FromAgent {
  bot_id: string | null;
  session_id: string | null;
}

export interface ChatMessageRow {
  id: string;
  role: "user" | "assistant";
  content: string;
  created_at: IsoTime;
  /** `Message.to_dict` carries these three beside what 18.24 lists (Spec 29 section 5.1). */
  harness: string | null;
  model: string | null;
  context: ChatContext | null;
  /** The usage stored with an answer; null for a question and for a harness that did not say. */
  usage?: TurnUsage | null | undefined;
  /** The files sent with a question; null for an answer and for a message from before the PC kept them. */
  attachments?: ChatAttachment[] | null | undefined;
  /** Null for a question of a person, for an answer and for a scheduled run; absent from an older server. */
  from_agent?: FromAgent | null | undefined;
}

/** A file of a stored question (Spec 29 section 5.4). The PC gives no path and no content. */
export interface ChatAttachment {
  name: string;
  /** `image`, `text`, `pdf` or `data`. */
  kind: string;
  bytes: number;
  /** The session still holds this file. */
  present: boolean;
}

/** One row of a turn as `chat send` streams it and `chat sessions show` returns it. The id is the row's place in its
 * turn ("1", "2"...), so a session's rows are told apart by `message_id` too. */
export interface StoredItem {
  id: string;
  kind: "reasoning" | "tool" | "agent" | "notice";
  at: IsoTime;
  /** The question of the turn; absent while the turn streams. */
  message_id?: string | undefined;
  text?: string | undefined;
  name?: string | undefined;
  input?: string | undefined;
  output?: string | undefined;
  reply?: string | undefined;
  state?: string | undefined;
  /** How long a tool call took, in milliseconds; absent while it runs and for a call stored without its time. */
  ms?: number | undefined;
  /** The chat that a hand-over between agents opened; absent while it has none, and for any other row. */
  session_id?: string | undefined;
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

export type ChatTurnState = "idle" | "sending" | "streaming" | "done" | "failed" | "cancelled";

export interface ChatTurn {
  state: ChatTurnState;
  text: string;
  error: string | null;
}

export const IDLE_TURN: ChatTurn = { state: "idle", text: "", error: null };

export interface ChatBotChoice {
  id: string;
  name: string;
  enabled: boolean;
  /** Its generated mark (`bots avatar`); left out, the default of the name. */
  avatar?: AvatarArt | undefined;
  /** Its picture as a data URI, when the owner gave one. */
  picture?: string | null | undefined;
}

export interface ChatView {
  sessions: ChatSession[];
  /** The open chat. `items` are the rows of its turns, each with the question it belongs to; none while the read had none. */
  active: { session: ChatSession; messages: ChatMessageRow[]; items?: StoredItem[] | undefined } | null;
  turn: ChatTurn;
  harness_ready: boolean;
  /** The sign-in command is `login_hint` of `chat harnesses list` (Spec 16 section 18.24, Spec 29 section 4.1). */
  harness: { name: string; login_hint: string | null };
  /** GAP: the sessions name their bot by id; the real client reads `bots list` for the names, the new chat select and a disabled bot. */
  bots: ChatBotChoice[];
  /** The choices of the harness and model pickers of every session, a bot's included (PC): `chat send --harness
   * --model`. */
  harnesses: HarnessChoice[];
  /** What Attach offers as page context (PC): the newest rows of `runs list` and `data list`. */
  page_contexts: PageContextChoice[];
  /** `server.name` of `remote status`, for the line under the composer; null while the remote server is off. */
  server_name: string | null;
  /** What an empty chat offers: the three sentences of `suggestions` of `chat sessions list` (Spec 29 section 5.5). */
  suggestions: string[];
}

/** A run or a dataset whose address can go with a message as its page context: `--context-url`, one a message. */
export interface PageContextChoice {
  kind: "run" | "dataset";
  url: string;
  label: string;
  detail: string;
}

/** One hit of `chat search`. */
export interface ChatSearchHit {
  session_id: string;
  title: string;
  bot_id: string | null;
  updated_at: IsoTime;
  /** GAP: Spec 29 says search runs over sessions and messages but gives no hit shape; a line of the matching message is assumed. */
  snippet: string;
}

export interface HarnessChoice {
  name: string;
  display_name: string;
  ready: boolean;
  /** Why a harness that is not ready cannot be picked: not detected, disabled, or sign-in needed. */
  reason: string | null;
  login_hint: string | null;
  /** The items of `chat models` for this harness (Spec 30 section 6.10.9); "default" leaves the choice to it. The client joins the two commands. */
  models: string[];
  /** What `chat models` says of each model; none for a harness that cannot answer. */
  model_details?: ModelDetail[] | undefined;
}

/** What `chat models` says of a model, for the composer's model popover and its usage ring. */
export interface ModelDetail {
  id: string;
  name: string;
  note: string;
  /** The model the harness picks when none is asked for. */
  default: boolean;
  /** The tokens the model's context holds; null when the harness does not tell. */
  context_window: number | null;
}

export interface NewChatInput {
  bot_id: string | null;
  /** A plain chat only: the bot's own configuration decides for a bot. */
  harness: string | null;
}

export type ChatEvent =
  | { type: "turn"; session_id: string; turn: ChatTurn }
  | { type: "message"; session_id: string; message: ChatMessageRow }
  /** A new or changed row of a turn another client runs, which the client reads while the chat works (Spec 16 section 18.24). */
  | { type: "item"; session_id: string; item: StoredItem }
  | { type: "session"; session: ChatSession };

export interface ChatApi {
  /** The sessions and the messages of one: `sessionId` null opens the newest. */
  view(sessionId: string | null, signal?: AbortSignal): Promise<ChatView>;
  search(query: string, signal?: AbortSignal): Promise<ChatSearchHit[]>;
  harnesses(signal?: AbortSignal): Promise<HarnessChoice[]>;
  newSession(input: NewChatInput, signal?: AbortSignal): Promise<ChatSession>;
  rename(id: string, title: string, signal?: AbortSignal): Promise<ChatSession>;
  /** The current Home of a bot is refused with BOT_FORBIDDEN. */
  remove(id: string, signal?: AbortSignal): Promise<{ id: string; deleted: true }>;
  /**
   * Sends a message and streams the reply: `onDelta` gets the text so far; resolves with the turn's result, rejects when
   * the turn failed. `options.context_url` is `--context-url`: the PC sends the page along (Spec 39 section 9.4); the app never does.
   * `options.harness`, `options.model` and `options.reasoning` are `--harness`, `--model` and `--reasoning`.
   */
  send(
    sessionId: string,
    text: string,
    onDelta: (text: string) => void,
    signal?: AbortSignal,
    options?: { context_url?: string | null | undefined; harness?: string | undefined; model?: string | undefined; reasoning?: string | undefined },
  ): Promise<SendResult>;
  /** Live changes: another client's turn streams into a session. */
  subscribe(onEvent: (event: ChatEvent) => void): () => void;
}
