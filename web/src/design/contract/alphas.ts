import type { SeriesPoint } from "./runs";
import type { ErrorView, IsoTime } from "./common";
import type { Period } from "./researchHome";
import type { Universe } from "./universe";

// The data of the alpha screens: Alpha library (Spec 16 section 18.4, S-04), Alpha detail (18.5, S-05),
// Alpha pool (18.6, S-06) and Alpha Studio with New alpha (18.7, S-07). Field names and types are the
// schemas' (`vt.alphas.library.v1`, `vt.alphas.show.v1`, `vt.alphas.source.v1`, `vt.alphas.pool.v1`; the
// real output is in Spec 30 section 6.10.6). A metric that cannot be computed is null, never 0.

export type MetricMap = Record<string, number | null>;

export interface AlphaParam {
  name: string;
  /** "int", "float", "bool" or "str" (Spec 11 section 2). */
  type: string;
  default: unknown;
  choices: unknown[] | null;
}

export interface LastRun {
  /** `r_` and eight hex digits. */
  id: string;
  created: IsoTime;
  state: string;
  dataset: string;
  profile: string;
}

// ------------------------------------------------------------------------------------------ the library

export interface LibraryRow {
  name: string;
  description: string;
  /** The alpha's file below the alphas folder: "alphas/mom_demo.py". The app shows its name only. */
  file: string | null;
  source_hash: string | null;
  modified: IsoTime | null;
  /** Why the file does not load: "SyntaxError: line 12". Shown in place of its metrics. */
  error: string | null;
  runs: number;
  succeeded: number;
  best_sharpe: number | null;
  /** The metrics of the latest successful run. */
  metrics: MetricMap | null;
  metrics_run: string | null;
  last_run: LastRun | null;
  datasets: string[];
  profiles: string[];
  params: AlphaParam[];
  // GAP: Spec 16 section 7.4 lists lookback and tags in the catalog and `alphas list` has them, but the
  // LibraryRow of section 18.4 does not. The design reads them from the library row.
  lookback: number | null;
  tags: string[];
  // The data the alpha was created with (contract/universe.ts): `universe` of `alphas list` and `alphas show` (Spec 16
  // section 13.4, Spec 27 section 15.7), read from the `data` of a library row; `null` for an alpha over `instruments`.
  universe: Universe | null;
}

export interface LibraryView {
  items: LibraryRow[];
  // GAP: the auto-eval switch of Spec 16 section 7.4 (`alphas auto-eval`, `vt.alphas.auto_eval.v1`) sits on
  // this screen, and section 18.4 has no field for it. The design reads it with the library.
  auto_eval: boolean;
}

/** What the live feed tells an open library: a run finished, a file appeared, a file stopped loading. */
export type AlphasEvent =
  | { type: "run-finished"; row: LibraryRow }
  | { type: "added"; row: LibraryRow }
  | { type: "failed"; name: string; error: string };

// ------------------------------------------------------------------------------------------ the detail

export interface AlphaRunRow {
  id: string;
  created: IsoTime;
  dataset: string;
  profile: string;
  state: string;
  sharpe_ratio: number | null;
  total_return: number | null;
}

export interface AlphaDetailView {
  name: string;
  description: string;
  lookback: number | null;
  tags: string[];
  params: AlphaParam[];
  source: { source: string; path: string; etag: string };
  latest: { run_id: string; metrics: MetricMap } | null;
  /** The equity of the latest run, at most 300 points; a thinned point says what it stands for (GAP: see
   * SeriesPoint of contract/runs.ts). */
  equity: SeriesPoint[];
  // GAP: the value under the pointer names its currency (Spec 16 section 17.4) and `alphas show` has none; it is
  // the profile's of the latest run.
  currency?: string | null | undefined;
  runs: AlphaRunRow[];
  // GAP: `runs list` answers a total and the design says "20 of 35 runs" above the 20 rows; the type of
  // section 18.5 keeps only the rows.
  runs_total: number;
  // The data the alpha was created with, as on LibraryRow: `null` for an alpha over `instruments`.
  universe: Universe | null;
}

// ------------------------------------------------------------------------------------------ the pool

export interface PoolMember {
  alpha: string;
  run: string;
  sharpe: number | null;
  total_return: number;
  days: number;
  mean_abs_corr: number | null;
}

