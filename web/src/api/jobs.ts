/** Long commands as jobs, tracked in the browser (the CLI has no job server, Spec 28).
 *  A job is a streaming command: its events fill a `JobView`; the tray and the pages read it. */
import { useEffect, useRef, useSyncExternalStore } from "react";
import { type CliEvent, stream } from "./cli";
import type { JobView } from "./sse";

export type JobState = "queued" | "running" | "succeeded" | "failed" | "cancelled";

export interface Job {
  id: string;
  kind: string;
  label: string;
  state: JobState;
  progress: number;
  started: string;
  finished: string | null;
  result: Record<string, unknown> | null;
  error: { kind: string; message: string } | null;
  meta: Record<string, unknown>;
  view: JobView;
}

export type DoneHook = (job: Job) => void;

const TERMINAL: JobState[] = ["succeeded", "failed", "cancelled"];
let jobs: Job[] = [];
const listeners = new Set<() => void>();
const cancels = new Map<string, () => void>();
const doneHooks = new Map<string, (job: Job) => void>();
let counter = 0;

const emit = () => listeners.forEach((l) => l());
const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => listeners.delete(l);
};
const snapshot = () => jobs;

function patch(id: string, change: (j: Job) => Job) {
  jobs = jobs.map((j) => (j.id === id ? change(j) : j));
  emit();
}

const idle = (): JobView => ({ state: "queued", percent: 0, phase: "", label: "", info: {}, log: [], result: null, error: null });

/** Starts a streaming command as a job and returns its id. */
export function startJob(
  kind: string,
  label: string,
  argv: (string | number | null | undefined | false)[],
  options: { stdin?: string; meta?: Record<string, unknown>; onDone?: (job: Job) => void; onEvent?: (event: CliEvent) => void } = {},
): string {
  const id = `j_${++counter}_${Date.now().toString(36)}`;
  const job: Job = {
    id, kind, label, state: "queued", progress: 0, started: new Date().toISOString(), finished: null,
    result: null, error: null, meta: options.meta ?? {}, view: idle(),
  };
  jobs = [job, ...jobs].slice(0, 100);
  if (options.onDone) doneHooks.set(id, options.onDone);
  emit();

  const onEvent = (e: CliEvent) => {
    options.onEvent?.(e);
    patch(id, (j) => {
      const view = { ...j.view };
      let next: Job = j;
      if (e.event === "start") {
        view.state = "running";
        next = { ...j, state: "running" };
      } else if (e.event === "progress") {
        view.percent = typeof e.percent === "number" ? e.percent : view.percent;
        view.phase = String(e.stage ?? "");
        view.label = String(e.label ?? "");
        view.info = e;
        if (e.stage !== "download" && e.label) view.log = [...view.log, `${e.stage}: ${e.label}`];
        next = { ...j, progress: view.percent };
      } else if (e.event === "notice") {
        view.log = [...view.log, String(e.message)];
      } else if (e.event === "bar" || e.event === "quote") {
        view.info = e;
      }
      return { ...next, view };
    });
  };

  void (async () => {
    try {
      const handle = await stream(argv, onEvent, options.stdin);
      cancels.set(id, handle.cancel);
      const envelope = await handle.done;
      cancels.delete(id);
      patch(id, (j) => {
        const cancelled = envelope.error?.code === "CANCELLED";
        const state: JobState = envelope.ok ? "succeeded" : cancelled ? "cancelled" : "failed";
        const result = envelope.ok ? ((envelope.data ?? {}) as Record<string, unknown>) : null;
        const error = envelope.ok || cancelled ? null : { kind: envelope.error?.code ?? "ERROR", message: envelope.error?.message ?? "failed" };
        return {
          ...j, state, progress: envelope.ok ? 100 : j.progress, finished: new Date().toISOString(), result, error,
          view: { ...j.view, state, percent: envelope.ok ? 100 : j.view.percent, result, error },
        };
      });
    } catch (e) {
      patch(id, (j) => {
        const error = { kind: "TRANSPORT", message: e instanceof Error ? e.message : String(e) };
        return { ...j, state: "failed", finished: new Date().toISOString(), error, view: { ...j.view, state: "failed", error } };
      });
    } finally {
      const hook = doneHooks.get(id);
      doneHooks.delete(id);
      const finished = jobs.find((j) => j.id === id);
      if (hook && finished) hook(finished);
    }
  })();
  return id;
}

/** Removes a finished job from the list. */
export function dismissJob(id: string) {
  jobs = jobs.filter((j) => j.id !== id || !TERMINAL.includes(j.state));
  emit();
}

/** Asks a running job to stop. */
export function cancelJob(id: string) {
  cancels.get(id)?.();
}

export const useJobs = (): Job[] => useSyncExternalStore(subscribe, snapshot, snapshot);

export const useJob = (id: string | null): Job | undefined => useJobs().find((j) => j.id === id);

/** Calls `onDone` once when the job with this id reaches a final state. */
export function useJobDone(id: string | null, onDone?: (job: Job) => void) {
  const job = useJob(id);
  const fired = useRef<string | null>(null);
  useEffect(() => {
    if (job && TERMINAL.includes(job.state) && fired.current !== job.id) {
      fired.current = job.id;
      onDone?.(job);
    }
  });
}

/** A running live feed of a dataset, if any. */
export const liveJobFor = (all: Job[], datasetId: string): Job | undefined =>
  all.find((j) => j.kind === "live" && j.meta.dataset_id === datasetId && !TERMINAL.includes(j.state));
