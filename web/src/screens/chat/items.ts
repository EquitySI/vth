import type { ChatBotChoice, ChatContext } from "../../design/contract/chat";
import type { AgentItem, AgentRef, ToolItem, ToolKind, TranscriptItem } from "../../design/contract/chatStream";
import { clockText, failedReply } from "./format";

// The rows of a chat turn (UX11-22) over what the PC keeps of it. `chat send` streams a turn's reasoning, tool calls,
// messages to other agents and notices as it runs; `chat sessions show` returns them as `items` once the turn has
// ended, each with the `message_id` of the question it answers. Here they become the rows of the transcript, in the
// order the turn made them, between the question and the answer. Pure, so a test checks the order and the gallery
// draws what it says.

/** The notice the PC stores at the end of a turn the person stopped. */
export const STOPPED = "Stopped by you";

/** Three questions an empty chat offers; one fills the composer. */
export const SUGGESTIONS: readonly string[] = ["How did paper do overnight?", "Explain the drawdown of my last run", "What should I look at first today?"];

/** One row of a turn as `chat send` streams it and `chat sessions show` returns it. The id is the row's place in its
 * turn ("1", "2"...), so a session's rows are told apart by `message_id` too. */
export interface StoredItem {
  id: string;
  kind: "reasoning" | "tool" | "agent" | "notice";
  at: string;
  /** The question of the turn; absent while the turn streams. */
  message_id?: string | undefined;
  text?: string | undefined;
  name?: string | undefined;
  input?: string | undefined;
  output?: string | undefined;
  reply?: string | undefined;
  state?: string | undefined;
}

/** A row of the transcript with what the Chat page draws beside it: the page sent with a question, a reply that
 * stopped (greyed), the line under a reply. */
export type ChatItem = TranscriptItem & {
  context?: ChatContext | null | undefined;
  muted?: boolean | undefined;
  line?: string | undefined;
};

/** A stored message, as `chat sessions show` and the Bot Dock read it. */
export interface ItemMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  created_at: string;
  harness?: string | null | undefined;
  model?: string | null | undefined;
  context: ChatContext | null;
}

/** The turn this window runs or ran last: what it streamed so far. */
export interface TurnOverlay {
  items: readonly StoredItem[];
  text: string;
  state: "sending" | "streaming" | "failed" | "cancelled";
  error: string | null;
  at: string;
}

const KINDS = new Set(["reasoning", "tool", "agent", "notice"]);
const text = (value: unknown): string | undefined => (typeof value === "string" ? value : undefined);

/** A row the PC sent or stored, or null when it is not one. */
export function storedOf(raw: unknown): StoredItem | null {
  if (!raw || typeof raw !== "object") {
    return null;
  }
  const item = raw as Record<string, unknown>;
  const kind = item.kind;
  if (typeof kind !== "string" || !KINDS.has(kind) || typeof item.id !== "string") {
    return null;
  }
  return {
    id: item.id,
    kind: kind as StoredItem["kind"],
    at: text(item.at) ?? "",
    message_id: text(item.message_id),
    text: text(item.text),
    name: text(item.name),
    input: text(item.input),
    output: text(item.output),
    reply: text(item.reply),
    state: text(item.state),
  };
}

/** The rows of `chat sessions show`: every valid one, in order. */
export function storedItems(raw: unknown): StoredItem[] {
  return Array.isArray(raw) ? raw.map(storedOf).filter((item): item is StoredItem => item !== null) : [];
}

/** A row of a `chat send` event: `reasoning`, `tool` and `agent` carry the row; a notice carries only its words, so it
 * is numbered by `count`. Null for every other event. */
export function itemOfEvent(event: Record<string, unknown>, count: number, at: string): StoredItem | null {
  if (event.event === "notice" && typeof event.message === "string") {
    return { id: `notice-${count}`, kind: "notice", at, text: event.message };
  }
  if (event.event === "reasoning" || event.event === "tool" || event.event === "agent") {
    return storedOf(event.item);
  }
  return null;
}

/** The rows of a turn with an update in place: a row the turn sent before keeps its place and takes the new fields. */
export function withItem(items: readonly StoredItem[], item: StoredItem): StoredItem[] {
  const at = items.findIndex((entry) => entry.id === item.id);
  return at < 0 ? [...items, item] : items.map((entry, index) => (index === at ? item : entry));
}