export interface PoolSuggestion {
  alpha: string;
  run: string;
  sharpe: number | null;
  /** `null` where the schema says so (`PoolSuggestion` of `alphas pool`): shown as a dash, never as 0. */
  total_return: number | null;
  pool_corr: number | null;
  mean_abs_corr: number | null;
  max_corr: number | null;
}

export interface PoolStats {
  sharpe: number | null;
  annual_return: number | null;
  total_return: number;
  mdd: number;
  days: number;
  start: string | null;
  end: string | null;
  curve: (number | null)[];
}

export interface PoolView {
  /** The order of the matrix rows and columns. */
  alphas: string[];
  dates: string[];
  /** Correlations; null where a series has no variance. */
  matrix: (number | null)[][];
  /** The compounded return of each member, on `dates`. */
  curves: Record<string, (number | null)[]>;
  pool: PoolStats;
  members: PoolMember[];
  suggestions: PoolSuggestion[];
}

/** A member's run finished while the pool was open: its figures and the whole pool are new. */
export type PoolEvent = { type: "recomputed"; view: PoolView; changed: string[] };

// ------------------------------------------------------------------------------------------ the studio

export type Severity = "error" | "warning";

export interface Problem {
  line: number;
  column: number;
  severity: Severity;
  message: string;
  // GAP: `alphas lint` names a code per problem (banned-import, banned-call, private-access, module-access,
  // dunder-binding; Spec 11 section 4) and the problem of section 18.7 has none. The design shows it.
  code: string | null;
}

export type RunStateName = "idle" | "running" | "succeeded" | "failed" | "cancelled";

export interface StudioRun {
  state: RunStateName;
  /** 0 to 100. */
  percent: number;
  run_id: string | null;
  metrics: MetricMap | null;
  // GAP: section 18.7 says a failed run "shows the CLI error under the editor" and has no field for it.
  error: ErrorView | null;
  // GAP: the streamed backtest sends events (`--ndjson`) and the Output panel lists them; the type of
  // section 18.7 has no field for them.
  output: string[];
}

export interface StudioView {
  alpha: string;
  code: string;
  dirty: boolean;
  source_hash: string | null;
  // The data of the alpha (Spec 16 section 18.7, D-131): its `universe` from `alphas show`, `null` for an alpha over
  // `instruments` or with no data of its own, which then reads `dataset` (`null` while none is chosen).
  universe: Universe | null;
  dataset: string | null;
  /** The alpha's own `data=` recipe in words ("instruments ALPHA, BRAVO at 1d"), `null` for none: such an alpha builds its panel itself. */
  own_data: string | null;
  profile: string;
  capital: number;
  currency: string;
  params: Record<string, unknown>;
  problems: Problem[];
  run: StudioRun;
  // GAP: the parameters of the alpha (name, type, default) come from `alphas show`; the Run setup card draws
  // one field per parameter, so the Studio answer carries them next to the values.
  param_specs: AlphaParam[];
  // The file's etag (Spec 16 section 18.5) is what `alphas save` sends to refuse a file that changed on disk.
  etag: string | null;
}

export interface StudioOptions {
  /** `profiles list`: the profiles a backtest takes; after a change of data, the ones that fit it (`alphas save --data`). */
  profiles: string[];
  /** `data list`: the datasets an alpha with no universe can read. */
  datasets: string[];
  /** The currency of each profile, which tells the profiles that fit a universe of one currency. */
  currencies: Record<string, string | null>;
}

/** The answer of Change data (`alphas save NAME --data`, Spec 27 section 15.7): the file as it is now and what fits its data. */
export interface StudioSetup {
  universe: Universe;
  /** The profiles that fit the universe, by id. */
  profiles: string[];
  /** The universe's currency; `null` while its markets differ. */
  currency: string | null;
  capital: number;
  /** The file as it is on disk after the save: only the `data=` of the decorator changed. */
  code: string;
  etag: string;
}

export interface StudioOpen {
  studio: StudioView;
  options: StudioOptions;
}

export type StepResult = "done" | "failed" | "skipped";

export interface ValidateStep {
  id: string;
  label: string;
  state: StepResult;
  /** What went wrong, or what was measured, in the engine's words. */
  message: string | null;
}

// GAP: Spec 30 names `alphas validate` among the authoring commands and no spec gives its answer. The design
// models it on `vt.check.v1` (the prefix test and the lookback measurement) and lists the checks as steps.
export interface ValidateResult {
  ok: boolean;
  alpha: string;
  steps: ValidateStep[];
  message: string;
  prefix_bars_tested: number | null;
  prefix_mismatches: number | null;
  lookback_declared: number | null;
  lookback_measured: number | null;
  rows_checked: number | null;
}

