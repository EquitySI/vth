import { useEffect, useEffectEvent, useReducer, useRef, useState } from "react";
import { TRIAL_CAP, newestTrials, optimizationTrials, trialCurve, type RawTrials } from "../../api/research";
import type { ScreenState } from "../../design/contract/common";
import type { OptimizeApi, OptimizeEvent, OptimizeView } from "../../design/contract/optimize";
import { guard } from "../runs/client";
import { toErrorView, useResource } from "../shared/resource";
import { newOptimizeAddress } from "./address";
import { OptimizeRunView } from "./OptimizeRunView";
import { applyEvent, initialLocal, modelOf, runReducer, type RunModel } from "./run";
import type { CurveReader } from "./TrialCurves";
import { initialTrialsQuery, newTrials, sortFor, trialOf, trialsReducer, type TrialsQuery } from "./trials";
import type { Trial } from "./types";

// S-11 at /research/optimize/:id as a container: loads one optimization and its trials (the best TRIAL_CAP of
// `runs steps --sort rank`; while it runs, the newest it has tried), follows its progress while it runs (the trials that
// come in are marked New), loads it again when it finishes (marked Updated) and stops it after the question. All the looks are in OptimizeRunView.

export type TrialsReader = (id: string, running: boolean) => Promise<RawTrials>;

const READ_TRIALS: TrialsReader = (id, running) => guard(() => (running ? newestTrials(id) : optimizationTrials(id, TRIAL_CAP)), "runs steps");
const READ_CURVE: CurveReader = (id, rank, variant) => guard(() => trialCurve(id, rank, variant), "runs export");

export interface OptimizeRunProps {
  api: OptimizeApi;
  id: string;
  /** The time of the data, from the mock clock. */
  now: () => string;
  /** Go to an address of the app. */
  onNavigate: (address: string) => void;
  /** Reads the trials; a test gives its own. */
  readTrials?: TrialsReader | undefined;
  /** Reads the curve of a best trial; a test gives its own. */
  readCurve?: CurveReader | undefined;
  /** Inside the alpha's Optimize tab, under its list. */
  embedded?: boolean | undefined;
  /** Change settings and Start again; left out, they open the alpha's Optimize tab with this run's settings. */
  onChangeSettings?: (() => void) | undefined;
  /** The run has ended: finished, failed or stopped. */
  onEnded?: (() => void) | undefined;
}

/** A running optimization is read again this often, with no mark: a run started in another window shows its end here. */
export const RUNNING_REREAD_MS = 10_000;

export function OptimizeRun({ api, id, now, onNavigate, readTrials = READ_TRIALS, readCurve = READ_CURVE, embedded, onChangeSettings, onEnded }: OptimizeRunProps) {
  const [local, dispatch] = useReducer(runReducer, initialLocal);
  const [query, setQuery] = useState<TrialsQuery>(initialTrialsQuery);
  // Until the person sorts, the table sorts itself: newest first while the run goes, by rank once it is done.
  const [sorted, setSorted] = useState(false);
  const finishedWhileOpen = useRef(false);
  // The trials of the last read of a run that is going, to mark the ones that came in since.
  const seen = useRef<Trial[] | null>(null);
  const [going, setGoing] = useState(false);
  const resource = useResource<RunModel>(
    async (signal) => {
      const view = await api.show(id, signal);
      const updated = finishedWhileOpen.current || (going && view.state !== "running");
      finishedWhileOpen.current = false;
      if (view.state === "running") {
        // The trials it has finished so far, unranked, read again with the run; a read that fails leaves the list empty.
        const answer = await readTrials(id, true).catch(() => null);
        const trials = answer ? answer.steps.map((raw) => trialOf(raw, id)) : [];
        const fresh = seen.current === null ? undefined : newTrials(seen.current, trials);
        if (answer) {
          seen.current = trials;
        }
        return modelOf(view, trials, updated, trials.length, fresh);
      }
      if (view.state !== "succeeded") {
        return modelOf(view, [], updated);
      }
      const answer = await readTrials(id, false);
      return modelOf(view, answer.steps.map((raw) => trialOf(raw, id)), updated, answer.total);
    },
    { now, ...(going ? { refreshMs: RUNNING_REREAD_MS } : {}) },
  );
  const { patch, refresh } = resource;
  const model = resource.state.data;

  const onEvent = useEffectEvent((event: OptimizeEvent) => {
    if (event.type === "finished") {
      finishedWhileOpen.current = true;
      refresh();
      return;
    }
    patch((current) => applyEvent(current, event));
  });
  const running = model?.view.state === "running";
  useEffect(() => setGoing(running), [running]);
  useEffect(() => (running ? api.subscribe(id, (event) => onEvent(event)) : undefined), [api, id, running]);

  const ended = model !== null && !running;
  const tellEnded = useEffectEvent(() => onEnded?.());
  useEffect(() => {
    if (ended) {
      tellEnded();
    }
  }, [ended]);

  const confirmCancel = () => {
    dispatch({ type: "cancelling" });
    api.cancel(id).then(
      () => {
        patch((current) => applyEvent(current, { type: "cancelled", id }));
        dispatch({ type: "cancelled" });
      },
      (error: unknown) => dispatch({ type: "cancelFailed", message: toErrorView(error).message }),
    );
  };

  const shownQuery = sorted ? query : { ...query, sort: sortFor(running) };
  const state: ScreenState<OptimizeView> = { ...resource.state, data: model?.view ?? null };
  return (
    <OptimizeRunView
      id={id}
      state={state}
      trials={model?.trials ?? []}
      more={model?.more ?? 0}
      updated={model?.updated ?? false}
      local={local}
      fresh={model?.fresh}
      query={shownQuery}
      onQuery={(change) => {
        if ("sortBy" in change || "sort" in change) {
          setSorted(true);
        }
        setQuery((current) => trialsReducer(sorted ? current : { ...current, sort: sortFor(running) }, change));
      }}
      readCurve={readCurve}
      onRetry={resource.retry}
      onAskCancel={() => dispatch({ type: "askCancel" })}
      onKeepRunning={() => dispatch({ type: "keepRunning" })}
      onConfirmCancel={confirmCancel}
      onChangeSettings={onChangeSettings ?? (() => onNavigate(newOptimizeAddress(model?.view.alpha ?? null, id)))}
      embedded={embedded}
      onOpen={onNavigate}
    />
  );
}
