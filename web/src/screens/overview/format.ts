import type { Tone } from "../../design/primitives";

// How Home words a run's state: always a word, never a colour alone.

const RUN_STATE: Record<string, { label: string; tone: Tone }> = {
  succeeded: { label: "Done", tone: "success" },
  running: { label: "Running", tone: "info" },
  failed: { label: "Failed", tone: "danger" },
  cancelled: { label: "Cancelled", tone: "muted" },
  queued: { label: "Queued", tone: "muted" },
};

export function runState(state: string): { label: string; tone: Tone } {
  return RUN_STATE[state] ?? { label: state, tone: "default" };
}
