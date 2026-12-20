import { alphaShow, alphaSource, universeMarkets } from "../../api/alphas";
import type { Schemas } from "../../api/client";
import { opt, run } from "../../api/cli";
import { autoEval, setAutoEval } from "../../api/evals";
import { profilesList } from "../../api/profiles";
import { periodBounds, type PeriodBounds } from "../../api/research";
import { runSeries, runsList } from "../../api/runs";
import type { RunRow } from "../../api/runs-types";
import type { AlphaDetailView, AlphaParam, AlphaRunRow, AlphasApi, LibraryRow, LibraryView, MetricMap } from "../../design/contract/alphas";
import type { UniverseApi, Universe } from "../../design/contract/universe";
import { guard, pointsOf } from "../runs/client";

// The design's `AlphasApi` over the calls of `web/src/api/alphas.ts`: what the library and an alpha's detail ask, in the
// commands of Spec 16 sections 18.4 and 18.5. The answers are shaped into the design's types and nothing is computed:
// every number shown is one `alphas library`, `alphas show`, `runs list` or `runs series` sent. No mock data here.

/** The points of the latest run's equity curve (`--max-points 300`, Spec 16 section 18.5). */
export const CURVE_POINTS = 300;
/** The runs of an alpha listed under its detail (`--page-size 20`). */
export const RUNS_SHOWN = 20;

type Obj = Record<string, unknown>;

const number = (value: unknown): number | null => (typeof value === "number" && Number.isFinite(value) ? value : null);

/** The universe of a data recipe (Spec 27 section 15.7): `null` for an alpha over `instruments`, or with no data. */
export function universeOf(data: Obj | null | undefined): Universe | null {
  const found = data?.universe as Partial<Universe> | null | undefined;
  return found && typeof found === "object" && typeof found.bar === "string" && Array.isArray(found.markets) ? (found as Universe) : null;
}

const paramOf = (param: { name: string; type: string; default: unknown; choices: unknown[] | null }): AlphaParam => ({
  name: param.name,
  type: param.type,
  default: param.default,
  choices: param.choices ?? null,
});

type LibraryAnswer = Schemas["LibraryRow"];

/** `alphas library --since --until`: each alpha with the runs created inside the period; all time sends neither. */
export async function libraryRows(bounds: PeriodBounds): Promise<LibraryAnswer[]> {
  const argv = ["alphas", "library", ...opt("since", bounds.since), ...opt("until", bounds.until)];
  return (await run<{ items: LibraryAnswer[] }>(argv)).items;
}

/** A row of `alphas library` as the screens hold it. `alphas library` serves no lookback and no tags (the schema of
 * Spec 16 section 18.4 has none), so they are empty; the universe is the recipe's, read from `data`. */
export function libraryRowOf(row: LibraryAnswer): LibraryRow {
  const last = row.last_run;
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
    last_run: last ? { id: last.id, created: last.created, state: last.state, dataset: last.dataset ?? "", profile: last.profile ?? "" } : null,
    datasets: row.datasets,
    profiles: row.profiles,
    params: row.params.map(paramOf),
    lookback: null,
    tags: [],
    universe: universeOf(row.data),
  };
}

async function optional<T>(read: () => Promise<T>): Promise<T | null> {
  try {
    return await read();
  } catch {
    return null;
  }
}

const metricsOf = (row: RunRow): MetricMap => (row.metrics ?? {}) as MetricMap;

const runRowOf = (row: RunRow): AlphaRunRow => ({
  id: row.id,
  created: row.created,
  dataset: row.dataset ?? "",
  profile: row.profile ?? "",
  state: row.state,
  sharpe_ratio: number(metricsOf(row).sharpe_ratio),
  total_return: number(metricsOf(row).total_return),
});

/** The currency of a market profile, which a value under the pointer names (Spec 16 section 17.4): `alphas show` has none. */
async function currencyOf(profile: string): Promise<string | null> {
  const rows = await profilesList();
  const currency = rows.find((row) => row.id === profile)?.profile?.currency;
  return typeof currency === "string" ? currency : null;
}

export function createAlphasApi(): AlphasApi {
  return {
    library: (signal, period) =>
      guard(async (): Promise<LibraryView> => {
        signal?.throwIfAborted();
        const bounds = period ? periodBounds(period, Date.now()) : { since: null, until: null };
        const [items, enabled] = await Promise.all([libraryRows(bounds), optional(autoEval)]);
        return { items: items.map(libraryRowOf), auto_eval: enabled?.enabled === true };
      }, "alphas library"),

    show: (name, signal) =>
      guard(async (): Promise<AlphaDetailView> => {
        signal?.throwIfAborted();
        const [shown, source, listed] = await Promise.all([alphaShow(name), alphaSource(name), runsList({ alpha: name, page_size: RUNS_SHOWN })]);
        signal?.throwIfAborted();
        // The newest run first: the latest backtest is the newest backtest that succeeded with metrics (an optimization has none of its own).
        const latest = listed.runs.find((row) => row.kind === "backtest" && row.state === "succeeded" && row.metrics !== null && row.metrics !== undefined) ?? null;
        const [table, currency] = latest
          ? await Promise.all([optional(() => runSeries(latest.id, "equity", ["--max-points", CURVE_POINTS])), latest.profile ? optional(() => currencyOf(latest.profile ?? "")) : null])
          : [null, null];
        signal?.throwIfAborted();
        return {
          name: shown.name,
          description: shown.description,
          lookback: shown.lookback,
          tags: shown.tags,
          params: shown.params.map(paramOf),
          source: { source: source.source, path: source.path, etag: source.etag },
          latest: latest ? { run_id: latest.id, metrics: metricsOf(latest) } : null,
          equity: table ? pointsOf(table, "equity") : [],
          currency,
          runs: listed.runs.map(runRowOf),
          runs_total: listed.total,
          universe: shown.universe,
        };
      }, "alphas show"),

    setAutoEval: (enabled, signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        return setAutoEval(enabled);
      }, "alphas auto-eval"),

    // The PC pushes no library events: the list is read again every 15 s (Spec 16 section 17.6).
    subscribe: () => () => undefined,
  };
}

/** The lists of the markets, which an alpha's data is counted and checked against. */
export function createUniverseApi(): Pick<UniverseApi, "markets"> {
  return {
    markets: (signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        return universeMarkets();
      }, "data markets list"),
  };
}
