import type { ChatBotChoice, ChatMessageRow } from "../../design/contract/chat";
import type { AgentItem, AgentRef, HarnessId, HarnessInfo, ToolItem, ToolKind, TranscriptItem } from "../../design/contract/chatStream";
import { own } from "../../design/i18n/own";
import type { FollowUp } from "./composerModel";
import { CLEAN_WORDS, cleaned, clockText, dayLabel, failedReply, sameDay, type CleanWords } from "./format";
import { placed, type LocalTurn } from "./localTurns";
import { isFinal, type StoredItem } from "./reducer";

// The rows of a chat, from what the PC keeps of it and what this phone streams: each question, the rows its turn made
// (thoughts, tool calls, messages to other agents, notices) in their order, then the answer. Pure. Every text of those
// rows goes through `cleaned` here, before a row, its Copy or its label can hold it.

/** The notice the PC stores at the end of a turn the person stopped. */
export const STOPPED = "Stopped by you";

/** Three questions an empty chat offers; one fills the composer. */
export const SUGGESTIONS: readonly string[] = ["How did paper do overnight?", "Explain the drawdown of my last run", "What should I look at first today?"];

/** A row with what the chat draws beside it: a reply that stopped (muted), the line under
 * a reply. */
export type ChatItem = TranscriptItem & {
  muted?: boolean | undefined;
  line?: string | undefined;
  /** What Retry sends: a text of this device by its id, or the words of the stored question. */
  again?: { id: string } | { text: string } | undefined;
};

export type Row =
  | { kind: "item"; id: string; item: ChatItem; day: string | null }
  | { kind: "tools"; id: string; calls: ToolItem[]; day: string | null; failed: number; running: boolean };

const KINDS: readonly (readonly [RegExp, ToolKind])[] = [
  [/^(bash|shell|sh|exec|exec_command|local_shell|run|run_command|run_shell_command|terminal|command)$/i, "run"],
  [/^(read|read_file|notebookread|ls|view|view_file|list_dir|list_directory)$/i, "read"],
  [/^(grep|glob|search|web_?search|find|toolsearch|grep_search|codebase_search)$/i, "search"],
  [/^(edit|write|write_file|multiedit|notebookedit|apply_?patch|replace)$/i, "edit"],
  [/^(webfetch|web_?fetch|fetch|read_url)$/i, "fetch"],
];

/** The kind of a tool by its name; one the list does not know is a tool of the PC. */
export function toolKindOf(name: string): ToolKind {
  return KINDS.find(([pattern]) => pattern.test(name))?.[1] ?? "mcp";
}

/** What a tool call was, in words: its command line, its path and its own name stay on the PC. */
const TITLES: Record<ToolKind, string> = {
  run: "Ran a command",
  read: "Read a file",
  search: "Searched",
  edit: "Edited a file",
  fetch: "Opened a web page",
  mcp: "Used a tool",
};

const ASKED_HELPER = "Asked a helper agent";

interface Look {
  author: AgentRef;
  bots: readonly ChatBotChoice[];
  words: CleanWords;
}

function toolItem(item: StoredItem, id: string, tool: ToolKind, title: string, state: string | undefined, said: string, words: CleanWords, failure: string): ToolItem {
  const status = state === "running" || state === "failed" ? state : "done";
  const output = cleaned(said, words);
  const first = cleaned(said.trimStart().split("\n", 1)[0] ?? "", words);
  return {
    id,
    kind: "tool",
    at: item.at,
    tool,
    title,
    status,
    ms: null,
    input: "",
    output: output.gone ? "" : output.text,
    error: status === "failed" ? (first.gone ? failure : first.text.trim()) : null,
  };
}

/** A message to another agent. An agent of this PC is a card with a way to its chat, and its reply a card back. A helper
 * the harness starts on its own has no chat here: it is a row like a tool call. */
function agentRows(item: StoredItem, id: string, { author, bots, words }: Look): ChatItem[] {
  const bot = bots.find((entry) => entry.id === item.name || entry.name === item.name);
  const state = item.state === "replied" || item.state === "failed" ? item.state : "sent";
  if (!bot) {
    const status = state === "sent" ? "running" : state;
    return [toolItem(item, id, "mcp", ASKED_HELPER, status, item.reply ?? "", words, "The agent did not answer.")];
  }
  const other: AgentRef = { id: bot.id, name: bot.name };
  const chat_url = `/chat?bot=${encodeURIComponent(bot.id)}`;
  const sent: AgentItem = { id, kind: "agent", at: item.at, from: author, to: other, direction: "outgoing", text: cleaned(item.text ?? "", words).text, state, chat_url };
  const reply = cleaned(item.reply ?? "", words).text;
  return reply === "" ? [sent] : [sent, { ...sent, id: `${id}-reply`, from: other, to: author, direction: "incoming", text: reply, state: "replied" }];
}