export interface SaveResult {
  source_hash: string;
  etag: string;
}

export interface RunRequest {
  alpha: string;
  code: string;
  /** The dataset of an alpha with no universe; `null` for an alpha with one, which reads its saved universe (`backtest --alpha NAME`, no `--dataset`). */
  dataset: string | null;
  profile: string;
  capital: number;
  params: Record<string, unknown>;
  /** The risk controls typed (`--risk`), `{}` when none is set. */
  risk: Record<string, unknown>;
}

/** The answer of `compare`: the same run with and without the risk controls, and a benchmark. */
export interface CompareResult {
  benchmark: string;
  variants: Record<string, { metrics: Record<string, number | null>; events: { type: string }[] }>;
}

/** What the streamed backtest sends while a Studio is open. */
export type StudioEvent =
  | { type: "progress"; run_id: string | null; percent: number; line: string }
  | { type: "finished"; run_id: string; metrics: MetricMap; line: string }
  | { type: "failed"; run_id: string; error: ErrorView; line: string };

// GAP: `alphas new` takes a name (Spec 13 command tree: "Create a strategy file from a template"); the
// choice among templates is not in the specs. The design assumes `--template <id>` and a list of them.
export interface TemplateOption {
  id: string;
  label: string;
  detail: string;
  group: string;
  /** The file the template writes, shown before it is created. */
  code: string;
}

export interface NewAlphaRequest {
  name: string;
  template: string;
  // GAP: `alphas new` takes no data; the choice made here is saved with the alpha.
  universe: Universe;
}

export interface NewAlphaResult {
  name: string;
  file: string;
}

// ------------------------------------------------------------------------------------------ the calls

export interface AlphasApi {
  /** `alphas library`; with a period, each row holds the runs inside it (`--since --until`). */
  library(signal?: AbortSignal, period?: Period): Promise<LibraryView>;
  /** `alphas show`, `alphas source`, `runs list --alpha` and `runs series`, together. */
  show(name: string, signal?: AbortSignal): Promise<AlphaDetailView>;
  setAutoEval(enabled: boolean, signal?: AbortSignal): Promise<{ enabled: boolean }>;
  subscribe(onEvent: (event: AlphasEvent) => void): () => void;
}

export interface PoolApi {
  /** `alphas pool ALPHA...`: the matrix, the curves, the members and the suggestions. */
  pool(alphas: readonly string[], signal?: AbortSignal): Promise<PoolView>;
  subscribe(alphas: readonly string[], onEvent: (event: PoolEvent) => void): () => void;
}

export interface StudioApi {
  open(name: string, signal?: AbortSignal): Promise<StudioOpen>;
  lint(name: string, code: string, signal?: AbortSignal): Promise<{ problems: Problem[] }>;
  /** The causality check of the code (`check`, the prefix test): `dataset` is the one chosen for an alpha with no universe. */
  validate(name: string, code: string, dataset: string | null, signal?: AbortSignal): Promise<ValidateResult>;
  save(name: string, code: string, etag: string | null, signal?: AbortSignal): Promise<SaveResult>;
  /** "Change data": `alphas save NAME --data` with the file's etag; the answer says which profiles and money fit. */
  setUniverse(name: string, universe: Universe, etag: string | null, signal?: AbortSignal): Promise<StudioSetup>;
  /** Starts the streamed backtest; its progress comes through `subscribe`. */
  run(request: RunRequest, signal?: AbortSignal): Promise<{ run_id: string }>;
  /** `compare`: raw, managed and benchmark runs of this setup; it saves no run. */
  compare(request: RunRequest, signal?: AbortSignal): Promise<CompareResult>;
  subscribe(onEvent: (event: StudioEvent) => void): () => void;
  templates(signal?: AbortSignal): Promise<TemplateOption[]>;
  /** The names that exist already, for the New alpha form to refuse a duplicate before it asks. */
  names(signal?: AbortSignal): Promise<string[]>;
  create(request: NewAlphaRequest, signal?: AbortSignal): Promise<NewAlphaResult>;
  /** The file `alphas new --show` writes for a name, a template and the data chosen (`null` while no symbol is). */
  preview(name: string, template: string, universe: Universe | null, signal?: AbortSignal): Promise<string>;
}
