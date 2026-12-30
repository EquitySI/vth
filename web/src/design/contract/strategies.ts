import type { LibraryRow } from "./alphas";
import type { ErrorView, IsoTime } from "./common";

// The data of the strategy screens: the list (Spec 16 section 18.36, S-39), the builder (18.37, S-40), the
// detail (18.38, S-41) and the switch dialog (18.39, S-42). The documents are those of Spec 40 section 11
// (`vt.strategies.fit.v1`, `.holdout.v1`, `.version.v1`, `.list.v1`, `.show.v1`, `.diff.v1`, `.assign.v1`,
// `.history.v1`) with their field names; fractions are numbers, quantities and money of a switch are decimal
// strings. Failures use the error codes of Spec 40 section 11.6: STRATEGY_INVALID (with `problems`),
// STRATEGY_NOT_FOUND and STRATEGY_GATE.

/** UTC dates, both included. */
export interface Period {
  start: string;
  end: string;
  days: number;
}

/** Where the combine method comes from. A fit takes a `builtin` one only; `code` is checked and never run. */
export type MethodSource = "builtin" | "plugin" | "code";
export type MethodParamType = "int" | "float" | "bool" | "str" | "choice";
/** One parameter of a combine method, as the page reads it. */
export interface MethodParamSchema {
  name: string;
  /** The label of the field. */
  label: string;
  type: MethodParamType;
  default: string | number | boolean;
  choices?: readonly string[] | undefined;
  min?: number | undefined;
  /** The minimum itself is not allowed (a cap of 0 is not a cap). */
  minExclusive?: boolean | undefined;
  max?: number | undefined;
  help: string;
}
export type WeightMethod = "equal" | "inverse_vol" | "risk_parity";
export type WalkMode = "rolling" | "expanding";
export type Params = Record<string, unknown>;

// ------------------------------------------------------------------------------- the fit request (11.2)

export interface StrategyFitRequest {
  dataset: string;
  profile: string;
  /** null: the dataset's first and last day. */
  start: string | null;
  end: string | null;
  /** 1 to 40; an alpha appears once. */
  candidates: { alpha: string; params: Params }[];
  correlation: { threshold: number; window_days: number; min_days: number; unstable_gap: number };
  weights: { method: WeightMethod; cap: number; floor: number; max_change: number };
  walk_forward: { mode: WalkMode; window_days: number; step_days: number; embargo_days: number };
  holdout_months: number;
  warn: { oos_ratio: number; min_years: number; unstable_share: number; risk_share: number };
  /** BacktestConfig of Spec 10 section 3, without the period. */
  backtest: Record<string, unknown>;
  /** RiskConfig of Spec 09 section 2. */
  risk: Record<string, unknown>;
}

// -------------------------------------------------------------------------------- the fit result (11.3)

export interface MetricsBlock {
  total_return: number | null;
  sharpe_ratio: number | null;
  annual_volatility: number | null;
  max_drawdown: number | null;
  fee_rate: number | null;
  turnover: number | null;
  cost_drag: number | null;
  win_rate: number | null;
  round_trips: number | null;
}

export type Outcome = "member" | "duplicate" | "unknown" | "zero_volatility" | "below_floor";

export interface FitCandidate {
  alpha: string;
  source_hash: string;
  params: Params;
  /** When the source store first held this source (8.2). */
  first_saved: IsoTime;
  /** Its first day after warm-up; null if it has none in the period. */
  first_day: string | null;
  /** Its days up to the fit's end. */
  days: number;
  next: Outcome;
  duplicate_of: string | null;
  /** Its ranking value in the next window. */
  train_sharpe: number | null;
  folds_selected: number;
}

/** In the next window. */
export interface FitCorrelation {
  /** Ranked as in 3.3: the order of the matrices. */
  alphas: string[];
  /** Pearson over the last window_days shared days; null = unknown. */
  recent: (number | null)[][];
  /** Pearson over every shared day up to the end. */
  full: (number | null)[][];
  /** recent and full differ by more than unstable_gap. */
  unstable: [string, string][];
  /** Pearson and Spearman differ by more than unstable_gap. */
  rank_gap: [string, string][];
}

export interface FitFold {
  fold: number;
  train: Period;
  test: Period;
  /** inverse_vol after a fallback. */
  method_used: WeightMethod;
  /** k of the change cap; 1 when it did not bind. */
  step: number;
  /** `weight` is the traded one. */
  members: { alpha: string; target: number; weight: number }[];
  dropped: { alpha: string; reason: Exclude<Outcome, "member">; of: string | null }[];
  train_sharpe: number | null;
  test_return: number | null;
}

