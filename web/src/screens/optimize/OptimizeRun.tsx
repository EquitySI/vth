import { useEffect, useEffectEvent, useReducer, useRef, useState } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { OptimizeApi, OptimizeEvent, OptimizeView } from "../../design/contract/optimize";
import { toErrorView, useResource } from "../shared/resource";
import { OptimizeRunView } from "./OptimizeRunView";
import { applyEvent, initialLocal, modelOf, nextStepsPage, runReducer, withSteps, type RunModel } from "./run";

// S-11 at /optimize/:id as a container: loads one optimization, follows its progress while it runs, loads
// it again when it finishes (marked Updated), pages the ranking and cancels after the question. All the
// looks are in OptimizeRunView.

export interface OptimizeRunProps {
  api: OptimizeApi;
  id: string;
  /** The time of the data, from the mock clock. */
  now: () => string;
  /** Go to an address of the app. */
  onNavigate: (address: string) => void;
}

/** A running optimization is read again this often, with no mark: a run started in another window shows its end here. */
export const RUNNING_REREAD_MS = 10_000;

export function OptimizeRun({ api, id, now, onNavigate }: OptimizeRunProps) {
  const [local, dispatch] = useReducer(runReducer, initialLocal);
  const finishedWhileOpen = useRef(false);
  const [going, setGoing] = useState(false);
  const resource = useResource<RunModel>(
    (signal) =>
      api.show(id, signal).then((view) => {
        const updated = finishedWhileOpen.current || (going && view.state !== "running");
        finishedWhileOpen.current = false;
        return modelOf(view, updated);
      }),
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

  const loadSteps = () => {
    if (!model) {
      return;
    }
    dispatch({ type: "stepsStarted" });
    api.steps(id, nextStepsPage(model)).then(
      (page) => {
        patch((current) => withSteps(current, page));
        dispatch({ type: "stepsDone" });
      },
      () => dispatch({ type: "stepsFailed" }),
    );
  };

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

  const state: ScreenState<OptimizeView> = { ...resource.state, data: model?.view ?? null };
  return (
    <OptimizeRunView
      id={id}
      state={state}
      steps={model?.steps ?? []}
      updated={model?.updated ?? false}
      local={local}
      onRetry={resource.retry}
      onAskCancel={() => dispatch({ type: "askCancel" })}
      onKeepRunning={() => dispatch({ type: "keepRunning" })}
      onConfirmCancel={confirmCancel}
      onMoreSteps={loadSteps}
      onChangeSettings={() => onNavigate(`/research/optimize?from=${id}`)}
      onOpen={onNavigate}
    />
  );
}
