import { useEffect, useEffectEvent, useReducer, useRef, useState } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { RunDetailView as RunDetailContent, RunsApi, RunsEvent } from "../../design/contract/runs";
import { guard } from "../runs/client";
import { runReturns } from "../../api/research";
import { useResource } from "../shared/resource";
import { RunDetailView } from "./RunDetailView";
import {
  initialLocal,
  modelOf,
  runDetailReducer,
  withLegSeries,
  withProgress,
  withTrades,
  type RunDetailModel,
} from "./runDetailModel";
import { useRunReturns, type ReadReturns } from "./useRunReturns";

// S-09 as a container: loads one run, reads it again every 10 s while it runs, reads its daily returns once it has a
// result (the three curves), pages the trades, asks for a
// book leg's curve again and deletes the run. All the looks are in RunDetailView.

export interface RunDetailProps {
  api: RunsApi;
  id: string;
  /** The time of the data, from the clock the app uses. */
  now: () => string;
  /** Go to an address of this app. */
  onNavigate: (address: string) => void;
  /** Reads the daily returns of a run (`runs series --what returns`); tests give their own. */
  readReturns?: ReadReturns | undefined;
}

const READ_RETURNS: ReadReturns = (id, signal) =>
  guard(async () => {
    signal.throwIfAborted();
    return runReturns(id);
  }, "runs series");

/** A running run is read again this often, with no mark (Spec 16 sections 17.6 and 18.8). */
export const RUNNING_REREAD_MS = 10_000;

export function RunDetail({ api, id, now, onNavigate, readReturns = READ_RETURNS }: RunDetailProps) {
  const [local, dispatch] = useReducer(runDetailReducer, initialLocal);
  const finishedWhileOpen = useRef(false);
  const [going, setGoing] = useState(false);
  const deleting = useRef(false);
  const resource = useResource<RunDetailModel>(
    (signal) =>
      api.show(id, signal).then((detail) => {
        // The run that was going when the last read came back and is done now: its result is marked Updated.
        const updated = finishedWhileOpen.current || (going && detail.run.state !== "running");
        finishedWhileOpen.current = false;
        return modelOf(detail, updated);
      }),
    { now, ...(going ? { refreshMs: RUNNING_REREAD_MS } : {}) },
  );
  const { patch, refresh } = resource;
  const running = resource.state.data?.detail.run.state === "running";
  useEffect(() => setGoing(running), [running]);

  const onEvent = useEffectEvent((event: RunsEvent) => {
    if (event.type === "progress" && event.id === id) {
      patch((model) => withProgress(model, event.progress));
    }
    if (event.type === "finished" && event.run.id === id) {
      finishedWhileOpen.current = true;
      refresh();
    }
  });
  useEffect(() => api.subscribe((event) => onEvent(event)), [api]);

  const loadTrades = (page: number) => {
    dispatch({ type: "tradesStarted" });
    api.trades(id, page).then(
      (trades) => {
        patch((model) => withTrades(model, trades));
        dispatch({ type: "tradesDone" });
      },
      () => dispatch({ type: "tradesFailed" }),
    );
  };

  const retryLeg = (leg: string) => {
    dispatch({ type: "legStarted", leg });
    api.legSeries(id, leg).then(
      (points) => {
        patch((model) => withLegSeries(model, leg, points));
        dispatch({ type: "legDone" });
      },
      () => dispatch({ type: "legDone" }),
    );
  };

  const confirmDelete = () => {
    // A second press while the first is on its way sends nothing.
    if (deleting.current) {
      return;
    }
    deleting.current = true;
    dispatch({ type: "deleting" });
    api.remove([id]).then(
      () => onNavigate("/research/runs"),
      () => {
        deleting.current = false;
        dispatch({ type: "cancelDelete" });
      },
    );
  };

  const shown = resource.state.data?.detail.run;
  const returns = useRunReturns(readReturns, id, shown?.state === "succeeded" && shown.kind !== "optimization", now);

  const state: ScreenState<RunDetailContent> = { ...resource.state, data: resource.state.data?.detail ?? null };
  const alpha = resource.state.data?.detail.run.alpha;
  return (
    <RunDetailView
      runId={id}
      state={state}
      updated={resource.state.data?.updated ?? false}
      tradesBusy={local.tradesBusy}
      tradesFailed={local.tradesFailed}
      legBusy={local.legBusy}
      confirmDelete={local.confirmDelete}
      deleting={local.deleting}
      onRetry={resource.retry}
      returns={returns.state}
      onRetryReturns={returns.retry}
      onTradesPage={loadTrades}
      onRetryLeg={retryLeg}
      onRunAgain={() => onNavigate(`/research/alphas/${alpha ?? ""}?from=${id}`)}
      onAskDelete={() => dispatch({ type: "askDelete" })}
      onConfirmDelete={confirmDelete}
      onCancelDelete={() => dispatch({ type: "cancelDelete" })}
      onAddress={onNavigate}
    />
  );
}
