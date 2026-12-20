import type { RunReturns } from "../../api/research";
import type { ScreenState } from "../../design/contract/common";
import { Button, EmptyState, Notice, ProgressBar, Stack, Text } from "../../design/primitives";
import { MetricStats } from "../alphas/parts";
import { Performance } from "../run-detail/Performance";
import { RunsTable, type RunsPeriod } from "./RunsTable";
import { pageAddress, periodText, runAddress, type PageRun } from "./pageModel";

// The Results tab: the numbers and the three curves of the latest backtest (cumulative return, drawdown and daily return
// on one time axis, the run page's own chart), then the runs of the alpha. It is part of the page flow: the page scrolls,
// nothing here has a height of its own, so the latest backtest has the whole width and its full height.

export interface ResultsTabProps {
  name: string;
  runs: readonly PageRun[];
  total: number;
  latest: PageRun | null;
  failed: PageRun | null;
  /** The curves of the latest backtest. */
  returns: ScreenState<RunReturns> | undefined;
  /** The backtest Run started is going: its progress. */
  running: { percent: number; label: string } | null;
  runsPage: number;
  picked: readonly string[];
  fresh: ReadonlySet<string>;
  point?: number | undefined;
  onRun: () => void;
  onRetryReturns: () => void;
  onRunsPage: (page: number) => void;
  onToggle: (id: string) => void;
  onClearPicks: () => void;
  onCompare: () => void;
  onAddress: (address: string) => void;
  /** The period of the runs table; left out, it holds every run read. */
  runsPeriod?: RunsPeriod | undefined;
}

export function ResultsTab(props: ResultsTabProps) {
  const { name, runs, running } = props;
  if (runs.length === 0 && running === null) {
    return (
      <EmptyState
        icon="chart"
        title="This alpha has not run yet"
        action={{ label: "Run", onPress: props.onRun }}
        secondaryAction={{ label: "Open Setup", onPress: () => props.onAddress(pageAddress(name, "setup")), variant: "secondary" }}
      >
        <Text tone="muted">Run starts a backtest with the setup of the alpha. Its numbers, its three curves and the run show here.</Text>
      </EmptyState>
    );
  }
  return (
    <Stack gap={4}>
      {props.failed && running === null ? (
        <Notice
          tone="danger"
          title={`The backtest failed (run ${props.failed.id})`}
          action={{ label: "Run again", onPress: props.onRun, variant: "secondary" }}
          secondaryAction={{ label: `Open run ${props.failed.id}`, onPress: () => props.onAddress(runAddress(props.failed?.id ?? "")), variant: "ghost" }}
        >
          {props.failed.error ?? "The engine stopped before the end."}
        </Notice>
      ) : null}
      {running ? <Running name={name} running={running} /> : null}
      <Latest {...props} />
      <RunsTable
        name={name}
        runs={runs}
        total={props.total}
        page={props.runsPage}
        picked={props.picked}
        fresh={props.fresh}
        onPage={props.onRunsPage}
        onToggle={props.onToggle}
        onClearPicks={props.onClearPicks}
        onCompare={props.onCompare}
        onAddress={props.onAddress}
        runsPeriod={props.runsPeriod}
      />
    </Stack>
  );
}

function Running({ name, running }: { name: string; running: { percent: number; label: string } }) {
  const percent = Math.round(running.percent);
  return (
    <Stack gap={2}>
      <Stack direction="row" gap={2} align="center">
        <ProgressBar label={`Progress of the backtest of ${name}`} value={percent / 100} />
        <Text variant="number" size="sm" announce>{`${percent} %`}</Text>
      </Stack>
      <Text size="sm" tone="muted">The backtest is running. Its numbers and curves show here when it ends.</Text>
    </Stack>
  );
}

function Latest(props: ResultsTabProps) {
  const { latest, name } = props;
  if (latest === null) {
    return <Text tone="muted">No backtest of this alpha has succeeded yet, so there are no numbers or curves.</Text>;
  }
  return (
    <Stack gap={3}>
      <MetricStats label={`Latest result of ${name}`} metrics={latest.metrics} />
      <Performance title="Latest backtest" runId={latest.id} returns={props.returns} onRetry={props.onRetryReturns} point={props.point} />
      <Stack direction="row" gap={2} align="center" wrap>
        <Text size="sm" tone="muted">
          {`Latest backtest: run ${latest.id}, ${periodText(latest.from, latest.to)}${latest.profile ? `, profile ${latest.profile}` : ""}${latest.dataset ? `, data ${latest.dataset}` : ""}.`}
        </Text>
        <Button label={`Open run ${latest.id}`} variant="link" size="sm" onPress={() => props.onAddress(runAddress(latest.id))} />
      </Stack>
    </Stack>
  );
}
