import type { UsageRowInfo, UsageSummaryResult } from "../../../api/types";

/** A row of `usage summary` whose turns said everything. */
export function row(key: string, turns: number, over: Partial<UsageRowInfo> = {}): UsageRowInfo {
  return { key, turns, input_tokens: turns * 1_000, output_tokens: turns * 200, cache_tokens: turns * 40_000, cost_usd: turns * 0.1, cost_known: true, ...over };
}

/** A harness that tells its tokens and never a cost. */
export const unpriced = (key: string, turns: number): UsageRowInfo => row(key, turns, { cache_tokens: null, cost_usd: null, cost_known: false });

export const answer = (rows: UsageRowInfo[], unknown_turns = 0): UsageSummaryResult => ({ by: "harness", since: null, until: null, rows, unknown_turns });

/** A computer on which three harnesses answered: one today, one of the week, one of the month. */
export const ANSWERS = {
  today: answer([row("claude", 38)]),
  week: answer([row("claude", 200), unpriced("codex", 17)], 3),
  month: answer([row("claude", 1_400), unpriced("codex", 90), row("pi", 1, { cost_usd: 0, cache_tokens: null })], 12),
};
