import type { JobState, WorkerState } from "../../../design/contract/workers";
import type { IconName } from "../../../design/primitives/icons";
import { StatusChip, type StatusTone } from "../../../design/primitives/statuschip";

// The state of a worker and of a job (UX-10): the one status chip, with one word, one icon and one tone per meaning,
// tokens only. A live link is success, a link being made or work in progress is info, a state that needs a look is
// warning, a refusal or a failure is danger, and what is over is muted. Never colour alone: the word is always there.

interface Look {
  label: string;
  tone: StatusTone;
  icon: IconName;
}

export const WORKER_STATE_LOOK: Readonly<Record<WorkerState, Look>> = {
  connected: { label: "Connected", tone: "success", icon: "check" },
  checking: { label: "Checking", tone: "info", icon: "clock" },
  reconnecting: { label: "Reconnecting", tone: "info", icon: "refresh" },
  offline: { label: "Offline", tone: "warning", icon: "wifiOff" },
  incompatible: { label: "Incompatible", tone: "danger", icon: "alert" },
  revoked: { label: "Revoked", tone: "muted", icon: "lock" },
};

/** A job's state, or what the main cannot confirm about it (DIST-08): the stop was sent and not confirmed, its worker does
 * not answer (it may still run), its result waits in the worker's spool, or its result failed the hash check. */
export type JobChipState = JobState | "stop_unknown" | "unverifiable" | "result_waiting" | "import_failed";

export const JOB_STATE_LOOK: Readonly<Record<JobChipState, Look>> = {
  queued: { label: "Queued", tone: "muted", icon: "clock" },
  placed: { label: "Placed", tone: "info", icon: "arrowRight" },
  running: { label: "Running", tone: "info", icon: "play" },
  succeeded: { label: "Succeeded", tone: "success", icon: "check" },
  failed: { label: "Failed", tone: "danger", icon: "alert" },
  lost: { label: "Lost", tone: "warning", icon: "wifiOff" },
  cancelled: { label: "Cancelled", tone: "muted", icon: "stop" },
  stop_unknown: { label: "Stop unknown", tone: "warning", icon: "alert" },
  unverifiable: { label: "Unverifiable", tone: "warning", icon: "wifiOff" },
  result_waiting: { label: "Result waiting", tone: "info", icon: "clock" },
  import_failed: { label: "Import failed", tone: "danger", icon: "alert" },
};

export interface WorkerStateChipProps {
  state: WorkerState;
  /** Why, in words: the chip opens a popover with it. */
  reason?: string | undefined;
  tab?: 0 | -1 | undefined;
  defaultOpen?: boolean | undefined;
}

export function WorkerStateChip({ state, reason, tab, defaultOpen }: WorkerStateChipProps) {
  const look = WORKER_STATE_LOOK[state];
  return <StatusChip label={look.label} tone={look.tone} icon={look.icon} reason={reason} reasonTitle={reason === undefined ? undefined : "Why"} tab={tab} defaultOpen={defaultOpen} />;
}

export interface JobStateChipProps {
  state: JobChipState;
  reason?: string | undefined;
  tab?: 0 | -1 | undefined;
  defaultOpen?: boolean | undefined;
}

export function JobStateChip({ state, reason, tab, defaultOpen }: JobStateChipProps) {
  const look = JOB_STATE_LOOK[state];
  return <StatusChip label={look.label} tone={look.tone} icon={look.icon} reason={reason} reasonTitle={reason === undefined ? undefined : "Why"} tab={tab} defaultOpen={defaultOpen} />;
}
