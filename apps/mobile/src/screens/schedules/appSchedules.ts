import type { RunStatus, ScheduleInfo } from "../../api/types";
import type { DotTone } from "../../design/primitives";
import { untilText } from "../agents/page";
import { scheduleAddress } from "../app-shell/places";
import type { ScheduleRow, SchedulesData } from "./client";

// The list of Schedules that is not drawing: how a row reads, how the rows are grouped, and which of them the search and the
// filter leave in.

/** The schedules are read again this often while the list is open. */
export const SCHEDULES_MS = 15_000;
/** Rows drawn first, and added by "Show more". */
export const PAGE = 50;

export type ScheduleShow = "all" | "on" | "off" | "look";

export interface ScheduleFilters {
  /** An agent's id, or "all". */
  agent: string;
  show: ScheduleShow;
}

export const NO_FILTERS: ScheduleFilters = { agent: "all", show: "all" };

export const SHOWS: readonly { value: ScheduleShow; label: string }[] = [
  { value: "all", label: "All" },
  { value: "on", label: "Turned on" },
  { value: "off", label: "Turned off" },
  { value: "look", label: "Needs a look" },
];

type Named = Pick<ScheduleInfo, "bot_id" | "id">;

export const keyOf = (item: Named): string => `${item.bot_id}:${item.id}`;
export const addressOf = (item: Named): string => scheduleAddress(item.bot_id, item.id);

/** `<agent>:<schedule>` of an address; null when it names none. */
export function splitKey(key: string | undefined): { agent: string; id: string } | null {
  const at = key?.indexOf(":") ?? -1;
  return key !== undefined && at > 0 && at < key.length - 1 ? { agent: key.slice(0, at), id: key.slice(at + 1) } : null;
}

export const isCommand = (item: Pick<ScheduleInfo, "kind">): boolean => item.kind === "command";

/** The side of its switch: on also while the agent or the whole scheduler is off, for the schedule was not turned off. */
export const isOn = (item: Pick<ScheduleInfo, "enabled" | "status">): boolean => item.enabled && item.status !== "done";

/** A command schedule is only read here, and a finished one has nothing left to turn on. */
export const canSwitch = (item: Pick<ScheduleInfo, "kind" | "status">): boolean => !isCommand(item) && item.status !== "done";

/** Its last run went wrong. */
export const needsLook = (item: Pick<ScheduleInfo, "last_run">): boolean => lastWord(item) !== null;

/** The state of a schedule in one word with a dot; the word alone says it. */
export function stateOf(item: ScheduleInfo, now: Date): { tone: DotTone; word: string } {
  if (item.last_run?.status === "running") {
    return { tone: "info", word: "Running now" };
  }
  if (item.status === "done") {
    return { tone: "muted", word: "Finished, it ran once" };
  }
  if (!item.enabled || item.status === "paused") {
    return { tone: "muted", word: "Off" };
  }
  if (item.status === "bot-disabled") {
    return { tone: "warning", word: "Waits: the agent is off" };
  }
  if (item.status === "scheduler-paused") {
    return { tone: "warning", word: "Waits: all schedules are paused" };
  }
  return { tone: "success", word: item.next_run_at ? `Next ${untilText(item.next_run_at, now)}` : "On" };
}

/** How the last run ended, when it did not end well. */
export function lastWord(item: Pick<ScheduleInfo, "last_run">): string | null {
  return item.last_run?.status === "failed" ? "Last run failed" : item.last_run?.status === "timeout" ? "Last run timed out" : null;
}

const plain = (text: string): string => text.normalize("NFD").replace(/\p{M}/gu, "").replace(/đ/gi, "d").toLowerCase();

export function shownSchedules(items: readonly ScheduleRow[], { agent, show }: ScheduleFilters, query: string): ScheduleRow[] {
  const wanted = plain(query.trim());
  return items.filter(
    (item) =>
      (agent === "all" || item.bot_id === agent) &&
      (show === "all" || (show === "look" ? needsLook(item) : isOn(item) === (show === "on"))) &&
      plain(`${item.name} ${item.bot_name}`).includes(wanted),
  );
}

export interface AgentGroup {
  id: string;
  name: string;
  items: ScheduleRow[];
}

/** One group an agent, in the order the computer lists them. */
export function byAgent(items: readonly ScheduleRow[]): AgentGroup[] {
  const groups = new Map<string, AgentGroup>();
  for (const item of items) {
    const group = groups.get(item.bot_id) ?? { id: item.bot_id, name: item.bot_name, items: [] };
    group.items.push(item);
    groups.set(item.bot_id, group);
  }
  return [...groups.values()];
}

/** "12 schedules, 8 on". */
export function countLine(items: readonly ScheduleRow[]): string {
  return `${items.length} ${items.length === 1 ? "schedule" : "schedules"}, ${items.filter(isOn).length} on`;
}

export interface RunChange {
  name: string;
  status: RunStatus;
}

/** The run that started or ended between two reads of the list. */
export function runChange(before: SchedulesData | null, after: SchedulesData): RunChange | null {
  if (before === null) {
    return null;
  }
  const known = new Map(before.items.map((item) => [keyOf(item), item.last_run]));
  for (const item of after.items) {
    const last = known.get(keyOf(item));
    const run = item.last_run;
    if (run && last !== undefined && (last?.run_id !== run.run_id || last.status !== run.status)) {
      return { name: item.name, status: run.status };
    }
  }
  return null;
}
