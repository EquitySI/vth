import { useEffect, useEffectEvent, useReducer, useRef } from "react";
import type { StrategiesClient } from "../strategy-shared/client";
import type { StrategyFit, StrategyJob } from "../../design/contract/strategies";
import { toErrorView } from "../shared/resource";
import { isBusy, jobReducer } from "./model";

/** The reproduce or the refit of the page: start it, follow it, cancel it. `onDone` gets the fit it made. */
export function useDetailJob(api: StrategiesClient, onDone: (kind: "reproduce" | "refit", ref: string, fit: StrategyFit) => void) {
  const [state, dispatch] = useReducer(jobReducer, null);
  const jobId = state?.job?.id;
  const follow = useEffectEvent((id: string) =>
    api.subscribe(id, (event) => {
      dispatch({ type: "event", event });
      if (state && event.type === "done" && event.result.kind !== "holdout") {
        onDone(state.kind, state.ref, event.result.fit);
      }
    }),
  );
  useEffect(() => (jobId === undefined ? undefined : follow(jobId)), [jobId]);

  // One at a time: a second press while the first is on its way sends nothing, even before the page has drawn it.
  const started = useRef(false);
  const busy = isBusy(state);
  useEffect(() => {
    if (!busy) {
      started.current = false;
    }
  }, [busy]);

  const start = (kind: "reproduce" | "refit", ref: string, send: () => Promise<StrategyJob>) => {
    if (busy || started.current) {
      return undefined;
    }
    started.current = true;
    dispatch({ type: "send", kind, ref });
    return send().then(
      (job) => dispatch({ type: "started", job }),
      (error: unknown) => dispatch({ type: "refused", error: toErrorView(error) }),
    );
  };

  return {
    job: state,
    reproduce: (ref: string) => start("reproduce", ref, () => api.reproduce(ref)),
    refit: (ref: string, end: string) => start("refit", ref, () => api.refit(ref, end)),
    cancel: () => {
      if (state?.job) {
        // A cancel that comes too late changes nothing: the job's own end arrives.
        return api.cancel(state.job.id).catch(() => undefined);
      }
    },
    dismiss: () => dispatch({ type: "dismiss" }),
  };
}
