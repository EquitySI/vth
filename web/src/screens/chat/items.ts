import type { ChatAttachment, ChatBotChoice, FromAgent, StoredItem, TurnUsage } from "../../design/contract/chat";
import type { AgentItem, AgentRef, ToolItem, ToolKind, TranscriptItem } from "../../design/contract/chatStream";
import type { SentFile } from "../../design/primitives";
import { parseReply } from "../../design/primitives/richparse";
import { bytesText } from "./composerModel";
import { clockText, failedReply, tokensOf, tokensText, type TurnReceipt } from "./format";

export type { StoredItem } from "../../design/contract/chat";

// The rows of a chat turn (UX11-22) over what the PC keeps of it. `chat send` streams a turn's reasoning, tool calls,
// messages to other agents and notices as it runs; `chat sessions show` returns them as `items` once the turn has
// ended, each with the `message_id` of the question it answers. Here they become the rows of the transcript, in the
// order the turn made them, between the question and the answer. Pure, so a test checks the order and the gallery
// draws what it says.

/** The notice the PC stores at the end of a turn the person stopped. */
export const STOPPED = "Stopped by you";

/** A row this window adds to a chat: a command that ran, a harness that was switched. It is kept in no place, so a reload
 * leaves it out. `count` is how many messages the chat had then: the row stays after them. */
export interface LocalNotice {
  id: string;
  count: number;
  at: string;
  text: string;
  /** The line of the command: "/harness codex". */
  command?: string | undefined;
  /** "Use as the agent's default": the harness the chat was switched to. */
  makeDefault?: { harness: string; model: string } | undefined;
}

export type NewNotice = Omit<LocalNotice, "id" | "count">;

export function withNotice(notices: readonly LocalNotice[], notice: NewNotice, count: number): LocalNotice[] {
  return [...notices, { ...notice, id: `local-${notices.length + 1}`, count }];
}

/** What went with a message this window sent: `at` is its place in the chat. The PC names the files of a stored message,
 * and not the run or dataset that went along. */
export interface SentWith {
  at: number;
  text: string;
  files: SentFile[];
}

/** A row of the transcript with what the Chat page draws beside it: the files sent with a question, a reply that
 * stopped (greyed), the line under a reply. `received` marks the card that is the question of its turn, sent by
 * another agent, and no reply to one. */
export type ChatItem = TranscriptItem & {
  files?: readonly SentFile[] | undefined;
  muted?: boolean | undefined;
  line?: string | undefined;
  received?: boolean | undefined;
};

/** A stored message, as `chat sessions show` and the Bot Dock read it. */
export interface ItemMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  created_at: string;
  harness?: string | null | undefined;
  model?: string | null | undefined;
  usage?: TurnUsage | null | undefined;
  attachments?: readonly ChatAttachment[] | null | undefined;
  /** Who sent the question, when an agent did. */
  from_agent?: FromAgent | null | undefined;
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
    ms: typeof item.ms === "number" && Number.isFinite(item.ms) && item.ms >= 0 ? item.ms : undefined,
    session_id: text(item.session_id),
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

/** The key of a stored row in its chat: the row ids start again with every turn. */
export const rowKey = (item: Pick<StoredItem, "id" | "message_id">): string => `${item.message_id ?? ""}:${item.id}`;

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
    ms: item.ms ?? null,
    input: item.input ?? "",
    output,
    error: status === "failed" ? firstLine(output).trim() || "The tool call failed." : null,
  };
}

const AGENT_STATES = { sent: "running", replied: "done", failed: "failed" } as const;

/** The way to the other agent's chat: the chat of the hand-over, else that agent's own. */
const chatUrl = (session: string | null | undefined, bot: string): string => (session ? `/chat?session=${encodeURIComponent(session)}` : `/chat?bot=${encodeURIComponent(bot)}`);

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
  const url = chatUrl(item.session_id, bot.id);
  const sent: AgentItem = { id, kind: "agent", at: item.at, from: author, to: other, direction: "outgoing", text: item.text ?? "", state, chat_url: url };
  const reply = item.reply ?? "";
  return reply === ""
    ? [sent]
    : [sent, { id: `${id}-reply`, kind: "agent", at: item.at, from: other, to: author, direction: "incoming", text: reply, state: "replied", chat_url: url }];
}

/** A question that another agent sent: its card, incoming, never the person's bubble. A sender this PC does not know
 * has no chat to open. */
function receivedRow(message: ItemMessage, sender: FromAgent, author: AgentRef, bots: readonly ChatBotChoice[], state: AgentItem["state"]): ChatItem {
  const bot = bots.find((entry) => entry.id === sender.bot_id);
  const files = filesOf(message);
  return {
    id: message.id,
    kind: "agent",
    at: message.created_at,
    from: bot ? { id: bot.id, name: bot.name } : { id: "", name: "Another agent" },
    to: author,
    direction: "incoming",
    text: message.content,
    state,
    chat_url: bot ? chatUrl(sender.session_id, bot.id) : null,
    received: true,
    ...(files.length > 0 ? { files } : {}),
  };
}

