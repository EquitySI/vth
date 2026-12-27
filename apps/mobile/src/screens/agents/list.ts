import type { AgentsView } from "../../design/contract/agents";
import type { ChatEntry } from "../../design/contract/chatList";
import { agentLines, lineOfAgent, type AgentLine } from "../feed/agents";

// The Agents list that is not data: the search, the filter, the order and how far the list is open.

/** The agents are read again this often while the list is open. */
export const AGENTS_MS = 15_000;
export const AGENTS_PAGE = 50;

export type AgentShow = "all" | "waiting" | "working" | "idle" | "off";
export const AGENT_SHOWS: readonly AgentShow[] = ["all", "waiting", "working", "idle", "off"];
export const SHOW_WORD: Record<AgentShow, string> = { all: "All agents", waiting: "Waits for you", working: "Working", idle: "Idle", off: "Off or paused" };

export type AgentOrder = "recent" | "name";
export const AGENT_ORDERS: readonly AgentOrder[] = ["recent", "name"];
export const ORDER_WORD: Record<AgentOrder, string> = { recent: "Working first, then newest", name: "Name" };

export interface AgentsUi {
  query: string;
  show: AgentShow;
  order: AgentOrder;
  limit: number;
  /** The filter sheet is open. */
  sheet: boolean;
}

export const initialAgentsUi: AgentsUi = { query: "", show: "all", order: "recent", limit: AGENTS_PAGE, sheet: false };

export type AgentsAction =
  | { type: "query"; value: string }
  | { type: "show"; value: string }
  | { type: "order"; value: string }
  | { type: "sheet"; open: boolean }
  | { type: "more" }
  | { type: "clear" };

export function agentsReducer(ui: AgentsUi, action: AgentsAction): AgentsUi {
  switch (action.type) {
    case "query":
      return { ...ui, query: action.value, limit: AGENTS_PAGE };
    case "show":
      return { ...ui, show: AGENT_SHOWS.find((show) => show === action.value) ?? "all", limit: AGENTS_PAGE };
    case "order":
      return { ...ui, order: AGENT_ORDERS.find((order) => order === action.value) ?? "recent" };
    case "sheet":
      return { ...ui, sheet: action.open };
    case "more":
      return { ...ui, limit: ui.limit + AGENTS_PAGE };
    case "clear":
      return { ...ui, query: "", show: "all", limit: AGENTS_PAGE };
  }
}

const showsOf = ({ stopped, working, waiting }: AgentLine): readonly AgentShow[] =>
  stopped ? ["off"] : waiting + working === 0 ? ["idle"] : [...(waiting > 0 ? (["waiting"] as const) : []), ...(working > 0 ? (["working"] as const) : [])];

export interface AgentsPage {
  rows: AgentLine[];
  matched: number;
  total: number;
}

/** One list: what works or waits first, then the newest, the ones that are off last; or by name. */
export function agentsPage(view: AgentsView, chats: readonly ChatEntry[], ui: AgentsUi): AgentsPage {
  const needle = ui.query.trim().toLowerCase();
  const lines = ui.order === "name" ? view.items.map((agent) => lineOfAgent(agent, chats)).sort((a, b) => a.agent.name.localeCompare(b.agent.name)) : agentLines(view, chats);
  const kept = lines.filter(
    (line) => (ui.show === "all" || showsOf(line).includes(ui.show)) && (needle === "" || [line.agent.name, line.agent.description, line.line].some((text) => text.toLowerCase().includes(needle))),
  );
  return { rows: kept.slice(0, ui.limit), matched: kept.length, total: view.items.length };
}

/** Nobody but the chief of staff: the list starts with building a team. */
export const isFirstRun = (view: AgentsView): boolean => view.items.every((agent) => agent.kind === "father");
