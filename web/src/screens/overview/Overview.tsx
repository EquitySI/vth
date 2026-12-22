import { useEffect, useEffectEvent, useReducer, useRef, useState } from "react";
import type { AlertsCounts } from "../../design/contract/alerts";
import type { AccountHead } from "../../design/contract/connectors";
import type { JobCounts, OverviewApi } from "../../design/contract/overview";
import { HaltSheet } from "../../components/halt/HaltSheet";
import { useExamples } from "../generate-examples/useExamples";
import { useResource, type Resource } from "../shared/resource";
import { MARKED, NO_MARKS, marksReducer, type MarkKey } from "./marks";
import type { HomeMoreApi } from "./more";
import { OverviewView } from "./OverviewView";
import {
  AGENTS_REFRESH_MS,
  ALERTS_REFRESH_MS,
  ALL_CARDS,
  CARDS,
  JOBS_REFRESH_MS,
  LIVE_REFRESH_MS,
  PAPER_REFRESH_MS,
  RECENT_LIMIT,
  RECENT_REFRESH_MS,
  type CardKey,
  type OverviewCards,
} from "./overview";

// S-03: loads Home card by card (so a slow or failed card never empties the others), keeps the live ones fresh with
// timed re-reads that show no busy mark, marks a card Updated when a read brings other data than it showed (and a new
// run New) until Mark as seen, and runs Generate examples' flow for the cards that report it.

/** No agents, no jobs, nothing counted, no critical alert: what Home reads when the app gives it no `more`. */
const NO_MORE: HomeMoreApi = {
  agents: async () => ({ total: 0, replying: 0, rows: [] }),
  jobList: async () => [],
  cancelJob: async () => undefined,
  pulse: async () => ({ best: null, week: { runs: 0, succeeded: 0, failed: 0, running: 0 }, stale: [], datasets: 0 }),
  critical: async () => [],
};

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
  /** Open with Generate examples' question asked (`/examples/generate`, the palette's command). */
  ask?: boolean | undefined;
  /** The jobs as the shell counts them now: a change shows in the figure at once, without a read. */
  jobs?: JobCounts | undefined;
  liveAddress?: string | undefined;
  exists?: ((address: string) => boolean) | undefined;
  /** Open the guide `examples generate` wrote, where the app can show a file. */
  onOpenGuide?: (() => void) | undefined;
  /** A halt was answered here: the other views that show the account learn it. */
  onHalted?: ((head: AccountHead) => void) | undefined;
  /** The agents, the jobs with Cancel, the week's research and the critical alerts: their cards are drawn when given. */
  more?: HomeMoreApi | undefined;
}

