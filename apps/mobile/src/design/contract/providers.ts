// The nine harnesses an agent can answer with, and the initials their badges show.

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