/** Where such a question stands: with this agent until a reply follows it. */
function receivedState(next: ItemMessage | undefined): AgentItem["state"] {
  if (next?.role !== "assistant") {
    return "read";
  }
  return failedReply([next]) ? "failed" : "replied";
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

/** "07:56 · claude · Sonnet 5.5 · high · 1.4k tokens": when a reply was written, what wrote it, and what it took. The PC
 * keeps no level, so it is named for the turns of this window. */
export function replyLine(message: Pick<ItemMessage, "created_at" | "harness" | "model" | "usage">, receipt?: Pick<TurnReceipt, "usage" | "level"> | undefined, nameOf?: ModelName | undefined, harnessOf?: HarnessName | undefined): string {
  const harness = message.harness ?? null;
  const model = message.model && message.model !== "default" ? message.model : null;
  const tokens = tokensOf(message.usage) ?? tokensOf(receipt?.usage);
  return [clockText(message.created_at), harness === null ? null : (harnessOf?.(harness) ?? (harness === "pi" ? "pi agent" : harness)), model === null ? null : (nameOf?.(harness ?? "", model) ?? model), receipt?.level || null, tokens === null ? null : tokensText(tokens)]
    .filter((part) => part !== null && part !== "")
    .join(" · ");
}

/** The name of a model as the picker says it. */
export type ModelName = (harness: string, model: string) => string;

/** The name of a harness as `chat harnesses list` says it: its own name when it has no row. */
export type HarnessName = (harness: string) => string;

/** The pictures these texts draw (`![alt](img:id)`), each once. A web address is no picture, and code is only text. */
export function pictureIds(texts: readonly string[]): string[] {
  return [...new Set(texts.flatMap((body) => parseReply(body).flatMap((block) => (block.kind === "image" ? [block.id] : []))))];
}

const FILE_KINDS: readonly string[] = ["image", "text", "pdf", "data"] satisfies SentFile["kind"][];

/** The files under a question: those the PC stored with it, and before them the run or dataset this window sent along. A
 * message the PC has no list for shows what this window knows of it. */
function filesOf(message: ItemMessage, sent: readonly SentFile[] = []): readonly SentFile[] {
  return message.attachments
    ? [
        ...sent.filter((file) => file.kind === "run" || file.kind === "dataset"),
        ...message.attachments.map((file): SentFile => ({
          id: file.name,
          name: file.name,
          kind: FILE_KINDS.includes(file.kind) ? (file.kind as SentFile["kind"]) : "text",
          size: file.present ? bytesText(file.bytes) : "The file is gone",
        })),
      ]
    : sent;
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
  /** What a turn this window streamed took, by the reply's id. */
  receipt?: ((replyId: string) => TurnReceipt | undefined) | undefined;
  modelName?: ModelName | undefined;
  harnessName?: HarnessName | undefined;
  /** The rows this window added, oldest first. */
  notices?: readonly LocalNotice[] | undefined;
  /** What went with the messages this window sent. */
  sent?: readonly SentWith[] | undefined;
}

function assistantRow(id: string, at: string, body: string, streaming: boolean, extra: Partial<ChatItem> = {}): ChatItem {
  return { id, kind: "assistant", at, text: body, streaming, meta: null, ...extra } as ChatItem;
}

/** The stored rows of a turn with the time each call took, where this window saw the turn run. */
function timed(items: readonly StoredItem[], seen: readonly StoredItem[]): readonly StoredItem[] {
  return seen.length === 0
    ? items
    : items.map((item) => {
        const ms = item.ms ?? seen.find((entry) => entry.id === item.id && entry.kind === item.kind)?.ms;
        return ms === undefined ? item : { ...item, ms };
      });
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
  const notices = [...(input.notices ?? [])];
  const addNotices = (before: number) => {
    for (let notice = notices[0]; notice !== undefined && notice.count <= before; notice = notices[0]) {
      notices.shift();
      rows.push({ id: notice.id, kind: "notice", at: notice.at, text: notice.text, ...(notice.command ? { command: notice.command } : {}), ...(notice.makeDefault ? { makeDefault: notice.makeDefault } : {}) });
    }
  };
  const add = (items: readonly StoredItem[], prefix: string, streaming = false) => {
    items.forEach((item, at) => rows.push(...rowsOfItem(item, `${prefix}:${item.id}`, author, bots, streaming && at === items.length - 1 && item.kind === "reasoning")));
  };
  let question: string | null = null;
  for (const [at, message] of list.entries()) {
    addNotices(at);
    if (message.role === "user") {
      question = message.id;
      if (message.from_agent) {
        // From all messages: the failed reply, which `list` leaves out, is what makes the card "failed".
        rows.push(receivedRow(message, message.from_agent, author, bots, receivedState(messages[at + 1])));
      } else {
        const files = filesOf(message, input.sent?.find((entry) => entry.at === at && entry.text === message.content)?.files);
        rows.push({ id: message.id, kind: "user", at: message.created_at, text: message.content, attachments: [], queued: false, ...(files.length > 0 ? { files } : {}) });
      }
      add(timed(byQuestion.get(message.id) ?? [], kept[list[at + 1]?.id ?? ""] ?? []), message.id);
      continue;
    }
    const saved = question !== null && (byQuestion.get(question)?.length ?? 0) > 0;
    if (!saved && kept[message.id]) {
      add(kept[message.id] ?? [], `kept-${message.id}`);
    }
    question = null;
    rows.push(assistantRow(message.id, message.created_at, message.content, false, { line: replyLine(message, input.receipt?.(message.id), input.modelName, input.harnessName) }));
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
    // Retry sends the question again as the person's own, so it is not offered for a question of another agent.
    const theirs = [...list].reverse().find((message) => message.role === "user")?.from_agent;
    rows.push({ id: messages.at(-1)?.id ?? "failed", kind: "error", at, reason: marker.reason, retryable: marker.asked !== null && !theirs, switchable: true });
  }
  addNotices(Number.POSITIVE_INFINITY);
  return rows;
}
