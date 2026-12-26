import type { AgentRow } from "../../../design/contract/agents";
import type { HarnessModel, HarnessRow } from "../../../design/contract/providers";
import type { NewChatData } from "../newChat";

// What a new chat is drawn with: the agents and the harnesses of a computer, as the design's own data has them.

export const agent = (id: string, name: string, over: Partial<AgentRow> = {}): AgentRow => ({
  id,
  name,
  description: `Works on ${name}`,
  kind: "bot",
  enabled: true,
  department: null,
  is_head: false,
  harness: { name: "claude", model: "sonnet" },
  reasoning: null,
  status: "idle",
  avatar: null,
  ...over,
});

export const CHIEF = agent("father", "Chief of staff", { kind: "father", is_head: true, description: "Runs the desk" });
export const RESEARCHER = agent("researcher", "Researcher", { description: "Finds and tests ideas", avatar: { style: 3, tint: 2, seed: "Researcher" }, harness: { name: "claude", model: "opus" }, reasoning: "high" });
export const RISK = agent("risk", "Risk watcher", { enabled: false, status: "off" });
export const AGENTS: AgentRow[] = [CHIEF, RESEARCHER, RISK];

const model = (id: string, name: string, note: string, levels: string[], defaultLevel: string | null, isDefault = false): HarnessModel => ({ id, name, note, isDefault, levels, defaultLevel });
const LEVELS = ["low", "medium", "high", "xhigh", "max"];

export const CLAUDE: HarnessRow = {
  id: "claude",
  name: "Claude Code",
  state: "ready",
  models: [
    model("sonnet", "Sonnet 5.5", "Fast and balanced; the everyday choice", LEVELS, "medium", true),
    model("opus", "Opus 5.5", "The deepest reasoning; slower", LEVELS, "medium"),
    model("haiku", "Haiku 5.5", "The quickest; for short questions", LEVELS.slice(0, 3), "medium"),
  ],
};
export const CODEX: HarnessRow = {
  id: "codex",
  name: "Codex",
  state: "ready",
  models: [model("gpt-codex", "GPT Codex", "Code and tools; the default", LEVELS.slice(0, 4), "medium", true), model("gpt-codex-mini", "GPT Codex mini", "Light and quick", LEVELS.slice(0, 3), "medium")],
};
/** Its models have no reasoning level. */
export const ANTIGRAVITY: HarnessRow = {
  id: "antigravity",
  name: "Antigravity",
  state: "sign-in",
  models: [model("agy-pro", "Gemini Pro", "Long context; the default", [], null, true), model("agy-flash", "Gemini Flash", "Quick answers", [], null)],
};
export const HARNESSES: HarnessRow[] = [CLAUDE, CODEX, ANTIGRAVITY, { id: "pi", name: "Pi", state: "missing", models: [] }];

export const NEW_CHAT: NewChatData = { agents: AGENTS, harnesses: HARNESSES };
export const NO_DEFAULTS = { agent: null, harness: null, model: null };
