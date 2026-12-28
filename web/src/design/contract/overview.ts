import type { ErrorView, IsoTime } from "./common";

// The data of the Overview and Home (Spec 16 section 18.3, S-03), of Generate examples (18.32, S-35;
// Spec 18 section 8) and of the Book backtest form (18.33, S-36; Spec 10 section 13). Field names and
// types are the schemas'. Where the design needs a field the schemas lack, it is marked GAP: and listed
// in the design PR as a gap of the data contract.
//
// Home as the PC builds it (D-128, Spec 16 section 13.4): `counts` holds only `alphas`, `runs` and `datasets`
// (`alphas_with_runs` and `bars` are rejected), `paper` has no `curve` and Home lists no venues. The alerts figure
// and the Halt parts come with their own packages (NEXT-36, NEXT-34).

// ---------------------------------------------------------------------------------------------
// Overview and Home (S-03)
// ---------------------------------------------------------------------------------------------

/** Read only to tell a new home; Home does not show them. */
export interface OverviewCounts {
  alphas: number;
  runs: number;
  datasets: number;
}

export interface RecentRun {
  id: string;
  kind: "backtest" | "optimization";
  alpha: string;
  state: string;
  created: IsoTime;
  total_return: number | null;
  sharpe_ratio: number | null;
  /** The rest of the metrics line, as `runs list` carries it for every row (Spec 16 section 17.5). */
  max_drawdown: number | null;
  fee_rate: number | null;
  turnover: number | null;
  win_rate: number | null;
  round_trips: number | null;
}

export interface PaperSummary {
  state: "none" | "running" | "paused" | "stopped";
  session_id: string | null;
  equity: number | null;
  drawdown: number | null;
  last_bar: IsoTime | null;
  /** `session.alpha` of `paper status`. */
  alpha: string | null;
  /** The equity of the newest bars, oldest first; left out where no line is drawn. */
  curve?: readonly (number | null)[] | undefined;
}

export interface LiveAccount {
  key: string;
  environment: "SANDBOX" | "LIVE";
  status: "needs_auth" | "ready" | "halted" | "live" | "unavailable";
}

/** The whole answer of Spec 16 section 18.3 for the PC: the figures, the live accounts and the latest runs. The screen
 * loads it as one source per card, so one slow or failed source never empties the others. The jobs are the shell's
 * (section 18.1). */
export interface OverviewView {
  counts: OverviewCounts;
  recent_runs: RecentRun[];
  paper: PaperSummary;
  live: LiveAccount[];
}

/** The jobs the shell holds, counted. */
export interface JobCounts {
  running: number;
  queued: number;
}

export interface OverviewApi {
  /** `alphas library`, `data list` and the `total` of `runs list`: only to tell a home with nothing in it. */
  counts(signal?: AbortSignal): Promise<OverviewCounts>;
  /** `runs list --page-size 5`. */
  recentRuns(signal?: AbortSignal): Promise<RecentRun[]>;
  /** `paper status`: no session is `none`, not a failure. */
  paper(signal?: AbortSignal): Promise<PaperSummary>;
  /** `connectors accounts`. */
  live(signal?: AbortSignal): Promise<LiveAccount[]>;
  /** The shell's jobs, counted. */
  jobs(signal?: AbortSignal): Promise<JobCounts>;
  examples: ExamplesApi;
}

// ---------------------------------------------------------------------------------------------
// Generate examples (S-35)
// ---------------------------------------------------------------------------------------------

export type ExamplesPhase = "offer" | "confirm" | "running" | "done" | "partial" | "error";

export interface ExamplesStep {
  index: number;
  total: number;
  label: string;
  state: "running" | "ok" | "failed" | "skipped";
  error: { code: string; message: string } | null;
}

export interface ExamplesCreated {
  alphas: string[];
  datasets: string[];
  runs: string[];
  optimizations: string[];
  departments: string[];
  bots: string[];
}

export interface ExamplesView {
  phase: ExamplesPhase;
  status: {
    generated: boolean;
    at: IsoTime | null;
    done: number;
    failed: number;
    running: boolean;
    /** `vt.examples.status.v1` has it, Spec 16's type leaves it out: the guide's path in the home. */
    guide: string | null;
  } | null;
  /** The steps reported so far; the ones not reported yet are waiting. */
  steps: ExamplesStep[];
  created: ExamplesCreated | null;
  /** The command could not start. */
  error: ErrorView | null;
  // GAP: the running job, for "the job is under Jobs" and the link of EXAMPLES_BUSY; neither
  // `examples status` nor the error carries a job id.
  job: { id: string; label: string } | null;
}

export interface ExamplesResult {
  already: boolean;
  started: IsoTime;
  finished: IsoTime;
  done: number;
  failed: number;
  skipped: number;
  steps: { index: number; label: string; state: "ok" | "failed" | "skipped"; error: { code: string; message: string } | null }[];
  created: ExamplesCreated;
  guide: string;
}

