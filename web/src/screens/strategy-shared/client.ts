import { libraryRows } from "../../api/alphas";
import { ApiError as CliApiError, opt, run } from "../../api/cli";
import { datasetsList } from "../../api/datasets";
import { cancelJob, type Job } from "../../api/jobs";
import { profilesList } from "../../api/profiles";
import { periodBounds } from "../../api/research";
import { runSeries, runsList, showRun } from "../../api/runs";
import {
  fitArgv,
  holdoutArgv,
  refitArgv,
  reproduceArgv,
  startStrategyJob,
  strategiesDiff,
  strategiesList,
  strategiesSave,
  strategiesShow,
  type StrategyJobKind,
} from "../../api/strategies";
import type { LibraryRow } from "../../design/contract/alphas";
import { apiError, type ErrorView } from "../../design/contract/common";
import type { Period } from "../../design/contract/researchHome";
import type {
  BuilderChoices,
  BuilderDataset,
  BuilderOptions,
  ContributionPoint,
  EquityPoint,
  SeriesData,
  SeriesName,
  StrategiesApi,
  StrategyFit,
  StrategyHoldout,
  StrategyJob,
  StrategyJobEvent,
  StrategyRow,
  StrategyShow,
  WeightRow,
} from "../../design/contract/strategies";
import { plural } from "../shared/format";

// The design's `StrategiesApi` over the commands of `web/src/api/strategies.ts`: what the strategy screens ask, in the
// commands of Spec 16 sections 18.36 to 18.38. The answers are shaped into the design's types and nothing is computed:
// every metric, weight and correlation shown is one that `strategies` or `runs` sent. Nothing here is mock data.
//
// What it leaves out is NEXT-50's: `strategies assign`, `unassign` and `history`, the account list the switch dialog reads,
// and the paper session a version starts. The screens ask for the calls below and no others.

/** The calls this package sends. */
export type StrategiesClient = Omit<StrategiesApi, "assignPreview" | "assignConfirm" | "accounts" | "paperStart" | "history" | "list"> & {
  /** `strategies list`, with `--since` and `--until` when a period is given: each row then has its latest fit inside it. */
  list(signal?: AbortSignal, period?: Period): Promise<ListedView>;
};

/** The headline of one version: what the list shows of a fit. */
export type StrategyHead = StrategyRow["newest"];
/** A row of `strategies list --since --until`: `fit_in_window` is the latest version saved inside the period, or null. */
export type ListedRow = StrategyRow & { fit_in_window?: StrategyHead | null | undefined };
export interface ListedView {
  items: ListedRow[];
}

/** Points a curve is thinned to (`--max-points 600`, Spec 16 section 18.37). */
export const CURVE_POINTS = 600;

// ---------------------------------------------------------------------------------------------------------- errors

const problemOf = (value: unknown): { field: string; message: string } => {
  if (typeof value === "string") {
    return { field: "", message: value };
  }
  const found = (value ?? {}) as { field?: unknown; message?: unknown };
  return { field: typeof found.field === "string" ? found.field : "", message: typeof found.message === "string" ? found.message : String(value) };
};

/** The error of a call as the screens show it: the CLI's own code, words and problems (each with its field). */
export function asScreenError(error: unknown, command: string): unknown {
  if (error instanceof CliApiError) {
    return apiError(error.kind, error.message, { problems: (error.problems as unknown[]).map(problemOf), command });
  }
  if (error instanceof Error && (error.name === "ApiError" || error.name === "AbortError")) {
    return error;
  }
  return apiError("NETWORK", "Cannot reach the PC.", { retryable: true, command });
}

async function guard<T>(call: () => Promise<T>, command: string): Promise<T> {
  try {
    return await call();
  } catch (error) {
    throw asScreenError(error, command);
  }
}

/** The problems a refused fit names, read back from the words of a job's failure: "candidates: ... weights.cap: ...".
 * A job's end carries its message only, so a message that does not split into fields is one problem with no field. */
