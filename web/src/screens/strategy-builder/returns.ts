import { ApiError as CliApiError } from "../../api/cli";
import type { ReturnsView } from "../../api/strategies";
import { formatDate, formatPercent, formatRatio } from "../shared/format";

// The Returns view of the builder (`strategies returns`): the daily returns of alphas that trade one symbol, side by side.
// Research only: it has no profile, is never saved and cannot run on an account. Everything here is pure: the refusal a
// problem's reason names, and the words of the answer.

/** What the builder makes: a strategy (fit, save, run) or a Returns view (look only). */
export type Product = "strategy" | "returns";

/** The reasons `strategies returns` refuses with (`details.reason`, and the `code` of each problem), in its order. */
export const RETURNS_REASONS = ["candidates", "no_backtest", "mixed_targets", "mixed_datasets", "mixed_timezones", "too_few_days"] as const;
export type ReturnsReason = (typeof RETURNS_REASONS)[number];

/** Each refusal in words: what is wrong and what to do. */
export const REFUSAL: Record<ReturnsReason, { title: string; todo: string }> = {
  candidates: {
    title: "The candidates or the target were refused",
    todo: "Tick 1 to 40 alphas, each once, and choose the one symbol they trade.",
  },
  no_backtest: {
    title: "A candidate has no backtest",
    todo: "Backtest it first on the target alone, then show the returns again.",
  },
  mixed_targets: {
    title: "The candidates trade different targets",
    todo: "Backtest each candidate on the target alone: a Returns view takes one symbol.",
  },
  mixed_datasets: {
    title: "The candidates read different datasets",
    todo: "Tick candidates backtested on one dataset.",
  },
  mixed_timezones: {
    title: "The candidates keep different time zones",
    todo: "Tick candidates whose datasets share one time zone.",
  },
  too_few_days: {
    title: "The candidates share too few days",
    todo: "Backtest them over a longer common period: the view needs at least 120 shared days.",
  },
};

export interface ReturnsRefusal {
  reason: ReturnsReason | null;
  /** The command's own words, each with the candidate it names. */
  problems: { field: string; message: string }[];
  message: string;
}

const isReason = (value: unknown): value is ReturnsReason => RETURNS_REASONS.some((reason) => reason === value);

/** The refusal of `strategies returns`, or null for another error (the PC did not answer, a bug). */
export function refusalOf(error: unknown): ReturnsRefusal | null {
  if (!(error instanceof CliApiError) || error.kind !== "STRATEGY_INVALID") {
    return null;
  }
  const problems = (error.problems as unknown[]).map((raw) => {
    const found = (typeof raw === "string" ? { message: raw } : (raw ?? {})) as { field?: unknown; message?: unknown; code?: unknown };
    return {
      field: typeof found.field === "string" ? found.field : "",
      message: typeof found.message === "string" ? found.message : String(raw),
      code: found.code,
    };
  });
  const reason = problems.map((problem) => problem.code).find(isReason) ?? null;
  return { reason, problems: problems.map(({ field, message }) => ({ field, message })), message: error.message };
}

/** The candidate a `candidates[i]` problem names. */
export function candidateOf(field: string, names: readonly string[]): string | null {
  const at = /^candidates\[(\d+)\]/.exec(field);
  return at ? (names[Number(at[1])] ?? null) : null;
}

/** "BTCUSDT, majors_1d, 2 Jan 2024 to 30 Jun 2026, 812 shared days" */
export const periodLine = (view: ReturnsView) =>
  `${view.target}, ${view.dataset}, ${formatDate(view.period.start)} to ${formatDate(view.period.end)}, ${view.period.days} shared days`;

/** A daily figure as a percent with two decimals, or a dash when there is none. */
export const dailyPercent = (value: number | null) => (value === null ? "—" : formatPercent(value, { decimals: 2 }));

/** A correlation with two decimals, or a dash for a pair with too few shared days. */
export const correlationText = (value: number | null) => (value === null ? "—" : formatRatio(value));

/** The symbols a Returns view can be of: what the datasets hold, each with the datasets it is in, and the one the address names. */
export function targetsOf(datasets: readonly { id: string; symbols: readonly string[] }[], chosen: string): { symbol: string; datasets: string[] }[] {
  const held = new Map<string, string[]>();
  for (const dataset of datasets) {
    for (const symbol of dataset.symbols) {
      held.set(symbol, [...(held.get(symbol) ?? []), dataset.id]);
    }
  }
  const target = chosen.trim();
  if (target && !held.has(target)) {
    held.set(target, []);
  }
  return [...held].map(([symbol, ids]) => ({ symbol, datasets: ids })).sort((a, b) => a.symbol.localeCompare(b.symbol));
}

/** Why "Show returns" is off, or null when it can be pressed. */
export function returnsBlocked(candidates: readonly string[], target: string): string | null {
  if (candidates.length === 0) {
    return "Tick the alphas to compare.";
  }
  if (target.trim() === "") {
    return "Choose the symbol they trade.";
  }
  return null;
}
