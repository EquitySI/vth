import { compareRuns, getRun, runsList } from "../../api/runs";
import type { CompareApi, CompareCandidate, CompareCurve, CompareRun, CompareView } from "../../design/contract/compare";
import type { SeriesPoint } from "../../design/contract/runs";
import { guard, runOf } from "../runs/client";
import { canCompare } from "../runs/runsModel";

// The design's `CompareApi` over `runs compare ID ID ... --max-points N` (Spec 16 section 18.10) and `runs list`. The
// command fails as a whole when one id does not exist, so each run is read first and the ones that are gone are named
// in `missing`; the others are compared. The curves are the engine's equity, rebased so that each starts at 1: the
// metrics are the ones `runs compare` answers, and nothing is computed from them.

/** The runs Add run offers: the newest finished backtests. */
export const CANDIDATES = 50;

type Column = (string | number | null)[];

/** One run's equity from `runs compare`'s shared time axis, rebased so that its first value is 1. */
export function curveOf(times: Column, values: Column, id: string): CompareCurve {
  const points: SeriesPoint[] = [];
  let first: number | null = null;
  times.forEach((time, index) => {
    const value = values[index];
    if (typeof time !== "string" || typeof value !== "number") {
      return;
    }
    first ??= value;
    if (first !== 0) {
      points.push({ t: time, v: value / first });
    }
  });
  return { id, points };
}

/** What `compare` answers here: the design's view, and the runs that are optimizations (they have no equity curve, so
 * they are left out of `runs compare` and named, never drawn as an empty line). */
export interface CompareViewWithKinds extends CompareView {
  optimizations: string[];
}

export interface AppCompareApi extends CompareApi {
  compare: (ids: readonly string[], maxPoints: number, signal?: AbortSignal) => Promise<CompareViewWithKinds>;
}

export function createCompareApi(): AppCompareApi {
  return {
    compare: (ids, maxPoints, signal) =>
      guard(async (): Promise<CompareViewWithKinds> => {
        signal?.throwIfAborted();
        const read = await Promise.allSettled(ids.map((id) => getRun(id)));
        const found: { id: string; run: Awaited<ReturnType<typeof getRun>> }[] = [];
        const missing: string[] = [];
        const optimizations: string[] = [];
        read.forEach((result, index) => {
          const id = ids[index] ?? "";
          if (result.status === "fulfilled") {
            if (result.value.kind === "optimization") {
              optimizations.push(id);
            } else {
              found.push({ id, run: result.value });
            }
          } else if (result.reason instanceof Error && /was not found/.test(result.reason.message)) {
            missing.push(id);
          } else {
            throw result.reason;
          }
        });
        if (found.length < 2) {
          return { runs: [], curves: [], missing, optimizations };
        }
        const answer = await compareRuns(
          found.map((entry) => entry.id),
          maxPoints,
        );
        signal?.throwIfAborted();
        const times = (answer.equity.datetime ?? []) as Column;
        const runs = found.map(({ id, run }): CompareRun => {
          const row = runOf({ ...run, metrics: answer.metrics[id] ?? run.metrics });
          return { id, alpha: row.alpha, metrics: (answer.metrics[id] ?? {}) as Record<string, number | null>, dataset: row.dataset, profile: row.profile };
        });
        return { runs, curves: found.map(({ id }) => curveOf(times, (answer.equity[id] ?? []) as Column, id)), missing, optimizations };
      }, "runs compare"),

    candidates: (signal) =>
      guard(async (): Promise<CompareCandidate[]> => {
        signal?.throwIfAborted();
        const out = await runsList({ state: "succeeded", kind: "backtest", page_size: CANDIDATES });
        return out.runs
          .map(runOf)
          .filter(canCompare)
          .map(({ id, alpha, created, dataset, profile, metrics }) => ({ id, alpha, created, dataset, profile, metrics }));
      }, "runs list"),
  };
}