export function problemsOfMessage(message: string): { field: string; message: string }[] {
  const found = [...message.matchAll(/(?:^|\s)((?:--)?[a-z_][\w.[\]-]*): /g)];
  if (found.length === 0) {
    return [];
  }
  return found.map((match, at) => {
    const start = (match.index ?? 0) + match[0].length;
    const end = at + 1 < found.length ? (found[at + 1]?.index ?? message.length) : message.length;
    return { field: match[1] ?? "", message: message.slice(start, end).trim() };
  });
}

// ------------------------------------------------------------------------------------------------------- the shapes

type Column = (string | number | null)[];
type Table = Record<string, Column>;

const text = (value: unknown): string => (typeof value === "string" ? value : "");
const finite = (value: unknown): value is number => typeof value === "number" && Number.isFinite(value);

/** The `equity` and `equal_weight` tables: a row with no equity is left out, never drawn as 0. */
export function equityPoints(table: Table): EquityPoint[] {
  const times = table.datetime ?? [];
  const equity = table.equity ?? [];
  const drawdown = table.drawdown ?? [];
  return times.flatMap((time, at): EquityPoint[] => {
    const value = equity[at];
    const down = drawdown[at];
    return typeof time === "string" && finite(value) ? [{ t: time, t_last: null, bars: null, equity: value, drawdown: finite(down) ? down : 0 }] : [];
  });
}

/** The `weights` table: one row per fold and member. */
export function weightRows(table: Table): WeightRow[] {
  const folds = table.fold ?? [];
  return folds.flatMap((fold, at): WeightRow[] => {
    const target = table.target?.[at];
    const weight = table.weight?.[at];
    return finite(fold) && finite(target) && finite(weight)
      ? [{ fold, first_day: text(table.first_day?.[at]), member: text(table.member?.[at]), target, weight }]
      : [];
  });
}

/** The `contributions` table: a column for each member, and `residual`. */
export function contributionPoints(table: Table): ContributionPoint[] {
  const names = Object.keys(table).filter((key) => key !== "datetime" && key !== "residual");
  return (table.datetime ?? []).flatMap((time, at): ContributionPoint[] => {
    if (typeof time !== "string") {
      return [];
    }
    const residual = table.residual?.[at];
    const members = Object.fromEntries(names.map((name) => [name, finite(table[name]?.[at]) ? (table[name]?.[at] as number) : 0]));
    return [{ t: time, members, residual: finite(residual) ? residual : 0 }];
  });
}

/** An alpha of `alphas library` as the builder holds it. The real row has no tags and no lookback: they are empty. */
export function libraryOf(row: Awaited<ReturnType<typeof libraryRows>>[number]): LibraryRow {
  return {
    name: row.name,
    description: row.description,
    file: row.file,
    source_hash: row.source_hash,
    modified: row.modified,
    error: row.error,
    runs: row.runs,
    succeeded: row.succeeded,
    best_sharpe: row.best_sharpe,
    metrics: row.metrics,
    metrics_run: row.metrics_run,
    last_run: row.last_run
      ? { id: row.last_run.id, created: row.last_run.created, state: row.last_run.state, dataset: row.last_run.dataset ?? "", profile: row.last_run.profile ?? "" }
      : null,
    datasets: row.datasets,
    profiles: row.profiles,
    params: row.params.map((param) => ({ name: param.name, type: param.type, default: param.default, choices: param.choices ?? null })),
    lookback: null,
    tags: [],
    universe: { bar: "1d", markets: [], filter: { search: "", categories: [], top: null, min_value: null }, include: [], exclude: [] },
  };
}

// ------------------------------------------------------------------------------------------------------------ jobs

type Listener = (event: StrategyJobEvent) => void;

interface Live {
  job: StrategyJob;
  /** How the job ended, kept so a screen that listens late still hears it. */
  end: StrategyJobEvent | null;
  listeners: Set<Listener>;
}

const LABEL: Record<StrategyJobKind, (subject: string) => string> = {
  correlation: (subject) => `Correlation of ${subject}`,
  fit: (subject) => `Fit of ${subject}`,
  holdout: (subject) => `Look at the holdout of ${subject}`,
  reproduce: (subject) => `Reproduce ${subject}`,
  refit: (subject) => `Refit ${subject}`,
};

