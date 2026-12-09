import type { AlertsList, AlertsQuery } from "./alerts";
import type { ErrorView, IsoTime } from "./common";
import type { ShellView } from "./workspace";

// The data of the Overview and Home (Spec 16 section 18.3, S-03), of Generate examples (18.32, S-35;
// Spec 18 section 8) and of the Book backtest form (18.33, S-36; Spec 10 section 13). Field names and
// types are the schemas'. Where the design needs a field the schemas lack, it is marked GAP: and listed
// in the design PR as a gap of the data contract.

// ---------------------------------------------------------------------------------------------
// Overview and Home (S-03)
// ---------------------------------------------------------------------------------------------

export interface OverviewCounts {
  alphas: number;
  alphas_with_runs: number;
  runs: number;
  datasets: number;
  bars: number;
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
  /** The newest 60 rows of `paper table equity`, oldest first; null without a session. */
  curve: { t: IsoTime; v: number }[] | null;
}

export interface LiveAccount {
  key: string;
  environment: "SANDBOX" | "LIVE";
  status: "needs_auth" | "ready" | "halted" | "live";
}

/** The whole answer of Spec 16 section 18.3, as UX-01 cut it: the Home keeps the figures and the latest runs. The
 * screen loads it as one source per card, so one slow or failed source never empties the others. The jobs are the
 * status bar's (section 18.1). */
export interface OverviewView {
  /** Read only to tell a new store; Home does not show them. */
  counts: OverviewCounts;
  recent_runs: RecentRun[];
  paper: PaperSummary;
  live: LiveAccount[];
}

/** The server, its address and how the link is (Spec 30 section 6.10.2). Home no longer draws it: the app's banner
 * says when the link is down. */
export interface ConnectionInfo {
  server_name: string;
  host: string;
  state: "connected" | "reconnecting" | "unreachable";
  version: string | null;
  update: ShellView["update"];
}

/** A change the server pushes while the screen is open. The alerts are not one of them (D-118: no push): the
 * screen learns of a new alert from the `AlertsApi`'s poll, which it is given beside the `OverviewApi`. */
export type OverviewEvent =
  | { type: "paper_tick"; paper: PaperSummary }
  | { type: "run_finished"; run: RecentRun; counts: OverviewCounts }
  /** An account as `connectors accounts` has it at the next read, or as a halt sent from this window answered it. */
  | { type: "account"; account: LiveAccount };

/** What the Home asks of `alerts list` on every device: the counts only, for the figure and the phone's bell. */
export const OVERVIEW_ALERTS_QUERY: Pick<AlertsQuery, "unread" | "limit"> = { unread: false, limit: 0 };

export interface OverviewApi {
  counts(signal?: AbortSignal): Promise<OverviewCounts>;
  recentRuns(signal?: AbortSignal): Promise<RecentRun[]>;
  paper(signal?: AbortSignal): Promise<PaperSummary>;
  live(signal?: AbortSignal): Promise<LiveAccount[]>;
  /** PC only: `jobs` of the status bar. */
  jobs(signal?: AbortSignal): Promise<ShellView["jobs"]>;
  /** App only. */
  connection(signal?: AbortSignal): Promise<ConnectionInfo>;
  /** `alerts list` (`OVERVIEW_ALERTS_QUERY`): the PC's figure, the phone's bell (Spec 16 section 18.3). Rejects
   * with FORBIDDEN_COMMAND when the PC runs a vth without alerts: the bell and the figure are hidden. */
  alerts(signal?: AbortSignal): Promise<AlertsList>;
  /** `connectors halt KEY`: the answer is the account, halted. Allowed on every platform (D-111) for every account
   * that is not halted, asked from the Home's Halt sheet. */
  halt(key: string, signal?: AbortSignal): Promise<LiveAccount>;
  examples: ExamplesApi;
  subscribe(onEvent: (event: OverviewEvent) => void): () => void;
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
  generate(options: { force: boolean; onStep: (step: ExamplesStep) => void; signal?: AbortSignal }): Promise<ExamplesResult>;
}

/** The 14 steps of Spec 18 section 8.2, in order. The stream names a step only when it starts, so the
 * screen draws the waiting ones from this list. */
export const EXAMPLE_STEPS: readonly string[] = [
  "copy the demo alphas",
  "make the simulated dataset example_sim",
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
