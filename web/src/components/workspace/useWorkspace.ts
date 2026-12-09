import { useCallback, useState } from "react";
import type { WorkspaceSession } from "../../design/contract/workspace";
import { INITIAL_SESSION, restoredSession, used } from "../../screens/workspace/session";

// The workspace session of this device (Spec 16 sections 14.7 and 18.1): the palette's recent entries, in
// `localStorage` "vt-workspace", version 3. A value of version 1 or 2 is read once for its `recent` and written back as
// version 3; one that cannot be read gives an empty session and the window opens at the address it was given, with no
// error. A browser that blocks storage still works, with nothing remembered.

export const WORKSPACE_KEY = "vt-workspace";

export function loadSession(): WorkspaceSession {
  try {
    const raw = localStorage.getItem(WORKSPACE_KEY);
    if (raw === null) {
      return INITIAL_SESSION;
    }
    const { session } = restoredSession(JSON.parse(raw));
    return session;
  } catch {
    return INITIAL_SESSION;
  }
}

export function saveSession(session: WorkspaceSession): void {
  try {
    localStorage.setItem(WORKSPACE_KEY, JSON.stringify(session));
  } catch {
    // Not kept: the next visit starts with nothing under Recent.
  }
}

/** The session, read once and written on every change; an old version is rewritten as version 3 at the first read. */
export function useWorkspace(): { recent: readonly string[]; use: (id: string) => void } {
  const [session, setSession] = useState<WorkspaceSession>(() => {
    const loaded = loadSession();
    try {
      if (localStorage.getItem(WORKSPACE_KEY) !== null) {
        saveSession(loaded);
      }
    } catch {
      // Storage is closed: nothing to rewrite.
    }
    return loaded;
  });
  const use = useCallback((id: string) => {
    setSession((current) => {
      const next = used(current, id);
      saveSession(next);
      return next;
    });
  }, []);
  return { recent: session.recent, use };
}
