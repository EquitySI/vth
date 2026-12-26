import { useEffect, useMemo, useRef } from "react";
import { useConnection } from "../../connection/provider";
import { createHomeApi } from "../../api/home";
import { useAlertCounts } from "../../features/alerts/AlertCountsProvider";
import { ApiError } from "../../design/contract/common";
import { useResource, type Resource } from "../shared/resource";
import { OverviewView } from "./OverviewView";
import { PAPER_REFRESH_MS, RECENT_REFRESH_MS, alertsStateOf, type CardKey, type OverviewCards } from "./overview";
import { useActive } from "../shared/active";

// S-03: loads Home source by source (so a slow or failed one never empties the others), reads paper and the latest
// runs again while the tab is focused and the app is active, and shows the alerts' counts the app polls once.

export interface OverviewProps {
  /** Go to an address of the app. */
  onOpen: (address: string) => void;
}

const now = () => new Date().toISOString();

const unpaired = () => Promise.reject(new ApiError({ code: "NETWORK", message: "Not paired with a PC.", problems: [], retryable: false, command: null }));

export function Overview({ onOpen }: OverviewProps) {
  const { transport, state } = useConnection();
  const api = useMemo(() => (transport ? createHomeApi(transport) : null), [transport]);
  const active = useActive();
  const alerts = useAlertCounts();

  // The sources are read when the screen opens and when the PC changes; a poll shows nothing, and a refresh the
  // person asked for says "Updating".
  const live = useResource((signal) => (api ? api.live(signal) : unpaired()), { now, isEmpty: (accounts) => accounts.length === 0 });
  const paper = useResource((signal) => (api ? api.paper(signal) : unpaired()), {
    now,
    isEmpty: (summary) => summary.state === "none",
    ...(active ? { refreshMs: PAPER_REFRESH_MS } : {}),
  });
  const recent = useResource((signal) => (api ? api.recentRuns(signal) : unpaired()), {
    now,
    isEmpty: (runs) => runs.length === 0,
    ...(active ? { refreshMs: RECENT_REFRESH_MS } : {}),
  });

  const controls: Record<Exclude<CardKey, "alerts">, Pick<Resource<unknown>, "retry" | "refresh">> = { live, paper, recent };

  // The tab came back to the front or the app to the foreground: read again at once. The first time the tab is
  // active is the open itself, which has just read every source.
  const was = useRef(false);
  const opened = useRef(false);
  useEffect(() => {
    if (active && !was.current && opened.current) {
      live.refresh();
      paper.refresh();
      recent.refresh();
    }
    if (active) {
      opened.current = true;
    }
    was.current = active;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active]);

  // A PC that other pairs replace: the sources are read again for it.
  const owner = useRef(api);
  useEffect(() => {
    if (owner.current !== api) {
      owner.current = api;
      live.retry();
      paper.retry();
      recent.retry();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api]);

  const cards: OverviewCards = {
    live: live.state,
    paper: paper.state,
    recent: recent.state,
    alerts: alertsStateOf(alerts.counts, alerts.state, now()),
  };

  const retry = (card: CardKey | "all") => {
    for (const key of card === "all" ? (["live", "paper", "recent"] as const) : card === "alerts" ? [] : [card]) {
      controls[key].retry();
    }
    if (card === "all" || card === "alerts") {
      void alerts.refresh();
    }
  };

  return <OverviewView cards={cards} onRetry={retry} onOpen={onOpen} linkDown={state !== "connected"} />;
}
