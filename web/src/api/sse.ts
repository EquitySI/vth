import { useJob, useJobDone } from "./jobs";

export interface JobView {
  state: string;
  percent: number;
  phase: string;
  label: string;
  /** The last progress event, for details such as chunks done or rows (downloads). */
  info: Record<string, unknown>;
  log: string[];
  result: Record<string, unknown> | null;
  error: { kind: string; message: string } | null;
}

const EMPTY: JobView = { state: "idle", percent: 0, phase: "", label: "", info: {}, log: [], result: null, error: null };

/** Follows a client-side job (see jobs.ts). The name is kept from the time of the SSE server. */
export function useJobStream(jobId: string | null, onDone?: (view: JobView) => void): JobView {
  const job = useJob(jobId);
  useJobDone(jobId, (j) => onDone?.(j.view));
  return job ? job.view : EMPTY;
}