/** One stored or streamed row as the transcript draws it; `streaming` marks a thought that is still being written. */
function itemRows(item: StoredItem, id: string, look: Look, streaming: boolean): ChatItem[] {
  switch (item.kind) {
    case "reasoning":
      return [{ id, kind: "reasoning", at: item.at, text: cleaned(item.text ?? "", look.words).text, state: streaming ? "streaming" : "done", seconds: null }];
    case "tool": {
      const tool = toolKindOf(item.name ?? "");
      return [toolItem(item, id, tool, TITLES[tool], item.state, item.output ?? "", look.words, "The tool call failed.")];
    }
    case "agent":
      return agentRows(item, id, look);
    case "notice":
      return [{ id, kind: "notice", at: item.at, text: cleaned(item.text ?? "", look.words).text }];
  }
}

/** "07:56 · claude · sonnet": when a reply was written and what wrote it; `extra` (what the turn took) goes last. */
export function replyLine(message: Pick<ChatMessageRow, "created_at" | "harness" | "model">, extra?: string): string {
  const model = message.model === "default" ? null : message.model;
  return [clockText(message.created_at), message.harness, model, extra].filter(Boolean).join(" · ");
}

export interface TranscriptInput {
  messages: readonly ChatMessageRow[];
  /** The rows the PC stored, each with the question it answers. */
  stored: readonly StoredItem[];
  /** The rows of turns this phone streamed, by the reply's id: shown until a read of the PC has them. */
  kept?: Readonly<Record<string, readonly StoredItem[]>> | undefined;
  /** What this phone sent and the messages do not show to its end yet. */
  turns?: readonly LocalTurn[] | undefined;
  /** A text that is about to go out: it is shown as sent. */
  going?: FollowUp | null | undefined;
  /** The PC works on this chat, whoever asked: a turn the connection was lost to is no failure yet. */
  working?: boolean | undefined;
  /** Who answers. */
  author: AgentRef;
  bots: readonly ChatBotChoice[];
  /** The line under a reply this phone streamed: what it took. */
  receipt?: ((replyId: string) => string | undefined) | undefined;
  /** What stands for a path and a command, in the language of the app. */
  words?: CleanWords | undefined;
}

/** Said of a text that may not have arrived. */
export const UNSURE = "The computer did not confirm this message. It may have arrived.";

/** The transcript of a chat. A turn that failed ends with the reason and Retry; one that was stopped keeps what was
 * written, muted, and ends with "Stopped by you". What this phone sent is drawn at its question, from the stream until the
 * messages have the answer. */
