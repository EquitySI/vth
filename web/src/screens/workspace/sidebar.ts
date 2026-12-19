import type { SidebarBot, SidebarChat, SidebarSchedule } from "../../design/contract/workspace";
import { layout } from "../../design/tokens/tokens";
import type { SectionId } from "./places";

// What the viewer did with the sidebar: how wide it is, whether it shows, which sections and bots are open
// and what is searched for. Pure: the prototype keeps the lasting part for the viewer.

export const SIDEBAR_STEP = 16;
/** Agents shown before "Show more". */
export const BOTS_PAGE = 50;
/** Chats, and schedules, shown under a bot before "N more". */
export const LEAVES = 5;

/** The entry of the left bar that opens and closes: Agents, over its tree of agents. */
export type GroupId = "agents";
const GROUPS: readonly GroupId[] = ["agents"];

export interface SidebarModel {
  width: number;
  /** Hidden by the viewer, in a wide window. */
  hidden: boolean;
  /** Opened over the page, in a narrow window. */
  over: boolean;
  /** What the viewer chose per section; see `sectionOpen` for one not named here. */
  sections: Readonly<Partial<Record<GroupId, boolean>>>;
  /** What the viewer chose per bot; a bot not named here is open only when it is the first. */
  bots: Readonly<Record<string, boolean>>;
  /** The search field's text; null while it is closed. */
  search: string | null;
  limit: number;
  /** The cut lists shown whole: "bot:chats" or "bot:schedules". */
  whole: readonly string[];
}

export const INITIAL_SIDEBAR: SidebarModel = {
  width: layout.sidebarDefault,
  hidden: false,
  over: false,
  sections: {},
  bots: {},
  search: null,
  limit: BOTS_PAGE,
  whole: [],
};

export type SidebarAction =
  /** Hide or show it; in a narrow window it opens over the page instead. */
  | { type: "toggle"; narrow: boolean }
  | { type: "close-over" }
  | { type: "width"; width: number }
  | { type: "section"; id: GroupId; open: boolean }
  /** The address moved into a section: one that was closed opens again. */
  | { type: "arrive"; id: SectionId }
  | { type: "bot"; id: string; open: boolean }
  | { type: "search"; text: string | null }
  | { type: "more-bots" }
  | { type: "whole"; key: string };

export const clampWidth = (width: number): number => Math.min(layout.sidebarMax, Math.max(layout.sidebarMin, Math.round(width)));

export function sidebarReducer(model: SidebarModel, action: SidebarAction): SidebarModel {
  switch (action.type) {
    case "toggle":
      return action.narrow ? { ...model, over: !model.over } : { ...model, hidden: !model.hidden, over: false };
    case "close-over":
      return model.over ? { ...model, over: false } : model;
    case "width":
      return { ...model, width: clampWidth(action.width) };
    case "section":
      return { ...model, sections: { ...model.sections, [action.id]: action.open } };
    case "arrive": {
      const id = GROUPS.find((group) => group === action.id);
      if (!id || model.sections[id] !== false) {
        return model;
      }
      return { ...model, sections: Object.fromEntries(Object.entries(model.sections).filter(([key]) => key !== id)) };
    }
    case "bot":
      return { ...model, bots: { ...model.bots, [action.id]: action.open } };
    case "search":
      // A search looks through every agent, so the entry opens with it.
      return { ...model, search: action.text, sections: action.text === null ? model.sections : { ...model.sections, agents: true }, limit: BOTS_PAGE };
    case "more-bots":
      return { ...model, limit: model.limit + BOTS_PAGE };
    case "whole":
      return model.whole.includes(action.key) ? model : { ...model, whole: [...model.whole, action.key] };
  }
}

/** A narrow window hides the sidebar until asked; a wide one shows it until hidden. */
export const sidebarShown = (model: SidebarModel, narrow: boolean): boolean => (narrow ? model.over : !model.hidden);

