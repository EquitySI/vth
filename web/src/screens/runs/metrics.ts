import type { MetricValue } from "../../design/contract/runs";
import type { Metric } from "../../design/primitives";
import { EMPTY, formatCount, formatPercent, formatRatio } from "../shared/format";
import { signTone } from "./format";

// The metrics line (Spec 16 section 17.5): the five numbers a result is judged by, in one order, with one name
// and one definition each wherever a run, an alpha, an optimization step or a paper session is summed up. A
// figure that could not be computed is a dash, never 0, and its explanation says why.

export const FIVE_LABELS = ["Return", "Sharpe", "MDD", "Fee rate / Turnover", "Win rate"] as const;

/** The definition of each item, in the words of section 17.5. */
export const FIVE_HINTS = [
  "equity at the end over the starting cash, minus 1",
  "the mean daily return above the risk-free rate, over its standard deviation, times the square root of the profile's trading days per year",
  "the largest fall of equity from its running peak, as a negative fraction",
  "fees paid over the starting cash; traded value per year over twice the mean equity",
  "the share of round trips whose realized PnL after fees is above zero",
] as const;

export const TOO_SHORT = "Too short: fewer than 20 daily returns";
export const NO_TRADES = "No trades";
export const NO_ROUND_TRIPS = "No round trips";

export type FiveKey = "return" | "sharpe" | "drawdown" | "cost" | "win";

export type Metrics = Readonly<Record<string, MetricValue | undefined>> | null | undefined;

export function numberIn(metrics: Metrics, key: string): number | null {
  const value = metrics?.[key];
  return typeof value === "number" ? value : null;
}

/** Fees paid over the start cash, then the value traded in a year over twice the mean equity. */
export function costText(metrics: Metrics): [string, string] {
  const turnover = numberIn(metrics, "turnover");
  // A turnover of a hundred times a year and more needs no decimals.
  const text = turnover === null ? EMPTY : `${turnover >= 100 ? formatCount(Math.round(turnover)) : turnover.toFixed(1)}x`;
  return [formatPercent(numberIn(metrics, "fee_rate")), text];
}

/** Each figure as the line writes it: "+18.3 %", "1.42", "-9.1 %", "0.42 % / 12.3x", "54 % of 132". */
export function fiveTexts(metrics: Metrics): Record<Exclude<FiveKey, "cost">, string> & { cost: [string, string] } {
  const win = numberIn(metrics, "win_rate");
  const trips = numberIn(metrics, "round_trips");
  const share = formatPercent(win, { decimals: 0 });
  return {
    return: formatPercent(numberIn(metrics, "total_return"), { sign: true, decimals: 1 }),
    sharpe: formatRatio(numberIn(metrics, "sharpe_ratio")),
    drawdown: formatPercent(numberIn(metrics, "max_drawdown"), { decimals: 1 }),
    cost: costText(metrics),
    win: win === null || trips === null ? share : `${share} of ${formatCount(trips)}`,
  };
}

/** Why an item has no figure, or undefined when it has one or the reason is not known. A result with no metrics
 * at all (a run that is not done) has no reason to give. */
export function missingReason(key: FiveKey, metrics: Metrics): string | undefined {
  if (!metrics) {
    return undefined;
  }
  const idle = numberIn(metrics, "trades") === 0;
  switch (key) {
    case "sharpe":
      return numberIn(metrics, "sharpe_ratio") !== null ? undefined : idle ? NO_TRADES : TOO_SHORT;
    case "win":
      return numberIn(metrics, "win_rate") !== null ? undefined : idle ? NO_TRADES : NO_ROUND_TRIPS;
    case "cost":
      return (numberIn(metrics, "fee_rate") === null || numberIn(metrics, "turnover") === null) && idle ? NO_TRADES : undefined;
    case "return":
      return numberIn(metrics, "total_return") === null && idle ? NO_TRADES : undefined;
    case "drawdown":
      return numberIn(metrics, "max_drawdown") === null && idle ? NO_TRADES : undefined;
  }
}

export function fiveMetrics(metrics: Metrics): Metric[] {
  const texts = fiveTexts(metrics);
  const total = numberIn(metrics, "total_return");
  const drawdown = numberIn(metrics, "max_drawdown");
  const keys: readonly FiveKey[] = ["return", "sharpe", "drawdown", "cost", "win"];
  const tones: Partial<Record<FiveKey, Metric["tone"]>> = {
    return: signTone(total),
    sharpe: signTone(numberIn(metrics, "sharpe_ratio")),
    drawdown: drawdown === null || drawdown === 0 ? "default" : "danger",
  };
  return keys.map((key, index) => ({
    label: FIVE_LABELS[index] ?? key,
    value: texts[key],
    tone: tones[key],
    hint: FIVE_HINTS[index],
    reason: missingReason(key, metrics),
  }));
}