export type Severity = "warning" | "info";

export interface FitWarning {
  code: string;
  severity: Severity;
  message: string;
  detail: Record<string, unknown>;
}

export interface FitData {
  dataset: string;
  venue: { source: string; market: string } | null;
  interval: string;
  profile: string;
  fingerprint: string;
  rows_fingerprint: string;
  start: string;
  as_of: string;
  days: number;
}

export interface FitPeriods {
  unused: Period | null;
  oos: Period | null;
  holdout: Period | null;
  next: Period;
  refit_due: string;
}

export interface FitMetrics {
  out_of_sample: MetricsBlock;
  in_sample: MetricsBlock;
  equal_weight: MetricsBlock;
}

export interface FitMember {
  alpha: string;
  contribution: number | null;
  standalone: MetricsBlock;
  standalone_from: string | null;
}

/** vt.strategies.fit.v1; also the metrics of a strategy_fit run. With `until: "correlation"`, `folds` and
 * `members` are empty and `next`, `metrics` and `residual` are null. */
export interface StrategyFit {
  run: string;
  until: "correlation" | null;
  from_version: string | null;
  reproduce_of: string | null;
  /** With every default filled in. */
  request: StrategyFitRequest;
  data: FitData;
  periods: FitPeriods;
  candidates: FitCandidate[];
  correlation: FitCorrelation;
  folds: FitFold[];
  next: { method_used: WeightMethod; step: number; members: { alpha: string; weight: number; risk_share: number | null }[] } | null;
  metrics: FitMetrics | null;
  members: FitMember[];
  /** Netting, costs and limits (section 6). */
  residual: number | null;
  warnings: FitWarning[];
  variants: number;
  holdout_looks: number;
  engine_version: string;
  /** With reproduce_of only. */
  reproduced: { ok: boolean; differences: string[] } | null;
}

// ------------------------------------------------------------------- the run's series (9.1, `runs series`)

/** One point of the `equity` and `equal_weight` series. A thinned series gives one point for a bucket of
 * bars (Spec 16 section 17.4): `t` is its first day, `t_last` its last and `bars` its count.
 * GAP: Spec 40 section 9.1 names the columns "time, equity and drawdown"; the keys are the design's. */
export interface EquityPoint {
  t: IsoTime;
  t_last: IsoTime | null;
  bars: number | null;
  equity: number;
  drawdown: number;
}

/** One row of the `weights` series: one per fold and member. GAP: the keys (9.1 names the columns). */
export interface WeightRow {
  fold: number;
  first_day: string;
  member: string;
  target: number;
  weight: number;
}

/** One day of the `contributions` series. GAP: the keys; "each member's cumulative contribution, and the
 * residual" (9.1). */
export interface ContributionPoint {
  t: IsoTime;
  members: Record<string, number>;
  residual: number;
}

export type SeriesName = "equity" | "equal_weight" | "weights" | "contributions";

export interface SeriesData {
  equity: EquityPoint[];
  equal_weight: EquityPoint[];
  weights: WeightRow[];
  contributions: ContributionPoint[];
}

/** The four series the results view draws, loaded together. */
export type StrategySeries = SeriesData;

// --------------------------------------------------- the holdout, versions, the list, show, diff (11.4)

/** vt.strategies.holdout.v1 */
export interface StrategyHoldout {
  run: string;
  fit_run: string;
  period: Period;
  blocks: { block: number; train: Period; test: Period; members: { alpha: string; weight: number }[] }[];
  metrics: { holdout: MetricsBlock; equal_weight: MetricsBlock };
  /** number 1 is the first look at these days. */
  look: { number: number; by: string; at: IsoTime };
  warnings: FitWarning[];
}

export interface VersionMember {
  alpha: string;
  source_hash: string;
  params: Params;
  weight: number;
  first_saved: IsoTime;
}

/** vt.strategies.version.v1 */
export interface StrategyVersion {
  strategy: string;
  version: number;
  created: IsoTime;
  created_by: string;
  note: string;
  fit_run: string;
  refit_of: number | null;
  members: VersionMember[];
  candidates: { alpha: string; source_hash: string; next: Outcome; folds_selected: number }[];
  settings: Pick<StrategyFitRequest, "correlation" | "weights" | "walk_forward" | "holdout_months" | "warn">;
  backtest: Record<string, unknown>;
  risk: Record<string, unknown>;
  profile: { id: string; content_hash: string };
  engine_version: string;
  operators: [string, string][];
  data: FitData;
  windows: { next: Period; oos: Period; holdout: Period | null; refit_due: string };
  metrics: FitMetrics;
  warnings: FitWarning[];
  variants: number;
  looks: { run: string; by: string; at: IsoTime }[];
}

