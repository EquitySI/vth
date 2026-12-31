import type { ErrorView, IsoTime } from "./common";

// The data of Runs (Spec 16 section 18.8, S-08) and Run detail (18.9, S-09), with the book view of
// Spec 10 section 13.6. Field names and types are the schemas' (`vt.runs.list.v1`, `vt.runs.show.v1`,
// `vt.runs.series.v1`, `vt.runs.steps.v1`; the real output is in Spec 30 section 6.10.3 and 6.10.4).
// Metrics are numbers as the CLI sends them; a metric that cannot be computed is null, never 0.
//
// Every row of `runs list` and `runs show` carries the seven keys of the metrics line (Spec 16 section 17.5):
// `total_return`, `sharpe_ratio`, `max_drawdown`, `fee_rate`, `turnover`, `win_rate`, `round_trips`. The design
// reads the same keys in a book's metrics, each leg's, and each optimization step's `train_metrics` and
// `test_metrics`.

export type RunState = "running" | "succeeded" | "failed" | "cancelled";
// A paper session is not a stored run: with the paper kind the list draws the session `paper status` holds.
export type RunKind = "backtest" | "optimization" | "paper";

export type MetricValue = number | string | boolean | null;

/** The seven keys of the metrics line (Spec 16 section 17.5), where a result carries only them. */
export type MetricsLine = {
  total_return: number | null;
  sharpe_ratio: number | null;
  max_drawdown: number | null;
  fee_rate: number | null;
  turnover: number | null;
  win_rate: number | null;
  round_trips: number | null;
};

export interface RunEvent {
  t: IsoTime;
  kind: string;
  detail: Record<string, unknown>;
}

export interface Run {
  /** `r_` and eight hex digits. */
  id: string;
  kind: RunKind;
  alpha: string;
  source_hash: string | null;
  dataset: string;
  profile: string;
  state: RunState;
  created: IsoTime;
  duration_ms: number | null;
  /** Why a failed run failed, in the engine's words. */
  error: string | null;
  dataset_fingerprint: string | null;
  request: Record<string, unknown>;
  metrics: Record<string, MetricValue> | null;
  diagnostics: Record<string, unknown> | null;
  // Spec 30 types `events` as unknown[]; the design reads the shape of Spec 10 section 13.6 events
  // ({t, kind, detail}) and, for a running run, the events so far (Spec 16 section 7.1).
  events: RunEvent[] | null;
  // GAP: a running row needs a progress and the spec's Run has none. The design reads 0 to 100, like
  // JobRow.progress, from `runs list` and `runs show` while state is "running"; null otherwise.
  progress: number | null;
  // GAP: a list row must say it is a book run. Spec 10 section 13.6 only says the run is "stored with
  // `book` set". The design reads the book's name and leg count here; a book run's `alpha`, `dataset`
  // and `profile` hold the book name and the legs' datasets and profiles joined with " + ".
  book: { name: string; legs: number } | null;
  /** The worker a main sent the run to and the job that brought it back (`runs show`'s `ran_on`); left out or
   * null for a run the main ran itself. */
  ran_on?: RanOn | null | undefined;
  /** Whether the zone of the period's end is known (`runs show`'s `end_zone`); null or left out when there is
   * nothing to say. */
  end_zone?: "known" | "unknown" | null | undefined;
}

export interface RanOn {
  worker_id: string;
  /** The worker's name, or its id when the main no longer holds it. */
  name: string;
  job_id: string;
}

export interface RunsPage {
  total: number;
  page: number;
  page_size: number;
  items: Run[];
}

export interface RunsFilters {
  alpha: string | null;
  dataset: string | null;
  profile: string | null;
  kind: RunKind | null;
  state: RunState | null;
  // GAP: the spec's argv of `runs list` has no id filter; "search by id" needs `--query` (a prefix or a
  // part of the id, or of the alpha name).
  query: string | null;
}

export interface RunsSort {
  key: string;
  asc: boolean;
}

export interface RunsQuery {
  page: number;
  page_size: number;
  filters: RunsFilters;
  sort: RunsSort;
}

/** What the list screen holds (Spec 16 section 18.8). */
export interface RunsView {
  page: RunsPage;
  filters: RunsFilters;
  sort: RunsSort;
  /** The names the alpha filter offers (`alphas list`). */
  alphas: string[];
}

export interface SeriesPoint {
  t: IsoTime;
  v: number;
  // GAP: a thinned series says what a point stands for (Spec 16 section 17.4: the bucket's first and last
  // time and "N bars"), and `vt.runs.series.v1` has no field for it. The design reads `t` as the first time,
  // and these two where a point stands for more than one bar.
  t_last?: IsoTime | undefined;
  bars?: number | undefined;
}