export interface ExamplesApi {
  /** `examples status`. GAP: its answer has no per-step results, so after a reload `partial` could not
   * list the failed steps; the design assumes `steps` of the last run come with it. */
  status(signal?: AbortSignal): Promise<ExamplesView>;
  /** `examples generate`, streamed: `onStep` gets each `vt.examples.step.v1` line, the promise the result.
   * It rejects with EXAMPLES_BUSY when a generate runs already. */
  generate(options: {
    force: boolean;
    /** The command has begun: the first step arrived, or it answered at once. */
    onStart: () => void;
    onStep: (step: ExamplesStep) => void;
    /** Asks the job to stop. */
    signal?: AbortSignal;
  }): Promise<ExamplesResult>;
}

/** The 15 steps of Spec 18 section 8.2, in order, as `vth examples generate` words them. The stream names a step only when it starts, so the
 * screen draws the waiting ones from this list. */
export const EXAMPLE_STEPS: readonly string[] = [
  "copy the demo alphas",
  "download the simulated dataset example_sim",
  "backtest demo_momentum",
  "backtest demo_reversion",
  "backtest demo_trend",
  "backtest demo_blend",
  "compare demo_trend raw and risk-managed",
  "optimize demo_momentum, train and test",
  "optimize demo_reversion, walk-forward",
  "create the department research",
  "create the bot demo-researcher",
  "create the bot demo-backtester",
  "create the bot demo-risk",
  "backtest the example book example_hedged",
  "write the guide EXAMPLES.md",
];

// ---------------------------------------------------------------------------------------------
// Book backtest form (S-36)
// ---------------------------------------------------------------------------------------------

export interface BookProfileChoice {
  id: string;
  kind: "spot" | "stock" | "future";
  /** Empty for a profile that does not load. */
  currency: string;
  valid: boolean;
}

export interface BookDatasetChoice {
  id: string;
  symbols: number;
  interval: string;
  start: string;
  end: string;
  // GAP: the hedge leg picks one symbol of its dataset, so the picker needs their names. The choices of
  // Spec 16 section 18.33 give the count only; the names are `symbols` of a `data list` row (section 18.12).
  symbol_ids: string[];
}

export interface BookAlphaChoice {
  name: string;
  // The leg's parameters: `params` of the alpha's `alphas library` row (Spec 16 section 18.4).
  params: { name: string; type: "int" | "float" | "str" | "bool"; default: string }[];
}

export interface BookChoices {
  profiles: BookProfileChoice[];
  datasets: BookDatasetChoice[];
  alphas: BookAlphaChoice[];
}

export interface BookLeg {
  id: string;
  profile: string;
  dataset: string;
  alpha: string | null;
  params: Record<string, string | number | boolean>;
  hedge: { leg: string; ratio: number; symbol: string } | null;
  /** The leg's share of `initial_cash`, 0 to 1; the weights add up to 1. */
  weight: number;
  risk: { max_gross_leverage?: number; max_asset_weight?: number; max_portfolio_dd_pct?: number };
}

export interface BookConfig {
  name: string;
  currency: string;
  initial_cash: number;
  /** Daily bars only in version 1 (Spec 10 section 13.1): `--book-json` refuses a book with no `interval`. The form sends "1d". */
  interval: "1d";
  start: string;
  end: string;
  fill_at: "NEXT_OPEN" | "NEXT_CLOSE";
  legs: BookLeg[];
  risk: { max_net_exposure: number | null; max_gross_leverage: number | null; max_drawdown_pct: number | null };
}

export interface BookCheck {
  ok: boolean;
  problems: { field: string; message: string }[];
}

export interface BookFormView {
  choices: BookChoices;
  book: BookConfig;
  check: BookCheck | null;
}

export interface BookStarted {
  // GAP: the answer of `backtest --book-json` as a job is not specified; the form needs the job to follow
  // and the run whose tab opens (S-09).
  job_id: string;
  run_id: string;
}

export interface BookApi {
  /** `profiles list`, `data list` and `alphas library`, together. */
  choices(signal?: AbortSignal): Promise<BookChoices>;
  /** `backtest --book-json JSON --validate`: computes nothing. */
  check(book: BookConfig, signal?: AbortSignal): Promise<BookCheck>;
  /** `backtest --book-json JSON` as a job. */
  start(book: BookConfig, signal?: AbortSignal): Promise<BookStarted>;
}

/** The research of the week, for Home's Research pulse and the Research summary's strip. */
export interface ResearchPulse {
  /** The best Sharpe among the runs of the last 7 days; null when none succeeded. */
  best: { alpha: string; run: string; sharpe: number } | null;
  week: { runs: number; succeeded: number; failed: number; running: number };
  /** Datasets whose newest bar is old, or whose last download failed. */
  stale: { id: string; last_bar: IsoTime | null; reason: "old" | "failed" }[];
  datasets: number;
}
