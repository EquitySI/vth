import type { AlertsCounts } from "../../design/contract/alerts";
import type { ScreenState } from "../../design/contract/common";

// What Home says about the alerts (Spec 16 section 18.3): the Unread alerts figure. A pure function, so the rule is tested.

/** The PC answers FORBIDDEN_COMMAND for `alerts list` when it runs a vth without alerts: the figure is hidden. */
export function alertsForbidden(state: ScreenState<AlertsCounts>): boolean {
  return state.error?.code === "FORBIDDEN_COMMAND";
}