export function transcriptOf(input: TranscriptInput): ChatItem[] {
  const { messages, stored, kept = {}, turns = [], going = null, working = false, author, bots, words = CLEAN_WORDS } = input;
  const look: Look = { author, bots, words };
  const marker = failedReply(messages);
  const { byQuestion, rest } = placed(messages, turns);
  const saved = new Map<string, StoredItem[]>();
  for (const item of stored) {
    if (item.message_id) {
      saved.set(item.message_id, [...(saved.get(item.message_id) ?? []), item]);
    }
  }
  const rows: ChatItem[] = [];
  const add = (items: readonly StoredItem[], prefix: string, streaming = false) => {
    items.forEach((item, at) => rows.push(...itemRows(item, `${prefix}:${item.id}`, look, streaming && at === items.length - 1)));
  };
  const ask = (id: string, at: string, text: string) =>
    rows.push({ id, kind: "user", at, text, attachments: [], queued: false });
  const answer = (id: string, message: Pick<ChatMessageRow, "created_at" | "content" | "harness" | "model">, replyId: string) =>
    rows.push({ id, kind: "assistant", at: message.created_at, text: message.content, streaming: false, meta: null, line: replyLine(message, input.receipt?.(replyId)) });
  const fail = (id: string, at: string, reason: string, again: ChatItem["again"]) => {
    const said = cleaned(reason, words);
    rows.push({ id, kind: "error", at, reason: said.gone ? "The harness could not answer." : said.text, retryable: again !== undefined, switchable: true, again });
  };
  const draw = ({ id, turn, end }: LocalTurn, itsRows: readonly StoredItem[] = []) => {
    const at = turn.startedAt === null ? "" : new Date(turn.startedAt).toISOString();
    if (end === "refused") {
      fail(`${id}-failed`, at, turn.error ?? "", { id });
      return;
    }
    const running = !isFinal(turn);
    const stopped = turn.phase === "cancelled";
    // Once a turn is over its rows come from the PC, when a read has them. The PC ends a stopped turn with a notice of its
    // own; the phone says it at once, below what was written.
    const all = running || itsRows.length === 0 ? (turn.items ?? []) : itsRows;
    add(stopped ? all.filter((item) => item.kind !== "notice" || item.text !== STOPPED) : all, id, running && turn.text === "");
    if (turn.phase === "done" && turn.message) {
      const { harness = null, model = null } = turn.message as { harness?: string | null; model?: string | null };
      answer(`${id}-reply`, { ...turn.message, harness, model }, turn.message.id);
      return;
    }
    if (turn.text !== "") {
      const unfinished = running || (end === "lost" && working);
      rows.push({ id: `${id}-reply`, kind: "assistant", at, text: turn.text, streaming: running, meta: null, muted: !unfinished });
    }
    if (stopped) {
      rows.push({ id: `${id}-stopped`, kind: "notice", at, text: STOPPED });
    } else if (end === "unsure") {
      fail(`${id}-failed`, at, UNSURE, { id });
    } else if (!running && !(end === "lost" && working)) {
      fail(`${id}-failed`, at, turn.error ?? "", { id });
    }
  };

  let asked: string | null = null;
  messages.forEach((message, index) => {
    if (message.role === "user") {
      asked = message.id;
      ask(message.id, message.created_at, message.content);
      const local = messages[index + 1]?.role === "assistant" ? undefined : byQuestion.get(message.id);
      if (local) {
        draw(local, saved.get(message.id));
      } else {
        add(saved.get(message.id) ?? [], message.id);
      }
      return;
    }
    if (asked === null || !saved.has(asked)) {
      add(kept[message.id] ?? [], `kept-${message.id}`);
    }
    asked = null;
    if (marker && index === messages.length - 1) {
      fail(message.id, message.created_at, marker.reason, marker.asked === null ? undefined : { text: marker.asked });
    } else {
      answer(message.id, message, message.id);
    }
  });
  for (const local of rest) {
    if (local.end !== "refused") {
      ask(local.id, local.turn.startedAt === null ? "" : new Date(local.turn.startedAt).toISOString(), local.text);
    }
    draw(local);
  }
  if (going) {
    ask(going.id, "", going.text);
  }
  // A failure the chat went on from is not tried again; a text the PC does not have, or may not have, still is.
  const open = new Set(rest.filter(({ end }) => end === "refused" || end === "unsure").map(({ id }) => `${id}-failed`));
  return rows.map((row, at) => (row.kind === "error" && at < rows.length - 1 && !open.has(row.id) ? { ...row, retryable: false, switchable: false, again: undefined } : row));
}

/** Calls in a row that fold: one call stays a card of its own. */
export const FOLD_FROM = 2;

/** The rows as they are drawn: tool calls that follow each other fold in one ("4 tool calls"), and a day separator goes
 * where the day changes. */
export function rowsOf(items: readonly ChatItem[], now: Date): Row[] {
  const rows: Row[] = [];
  let before: string | null = null;
  for (let at = 0; at < items.length; at += 1) {
    const item = items[at] as ChatItem;
    const day = item.at !== "" && (before === null || !sameDay(before, item.at)) ? dayLabel(item.at, now) : null;
    before = item.at === "" ? before : item.at;
    if (item.kind !== "tool") {
      rows.push({ kind: "item", id: item.id, item, day });
      continue;
    }
    const calls: ToolItem[] = [item];
    for (let next = items[at + 1]; next?.kind === "tool"; next = items[at + 1]) {
      calls.push(next);
      at += 1;
    }
    rows.push(
      calls.length < FOLD_FROM
        ? { kind: "item", id: item.id, item, day }
        : { kind: "tools", id: `fold-${item.id}`, calls, day, failed: calls.filter((call) => call.status === "failed").length, running: calls.some((call) => call.status === "running") },
    );
  }
  return rows;
}

/** What a screen reader hears once when a row is complete: an answer, a reply of another agent, a failure. */
export function announceOf(items: readonly ChatItem[], author: string): string {
  const last = items[items.length - 1];
  switch (last?.kind) {
    case "assistant":
      return last.streaming || last.muted ? "" : `${own(author)} replied`;
    case "agent":
      return last.direction === "incoming" ? `${own(last.from.name)} replied to ${own(author)}` : "";
    case "error":
      return "The reply failed";
    default:
      return "";
  }
}

/** Changes whenever the transcript grows or its last row changes, so the list keeps its end in view. */
export function followOf(items: readonly ChatItem[]): string {
  const last = items[items.length - 1];
  if (!last) {
    return "0";
  }
  const size = last.kind === "assistant" || last.kind === "reasoning" ? last.text.length : last.kind === "tool" ? last.status : "";
  return `${items.length}:${last.id}:${size}`;
}

export function modelName(catalog: readonly HarnessInfo[], harness: HarnessId, id: string): string {
  return catalog.find((entry) => entry.id === harness)?.models.find((model) => model.id === id)?.name ?? id;
}
