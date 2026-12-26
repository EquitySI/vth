import type { ErrorView } from "../../design/contract/common";

// The Halt sheet of the Feed, Live and an account: ask, send, fail, done. One account at a time, and while
// one is on its way the sheet cannot be dismissed. A pure reducer, like Account detail's.

export type HaltPhase = "idle" | "asking" | "sending" | "failed";

export interface HaltModel {
  phase: HaltPhase;
  /** The account the sheet is about; null while idle. */
  key: string | null;
  /** The computer that account is on, as it was when the question opened; left out when only one is paired. */
  computer?: string | undefined;
  /** What the PC answered when the halt failed; the sheet shows it verbatim. */
  error: ErrorView | null;
}

export const IDLE_HALT: HaltModel = { phase: "idle", key: null, error: null };

export type HaltAction =
  | { type: "ask"; key: string; computer?: string | undefined }
  | { type: "cancel" }
  | { type: "send" }
  | { type: "failed"; error: ErrorView }
  /** The halt was answered (no key), or the PC says that account is halted already (its key). */
  | { type: "done"; key?: string };

export function haltReducer(model: HaltModel, action: HaltAction): HaltModel {
  switch (action.type) {
    case "ask":
      // One action at a time: while a halt is on its way, another cannot be asked.
      return model.phase === "sending" ? model : { phase: "asking", key: action.key, computer: action.computer, error: null };
    case "cancel":
      return model.phase === "asking" || model.phase === "failed" ? IDLE_HALT : model;
    case "send":
      return (model.phase === "asking" || model.phase === "failed") && model.key ? { ...model, phase: "sending", error: null } : model;
    case "failed":
      return model.phase === "sending" ? { ...model, phase: "failed", error: action.error } : model;
    case "done":
      if (action.key === undefined) {
        return model.phase === "sending" ? IDLE_HALT : model;
      }
      // Another device halted it while the sheet was asking: there is nothing left to ask. A halt that is on
      // its way answers on its own.
      return model.key === action.key && (model.phase === "asking" || model.phase === "failed") ? IDLE_HALT : model;
  }
}

export const isHaltOpen = (model: HaltModel): boolean => model.phase !== "idle";
