import type { IsoTime } from "./common";
import type { JobRow } from "./workspace";
import type { RecentRun, ResearchPulse } from "./overview";
import type { ProfileKind } from "./profiles";

// The data of the Research summary (`/research`): what the research holds and what it is doing, in six sources that
// load and fail on their own. Every figure is counted from the lists the other Research views show (alphas, strategies,
// runs, jobs, datasets, profiles), so a number here is the one a click on it finds. No new command: each source is the
// head of an existing list.

/** The metrics line of a run, as `runs list` carries it (Spec 16 section 17.5). */
export interface BestAlpha {
  name: string;
  /** The run the metrics are from. */
  run: string;
  sharpe_ratio: number;
  total_return: number | null;
  max_drawdown: number | null;
  fee_rate: number | null;
  turnover: number | null;
  win_rate: number | null;
  /** The equity of that run, thinned to at most 60 values, oldest first. */
  equity: number[];
}

/** `alphas library`: the counts and the top five by best Sharpe. */
export interface ResearchAlphas {
  total: number;
  /** Alphas with at least one successful backtest. */
  with_backtest: number;
  best: BestAlpha[];
}

/** Where a strategy runs: a paper session, a sandbox account or a live account; nowhere is a draft. */
export type StrategyPlace = "live" | "sandbox" | "paper" | "draft";

export interface StrategyLine {
  name: string;
  /** The newest version. */
  version: number;
  place: StrategyPlace;
  /** The accounts and sessions it runs on, written out: "binance:main", "p_7c3e91d2". Empty for a draft. */
  where: string[];
  /** The newest version is past its refit date. */
  due: boolean;
}

export interface ResearchStrategies {
  total: number;
  live: number;
  draft: number;
  rows: StrategyLine[];
}

/** `runs list` of the week and its first rows. */
export interface ResearchRuns {
  /** Every run the store holds. */
  total: number;
  /** The runs inside the period (the name is from the first design, when the period was always the last 7 days). */
  week: ResearchPulse["week"];
  latest: RecentRun[];
  /** Alphas that ran at least once inside the period. */
  alphas_ran: number;
  /** One entry per day of the period (at most 180), oldest first; days with no run are 0. */
  days: RunsDay[];
}

/** An optimization or a backtest that runs or waits. */
export type QueueRow = Pick<JobRow, "id" | "kind" | "label" | "state" | "progress" | "started" | "link">;

export interface DataCoverage {
  id: string;
  interval: "1m" | "1d";
  symbols: number;
  /** The span the file covers, as a share of the span of all the datasets (0 to 1), for the bar. */
  from: number;
  to: number;
  start: IsoTime | null;
  /** The newest bar; null for a dataset not downloaded. */
  last_bar: IsoTime | null;
  state: "downloaded" | "downloading" | "failed";
  /** Old, or the last download failed: listed in the strip. */
  stale: boolean;
}

export interface ResearchData {
  /** Datasets that hold bars. */
  total: number;
  stale: number;
  rows: DataCoverage[];
}

export interface ProfileUse {
  id: string;
  kind: ProfileKind;
  /** Runs of the store that used it. */
  runs: number;
  /** Strategies that use it. */
  strategies: number;
}

/** The ranges the period filter offers (`?period=` of the Research pages). */
export type QuickPeriod = "7d" | "30d" | "90d" | "180d" | "all";

/** The time filter of the Research pages: a quick range back from now, or two days (`YYYY-MM-DD`, both included, UTC).
 * It filters runs by when they ran; a metric is the latest run inside it. The app has no metric over the period itself. */
export type Period = { kind: "quick"; id: QuickPeriod } | { kind: "custom"; from: string; to: string };

/** A day of the Runs per day chart: runs that started that day (UTC `YYYY-MM-DD`), and how many of them failed. */
export interface RunsDay {
  day: string;
  runs: number;
  failed: number;
}

export type ResearchEvent =
  | { type: "run_finished"; run: RecentRun; pulse: ResearchPulse }
  | { type: "job"; job: QueueRow };

export interface ResearchHomeApi {
  /** `period`: each alpha is drawn with its latest run inside it; an alpha with no run inside it is left out of `best`. */
  alphas(period: Period, signal?: AbortSignal): Promise<ResearchAlphas>;
  strategies(signal?: AbortSignal): Promise<ResearchStrategies>;
  runs(period: Period, signal?: AbortSignal): Promise<ResearchRuns>;
  queue(signal?: AbortSignal): Promise<QueueRow[]>;
  data(signal?: AbortSignal): Promise<ResearchData>;
  profiles(signal?: AbortSignal): Promise<ProfileUse[]>;
  subscribe(onEvent: (event: ResearchEvent) => void): () => void;
}
