import type { HarnessInfo } from "../../api/chat-types";
import { PROVIDER_IDS, providerOf, type ProviderId, type ProviderInfo, type ProviderState } from "../../design/contract/providers";

// The nine harnesses as providers (UX-08j over the rows of `chat harnesses list`, UX-08i): each row carries its
// `provider_id`, its `state` on this computer (ready, needs-login, not-installed), the sign-in `hint`, the models and
// efforts it knows without starting the harness, and its colour token. A row from an older PC lacks them: its state is
// then read from `status`. The badge of each is the design's own coloured mark (HarnessBadge).

/** The fields a harness row gained in UX-08i; each may be missing on an older PC. */
export interface HarnessMeta {
  provider_id?: string | null;
  state?: string | null;
  hint?: string | null;
  models?: { id: string; name: string; is_default: boolean }[] | null;
  efforts?: string[] | null;
  default_effort?: string | null;
  color?: string | null;
}

export type HarnessRow = HarnessInfo & HarnessMeta;

const STATES: readonly ProviderState[] = ["ready", "needs-login", "not-installed"];

/** The provider state of a row: its own `state`, else what `status` says. */
export function stateOf(row: HarnessRow): ProviderState {
  const given = STATES.find((state) => state === row.state);
  if (given) {
    return given;
  }
  return row.status === "not_detected" || row.status === "planned" ? "not-installed" : "ready";
}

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

/** The row as the design's ProviderInfo; null for a harness the design does not know. */
export function providerInfoOf(row: HarnessRow): ProviderInfo | null {
  const id = providerOf(row.provider_id ?? row.name);
  if (id === null) {
    return null;
  }
  return {
    id,
    name: row.display_name || row.name,
    state: stateOf(row),
    hint: row.hint ?? null,
    models: (row.models ?? []).map((model) => ({ id: model.id, name: model.name, isDefault: model.is_default })),
    efforts: row.efforts ?? [],
  };
}

const ORDER = new Map<ProviderId, number>(PROVIDER_IDS.map((id, at) => [id, at]));

/** The rows of the providers the design knows, in its order (agy, claude, codex, ...), each once. */
export function providerRows(rows: readonly HarnessRow[]): HarnessRow[] {
  const seen = new Set<ProviderId>();
  return rows
    .map((row) => ({ row, id: providerOf(row.provider_id ?? row.name) }))
    .filter((entry): entry is { row: HarnessRow; id: ProviderId } => entry.id !== null && !seen.has(entry.id) && seen.add(entry.id) !== undefined)
    .sort((a, b) => (ORDER.get(a.id) ?? 0) - (ORDER.get(b.id) ?? 0))
    .map((entry) => entry.row);
}
