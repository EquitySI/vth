import type { AlertFilter } from "./alertsModel";

// What the Alerts screen keeps beside the list: the filter, the reads and the page the PC refused, and what a
// person was told about a change. The list itself is the resource; this is the rest. The reducer is pure.

export interface AlertsLocal {
  filter: AlertFilter;
  /** A read the PC refused: the alert and the server's words. One at a time: the last. */
  failed: { id: string; message: string } | null;
  markingAll: boolean;
  markAllFailed: string | null;
  /** How many alerts the last Mark all read cleared. */
  cleared: number | null;
  /** The alert a tap found gone (ALERT_NOT_FOUND): a newer alert replaced it. */
  replaced: string | null;
  loadingMore: boolean;
  moreFailed: boolean;
}

export type AlertsAction =
  | { type: "filter"; filter: AlertFilter }
  | { type: "readStarted" }
  | { type: "readFailed"; id: string; message: string }
  | { type: "replaced"; id: string }
  | { type: "markAllStarted" }
  | { type: "markAllDone"; cleared: number }
  | { type: "markAllFailed"; message: string }
  | { type: "moreStarted" }
  | { type: "moreDone" }
  | { type: "moreFailed" };

export function initialLocal(filter: AlertFilter = "all"): AlertsLocal {
  return { filter, failed: null, markingAll: false, markAllFailed: null, cleared: null, replaced: null, loadingMore: false, moreFailed: false };
}

export function alertsReducer(local: AlertsLocal, action: AlertsAction): AlertsLocal {
  switch (action.type) {
    case "filter":
      return { ...initialLocal(action.filter) };
    case "readStarted":
      // A new read clears what the last one left behind.
      return { ...local, failed: null, replaced: null, cleared: null };
    case "readFailed":
      return { ...local, failed: { id: action.id, message: action.message }, replaced: null };
    case "replaced":
      return { ...local, replaced: action.id, failed: null };
    case "markAllStarted":
      return { ...local, markingAll: true, markAllFailed: null, failed: null, replaced: null, cleared: null };
    case "markAllDone":
      return { ...local, markingAll: false, cleared: action.cleared };
    case "markAllFailed":
      return { ...local, markingAll: false, markAllFailed: action.message };
    case "moreStarted":
      return { ...local, loadingMore: true, moreFailed: false };
    case "moreDone":
      return { ...local, loadingMore: false };
    case "moreFailed":
      return { ...local, loadingMore: false, moreFailed: true };
  }
}
