/** The `vth` commands of the runs area: one function per command the UI uses. */
import type { BookCheck, BookConfig } from "../design/contract/overview";
import type { Schemas } from "./client";
import { flag, opt, params, run } from "./cli";
import { type DoneHook, startJob } from "./jobs";
import type { OptimizeBody, Rerun, RunBody, RunRow, RunsFilter } from "./runs-types";

type Obj = Record<string, unknown>;
const json = (v: unknown) => JSON.stringify(v);
const nonEmpty = (o?: Obj) => !!o && Object.keys(o).length > 0;

export * from "./runs-types";

// -- backtest, check, optimize ----------------------------------------------------------------

function runArgv(command: string, b: RunBody): (string | number | false | null | undefined)[] {
  return [
    command,
    ...opt("alpha", b.alpha),
    ...(b.source ? ["--source", "-"] : []),
    ...opt("dataset", b.dataset),
    ...opt("profile", b.profile),
    ...params(b.params),
    ...opt("from", b.range?.from),
    ...opt("to", b.range?.to),
    ...opt("symbols", b.range?.symbols?.join(",")),
    ...(nonEmpty(b.config) ? ["--config", json(b.config)] : []),
    ...(nonEmpty(b.risk) ? ["--risk", json(b.risk)] : []),
    ...flag("no-save", b.save === false),
    ...(b.on ?? []),
  ];
}

/** The argv of a backtest job: `runArgv` plus `--rerun` when asked. */
export const backtestArgv = (b: RunBody & Rerun) => [...runArgv("backtest", b), ...flag("rerun", b.rerun)];

/** Starts a backtest job; `onDone` gets the job with `result.run_id` (and `result.reused`). */
export const startBacktest = (b: RunBody & Rerun, label: string, onDone?: DoneHook) =>
  startJob("backtest", label, backtestArgv(b), { stdin: b.source ?? undefined, onDone });

export const startCheck = (b: RunBody, label: string, onDone?: DoneHook) =>
  startJob("check", label, runArgv("check", { ...b, profile: undefined, config: undefined, risk: undefined }), {
    stdin: b.source ?? undefined, onDone,
  });

function optimizeArgv(b: OptimizeBody) {
  if (b.experiment != null) return ["optimize", "--experiment", "-"];
  return [
    ...runArgv("optimize", { ...b, params: undefined }),
    ...Object.entries(b.grid ?? {}).flatMap(([k, v]) => ["--grid", `${k}=${v}`]),
    ...opt("constraint", b.constraint),
    ...opt("objective", b.objective),
    ...opt("min-trades", b.min_trades),
    ...opt("test-frac", b.test_frac),
    ...opt("test-start", b.test_start),
    ...flag("no-split", b.no_split),
    ...opt("max-combos", b.max_combos),
    ...opt("top-k-artifacts", b.top_k_artifacts),
    ...opt("walk-forward", b.walk_forward?.mode),
    ...opt("window-bars", b.walk_forward?.window_bars),
    ...opt("step-bars", b.walk_forward?.step_bars),
    ...opt("embargo-bars", b.walk_forward?.embargo_bars),
    ...opt("jobs", b.jobs),
  ];
}

/** The argv of an optimization job: `optimizeArgv` plus `--rerun` when asked (never on the preview). */
export const optimizeJobArgv = (b: OptimizeBody & Rerun) => [...optimizeArgv(b), ...flag("rerun", b.rerun)];

export const startOptimize = (b: OptimizeBody & Rerun, label: string, onDone?: DoneHook) =>
  startJob("optimization", label, optimizeJobArgv(b), { stdin: b.experiment ?? b.source ?? undefined, onDone });

export const optimizePreview = (b: OptimizeBody) =>
  run<Schemas["OptimizePreview"]>([...optimizeArgv(b), "--preview"], b.experiment ?? b.source ?? undefined);

export const startCompare = (b: RunBody & { benchmark?: string }, label: string, onDone?: DoneHook) =>
  startJob("compare", label, [...runArgv("compare", b), ...opt("benchmark", b.benchmark)], { stdin: b.source ?? undefined, onDone });

// -- a book (Spec 10 section 13, Spec 16 section 18.33) ------------------------------------------------------------

/** `backtest --book-json JSON --validate` (`vt.backtest.book_check.v1`): the problems of the book by field; nothing is computed. */
export const checkBook = (book: BookConfig) => run<BookCheck>(["backtest", "--book-json", json(book), "--validate"]);

/** The argv of a book backtest job: the book as JSON, the run it makes is `result.run_id`. */
export const bookArgv = (book: BookConfig): string[] => ["backtest", "--book-json", json(book)];

/** Starts the book as a job; `onDone` gets the job with `result.run_id`. */
export const startBook = (book: BookConfig, label: string, onDone?: DoneHook) => startJob("backtest", label, bookArgv(book), { onDone });

/** One leg's curve of a book run: `runs series ID --what equity --leg LEG` (stored as the series `equity@LEG`). */
export const legEquityOf = (id: string, leg: string, maxPoints = 600) => runSeries(id, "equity", ["--leg", leg, "--max-points", maxPoints]);

// -- runs -------------------------------------------------------------------------------------

export const runsList = async (f: RunsFilter) => {
  const out = await run<{ total: number; page: number; page_size: number; items: RunRow[] }>([
    "runs", "list", ...opt("alpha", f.alpha), ...opt("dataset", f.dataset), ...opt("profile", f.profile), ...opt("state", f.state), ...opt("kind", f.kind), ...opt("query", f.query),
    ...opt("sort", f.sort), ...flag("asc", f.desc === false), ...opt("page", f.page), ...opt("page-size", f.page_size),
  ]);
  return { total: out.total, page: out.page, page_size: out.page_size, runs: out.items };
};

export const getRun = async (id: string) => (await run<{ run: Schemas["RunModel"] }>(["runs", "show", id])).run;

/** `runs show`: the run with the seven keys of the metrics line, and `book` for a book run (`vt.runs.show.v1`). */
export const showRun = async (id: string) => (await run<{ run: RunRow; book: Record<string, unknown> | null }>(["runs", "show", id]));

/** `runs delete ID --yes`: the caller asked the person first. */
export const deleteRun = (id: string) => run<{ deleted: string }>(["runs", "delete", id, "--yes"]);

export const runSeries = <T = Record<string, (string | number | null)[]>>(id: string, what: string, extra: (string | number)[] = []) =>
  run<T>(["runs", "series", id, "--what", what, ...extra]);

export const equityOf = (id: string, maxPoints = 2000) => runSeries(id, "equity", ["--max-points", maxPoints]);

export const tradesOf = (id: string, page: number, pageSize: number) =>
  runSeries<{ total: number; page: number; page_size: number; columns: string[]; rows: unknown[][] }>(id, "trades", ["--page", page, "--page-size", pageSize]);

export const compareRuns = (ids: string[], maxPoints = 1500) =>
  run<{ equity: Record<string, (string | number | null)[]>; metrics: Record<string, Obj> }>(["runs", "compare", ...ids, "--max-points", maxPoints]);

export const optimizationSteps = (id: string, sort: string, pageSize: number, page = 1) =>
  run<Schemas["OptimizationResults"]>(["runs", "steps", id, "--sort", sort, "--page", page, "--page-size", pageSize]);
