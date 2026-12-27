import type { BotTemplateInfo } from "../../api/types";
import type { AgentRow } from "../../design/contract/agents";
import { ApiError } from "../../design/contract/common";
import type { EngineChoice } from "../chat/modelSheet";
import { failureOf, type Outcome, type Tap } from "../shared/tap";
import type { AgentsClient, NewAgent } from "./client";
import { descriptionProblem, nameProblem } from "./page";
import { UNREACHED } from "./team";

// New agent (Spec 16 section 18.21): from a role or from nothing, then its name, what it does and what it answers with.

export interface NewAgentUi {
  /** Where the sheet is: the roles, the form, or the choice of the model over the form. */
  step: "role" | "form" | "model";
  role: BotTemplateInfo | null;
  name: string;
  description: string;
  /** null: what the computer starts a chat with. */
  engine: EngineChoice | null;
  /** Create was pressed, so what is missing is said. */
  tried: boolean;
  creating: boolean;
  /** Why it was not made, or that nobody knows. */
  failure: { open: boolean; text: string } | null;
}

export const initialNewAgent: NewAgentUi = { step: "role", role: null, name: "", description: "", engine: null, tried: false, creating: false, failure: null };

export const blankAgent: NewAgentUi = { ...initialNewAgent, step: "form" };

/** The form a role fills in; everything can be changed. */
export const fromRole = (role: BotTemplateInfo): NewAgentUi => ({
  ...blankAgent,
  role,
  name: role.name,
  description: role.description,
  engine: { harness: role.harness, model: role.model, level: null },
});

export const problemsOf = (ui: Pick<NewAgentUi, "name" | "description">, taken: readonly string[]) => ({ name: nameProblem(ui.name, taken), description: descriptionProblem(ui.description) });

export const newAgentOf = ({ role, name, description, engine }: NewAgentUi): NewAgent => ({
  name: name.trim(),
  description: description.trim(),
  template: role?.id ?? null,
  harness: engine?.harness ?? null,
  model: engine?.model ?? null,
  level: engine?.level ?? null,
});

const refused = (message: string): ApiError => new ApiError({ code: "NOT_ASKED", message, problems: [], retryable: false, command: null });

/** Makes the agent once. The names are read right before, and after a lost answer the agent is looked for: a second press
 * never makes a second one. Resolves with its id. */
export function createAgent(tap: Tap, client: Pick<AgentsClient, "roster" | "create">, agent: NewAgent): Promise<Outcome<Pick<AgentRow, "id">> | null> {
  return tap("create", async (id) => {
    const before = await client.roster().catch(() => {
      throw refused(UNREACHED);
    });
    const taken = nameProblem(agent.name, before.map((bot) => bot.name));
    if (taken !== null) {
      throw refused(taken);
    }
    try {
      return await client.create(agent, id);
    } catch (error) {
      if (failureOf(error).is === "refused") {
        throw error;
      }
      const roster = await client.roster().catch(() => []);
      const made = roster.find((bot) => bot.name === agent.name && !before.some((other) => other.id === bot.id));
      if (made) {
        return made;
      }
      throw error;
    }
  });
}
