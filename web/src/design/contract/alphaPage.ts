import type { ErrorView, IsoTime } from "./common";
import type { MetricMap } from "./alphas";
import type { SeriesPoint } from "./runs";

// The data of the alpha page (`/research/alphas/:name`): the header, the latest backtest with its three curves, and the
// runs of the alpha. The code, its problems and the backtest that streams stay the Studio's (contract/alphas.ts).

/** A run of an alpha. */
export type PageRunKind = "backtest" | "trial" | "paper";

export type PageRunState = "succeeded" | "running" | "failed" | "cancelled";

export interface PageRunRow {
  id: string;
  kind: PageRunKind;
  created: IsoTime;
  state: PageRunState;
  /** What the run was started with; a trial's are the ones the search tried. */
  params: Record<string, unknown>;
  /** The days the run covers, "2024-01-02". */
  from: string;
  to: string;
  profile: string;
  /** Null for a run with no result. */
  metrics: MetricMap | null;
}

/** The latest successful backtest: its metrics and three curves. */
export interface LatestRun {
  run_id: string;
  from: string;
  to: string;
  profile: string;
  bars: number;
  metrics: MetricMap;
  equity: SeriesPoint[];
  drawdown: SeriesPoint[];
  // GAP: the daily return is not served by the app (see RunDetailView.dailyReturn); the design marks it as an example.
  dailyReturn: SeriesPoint[];
}

/** The run that is running now, with the curves of the bars it has simulated. */
export interface LiveRun {
  run_id: string;
  percent: number;
  equity: SeriesPoint[];
  drawdown: SeriesPoint[];
  dailyReturn: SeriesPoint[];
}

export interface AlphaVersion {
  id: string;
  /** "v3". */
  label: string;
  saved: IsoTime;
  current: boolean;
}

export interface AlphaPageView {
  name: string;
  description: string;
  tags: string[];
  /** The version of the file on disk, as a short label: "v3". */
  version: string;
  versions: AlphaVersion[];
  // GAP: who owns the alpha is not in `alphas show`; the design reads one name.
  owner: string;
  currency: string;
  latest: LatestRun | null;
  /** The run that is running when the page opens. */
  live: LiveRun | null;
  /** The last run failed, and no later one succeeded. */
  failed: { run_id: string; error: ErrorView } | null;
  /** Newest first, at most 200. */
  runs: PageRunRow[];
  runs_total: number;
}

export interface AlphaPageApi {
  /** `alphas show`, `runs list --alpha` and `runs series`, together. */
  show(name: string, signal?: AbortSignal): Promise<AlphaPageView>;
  /** The curves of a running backtest as far as it has got. */
  live(name: string, runId: string, percent: number, signal?: AbortSignal): Promise<LiveRun>;
}
