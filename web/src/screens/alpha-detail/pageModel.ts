import type { RunRow } from "../../api/runs-types";
import type { MetricMap } from "../../design/contract/alphas";
import type { RunState } from "../../design/contract/runs";

// What the alpha page (`/research/alphas/:name`) keeps and works out: the tab of the address, the address of each tab,
// and the runs of the alpha as the table draws them. Pure functions, so each has a test; the containers wire them.

export type PageTab = "results" | "setup" | "optimize" | "code";

const TAB_IDS: readonly PageTab[] = ["results", "setup", "optimize", "code"];

/** The tabs the page shows. Code stays hidden until the address opens it: the page is about the results first. */
export function pageTabs(active: PageTab): { id: PageTab; label: string }[] {
  const shown: { id: PageTab; label: string }[] = [
    { id: "results", label: "Results" },
    { id: "setup", label: "Setup" },
    { id: "optimize", label: "Optimize" },
  ];
  return active === "code" ? [...shown, { id: "code", label: "Code" }] : shown;
}

/** `?tab=` of the address; Results when it is missing or unknown. An address the Studio wrote (`?panel=`, `?run=`) opens
 * the code, as it did before the page had tabs. */
export function pageTabOf(query: URLSearchParams): PageTab {
  const named = query.get("tab");
  const found = TAB_IDS.find((tab) => tab === named);
  if (found) {
    return found;
  }
  return query.has("panel") || query.has("run") ? "code" : "results";
}

/** The address of one tab of the alpha. Results is the page itself. */
export function pageAddress(name: string, tab: PageTab): string {
  const base = `/research/alphas/${encodeURIComponent(name)}`;
  return tab === "results" ? base : `${base}?tab=${tab}`;
}

export const runAddress = (id: string) => `/research/runs/${encodeURIComponent(id)}`;

// ------------------------------------------------------------------------------------------ the runs

export type PageRunKind = "backtest" | "optimization" | "book";

/** A run of the alpha, as the runs table draws it. */
export interface PageRun {
  id: string;
  kind: PageRunKind;
  created: string;
  state: RunState;
  params: Record<string, unknown>;
  /** The days the run covers, "2024-01-02"; empty when the request names none. */
  from: string;
  to: string;
  profile: string;
  dataset: string;
  metrics: MetricMap | null;
  error: string | null;
}

const STATES: readonly RunState[] = ["running", "succeeded", "failed", "cancelled"];

const day = (value: unknown): string => (typeof value === "string" ? value.slice(0, 10) : "");

const objectOf = (value: unknown): Record<string, unknown> =>
  value !== null && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};

function metricsOf(value: unknown): MetricMap | null {
  const metrics = objectOf(value);
  const out: MetricMap = {};
  for (const [key, entry] of Object.entries(metrics)) {
    if (typeof entry === "number" || entry === null) {
      out[key] = entry;
    }
  }
  return Object.keys(out).length > 0 ? out : null;
}

/** A row of `runs list --alpha NAME`: its kind, period, profile and parameters as the request recorded them. */
export function pageRunOf(row: RunRow): PageRun {
  const request = objectOf(row.request);
  const range = objectOf(request.range);
  const kind: PageRunKind = row.kind.startsWith("optim") ? "optimization" : row.book ? "book" : "backtest";
  return {
    id: row.id,
    kind,
    created: row.created,
    state: STATES.includes(row.state as RunState) ? (row.state as RunState) : "failed",
    params: objectOf(request.params),
    from: day(range.from ?? request.start),
    to: day(range.to ?? request.end),
    profile: row.profile ?? "",
    dataset: row.dataset ?? "",
    metrics: kind === "optimization" ? null : metricsOf(row.metrics),
    error: row.error ?? null,
  };
}

/** The newest backtest that finished: its numbers and curves are the page's. */
export function latestOf(runs: readonly PageRun[]): PageRun | null {
  return runs.find((run) => run.kind !== "optimization" && run.state === "succeeded") ?? null;
}

/** The newest run failed and no later backtest succeeded. */
export function failedOf(runs: readonly PageRun[]): PageRun | null {
  const newest = runs.find((run) => run.kind !== "optimization" && run.state !== "running");
  return newest && newest.state === "failed" ? newest : null;
}

/** Rows a page of the runs table holds. */
export const RUNS_PER_PAGE = 10;

export function runsPage<T>(runs: readonly T[], page: number): { rows: T[]; page: number; pages: number } {
  const pages = Math.max(1, Math.ceil(runs.length / RUNS_PER_PAGE));
  const at = Math.min(Math.max(1, page), pages);
  return { rows: runs.slice((at - 1) * RUNS_PER_PAGE, at * RUNS_PER_PAGE), page: at, pages };
}

/** Parameters shown as `k=v` chips, the first `cap` of them, and how many more there are. */
export const PARAM_CHIPS = 3;

export function paramText(value: unknown): string {
  return Array.isArray(value) ? value.join("..") : typeof value === "object" && value !== null ? JSON.stringify(value) : String(value);
}

export function paramChips(params: Readonly<Record<string, unknown>>, cap: number = PARAM_CHIPS): { shown: string[]; more: number; all: string } {
  const all = Object.entries(params).map(([key, value]) => `${key}=${paramText(value)}`);
  return { shown: all.slice(0, cap), more: Math.max(0, all.length - cap), all: all.join(", ") };
}

export const KIND_WORDS: Record<PageRunKind, string> = { backtest: "Backtest", optimization: "Optimization", book: "Book" };

export function periodText(from: string, to: string): string {
  return from === "" ? "-" : `${from} to ${to}`;
}