export type Environment = "SANDBOX" | "LIVE";
export type StageKind = "paper" | "sandbox" | "shadow";

/** Evidence of 10.3, computed when read. */
export interface Stage {
  kind: StageKind;
  /** The paper session or the account. */
  ref: string;
  first: IsoTime;
  /** null while it runs. */
  last: IsoTime | null;
  days: number;
  decisions: number;
  checked: number;
  matched: number;
  fills: number | null;
  errors: number | null;
  meets: ("sandbox" | "live")[];
  /** What it still lacks, in words. */
  missing: string[];
}

export interface VersionSummary {
  version: number;
  created: IsoTime;
  refit_of: number | null;
  members: number;
  method: WeightMethod;
  sharpe_ratio: number | null;
  refit_due: string;
  /** GAP: `vt.strategies.show.v1` gives `note` and `created_by` for the shown version only; the versions view
   * says what made every version, so the design asks for them on each item. */
  note?: string | undefined;
  created_by?: string | undefined;
}

export type PaperState = "running" | "paused" | "stopped";

/** vt.strategies.show.v1 */
export interface StrategyShow {
  version: StrategyVersion;
  /** Newest first. */
  versions: VersionSummary[];
  stages: Stage[];
  /** Every account on any version. */
  accounts: { account: string; environment: Environment; version: number; state: "active" | "pending"; since: IsoTime }[];
  paper: { session: string; version: number; since: IsoTime; state: PaperState }[];
  reproduced: { run: string; at: IsoTime; engine_version: string; ok: boolean } | null;
  /** Past refit_due. */
  due: boolean;
}

/** An item of vt.strategies.list.v1 */
export interface StrategyRow {
  name: string;
  created: IsoTime;
  versions: number;
  newest: {
    version: number;
    created: IsoTime;
    dataset: string;
    interval: string;
    profile: string;
    members: number;
    method: WeightMethod;
    /** Out of sample. */
    metrics: MetricsBlock;
    /** Those of severity warning. */
    warnings: number;
    due: boolean;
  };
  accounts: { account: string; environment: Environment; version: number; since: IsoTime }[];
  paper: { session: string; version: number; since: IsoTime }[];
}

/** vt.strategies.diff.v1 */
export interface StrategyDiff {
  /** NAME@V */
  a: string;
  b: string;
  members: { alpha: string; a: { source_hash: string; weight: number } | null; b: { source_hash: string; weight: number } | null }[];
  /** Dotted keys of settings, data and metrics. */
  changes: { key: string; a: unknown; b: unknown }[];
}

export type AssignAction = "assign" | "rollback" | "unassign";

export type GateName =
  | "reproducible"
  | "results_shown"
  | "paper_stage"
  | "sandbox_stage"
  | "shadow_stage"
  | "holdout_looked_at"
  | "trade_diff"
  | "limits"
  | "no_open_orders";

export interface Gate {
  gate: GateName;
  ok: boolean;
  detail: string;
}

/** A row of account_assignments: an item of vt.strategies.history.v1. */
export interface AssignmentRow {
  action: AssignAction;
  /** null for an unassign. */
  strategy: string | null;
  version: number | null;
  /** What was chosen with it (Spec 40 section 10.6); a vth from before has neither. */
  run_mode?: RunMode | null;
  symbols?: string[] | null;
  effective_from: IsoTime;
  preview_id: string;
  /** As at the confirm. */
  gates: Gate[];
  by: string;
  at: IsoTime;
}

export interface AssignHistory {
  account: string;
  /** Newest first. */
  items: AssignmentRow[];
}

// ---------------------------------------------------------------------------------------- assign (11.5)

/** Paper decides on every bar and sends no order; Live sends (Spec 40 section 10.6). */
export type RunMode = "paper" | "live";

/** What a person chooses with an assign: the mode and, where the version leaves it open, the symbol. */
export interface AssignChoice {
  mode: RunMode;
  symbol: string | null;
}

export interface VersionRef {
  strategy: string;
  version: number;
  /** Null when it was not chosen: it runs live. */
  run_mode?: RunMode | null;
  /** Null: every symbol of the version. */
  symbols?: string[] | null;
}

