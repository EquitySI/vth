import { useEffect, useEffectEvent, useReducer, useRef, useState, type ReactNode } from "react";
import type { Job } from "../../api/jobs";
import type { Period } from "../../design/contract/researchHome";
import { widerPeriod, withPeriod } from "../../design/primitives/period";
import { useResource, type Resource } from "../shared/resource";
import type { ResearchHomeSources } from "./client";
import { ResearchHomeView } from "./ResearchHomeView";
import { RESEARCH_KEYS, jobsMoved, newRunIds, type ResearchKey } from "./researchHome";

// The Research summary as a container: loads it card by card (so a slow or failed card never empties the others), follows
// the jobs of this window (a backtest or an optimization that ends reads the runs and the alphas again, its run marked
// New), and says which cards changed while the page was open. All the looks are in ResearchHomeView.

export interface ResearchHomeProps {
  api: ResearchHomeSources;
  /** The time of the data. */
  now: () => string;
  /** Go to an address of the app. */
  onOpen: (address: string) => void;
  /** The period of the address (`?period=`): the figures and the cards of runs count the runs inside it. */
  period: Period;
  /** The jobs of this window as they are now. */
  jobs: readonly Job[];
  picker?: ReactNode | undefined;
}

const RUNS_REFRESH_MS = 30_000;
/** The kinds of job that make a run the summary counts. */
const RUN_JOBS = new Set(["backtest", "optimization", "compare"]);

function markReducer(marked: readonly ResearchKey[], action: { type: "add"; keys: readonly ResearchKey[] } | { type: "clear" }): readonly ResearchKey[] {
  return action.type === "clear" ? [] : [...new Set([...marked, ...action.keys])];
}

export function ResearchHome({ api, now, onOpen, period, jobs, picker }: ResearchHomeProps) {
  const alphas = useResource((signal) => api.alphas(period, signal), { now, isEmpty: (data) => data.total === 0 });
  const strategies = useResource((signal) => api.strategies(signal), { now, isEmpty: (data) => data.total === 0 });
  const runs = useResource((signal) => api.runs(period, signal), { now, refreshMs: RUNS_REFRESH_MS, isEmpty: (data) => data.total === 0 });
  const queue = useResource((signal) => api.queue(signal), { now, isEmpty: (rows) => rows.length === 0 });
  const data = useResource((signal) => api.data(signal), { now, isEmpty: (list) => list.total === 0 && list.rows.length === 0 });
  const profiles = useResource((signal) => api.profiles(period, signal), { now, isEmpty: (rows) => rows.length === 0 });
  const controls: Record<ResearchKey, Pick<Resource<unknown>, "retry" | "refresh">> = { alphas, strategies, runs, queue, data, profiles };
  const cards = { alphas: alphas.state, strategies: strategies.state, runs: runs.state, queue: queue.state, data: data.state, profiles: profiles.state };

  const [updated, mark] = useReducer(markReducer, []);
  const [fresh, setFresh] = useState<readonly string[]>([]);
  // The runs shown before a job ended: the ones the next read adds are marked New.
  const before = useRef<readonly string[] | null>(null);
  // The state of each job at the last look: a job that is still going is one of these.
  const known = useRef<Record<string, string> | null>(null);

  const onJobs = useEffectEvent((list: readonly Job[]) => {
    const going = Object.fromEntries(list.filter((job) => job.state === "running" || job.state === "queued").map((job) => [job.id, job.state]));
    const last = known.current;
    known.current = going;
    const ended = list.filter((job) => RUN_JOBS.has(job.kind) && last?.[job.id] !== undefined && going[job.id] === undefined);
    queue.refresh();
    if (last !== null && jobsMoved(last, going)) {
      mark({ type: "add", keys: ["queue"] });
    }
    if (ended.length > 0) {
      before.current = runs.state.data?.latest.map((run) => run.id) ?? [];
      runs.refresh();
      alphas.refresh();
      profiles.refresh();
      mark({ type: "add", keys: ["runs", "alphas"] });
    }
  });
  useEffect(() => onJobs(jobs), [jobs]);

  const latest = runs.state.data?.latest;
  useEffect(() => {
    if (before.current !== null && latest && !runs.state.stale) {
      const added = newRunIds(before.current, latest);
      before.current = null;
      if (added.length > 0) {
        setFresh((ids) => [...new Set([...ids, ...added])]);
      }
    }
  }, [latest, runs.state.stale]);

  return (
    <ResearchHomeView
      cards={cards}
      period={period}
      picker={picker}
      updated={updated}
      fresh={fresh}
      onRetry={(key) => {
        for (const name of key === "all" ? RESEARCH_KEYS : [key]) {
          controls[name].retry();
        }
      }}
      onRefresh={() => RESEARCH_KEYS.forEach((key) => controls[key].refresh())}
      onSeen={() => {
        mark({ type: "clear" });
        setFresh([]);
      }}
      onOpen={onOpen}
      onWiden={() => {
        const wider = widerPeriod(period, Date.parse(now()));
        if (wider) {
          onOpen(withPeriod("/research/summary", wider));
        }
      }}
    />
  );
}
