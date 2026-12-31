import type { ChatBotChoice, ChatSearchHit, ChatSession, HarnessChoice } from "../../design/contract/chat";
import type { Option } from "../../design/primitives";
import { plural } from "../shared/format";
import { SEARCH_MIN, searchWanted, type ChatUi } from "./chat";
import { harnessText, shortAgo } from "./format";

// The two dropdowns of Chat as data. The sessions: grouped by bot, the bot that spoke last first, plain chats last,
// Home at the top of its bot; searching them searches the words of the messages. The harness and model: grouped by
// harness, one that is not ready disabled with its reason.

const PLAIN = "Plain chats";
const DOT = " · ";

/** The heading of a bot's chats; a bot that is off says so. */
export function groupName(bots: readonly ChatBotChoice[], id: string | null): string {
  if (id === null) {
    return PLAIN;
  }
  const bot = bots.find((entry) => entry.id === id);
  if (!bot) {
    return id;
  }
  return bot.enabled ? bot.name : `${bot.name} (off)`;
}

interface Dated {
  bot_id: string | null;
  updated_at: string;
  home?: boolean;
}

/** Groups together, the newest group first and plain chats last; inside a group Home, then the newest. */
export function inGroups<T extends Dated>(items: readonly T[]): T[] {
  const newest = new Map<string | null, number>();
  for (const item of items) {
    newest.set(item.bot_id, Math.max(newest.get(item.bot_id) ?? 0, Date.parse(item.updated_at)));
  }
  const rank = (id: string | null) => (id === null ? Number.NEGATIVE_INFINITY : (newest.get(id) ?? 0));
  return [...items].sort((a, b) => {
    if (a.bot_id !== b.bot_id) {
      return rank(b.bot_id) - rank(a.bot_id) || String(a.bot_id).localeCompare(String(b.bot_id));
    }
    return Number(b.home ?? false) - Number(a.home ?? false) || Date.parse(b.updated_at) - Date.parse(a.updated_at);
  });
}

export function sessionOptions(sessions: readonly ChatSession[], bots: readonly ChatBotChoice[], now: Date): Option[] {
  return inGroups(sessions).map((session) => ({
    value: session.id,
    label: session.title,
    group: groupName(bots, session.bot_id),
    hint: session.schedule_id ? `Scheduled${DOT}${shortAgo(session.updated_at, now)}` : shortAgo(session.updated_at, now),
  }));
}

function hitOptions(hits: readonly ChatSearchHit[], bots: readonly ChatBotChoice[], now: Date): Option[] {
  return inGroups(hits).map((hit) => ({
    value: hit.session_id,
    label: hit.title,
    detail: hit.snippet || undefined,
    group: groupName(bots, hit.bot_id),
    hint: shortAgo(hit.updated_at, now),
  }));
}

export interface SessionPicker {
  options: Option[];
  /** The line under the search box. */
  note?: string | undefined;
  /** What the list says when it has nothing to offer. */
  empty?: string | undefined;
}

/** What the open session dropdown shows for the words in its search box. */
export function sessionPicker(
  ui: Pick<ChatUi, "query" | "search">,
  sessions: readonly ChatSession[],
  bots: readonly ChatBotChoice[],
  now: Date,
): SessionPicker {
  if (!searchWanted(ui.query)) {
    return {
      options: sessionOptions(sessions, bots, now),
      note: ui.query.trim() === "" ? undefined : `Type at least ${SEARCH_MIN} characters to search.`,
    };
  }
  const { search } = ui;
  if (search.status === "ready") {
    return search.hits.length === 0
      ? { options: [], empty: `No chat has "${search.query}" in its title or messages.` }
      : { options: hitOptions(search.hits, bots, now), note: `${plural(search.hits.length, "chat")} with "${search.query}"` };
  }
  if (search.status === "error") {
    return { options: [], empty: `The search did not finish. ${search.message} Change the words to search again.` };
  }
  return { options: [], empty: "Searching the chats…" };
}

export interface Engine {
  harness: string;
  model: string;
}

export const engineValue = (engine: Engine): string => `${engine.harness}:${engine.model || "default"}`;

/** What a chat sends with: the harness and model picked for it, else the session's own. */
export function engineOf(session: Pick<ChatSession, "id" | "harness" | "model">, engines: Record<string, string>): Engine {
  const picked = engines[session.id];
  if (!picked) {
    return { harness: session.harness, model: session.model || "default" };
  }
  const at = picked.indexOf(":");
  return { harness: picked.slice(0, at), model: picked.slice(at + 1) };
}

export function engineOptions(harnesses: readonly HarnessChoice[], current: Engine): Option[] {
  const known = harnesses.some((harness) => harness.name === current.harness);
  const all: HarnessChoice[] = known
    ? [...harnesses]
    : [...harnesses, { name: current.harness, display_name: current.harness, ready: true, reason: null, login_hint: null, models: [] }];
  return all.flatMap((harness) => {
    const models = harness.name === current.harness && !harness.models.includes(current.model) ? [...harness.models, current.model] : harness.models;
    return models.map((model) => ({
      value: engineValue({ harness: harness.name, model }),
      label: harnessText({ harness: harness.display_name || harness.name, model }),
      hint: model === "default" ? "default model" : undefined,
      group: harness.display_name || harness.name,
      disabled: !harness.ready,
      detail: harness.ready ? undefined : (harness.reason ?? "Not ready"),
    }));
  });
}
