import type { AgentRow, AgentsView } from "../../../design/contract/agents";
import { byUrgency, type ChatEntry, type ChatList, type ChatWork } from "../../../design/contract/chatList";
import { LAPTOP, OFFICE, WORKSTATION, ago } from "../../shared/__tests__/states";

// The chats and the agents the states of Chats and the Feed are drawn with.

const on = ({ id, name }: { id: string; name: string }) => ({ id, name });
export const HERE = on(WORKSTATION);
export const THERE = on(LAPTOP);
export const SILENT = on(OFFICE);

export const agent = (id: string, name: string, over: Partial<AgentRow> = {}): AgentRow => ({
  id,
  name,
  description: `What ${name} does`,
  kind: "bot",
  enabled: true,
  department: null,
  is_head: false,
  harness: { name: "claude", model: "sonnet" },
  reasoning: null,
  status: "idle",
  avatar: { style: 2, seed: name, tint: 1 },
  ...over,
});

export const CHIEF = agent("chief", "Chief of staff", { kind: "father" });
const RESEARCHER = agent("researcher", "Researcher");
export const READY_AGENTS: AgentsView = {
  items: [CHIEF, RESEARCHER, agent("analyst", "Risk analyst", { status: "off", enabled: false }), agent("tester", "Backtester", { status: "replying" }), agent("writer", "Writer", { avatar: null })],
};

export const chat = (id: string, title: string, minutes: number, over: Partial<ChatEntry> = {}): ChatEntry => ({
  id,
  title,
  agent: { id: "researcher", name: "Researcher", avatar: RESEARCHER.avatar },
  computer: HERE,
  state: "done",
  line: null,
  updated_at: ago(minutes),
  ...over,
});

export const listOf = (items: readonly ChatEntry[], over: Partial<ChatList> = {}): ChatList => ({ items: [...items].sort(byUrgency), silent: [], states: true, ...over });

const waiting = { state: "waiting", line: "Asks for your approval" } as const;
const chief = { id: CHIEF.id, name: CHIEF.name, avatar: CHIEF.avatar };

export const ONE_COMPUTER = listOf([
  chat("s_archive", "Morning check", 40, waiting),
  chat("s_february", "February gaps", 95, waiting),
  chat("s_home", "Home", 1, { state: "working", line: "Reading", agent: chief }),
  chat("s_walk", "Walk-forward of mom_20", 6, { state: "working", line: "Running a command", agent: { id: "tester", name: "Backtester", avatar: null } }),
  chat("s_brief", "Morning brief", 180),
  chat("s_failed", "Dataset check", 60 * 30, { state: "failed" }),
  chat("s_plain", "What is slippage", 60 * 50, { agent: null }),
]);

/** The same, with the chats of a second computer and a third that does not answer. */
export const READY_CHATS = listOf([...ONE_COMPUTER.items, chat("s_laptop", "Sample of five", 60 * 26, { computer: THERE })], { silent: [SILENT] });

export const QUIET_CHATS = listOf(READY_CHATS.items.map((entry) => ({ ...entry, state: "done" as const, line: null })));
export const EMPTY_CHATS = listOf([]);

const STATES: readonly (ChatWork | null)[] = ["waiting", "working", "done", "done", "failed", "done", "working", "done", "done", null];
export const LARGE_CHATS = listOf(
  Array.from({ length: 100 }, (_, at) =>
    chat(`s_${String(at).padStart(3, "0")}`, `mom_20 ${String(at).padStart(3, "0")}`, at * 37, { state: STATES[at % STATES.length] ?? null, computer: at % 4 === 1 ? THERE : HERE }),
  ),
);

/** What a computer with an older vth sends: no word of what a chat does. */
export const OLDER_CHATS = listOf(ONE_COMPUTER.items.map((entry) => ({ ...entry, state: null, line: null })), { states: false });
