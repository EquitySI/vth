import type { ReactNode } from "react";
import type { RunReturns } from "../../api/research";
import type { ScreenState } from "../../design/contract/common";
import { Card, Notice, Skeleton, Text } from "../../design/primitives";
import { formatCount, plural } from "../shared/format";
import { RunCharts } from "./RunCharts";

// The Performance card of a run (and of a book): the three curves on one axis, read on their own from `runs series
// --what returns`, so a curve that is slow or fails never holds back the metrics and the trades.

export interface PerformanceProps {
  title: string;
  runId: string;
  /** The daily returns of the run; left out while the run has none to read (it is going, or it stopped early). */
  returns: ScreenState<RunReturns> | undefined;
  onRetry?: (() => void) | undefined;
  actions?: ReactNode | undefined;
  point?: number | undefined;
  focused?: boolean | undefined;
}

export function Performance({ title, runId, returns, onRetry, actions, point, focused }: PerformanceProps) {
  if (returns === undefined) {
    return null;
  }
  if (returns.status === "loading") {
    return (
      <Card title={title} actions={actions}>
        <Skeleton label="Loading the curves" shape="chart" slow={returns.slow} />
      </Card>
    );
  }
  if (!returns.data) {
    return (
      <Card title={title} actions={actions}>
        <Notice tone="danger" title="The curves did not load" action={onRetry ? { label: "Try again", onPress: onRetry } : undefined}>
          {returns.error?.message ?? "The server did not answer."}
        </Notice>
      </Card>
    );
  }
  const data = returns.data;
  if (data.days < 2) {
    return (
      <Card title={title} actions={actions}>
        <Text tone="muted">{data.days === 0 ? "This run has no curve: it made no trades, or its series was not stored." : "This run spans one trading day: there is no curve to draw."}</Text>
      </Card>
    );
  }
  const note = `${plural(data.days, "trading day")} in ${data.timezone}${data.currency ? `, ${data.currency}` : ""}, from a start of ${formatCount(data.initial_cash)}`;
  return (
    <Card
      title={title}
      actions={
        <>
          {actions}
          <Text size="sm" tone="muted">{note}</Text>
        </>
      }
    >
      <RunCharts name={`Run ${runId}`} returns={data} point={point} focused={focused} />
    </Card>
  );
}
