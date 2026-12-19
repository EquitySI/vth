import type { SidebarBot } from "../../design/contract/workspace";
import { layout } from "../../design/tokens/tokens";
import type { SectionId } from "./places";

// What the viewer did with the sidebar: how wide it is, whether it shows, whether the agent list is open, its order and
// filters, and what is searched for. Pure: the shell keeps the lasting part for the viewer.

export const SIDEBAR_STEP = 16;
/** Agents shown before "Show more". */
export const BOTS_PAGE = 50;
/** The one item that opens and closes: Agents. */
export type GroupId = "agents";

/** The order of the agent list: as the PC gives it, the newest spoke first, or by name. */
export type AgentSort = "manual" | "recent" | "name";
export const AGENT_SORTS: readonly AgentSort[] = ["manual", "recent", "name"];

export interface SidebarModel {
  width: number;
  /** Hidden by the viewer, in a wide window. */
  hidden: boolean;
  /** Opened over the page, in a narrow window. */
  over: boolean;
  /** What the viewer chose per item; see `sectionOpen` for one not named here. */
  sections: Readonly<Partial<Record<GroupId, boolean>>>;
  sort: AgentSort;
  /** Leave out the agents that are off, and those whose schedules are all paused. */
  hideOff: boolean;
  hidePaused: boolean;
  /** The search field's text; null while it is closed. */
  search: string | null;
  limit: number;
}

export const INITIAL_SIDEBAR: SidebarModel = {
  width: layout.sidebarDefault,
  hidden: false,
  over: false,
  sections: {},
  sort: "manual",
  hideOff: false,
  hidePaused: false,
  search: null,
  limit: BOTS_PAGE,
};

export type SidebarAction =
  /** Hide or show it; in a narrow window it opens over the page instead. */
  | { type: "toggle"; narrow: boolean }
  | { type: "close-over" }
  | { type: "width"; width: number }
  | { type: "section"; id: GroupId; open: boolean }
  /** The address moved into a section: the agent list that was closed opens again. */
  | { type: "arrive"; id: SectionId }
  | { type: "search"; text: string | null }
  | { type: "sort"; sort: AgentSort }
  | { type: "hide"; which: "off" | "paused"; on: boolean }
  | { type: "more-bots" };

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
    case "arrive":
      if (action.id !== "agents" || model.sections.agents !== false) {
        return model;
      }
      return { ...model, sections: {} };
    case "search":
      // A search looks through every agent, so the list opens with it.
      return { ...model, search: action.text, sections: action.text === null ? model.sections : { ...model.sections, agents: true }, limit: BOTS_PAGE };
    case "sort":
      return { ...model, sort: action.sort, limit: BOTS_PAGE };
    case "hide":
      return action.which === "off" ? { ...model, hideOff: action.on, limit: BOTS_PAGE } : { ...model, hidePaused: action.on, limit: BOTS_PAGE };
    case "more-bots":
      return { ...model, limit: model.limit + BOTS_PAGE };
  }
}

/** A narrow window hides the sidebar until asked; a wide one shows it until hidden. */
export const sidebarShown = (model: SidebarModel, narrow: boolean): boolean => (narrow ? model.over : !model.hidden);

/** As the viewer chose; else the agent list is open. */
export const sectionOpen = (model: SidebarModel, id: GroupId): boolean => model.sections[id] ?? true;

/** The part that is kept for the viewer. */
export type SidebarKept = Pick<SidebarModel, "width" | "hidden" | "sections" | "sort" | "hideOff" | "hidePaused">;

export function keptOf({ width, hidden, sections, sort, hideOff, hidePaused }: SidebarModel): SidebarKept {
  return { width, hidden, sections, sort, hideOff, hidePaused };
}

/** What was kept, as far as it can be trusted: anything unreadable is the default. */
export function restored(raw: unknown): SidebarModel {
  if (typeof raw !== "object" || raw === null) {
    return INITIAL_SIDEBAR;
  }
  const kept = raw as Partial<Record<keyof SidebarKept, unknown>>;
  const sections = typeof kept.sections === "object" && kept.sections !== null ? (kept.sections as Record<string, unknown>) : {};
  return {
    ...INITIAL_SIDEBAR,
    width: typeof kept.width === "number" && Number.isFinite(kept.width) ? clampWidth(kept.width) : INITIAL_SIDEBAR.width,
    hidden: kept.hidden === true,
    sections: typeof sections.agents === "boolean" ? { agents: sections.agents } : {},
    sort: AGENT_SORTS.find((sort) => sort === kept.sort) ?? "manual",
    hideOff: kept.hideOff === true,
    hidePaused: kept.hidePaused === true,
  };
}

