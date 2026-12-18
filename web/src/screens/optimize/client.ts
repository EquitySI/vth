import { libraryRows } from "../../api/alphas";
import { run as runCli } from "../../api/cli";
import { datasetsList } from "../../api/datasets";
import { cancelJob, startJob, type Job } from "../../api/jobs";
import { profilesList } from "../../api/profiles";
import { optimizeJobArgv, optimizePreview, runsList, showRun } from "../../api/runs";
import type { OptimizeBody } from "../../api/runs-types";
import { apiError } from "../../design/contract/common";
import type {
  AlphaData,
  AlphaParam,
  GridParam,
  OptimizeAlpha,
  OptimizeApi,
  OptimizeEvent,
  OptimizeOptions,
  OptimizeProgress,
  OptimizePreview,
  OptimizeRequest,
  OptimizeView,
  OverfitSummary,
  ParamType,
  Split,
} from "../../design/contract/optimize";
import type { StepsPage } from "../../design/contract/runs";
import { guard, runOf, stepsOf } from "../runs/client";

// The design's `OptimizeApi` over the commands of Spec 16 section 18.11: `alphas library`, `profiles list` and
// `metrics list` for the form, `optimize --preview` for the combination count, the streamed `optimize` for the
// run, then `runs show` and `runs steps` for its result. The optimization runs on the PC, as built; nothing else is
// called. Nothing here is mock data.

const DAY = /^\d{4}-\d{2}-\d{2}/;
const day = (text: unknown): string => (typeof text === "string" && DAY.test(text) ? text.slice(0, 10) : "");

const PARAM_TYPES: readonly string[] = ["int", "float", "bool", "str"];
const paramType = (type: string): ParamType => (PARAM_TYPES.includes(type) ? (type as ParamType) : "str");

/** The `--grid` text of one row: `[1,2,3]`, `8..16:2` or the one value. */
export function gridText(row: GridParam): string {
  if (row.mode === "range") {
    const [from, to, step] = row.values;
    return `${String(from)}..${String(to)}:${String(step)}`;
  }
  if (row.mode === "list") {
    return `[${row.values.map(String).join(",")}]`;
  }
  return String(row.values[0] ?? "");
}

/** One stored `--grid` value as a row of the form: the reverse of `gridText`. */
export function gridRowOf(param: string, spec: unknown): GridParam {
  if (Array.isArray(spec)) {
    return { param, mode: spec.length === 1 ? "fixed" : "list", values: spec };
  }
  const text = String(spec).trim();
  if (text.startsWith("[") && text.endsWith("]")) {
    const values = text
      .slice(1, -1)
      .split(",")
      .map((item) => scalar(item.trim()))
      .filter((item) => item !== "");
    return { param, mode: values.length === 1 ? "fixed" : "list", values };
  }
  const range = /^(-?[\d.]+)\.\.(-?[\d.]+)(?::(-?[\d.]+))?$/.exec(text);
  if (range) {
    return { param, mode: "range", values: [Number(range[1]), Number(range[2]), range[3] === undefined ? 1 : Number(range[3])] };
  }
  return { param, mode: "fixed", values: [scalar(text)] };
}

function scalar(text: string): unknown {
  if (text === "true" || text === "false") {
    return text === "true";
  }
  return text !== "" && Number.isFinite(Number(text)) ? Number(text) : text;
}

/** What the form sends, as the options of `optimize` (Spec 12 section 3): the share the search uses is `1 - test_frac`. */
export function bodyOf(request: OptimizeRequest, dataset: string | null): OptimizeBody {
  const { split } = request;
  return {
    alpha: request.alpha,
    dataset,
    profile: request.profile,
    objective: request.objective,
    range: { from: request.start, to: request.end },
    grid: Object.fromEntries(request.grid.map((row) => [row.param, gridText(row)])),
    constraint: request.constraint,
    min_trades: request.min_trades,
    max_combos: request.max_combos,
    jobs: request.jobs,
    ...(split.mode === "fraction" ? { test_frac: Math.round((1 - Number(split.value)) * 1e6) / 1e6 } : {}),
    ...(split.mode === "date" ? { test_start: String(split.value) } : {}),
    ...(split.mode === "off" ? { no_split: true } : {}),
  };
}

export const splitOf = (request: Record<string, unknown>): Split => {
  if (request.no_split === true) {
    return { mode: "off", value: null };
  }
  if (typeof request.test_start === "string" && request.test_start !== "") {
    return { mode: "date", value: request.test_start };
  }
  const frac = typeof request.test_frac === "number" ? request.test_frac : 0.3;
  return { mode: "fraction", value: Math.round((1 - frac) * 1e4) / 1e4 };
};

export const numberOrNull = (value: unknown): number | null => (typeof value === "number" && Number.isFinite(value) ? value : null);

