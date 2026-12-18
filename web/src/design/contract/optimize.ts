import type { IsoTime } from "./common";
import type { StepsPage } from "./runs";

// The data of Optimize (Spec 16 section 18.11, S-11, PC only): the form that starts an optimization at
// /optimize and one optimization at /optimize/:id. Sources: `optimize preview` (`vt.optimize.preview.v1`, the
// combination count), the streamed `optimize` (`vt.optimize.v1`), then `runs show` and `runs steps` of the
// result (Spec 12 sections 2 to 4, Spec 26 section 7.2). The form's choices come from `alphas library`,
// `profiles list` and `metrics list`, which the screen calls together. The data is the alpha's own.

export type OptimizeState = "running" | "succeeded" | "failed" | "cancelled";

/** How a parameter is searched: one value, a list of values, or an inclusive range with a step. */
export type GridMode = "fixed" | "list" | "range";
export type SplitMode = "fraction" | "date" | "off";
export type ParamType = "int" | "float" | "bool" | "str";

/** One row of the grid. A range holds [from, to, step]; a list its values; a fixed value one entry. */
export interface GridParam {
  param: string;
  mode: GridMode;
  values: unknown[];
}

export interface Split {
  mode: SplitMode;
  /** A fraction of the bars, or a date, or null when the split is off. */
  value: string | number | null;
  // Spec 16 section 18.11 gives `{mode: "fraction", value: 0.7}` and Spec 12 section 3 the flag
  // `test_frac` (default 0.3). The design reads the value as the share the search uses (0.7); the client
  // sends test_frac = 1 - value.
}

export interface AlphaParam {
  name: string;
  type: ParamType;
  default: unknown;
  choices: unknown[] | null;
}

/** The data chosen when the alpha was created: its datasets, how many symbols, and the days they all hold. */
export interface AlphaData {
  datasets: string[];
  symbols: number;
  start: string;
  end: string;
}

export interface OptimizeAlpha {
  name: string;
  description: string;
  params: AlphaParam[];
  // GAP: `alphas library` says nothing about an alpha's data. The form shows it read only.
  data: AlphaData;
}

/** What the form offers: the alphas with their parameters and data, the profiles and the objectives. */
export interface OptimizeOptions {
  alphas: OptimizeAlpha[];
  profiles: string[];
  /** Every metric key can be an objective; larger is better for all of them (Spec 12 section 4). */
  objectives: { key: string; description: string }[];
}

/** What the form sends (`optimize preview` and `optimize`): the experiment of Spec 12 section 2.4. */
export interface OptimizeRequest {
  alpha: string;
  // GAP: the days to search, inside the alpha's data. No dataset is sent: the alpha has its own.
  start: string;
  end: string;
  profile: string;
  objective: string;
  grid: GridParam[];
  constraint: string | null;
  min_trades: number;
  split: Split;
  /** The most combinations the run may try (default 5,000). */
  max_combos: number;
  jobs: number;
}

/** `vt.optimize.preview.v1`. A grid that is refused rejects with CONFIG_ERROR and its text instead. */
export interface OptimizePreview {
  combinations: number;
  max_combos: number;
}

/** The overfitting indicators of Spec 12 section 3.1, as `runs show` returns them in the metrics. */
export interface OverfitSummary {
  objective: string;
  combinations: number;
  // GAP: the CLI's ranking header says "60 combinations, 52 eligible" (Spec 12 section 6) but the stored
  // metrics hold only `combinations`. The design reads how many steps were eligible.
  eligible: number;
  best_train: number | null;
  best_test: number | null;
  rank_correlation: number | null;
  test_percentile_of_best: number | null;
  split_time: IsoTime | null;
  in_sample_only: boolean;
  /** Shown when rank_correlation < 0.2 or best_test < 0.5 * best_train. */
  warning: string | null;
}

export interface OptimizeProgress {
  done: number;
  total: number;
  /** The parameters of the best step so far. */
  best: Record<string, unknown> | null;
  // GAP: Spec 16's progress holds only the best parameters. The `optimize` events carry the step summary,
  // so the design also reads the objective value of that best step.
  best_value: number | null;
}

/** What the optimization screen holds (Spec 16 section 18.11). */
export interface OptimizeView {
  // The id and `state` are the run's (`runs show`, a source of Spec 16 section 18.11).
  id: string;
  state: OptimizeState;
  alpha: string;
  /** The alpha's datasets as the run stores them, joined with " + ". */
  dataset: string;
  // GAP: the days the search used.
  start: string;
  end: string;
  profile: string;
  objective: string;
  grid: GridParam[];
  constraint: string | null;
  // GAP: the minimum trades of the request is not in the spec's view; it is in the stored request. The same
  // holds for max_combos and jobs: Start again fills those two with their defaults (5,000 and 1).
  min_trades: number;
  split: Split;
  combinations: number | null;
  /** When the run started: the elapsed time of a running one counts from here. */
  started: IsoTime;
  duration_ms: number | null;
  /** Why a failed optimization failed, in the engine's words. */
  error: string | null;
  progress: OptimizeProgress | null;
  result: { run_id: string; best_params: Record<string, unknown> | null } | null;
  summary: OverfitSummary | null;
  /** The ranking, 25 steps a page, best first; null while the run has none (`runs steps`). */
  steps: StepsPage | null;
}

/** Live changes of one running optimization (the streamed `optimize` events). */
export type OptimizeEvent =
  | { type: "progress"; id: string; progress: OptimizeProgress }
  | { type: "finished"; id: string }
  | { type: "failed"; id: string; message: string }
  | { type: "cancelled"; id: string };

export interface OptimizePlace {
  on: readonly string[];
  onNotice: (text: string) => void;
}

export interface OptimizeApi {
  options(signal?: AbortSignal): Promise<OptimizeOptions>;
  /** The number of combinations the grid and the constraint leave; rejects when they are refused. */
  preview(request: OptimizeRequest, signal?: AbortSignal): Promise<OptimizePreview>;
  /** Start the optimization; the answer is the id of its run. `place` is "Run on": the `--on` words and the notices of
   * the command (the main's "placement:" line). */
  start(request: OptimizeRequest, signal?: AbortSignal, place?: OptimizePlace): Promise<{ id: string }>;
  show(id: string, signal?: AbortSignal): Promise<OptimizeView>;
  /** One more page of the ranking. */
  steps(id: string, page: number, signal?: AbortSignal): Promise<StepsPage>;
  /** Stop a running optimization; its partial work is not kept. */
  cancel(id: string, signal?: AbortSignal): Promise<{ id: string }>;
  /** Live changes of this optimization; returns the function that stops them. */
  subscribe(id: string, onEvent: (event: OptimizeEvent) => void): () => void;
}