export interface SwitchTrade {
  symbol: string;
  side: "BUY" | "SELL";
  qty: string;
  value: string;
  est_cost: string;
}

/** vt.strategies.assign.v1 */
export interface AssignPreview {
  /** "ap_" and 16 hex: a hash of what the preview shows. */
  preview_id: string;
  account: string;
  environment: Environment;
  action: AssignAction;
  from: VersionRef | null;
  to: VersionRef | null;
  /** The decision bar it would take effect at. */
  effective_from: IsoTime;
  gates: Gate[];
  /** Of the target; null to unassign. */
  results: { metrics: FitMetrics; warnings: FitWarning[] } | null;
  trades: SwitchTrade[];
  /** The sum of est_cost. */
  est_cost: string;
  currency: string;
  /** Set by --confirm. */
  confirmed: { by: string; at: IsoTime } | null;
  /** Every gate passed. */
  ok: boolean;
}

/** The `assign` value of an address (Spec 16 section 13.2): "crypto_core@3", "rollback" or "none". */
export type AssignTarget = string;

// ----------------------------------------------------------- the version an account or a session runs

/** The `strategy` of a row of `connectors accounts` (Spec 16 section 18.18); null: never ran a version. */
export interface AccountStrategy {
  active: { name: string; version: number; since: IsoTime; due: boolean } | null;
  /** null name: unassign. */
  pending: { name: string | null; version: number | null; effective_from: IsoTime } | null;
}

/** What `paper status` gains (Spec 16 section 18.17); an alpha's session has `strategy` null, no members. */
export interface PaperStrategy {
  strategy: { name: string; version: number } | null;
  members: { alpha: string; weight: number; contribution: number | null }[];
  residual: number | null;
}

/** A row of `connectors accounts` as the strategy screens read it (Spec 40 section 11.1). */
export interface StrategyAccount {
  /** "<connector>:<account>". */
  key: string;
  environment: Environment;
  /** The account is halted (`connectors accounts`): a switch is recorded and nothing is sent until it resumes. */
  halted: boolean;
  /** null: it never ran a version. */
  strategy: AccountStrategy | null;
}

/** `paper start --strategy NAME@V --new-session --max-order-value N`. */
// GAP: the form names no feed: the session uses the live feed of the version's venue.
export interface PaperStartRequest {
  version: string;
  /** A decimal string in the profile's currency; the paper gate Limits asks for it (Spec 40 section 10.3). */
  max_order_value: string;
}

/** GAP: Spec 40 gives `paper start` its answer "as today"; the design reads the new session's id and time. */
export interface PaperStarted {
  session: string;
  version: VersionRef;
  since: IsoTime;
}

// -------------------------------------------------------------------------- the views (Spec 16 18.36-39)

export interface StrategiesView {
  items: StrategyRow[];
}

export interface BuilderDataset {
  id: string;
  interval: string;
  start: string;
  end: string;
  venue: { source: string; market: string } | null;
  /** The symbols its file holds: the targets a Returns view offers. */
  symbols: string[];
}

export interface BuilderChoices {
  datasets: BuilderDataset[];
  profiles: { id: string; currency: string }[];
  library: LibraryRow[];
}

/** What the builder loads: `alphas library`, `data list`, `profiles list` and the names that exist. */
export interface BuilderOptions {
  choices: BuilderChoices;
  names: string[];
}

export type BuilderStep = "candidates" | "correlation" | "combine" | "results";

/** The job of Spec 16 sections 18.37 and 18.38. */
export interface JobInfo {
  id: string;
  label: string;
  percent: number | null;
}

export interface BuilderView {
  step: BuilderStep;
  choices: BuilderChoices;
  request: StrategyFitRequest;
  /** The answer of --until correlation. */
  correlation: StrategyFit | null;
  fit: StrategyFit | null;
  holdout: StrategyHoldout | null;
  job: JobInfo | null;
  names: string[];
  /** Of the last refused fit or save. */
  problems: { field: string; message: string }[];
}

export type DetailTab = "results" | "members" | "versions" | "runs";

export interface StrategyDetailView {
  show: StrategyShow;
  /** The version's fit run. */
  fit: StrategyFit;
  /** Its newest look. */
  holdout: StrategyHoldout | null;
  /** Compare. */
  diff: StrategyDiff | null;
  /** A reproduce or a refit. */
  job: JobInfo | null;
}

