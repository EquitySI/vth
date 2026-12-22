import type { Run } from "../../design/contract/runs";
import { plural } from "../shared/format";
import { KIND_WORD, STATE_WORD, metricOf } from "./format";

// The words of the runs list that the PC's table and the app's cards share.

export const STATE_OPTIONS: { value: string; label: string }[] = [
  { value: "", label: "All statuses" },
  ...(["running", "succeeded", "failed", "cancelled"] as const).map((state) => ({ value: state, label: STATE_WORD[state] })),
];

export const KIND_OPTIONS: { value: string; label: string; hint?: string }[] = [
  { value: "", label: "All kinds" },
  { value: "backtest", label: KIND_WORD.backtest },
  { value: "optimization", label: "Optimize trial" },
  // A paper session is not stored as a run: the list draws the one `paper status` holds.
  { value: "paper", label: KIND_WORD.paper, hint: "The session now" },
];

/** What a paper session is doing, in its own words: it is never Succeeded or Cancelled. */
const PAPER_WORD: Readonly<Record<string, string>> = { running: "Running", paused: "Paused", stopped: "Stopped" };

/** The state of a row in words. */
export function stateWord(run: Pick<Run, "kind" | "state" | "request">): string {
  return run.kind === "paper" ? (PAPER_WORD[String(run.request.control_state)] ?? "Stopped") : STATE_WORD[run.state];
}

/** The page a row opens: a run has its own; a paper session has none, so its strategy or its alpha. */
export function rowAddress(run: Pick<Run, "id" | "kind" | "alpha" | "request">): string {
  if (run.kind !== "paper") {
    return `/research/runs/${run.id}`;
  }
  const strategy = run.request.strategy;
  return typeof strategy === "string" ? `/research/strategies/${encodeURIComponent(strategy)}` : `/research/alphas/${encodeURIComponent(run.alpha)}`;
}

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
