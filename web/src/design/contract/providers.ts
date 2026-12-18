// The nine harnesses the app runs (UX-07 E1): the provider an agent answers with. A provider has a state on this
// computer, its models and the efforts it offers. The chat's own catalog (chatStream.ts) holds the four that the chat
// can switch to; this is the whole set, as the agent's Settings and the Harnesses table of Settings show it.

export type ProviderId = "agy" | "claude" | "codex" | "devin" | "grok" | "omp" | "opencode" | "pi" | "qwen";

export const PROVIDER_IDS: readonly ProviderId[] = ["agy", "claude", "codex", "devin", "grok", "omp", "opencode", "pi", "qwen"];

/** Ready, installed but not signed in, or not found on this computer. */
export type ProviderState = "ready" | "not-installed" | "needs-login";

export interface ProviderModel {
  id: string;
  name: string;
  isDefault: boolean;
}

export interface ProviderInfo {
  id: ProviderId;
  /** The name as the harness calls itself: a brand, the same in every language. */
  name: string;
  state: ProviderState;
  /** What a person does about it: the sign-in command, or where it is installed from; null when ready. */
  hint: string | null;
  models: ProviderModel[];
  /** The efforts (reasoning levels) its models take; empty when it has none. */
  efforts: string[];
}

/** The initials a badge shows. */
export const PROVIDER_INITIALS: Record<ProviderId, string> = { agy: "AG", claude: "CL", codex: "CX", devin: "DV", grok: "GK", omp: "OM", opencode: "OC", pi: "PI", qwen: "QW" };

/** The chat names the Antigravity harness `antigravity`; a table of drivers calls it `agy`. */
export function providerOf(name: string | null | undefined): ProviderId | null {
  if (name === "antigravity") {
    return "agy";
  }
  return PROVIDER_IDS.find((id) => id === name) ?? null;
}

/** The name an agent stores for a provider: the chat's own for the four it knows, else the provider's. */
export function harnessNameOf(id: ProviderId): string {
  return id === "agy" ? "antigravity" : id;
}

/** The words of a state. */
export const PROVIDER_STATE_WORD: Record<ProviderState, string> = { ready: "Ready", "not-installed": "Not installed", "needs-login": "Needs login" };
