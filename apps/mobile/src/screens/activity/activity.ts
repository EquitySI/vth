import type { ActivityItem, ActivityList, AgentEvent, AgentEventKind } from "../../design/contract/activity";
import { isPlainLine } from "../../design/contract/chatList";
import type { DotTone } from "../../design/primitives";
import { appRouteOf } from "../../features/alerts/links";
import { APP_PLACES, accountAddress, scheduleAddress } from "../app-shell/places";
import { chatAddress } from "../chat/context";
import { SEVERITY_WORD } from "./facts";

// The Activity as a person reads it: what a row says, which rows a filter leaves in, how they are grouped and where one leads.
// Every function is pure.

export type ActivityFilter = "all" | "unread" | "needs";

export const FILTERS: { value: ActivityFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "unread", label: "Unread" },
  { value: "needs", label: "Needs you" },
];

/** Rows drawn first, and added by "Show more". */
export const ACTIVITY_PAGE = 50;

/** The list reads again this often while it is in front (Spec 30 section 14.9). */
export const ACTIVITY_MS = 30_000;

export function filterOf(value: string | undefined): ActivityFilter {
  return value === "unread" || value === "needs" ? value : "all";
}

export function activityAddress(filter: ActivityFilter, item?: string): string {
  const query = new URLSearchParams({ ...(filter === "all" ? {} : { filter }), ...(item ? { item } : {}) }).toString();
  return `${APP_PLACES.activity.address}${query ? `?${query}` : ""}`;
}

/** It waits for the person: a question until its chat has the answer, a failure or a critical alert until it is read. */
export function needsYou(item: ActivityItem): boolean {
  if (item.type === "alert") {
    return item.severity === "critical" && !item.read;
  }
  return item.asks || (item.kind !== "finished" && !item.read);
}

const EVENT_WORD: Record<AgentEventKind, string> = { confirm: "Needs your yes", share: "Asks you", failed: "Failed", finished: "Finished" };
const EVENT_TONE: Record<AgentEventKind, DotTone> = { confirm: "warning", share: "warning", failed: "danger", finished: "success" };

function eventText({ kind, session, skill }: AgentEvent): string {
  switch (kind) {
    case "confirm":
      return "It asks before it goes on. Its chat says for what.";
    case "share":
      return `It asks to ${skill?.action === "delete" ? "delete the shared skill" : "share the skill"} ${skill?.name ?? ""}. Say yes or no on the PC.`;
    case "failed":
      return session === null ? "The run did not end well. The schedule has its runs." : "The turn did not end well. The chat says why.";
    case "finished":
      return session === null ? "The run ended. The schedule has its runs." : "The answer is in the chat.";
  }
}

/** What an agent's scheduled turn left as an alert: the computer's own line names the command and the error's code. */
const SCHEDULED: [RegExp, string][] = [
  [/a scheduled order was refused$/, "An order of this run did not go through. The schedule has its runs."],
  [/a scheduled turn did not start$/, "The turn did nothing this time. The schedule has its runs."],
];

export interface ActivityWords {
  title: string;
  /** null: the computer's line is no plain one. */
  text: string | null;
  tone: DotTone;
  word: string;
}

export function wordsOf(item: ActivityItem): ActivityWords {
  if (item.type === "agent") {
    return { title: item.title, text: eventText(item), tone: EVENT_TONE[item.kind], word: EVENT_WORD[item.kind] };
  }
  const { title, message, severity } = item;
  const scheduled = SCHEDULED.find(([pattern]) => pattern.test(title))?.[1];
  return {
    title,
    text: scheduled ?? (isPlainLine(message) ? message : null),
    tone: severity === "critical" ? "danger" : severity,
    word: SEVERITY_WORD[severity],
  };
}

/** The agent it is about, by name, or null. An alert says in its title what it is about. */
export const whoOf = (item: ActivityItem): string | null => (item.type === "agent" ? item.agent : null);

/** What waited when it was opened keeps its place while it is open: opening it is what made it read. */
const waits = (item: ActivityItem, open: string | null): boolean => needsYou(item) || (item.id === open && needsYou({ ...item, read: false }));

