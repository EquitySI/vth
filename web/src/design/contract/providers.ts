// The harnesses the app runs (UX-07 E1): the provider an agent answers with. A provider has a state on this computer, its
// models and the efforts it offers. A plugin can bring any harness, so the set is what the PC lists; nine of them have a
// badge of their own (initials and a hue), and every other one has the neutral badge with its first two letters.

/** The harnesses with a badge of their own. */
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
  /** The name `chat harnesses list` has, as an agent stores it. */
  id: string;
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

const LETTER = /[\p{L}\p{N}]/u;
const NARROW = /[\p{Script=Latin}\p{Script=Greek}\p{Script=Cyrillic}\p{N}]/u;

/** The letters of the neutral badge: the first two of the name, or one when it has one, or when its letters are as wide as
 * two (a name in Chinese, say). A name with no letter at all has a question mark. */
export function initialsOf(name: string): string {
  const letters = [...name.normalize("NFC").toUpperCase()].filter((letter) => LETTER.test(letter));
  const [first = "?", second = ""] = letters;
  return NARROW.test(first) && NARROW.test(second) ? first + second : first;
}

/** Whose badge a harness has, or null for the neutral one. An older vth stored the Antigravity harness as `antigravity`. */
export function providerOf(name: string | null | undefined): ProviderId | null {
  if (name === "antigravity") {
    return "agy";
  }
  return PROVIDER_IDS.find((id) => id === name) ?? null;
}

/** Whether two names are the same harness: the same name, or the two spellings of one. */
export const sameHarness = (a: string | null, b: string | null): boolean => a === b || (providerOf(a) !== null && providerOf(a) === providerOf(b));

/** The words of a state. */
export const PROVIDER_STATE_WORD: Record<ProviderState, string> = { ready: "Ready", "not-installed": "Not installed", "needs-login": "Needs login" };
