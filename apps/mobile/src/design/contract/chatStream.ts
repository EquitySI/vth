import type { ChatMessageRow, ChatSession } from "./chat";
import type { IsoTime } from "./common";

// The chat stream (UX-05): what a turn of a chat is made of. One transcript holds every kind of row (what the user
// wrote, the reasoning, the tool calls, the output, a message between two agents, a notice, an error), and the
// composer model holds the harness, the model, the reasoning level, the files and the queued follow-ups. Additive:
// `contract/chat.ts` keeps working; `ChatView` gains `items` next to `messages`. A field the specs lack is a GAP.

/** The four harnesses a chat can run on; "antigravity" is shown as agy in a narrow place. */
export type HarnessId = "claude" | "codex" | "antigravity" | "pi";

/** Which levels exist depends on the harness: claude low..max, codex low..xhigh, pi off..xhigh, antigravity none. */
export type ReasoningLevel = "off" | "minimal" | "low" | "medium" | "high" | "xhigh" | "max";

export interface ModelInfo {
  id: string;
  name: string;
  /** One line under the name in the picker. */
  note: string;
  isDefault: boolean;
  /** The levels of this model in the order the picker lists them; empty for antigravity (no level step). */
  levels: ReasoningLevel[];
  /** The marked level; null when `levels` is empty. */
  defaultLevel: ReasoningLevel | null;
  /** How many tokens the model reads at most (the usage ring says "54.5k of 400k"); absent: the ring is not drawn. */
  context_window?: number;
}

export interface HarnessInfo {
  id: HarnessId;
  name: string;
  ready: boolean;
  /** Why a harness that is not ready cannot be picked ("Sign in on the PC"); null when ready. */
  reason: string | null;
  login_hint: string | null;
  models: ModelInfo[];
}

export type AttachmentKind = "image" | "text" | "pdf" | "data" | "run" | "dataset";
export type AttachmentState = "uploading" | "ready" | "error";

export interface Attachment {
  id: string;
  name: string;
  kind: AttachmentKind;
  bytes: number;
  state: AttachmentState;
  /** 0 to 1 while uploading, 1 otherwise. */
  progress: number;
  /** In words: "Too large (max 20 MB)", "Type not supported", "Too many files (max 10)"; null unless `state` is error. */
  error: string | null;
}

/** The limits the composer shows in words. */
export const ATTACH_LIMITS = { files: 10, megabytes: 20 } as const;

/** The two ends of an agent-to-agent message. */
export interface AgentRef {
  id: string;
  name: string;
}

export type ToolKind = "read" | "search" | "edit" | "run" | "fetch" | "mcp";
export type ToolStatus = "running" | "done" | "failed";
export type AgentMessageState = "sent" | "read" | "replied" | "failed";

interface ItemBase {
  id: string;
  at: IsoTime;
}

/** What the user wrote; a queued one (sent while the agent ran) is dashed and labelled "Queued". */
export interface UserItem extends ItemBase {
  kind: "user";
  text: string;
  attachments: Attachment[];
  queued: boolean;
}

/** The meta line of an assistant row, shown on hover. */
export interface OutputMeta {
  harness: HarnessId;
  model: string;
  level: ReasoningLevel | null;
  tokens: number | null;
}

/** A picture a reply may carry: one of the app's own files (never an address on a network). The text names it as
 * `![alt](img:<id> "caption")`; an id that is not listed here is drawn as a picture that could not load. */
export interface ReplyImage {
  id: string;
  /** The file of the build. */
  src: string;
  width: number;
  height: number;
  /** A picture of a state the file is not in (the gallery): never arrived, or one that cannot load. */
  preview?: "loading" | "failed";
}

/** What a reply is drawn already doing, for a picture of it (the gallery); a real reply never has it. */
export interface ReplyView {
  /** Every row of its tables is shown. */
  expandTables?: boolean;
  /** The picture with this id is open at full size. */
  viewer?: string;
  /** The link to this address is pointed at: its address shows. */
  hover?: string;
  /** Its charts are drawn as tables. */
  chartAsTable?: boolean;
}

/** The output: rich text (the markdown subset of `richtext`: headings, lists, tables, fenced code, a fenced block of type
 * `chart` with a small JSON of series, pictures by id, quotes, links to pages of the app); `streaming` while it arrives. */
export interface AssistantItem extends ItemBase {
  kind: "assistant";
  text: string;
  streaming: boolean;
  meta: OutputMeta | null;
  /** The pictures the text may name. */
  images?: ReplyImage[];
  view?: ReplyView;
}

/** "Thinking" while it streams (`seconds` null), "Thought for 12 s" when done; `text` is the muted body. */
export interface ReasoningItem extends ItemBase {
  kind: "reasoning";
  text: string;
  state: "streaming" | "done";
  seconds: number | null;
}

export interface ToolItem extends ItemBase {
  kind: "tool";
  tool: ToolKind;
  /** `Read src/mocks/runs.ts`, `Run vth backtest ...`. */
  title: string;
  status: ToolStatus;
  /** Null while running. */
  ms: number | null;
  input: string;
  output: string;
  /** The reason in words when `status` is failed. */
  error: string | null;
}

/** A message between two agents; `direction` is from the point of view of the agent whose chat this is. */
export interface AgentItem extends ItemBase {
  kind: "agent";
  from: AgentRef;
  to: AgentRef;
  direction: "outgoing" | "incoming";
  text: string;
  state: AgentMessageState;
  /** The address of the other agent's chat ("Open Researcher's chat"). */
  chat_url: string;
}

