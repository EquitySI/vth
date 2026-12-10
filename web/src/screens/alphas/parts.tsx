import type { ReactNode } from "react";
import type { MetricMap } from "../../design/contract/alphas";
import type { ErrorView } from "../../design/contract/common";
import type { RunState } from "../../design/contract/runs";
import { MetricStrip, Stack, Text, type Tone } from "../../design/primitives";
import { STATE_TONE, STATE_WORD } from "../runs/format";
import { fiveMetrics } from "../runs/metrics";
import { formatReturn, formatTrades, metric } from "./format";

// Small pieces the four alpha screens share, drawn from primitives only.

/** The message of a failed call and the fields it names, one line each. */
export function ErrorText({ error, fallback = "The server did not answer." }: { error: ErrorView | null; fallback?: string }): ReactNode {
  if (!error) {
    return fallback;
  }
  return (
    <Stack gap={2}>
      <Text>{error.message}</Text>
      {error.problems.map((problem) => (
        <Text key={`${problem.field}:${problem.message}`} size="sm" tone="muted">{`${problem.field}: ${problem.message}`}</Text>
      ))}
    </Stack>
  );
}

/** The numbers of a backtest as the alpha's detail and the studio's result say them: the five of every
 * result on one line, CAGR and the trades under them. */
export function MetricStats({ label, metrics }: { label: string; metrics: MetricMap | null }): ReactNode {
  return (
    <MetricStrip
      label={label}
      plain
      items={fiveMetrics(metrics)}
      extra={[
        { label: "CAGR", value: formatReturn(metric(metrics, "cagr")) },
        { label: "Trades", value: formatTrades(metric(metrics, "trades")) },
      ]}
    />
  );
}

/** A run's state as a word and a tone: the same words the Runs list uses, and the state as sent for one it does not know. */
export function stateBadge(state: string): { word: string; tone: Tone } {
  const known = STATE_WORD[state as RunState];
  return known ? { word: known, tone: STATE_TONE[state as RunState] } : { word: state, tone: "muted" };
}