/** The open item stays in the list, although opening it made it read. */
export function shownItems(list: ActivityList, filter: ActivityFilter, open: string | null): ActivityItem[] {
  return list.items.filter((item) => filter === "all" || item.id === open || (filter === "unread" ? !item.read : needsYou(item)));
}

export interface ActivityGroup {
  id: "needs" | "today" | "yesterday" | "earlier";
  label: string;
  items: ActivityItem[];
}

const LABEL: Record<ActivityGroup["id"], string> = { needs: "Needs you", today: "Today", yesterday: "Yesterday", earlier: "Earlier" };

const dayOf = (at: Date): number => Math.floor((at.getTime() - at.getTimezoneOffset() * 60_000) / 86_400_000);

/** What waits is first, then the days, each newest first. An empty group is left out. */
export function groupsOf(items: readonly ActivityItem[], now: Date, open: string | null = null): ActivityGroup[] {
  const today = dayOf(now);
  const placeOf = (item: ActivityItem): ActivityGroup["id"] => {
    if (waits(item, open)) {
      return "needs";
    }
    const back = today - dayOf(new Date(item.at));
    return back <= 0 ? "today" : back === 1 ? "yesterday" : "earlier";
  };
  return (["needs", "today", "yesterday", "earlier"] as const)
    .map((id) => ({ id, label: LABEL[id], items: items.filter((item) => placeOf(item) === id) }))
    .filter((group) => group.items.length > 0);
}

/** The place in the app an item leads to, or null: only the PC has its page. */
export function opensOf(item: ActivityItem): { label: string; address: string } | null {
  if (item.type === "agent") {
    if (item.session !== null) {
      return { label: item.kind === "confirm" ? "Answer in the chat" : "Open the chat", address: chatAddress(item.session) };
    }
    return item.agent_id !== null && item.schedule !== null ? { label: "Open the schedule", address: scheduleAddress(item.agent_id, item.schedule) } : null;
  }
  const route = appRouteOf(item.link);
  const account = route?.params?.["account"];
  if (account !== undefined) {
    return { label: "Open the account", address: accountAddress(account) };
  }
  if (route?.pathname === "/(tabs)/agents/schedules") {
    const { bot, schedule } = item.details;
    return typeof bot === "string" && typeof schedule === "string"
      ? { label: "Open the schedule", address: scheduleAddress(bot, schedule) }
      : { label: "Open the schedules", address: APP_PLACES.schedules.address };
  }
  return null;
}

/** "5 unread, 3 need you". */
export function countLine(list: ActivityList, open: string | null = null): string {
  const needs = list.items.filter((item) => waits(item, open)).length;
  return `${list.unread} unread, ${needs} ${needs === 1 ? "needs" : "need"} you`;
}

const seqOf = (id: string): number => Number(id.slice(3));

/** The newest id of each series in the list: Mark all read stops there, so what came after the list was read stays unread. */
export function newestOf(items: readonly ActivityItem[]): string[] {
  return ["al_", "ev_"].flatMap((series) => {
    const ids = items.map((item) => item.id).filter((id) => id.startsWith(series));
    return ids.length === 0 ? [] : [ids.reduce((top, id) => (seqOf(id) > seqOf(top) ? id : top))];
  });
}

export function withRead(list: ActivityList, id: string, read: boolean): ActivityList {
  const turned = list.items.some((item) => item.id === id && item.read !== read) ? 1 : 0;
  return { ...list, unread: Math.max(0, list.unread + (read ? -turned : turned)), items: list.items.map((item) => (item.id === id ? { ...item, read } : item)) };
}

/** After Mark all read: these and every older one of their series are read, also what is not listed. */
export function withAllRead(list: ActivityList, through: readonly string[]): ActivityList {
  const items = list.items.map((item) => (through.some((id) => id.startsWith(item.id.slice(0, 3)) && seqOf(item.id) <= seqOf(id)) ? { ...item, read: true } : item));
  return { ...list, unread: items.filter((item) => !item.read).length, items };
}
