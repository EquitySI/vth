import type { Job, JobDetail, JobKind, JobState, JobsListAnswer, JobsServerFilter, Target } from "../../../design/contract/workers";
import { JOB_STATES, MAIN_TARGET } from "../../../design/contract/workers";
import type { JobChipState } from "../parts";
import { formatDuration } from "../../shared/format";

// The job pages (UX-10 W2), pure: the addresses, the filter of the list, and the words of a job.

export const JOBS_PATH = "/jobs";

export function jobPage(id: string): string {
  return `${JOBS_PATH}/${encodeURIComponent(id)}`;
}

export const KIND_WORD: Readonly<Record<JobKind, string>> = {
  backtest: "Backtest",
  optimize: "Optimize",
  alpha_check: "Alpha check",
  data_download: "Data download",
  schedule: "Schedule",
  other: "Other",
};

/** Retry is for compute only, and says why in one line. */
export const RETRY_WHY = "Only compute jobs are retried: they are side-effect free and deterministic, so a new attempt cannot send an order or change an account.";

/** A job the main ran itself wrote its output into the main's own data: no result comes back to import. */
export const RAN_ON_MAIN = "It ran on the main itself: what it made is already in the main's data, so there is nothing to import.";

export const LOST_TEXT = (worker: string) =>
  `The main lost contact with ${worker}. The job may still be running there: this is unverifiable. It is marked lost after the heartbeat window and a failed stop check.`;

export const STOP_UNKNOWN_TEXT = (worker: string) =>
  `The stop was sent and not confirmed. ${worker} did not answer. It may still be running. Offline is not proof of stopped.`;

/** The chip of a job: its state, or what the main cannot confirm about it: a cancel that waits for its answer, a worker
 * that does not answer (unverifiable: it may still run), a result waiting in the worker's spool, an import that failed
 * its hash check. */
export function chipOf(job: Job): JobChipState {
  if (job.stop) {
    return job.stop;
  }
  if (job.state === "running" && job.unverifiable_since) {
    return "unverifiable";
  }
  if (job.result_state === "waiting" && job.state === "running") {
    return "result_waiting";
  }
  return job.result_state === "import_failed" ? "import_failed" : job.state;
}

/** UX-10 W4 (DIST-08): the words of the failure states, as the plan puts them. */
export const UNVERIFIABLE_TEXT = (worker: string, missed: number) =>
  `${worker} did not answer ${missed <= 1 ? "once" : `${missed} times`}. This job may still be running there.`;

export const UNVERIFIABLE_NEXT = (window: number, past: boolean) =>
  past
    ? `The ${window} s heartbeat window is over and the main is checking whether it stopped. If the stop check fails, the job is marked lost and can be retried. Offline is not proof of stopped.`
    : `It stays unverifiable until the ${window} s heartbeat window ends and a stop check fails; then it is lost and can be retried. Offline is not proof of stopped.`;

export const STOP_SENT = "Stop sent, not confirmed";

export const MARK_LOST_WHAT = (worker: string) =>
  `The main stops waiting for ${worker}. If the job still runs there, its result is not imported, and a retry may run it a second time while the first one runs.`;

export const SPOOLED_TEXT = (worker: string) => `Finished on ${worker}, result waiting to be imported`;

export const IMPORT_FAILED_TEXT = "The result did not match its hash and was not imported";

/** The name of where a job runs or ran. */
export function whereOf(job: Job, names: (id: Target) => string): string {
  const target = job.worker_id ?? job.placement.target;
  return target === MAIN_TARGET ? names(MAIN_TARGET) : names(target);
}

export function namesOf(detail: Pick<JobDetail, "worker" | "main_name" | "attempt_names">): (id: Target) => string {
  return (id) => (id === MAIN_TARGET ? detail.main_name : detail.worker && detail.worker.id === id ? detail.worker.name : (detail.attempt_names?.[id] ?? id));
}

/** A span of time; an hour or more reads in hours and minutes: "48 h 50 min", not "2930 min 0 s". */
function spanOf(ms: number): string {
  if (ms >= 3_600_000) {
    const minutes = Math.round(ms / 60_000);
    return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
  }
  return formatDuration(ms);
}

/** How long it ran, or runs so far. */
export function durationOf(job: Job, now: Date): string {
  if (!job.started_at) {
    return "not started";
  }
  const end = job.ended_at ? new Date(job.ended_at).getTime() : now.getTime();
  return spanOf(end - new Date(job.started_at).getTime());
}

/** The age of the last heartbeat, in words; "none" when the job is not running. */
export function heartbeatText(detail: JobDetail, now: Date): string {
  if (!detail.heartbeat_at) {
    return detail.job.state === "running" || detail.job.state === "placed" ? "none yet" : "none: the job is not running";
  }
  const seconds = Math.max(0, Math.round((now.getTime() - new Date(detail.heartbeat_at).getTime()) / 1000));
  const age = seconds < 60 ? `${seconds} s ago` : `${spanOf(seconds * 1000)} ago`;
  return seconds > detail.heartbeat_window_s ? `${age}, past the ${detail.heartbeat_window_s} s window` : `${age}, within the ${detail.heartbeat_window_s} s window`;
}

// ---- the list's address ----

export interface JobsAddress {
  states: JobState[];
  workers: string[];
  q: string;
}

export const NO_JOB_FILTER: JobsAddress = { states: [], workers: [], q: "" };

const isState = (value: string): value is JobState => (JOB_STATES as readonly string[]).includes(value);

export function readJobsAddress(query: URLSearchParams): JobsAddress {
  const list = (key: string) => (query.get(key) ?? "").split(",").filter((one) => one !== "");
  return { states: list("state").filter(isState), workers: list("worker"), q: query.get("q") ?? "" };
}

export function writeJobsAddress(address: JobsAddress, keep: URLSearchParams = new URLSearchParams()): string {
  const query = new URLSearchParams();
  if (address.q.trim() !== "") {
    query.set("q", address.q.trim());
  }
  if (address.states.length > 0) {
    query.set("state", address.states.join(","));
  }
  if (address.workers.length > 0) {
    query.set("worker", address.workers.join(","));
  }
  for (const [key, value] of keep) {
    query.set(key, value);
  }
  const text = query.toString();
  return text === "" ? JOBS_PATH : `${JOBS_PATH}?${text}`;
}

/** What the main filters itself (`jobs list --state --worker`): a filter on one state or one worker. Several stay a
 * filter of the page over what the main answered. */
export function serverFilterOf(address: JobsAddress): JobsServerFilter {
  return {
    ...(address.states.length === 1 ? { state: address.states[0] } : {}),
    ...(address.workers.length === 1 ? { worker: address.workers[0] } : {}),
  };
}

/** The jobs the filter keeps, in the list's order (newest first). */
export function filtered(answer: JobsListAnswer, address: JobsAddress): Job[] {
  const words = address.q.trim().toLowerCase();
  return answer.jobs.filter((job) => {
    const where = job.worker_id ?? job.placement.target;
    return (
      (address.states.length === 0 || address.states.includes(job.state)) &&
      (address.workers.length === 0 || address.workers.includes(where)) &&
      (words === "" || `${job.id} ${job.command}`.toLowerCase().includes(words))
    );
  });
}

/** "4 running, 1 queued, 12 ended" for the list's subtitle. */
export function countsLine(jobs: readonly Job[]): string {
  const running = jobs.filter((one) => one.state === "running" || one.state === "placed").length;
  const queued = jobs.filter((one) => one.state === "queued").length;
  return `${jobs.length} jobs: ${running} running, ${queued} queued, ${jobs.length - running - queued} ended`;
}
