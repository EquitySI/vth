import { useEffect, useState } from "react";
import type { AlertsCounts } from "../../design/contract/alerts";
import type { AccountHead } from "../../design/contract/connectors";
import type { JobCounts, OverviewApi } from "../../design/contract/overview";
import { HaltSheet } from "../../components/halt/HaltSheet";
import { useExamples } from "../generate-examples/useExamples";
import { useResource, type Resource } from "../shared/resource";
import { OverviewView } from "./OverviewView";
import { ALERTS_REFRESH_MS, CARDS, LIVE_REFRESH_MS, PAPER_REFRESH_MS, RECENT_LIMIT, RECENT_REFRESH_MS, type CardKey, type OverviewCards } from "./overview";

// S-03: loads Home card by card (so a slow or failed card never empties the others), keeps the live ones fresh with
// timed re-reads that show no mark, and runs Generate examples' flow for the cards that report it.

export interface OverviewProps {
  api: OverviewApi & {
    /** `alerts list --limit 0`: the counts of the Unread alerts figure. Rejects with FORBIDDEN_COMMAND on a PC without alerts. */
    alerts(signal?: AbortSignal): Promise<AlertsCounts>;
  };
  /** The time of the data. */
  now: () => string;
  /** Go to an address of the app. */
  onOpen: (address: string) => void;
  /** Show the jobs list. */
  onShowJobs: () => void;
  /** Open Generate examples. */
  onGenerate: () => void;
  /** The jobs as the shell counts them now: a change shows in the figure at once, without a read. */
  jobs?: JobCounts | undefined;
  liveAddress?: string | undefined;
  exists?: ((address: string) => boolean) | undefined;
  /** Open the guide `examples generate` wrote, where the app can show a file. */
  onOpenGuide?: (() => void) | undefined;
  /** A halt was answered here: the other views that show the account learn it. */
  onHalted?: ((head: AccountHead) => void) | undefined;
}

export function Overview({ api, now, onOpen, onShowJobs, onGenerate, jobs: shownJobs, liveAddress, exists, onOpenGuide, onHalted }: OverviewProps) {
  const counts = useResource((signal) => api.counts(signal), { now });
  const recent = useResource((signal) => api.recentRuns(signal).then((runs) => runs.slice(0, RECENT_LIMIT)), {
    now,
    refreshMs: RECENT_REFRESH_MS,
    isEmpty: (runs) => runs.length === 0,
  });
  const paper = useResource((signal) => api.paper(signal), { now, refreshMs: PAPER_REFRESH_MS });
  const live = useResource((signal) => api.live(signal), { now, refreshMs: LIVE_REFRESH_MS, isEmpty: (accounts) => accounts.length === 0 });
  const jobs = useResource((signal) => api.jobs(signal), { now });
  const alerts = useResource((signal) => api.alerts(signal), { now, refreshMs: ALERTS_REFRESH_MS });

  const controls: Record<CardKey, Pick<Resource<unknown>, "retry" | "refresh">> = { counts, recent, paper, live, jobs, alerts };
  const cards: OverviewCards = { counts: counts.state, recent: recent.state, paper: paper.state, live: live.state, jobs: jobs.state, alerts: alerts.state };

  // The jobs of the shell change while the screen is open: the figure follows them.
  const patchJobs = jobs.patch;
  const running = shownJobs?.running;
  const queued = shownJobs?.queued;
  useEffect(() => {
    if (running !== undefined && queued !== undefined) {
      patchJobs(() => ({ running, queued }));
    }
  }, [running, queued, patchJobs]);

  const refreshAll = () => {
    for (const key of CARDS) {
      controls[key].refresh();
    }
  };
  const examples = useExamples(api.examples, { now, onGenerated: refreshAll });

  const retry = (card: CardKey | "all") => {
    for (const key of card === "all" ? CARDS : [card]) {
      controls[key].retry();
    }
    if (card === "all" && examples.state.status === "error") {
      examples.actions.onRetry();
    }
  };

  // Halt asks first, with the one halt sheet of the app; its answer reads the live accounts again.
  const [asking, setAsking] = useState<string | null>(null);
  const refreshLive = live.refresh;
  const asked = live.state.data?.find((account) => account.key === asking) ?? null;

  return (
    <>
      <OverviewView
        cards={cards}
        examples={examples.state}
        examplesActions={{ ...examples.actions, onOpenGuide, onShowJobs, onOpen }}
        onRetry={retry}
        onRefresh={refreshAll}
        onOpen={onOpen}
        onHaltAsk={setAsking}
        onGenerate={onGenerate}
        liveAddress={liveAddress}
        exists={exists}
      />
      {asking ? (
        <HaltSheet
          account={asking}
          environment={asked?.environment}
          onDone={(answer) => {
            setAsking(null);
            if (answer) {
              onHalted?.(answer);
              refreshLive();
            }
          }}
        />
      ) : null}
    </>
  );
}
