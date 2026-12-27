import type { ScheduleInfo } from "../../api/types";
import type { AgentRow } from "../../design/contract/agents";
import type { AgentViewId } from "../../design/contract/appPrefs";
import type { BotSession } from "../../design/contract/bots";
import { own } from "../../design/i18n";
import type { DotTone } from "../../design/primitives";

// An agent's page that is not drawing: where in it the person is, what it holds, and what a form takes.

export const AGENT_PLACES = ["chats", "settings", "schedules", "skills", "memory", "soul"] as const;
export type AgentPlace = (typeof AGENT_PLACES)[number];

/** The place an address names (`?tab=`), else what the device opens first (Settings, "Opening an agent shows"). */
export function placeOf(tab: string | null | undefined, view: AgentViewId): AgentPlace {
  return tab === "home" || tab === "sessions" ? "chats" : (AGENT_PLACES.find((place) => place === tab) ?? view);
}

/** One thing that waits for the person, and the chat it is in. */
export interface AgentNeed {
  id: string;
  kind: "approval" | "failed";
  title: string;
  at: string;
  session: string | null;
}

export interface AgentChat extends BotSession {
  working: boolean;
}

export interface AgentPageData {
  agent: AgentRow;
  /** The name of its department. */
  department: string | null;
  /** The name of the agent it works for; null for the chief of staff, and where it is not known. */
  lead: string | null;
  /** Newest first; its Home is among them. */
  chats: AgentChat[];
  needs: AgentNeed[];
  schedules: ScheduleInfo[];
  /** How many skills it has. */
  skills: number;
}

/** The chief of staff and the head of a department: the computer alone sets their soul and their schedules. */
export const isLocked = (agent: Pick<AgentRow, "kind" | "is_head">): boolean => agent.kind === "father" || agent.is_head;

export const isChief = (agent: Pick<AgentRow, "kind">): boolean => agent.kind === "father";

/** The agent after a change: the answer of the computer to it does not say whether a turn runs. */
export function changedAgent(agent: AgentRow, next: AgentRow): AgentRow {
  const { name, description, harness, reasoning, enabled } = next;
  return { ...agent, name, description, harness, reasoning, enabled, status: enabled && agent.status !== "off" ? agent.status : next.status };
}

/** A turn of it runs now. */
export const isWorking = (page: Pick<AgentPageData, "agent" | "chats">): boolean => page.agent.status === "replying" || page.chats.some((chat) => chat.working);

export const homeOf = (page: Pick<AgentPageData, "chats">): string | null => page.chats.find((chat) => chat.home)?.id ?? null;

export const STATUS_WORD: Record<AgentRow["status"], string> = { idle: "Idle", replying: "Replying", off: "Off", paused: "Paused" };
export const STATUS_TONE: Record<AgentRow["status"], DotTone> = { idle: "success", replying: "info", off: "muted", paused: "warning" };

/** "Research · Works for Chief of staff". */
export function subtitleOf({ agent, department, lead }: Pick<AgentPageData, "agent" | "department" | "lead">): string {
  return [department && own(department), isChief(agent) ? "Leads the team" : lead ? `Works for ${own(lead)}` : null].filter((part) => part !== null).join(" · ");
}

/** What the question before Delete says goes with it. */
export function deleteText(name: string, computer: string, schedules: number): string {
  const goes = `It goes to the trash of ${computer}`;
  return schedules === 0 ? `${goes}.` : schedules === 1 ? `${goes} with its 1 schedule, which stops.` : `${goes} with its ${schedules} schedules, which stop.`;
}

// ---- what a form takes ----

/** The most the computer takes. */
export const NAME_LIMIT = 64;
const DESCRIPTION_LIMIT = 500;

export const HYPHEN = "Start with a letter or a digit, not with a hyphen.";

/** Why a name cannot be sent; `taken` are the names of the other agents. */
export function nameProblem(name: string, taken: readonly string[]): string | null {
  const text = name.trim();
  if (text === "") {
    return "Give the agent a name.";
  }
  if (text.startsWith("-")) {
    return HYPHEN;
  }
  if (taken.some((other) => other.trim().toLowerCase() === text.toLowerCase())) {
    return "An agent with this name already exists. Pick another name.";
  }
  return text.length > NAME_LIMIT ? `Use at most ${NAME_LIMIT} characters.` : null;
}

export function descriptionProblem(description: string): string | null {
  const text = description.trim();
  return text.startsWith("-") ? HYPHEN : text.length > DESCRIPTION_LIMIT ? `Use at most ${DESCRIPTION_LIMIT} characters.` : null;
}

/** "in 25 min", "in 3 h", "in 2 days": how long until a time. */
export function untilText(iso: string, now: Date): string {
  const minutes = Math.round((Date.parse(iso) - now.getTime()) / 60_000);
  if (minutes < 1) {
    return "in a moment";
  }
  const hours = Math.round(minutes / 60);
  return minutes < 60 ? `in ${minutes} min` : hours < 48 ? `in ${hours} h` : `in ${Math.round(hours / 24)} days`;
}
