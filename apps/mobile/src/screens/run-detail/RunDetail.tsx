import { useReducer, useState } from "react";
import type { ResearchApi } from "../../api/research";
import { useResource } from "../shared/resource";
import { nowIso, useActive, useRefreshOnReturn } from "../runs/useResearch";
import { RUN_REFRESH_MS, initialLocal, runDetailReducer, withTrades } from "./runDetailModel";
import { RunDetailView } from "./RunDetailView";

// S-09 as a container: loads one run, reads it again every 10 s while it runs and the screen is focused and the app
// active, and pages the trades. All the looks are in RunDetailView.

export interface RunDetailProps {
  api: ResearchApi;
  id: string;
  /** Go to an address of the app. */
  onNavigate: (address: string) => void;
}

export function RunDetail({ api, id, onNavigate }: RunDetailProps) {
  const [local, dispatch] = useReducer(runDetailReducer, initialLocal);
  const active = useActive();
  // A running run is read again while the screen is open and the app is in front; a finished one is not.
  const [going, setGoing] = useState(false);
  const resource = useResource((signal) => api.run(id, signal), { now: nowIso, ...(active && going ? { refreshMs: RUN_REFRESH_MS } : {}) });
  const running = resource.state.data?.run.state === "running";
  if (running !== going) {
    setGoing(running);
  }
  const { patch, refresh } = resource;
  useRefreshOnReturn(active, refresh);

  const loadTrades = (page: number) => {
    dispatch({ type: "tradesStarted" });
    api.trades(id, page).then(
      (trades) => {
        patch((detail) => withTrades(detail, trades));
        dispatch({ type: "tradesDone" });
      },
      () => dispatch({ type: "tradesFailed" }),
    );
  };

  return (
    <RunDetailView
      runId={id}
      state={resource.state}
      tradesBusy={local.tradesBusy}
      tradesFailed={local.tradesFailed}
      onRetry={resource.retry}
      onTradesPage={loadTrades}
      onAddress={onNavigate}
    />
  );
}
