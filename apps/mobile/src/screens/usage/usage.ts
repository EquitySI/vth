import type { UsageRowInfo, UsageSummaryResult } from "../../api/types";
import { formatCount, formatMoney } from "../shared/format";

// What Usage does with the rows of the computer: the start of a period, its three sums and what they leave out, and the words of
// each figure. A value that the computer did not give is "Not known", never 0. Pure functions.

export const USAGE_PERIODS = ["today", "week", "month"] as const;
export type UsagePeriod = (typeof USAGE_PERIODS)[number];

const PERIOD: Readonly<Record<UsagePeriod, { label: string; days: number }>> = {
  today: { label: "Today", days: 1 },
  week: { label: "7 days", days: 7 },
  month: { label: "30 days", days: 30 },
};
export const PERIODS = USAGE_PERIODS.map((value) => ({ value, label: PERIOD[value].label }));

/** How often Usage reads again while it is in front. */
export const USAGE_MS = 30_000;

/** The key of the turns whose harness the computer did not store. */
const NO_HARNESS = "unknown";

/** When a period starts: at midnight where this device is. Today is the last of the 7 and of the 30 days. */
export function startOf(period: UsagePeriod, now: Date): string {
  return new Date(now.getFullYear(), now.getMonth(), now.getDate() - (PERIOD[period].days - 1)).toISOString();
}

export interface UsageTotals {
  turns: number;
  /** null: no turn said how many. */
  tokens: number | null;
  /** Some turns did not say their tokens, so the sum leaves them out. */
  tokensOpen: boolean;
  /** In US dollars at list price, of the turns whose price is known; null: none is. */
  cost: number | null;
  /** How many turns have no price. null: some have none, and the computer does not say how many. */
  unpriced: number | null;
  /** Answers without any figure. They are in no sum here, `turns` neither. */
  silent: number;
}

const add = (sum: number | null, value: number | null): number | null => (value === null ? sum : (sum ?? 0) + value);

export function totalsOf({ rows, unknown_turns: silent }: UsageSummaryResult): UsageTotals {
  // Nothing was used: the sums are 0 and known. An answer without figures is no such thing.
  const none = rows.length === 0 && silent === 0 ? 0 : null;
  return {
    turns: rows.reduce((sum, row) => sum + row.turns, 0),
    tokens: rows.reduce((sum, row) => [row.input_tokens, row.output_tokens, row.cache_tokens].reduce(add, sum), none),
    // Many harnesses have no cache, so that figure alone is no gap.
    tokensOpen: rows.some((row) => row.input_tokens === null || row.output_tokens === null),
    cost: rows.reduce((sum, row) => add(sum, row.cost_usd), none),
    unpriced: rows.some((row) => !row.cost_known && row.cost_usd !== null) ? null : rows.reduce((sum, row) => (row.cost_known ? sum : sum + row.turns), 0),
    silent,
  };
}

export interface HarnessUse {
  /** As the computer stores it; null: it does not know which one answered. */
  harness: string | null;
  turnsToday: number;
}

export interface Usage {
  totals: Readonly<Record<UsagePeriod, UsageTotals>>;
  /** Each harness with a turn in the 30 days. */
  harnesses: readonly HarnessUse[];
}

const turnsOf = (rows: readonly UsageRowInfo[], key: string): number => rows.find((row) => row.key === key)?.turns ?? 0;

export function usageOf(answers: Readonly<Record<UsagePeriod, UsageSummaryResult>>): Usage {
  return {
    totals: { today: totalsOf(answers.today), week: totalsOf(answers.week), month: totalsOf(answers.month) },
    harnesses: answers.month.rows.map(({ key }) => ({ harness: key === NO_HARNESS ? null : key, turnsToday: turnsOf(answers.today.rows, key) })),
  };
}

export const isUnused = ({ totals: { month } }: Usage): boolean => month.turns === 0 && month.silent === 0;

/** 2,840,000 is 2.84M: a figure of a phone has room for four digits. What rounds up to 1,000K is 1M. */
export function shortCount(value: number): string {
  const [size, unit] = value >= 999.5e6 ? [1e9, "B"] : value >= 999.5e3 ? [1e6, "M"] : value >= 1e4 ? [1e3, "K"] : [1, ""];
  return `${(value / size).toLocaleString("en-US", { maximumSignificantDigits: size === 1 ? 6 : 3 })}${unit}`;
}

const NOT_KNOWN = "Not known";

/** A cost above 0 that two decimals would write as 0. */
const CENT = 0.01;

function costText(cost: number | null): string {
  if (cost === null) {
    return NOT_KNOWN;
  }
  // A large sum breaks before its currency, not inside the word.
  return cost > 0 && cost < CENT ? "Under 0.01 USD" : formatMoney(cost, "USD").replace("\u00a0", " ");
}

function costNote({ cost, unpriced }: UsageTotals): string {
  if (cost === null) {
    return "No price";
  }
  if (unpriced === null) {
    return "Some turns have no price";
  }
  return unpriced === 0 ? "At list price" : unpriced === 1 ? "1 turn without a price" : `${formatCount(unpriced)} turns without a price`;
}

export interface Figure {
  label: string;
  value: string;
  note: string;
}

/** The three figures of a period, each with what it leaves out. */
export function figuresOf(totals: UsageTotals): Figure[] {
  const { tokens, tokensOpen, turns, silent } = totals;
  return [
    { label: "Cost", value: costText(totals.cost), note: costNote(totals) },
    { label: "Tokens", value: tokens === null ? NOT_KNOWN : shortCount(tokens), note: tokens === null ? "No turn said how many" : tokensOpen ? "Some turns did not say" : "All kinds" },
    { label: "Turns", value: formatCount(turns), note: silent > 0 ? `${formatCount(silent)} more gave no figures` : "All agents" },
  ];
}
