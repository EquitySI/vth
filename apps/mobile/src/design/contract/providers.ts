// The nine harnesses an agent can answer with, the initials their badges show, and what a chat can choose from on a computer.

export type ProviderId = "agy" | "claude" | "codex" | "devin" | "grok" | "omp" | "opencode" | "pi" | "qwen";

export const PROVIDER_IDS: readonly ProviderId[] = ["agy", "claude", "codex", "devin", "grok", "omp", "opencode", "pi", "qwen"];

export const PROVIDER_INITIALS: Record<ProviderId, string> = { agy: "AG", claude: "CL", codex: "CX", devin: "DV", grok: "GK", omp: "OM", opencode: "OC", pi: "PI", qwen: "QW" };

/** The harness of a name; the chat calls Antigravity `antigravity`, the table of drivers `agy`. */
export function providerOf(name: string | null | undefined): ProviderId | null {
  if (name === "antigravity") {
    return "agy";
  }
  return PROVIDER_IDS.find((id) => id === name) ?? null;
}

/** Whether a harness can answer on its computer, or why it cannot. */
export type HarnessState = "ready" | "sign-in" | "off" | "missing";

export const HARNESS_STATE_WORD: Record<HarnessState, string> = { ready: "Ready", "sign-in": "Sign in on the PC", off: "Turned off on the PC", missing: "Not detected on the PC" };

export interface HarnessModel {
  id: string;
  name: string;
  /** One line that says what it is for. */
  note: string | null;
  isDefault: boolean;
  /** The reasoning levels it has, as the harness calls them; empty where it has none. */
  levels: readonly string[];
  /** null: the computer does not say which one it takes by itself. */
  defaultLevel: string | null;
}

export interface HarnessRow {
  /** As the chat and the agent store it: `claude`, `antigravity`. */
  id: string;
  name: string;
  state: HarnessState;
  /** Empty until the computer has listed them. */
  models: readonly HarnessModel[];
}
