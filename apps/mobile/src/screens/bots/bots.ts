import type { BotListItem, BotsView } from "../../design/contract/bots";

// What the Bots list keeps besides its data: the search and how many rows are shown, and the groups the rows are drawn
// in. Pure, so a test checks it.

/** The rows shown first, and added by each "Show more" (Spec 16 section 17.4). */
export const PAGE = 50;

export interface BotsUi {
  query: string;
  limit: number;
}

export const initialBotsUi: BotsUi = { query: "", limit: PAGE };

export type BotsAction = { type: "query"; value: string } | { type: "more" };

export function botsReducer(ui: BotsUi, action: BotsAction): BotsUi {
  return action.type === "query" ? { query: action.value, limit: PAGE } : { ...ui, limit: ui.limit + PAGE };
}

export interface BotGroup {
  id: string;
  title: string;
  /** The department's head, or null. */
  head: string | null;
  items: BotListItem[];
}

const NO_DEPARTMENT = "none";

/** The chief of staff first, then each department with its head first, then the bots without a department. */
export function groupBots(view: BotsView): BotGroup[] {
  const chief = view.items.filter((bot) => bot.kind === "father");
  const groups: BotGroup[] = chief.length > 0 ? [{ id: "chief", title: "Chief of staff", head: null, items: chief }] : [];
  const byHead = (a: BotListItem, b: BotListItem) => Number(b.is_head) - Number(a.is_head);
  const nameOf = new Map(view.items.map((bot) => [bot.id, bot.name]));
  for (const department of view.departments) {
    const items = view.items.filter((bot) => bot.kind === "bot" && bot.department === department.id).sort(byHead);
    if (items.length > 0) {
      groups.push({ id: department.id, title: department.name, head: department.head ? (nameOf.get(department.head) ?? null) : null, items });
    }
  }
  const known = new Set(view.departments.map((department) => department.id));
  const rest = view.items.filter((bot) => bot.kind === "bot" && (bot.department === null || !known.has(bot.department)));
  if (rest.length > 0) {
    groups.push({ id: NO_DEPARTMENT, title: "No department", head: null, items: rest });
  }
  return groups;
}

export function matches(bot: BotListItem, query: string): boolean {
  const needle = query.trim().toLowerCase();
  return needle === "" || [bot.name, bot.id, bot.description].some((text) => text.toLowerCase().includes(needle));
}

export interface BotsPage {
  groups: BotGroup[];
  /** Bots that match the search. */
  matched: number;
  /** Bots drawn. */
  shown: number;
  total: number;
}

/** The groups after the search, cut to the first `limit` rows in display order. */
export function pageOf(view: BotsView, query: string, limit: number): BotsPage {
  const all = groupBots(view).map((group) => ({ ...group, items: group.items.filter((bot) => matches(bot, query)) }));
  const matched = all.reduce((sum, group) => sum + group.items.length, 0);
  let room = limit;
  const groups: BotGroup[] = [];
  for (const group of all) {
    if (room <= 0) {
      break;
    }
    const items = group.items.slice(0, room);
    room -= items.length;
    if (items.length > 0) {
      groups.push({ ...group, items });
    }
  }
  return { groups, matched, shown: Math.min(matched, limit), total: view.items.length };
}

export function botAddress(id: string): string {
  return `/bots/${encodeURIComponent(id)}`;
}
