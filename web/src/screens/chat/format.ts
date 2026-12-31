import type { ChatBotChoice, ChatSession, ChatTurn, TurnUsage } from "../../design/contract/chat";
import { formatAgo, formatCount, formatDay } from "../shared/format";

// How a chat reads: who answers, what runs it, when a message was written, and what a turn took.

export const NBSP = " ";
const DOT = " · ";
const DAY_MS = 86_400_000;

/** "2 h ago" with no-break spaces, so a row never breaks inside it (the bot pages use it too). */
export function agoText(iso: string, now: Date): string {
  return formatAgo(iso, now).replaceAll(" ", NBSP);
}

const same = (name: string): string => name;

/** Who answers a chat: the bot's name, or "Plain chat" for a chat without a bot. */
export function botName(bots: readonly ChatBotChoice[], id: string | null): string {
  if (id === null) {
    return "Plain chat";
  }
  return bots.find((bot) => bot.id === id)?.name ?? id;
}

/** The name an answer is signed with: the bot's, or the harness's for a plain chat (with no row that names it, claude is
 * Claude). */
export function authorName(bots: readonly ChatBotChoice[], session: Pick<ChatSession, "bot_id" | "harness">, nameOf: (harness: string) => string = same): string {
  if (session.bot_id !== null) {
    return botName(bots, session.bot_id);
  }
  const named = nameOf(session.harness);
  if (named !== session.harness) {
    return named;
  }
  return session.harness.slice(0, 1).toUpperCase() + session.harness.slice(1);
}

/** `Claude Code · sonnet`; the model "default" is the harness's own, so it is not named. */
export function harnessText(session: Pick<ChatSession, "harness" | "model">, nameOf: (harness: string) => string = same): string {
  const harness = nameOf(session.harness);
  return session.model === "default" || session.model === "" ? harness : `${harness}${DOT}${session.model}`;
}

/** How long ago, as short as a row of a list needs it: "now", "12 min", "2 h", "3 d". */
export function shortAgo(iso: string, now: Date): string {
  const minutes = Math.round((now.getTime() - Date.parse(iso)) / 60_000);
  if (minutes < 1) {
    return "now";
  }
  if (minutes < 60) {
    return `${minutes}${NBSP}min`;
  }
  const hours = Math.round(minutes / 60);
  return hours < 48 ? `${hours}${NBSP}h` : `${Math.round(hours / 24)}${NBSP}d`;
}

/** 07:56 (UTC), the time under a message of a day that has its own separator. */
export function clockText(iso: string): string {
  return iso.slice(11, 16);
}

const dayNumber = (time: number): number => Math.floor(time / DAY_MS);

export function sameDay(a: string, b: string): boolean {
  return dayNumber(Date.parse(a)) === dayNumber(Date.parse(b));
}

/** The words of a day separator: Today, Yesterday, "Nov 28", and the year when it is not this one. */
export function dayLabel(iso: string, now: Date): string {
  const back = dayNumber(now.getTime()) - dayNumber(Date.parse(iso));
  if (back <= 0) {
    return "Today";
  }
  if (back === 1) {
    return "Yesterday";
  }
  const year = new Date(iso).getUTCFullYear();
  return year === now.getUTCFullYear() ? formatDay(iso) : `${formatDay(iso)} ${year}`;
}

/** What this window knows of a turn it streamed: the seconds it counted from `start` to `result`, the usage, and the
 * reasoning level asked for ("" is the harness's own; no message stores it). */
export interface TurnReceipt {
  seconds: number;
  usage: TurnUsage | null;
  level?: string | undefined;
}

/** "12 s", "1 min 4 s". */
export function elapsedText(seconds: number): string {
  return seconds < 60 ? `${seconds}${NBSP}s` : `${Math.floor(seconds / 60)}${NBSP}min ${seconds % 60}${NBSP}s`;
}

/** "320 ms", "1.9 s", "1 min 4 s": how long a tool call took. */
export function durationText(ms: number): string {
  if (ms < 1_000) {
    return `${Math.round(ms)}${NBSP}ms`;
  }
  return ms < 60_000 ? `${(ms / 1_000).toFixed(1)}${NBSP}s` : elapsedText(Math.round(ms / 1_000));
}

/** "1.4k tokens". */
export function tokensText(tokens: number): string {
  return tokens < 1_000 ? `${tokens}${NBSP}tokens` : `${(tokens / 1_000).toFixed(1)}k${NBSP}tokens`;
}

/** What a turn read and wrote; null when the harness did not say. */
export function tokensOf(usage: TurnUsage | null | undefined): number | null {
  if (!usage || (usage.input_tokens === undefined && usage.output_tokens === undefined)) {
    return null;
  }
  return (usage.input_tokens ?? 0) + (usage.output_tokens ?? 0);
}

/** The line under the composer: the PC (not named while null), the harness and the model. */
export function footnoteText(serverName: string | null | undefined, engine: Pick<ChatSession, "harness" | "model">, nameOf: (harness: string) => string = same): string {
  const model = engine.model === "default" || engine.model === "" ? "default model" : engine.model;
  return [serverName, nameOf(engine.harness), model].filter(Boolean).join(DOT);
}

export function limitText(length: number, limit: number): string {
  return `${formatCount(length)}${NBSP}/${NBSP}${formatCount(limit)} characters`;
}

/** The turn runs: the composer waits and Stop is offered. */
export function isRunning(turn: Pick<ChatTurn, "state">): boolean {
  return turn.state === "sending" || turn.state === "streaming";
}

/** The words a failed turn stores as its reply (`vector_trading/services/chat/harnesses.py`): "The reply failed. Harness 'pi' error." or,
 * with no sentence, "The reply failed (CODE).". The server builds the sentence itself and never copies the harness's own text. */
const FAILED_REPLY = "The reply failed";

export interface FailedReply {
  /** The sentence the server stored, or the whole marker when it stored none (an older one, or the code only). */
  reason: string;
  /** What was asked: the last message of the person before the marker, to send again; null when there is none. */
  asked: string | null;
  /** The page that went with it (its address), to send again with; null when none did. */
  page: string | null;
}

/** What the failure marker is read from: a message of the Chat page or of the Bot Dock. */
export interface StoredMessage {
  role: "user" | "assistant";
  content: string;
  context?: { url: string } | null | undefined;
}

/** The failure the chat ends with, read from its stored last message: a reload shows it the way the turn showed it, with the
 * reason and Send again (the marker is what is stored; the live turn is not). `null` when the chat does not end in one. */
export function failedReply(messages: readonly StoredMessage[]): FailedReply | null {
  const last = messages.at(-1);
  if (!last || last.role !== "assistant" || !last.content.startsWith(FAILED_REPLY)) {
    return null;
  }
  const sentence = /^The reply failed\.\s+(\S[\s\S]*)$/.exec(last.content.trim())?.[1] ?? null;
  const user = [...messages.slice(0, -1)].reverse().find((message) => message.role === "user");
  return { reason: sentence ?? last.content.trim(), asked: user?.content ?? null, page: user?.context?.url ?? null };
}
