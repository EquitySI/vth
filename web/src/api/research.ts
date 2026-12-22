/** The `vth` commands of Research's period, summary, run returns and optimizations: one function per command the
 *  Research pages use (`research summary`, `runs list --since --until`, `runs series --what returns`, `runs steps`,
 *  `runs export`). Each returns what the command answers; nothing here is computed or made up. */
import type { Period } from "../design/contract/researchHome";
import { QUICK_PERIODS, dayOf, periodWindow } from "../design/primitives/period";
import { opt, run } from "./cli";
import type { RunRow } from "./runs-types";

/** The most trials one optimization page reads (the design's cap: a grid above it asks first). */
export const TRIAL_CAP = 200;
/** The trials whose equity curve an optimization keeps (`--top-k-artifacts`, default 5). */
export const CURVED_TRIALS = 5;

/** `--since` and `--until` of a period: a quick range is the instant `days` back from now, a custom one its two whole
 * UTC days (the CLI reads a day as the whole day for `--until`); all time is neither. */
export interface PeriodBounds {
  since: string | null;
  until: string | null;
}

const UTC_SECONDS = (ms: number) => `${new Date(ms).toISOString().slice(0, 19)}Z`;

export function periodBounds(period: Period, now: Date | number): PeriodBounds {
  if (period.kind === "custom") {
    return { since: period.from, until: period.to };
  }
  const window = periodWindow(period, now);
  return { since: window.from === null ? null : UTC_SECONDS(window.from), until: null };
}

const bounds = (b: PeriodBounds) => [...opt("since", b.since), ...opt("until", b.until)];

// -- research summary -------------------------------------------------------------------------

/** One alpha's latest succeeded backtest inside the window, as `runs.metrics_json` stored it. */
export interface SummaryLatest {
  id: string;
  kind: string;
  state: string;
  created: string;
  dataset: string | null;
  profile: string | null;
  metrics: Record<string, number | null> | null;
}

export interface SummaryAlpha {
  alpha: string;
  runs: number;
  failed: number;
  last_run_at: string | null;
  latest: SummaryLatest | null;
}

/** `vt.research.summary.v1`. */
export interface ResearchSummary {
  since: string | null;
  until: string | null;
  runs: { total: number; in_window: number; by_state: Record<string, number>; by_kind: Record<string, number> };
  alphas: { ran: number; items: SummaryAlpha[] };
  strategies: { total: number; created: number; versions: number };
  /** Each UTC day with a run, oldest first. */
  days: { day: string; runs: number; failed: number }[];
}

export const researchSummary = (b: PeriodBounds) => run<ResearchSummary>(["research", "summary", ...bounds(b)]);

// -- runs in a period -------------------------------------------------------------------------

export interface PeriodRunsFilter {
  alpha?: string | undefined;
  dataset?: string | undefined;
  profile?: string | undefined;
  /** Text in the run's id, alpha, dataset or profile (`--query`). */
  query?: string | undefined;
  state?: string | undefined;
  kind?: string | undefined;
  sort?: string | undefined;
  desc?: boolean | undefined;
  page?: number | undefined;
  page_size?: number | undefined;
}

/** `runs list` with the period's bounds (`vt.runs.list.v1`). */
export const runsInPeriod = (f: PeriodRunsFilter, b: PeriodBounds) =>
  run<{ total: number; page: number; page_size: number; items: RunRow[] }>([
    "runs", "list",
    ...opt("alpha", f.alpha), ...opt("dataset", f.dataset), ...opt("profile", f.profile), ...opt("state", f.state), ...opt("kind", f.kind), ...opt("query", f.query),
    ...opt("sort", f.sort), ...(f.desc === false ? ["--asc"] : []), ...opt("page", f.page), ...opt("page-size", f.page_size),
    ...bounds(b),
  ]);

// -- the daily returns of a run ---------------------------------------------------------------

/** `runs series ID --what returns` (`vt.runs.series.v1`): one row per trading day in the profile's time zone. `return`
 * is a share (0.004 is +0.4 %); the first day is measured against the initial cash. */
export interface RunReturns {
  timezone: string;
  currency: string | null;
  initial_cash: number;
  days: number;
  date: string[];
  equity: number[];
  return: number[];
}

