import { argv } from "../../api/argv";
import { SESSIONS, change, read } from "../../api/bots";
import type { Transport } from "../../api/transport";
import type { ActivityListResult, AgentEventInfo, AlertsList, BotsList, ChatSession } from "../../api/types";
import type { ActivityAlert, ActivityItem, ActivityList, AgentEvent } from "../../design/contract/activity";
import { ApiError } from "../../design/contract/common";
import { unpaired } from "../shared/refresh";

// What Activity reads and marks on one computer. An older vth has no `activity list`: its alerts are read alone.

/** The most one answer has. */
export const ACTIVITY_LIMIT = 200;

export interface ActivityClient {
  list(signal?: AbortSignal): Promise<ActivityList>;
  /** Marks one item read. */
  read(id: string, tap: string): Promise<void>;
  /** Marks these read, the newest shown of each series, and every older one: what came after them stays unread. */
  readThrough(ids: readonly string[], tap: string): Promise<void>;
}

const notKnown = (error: unknown): boolean => error instanceof ApiError && error.view.code === "FORBIDDEN_COMMAND";

const word = (value: unknown): string | null => (typeof value === "string" && value !== "" ? value : null);

function eventOf({ id, kind, agent_id, session, title, details, at, read: seen, count }: AgentEventInfo, waiting: ReadonlySet<string>, names: ReadonlyMap<string, string>): AgentEvent {
  const skill = word(details["skill"]);
  return {
    type: "agent",
    id,
    kind,
    agent_id,
    agent: (agent_id === null ? null : names.get(agent_id)) ?? null,
    session,
    schedule: word(details["schedule"]),
    skill: skill === null ? null : { name: skill, action: details["action"] === "delete" ? "delete" : "add" },
    title,
    at,
    read: seen,
    count,
    asks: kind === "confirm" && session !== null && waiting.has(session),
  };
}

export function createActivityClient(transport: Transport | null): ActivityClient {
  if (transport === null) {
    return { list: unpaired, read: unpaired, readThrough: unpaired };
  }

  /** The chats that wait for an answer: a question stays in the list's first group until it has one. */
  async function waitingChats(signal: AbortSignal | undefined): Promise<ReadonlySet<string>> {
    const { items = [] } = await read<{ items?: ChatSession[] }>(transport!, argv.chatSessionsList(SESSIONS), signal);
    return new Set(items.filter((chat) => chat.work?.state === "waiting").map((chat) => chat.id));
  }

  async function namesOfAgents(signal: AbortSignal | undefined): Promise<ReadonlyMap<string, string>> {
    const { items = [] } = await read<Partial<BotsList>>(transport!, argv.botsList(), signal);
    return new Map(items.map(({ id, name }) => [id, name]));
  }

  async function alertsOnly(signal: AbortSignal | undefined): Promise<ActivityList> {
    const list = await read<AlertsList>(transport!, argv.alertsList({ unread: false, limit: ACTIVITY_LIMIT }), signal);
    const items = list.items.map(({ id, kind, severity, subject, message, link, details, time, read: seen, count }): ActivityAlert => ({ type: "alert", id, kind, severity, title: subject, message, link, details, at: time, read: seen, count }));
    return { unread: list.unread, total: list.total, items, alertsOnly: true };
  }

  async function mark(ids: readonly string[], through: boolean, tap: string): Promise<void> {
    try {
      await change(transport!, argv.activityRead(ids, through), tap);
    } catch (error) {
      const [id] = ids;
      if (!notKnown(error) || id === undefined || ids.length > 1) {
        throw error;
      }
      // Refused before it ran, so this is the first call that does something.
      await change(transport!, argv.alertsRead(id, through), tap);
    }
  }

  return {
    async list(signal) {
      let answer: ActivityListResult;
      try {
        answer = await read<ActivityListResult>(transport, argv.activityList({ limit: ACTIVITY_LIMIT }), signal);
      } catch (error) {
        if (notKnown(error)) {
          return alertsOnly(signal);
        }
        throw error;
      }
      const asked = answer.items.some((item) => item.type === "agent" && item.kind === "confirm");
      const named = answer.items.some((item) => item.type === "agent" && item.agent_id !== null);
      // Neither is worth the list: without them a row has no name, and a question that was read has no mark.
      const [waiting, names] = await Promise.all([
        asked ? waitingChats(signal).catch(() => new Set<string>()) : new Set<string>(),
        named ? namesOfAgents(signal).catch(() => new Map<string, string>()) : new Map<string, string>(),
      ]);
      const items = answer.items.map((item): ActivityItem => (item.type === "alert" ? item : eventOf(item, waiting, names)));
      return { unread: answer.unread, total: answer.total, items, alertsOnly: false };
    },
    read: (id, tap) => mark([id], false, tap),
    readThrough: (ids, tap) => mark(ids, true, tap),
  };
}