export interface NoticeItem extends ItemBase {
  kind: "notice";
  text: string;
  /** "Use as the agent's default": set on the "Harness switched to" notice of an agent's chat. */
  makeDefault?: { harness: HarnessId; model: string };
  /** An app command the person ran (`/harness codex`): drawn with a small "command" chip before the text. */
  command?: string;
}

/** An inline error: the reason in words, with Retry and (when a harness is the cause) Switch harness. */
export interface ErrorItem extends ItemBase {
  kind: "error";
  reason: string;
  retryable: boolean;
  switchable: boolean;
}

export type TranscriptItem = UserItem | AssistantItem | ReasoningItem | ToolItem | AgentItem | NoticeItem | ErrorItem;
export type TranscriptKind = TranscriptItem["kind"];

/** A follow-up written while the agent runs: it sends, in order, when the turn ends. */
export interface QueuedFollowUp {
  id: string;
  text: string;
  attachments: Attachment[];
  queued_at: IsoTime;
}

/** Where a running turn is. A turn runs reasoning, then tool calls, then output, then done. */
export type TurnPhase = "idle" | "sending" | "reasoning" | "tools" | "output" | "done" | "stopped" | "failed";

export interface TurnState {
  phase: TurnPhase;
  /** Only the phases `sending`, `reasoning`, `tools` and `output` are running (Send is Stop then). */
  running: boolean;
  started_at: IsoTime | null;
  /** The turn has run for longer than the slow limit: "Still working...". */
  slow: boolean;
  error: string | null;
}

/** What an agent may do without asking (UX-12). GAP: no command sets it today; `chat send --permission` and `bots agent
 * set --permission` are assumed. No level lets an agent place or change a live order: that stays with the person. */
export type PermissionLevel = "read" | "ask" | "edits" | "full";
export const PERMISSION_LEVELS: readonly PermissionLevel[] = ["read", "ask", "edits", "full"];
/** What an agent has until the person picks another. */
export const DEFAULT_PERMISSION: PermissionLevel = "ask";

/** Where the voice panel is, for a picture of it. GAP: nothing turns speech into text today. */
export type VoicePhase = "listening" | "writing" | "refused";

/** What a composer is drawn open at, for a picture of it (the gallery); a real composer never has it. */
export interface ComposerPreview {
  open?: "harness" | "model" | "effort" | "permission" | "attach" | "usage" | "drag" | "queue-edit" | "voice";
  /** With `open: "voice"`: the step it is drawn at. */
  voice?: VoicePhase;
  /** The words typed in the model search. */
  query?: string;
}

/** What the composer shows and sends. */
export interface ComposerModel {
  harness: HarnessId;
  model: string;
  /** Null for antigravity. */
  level: ReasoningLevel | null;
  /** The app's model sheet sets it; absent: `DEFAULT_PERMISSION`. */
  permission?: PermissionLevel;
  /** The "Page context" switch; the address `?context=` says what it refers to. */
  context_on: boolean;
  /** One line naming the page the switch refers to ("Run r_81f2"), or null when there is none. */
  context_label: string | null;
  draft: string;
  attachments: Attachment[];
  queue: QueuedFollowUp[];
  /** Stop was pressed with follow-ups waiting: they do not go on their own until Send now or Resume. */
  queue_paused?: boolean;
  turn: TurnState;
  harnesses: HarnessInfo[];
  /** Tokens the chat has used of the model's window; absent: unknown. */
  used_tokens?: number;
  /** A picture of the composer with a menu open (the gallery). */
  preview?: ComposerPreview;
}

export const IDLE_TURN_STATE: TurnState = { phase: "idle", running: false, started_at: null, slow: false, error: null };

export function isRunning(phase: TurnPhase): boolean {
  return phase === "sending" || phase === "reasoning" || phase === "tools" || phase === "output";
}

/** A stored message as a row of the transcript: the person's as a user row, the agent's as an output row. */
export function itemOfMessage(message: ChatMessageRow, session: Pick<ChatSession, "harness" | "model">): TranscriptItem {
  if (message.role === "user") {
    return { id: message.id, kind: "user", at: message.created_at, text: message.content, attachments: [], queued: false };
  }
  const harness: HarnessId = session.harness === "codex" || session.harness === "antigravity" || session.harness === "pi" ? session.harness : "claude";
  return {
    id: message.id,
    kind: "assistant",
    at: message.created_at,
    text: message.content,
    streaming: false,
    meta: { harness, model: session.model === "default" ? "default" : session.model, level: null, tokens: Math.ceil(message.content.length / 4) },
  };
}

/** What a turn shows at one moment: the rows it has made so far (reasoning, tool calls, output) and where it stands. */
export interface TurnSnapshot {
  items: TranscriptItem[];
  turn: TurnState;
}

/** A turn the person starts: what to ask and what to ask it with. */
export interface TurnRequest {
  text: string;
  harness: HarnessId;
  model: string;
  level: ReasoningLevel | null;
  permission?: PermissionLevel;
  /** The person asked for less motion: the output arrives a line at a time, not word by word. */
  reducedMotion: boolean;
  started_at: IsoTime;
}

/** A turn as a function of time: the screen shows `at(elapsed)` and a clock moves `elapsed`. `stoppedAt` is when Stop
 * was pressed. The real client builds the same snapshots from the stream of events. */
export interface TurnRun {
  /** How long the turn takes from its start to its last word. */
  totalMs: number;
  at(elapsedMs: number, stoppedAt?: number | null): TurnSnapshot;
}
