import type { AgentRow, AgentsView } from "../../design/contract/agents";
import type { ChatEntry } from "../../design/contract/chatList";
import { titleText } from "../chat/format";

// What an agent is doing, read from its chats, so its row and the Chats list agree.

export interface AgentLine {
  agent: AgentRow;
  /** How many of its chats have a turn running. */
  working: number;
  waiting: number;
  /** Off, or paused with nothing to do. */
  stopped: boolean;
  /** What it does, or its last chat's title, as drawn: "2 working", "Weekly summary". */
  line: string;
  /** When its newest chat moved; null when it never had one. */
  at: string | null;
}

export function lineOfAgent(agent: AgentRow, chats: readonly ChatEntry[]): AgentLine {
  const own = chats.filter((chat) => chat.agent?.id === agent.id);
  // A turn can run before the list of chats has heard of it.
  const working = Math.max(own.filter((chat) => chat.state === "working").length, agent.status === "replying" ? 1 : 0);
  const waiting = own.filter((chat) => chat.state === "waiting").length;
  const newest = own.reduce<ChatEntry | null>((top, chat) => (top === null || Date.parse(chat.updated_at) > Date.parse(top.updated_at) ? chat : top), null);
  // A paused agent runs no schedule but still answers a chat.
  const stopped = agent.status === "off" || (agent.status === "paused" && working + waiting === 0);
  const line = stopped ? (agent.status === "off" ? "Off" : "Paused") : working > 0 ? `${working} working` : newest ? titleText(newest.title) : "No chat yet";
  return { agent, working, waiting, stopped, line, at: newest?.updated_at ?? null };
}

const rank = ({ stopped, working, waiting }: AgentLine): number => (stopped ? 2 : working + waiting > 0 ? 0 : 1);

const movedAt = (line: AgentLine): number => (line.at === null ? 0 : Date.parse(line.at));

/** What works or waits first, then the newest; the ones that are off last. */
export function agentLines(view: AgentsView, chats: readonly ChatEntry[]): AgentLine[] {
  return view.items
    .map((agent) => lineOfAgent(agent, chats))
    .sort((a, b) => rank(a) - rank(b) || movedAt(b) - movedAt(a) || a.agent.name.localeCompare(b.agent.name));
}