/** As the viewer chose; else Agents is open. */
export const sectionOpen = (model: SidebarModel, id: GroupId): boolean => model.sections[id] ?? true;

/** The part that is kept for the viewer. */
export type SidebarKept = Pick<SidebarModel, "width" | "hidden" | "sections" | "bots">;

export function keptOf({ width, hidden, sections, bots }: SidebarModel): SidebarKept {
  return { width, hidden, sections, bots };
}

/** What was kept, as far as it can be trusted: anything unreadable is the default. */
export function restored(raw: unknown): SidebarModel {
  if (typeof raw !== "object" || raw === null) {
    return INITIAL_SIDEBAR;
  }
  const kept = raw as Partial<Record<keyof SidebarKept, unknown>>;
  const flags = (value: unknown): Record<string, boolean> =>
    typeof value === "object" && value !== null
      ? Object.fromEntries(Object.entries(value).filter((entry): entry is [string, boolean] => typeof entry[1] === "boolean"))
      : {};
  return {
    ...INITIAL_SIDEBAR,
    width: typeof kept.width === "number" && Number.isFinite(kept.width) ? clampWidth(kept.width) : INITIAL_SIDEBAR.width,
    hidden: kept.hidden === true,
    sections: flags(kept.sections),
    bots: flags(kept.bots),
  };
}

export interface BotNode {
  bot: SidebarBot;
  chats: SidebarChat[];
  schedules: SidebarSchedule[];
  open: boolean;
  /** How many the cut lists leave out. */
  moreChats: number;
  moreSchedules: number;
}

const has = (text: string, words: string) => text.toLowerCase().includes(words);

/** The tree as it is drawn: filtered by the search, cut to what fits, with the open bots marked. */
export function treeOf(bots: readonly SidebarBot[], model: SidebarModel): { nodes: BotNode[]; more: number } {
  const words = model.search?.trim().toLowerCase() ?? "";
  const found = bots.flatMap((bot, index) => {
    const named = !words || has(bot.name, words);
    const chats = named ? bot.chats : bot.chats.filter((chat) => has(chat.title, words));
    const schedules = named ? bot.schedules : bot.schedules.filter((item) => has(item.name, words));
    if (!named && chats.length === 0 && schedules.length === 0) {
      return [];
    }
    // A match among the chats or schedules opens its bot, so the match can be seen.
    const open = (!named && words !== "") || (model.bots[bot.id] ?? index === 0);
    return [{ bot, chats, schedules, open }];
  });
  const nodes = found.slice(0, model.limit).map(({ bot, chats, schedules, open }) => {
    const cut = <T,>(rows: T[], key: string): T[] => (model.whole.includes(`${bot.id}:${key}`) ? rows : rows.slice(0, LEAVES));
    const shownChats = cut(chats, "chats");
    const shownSchedules = cut(schedules, "schedules");
    return {
      bot,
      open,
      chats: shownChats,
      schedules: shownSchedules,
      moreChats: chats.length - shownChats.length,
      moreSchedules: schedules.length - shownSchedules.length,
    };
  });
  return { nodes, more: found.length - nodes.length };
}

/** "now", "4m", "2h", "3d": how long ago, or how long until, in the width of a sidebar. */
export function span(from: Date, to: Date): string {
  const minutes = Math.floor(Math.abs(to.getTime() - from.getTime()) / 60_000);
  if (minutes < 1) {
    return "now";
  }
  if (minutes < 60) {
    return `${minutes}m`;
  }
  return minutes < 48 * 60 ? `${Math.floor(minutes / 60)}h` : `${Math.floor(minutes / (24 * 60))}d`;
}

/** The moment a time names, or null when it names none: a missing time, an unreadable one and the epoch (0, which a
 * store writes for "never") are no moment. */
export function momentOf(time: string | number | null | undefined): Date | null {
  if (time === null || time === undefined || time === "") {
    return null;
  }
  const at = typeof time === "number" ? time : Date.parse(time);
  return Number.isFinite(at) && at > 0 ? new Date(at) : null;
}