export interface SwitchView {
  preview: AssignPreview;
  /** What the person typed: a live account is typed in full. */
  typed: string;
  confirming: boolean;
}

// ------------------------------------------------------------------------------------------------- jobs

export type JobKind = "correlation" | "fit" | "holdout" | "reproduce" | "refit";

export interface StrategyJob extends JobInfo {
  kind: JobKind;
}

export type StrategyJobResult =
  | { kind: "correlation" | "fit" | "reproduce" | "refit"; fit: StrategyFit }
  | { kind: "holdout"; holdout: StrategyHoldout };

export type StrategyJobEvent =
  | { type: "progress"; job: StrategyJob }
  | { type: "done"; job: StrategyJob; result: StrategyJobResult }
  | { type: "failed"; job: StrategyJob; error: ErrorView }
  | { type: "cancelled"; job: StrategyJob };

// ------------------------------------------------------------------------------------------------ calls

export interface StrategiesApi {
  /** `strategies list`. */
  list(signal?: AbortSignal): Promise<StrategiesView>;
  /** `alphas library`, `data list`, `profiles list` and the names of the strategies. */
  choices(signal?: AbortSignal): Promise<BuilderOptions>;
  /** `strategies fit --until correlation`, a job; a refused request rejects with STRATEGY_INVALID. */
  fitCorrelation(request: StrategyFitRequest, signal?: AbortSignal): Promise<StrategyJob>;
  /** `strategies fit`, a job. */
  fit(request: StrategyFitRequest, signal?: AbortSignal): Promise<StrategyJob>;
  /** `strategies holdout RUN`, a job: it records the look. */
  holdout(run: string, signal?: AbortSignal): Promise<StrategyJob>;
  /** `strategies save RUN --name NAME --note TEXT`. */
  save(run: string, name: string, note: string, signal?: AbortSignal): Promise<StrategyVersion>;
  /** `runs show RUN` of a strategy_fit run. */
  fitRun(run: string, signal?: AbortSignal): Promise<StrategyFit>;
  /** The newest look at a fit's holdout, or null.
   * GAP: a saved version lists its `looks`; no command of Spec 40 lists the looks of a fit that is not saved. */
  lookOf(fitRun: string, signal?: AbortSignal): Promise<StrategyHoldout | null>;
  /** `runs series RUN --what W --max-points N`. */
  series<W extends SeriesName>(run: string, what: W, options?: { maxPoints?: number | undefined }, signal?: AbortSignal): Promise<SeriesData[W]>;
  /** `strategies show NAME [--version V]`; the newest version when `version` is null. */
  show(name: string, version: number | null, signal?: AbortSignal): Promise<StrategyShow>;
  /** `strategies diff NAME@A NAME@B`. */
  diff(a: string, b: string, signal?: AbortSignal): Promise<StrategyDiff>;
  /** `strategies reproduce NAME@V`, a job. */
  reproduce(version: string, signal?: AbortSignal): Promise<StrategyJob>;
  /** `strategies fit --from-version NAME@V --end DATE`, a job. */
  refit(version: string, end: string, signal?: AbortSignal): Promise<StrategyJob>;
  /** `strategies assign ACCOUNT NAME@V | --rollback`, or `strategies unassign ACCOUNT`: nothing changes. */
  assignPreview(account: string, target: AssignTarget, signal?: AbortSignal, choice?: AssignChoice): Promise<AssignPreview>;
  /** The same with `--confirm PREVIEW_ID`; rejects with STRATEGY_GATE when a gate fails or the preview is stale. */
  assignConfirm(account: string, target: AssignTarget, previewId: string, signal?: AbortSignal, choice?: AssignChoice): Promise<AssignPreview>;
  /** `connectors accounts`: each account with the version it runs. */
  accounts(signal?: AbortSignal): Promise<StrategyAccount[]>;
  /** A new paper session of a version; rejects with STRATEGY_GATE when a paper gate of 10.3 fails. */
  paperStart(request: PaperStartRequest, signal?: AbortSignal): Promise<PaperStarted>;
  /** `strategies history ACCOUNT [--limit N]`, 50 by default. */
  history(account: string, limit?: number, signal?: AbortSignal): Promise<AssignHistory>;
  /** Cancel a job: a fit that is cancelled keeps no series, a look that is cancelled records nothing. */
  cancel(jobId: string, signal?: AbortSignal): Promise<StrategyJob>;
  /** A job's progress and its end; returns the function that stops listening. */
  subscribe(jobId: string, onEvent: (event: StrategyJobEvent) => void): () => void;
}