const COMMAND: Record<StrategyJobKind, string> = {
  correlation: "strategies fit",
  fit: "strategies fit",
  holdout: "strategies holdout",
  reproduce: "strategies reproduce",
  refit: "strategies fit",
};

function failure(kind: StrategyJobKind, job: Job): ErrorView {
  const message = job.error?.message ?? "The job failed.";
  const invalid = job.error?.kind === "STRATEGY_INVALID";
  return { code: job.error?.kind ?? "ERROR", message, problems: invalid ? problemsOfMessage(message) : [], retryable: !invalid, command: COMMAND[kind] };
}

export function createStrategiesApi(): StrategiesClient {
  const lives = new Map<string, Live>();
  /** The fits this session read, for the dataset a search for a look starts from. */
  const fits = new Map<string, StrategyFit>();
  /** The newest look of a fit, when a saved version or a job of this session named it. */
  const looks = new Map<string, string | StrategyHoldout>();

  const emit = (live: Live, event: StrategyJobEvent) => {
    if (event.type !== "progress") {
      live.end = event;
    }
    live.listeners.forEach((listener) => listener(event));
  };

  const begin = (kind: StrategyJobKind, subject: string, argv: string[]): Promise<StrategyJob> => {
    const live: Live = { job: { id: "", kind, label: LABEL[kind](subject), percent: 0 }, end: null, listeners: new Set() };
    live.job = { ...live.job, id: startStrategyJob(kind, live.job.label, argv, {
      onEvent: (event) => {
        if (event.event === "progress" && finite(event.percent)) {
          live.job = { ...live.job, percent: Math.round(event.percent) };
          emit(live, { type: "progress", job: live.job });
        }
      },
      onDone: (job) => {
        if (job.state === "cancelled") {
          emit(live, { type: "cancelled", job: live.job });
        } else if (job.state === "succeeded" && job.result) {
          live.job = { ...live.job, percent: 100 };
          if (kind === "holdout") {
            const holdout = job.result as unknown as StrategyHoldout;
            looks.set(holdout.fit_run, holdout);
            emit(live, { type: "done", job: live.job, result: { kind, holdout } });
          } else {
            const fit = job.result as unknown as StrategyFit;
            fits.set(fit.run, fit);
            emit(live, { type: "done", job: live.job, result: { kind, fit } });
          }
        } else {
          emit(live, { type: "failed", job: live.job, error: failure(kind, job) });
        }
      },
    }) };
    lives.set(live.job.id, live);
    return Promise.resolve(live.job);
  };

  const fitRun = async (run: string, signal?: AbortSignal): Promise<StrategyFit> => {
    signal?.throwIfAborted();
    const fit = (await showRun(run)).run.metrics as unknown as StrategyFit;
    fits.set(run, fit);
    return fit;
  };

  /** The newest look at a fit: the one a saved version or a job named, else the newest look run that names the fit. */
  const lookOf = async (run: string, signal?: AbortSignal): Promise<StrategyHoldout | null> => {
    signal?.throwIfAborted();
    const known = looks.get(run);
    if (known && typeof known !== "string") {
      return known;
    }
    const readLook = async (id: string): Promise<StrategyHoldout | null> => {
      const metrics = (await showRun(id)).run.metrics as unknown as StrategyHoldout | null;
      return metrics && metrics.fit_run === run ? metrics : null;
    };
    if (typeof known === "string") {
      return readLook(known);
    }
    const dataset = fits.get(run)?.data.dataset;
    const listed = await runsList({ kind: "strategy_holdout", state: "succeeded", dataset, page_size: 10 });
    for (const row of listed.runs) {
      const found = await readLook(row.id);
      if (found) {
        looks.set(run, found);
        return found;
      }
    }
    return null;
  };

  return {
    list: (signal, period) =>
      guard(async () => {
        signal?.throwIfAborted();
        if (!period) {
          return strategiesList();
        }
        const bounds = periodBounds(period, Date.now());
        return run<ListedView>(["strategies", "list", ...opt("since", bounds.since), ...opt("until", bounds.until)]);
      }, "strategies list"),

    choices: (signal) =>
      guard(async (): Promise<BuilderOptions> => {
        signal?.throwIfAborted();
        const [library, held, profiles, listed] = await Promise.all([libraryRows(), datasetsList(), profilesList(), strategiesList()]);
        const datasets = held.flatMap((entry): BuilderDataset[] =>
          entry.valid && entry.interval && entry.start && entry.end
            ? [
                {
                  id: entry.id,
                  interval: entry.interval,
                  start: entry.start.slice(0, 10),
                  end: entry.end.slice(0, 10),
                  venue: entry.source && entry.market ? { source: entry.source, market: entry.market } : null,
                  symbols: entry.symbols,
                },
              ]
            : [],
        );
        const choices: BuilderChoices = {
          datasets,
          profiles: profiles.flatMap((row) => (row.valid ? [{ id: row.id, currency: text(row.profile?.currency) }] : [])),
          library: library.map(libraryOf),
        };
        return { choices, names: listed.items.map((row) => row.name) };
      }, "alphas library"),

    fitCorrelation: (request) => guard(() => begin("correlation", plural(request.candidates.length, "candidate"), fitArgv(request, "correlation")), "strategies fit"),
    fit: (request) => guard(() => begin("fit", plural(request.candidates.length, "candidate"), fitArgv(request, null)), "strategies fit"),
    holdout: (run) => guard(() => begin("holdout", run, holdoutArgv(run)), "strategies holdout"),
    reproduce: (version) => guard(() => begin("reproduce", version, reproduceArgv(version)), "strategies reproduce"),
    refit: (version, end) => guard(() => begin("refit", version, refitArgv(version, end)), "strategies fit"),

    save: (run, name, note) => guard(() => strategiesSave(run, name, note), "strategies save"),

    fitRun: (run, signal) => guard(() => fitRun(run, signal), "runs show"),
    lookOf: (run, signal) => guard(() => lookOf(run, signal), "runs show"),

    series: <W extends SeriesName>(run: string, what: W, options?: { maxPoints?: number | undefined }, signal?: AbortSignal) =>
      guard(async (): Promise<SeriesData[W]> => {
        signal?.throwIfAborted();
        const table = await runSeries<Table>(run, what, what === "weights" ? [] : ["--max-points", options?.maxPoints ?? CURVE_POINTS]);
        const shaped: SeriesData = {
          equity: what === "equity" ? equityPoints(table) : [],
          equal_weight: what === "equal_weight" ? equityPoints(table) : [],
          weights: what === "weights" ? weightRows(table) : [],
          contributions: what === "contributions" ? contributionPoints(table) : [],
        };
        return shaped[what];
      }, "runs series"),

    show: (name, version, signal) =>
      guard(async (): Promise<StrategyShow> => {
        signal?.throwIfAborted();
        const shown = await strategiesShow(name, version);
        const newest = shown.version.looks.at(-1);
        if (newest) {
          looks.set(shown.version.fit_run, newest.run);
        }
        return shown;
      }, "strategies show"),

    diff: (a, b, signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        return strategiesDiff(a, b);
      }, "strategies diff"),

    cancel: (id) =>
      guard(async () => {
        const live = lives.get(id);
        if (!live) {
          throw apiError("NOT_HERE", "This job was started in another window. Stop it there.", { command: "strategies" });
        }
        cancelJob(id);
        return live.job;
      }, "strategies"),

    subscribe: (id, onEvent) => {
      const live = lives.get(id);
      if (!live) {
        return () => undefined;
      }
      live.listeners.add(onEvent);
      if (live.end) {
        onEvent(live.end);
      } else if ((live.job.percent ?? 0) > 0) {
        onEvent({ type: "progress", job: live.job });
      }
      return () => live.listeners.delete(onEvent);
    },
  };
}
