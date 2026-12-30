import type { DatasetMatch, Job, PlacedSchedule, PluginMatch, Worker, WorkerReady, WorkersList } from "../../design/contract/workers";
import { MAIN_TARGET } from "../../design/contract/workers";
import type { StatusTone } from "../../design/primitives";
import { formatBytes } from "../datasets/format";
import { formatDuration } from "../shared/format";
import { UNCHECKED, UNVERIFIABLE } from "./workers";

// The page of one worker (UX-10), pure: what it holds, what the main last read of its readiness and which of its jobs run.
// The main has a page too: this machine, with no readiness to compare (it is the source of truth) and no Revoke.

export interface WorkerDetailData {
  list: WorkersList;
  /** Null: the page is the main's own. */
  worker: Worker | null;
  ready: WorkerReady | null;
  jobs: Job[];
  /** The schedules whose runs go here; null when they could not be read. */
  schedules: PlacedSchedule[] | null;
}

export const DATASET_MATCH: Readonly<Record<DatasetMatch, { label: string; tone: StatusTone }>> = {
  matches: { label: "Matches the main", tone: "success" },
  differs: { label: "Differs", tone: "warning" },
  missing: { label: "Missing", tone: "danger" },
};

export const PLUGIN_MATCH: Readonly<Record<PluginMatch, { label: string; tone: StatusTone }>> = {
  matches: { label: "Matches the main", tone: "success" },
  older: { label: "Older", tone: "warning" },
  newer: { label: "Newer", tone: "warning" },
  missing: { label: "Missing", tone: "danger" },
};

/** The short hash a person compares: six characters. */
export function shortHash(hash: string | null): string {
  return hash === null ? "none" : hash.slice(0, 6);
}

/** What a missing or differing dataset means for placement, in words. */
export function datasetNote(match: DatasetMatch, sizeBytes: number): string | null {
  if (match === "missing") {
    return `The main can send it (${formatBytes(sizeBytes)}) when a job needs it.`;
  }
  if (match === "differs") {
    return `Another content than the main's: the main sends its copy (${formatBytes(sizeBytes)}) before a job reads it.`;
  }
  return null;
}

/** Whether a worker takes command schedules, by the report it gave now: Yes, No, unchecked while it is checked, and
 * unverifiable when it did not answer or did not say. */
export function acceptsText(worker: Worker, ready: WorkerReady | null): string {
  if (worker.state === "checking") {
    return UNCHECKED;
  }
  const accepts = ready?.current ? (ready.accepts_commands ?? null) : null;
  return accepts === null ? UNVERIFIABLE : accepts ? "Yes" : "No";
}

/** The install commands to run at the worker's own console: remote install is refused. */
export function installsOf(ready: WorkerReady | null): string[] {
  return (ready?.plugins ?? []).flatMap((one) => (one.install ? [one.install] : []));
}

export function readyCounts(ready: WorkerReady): { datasets: number; missing: number; plugins: number; behind: number } {
  return {
    datasets: ready.datasets.filter((one) => one.match === "matches").length,
    missing: ready.datasets.filter((one) => one.match !== "matches").length,
    plugins: ready.plugins.filter((one) => one.match === "matches").length,
    behind: ready.plugins.filter((one) => one.match !== "matches").length,
  };
}

/** How long a job ran, or has run until now. */
export function jobDuration(job: Job, now: Date): string {
  if (!job.started_at) {
    return "not started";
  }
  const end = job.ended_at ? new Date(job.ended_at).getTime() : now.getTime();
  return longDuration(end - new Date(job.started_at).getTime());
}

/** A duration that may last days: "48 s", "12 min 3 s", "2 h 5 min", "2 d 1 h". */
export function longDuration(ms: number): string {
  const minutes = Math.floor(ms / 60_000);
  if (minutes < 60) {
    return formatDuration(ms);
  }
  const hours = Math.floor(minutes / 60);
  if (hours < 24) {
    return `${hours} h ${minutes % 60} min`;
  }
  return `${Math.floor(hours / 24)} d ${hours % 24} h`;
}

/** "1", "3 of 3": the attempt that runs or ran last; after 3 failed starts the job stops. */
export function attemptText(job: Job): string {
  const count = job.attempts.length;
  if (count === 0) {
    return "none yet";
  }
  return job.state === "failed" && count >= 3 ? `${count} of 3, stopped` : String(count);
}

/** The main's own page: by its id, by its name, or as `main`, the word every command takes for it (`--on main`). */
export const isMain = (id: string, list: WorkersList): boolean => id === MAIN_TARGET || id === list.main.id || id === list.main.name;

/** The id the jobs of the main are kept under. */
export function jobsKey(id: string, list: WorkersList): string {
  return isMain(id, list) ? MAIN_TARGET : id;
}
