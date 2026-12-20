import type { Attempt, CancelAnswer, Job, JobDetail, JobState, Target } from "../../../design/contract/workers";

// The job's state machine (UX-10 W2), pure: queued, placed, running, then succeeded, failed, lost or cancelled. A cancel
// the worker did not confirm leaves the job running with `stop_unknown` (offline is never proof of stopped). A failed
// start is tried again on the same worker; after 3 failed starts the job stops. A lost, failed or cancelled compute job
// may be retried by a person, on the same or another worker, as a new attempt.

export const MAX_STARTS = 3;

const OPEN: readonly JobState[] = ["queued", "placed", "running"];
const ENDED: readonly JobState[] = ["lost", "failed", "cancelled"];

/** Cancel is offered while the job has not ended and no stop is waiting for an answer. */
export function canCancel(job: Job): boolean {
  return OPEN.includes(job.state) && job.stop === null;
}

/** Check again is offered while a stop was sent and not confirmed. */
export function canCheckStop(job: Job): boolean {
  return job.stop === "stop_unknown" && job.state === "running";
}

/** Retry is for a compute job that ended without a result: side-effect free and deterministic, so a new attempt is safe. */
export function canRetry(job: Job, retryable: boolean): boolean {
  return retryable && ENDED.includes(job.state);
}

function closeLast(attempts: readonly Attempt[], change: Partial<Attempt>): Attempt[] {
  return attempts.map((step, index) => (index === attempts.length - 1 ? { ...step, ...change } : step));
}

/** The answer to a cancel (or to Check again): confirmed when the worker answers, `stop_unknown` when it does not. A
 * queued job has nowhere to stop: it is cancelled at once. */
export function cancelled(job: Job, answers: boolean, at: string, worker: string): { job: Job; answer: CancelAnswer } {
  if (job.state === "queued" || answers) {
    return {
      job: { ...job, state: "cancelled", stop: null, ended_at: at, attempts: closeLast(job.attempts, { state: "cancelled", ended_at: at, reason: "cancelled by you, stop confirmed" }) },
      answer: "cancelled",
    };
  }
  return {
    job: { ...job, stop: "stop_unknown", attempts: closeLast(job.attempts, { reason: `stop sent, not confirmed: ${worker} does not answer` }) },
    answer: "stop_unknown",
  };
}

/** A start that failed: tried again on the same worker, and after 3 failed starts the job stops as failed. */
export function startFailed(job: Job, reason: string, at: string): Job {
  const attempts = closeLast(job.attempts, { state: "failed", ended_at: at, reason });
  if (attempts.length >= MAX_STARTS) {
    return { ...job, state: "failed", ended_at: at, attempts: closeLast(attempts, { reason: `${reason}. Stopped after ${MAX_STARTS} failed starts` }) };
  }
  const worker = job.worker_id ?? job.placement.target;
  return { ...job, state: "placed", attempts: [...attempts, { n: attempts.length + 1, worker_id: worker, started_at: at, ended_at: null, state: "running", reason: null }] };
}

/** Mark as lost anyway is offered while a stop waits for an answer (UX-10 W4, DIST-08). */
export function canMarkLost(job: Job): boolean {
  return job.stop === "stop_unknown" && job.state === "running";
}

/** Retry import is offered for a result that failed its hash check. */
export function canRetryImport(job: Job): boolean {
  return job.result_state === "import_failed";
}

/** Whether the job stopped because its starts kept failing: the main's count of failed starts when it gives one, else
 * its attempts. */
export function stoppedAfterStarts(job: Job, starts?: JobDetail["starts"]): boolean {
  if (job.state !== "failed") {
    return false;
  }
  if (starts) {
    return starts.failed >= starts.max;
  }
  return job.attempts.length >= MAX_STARTS && job.attempts.every((step) => step.state === "failed");
}

/** "2 of 3 (1 failed)": the start the main is at on the job's worker. */
export function startsText(starts: NonNullable<JobDetail["starts"]>): string {
  const failed = starts.failed > 0 ? ` (${starts.failed} failed)` : "";
  return `${Math.max(starts.count, 1)} of ${starts.max}${failed}`;
}

/** A retry by a person: a new attempt on the target, named by them (never swapped). */
export function retried(job: Job, target: Target, name: string, at: string): Job {
  const same = target === (job.attempts.at(-1)?.worker_id ?? job.worker_id);
  const n = (job.attempts.at(-1)?.n ?? 0) + 1;
  return {
    ...job,
    state: "running",
    stop: null,
    worker_id: target,
    ended_at: null,
    result_ref: null,
    placement: { asked: target, rule: "named", target, reason: same ? "retried here by you" : `retried on ${name} by you` },
    attempts: [...job.attempts, { n, worker_id: target, started_at: at, ended_at: null, state: "running", reason: null }],
  };
}

/** The steps the job went through, for the timeline: queued, placed, running, then how it ended. */
export interface TimelineStep {
  id: "queued" | "placed" | "running" | "end";
  label: string;
  state: "done" | "current" | "todo" | "failed";
  at: string | null;
}

export function timelineOf(job: Job): TimelineStep[] {
  const order: JobState[] = ["queued", "placed", "running"];
  const reached = job.state === "queued" ? 0 : job.state === "placed" ? 1 : job.state === "running" ? 2 : 3;
  const firstStart = job.attempts[0]?.started_at ?? null;
  const steps: TimelineStep[] = order.map((id, index) => ({
    id: id as TimelineStep["id"],
    label: id === "queued" ? "Queued" : id === "placed" ? "Placed" : "Running",
    state: index < reached ? "done" : index === reached ? "current" : "todo",
    at: index === 0 ? job.created_at : index === 1 ? (reached >= 1 ? job.created_at : null) : reached >= 2 ? firstStart : null,
  }));
  const end: TimelineStep =
    reached < 3
      ? { id: "end", label: "Ends", state: "todo", at: null }
      : {
          id: "end",
          label: job.state === "succeeded" ? "Succeeded" : job.state === "failed" ? "Failed" : job.state === "lost" ? "Lost" : "Cancelled",
          state: job.state === "succeeded" || job.state === "cancelled" ? "done" : "failed",
          at: job.ended_at,
        };
  // A job that ended before it ran (cancelled while queued) never reached placed or running.
  if (reached === 3 && job.attempts.length === 0) {
    return [...steps.map((step): TimelineStep => (step.id === "queued" ? { ...step, state: "done" } : { ...step, state: "todo", at: null })), end];
  }
  return [...steps, end];
}
