import { alphaSource, alphasList, createAlpha, lintSource, newAlphaPreview } from "../../api/alphas";
import { ApiError as CliApiError } from "../../api/cli";
import { datasetsList, datasetsListAll } from "../../api/datasets";
import { startCheck } from "../../api/runs";
import type { Problem, StudioApi, ValidateResult } from "../../design/contract/alphas";
import type { MarketSymbols, Universe } from "../../design/contract/universe";
import { guard } from "../runs/client";
import { isLocalId, localMarkets, localRecipe } from "./localData";
import { TEMPLATES } from "./newAlphaModel";

// The parts of the design's `StudioApi` the app asks, over the calls of `web/src/api/alphas.ts` and `runs.ts`: the Code tab
// of the alpha page (`alphas source`, `lint`, and `check` for Validate) and New alpha (`alphas list`, `new`). The file is
// edited in the person's own editor; the app reads it. The answers are shaped into the design's types. No mock data here.

type Obj = Record<string, unknown>;

const problemsOf = (diagnostics: readonly Obj[]): Problem[] =>
  diagnostics.map((d) => ({
    line: Number(d.line ?? 1),
    // `alphas lint` counts columns from 0; the screen counts from 1.
    column: Number(d.column ?? 0) + 1,
    severity: d.severity === "error" ? "error" : "warning",
    message: String(d.message ?? ""),
    code: typeof d.code === "string" ? d.code : null,
  }));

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
  const recipe = localRecipe(universe, universe.markets.some(isLocalId) ? await datasetsListAll() : []);
  return recipe ?? { universe };
}

export type CodeApi = Pick<StudioApi, "lint" | "validate"> & {
  /** `alphas source NAME`: the file as it is on disk. */
  read(name: string, signal?: AbortSignal): Promise<string>;
  /** The first dataset of this PC: what Validate reads for an alpha that has no data of its own and has not run. */
  firstDataset(): Promise<string | null>;
};
export type NewAlphaApi = Pick<StudioApi, "templates" | "names" | "create" | "preview">;

export function createStudioApi(): CodeApi & NewAlphaApi {
  return {
    read: (name, signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        return (await alphaSource(name)).source;
      }, "alphas source"),

    firstDataset: () => guard(async () => (await datasetsList())[0]?.id ?? null, "data list"),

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
