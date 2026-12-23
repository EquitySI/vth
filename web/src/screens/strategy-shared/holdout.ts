import { useEffect, useEffectEvent, useReducer, useRef } from "react";
import type { StrategiesClient } from "./client";
import type { ErrorView } from "../../design/contract/common";
import type { StrategyHoldout, StrategyJob, StrategyJobEvent } from "../../design/contract/strategies";
import { toErrorView } from "../shared/resource";

// The one look at a fit's holdout (Spec 40 section 5.3): ask, confirm, follow the job, cancel it.

export interface HoldoutLook {
  holdout: StrategyHoldout | null;
  /** The confirmation is open. */
  confirming: boolean;
  /** The confirmed look is being sent. */
  sending: boolean;
  job: StrategyJob | null;
  /** A refused start or a failed job. */
  error: ErrorView | null;
}

export type HoldoutAction =
  | { type: "ask" }
  | { type: "close" }
  | { type: "send" }
  | { type: "started"; job: StrategyJob }
  | { type: "refused"; error: ErrorView }
  | { type: "event"; event: StrategyJobEvent };

export const initialLook = (holdout: StrategyHoldout | null = null): HoldoutLook => ({ holdout, confirming: false, sending: false, job: null, error: null });

export function holdoutReducer(state: HoldoutLook, action: HoldoutAction): HoldoutLook {
  switch (action.type) {
    case "ask":
      return state.holdout || state.job || state.sending ? state : { ...state, confirming: true, error: null };
    case "close":
      return { ...state, confirming: false };
    case "send":
      return { ...state, confirming: false, sending: true };
    case "started":
      return { ...state, sending: false, job: action.job };
    case "refused":
      return { ...state, sending: false, error: action.error };
    case "event": {
      const { event } = action;
      if (event.job.id !== state.job?.id) {
        return state;
      }
      if (event.type === "progress") {
        return { ...state, job: event.job };
      }
      if (event.type === "failed") {
        return { ...state, job: null, error: event.error };
      }
      if (event.type === "done" && event.result.kind === "holdout") {
        return { ...state, job: null, holdout: event.result.holdout };
      }
      return { ...state, job: null };
    }
  }
}

export interface HoldoutActions {
  ask: () => void;
  close: () => void;
  /** Answers when the look was sent, so its button is busy until then. */
  confirm: () => unknown;
  /** Cancel the running look: nothing is recorded. */
  stop: () => unknown;
}

/** `known` is the look the fit already had, if any. Mount it anew for another fit (key it by the run). */
export function useHoldoutLook(api: StrategiesClient, fitRun: string, known: StrategyHoldout | null): { look: HoldoutLook; actions: HoldoutActions } {
  const [state, dispatch] = useReducer(holdoutReducer, null, () => initialLook());
  const jobId = state.job?.id;
  const follow = useEffectEvent((id: string) => api.subscribe(id, (event) => dispatch({ type: "event", event })));
  useEffect(() => (jobId === undefined ? undefined : follow(jobId)), [jobId]);
  const look = { ...state, holdout: state.holdout ?? known };
  // The look is recorded: a second press while the first is on its way sends nothing.
  const sent = useRef(false);
  const idle = !state.sending && state.job === null;
  useEffect(() => {
    if (idle) {
      sent.current = false;
    }
  }, [idle]);
  return {
    look,
    actions: {
      ask: () => {
        if (!look.holdout) {
          dispatch({ type: "ask" });
        }
      },
      close: () => dispatch({ type: "close" }),
      confirm: () => {
        if (sent.current) {
          return undefined;
        }
        sent.current = true;
        dispatch({ type: "send" });
        return api.holdout(fitRun).then(
          (job) => dispatch({ type: "started", job }),
          (error: unknown) => dispatch({ type: "refused", error: toErrorView(error) }),
        );
      },
      stop: () => {
        // A cancel that comes too late changes nothing: the job's own end arrives.
        return state.job ? api.cancel(state.job.id).catch(() => undefined) : undefined;
      },
    },
  };
}