/** How long ago a time was, in the width of a sidebar; nothing ("") when the time names no moment. */
export function ageOf(time: string | number | null | undefined, now: Date): string {
  const moment = momentOf(time);
  // A clock that reads the epoch has no "now": an age against it would be the days since 1970.
  return moment && momentOf(now.getTime()) ? span(moment, now) : "";
}

/** What stands beside a bot's name: this window's turn, that it is off, else when its newest chat spoke. */
export function botMeta(bot: SidebarBot, now: Date): string {
  if (bot.busy) {
    return "Replying";
  }
  if (!bot.enabled) {
    return "Off";
  }
  const newest = bot.chats.reduce<Date | null>((last, chat) => {
    const moment = momentOf(chat.updated_at);
    return moment && (!last || moment > last) ? moment : last;
  }, null);
  return newest && momentOf(now.getTime()) ? span(newest, now) : "";
}

/** The tree with the bots this window streams a turn of marked busy (Spec 39 section 9.4). */
export function withBusy(bots: readonly SidebarBot[], busy: readonly string[]): SidebarBot[] {
  return bots.map((bot) => (bot.busy === busy.includes(bot.id) ? bot : { ...bot, busy: !bot.busy }));
}

/** When a schedule runs next, or the word for why it will not. */
export function scheduleMeta(item: SidebarSchedule, now: Date): string {
  if (item.status === "paused" || item.status === "scheduler-paused") {
    return "Paused";
  }
  if (item.status === "done") {
    return "Done";
  }
  if (item.status === "bot-disabled") {
    return "Off";
  }
  if (!item.next_run_at) {
    return "No next run";
  }
  if (!momentOf(now.getTime())) {
    return "";
  }
  const left = span(now, new Date(item.next_run_at));
  return left === "now" ? "due" : `in ${left}`;
}

export const chatAddress = (id: string): string => `/chat?session=${encodeURIComponent(id)}`;
export const botPageAddress = (id: string): string => `/agents/${encodeURIComponent(id)}`;
export const scheduleAddress = (bot: string, id: string): string => `/schedules?schedule=${encodeURIComponent(`${bot}:${id}`)}`;

/** Pages that belong to a top-level entry without being its view: Generate examples opens from Home. */
const OWNED_PAGES: Readonly<Record<SectionId, readonly string[]>> = { home: ["/examples"], research: [], live: [], schedules: [], agents: [] };

/** The mark of an entry of the left bar (Home, Research, Live, Schedules, Agents): only an address that is one of the section's
 * views, or one of its own pages, marks it; "page" on the address the entry opens. An address of no view (Settings, a
 * mistyped one) marks no row. */
export function entryMark(
  place: { section: SectionId; view: string | null },
  path: string,
  section: SectionId,
  address: string,
): false | "page" | "true" {
  if (place.section !== section) {
    return false;
  }
  if (place.view === null && !OWNED_PAGES[section].some((page) => path === page || path.startsWith(`${page}/`))) {
    return false;
  }
  return path === address ? "page" : "true";
}

export type SidebarMark = { kind: "bot" | "chat" | "schedule"; id: string } | null;

/** What of the tree the address shows. */
export function markOf(address: string): SidebarMark {
  const at = address.indexOf("?");
  const path = at === -1 ? address : address.slice(0, at);
  const query = new URLSearchParams(at === -1 ? "" : address.slice(at + 1));
  if (path === "/chat") {
    const session = query.get("session");
    return session ? { kind: "chat", id: session } : null;
  }
  if (path === "/schedules") {
    // The key reads `<agent>:<name>`; an old link's `<bot>/<id>` marks the same schedule.
    const schedule = query.get("schedule") ?? query.get("open");
    return schedule ? { kind: "schedule", id: schedule.replace("/", ":") } : null;
  }
  const bot = /^\/agents\/([^/]+)$/.exec(path)?.[1];
  return bot ? { kind: "bot", id: decodeURIComponent(bot) } : null;
}