const has = (text: string, words: string) => text.toLowerCase().includes(words);

/** An agent whose schedules are all paused: the PC says so (`paused` of `bots list`), else it has schedules and none
 * will fire. */
export const isPaused = (bot: SidebarBot): boolean =>
  bot.paused ?? (bot.schedules.length > 0 && bot.schedules.every((item) => item.status === "paused" || item.status === "scheduler-paused"));

/** When the agent last spoke: `last_spoke_at` of `bots list`, else its newest chat; null when nothing names a moment. */
function lastSpoke(bot: SidebarBot): Date | null {
  const told = momentOf(bot.last_spoke_at);
  if (told) {
    return told;
  }
  return bot.chats.reduce<Date | null>((last, chat) => {
    const moment = momentOf(chat.updated_at);
    return moment && (!last || moment > last) ? moment : last;
  }, null);
}

/** The agents as the list draws them: filtered by the hide switches and the search by name, in the order chosen, cut to
 * what fits. `found` is how many are left before the cut. */
export function agentsOf(bots: readonly SidebarBot[], model: SidebarModel): { rows: SidebarBot[]; more: number; found: number } {
  const words = model.search?.trim().toLowerCase() ?? "";
  const kept = bots.filter((bot) => (!words || has(bot.name, words)) && !(model.hideOff && !bot.enabled) && !(model.hidePaused && isPaused(bot)));
  const spoke = (bot: SidebarBot) => lastSpoke(bot)?.getTime() ?? 0;
  const found =
    model.sort === "recent"
      ? [...kept].sort((a, b) => spoke(b) - spoke(a))
      : model.sort === "name"
        ? [...kept].sort((a, b) => a.name.localeCompare(b.name))
        : kept;
  const rows = found.slice(0, model.limit);
  return { rows, more: found.length - rows.length, found: found.length };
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

/** What stands beside an agent's name: that it is off, else when it last spoke. A turn that runs is said by its line
 * and the dot on its row (`botLine`, `botState`). */
export function botMeta(bot: SidebarBot, now: Date): string {
  if (!bot.enabled) {
    return "Off";
  }
  const last = lastSpoke(bot);
  return last && momentOf(now.getTime()) ? span(last, now) : "";
}

/** A turn of the agent runs: this window streams one, or the PC says so (`replying` of `bots list`). */
const isReplying = (bot: SidebarBot): boolean => bot.busy || bot.replying === true;

/** The muted second line of an agent's row: what it is doing (a turn that runs), else what it is for. */
export const botLine = (bot: SidebarBot): string => (isReplying(bot) ? "Replying" : bot.description);

/** The state of the dot on an agent's row: replying wins over off. */
export const botState = (bot: SidebarBot): "replying" | "off" | null => (isReplying(bot) ? "replying" : !bot.enabled ? "off" : null);

/** The tree with the bots this window streams a turn of marked busy (Spec 39 section 9.4). */
export function withBusy(bots: readonly SidebarBot[], busy: readonly string[]): SidebarBot[] {
  return bots.map((bot) => (bot.busy === busy.includes(bot.id) ? bot : { ...bot, busy: !bot.busy }));
}

export const agentAddress = (id: string): string => `/agents/${encodeURIComponent(id)}`;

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

/** The agent whose page or chat the address shows. */
export function markedAgent(address: string, bots: readonly SidebarBot[]): string | null {
  const at = address.indexOf("?");
  const path = at === -1 ? address : address.slice(0, at);
  if (path === "/chat") {
    const session = new URLSearchParams(at === -1 ? "" : address.slice(at + 1)).get("session");
    return session ? (bots.find((bot) => bot.chats.some((chat) => chat.id === session))?.id ?? null) : null;
  }
  const bot = /^\/agents\/([^/]+)$/.exec(path)?.[1];
  return bot ? decodeURIComponent(bot) : null;
}
