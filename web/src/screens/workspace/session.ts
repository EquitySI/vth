import type { WorkspaceSession } from "../../design/contract/workspace";

// The workspace session (Spec 16 sections 14.7 and 18.1): the palette's last entries. Pure: the PC keeps it in
// localStorage "vt-workspace". It holds ids only, never data.

export const RECENT_KEPT = 10;

export const INITIAL_SESSION: WorkspaceSession = { version: 3, recent: [] };

/** The session after a palette entry was used: its id comes first, once. */
export function used(session: WorkspaceSession, id: string): WorkspaceSession {
  return { ...session, recent: [id, ...session.recent.filter((earlier) => earlier !== id)].slice(0, RECENT_KEPT) };
}

const record = (value: unknown): Record<string, unknown> => (typeof value === "object" && value !== null ? (value as Record<string, unknown>) : {});

/** Version 1 held tabs in panes: the active tab of the focused pane is where to start. */
function oldStart(kept: Record<string, unknown>): string | null {
  const panes = Array.isArray(kept.panes) ? kept.panes : [];
  const pane = record(panes[typeof kept.focused === "number" ? kept.focused : 0]);
  const tabs = Array.isArray(pane.tabs) ? pane.tabs : [];
  const address = record(tabs[typeof pane.active === "number" ? pane.active : 0]).address;
  return typeof address === "string" && address.startsWith("/") ? address : null;
}

/** What was kept, as far as it can be trusted: anything unreadable is the default. `start` is set only by a
 * session of version 1, read once; every session is written back as version 3. */
export function restoredSession(raw: unknown): { session: WorkspaceSession; start: string | null } {
  const kept = record(raw);
  if (kept.version === 1) {
    return { session: INITIAL_SESSION, start: oldStart(kept) };
  }
  if (kept.version !== 2 && kept.version !== 3) {
    return { session: INITIAL_SESSION, start: null };
  }
  const recent = Array.isArray(kept.recent) ? kept.recent.filter((id): id is string => typeof id === "string").slice(0, RECENT_KEPT) : [];
  return { session: { version: 3, recent }, start: null };
}
