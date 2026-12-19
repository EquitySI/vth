import { useCallback, useEffect, useReducer, useState } from "react";
import { INITIAL_SIDEBAR, keptOf, restored, sidebarReducer, type SidebarAction, type SidebarModel } from "../../screens/workspace/sidebar";

// The sidebar of this device (Spec 16 section 14.2): its width, whether it shows, whether the agent list is open, its
// order and its hide switches, in `localStorage` "vt-sidebar". A value that cannot be read gives the defaults; a browser that blocks storage
// still renders. What is searched for and how many rows show are not kept.

export const SIDEBAR_KEY = "vt-sidebar";

export function loadSidebar(): SidebarModel {
  try {
    const raw: unknown = JSON.parse(localStorage.getItem(SIDEBAR_KEY) ?? "null");
    // The earlier `section` flag, the Bots group open, is read as `sections.bots`.
    if (typeof raw === "object" && raw !== null && !("sections" in raw) && typeof (raw as { section?: unknown }).section === "boolean") {
      return restored({ ...raw, sections: { bots: (raw as { section: boolean }).section } });
    }
    return restored(raw);
  } catch {
    return INITIAL_SIDEBAR;
  }
}

export function saveSidebar(model: SidebarModel): void {
  try {
    localStorage.setItem(SIDEBAR_KEY, JSON.stringify(keptOf(model)));
  } catch {
    // Not kept: the next visit starts with the defaults.
  }
}

export function useSidebar(): [SidebarModel, (action: SidebarAction) => void] {
  const [model, dispatch] = useReducer(sidebarReducer, undefined, loadSidebar);
  const { width, hidden, sections, sort, hideOff, hidePaused } = model;
  useEffect(
    () => saveSidebar({ ...INITIAL_SIDEBAR, width, hidden, sections, sort, hideOff, hidePaused }),
    [width, hidden, sections, sort, hideOff, hidePaused],
  );
  return [model, useCallback((action: SidebarAction) => dispatch(action), [])];
}

/** The time the sidebar measures its ages against: now, moving on every minute. Without a clock the screens read the
 * epoch, and every age is the days since 1970. */
export function useMinuteClock(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 60_000);
    return () => clearInterval(timer);
  }, []);
  return now;
}
