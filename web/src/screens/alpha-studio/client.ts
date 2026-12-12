import { alphaShow, alphaSource, alphasList, createAlpha, lintSource, newAlphaPreview, saveAlpha, saveUniverse } from "../../api/alphas";
import { ApiError as CliApiError } from "../../api/cli";
import { datasetsList, datasetsListAll } from "../../api/datasets";
import { startJob, type Job } from "../../api/jobs";
import { profilesList } from "../../api/profiles";
import { backtestArgv, runsList, showRun, startCheck, startCompare } from "../../api/runs";
import type {
  CompareResult,
  MetricMap,
  Problem,
  StudioApi,
  StudioEvent,
  StudioOpen,
  StudioSetup,
  StudioView,
  ValidateResult,
} from "../../design/contract/alphas";
import type { ErrorView } from "../../design/contract/common";
import type { MarketSymbols, Universe } from "../../design/contract/universe";
import { recipeLine, recipeOf } from "../../lib/recipe";
import { guard } from "../runs/client";
import { localMarkets, localRecipe } from "./localData";
import { TEMPLATES } from "./newAlphaModel";
import { capitalFor } from "./studioModel";

// The design's `StudioApi` over the calls of `web/src/api/alphas.ts` and `runs.ts`: what Alpha Studio and New alpha ask, in
// the commands of Spec 16 section 18.7 (`alphas show`, `source`, `save`, `lint`, `new`, `profiles list`, the streamed
// `backtest` and `check`). The answers are shaped into the design's types and nothing is computed. No mock data here.

type Obj = Record<string, unknown>;

const NO_RUN = { state: "idle", percent: 0, run_id: null, metrics: null, error: null, output: [] } as const;

/** The error of a failed job as the screens show it. `command` names the command that fetches a missing symbol, when the
 * refusal says one (`vth data download --id ...`, `vth data refresh ...`). */
export function errorOfJob(job: Pick<Job, "error">): ErrorView {
  const message = job.error?.message ?? "The run failed.";
  const command = /\bvth (data (?:download --id|refresh) \S+)/.exec(message)?.[1] ?? null;
  return { code: job.error?.kind ?? "ERROR", message, problems: [], retryable: false, command };
}

const problemsOf = (diagnostics: readonly Obj[]): Problem[] =>
  diagnostics.map((d) => ({
    line: Number(d.line ?? 1),
    // `alphas lint` counts columns from 0; the screen counts from 1.
    column: Number(d.column ?? 0) + 1,
    severity: d.severity === "error" ? "error" : "warning",
    message: String(d.message ?? ""),
    code: typeof d.code === "string" ? d.code : null,
  }));

/** The profiles of the PC that a backtest takes, with the money of each. */
async function profileChoices(): Promise<{ ids: string[]; currencies: Record<string, string | null> }> {
  const rows = (await profilesList()).filter((row) => row.valid);
  return {
    ids: rows.map((row) => row.id),
    currencies: Object.fromEntries(rows.map((row) => [row.id, typeof row.profile?.currency === "string" ? row.profile.currency : null])),
  };
}

/** The markets the datasets of this PC make (`data list --all`, which asks no network): what New alpha offers before the markets list
 * answers. */
export function readLocalMarkets(signal?: AbortSignal): Promise<MarketSymbols[]> {
  return guard(async () => {
    signal?.throwIfAborted();
    return localMarkets(await datasetsListAll());
  }, "data list");
}

/** The `--data` of `alphas new`: the universe, or for a local dataset the instruments of it, which `alphas new` takes as a recipe. */
async function dataOf(universe: Universe): Promise<Obj> {
  const recipe = localRecipe(universe, universe.markets.some((id) => id.startsWith("local:")) ? await datasetsListAll() : []);
  return recipe ?? { universe };
}