export interface TradeRow {
  datetime: IsoTime;
  symbol: string;
  side: "BUY" | "SELL";
  qty: number;
  price: number;
  value: number;
  fee: number;
  /** Null for an opening fill. */
  pnl: number | null;
  reason: string;
  fill_id: string;
}

export interface TradesPage {
  total: number;
  page: number;
  page_size: number;
  rows: TradeRow[];
}

export interface Step {
  index: number;
  params: Record<string, unknown>;
  train: number | null;
  train_metrics: Record<string, number | null>;
  /** Null, with no test columns drawn, when the split is off. */
  test: number | null;
  test_metrics: Record<string, number | null> | null;
  trades: number | null;
  eligible: boolean;
  rank: number | null;
}

export interface StepsPage {
  total: number;
  page: number;
  page_size: number;
  objective: string;
  steps: Step[];
}

export interface BookEvent {
  t: IsoTime;
  kind: string;
  detail: Record<string, unknown>;
}

export interface BookLeg {
  id: string;
  profile: string;
  profile_hash: string;
  kind: "spot" | "stock" | "future";
  currency: string;
  // `runs show` can answer a null dataset and a null figure of the hedge ratio (`$defs/book_leg` of `vt.runs.show.v1`);
  // the screen shows them as a dash, never as 0.
  dataset: string | null;
  dataset_fingerprint: string | null;
  alpha: string | null;
  params: Record<string, unknown> | null;
  hedge: { leg: string; ratio: number; symbol: string } | null;
  weight: number;
  days: number;
  fills: number;
  metrics: Record<string, number | null>;
  rejections: Record<string, number>;
  events: BookEvent[];
  hedge_ratio: { target: number | null; mean: number | null; min: number | null; max: number | null } | null;
}

/** Spec 10 section 13.6, as `runs show` returns it. */
export interface BookResult {
  currency: string;
  common_days: number;
  days_per_year: number;
  metrics: Record<string, number | null>;
  events: BookEvent[];
  legs: BookLeg[];
  assumptions: string[];
}

export interface BookRunView {
  book: BookResult;
  /** The series of each leg (`runs series --leg`); a leg whose series failed has no entry here. */
  leg_equity: Record<string, SeriesPoint[]>;
  // GAP: Spec 16 section 18.9 says a failed leg series "shows its error in its own card" and gives
  // the error no field. The design reads it here, by leg id.
  leg_errors: Record<string, Pick<ErrorView, "code" | "message">>;
}

/** What the detail screen holds (Spec 16 section 18.9). */
export interface RunDetailView {
  run: Run;
  /** Null for an optimization (it has no equity table) and while the run has none yet. */
  equity: SeriesPoint[] | null;
  drawdown: SeriesPoint[] | null;
  // GAP: the value under the pointer names its currency (Spec 16 section 17.4) and `runs show` has none; it
  // is the profile's. Null for a book, which has its own.
  currency?: string | null | undefined;
  /** How many bars the run had, and how many points the chart got (`--max-points 600`). */
  bars: number | null;
  steps: StepsPage | null;
  trades: TradesPage | null;
  book: BookRunView | null;
  // GAP: the assumptions block of Spec 10 section 6.1 is in the text summary and "the JSON", but not
  // in `diagnostics`' key list. The design reads it as lines of text.
  assumptions: string[];
}

/** One message of the live feed the list and the detail follow (Spec 16 section 18.8: a running row
 * refreshes every 10 s; a new run appears). */
export type RunsEvent =
  | { type: "created"; run: Run }
  | { type: "progress"; id: string; progress: number }
  | { type: "finished"; run: Run };

export interface RunsApi {
  list(query: RunsQuery, signal?: AbortSignal): Promise<RunsPage>;
  alphas(signal?: AbortSignal): Promise<string[]>;
  /** Delete runs after the person confirmed. */
  remove(ids: string[], signal?: AbortSignal): Promise<{ removed: string[] }>;
  /** Live changes to the list; returns the function that stops them. */
  subscribe(onEvent: (event: RunsEvent) => void): () => void;

  show(id: string, signal?: AbortSignal): Promise<RunDetailView>;
  trades(id: string, page: number, signal?: AbortSignal): Promise<TradesPage>;
  /** The series of one leg of a book run again, after it failed. */
  legSeries(id: string, leg: string, signal?: AbortSignal): Promise<SeriesPoint[]>;
}
