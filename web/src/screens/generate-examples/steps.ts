import { EXAMPLE_STEPS, type ExamplesStep } from "../../design/contract/overview";
import type { StepState } from "../../design/primitives";

// The 15 steps of Generate examples as a checklist (Spec 18 section 8.2). The stream names a step when it
// starts, so the steps not reported yet are drawn from the fixed list as waiting.

export interface StepRow {
  index: number;
  label: string;
  state: StepState;
  error: { code: string; message: string } | null;
}

const STATE: Record<ExamplesStep["state"], StepState> = { running: "running", ok: "done", failed: "failed", skipped: "skipped" };

export function stepRows(steps: readonly ExamplesStep[], total = EXAMPLE_STEPS.length): StepRow[] {
  return Array.from({ length: total }, (_, at) => {
    const index = at + 1;
    const reported = steps.find((step) => step.index === index);
    return {
      index,
      label: reported?.label ?? EXAMPLE_STEPS[at] ?? `step ${index}`,
      state: reported ? STATE[reported.state] : "waiting",
      error: reported?.error ?? null,
    };
  });
}

export interface Progress {
  total: number;
  done: number;
  failed: number;
  skipped: number;
  /** The step that runs now, if one does. */
  current: StepRow | null;
  /** 0 to 1: the steps that have ended. */
  share: number;
}

export function progressOf(steps: readonly ExamplesStep[], total = EXAMPLE_STEPS.length): Progress {
  const rows = stepRows(steps, total);
  const count = (state: StepState) => rows.filter((row) => row.state === state).length;
  const done = count("done");
  const failed = count("failed");
  const skipped = count("skipped");
  return {
    total,
    done,
    failed,
    skipped,
    current: rows.find((row) => row.state === "running") ?? null,
    share: total === 0 ? 0 : (done + failed + skipped) / total,
  };
}
