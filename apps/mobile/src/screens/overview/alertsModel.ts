import type { AlertsCounts, Severity } from "../../design/contract/alerts";
import type { ScreenState } from "../../design/contract/common";

// What Home says about the alerts (Spec 16 section 18.3, Spec 30 section 14.9): the bell in the phone's header and the
// Unread alerts figure. Pure functions, so the rules are tested.

/** The PC answers FORBIDDEN_COMMAND for `alerts list` when it runs a vth without alerts. */
export function alertsForbidden(state: ScreenState<AlertsCounts>): boolean {
  return state.error?.code === "FORBIDDEN_COMMAND";
}

export interface BellView {
  hidden: boolean;
  unread: number;
  worst: Severity | null;
  /** The count is the last one the app saw: the alerts could not be read now, or the link to the PC is down. */
  dimmed: boolean;
}

/** The bell from the alerts' state. Hidden while the PC lacks alerts; no badge until the first answer; dimmed with
 * the last count (or none) when the last read failed or the connection is not `connected`. */
export function bellOf(state: ScreenState<AlertsCounts>, connected: boolean): BellView {
  if (alertsForbidden(state)) {
    return { hidden: true, unread: 0, worst: null, dimmed: false };
  }
  const data = state.data;
  return {
    hidden: false,
    unread: data?.unread ?? 0,
    worst: data?.worst ?? null,
    dimmed: state.status === "error" || (state.stale && state.error !== null) || !connected,
  };
}
