import { libraryRows } from "../../api/alphas";
import { OPTIMIZE_LIST_CAP, optimizationTrials, periodBounds, runsInPeriod } from "../../api/research";
import type { RunRow } from "../../api/runs-types";
import type { OptimizeState } from "../../design/contract/optimize";
import type { Period } from "../../design/contract/researchHome";
import { guard } from "../runs/client";
import { numberOrNull, splitOf } from "./client";
import { shownRows, sortsByFigure } from "./list";
import { trialOf } from "./trials";
import type { OptimizeListApi, OptimizeListPage, OptimizeRunRow, TrialMetrics } from "./types";

// The list of optimizations over the commands: `runs list --kind optimization` with the bounds of the Research period
// (the newest OPTIMIZE_LIST_CAP of them), then, for the rows of the page that finished, the best trial of each
// (`runs steps ID --sort rank --page-size 1`) for its figures. Search, sort and page are done here, on what was read; a
// sort by a figure of the best trial uses the stored objective until the page's figures are read.

const STATES: readonly string[] = ["running", "succeeded", "failed", "cancelled"];
/** How many best trials are read at once. */
const AT_ONCE = 6;

export function optimizeRowOf(row: RunRow): OptimizeRunRow {
  const metrics = row.metrics ?? {};
  const request = row.request ?? {};
  const best = metrics.best_params;
  const size = numberOrNull(metrics.combinations) ?? numberOrNull((row.diagnostics ?? {}).combinations);
  return {
    id: row.id,
    alpha: row.alpha ?? "",
    started: row.created,
    state: (STATES.includes(row.state) ? row.state : "failed") as OptimizeState,
    objective: String(metrics.objective ?? request.objective ?? "sharpe_ratio"),
    profile: row.profile ?? "",
    dataset: row.dataset ?? "",
    trials: size,
    split: splitOf(request),
    best_params: best !== null && typeof best === "object" && !Array.isArray(best) ? (best as Record<string, unknown>) : null,
    best_objective: { train: numberOrNull(metrics.best_train), test: numberOrNull(metrics.best_test) },
    best_train: null,
    best_test: null,
    duration_ms: row.duration_ms,
    error: row.error,
  };
}

/** The figures of the best trial of each finished row, read a few at a time; a row whose read fails keeps none. */
async function withBestFigures(rows: OptimizeRunRow[], signal?: AbortSignal): Promise<OptimizeRunRow[]> {
  const out = rows.slice();
  const wanted = rows.map((row, at) => ({ row, at })).filter(({ row }) => row.state === "succeeded");
  for (let start = 0; start < wanted.length; start += AT_ONCE) {
    signal?.throwIfAborted();
    await Promise.all(
      wanted.slice(start, start + AT_ONCE).map(async ({ row, at }) => {
        try {
          const answer = await optimizationTrials(row.id, 1);
          const raw = answer.steps[0];
          if (raw && raw.rank !== null) {
            const best = trialOf(raw, row.id);
            const train: TrialMetrics = best.train;
            out[at] = { ...row, best_train: train, best_test: best.test, best_params: row.best_params ?? best.params };
          }
        } catch {
          // The row keeps its stored figures: its objective on each side.
        }
      }),
    );
  }
  return out;
}

export function createOptimizeListApi(period: Period, now: () => number = Date.now): OptimizeListApi {
  return {
    list: (query, signal) =>
      guard(async (): Promise<OptimizeListPage> => {
        signal?.throwIfAborted();
        const bounds = periodBounds(period, now());
        const answer = await runsInPeriod({ kind: "optimization", page_size: OPTIMIZE_LIST_CAP }, bounds);
        const rows = answer.items.map(optimizeRowOf);
        const alphas = [...new Set(rows.map((row) => row.alpha).filter((name) => name !== ""))].sort();
        const shown = shownRows(query.alpha ? rows.filter((row) => row.alpha === query.alpha) : rows, query);
        const first = (query.page - 1) * query.page_size;
        const read = await withBestFigures(shown.slice(first, first + query.page_size), signal);
        // A sort by a figure orders the page again by the figures its rows now have.
        const items = sortsByFigure(query) ? shownRows(read, query) : read;
        const bounded = bounds.since !== null || bounds.until !== null;
        const store = answer.total === 0 && bounded ? (await runsInPeriod({ kind: "optimization", page_size: 1 }, { since: null, until: null })).total : null;
        return {
          total: shown.length,
          page: query.page,
          page_size: query.page_size,
          items,
          alphas,
          capped: answer.total > rows.length,
          store_total: store,
        };
      }, "runs list"),
    alphas: (signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        const rows = await libraryRows();
        return rows.filter((row) => row.error === null).map((row) => row.name);
      }, "alphas library"),
  };
}
