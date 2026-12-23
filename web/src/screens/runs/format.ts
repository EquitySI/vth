import type { MetricValue, Run, RunKind, RunState } from "../../design/contract/runs";
import type { Tone } from "../../design/primitives";
import { formatPercent } from "../shared/format";

// The words and tones of a run, shared by the list and the detail. A state is always a word, never a
// color alone.

export const STATE_WORD: Record<RunState, string> = {
  running: "Running",
  succeeded: "Succeeded",
  failed: "Failed",
  cancelled: "Cancelled",
};

export const STATE_TONE: Record<RunState, Tone> = {
  running: "info",
  succeeded: "success",
  failed: "danger",
  cancelled: "muted",
};

export const KIND_WORD: Record<RunKind, string> = { backtest: "Backtest", optimization: "Optimization", paper: "Paper" };

/** A number of the metrics, or null: the CLI sends a metric that cannot be computed as null. */
export function metricOf(run: Pick<Run, "metrics">, key: string): number | null {
  const value: MetricValue | undefined = run.metrics?.[key];
  return typeof value === "number" ? value : null;
}

/** Green for a gain, red for a loss, plain for zero and for no value. The sign is in the text too. */
export function signTone(value: number | null): Tone {
  if (value === null || value === 0) {
    return "default";
  }
  return value > 0 ? "success" : "danger";
}

export function formatReturn(value: number | null): string {
  return formatPercent(value, { sign: true });
}

export type RunsMark = "new" | "updated";

export const MARK_WORD: Record<RunsMark, string> = { new: "New", updated: "Updated" };

/** Why a run cannot be picked for Compare. Compare draws finished backtests: the same rule as its Add run list. */
export type CompareBlock = "running" | "failed" | "cancelled" | "optimization" | "paper" | "book" | "no-result";

/** The reason in words: the card says it, the colour never does. */
export const BLOCK_WORD: Record<CompareBlock, string> = {
  running: "Running: pick it when it finishes",
  failed: "Failed: nothing to compare",
  cancelled: "Cancelled: nothing to compare",
  optimization: "Optimization: Compare takes backtests",
  paper: "Paper: Compare takes backtests",
  book: "Book run: Compare takes single backtests",
  "no-result": "No result: nothing to compare",
};

/** The card of a run that cannot be picked because the limit is reached. */
export const LIMIT_WORD = "Limit reached: remove a run to pick this";
