import type { ConnectorAccount, ConnectorEnvironment } from "../../api/types";

export type StatusColor = "neutral" | "green" | "amber" | "red";

export interface AccountStatus {
  label: string;
  color: StatusColor;
}

/** One account's state, derived only from the redacted AccountView (Spec 33 section 4.33). */
export function accountStatus(account: ConnectorAccount): AccountStatus {
  if (account.halted) {
    return { label: "Halted", color: "red" };
  }
  if (account.pending) {
    return { label: "Auth pending", color: "amber" };
  }
  if (account.session?.present || account.authenticated_at) {
    return { label: "Authenticated", color: "green" };
  }
  return { label: "Not authenticated", color: "neutral" };
}

export function environmentColor(environment: ConnectorEnvironment): StatusColor {
  return environment === "LIVE" ? "red" : "green";
}

/** Snapshots older than this are marked; the PC refreshes the venue view, not the phone. */
export const SNAPSHOT_STALE_MS = 60_000;

export function isSnapshotStale(
  at: string | null | undefined,
  now: number = Date.now(),
  maxAgeMs: number = SNAPSHOT_STALE_MS
): boolean {
  if (!at) return false;
  const atMs = new Date(at).getTime();
  if (isNaN(atMs)) return false;
  return now - atMs > maxAgeMs;
}