const TOOL_KINDS: readonly (readonly [RegExp, ToolKind])[] = [
  [/^mcp__|^[\w-]+\.[\w-]+$/i, "mcp"],
  [/^(read|notebookread|ls|view)$/i, "read"],
  [/^(grep|glob|search|web_?search|find|toolsearch)$/i, "search"],
  [/^(edit|write|multiedit|notebookedit|apply_?patch)$/i, "edit"],
  [/^(webfetch|fetch)$/i, "fetch"],
];

/** The kind of a tool by its name (Claude Code's and Codex's); a command or anything else runs. */
export function toolKindOf(name: string): ToolKind {
  return TOOL_KINDS.find(([pattern]) => pattern.test(name))?.[1] ?? "run";
}

const firstLine = (value: string): string => value.split("\n", 1)[0] ?? "";
const statusOf = (state: string | undefined): ToolItem["status"] => (state === "running" || state === "failed" ? state : "done");

/** `Bash vth runs list`: the tool and the first line of what it was asked. */
export function toolTitle(name: string, input: string): string {
  const asked = firstLine(input).trim();
  return asked === "" ? name : `${name} ${asked}`;
}

function toolRow(item: StoredItem, id: string): ToolItem {
  const name = item.name ?? "tool";
  const status = statusOf(item.state);
  const output = item.output ?? "";
  return {
    id,
    kind: "tool",
    at: item.at,
    tool: toolKindOf(name),
    title: toolTitle(name, item.input ?? ""),
    status,
    ms: null,
    input: item.input ?? "",
    output,
    error: status === "failed" ? firstLine(output).trim() || "The tool call failed." : null,
  };
}

const AGENT_STATES = { sent: "running", replied: "done", failed: "failed" } as const;

/** A message to another agent. An agent of this PC is a card with a way to its chat, and its reply a card back. A
 * helper the harness starts on its own (a Claude Code subagent) has no chat here: it is a row like a tool call. */
function agentRows(item: StoredItem, id: string, author: AgentRef, bots: readonly ChatBotChoice[]): ChatItem[] {
  const name = item.name ?? "agent";
  const bot = bots.find((entry) => entry.id === name || entry.name === name);
  const state = item.state === "replied" || item.state === "failed" ? item.state : "sent";
  if (!bot) {
    const status = AGENT_STATES[state];
    return [
      {
        id,
        kind: "tool",
        at: item.at,
        tool: "run",
        title: toolTitle(`Agent ${name}:`, item.text ?? ""),
        status,
        ms: null,
        input: item.text ?? "",
        output: item.reply ?? "",
        error: status === "failed" ? firstLine(item.reply ?? "").trim() || "The agent did not answer." : null,
      },
    ];
  }
  const other: AgentRef = { id: bot.id, name: bot.name };
  const url = `/chat?bot=${encodeURIComponent(bot.id)}`;
  const sent: AgentItem = { id, kind: "agent", at: item.at, from: author, to: other, direction: "outgoing", text: item.text ?? "", state, chat_url: url };
  const reply = item.reply ?? "";
  return reply === ""
    ? [sent]
    : [sent, { id: `${id}-reply`, kind: "agent", at: item.at, from: other, to: author, direction: "incoming", text: reply, state: "replied", chat_url: url }];
}

/** One stored or streamed row as the transcript draws it. `streaming` marks a reasoning row that is still being written. */
export function rowsOfItem(item: StoredItem, id: string, author: AgentRef, bots: readonly ChatBotChoice[], streaming = false): ChatItem[] {
  switch (item.kind) {
    case "reasoning":
      return [{ id, kind: "reasoning", at: item.at, text: item.text ?? "", state: streaming ? "streaming" : "done", seconds: null }];
    case "tool":
      return [toolRow(item, id)];
    case "agent":
      return agentRows(item, id, author, bots);
    case "notice":
      return [{ id, kind: "notice", at: item.at, text: item.text ?? "" }];
  }
}