export function createStudioApi(): StudioApi {
  const listeners = new Set<(event: StudioEvent) => void>();
  const emit = (event: StudioEvent) => listeners.forEach((listener) => listener(event));

  return {
    open: (name, signal) =>
      guard(async (): Promise<StudioOpen> => {
        signal?.throwIfAborted();
        const [shown, source, choices, datasets, last] = await Promise.all([
          alphaShow(name),
          alphaSource(name),
          profileChoices(),
          datasetsList().then((rows) => rows.map((row) => row.id)),
          // What the alpha was last run on: its dataset and profile.
          runsList({ alpha: name, page_size: 1 }).then((page) => page.runs[0] ?? null),
        ]);
        signal?.throwIfAborted();
        const profile = [last?.profile, "binance_spot", choices.ids[0]].find((id): id is string => typeof id === "string" && choices.ids.includes(id)) ?? "";
        const currency = choices.currencies[profile] ?? "";
        const recipe = recipeOf(shown.data);
        const view: StudioView = {
          alpha: shown.name,
          code: source.source,
          dirty: false,
          source_hash: shown.source_hash,
          universe: shown.universe,
          dataset: shown.universe !== null || recipe !== null ? null : datasets.includes(last?.dataset ?? "") ? (last?.dataset ?? null) : (datasets[0] ?? null),
          own_data: recipe ? recipeLine(recipe) : null,
          profile,
          capital: capitalFor(currency),
          currency,
          params: Object.fromEntries(shown.params.map((param) => [param.name, param.default])),
          problems: [],
          run: { ...NO_RUN, output: [] },
          param_specs: shown.params.map((param) => ({ name: param.name, type: param.type, default: param.default, choices: param.choices ?? null })),
          etag: source.etag,
        };
        return { studio: view, options: { profiles: choices.ids, datasets, currencies: choices.currencies } };
      }, "alphas show"),

    lint: (_name, code, signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        const answer = await lintSource(code);
        return { problems: problemsOf(answer.diagnostics as unknown as Obj[]) };
      }, "alphas lint"),

    validate: (name, code, dataset, signal) =>
      guard(
        () =>
          new Promise<ValidateResult>((resolve, reject) => {
            signal?.throwIfAborted();
            startCheck({ alpha: name, source: code, dataset }, `check ${name}`, (job) => {
              if (job.state !== "succeeded") {
                reject(new CliApiError(job.error?.kind ?? "ERROR", job.error?.message ?? "The check did not finish."));
                return;
              }
              const result = job.result ?? {};
              const ok = result.causal === true;
              const message = String(result.message ?? "");
              resolve({
                ok,
                alpha: name,
                steps: [{ id: "causality", label: "No look-ahead: each bar read alone gives what the whole run gave", state: ok ? "done" : "failed", message }],
                message,
                prefix_bars_tested: null,
                prefix_mismatches: null,
                lookback_declared: null,
                lookback_measured: null,
                rows_checked: typeof result.rows_checked === "number" ? result.rows_checked : null,
              });
            });
          }),
        "check",
      ),

    save: (name, code, etag, signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        const saved = await saveAlpha(name, code, etag ?? undefined);
        return { source_hash: saved.etag, etag: saved.etag };
      }, "alphas save"),

    setUniverse: (name, universe: Universe, etag, signal) =>
      guard(async (): Promise<StudioSetup> => {
        signal?.throwIfAborted();
        const saved = await saveUniverse(name, universe, etag);
        // The file on disk has a new `data=`: the editor takes it.
        const source = await alphaSource(name);
        return {
          universe: saved.universe,
          profiles: saved.profiles,
          currency: saved.currency,
          capital: capitalFor(saved.currency),
          code: source.source,
          etag: saved.etag,
        };
      }, "alphas save"),

    run: (request, signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        let percent = 0;
        // A run with a universe sends no `--dataset`: it reads the alpha's saved universe (Spec 16 section 13.4).
        const body = {
          alpha: request.alpha,
          source: request.code,
          dataset: request.dataset ?? undefined,
          profile: request.profile,
          params: request.params,
          config: { initial_cash: request.capital },
          risk: request.risk,
        };
        const id = startJob("backtest", `backtest ${request.alpha}`, backtestArgv(body), {
          stdin: request.code,
          onEvent: (event) => {
            if (event.event === "progress") {
              percent = typeof event.percent === "number" ? event.percent : percent;
              emit({ type: "progress", run_id: null, percent, line: event.stage && event.label ? `${String(event.stage)}: ${String(event.label)}` : "" });
            } else if (event.event === "notice") {
              emit({ type: "progress", run_id: null, percent, line: String(event.message ?? "") });
            }
          },
          onDone: (job) => {
            const runId = typeof job.result?.run_id === "string" ? job.result.run_id : "";
            if (job.state !== "succeeded" || runId === "") {
              emit({ type: "failed", run_id: runId, error: errorOfJob(job), line: job.state === "cancelled" ? "Cancelled." : (job.error?.message ?? "The run failed.") });
              return;
            }
            showRun(runId).then(
              (row) => emit({ type: "finished", run_id: runId, metrics: (row.run.metrics ?? {}) as MetricMap, line: `Saved as run ${runId}.` }),
              () => emit({ type: "finished", run_id: runId, metrics: {}, line: `Saved as run ${runId}.` }),
            );
          },
        });
        return { run_id: id };
      }, "backtest"),

    compare: (request, signal) =>
      guard(
        () =>
          new Promise<CompareResult>((resolve, reject) => {
            signal?.throwIfAborted();
            startCompare(
              { alpha: request.alpha, source: request.code, dataset: request.dataset ?? undefined, profile: request.profile, params: request.params, config: { initial_cash: request.capital }, risk: request.risk },
              `compare ${request.alpha}`,
              (job) => {
                if (job.state === "succeeded" && job.result) {
                  resolve(job.result as unknown as CompareResult);
                } else {
                  reject(new Error(job.error?.message ?? "The comparison did not finish."));
                }
              },
            );
          }),
        "compare",
      ),

    subscribe: (onEvent) => {
      listeners.add(onEvent);
      return () => listeners.delete(onEvent);
    },

    templates: async () => [...TEMPLATES],

    names: (signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        return (await alphasList()).map((alpha) => alpha.name);
      }, "alphas list"),

    create: (request, signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        const made = await createAlpha({ name: request.name, template: request.template, data: await dataOf(request.universe) });
        return { name: made.name, file: made.path };
      }, "alphas new"),

    preview: (name, template, universe, signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        const shown = await newAlphaPreview({ name, template, data: universe ? await dataOf(universe) : null });
        return shown.source;
      }, "alphas new"),
  };
}