/** The overfitting indicators of a finished optimization, as `runs show` stores them in its metrics. */
export function summaryOf(metrics: Record<string, unknown> | null): OverfitSummary | null {
  if (!metrics || typeof metrics.objective !== "string") {
    return null;
  }
  return {
    objective: metrics.objective,
    combinations: numberOrNull(metrics.combinations) ?? 0,
    eligible: numberOrNull(metrics.eligible) ?? 0,
    best_train: numberOrNull(metrics.best_train),
    best_test: numberOrNull(metrics.best_test),
    rank_correlation: numberOrNull(metrics.rank_correlation),
    test_percentile_of_best: numberOrNull(metrics.test_percentile_of_best),
    split_time: typeof metrics.split_time === "string" ? metrics.split_time : null,
    in_sample_only: metrics.in_sample_only === true,
    warning: typeof metrics.warning === "string" ? metrics.warning : null,
  };
}

/** "3/60 {'lookback': 12}": the search's progress line of the streamed `optimize`. */
export function progressOf(label: string): OptimizeProgress | null {
  const found = /^(\d+)\/(\d+)\b/.exec(label);
  return found ? { done: Number(found[1]), total: Number(found[2]), best: null, best_value: null } : null;
}

type Listener = (event: OptimizeEvent) => void;

interface Live {
  jobId: string;
  last: OptimizeProgress | null;
  listeners: Set<Listener>;
}

/** The recipe of an alpha's data: its instruments (or the markets of its universe), and the days it asks for. */
function recipeData(recipe: Record<string, unknown>, today: string): AlphaData {
  const instruments = Array.isArray(recipe.instruments) ? recipe.instruments.map(String) : [];
  const universe = recipe.universe as { markets?: unknown } | undefined;
  const markets = Array.isArray(universe?.markets) ? universe.markets.map(String) : [];
  return {
    datasets: instruments.length > 0 ? instruments : markets,
    symbols: instruments.length,
    start: day(recipe.start),
    end: day(recipe.end) || today,
  };
}

export interface OptimizeClient extends OptimizeApi {
  /** The dataset a request runs on when its alpha has no data recipe: the one its last run used. */
  datasetOf(alpha: string): string | null;
}

