import type { SetupAsk } from "../../api/alphas";
import type { RunRow } from "../../api/runs-types";
import type { MetricMap } from "../../design/contract/alphas";
import type { Period } from "../../design/contract/researchHome";
import type { RunState } from "../../design/contract/runs";
import { isDefaultPeriod, periodWindow, withPeriod } from "../../design/primitives/period";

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

/** The address of one tab of the alpha. Results is the page itself. The period of the runs table goes along; the
 * default (the last 7 days) is left out. */
export function pageAddress(name: string, tab: PageTab, period?: Period): string {
  const base = `/research/alphas/${encodeURIComponent(name)}`;
  const address = tab === "results" ? base : `${base}?tab=${tab}`;
  return period && !isDefaultPeriod(period) ? withPeriod(address, period) : address;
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

/** The backtest `?from=<id>` names (Run again of a run's page), when it is one of this alpha's runs. */
export function againOf(runs: readonly PageRun[], from: string | null): PageRun | null {
  return from === null ? null : (runs.find((run) => run.id === from && run.kind === "backtest") ?? null);
}

/** What Run asks for to run `again` once more: its dataset, its days, its profile and its parameter values. */
export function againAsk(again: PageRun): SetupAsk {
  const text = (value: unknown) => (typeof value === "string" ? value : JSON.stringify(value));
  return {
    mode: "one",
    dataset: again.dataset !== "" ? again.dataset : null,
    values: Object.fromEntries(Object.entries(again.params).map(([key, value]) => [key, text(value)])),
    start: again.from !== "" ? again.from : null,
    end: again.to !== "" ? again.to : null,
    profiles: again.profile !== "" ? [again.profile] : null,
  };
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

/** The runs created inside the period, in the order they came. A quick range has no end: a run that started after the
 * page's clock last moved (the minute it reads) is inside it. */
export function runsInside<T extends { created: string }>(runs: readonly T[], period: Period, now: Date | number): T[] {
  const window = periodWindow(period, now);
  return runs.filter((run) => {
    const at = Date.parse(run.created);
    return (window.from === null || at >= window.from) && (period.kind === "quick" || at <= window.to);
  });
}

// ------------------------------------------------------------------------------------------ the versions

/** A stored source of the alpha (`alphas versions`), as the Version menu lists it. */
export interface PageVersion {
  /** The source hash. */
  id: string;
  /** "v3": the oldest stored source is v1. */
  label: string;
  saved: string;
  origin: string;
  /** The file on disk has this source. */
  current: boolean;
}

/** `alphas versions` answers newest first; the newest is the highest number. With no stored source the file's own hash
 * stands as the one version. */
export function versionsOf(items: readonly { source_hash: string; first_saved: string; origin?: string | null }[], current: string | null): PageVersion[] {
  return items.map((item, index) => ({
    id: item.source_hash,
    label: `v${items.length - index}`,
    saved: item.first_saved,
    origin: item.origin ?? "",
    current: item.source_hash === current,
  }));
}

/** The label of the version on disk: its number, or "Not stored" when the store has not kept this source yet; null when
 * the store holds no source of the alpha (the menu is not drawn). */
export function versionLabel(versions: readonly PageVersion[]): string | null {
  return versions.length === 0 ? null : (versions.find((version) => version.current)?.label ?? "Not stored");
}

/** The name Duplicate offers: `<name>_copy`, then `_copy2` and on, one no alpha has. */
export function copyName(name: string, taken: readonly string[] = []): string {
  const used = new Set(taken);
  const base = `${name}_copy`;
  if (!used.has(base)) {
    return base;
  }
  let at = 2;
  while (used.has(`${base}${at}`)) {
    at += 1;
  }
  return `${base}${at}`;
}

/** An alpha name the PC takes: lower-case letters, digits and underscores, starting with a letter. */
export const ALPHA_NAME = /^[a-z][a-z0-9_]*$/;
