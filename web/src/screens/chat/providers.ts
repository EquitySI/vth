import type { HarnessInfo } from "../../api/chat-types";
import type { ProviderInfo, ProviderState } from "../../design/contract/providers";

// The harnesses as providers (UX-08j over the rows of `chat harnesses list`, UX-08i): each row carries its
// `provider_id`, its `state` on this computer (ready, needs-login, not-installed), the sign-in `hint`, the models and
// efforts it knows without starting the harness, and its colour token. A row from an older PC lacks them: its state is
// then read from `status`. A plugin brings its own harness, so every row is shown, by the name it says of itself, and
// one whose plugin is not here says which plugin has it. The badge of each is the design's own mark (HarnessBadge).

/** The fields a harness row gained in UX-08i; each may be missing on an older PC. */
export interface HarnessMeta {
  provider_id?: string | null;
  state?: string | null;
  hint?: string | null;
  models?: { id: string; name: string; is_default: boolean }[] | null;
  efforts?: string[] | null;
  default_effort?: string | null;
  color?: string | null;
  /** The plugin that has it, `<owner>/<name>`, when one is known; a vth from before the harness plugins leaves it out. */
  plugin?: string | null;
}

export type HarnessRow = HarnessInfo & HarnessMeta;

const STATES: readonly ProviderState[] = ["ready", "needs-login", "not-installed"];

/** The provider state of a row: its own `state`, else what `status` says. */
export function stateOf(row: HarnessRow): ProviderState {
  const given = STATES.find((state) => state === row.state);
  if (given) {
    return given;
  }
  return row.status === "not_detected" || row.status === "planned" || row.status === "no_plugin" ? "not-installed" : "ready";
}

/** Nothing on this PC serves the harness: its plugin is not installed, or does not run. */
export const isMissing = (row: Pick<HarnessInfo, "status">): boolean => row.status === "no_plugin";

/** A harness whose plugin is not here: the plugin that has it, and what the PC says to do about it. */
export interface MissingHarness {
  name: string;
  plugin: string | null;
  hint: string | null;
}

export const missingOf = (row: HarnessRow): MissingHarness | null => (isMissing(row) ? { name: row.name, plugin: row.plugin ?? null, hint: row.hint ?? null } : null);

/** The missing plugin of the harness `name`, or null when something serves it, or no row says so. */
export function missingAmong(rows: readonly HarnessRow[], name: string | null): MissingHarness | null {
  const row = name === null ? undefined : rows.find((entry) => entry.name === name);
  return row ? missingOf(row) : null;
}

/** What a harness is called on the page: the name its row says, and with no row its own, never another's. */
export const harnessNameIn =
  (rows: readonly { name: string; display_name: string }[]) =>
  (name: string): string =>
    rows.find((row) => row.name === name)?.display_name || name;

/** Whether a chat can be sent with the harness now: found, signed in and turned on. */
export function canAnswer(row: HarnessRow): boolean {
  return stateOf(row) === "ready" && row.status === "ready" && row.enabled !== false;
}

/** What the harness submenu and the agent's Settings say of a provider: Ready, Needs login, or Not available. */
export type Availability = "ready" | "needs-login" | "not-available";

export function availabilityOf(row: HarnessRow): Availability {
  if (canAnswer(row)) {
    return "ready";
  }
  return stateOf(row) === "needs-login" ? "needs-login" : "not-available";
}

export const AVAILABILITY_WORD: Record<Availability, string> = { ready: "Ready", "needs-login": "Needs login", "not-available": "Not available" };

/** Why a provider is not available, in a few words: not found on this PC, or turned off in Settings. */
export function unavailableReason(row: HarnessRow): string | null {
  if (canAnswer(row) || stateOf(row) === "needs-login") {
    return null;
  }
  if (isMissing(row)) {
    return "Its plugin is not installed";
  }
  if (stateOf(row) === "not-installed" || !row.detected) {
    return "Not installed on this PC";
  }
  return row.enabled === false || row.status === "disabled" ? "Turned off in Settings" : "Not ready";
}

/** What a row says after its name: Ready, Needs login, or Not available with why ("Not available: turned off in Settings"). */
export function availabilityText(row: HarnessRow): string {
  const word = AVAILABILITY_WORD[availabilityOf(row)];
  const reason = unavailableReason(row);
  return reason ? `${word}: ${reason.charAt(0).toLowerCase()}${reason.slice(1)}` : word;
}

/** The row as the design's ProviderInfo. */
export function providerInfoOf(row: HarnessRow): ProviderInfo {
  return {
    id: row.name,
    name: row.display_name || row.name,
    state: stateOf(row),
    hint: row.hint ?? null,
    models: (row.models ?? []).map((model) => ({ id: model.id, name: model.name, isDefault: model.is_default })),
    efforts: row.efforts ?? [],
  };
}

const RANK: Record<Availability, number> = { ready: 0, "needs-login": 1, "not-available": 2 };

/** The order of every list of harnesses: the ready ones, the ones that need a sign-in, the rest; by name inside each. */
export const byReadiness = (a: HarnessRow, b: HarnessRow): number =>
  RANK[availabilityOf(a)] - RANK[availabilityOf(b)] || (a.display_name || a.name).localeCompare(b.display_name || b.name, "en") || a.name.localeCompare(b.name, "en");

/** Every row, each harness once, in the order of the lists. */
export function providerRows(rows: readonly HarnessRow[]): HarnessRow[] {
  const seen = new Set<string>();
  return rows.filter((row) => !seen.has(row.name) && seen.add(row.name) !== undefined).sort(byReadiness);
}
