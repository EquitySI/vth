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

/** Who answers a chat: the bot's name, or "Plain chat" for a chat without a bot. */
export function botName(bots: readonly ChatBotChoice[], id: string | null): string {
  if (id === null) {
    return "Plain chat";
  }
  return bots.find((bot) => bot.id === id)?.name ?? id;
}

/** The name an answer is signed with: the bot's, or the harness's for a plain chat (claude is Claude). */
export function authorName(bots: readonly ChatBotChoice[], session: Pick<ChatSession, "bot_id" | "harness">): string {
  if (session.bot_id !== null) {
    return botName(bots, session.bot_id);
  }
  return session.harness.slice(0, 1).toUpperCase() + session.harness.slice(1);
}

/** `claude · sonnet`; the model "default" is the harness's own, so it is not named. */
export function harnessText(session: Pick<ChatSession, "harness" | "model">): string {
  return session.model === "default" || session.model === "" ? session.harness : `${session.harness}${DOT}${session.model}`;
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

/** What this window knows of a turn it streamed: the seconds it counted from `start` to `result`, and the usage. */
export interface TurnReceipt {
  seconds: number;
  usage: TurnUsage | null;
}

/** "12 s", "1 min 4 s". */
export function elapsedText(seconds: number): string {
  return seconds < 60 ? `${seconds}${NBSP}s` : `${Math.floor(seconds / 60)}${NBSP}min ${seconds % 60}${NBSP}s`;
}

/** "12 s · 1,204 tokens in, 86 out · $0.0049": a part the harness did not report is left out. */
export function receiptText({ seconds, usage }: TurnReceipt): string {
  const tokens = [
    usage?.input_tokens === undefined ? null : `${formatCount(usage.input_tokens)}${NBSP}tokens in`,
    usage?.output_tokens === undefined ? null : `${formatCount(usage.output_tokens)}${NBSP}out`,
  ].filter((part) => part !== null);
  const parts = [
    seconds < 1 ? `under 1${NBSP}s` : elapsedText(seconds),
    tokens.length > 0 ? tokens.join(", ") : null,
    usage?.total_cost_usd === undefined ? null : `$${usage.total_cost_usd.toFixed(4)}`,
  ];
  return parts.filter((part) => part !== null).join(DOT);
}

/** The line under the composer: the PC (not named while null), the harness and the model. */
export function footnoteText(serverName: string | null | undefined, engine: Pick<ChatSession, "harness" | "model">): string {
  const model = engine.model === "default" || engine.model === "" ? "default model" : engine.model;
  return [serverName, engine.harness, model].filter(Boolean).join(DOT);
}

export function limitText(length: number, limit: number): string {
  return `${formatCount(length)}${NBSP}/${NBSP}${formatCount(limit)} characters`;
}

/** The turn runs: the composer waits and Stop is offered. */
export function isRunning(turn: Pick<ChatTurn, "state">): boolean {
  return turn.state === "sending" || turn.state === "streaming";
}
