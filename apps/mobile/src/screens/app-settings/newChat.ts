import type { AgentRow } from "../../design/contract/agents";
import type { NewChatDefaults } from "../../design/contract/appPrefs";
import type { HarnessModel, HarnessRow } from "../../design/contract/providers";
import { agentToStart } from "../chat/newChat";
import { harnessIn, modelIn } from "../chat/modelSheet";

// What a new chat of this device starts with, from what was chosen here and what the computer has now: a choice that cannot
// be used gives way, and the page says so. The new-chat screen decides the same way (`agentToStart`, `engineToStart`).

export interface NewChatChoices {
  agents: readonly AgentRow[];
  harnesses: readonly HarnessRow[];
}

/** The models of the harnesses that were asked for them. null: they did not come. */
export type ListedModels = Readonly<Record<string, readonly HarnessModel[] | null>>;

export interface NewChatStart {
  agent: AgentRow | null;
  /** The chosen model; null: the agent's own. */
  engine: { harness: HarnessRow; model: HarnessModel | null } | null;
  /** The chosen agent is off, or not on this computer. */
  agentProblem: "off" | "gone" | null;
  /** The chosen harness is not ready, or has no such model. */
  modelProblem: "not-ready" | "gone" | null;
}

export function newChatStart({ agents, harnesses }: NewChatChoices, chosen: NewChatDefaults): NewChatStart {
  const asked = agents.find((agent) => agent.id === chosen.agent);
  const harness = chosen.harness === null ? null : harnessIn(harnesses, chosen.harness);
  const ready = harness?.state === "ready";
  // A harness whose models are not listed yet is taken at its word.
  const has = chosen.model === null || harness?.models.length === 0 || harness?.models.some((model) => model.id === chosen.model);
  return {
    agent: agentToStart(agents, null, chosen.agent),
    engine: harness && ready && has ? { harness, model: chosen.model === null ? null : modelIn(harness, chosen.model) } : null,
    agentProblem: chosen.agent === null || asked?.enabled ? null : asked ? "off" : "gone",
    modelProblem: chosen.harness === null || (ready && has) ? null : harness && !ready ? "not-ready" : "gone",
  };
}

/** The harnesses with the models that came for them. */
export const withModels = (harnesses: readonly HarnessRow[], listed: ListedModels): HarnessRow[] =>
  harnesses.map((harness) => ({ ...harness, models: listed[harness.id] ?? harness.models }));