/** "07:56 · claude · sonnet": when a reply was written and what wrote it; `extra` (what the turn took) goes last. */
export function replyLine(message: Pick<ItemMessage, "created_at" | "harness" | "model">, extra?: string | undefined): string {
  const model = message.model && message.model !== "default" ? message.model : null;
  return [clockText(message.created_at), message.harness ?? null, model, extra ?? null].filter((part) => part !== null && part !== "").join(" · ");
}

export interface TranscriptInput {
  messages: readonly ItemMessage[];
  /** The rows the PC stored, each with the question it answers. */
  stored: readonly StoredItem[];
  /** The rows of turns this window streamed, by the reply's id: shown until the PC's read has them. */
  kept?: Readonly<Record<string, readonly StoredItem[]>> | undefined;
  /** The turn this window runs, or the last one that failed or stopped. */
  overlay?: TurnOverlay | null | undefined;
  /** Who answers. */
  author: AgentRef;
  bots: readonly ChatBotChoice[];
  /** The line under a reply this window streamed: what it took. */
  receipt?: ((replyId: string) => string | undefined) | undefined;
}

function assistantRow(id: string, at: string, body: string, streaming: boolean, extra: Partial<ChatItem> = {}): ChatItem {
  return { id, kind: "assistant", at, text: body, streaming, meta: null, ...extra } as ChatItem;
}

/** The transcript of a chat: each question, the rows of its turn, then its answer. A turn that failed ends with the
 * reason and Retry; one that was stopped keeps what was written, greyed, and ends with "Stopped by you". */
export function transcriptOf(input: TranscriptInput): ChatItem[] {
  const { messages, stored, kept = {}, overlay, author, bots } = input;
  const marker = failedReply(messages);
  const list = marker ? messages.slice(0, -1) : messages;
  const byQuestion = new Map<string, StoredItem[]>();
  for (const item of stored) {
    if (item.message_id) {
      byQuestion.set(item.message_id, [...(byQuestion.get(item.message_id) ?? []), item]);
    }
  }
  const rows: ChatItem[] = [];
  const add = (items: readonly StoredItem[], prefix: string, streaming = false) => {
    items.forEach((item, at) => rows.push(...rowsOfItem(item, `${prefix}:${item.id}`, author, bots, streaming && at === items.length - 1 && item.kind === "reasoning")));
  };
  let question: string | null = null;
  for (const message of list) {
    if (message.role === "user") {
      question = message.id;
      rows.push({ id: message.id, kind: "user", at: message.created_at, text: message.content, attachments: [], queued: false, context: message.context });
      add(byQuestion.get(message.id) ?? [], message.id);
      continue;
    }
    const saved = question !== null && (byQuestion.get(question)?.length ?? 0) > 0;
    if (!saved && kept[message.id]) {
      add(kept[message.id] ?? [], `kept-${message.id}`);
    }
    question = null;
    rows.push(assistantRow(message.id, message.created_at, message.content, false, { line: replyLine(message, input.receipt?.(message.id)) }));
  }
  if (overlay) {
    // The PC has stored the rows of this turn once a read after it came back: they are drawn from there.
    const saved = question !== null && (byQuestion.get(question)?.length ?? 0) > 0;
    const running = overlay.state === "sending" || overlay.state === "streaming";
    if (overlay.state === "cancelled" && saved && rows.at(-1)?.kind === "notice" && (rows.at(-1) as { text: string }).text === STOPPED) {
      rows.pop();
    }
    if (!saved) {
      add(overlay.items.filter((item) => !(overlay.state === "cancelled" && item.kind === "notice" && item.text === STOPPED)), "live", running && overlay.text === "");
    }
    if (overlay.text !== "") {
      rows.push(assistantRow("live-reply", overlay.at, overlay.text, running, running ? {} : { muted: true }));
    }
    if (overlay.state === "cancelled") {
      rows.push({ id: "live-stopped", kind: "notice", at: overlay.at, text: STOPPED });
    } else if (overlay.state === "failed" && !marker) {
      rows.push({ id: "live-failed", kind: "error", at: overlay.at, reason: overlay.error ?? "The harness stopped.", retryable: true, switchable: true });
    }
  }
  if (marker) {
    const at = messages.at(-1)?.created_at ?? "";
    rows.push({ id: messages.at(-1)?.id ?? "failed", kind: "error", at, reason: marker.reason, retryable: marker.asked !== null, switchable: true });
  }
  return rows;
}
