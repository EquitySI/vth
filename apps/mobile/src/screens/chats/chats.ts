import { isPlainLine, type ChatEntry, type ChatList, type ChatWork } from "../../design/contract/chatList";
import { own, unmarked } from "../../design/i18n/own";
import { sameDay } from "../chat/format";

// The Chats list of the app that is not data (Spec 16 section 18.24): the search, the filters, how far the list is open; and how a
// chat reads in a row. The Feed reads a chat with the same words.

/** The chats are read again this often while a list of them is open (Spec 30 section 6.8). */
export const CHATS_MS = 15_000;

/** What a chat is doing, in words. */
export const WORK_WORD: Record<ChatWork, string> = {
  working: "Working",
  waiting: "Waits for you",
  failed: "Stopped on an error",
  done: "Done",
};

/** The one plain line under a chat's title: what it asks or does, else the word of its state. null where nothing is known. */
export function lineOf(chat: ChatEntry): string | null {
  if (chat.line !== null && isPlainLine(chat.line)) {
    return chat.line;
  }
  return chat.state === null ? null : WORK_WORD[chat.state];
}

/** Who answers, as drawn: the agent, or a plain chat. */
export const whoOf = (chat: ChatEntry): string => (chat.agent ? own(chat.agent.name) : "Plain chat");

/** Every computer the list knows of: the ones with a chat, and the ones that did not answer. */
export function computersIn(list: ChatList): { id: string; name: string }[] {
  const all = [...list.items.map((chat) => chat.computer), ...list.silent];
  return [...new Map(all.map((computer) => [computer.id, computer])).values()];
}

export const CHATS_PAGE = 50;

export type ChatShow = "all" | ChatWork;
export const CHAT_SHOWS: readonly ChatShow[] = ["all", "waiting", "working", "failed", "done"];

export interface ChatsUi {
  query: string;
  /** null: every computer. */
  computer: string | null;
  show: ChatShow;
  /** "Show more" after this many rows. */
  limit: number;
  /** The filter sheet is open. */
  sheet: boolean;
}

export const initialChatsUi: ChatsUi = { query: "", computer: null, show: "all", limit: CHATS_PAGE, sheet: false };

export type ChatsAction =
  | { type: "query"; value: string }
  | { type: "computer"; id: string | null }
  | { type: "show"; value: ChatShow }
  | { type: "sheet"; open: boolean }
  | { type: "more" }
  | { type: "clear" };

export function chatsReducer(ui: ChatsUi, action: ChatsAction): ChatsUi {
  switch (action.type) {
    case "query":
      return { ...ui, query: action.value, limit: CHATS_PAGE };
    case "computer":
      return { ...ui, computer: action.id, limit: CHATS_PAGE };
    case "show":
      return { ...ui, show: action.value, limit: CHATS_PAGE };
    case "sheet":
      return { ...ui, sheet: action.open };
    case "more":
      return { ...ui, limit: ui.limit + CHATS_PAGE };
    case "clear":
      return { ...initialChatsUi, sheet: ui.sheet };
  }
}

/** A filter of the sheet is on (the search is seen in its own field). */
export const isFiltered = (ui: ChatsUi): boolean => ui.computer !== null || ui.show !== "all";

/** Whether a chat has the words: its title, its line, who answers and where. */
export function matchesChat(chat: ChatEntry, query: string): boolean {
  const needle = query.trim().toLowerCase();
  return needle === "" || [chat.title, lineOf(chat) ?? "", unmarked(whoOf(chat)), chat.computer.name].some((text) => text.toLowerCase().includes(needle));
}

export type ChatGroupId = "active" | "today" | "earlier";
export const GROUP_LABEL: Record<ChatGroupId, string> = { active: "Active now", today: "Today", earlier: "Earlier" };

export interface ChatsPage {
  groups: { id: ChatGroupId; rows: ChatEntry[]; count: number }[];
  /** The chats drawn, the ones that match, and all of them. */
  drawn: number;
  matched: number;
  total: number;
}

const groupOf = (chat: ChatEntry, now: Date): ChatGroupId =>
  chat.state === "waiting" || chat.state === "working" ? "active" : sameDay(chat.updated_at, now.toISOString()) ? "today" : "earlier";

/** The list after the search and the filters, in its three parts: what works or waits, today's, and the rest. */
export function pageOfChats(list: ChatList, ui: ChatsUi, now: Date): ChatsPage {
  // An older computer names no state: the filter that came with an address (`?show=waiting`) hides nothing then.
  const show = list.states ? ui.show : "all";
  const kept = list.items.filter((chat) => (ui.computer === null || chat.computer.id === ui.computer) && (show === "all" || chat.state === show) && matchesChat(chat, ui.query));
  let left = ui.limit;
  const groups = (["active", "today", "earlier"] as const).flatMap((id) => {
    const all = kept.filter((chat) => groupOf(chat, now) === id);
    const rows = all.slice(0, left);
    left -= rows.length;
    return rows.length > 0 ? [{ id, rows, count: all.length }] : [];
  });
  return { groups, drawn: Math.min(kept.length, ui.limit), matched: kept.length, total: list.items.length };
}

/** The chats that wait now and did not in the list before: what a refresh tells the person. */
export function newlyWaiting(before: ChatList | null, after: ChatList): ChatEntry[] {
  if (before === null) {
    return [];
  }
  const waited = new Set(before.items.filter((chat) => chat.state === "waiting").map((chat) => chat.id));
  return after.items.filter((chat) => chat.state === "waiting" && !waited.has(chat.id));
}