export function Overview({ api, now, onOpen, onShowJobs, ask = false, jobs: shownJobs, liveAddress, exists, onOpenGuide, onHalted, more }: OverviewProps) {
  const reads = more ?? NO_MORE;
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
  const agents = useResource((signal) => reads.agents(signal), { now, refreshMs: AGENTS_REFRESH_MS, isEmpty: (list) => list.total === 0 });
  const jobList = useResource((signal) => reads.jobList(signal), { now, refreshMs: JOBS_REFRESH_MS, isEmpty: (rows) => rows.length === 0 });
  const pulse = useResource((signal) => reads.pulse(signal), {
    now,
    refreshMs: RECENT_REFRESH_MS,
    isEmpty: (week) => week.week.runs === 0 && week.datasets === 0 && week.stale.length === 0,
  });
  const critical = useResource((signal) => reads.critical(signal), { now });

  const controls: Record<CardKey, Pick<Resource<unknown>, "retry" | "refresh">> = { counts, recent, paper, live, jobs, alerts, agents, jobList, pulse, critical };
  const cards: OverviewCards = {
    counts: counts.state,
    recent: recent.state,
    paper: paper.state,
    live: live.state,
    jobs: jobs.state,
    alerts: alerts.state,
    agents: agents.state,
    jobList: jobList.state,
    pulse: pulse.state,
    critical: critical.state,
  };
  const sources = more ? ALL_CARDS : CARDS;

  // The jobs of the shell change while the screen is open: the figure follows them.
  const patchJobs = jobs.patch;
  const running = shownJobs?.running;
  const queued = shownJobs?.queued;
  // The job list is read again when they change, not on the first answer.
  const refreshJobList = jobList.refresh;
  const counted = useRef<string | null>(null);
  useEffect(() => {
    if (running !== undefined && queued !== undefined) {
      patchJobs(() => ({ running, queued }));
      const now = `${running}|${queued}`;
      if (counted.current !== null && counted.current !== now) {
        refreshJobList();
      }
      counted.current = now;
    }
  }, [running, queued, patchJobs, refreshJobList]);

  // Another count of unread alerts or a newer alert than shown: the critical ones are read again.
  const refreshCritical = critical.refresh;
  const newest = alerts.state.data ? `${alerts.state.data.unread}|${alerts.state.data.newest ?? ""}` : null;
  const firstNewest = useRef<string | null>(null);
  useEffect(() => {
    if (newest === null) {
      return;
    }
    if (firstNewest.current !== null && firstNewest.current !== newest) {
      refreshCritical();
    }
    firstNewest.current = newest;
  }, [newest, refreshCritical]);

  // The Updated and New marks: each read that brings other data marks its card, unless the change was made here.
  const [marks, mark] = useReducer(marksReducer, NO_MARKS);
  const own = useRef(new Set<MarkKey>());
  const lastRead = useRef<Partial<Record<MarkKey, unknown>>>({});
  useEffect(() => {
    for (const key of MARKED) {
      const data = cards[key].data;
      if (data === null || data === lastRead.current[key]) {
        continue;
      }
      lastRead.current[key] = data;
      mark({ type: "read", key, data, own: own.current.delete(key) });
    }
  });

  const refreshAll = () => {
    for (const key of sources) {
      controls[key].refresh();
    }
  };
  const examples = useExamples(api.examples, { now, onGenerated: refreshAll });
  // `/examples/generate` and the palette's command: Home with the question asked, once it can be.
  const askedOnce = useRef(false);
  const offered = examples.state.data?.phase === "offer";
  const askNow = useEffectEvent(() => examples.ask());
  useEffect(() => {
    if (ask && offered && !askedOnce.current) {
      askedOnce.current = true;
      askNow();
    }
  }, [ask, offered]);

  const retry = (card: CardKey | "all") => {
    for (const key of card === "all" ? sources : [card]) {
      controls[key].retry();
    }
    if (card === "all" && examples.state.status === "error") {
      examples.actions.onRetry();
    }
  };

  // Halt asks first, with the one halt sheet of the app; its answer reads the live accounts again.
  const [asking, setAsking] = useState<string | null>(null);
  const refreshLive = () => {
    own.current.add("live");
    live.refresh();
  };

  // Cancel a job: its row leaves the list when the job is asked to stop; the figure follows the shell's count.
  const patchJobList = jobList.patch;
  const cancelJob = (id: string) =>
    reads.cancelJob(id).then(() => {
      own.current.add("jobList");
      patchJobList((rows) => rows.filter((row) => row.id !== id));
    });
  const asked = live.state.data?.find((account) => account.key === asking) ?? null;

  return (
    <>
      <OverviewView
        cards={cards}
        examples={examples.state}
        examplesActions={{ ...examples.actions, onOpenGuide, onShowJobs, onOpen }}
        more={more !== undefined}
        updated={marks.updated}
        fresh={marks.fresh}
        onSeen={() => mark({ type: "seen" })}
        onCancelJob={cancelJob}
        onRetry={retry}
        onRefresh={refreshAll}
        onOpen={onOpen}
        onHaltAsk={setAsking}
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
