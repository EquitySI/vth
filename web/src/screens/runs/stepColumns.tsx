import type { ReactNode } from "react";
import type { Step } from "../../design/contract/runs";
import { RowList, Stack, Text, type Column, type RowItem } from "../../design/primitives";
import { formatCount, formatRatio } from "../shared/format";
import { ResultLine, metricColumns } from "./metricColumns";

// The optimization steps with a train line and a test line of the five figures each (Spec 16 section 17.5). On
// the PC the two are lines of one table row under the five names; in the app each step is a row of a list with two
// metrics lines under its name, so a line has the whole width and scrolls sideways when it needs more.

/** The objectives the metrics line already shows; another one gets a figure of its own. */
const IN_THE_LINE = new Set(["total_return", "sharpe_ratio", "max_drawdown"]);

export interface StepColumnsOptions {
  /** The key of the objective, as the steps page names it. */
  objective: string;
  /** The objective in words, for the one the line does not show. */
  objectiveName: string;
  /** False when the split is off: there is no test line. */
  withTest: boolean;
}

export function stepColumns({ objective, objectiveName, withTest }: StepColumnsOptions): Column<Step>[] {
  const other = !IN_THE_LINE.has(objective);
  const trades: Column<Step> = {
    key: "trades",
    header: "Trades, in-sample",
    align: "end",
    optional: true,
    cell: (step) => <Text variant="number">{formatCount(step.trades)}</Text>,
  };
  const pair = (first: string, second: string) => (
    <Stack gap={1} align="end">
      <Text variant="number">{first}</Text>
      {withTest ? <Text variant="number">{second}</Text> : null}
    </Stack>
  );
  return [
    {
      key: "split",
      header: "Split",
      cell: () => (
        <Stack gap={1}>
          <Text tone="muted" nowrap>In-sample</Text>
          {withTest ? <Text tone="muted" nowrap>Out-of-sample</Text> : null}
        </Stack>
      ),
    },
    ...(other
      ? [{ key: "objective", header: objectiveName, align: "end" as const, cell: (step: Step) => pair(formatRatio(step.train), formatRatio(step.test)) }]
      : []),
    ...metricColumns<Step>((step) => step.train_metrics, withTest ? { second: (step) => step.test_metrics } : {}),
    trades,
  ];
}

/** The steps in the app. `name` writes a step's rank and parameters. */
export function StepList({ steps, objective, objectiveName, withTest, name }: StepColumnsOptions & { steps: readonly Step[]; name: (step: Step) => ReactNode }) {
  const other = !IN_THE_LINE.has(objective);
  const part = (step: Step, split: string, value: number | null, metrics: Step["test_metrics"]) => (
    <Stack gap={1}>
      <Text size="sm" tone="muted">{other ? `${split}, ${objectiveName} ${formatRatio(value)}` : split}</Text>
      <ResultLine label={`${split} result of step ${step.rank ?? step.index}`} metrics={metrics} />
    </Stack>
  );
  const items = steps.map(
    (step): RowItem => ({
      id: String(step.index),
      primary: name(step),
      secondary: <Text size="sm" tone="muted" variant="number">{`Trades, in-sample ${formatCount(step.trades)}`}</Text>,
      below: (
        <Stack gap={2}>
          {part(step, "In-sample", step.train, step.train_metrics)}
          {withTest ? part(step, "Out-of-sample", step.test, step.test_metrics) : null}
        </Stack>
      ),
    }),
  );
  return <RowList label="Optimization steps" items={items} />;
}