const numbers = (value: unknown): number[] => (Array.isArray(value) ? value.map((item) => (typeof item === "number" ? item : Number.NaN)) : []);

/** The answer as the charts read it: columns that are missing or of unequal length leave no day to draw. */
export function returnsOf(answer: Partial<Record<keyof RunReturns, unknown>>): RunReturns {
  const date = Array.isArray(answer.date) ? answer.date.map(String) : [];
  const equity = numbers(answer.equity);
  const daily = numbers(answer.return);
  const cash = typeof answer.initial_cash === "number" && answer.initial_cash > 0 ? answer.initial_cash : null;
  const whole = cash !== null && equity.length === date.length && daily.length === date.length;
  return {
    timezone: typeof answer.timezone === "string" ? answer.timezone : "UTC",
    currency: typeof answer.currency === "string" ? answer.currency : null,
    initial_cash: cash ?? 0,
    days: whole ? date.length : 0,
    date: whole ? date : [],
    equity: whole ? equity : [],
    return: whole ? daily : [],
  };
}

export const runReturns = async (id: string) => returnsOf(await run<Partial<Record<keyof RunReturns, unknown>>>(["runs", "series", id, "--what", "returns"]));

// -- the trials of an optimization -------------------------------------------------------------

/** One step of `runs steps` with its trial id `<run>#<index>` and the run that keeps its curve (null for most). */
export interface RawTrial {
  id: string;
  curve_run: string | null;
  index: number;
  params: Record<string, unknown>;
  train: number | null;
  test: number | null;
  trades: number | null;
  eligible: boolean;
  rank: number | null;
  error?: string | null;
  train_metrics: Record<string, number | null> | null;
  test_metrics: Record<string, number | null> | null;
}

export interface RawTrials {
  total: number;
  page: number;
  page_size: number;
  objective: string;
  /** How many trials have finished; equal to `total` once the run has. */
  done?: number;
  steps: RawTrial[];
}

/** `runs steps ID --sort rank --page-size N`: the trials best first, at most `size`. */
export const optimizationTrials = (id: string, size = TRIAL_CAP) =>
  run<RawTrials>(["runs", "steps", id, "--sort", "rank", "--page", 1, "--page-size", size]);

/** The newest trials of a run that is going, at most twice TRIAL_CAP: its last page and the one before. While it runs,
 * `runs steps` answers the trials it has finished in the order it tried them, with how many those are (`done`). */
export async function newestTrials(id: string): Promise<RawTrials> {
  const page = (number: number) => run<RawTrials>(["runs", "steps", id, "--sort", "rank", "--page", number, "--page-size", TRIAL_CAP]);
  const first = await page(1);
  const last = Math.ceil((first.done ?? first.steps.length) / TRIAL_CAP);
  if (last <= 1) {
    return first;
  }
  const [before, end] = await Promise.all([last === 2 ? first : page(last - 1), page(last)]);
  return { ...end, steps: [...before.steps, ...end.steps] };
}

/** The equity curve a trial of the best few keeps: `runs export ID --what equity --step RANK --variant V --format json`. */
export async function trialCurve(id: string, rank: number, variant: string): Promise<Record<string, (string | number | null)[]>> {
  const out = await run<{ what: string; content?: string }>(["runs", "export", id, "--what", "equity", "--step", rank, "--variant", variant, "--format", "json"]);
  const parsed: unknown = JSON.parse(out.content ?? "{}");
  return parsed !== null && typeof parsed === "object" ? (parsed as Record<string, (string | number | null)[]>) : {};
}

/** The UTC day of the first run there is, for the earliest day a custom period can start: the oldest of `runs list`. */
export async function firstRunDay(): Promise<string | null> {
  const out = await run<{ items: RunRow[] }>(["runs", "list", "--asc", "--page-size", 1]);
  const created = out.items[0]?.created;
  return typeof created === "string" && created.length >= 10 ? created.slice(0, 10) : null;
}

/** "last 7 days" as the number of days it spans back from today, or null for all time and a custom range. */
export function quickDays(period: Period): number | null {
  return period.kind === "quick" ? (QUICK_PERIODS.find((entry) => entry.id === period.id)?.days ?? null) : null;
}

export const today = (now: Date | number) => dayOf(now);
