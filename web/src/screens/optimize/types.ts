import type { IsoTime } from "../../design/contract/common";
import type { OptimizeState, Split } from "../../design/contract/optimize";

// The data of the Optimize list (/research/optimize) and of the trials of one optimization (/research/optimize/:id), as
// the design draws them. Sources: `runs list --kind optimization` with the Research period, and `runs steps --sort rank`
// with the trial id `<run>#<index>` and the run that keeps a curve.

/** The figures of a trial or of a best trial, by metric key (`total_return`, `sharpe_ratio`, ...). */
export type TrialMetrics = Record<string, number | null>;

export type TrialStatus = "done" | "few-trades" | "failed";

/** One combination of the grid, tried. */
export interface Trial {
  /** `<run>#<index>`. */
  id: string;
  run: string;
  index: number;
  params: Record<string, unknown>;
  train: TrialMetrics;
  /** Null when the split is off. */
  test: TrialMetrics | null;
  /** The objective on each side: what the rank is made of. */
  objective: { train: number | null; test: number | null };
  /** The place among the trials that had enough trades, by the train objective. */
  rank: number | null;
  status: TrialStatus;
  /** Why the trial failed, in the engine's words. */
  error: string | null;
  /** The run that keeps the curve of this trial (the best 5 keep one), null for the others. */
  curve_run: string | null;
}

/** One row of the list of optimizations. */
export interface OptimizeRunRow {
  id: string;
  alpha: string;
  started: IsoTime;
  state: OptimizeState;
  objective: string;
  profile: string;
  dataset: string;
  /** The size of the grid: how many trials the run makes; null while it is not known. */
  trials: number | null;
  /** How many trials a running one has finished; null when that is not known, or once it has ended. */
  done: number | null;
  split: Split;
  best_params: Record<string, unknown> | null;
  /** The objective of the best trial on each side, as the run stores it. */
  best_objective: { train: number | null; test: number | null };
  /** The figures of the best trial; null until they are read, or while none is ranked. */
  best_train: TrialMetrics | null;
  best_test: TrialMetrics | null;
  duration_ms: number | null;
  error: string | null;
}

export interface OptimizeListSort {
  key: string;
  asc: boolean;
}

export interface OptimizeListQuery {
  alpha: string | null;
  query: string | null;
  sort: OptimizeListSort;
  page: number;
  page_size: number;
}

export interface OptimizeListPage {
  total: number;
  page: number;
  page_size: number;
  items: OptimizeRunRow[];
  /** The alphas that have an optimization in the period, for the filter. */
  alphas: string[];
  /** How many optimizations the store holds in all, when the period has none; null otherwise. */
  store_total: number | null;
}

export interface OptimizeListApi {
  /** The optimizations of the period, filtered, sorted and paged, with the figures of each row's best trial. */
  list(query: OptimizeListQuery, signal?: AbortSignal): Promise<OptimizeListPage>;
  /** Every alpha that can be optimized, for "New optimize". */
  alphas(signal?: AbortSignal): Promise<string[]>;
}