export function createOptimizeApi(now: () => Date = () => new Date()): OptimizeClient {
  const datasets = new Map<string, string | null>();
  const lives = new Map<string, Live>();

  const emit = (id: string, event: OptimizeEvent) => lives.get(id)?.listeners.forEach((listener) => listener(event));

  async function runningIds(): Promise<Set<string>> {
    const out = await runsList({ kind: "optimization", state: "running", page_size: 20 });
    return new Set(out.runs.map((row) => row.id));
  }

  return {
    datasetOf: (alpha) => datasets.get(alpha) ?? null,

    options: (signal) =>
      guard(async (): Promise<OptimizeOptions> => {
        signal?.throwIfAborted();
        const [rows, profiles, metrics, held] = await Promise.all([
          libraryRows(),
          profilesList(),
          runCli<{ items: { key: string; description: string }[] }>(["metrics", "list"]),
          datasetsList(),
        ]);
        const today = now().toISOString().slice(0, 10);
        datasets.clear();
        const alphas = rows
          .filter((row) => row.error === null)
          .map((row): OptimizeAlpha => {
            const params: AlphaParam[] = row.params.map((param) => ({
              name: param.name,
              type: paramType(param.type),
              default: param.default,
              choices: param.choices ?? null,
            }));
            let data: AlphaData;
            if (row.data) {
              datasets.set(row.name, null);
              data = recipeData(row.data, today);
            } else {
              const name = row.last_run?.dataset ?? row.datasets[0] ?? null;
              const found = held.find((dataset) => dataset.id === name);
              datasets.set(row.name, found?.id ?? null);
              data = { datasets: found ? [found.id] : [], symbols: found?.symbols.length ?? 0, start: day(found?.start), end: day(found?.end) };
            }
            return { name: row.name, description: row.description, params, data };
          });
        const objectives = [...metrics.items].sort((a, b) => Number(b.key === "sharpe_ratio") - Number(a.key === "sharpe_ratio"));
        return { alphas, profiles: profiles.filter((row) => row.valid).map((row) => row.id), objectives };
      }, "alphas library"),

    preview: (request, signal) =>
      guard(async (): Promise<OptimizePreview> => {
        signal?.throwIfAborted();
        const answer = await optimizePreview(bodyOf(request, datasets.get(request.alpha) ?? null));
        if (answer.problem) {
          const field = /constraint/i.test(answer.problem) ? "constraint" : "grid";
          throw apiError("CONFIG_ERROR", answer.problem, { problems: [{ field, message: answer.problem }], command: "optimize" });
        }
        return { combinations: answer.combinations, max_combos: request.max_combos };
      }, "optimize"),

    start: (request, signal, place) =>
      guard(
        () =>
          new Promise<{ id: string }>((resolve, reject) => {
            const body = { ...bodyOf(request, datasets.get(request.alpha) ?? null), on: place?.on };
            let settled = false;
            let runId: string | null = null;
            let jobId: string | null = null;
            let last: OptimizeProgress | null = null;
            let timer: ReturnType<typeof setTimeout> | undefined;
            const finish = (done: () => void) => {
              settled = true;
              clearTimeout(timer);
              done();
            };
            const known = runningIds().catch(() => new Set<string>());
            const adopt = (id: string, job: string) => {
              runId = id;
              const live: Live = { jobId: job, last, listeners: new Set() };
              lives.set(id, live);
            };
            const poll = async () => {
              if (settled || runId !== null || jobId === null) {
                return;
              }
              try {
                const before = await known;
                const found = [...(await runningIds())].find((id) => !before.has(id));
                if (found && !settled) {
                  adopt(found, jobId);
                  finish(() => resolve({ id: found }));
                  return;
                }
              } catch {
                // The next poll asks again; the job's own end is what reports a failure.
              }
              timer = setTimeout(() => void poll(), 300);
            };
            const onDone = (job: Job) => {
              if (runId !== null) {
                const id = runId;
                if (job.state === "failed") {
                  emit(id, { type: "failed", id, message: job.error?.message ?? "The optimization failed." });
                } else if (job.state === "cancelled") {
                  emit(id, { type: "cancelled", id });
                } else {
                  emit(id, { type: "finished", id });
                }
                return;
              }
              if (settled) {
                return;
              }
              const id = typeof job.result?.run_id === "string" ? job.result.run_id : null;
              if (job.state === "succeeded" && id) {
                finish(() => resolve({ id }));
              } else {
                const message = job.error?.message ?? "The optimization did not start.";
                finish(() => reject(apiError(job.error?.kind ?? "ERROR", message, { command: "optimize" })));
              }
            };
            jobId = startJob("optimization", `optimize ${request.alpha}`, optimizeJobArgv(body), {
              onEvent: (event) => {
                if (event.event === "notice") {
                  place?.onNotice(String(event.message ?? ""));
                }
                if (event.event !== "progress") {
                  return;
                }
                const progress = progressOf(String(event.label ?? ""));
                if (progress) {
                  last = progress;
                  if (runId !== null) {
                    const live = lives.get(runId);
                    if (live) {
                      live.last = progress;
                    }
                    emit(runId, { type: "progress", id: runId, progress });
                  }
                }
              },
              onDone,
            });
            signal?.addEventListener("abort", () => finish(() => reject(new DOMException("Aborted", "AbortError"))), { once: true });
            void poll();
          }),
        "optimize",
      ),

    show: (id, signal) =>
      guard(async (): Promise<OptimizeView> => {
        signal?.throwIfAborted();
        const shown = await showRun(id);
        const run = runOf(shown.run);
        const request = run.request;
        const grid = Object.entries((request.grid ?? {}) as Record<string, unknown>).map(([param, spec]) => gridRowOf(param, spec));
        const range = (request.range ?? {}) as { from?: unknown; to?: unknown };
        const steps: StepsPage | null = run.state === "succeeded" ? await stepsOf(id, 1).catch(() => null) : null;
        const best = steps?.steps.find((step) => step.rank === 1);
        const state = run.state;
        const live = lives.get(id);
        return {
          id,
          state,
          alpha: run.alpha,
          dataset: run.dataset,
          start: day(range.from),
          end: day(range.to),
          profile: run.profile,
          objective: String((run.metrics?.objective ?? request.objective ?? "sharpe_ratio") as string),
          grid,
          constraint: typeof request.constraint === "string" && request.constraint !== "" ? request.constraint : null,
          min_trades: numberOrNull(request.min_trades) ?? 10,
          split: splitOf(request),
          combinations: numberOrNull(run.metrics?.combinations),
          started: run.created,
          duration_ms: run.duration_ms,
          error: run.error,
          progress: state === "running" ? (live?.last ?? null) : null,
          result: state === "succeeded" ? { run_id: id, best_params: best?.params ?? null } : null,
          summary: summaryOf(run.metrics),
          steps,
        };
      }, "runs show"),

    steps: (id, page, signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        return stepsOf(id, page);
      }, "runs steps"),

    cancel: (id) =>
      guard(async () => {
        const live = lives.get(id);
        if (!live) {
          throw apiError("NOT_HERE", "This optimization was started in another window. Stop it there.", { command: "optimize" });
        }
        cancelJob(live.jobId);
        return { id };
      }, "optimize"),

    subscribe: (id, onEvent) => {
      const live = lives.get(id);
      if (!live) {
        return () => undefined;
      }
      live.listeners.add(onEvent);
      if (live.last) {
        onEvent({ type: "progress", id, progress: live.last });
      }
      return () => live.listeners.delete(onEvent);
    },
  };
}

let shared: OptimizeClient | null = null;

/** The one client of the session: an optimization started in the form is found again by the screen of its id, which
 * follows its progress through the job the form started. */
export function sharedOptimizeApi(): OptimizeClient {
  shared ??= createOptimizeApi();
  return shared;
}

/** Forget the shared client: a test starts from none. */
export function resetOptimizeApi(): void {
  shared = null;
}
