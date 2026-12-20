import type { Run } from "../../design/contract/runs";
import { plural } from "../shared/format";
import { KIND_WORD, STATE_WORD, metricOf } from "./format";

// The words of the runs list that the PC's table and the app's cards share.

export const STATE_OPTIONS: { value: string; label: string }[] = [
  { value: "", label: "All statuses" },
  ...(["running", "succeeded", "failed", "cancelled"] as const).map((state) => ({ value: state, label: STATE_WORD[state] })),
];

export const KIND_OPTIONS: { value: string; label: string }[] = [
  { value: "", label: "All kinds" },
  ...(["backtest", "optimization"] as const).map((kind) => ({ value: kind, label: KIND_WORD[kind] })),
];

/** A row's metrics as the line reads them. An optimization is a search, not a result: its steps have the lines. */
export function lineOf(run: Run) {
  return run.kind === "optimization" ? null : run.metrics;
}

/** What kind of run it is. */
export function kindLine(run: Run): string {
  if (run.book) {
    return `Book of ${run.book.legs} legs`;
  }
  const combinations = metricOf(run, "combinations");
  return run.kind === "optimization" && combinations !== null
    ? `Optimization, ${plural(combinations, "step")}`
    : KIND_WORD[run.kind];
}
