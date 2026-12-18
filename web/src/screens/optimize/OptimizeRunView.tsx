import type { ScreenState } from "../../design/contract/common";
import type { OptimizeState, OptimizeView } from "../../design/contract/optimize";
import type { Step } from "../../design/contract/runs";
import {
  Badge,
  Button,
  Card,
  Dialog,
  EmptyState,
  KeyValue,
  LineChart,
  MetricStrip,
  Notice,
  ProgressBar,
  Screen,
  Skeleton,
  StatBar,
  Stack,
  Table,
  Text,
  type Column,
} from "../../design/primitives";
import { ErrorNotice } from "../overview/ErrorNotice";
import { fiveMetrics } from "../runs/metrics";
import { stepColumns } from "../runs/stepColumns";
import { useNow } from "../shared/clock";
import { EMPTY, formatCount, formatDateTime, formatDuration, formatPercent, formatRatio, plural } from "../shared/format";
import {
  STATE_TONE,
  STATE_WORD,
  formatGridRow,
  formatParams,
  formatProgress,
  formatRank,
  formatShift,
  formatSplit,
  humanize,
  softWrap,
} from "./format";
import { elapsedMs, moreSteps, rankSeries, shareDone, type RunLocal } from "./run";

// S-11, one optimization at /optimize/:id (Spec 16 section 18.11, Spec 12 sections 2 to 6). While it runs:
// a bar, the best combination so far, the time and Cancel. When it has finished: the best parameters in-sample
// next to the same parameters out-of-sample, the overfitting indicators, a chart of both over the rank, and
// the ranking 25 steps at a time. A cancelled or failed one says so and keeps the settings to start again.

export interface OptimizeRunViewProps {
  /** The id the screen was opened for: it titles the screen while nothing has loaded. */
  id: string;
  state: ScreenState<OptimizeView>;
  /** The ranking loaded so far, best first. */
  steps: readonly Step[];
  /** The optimization finished while the screen was open: its result is marked Updated. */
  updated?: boolean | undefined;
  local: RunLocal;
  onRetry: () => void;
  onAskCancel: () => void;
  onKeepRunning: () => void;
  onConfirmCancel: () => void;
  onMoreSteps: () => void;
  /** Open the form with these settings. */
  onChangeSettings: () => void;
  /** Go to an address of this app. */
  onOpen: (address: string) => void;
  /** The rank the chart reads out before anyone points at it, as a share along it (the gallery). */
  point?: number | undefined;
}

export function OptimizeRunView(props: OptimizeRunViewProps) {
  const { id, state, onRetry, onOpen } = props;
  const title = `Optimization ${id}`;
  if (state.status === "loading") {
    return (
      <Screen title={title} subtitle="Loading the optimization">
        <Skeleton label="Loading the progress" shape="rows" rows={3} />
        <Skeleton label="Loading the steps" shape="table" rows={5} slow={state.slow} />
      </Screen>
    );
  }
  if (!state.data) {
    if (state.error?.code === "NOT_FOUND") {
      return (
        <Screen title={title}>
          <EmptyState
            icon="search"
            title="This optimization does not exist"
            action={{ label: "Open Optimize", onPress: () => onOpen("/research/optimize"), variant: "secondary" }}
          >
            <Text tone="muted">{`${id} was deleted, or it never existed on this computer. Open Optimize to start one.`}</Text>
          </EmptyState>
        </Screen>
      );
    }
    return (
      <Screen title={title}>
        <ErrorNotice
          title="The optimization did not load"
          error={state.error ?? { code: "NETWORK", message: "The server did not answer.", problems: [], retryable: true, command: null }}
          onRetry={onRetry}
        />
      </Screen>
    );
  }
  return <Loaded {...props} view={state.data} />;
}

function StateBadge({ state }: { state: OptimizeState }) {
  return <Badge label={STATE_WORD[state]} tone={STATE_TONE[state]} dot announce={state === "running"} />;
}

function Loaded(props: OptimizeRunViewProps & { view: OptimizeView }) {
  const { id, view, local, onChangeSettings } = props;
  return (
    <Screen
      title={`Optimization ${id}`}
      subtitle={softWrap(`${view.alpha} on ${view.dataset}, ${view.profile}`)}
      aside={<StateBadge state={view.state} />}
    >
      {local.cancelFailed ? (
        <Notice tone="danger" title="The optimization was not cancelled">
          {`${local.cancelFailed} It is still as it was.`}
        </Notice>
      ) : null}
      {view.state === "running" ? <Running {...props} /> : null}
      {view.state === "succeeded" ? <Result {...props} /> : null}
      {view.state === "failed" ? (
        <>
          <Notice tone="danger" title="The optimization failed" action={{ label: "Change settings", onPress: onChangeSettings, variant: "primary" }}>
            {view.error ?? "The engine stopped without saying why."}
          </Notice>
          <Card title="Settings">
            <SettingsList view={view} />
          </Card>
        </>
      ) : null}
      {view.state === "cancelled" ? (
        <>
          <Notice
            tone="info"
            title={view.progress ? `Cancelled at ${formatProgress(view.progress.done, view.progress.total)}` : "Cancelled"}
            action={{ label: "Start again", onPress: onChangeSettings, variant: "primary" }}
          >
            {`Nothing was saved: the ${plural(view.progress?.done ?? 0, "combination")} tried are not kept, and there is no result. Start again keeps these settings.`}
          </Notice>
          <Card title="Settings">
            <SettingsList view={view} />
          </Card>
        </>
      ) : null}
      {local.confirmCancel ? <CancelDialog view={view} local={local} onKeep={props.onKeepRunning} onConfirm={props.onConfirmCancel} /> : null}
    </Screen>
  );
}

function CancelDialog({ view, local, onKeep, onConfirm }: { view: OptimizeView; local: RunLocal; onKeep: () => void; onConfirm: () => void }) {
  const done = view.progress?.done ?? 0;
  return (
    <Dialog
      title="Cancel this optimization?"
      tone="danger"
      icon="alert"
      onClose={onKeep}
      actions={
        <>
          <Button label="Keep running" variant="secondary" onPress={onKeep} />
          <Button label="Cancel optimization" variant="danger" busy={local.cancelling} onPress={onConfirm} />
        </>
      }
    >
      <Text>{`The ${plural(done, "combination")} done so far are not kept. Nothing is saved and there is no result; to try again you start it from the beginning.`}</Text>
    </Dialog>
  );
}

// ------------------------------------------------------------------------------------------------ settings

function SettingsList({ view }: { view: OptimizeView }) {
  const items = [
    { label: "Alpha", value: softWrap(view.alpha), mono: true },
    { label: "Data", value: view.dataset, mono: true },
    { label: "Period", value: view.start === "" && view.end === "" ? "Every bar of the dataset" : `${view.start} to ${view.end}` },
    { label: "Profile", value: view.profile, mono: true },
    { label: "Objective", value: humanize(view.objective) },
    ...view.grid.map((row) => ({ label: softWrap(row.param), value: formatGridRow(row), mono: true })),
    { label: "Constraint", value: view.constraint ?? "None", mono: view.constraint !== null },
    { label: "Minimum trades", value: formatCount(view.min_trades) },
    { label: "Split", value: formatSplit(view.split) },
    { label: "Combinations", value: view.combinations === null ? EMPTY : formatCount(view.combinations) },
    { label: "Started", value: formatDateTime(view.started) },
    ...(view.duration_ms === null ? [] : [{ label: "Took", value: formatDuration(view.duration_ms) }]),
  ];
  return <KeyValue columns="line" items={items} />;
}

// ------------------------------------------------------------------------------------------------ running

function Running({ view, onAskCancel }: OptimizeRunViewProps & { view: OptimizeView }) {
  const now = useNow();
  const progress = view.progress;
  const total = progress?.total ?? view.combinations ?? 0;
  const done = progress?.done ?? 0;
  return (
    <>
      <Card title="Progress" actions={<Button label="Cancel" icon="stop" variant="secondary" size="sm" onPress={onAskCancel} />}>
        <Stack gap={3}>
          <ProgressBar label="Combinations tried" value={shareDone(progress)} />
          <Stack direction="row" gap={3} justify="between" wrap>
            <Text weight="bold" variant="number" announce>
              {formatProgress(done, total)}
            </Text>
            <Text tone="muted" variant="number">
              {formatPercent(shareDone(progress), { decimals: 0 })}
            </Text>
          </Stack>
          <KeyValue
            items={[
              { label: "Best so far", value: progress?.best ? softWrap(formatParams(progress.best)) : "None yet", mono: progress?.best !== null },
              { label: `${humanize(view.objective)}, in-sample`, value: formatRatio(progress?.best_value) },
              { label: "Elapsed", value: formatDuration(elapsedMs(view, now)) },
            ]}
          />
          <Text size="sm" tone="muted">
            The result appears here when every combination has been tried. Cancel stops the search and keeps nothing.
          </Text>
        </Stack>
      </Card>
      <Card title="Settings">
        <SettingsList view={view} />
      </Card>
    </>
  );
}

// ------------------------------------------------------------------------------------------------ result

function Result(props: OptimizeRunViewProps & { view: OptimizeView }) {
  const { view, steps, updated, local, onOpen, onChangeSettings } = props;
  const summary = view.summary;
  const withTest = summary !== null && !summary.in_sample_only;
  const shift = summary ? formatShift(summary.best_train, summary.best_test) : null;
  const best = steps.find((step) => step.rank === 1);
  const measured = best?.test_metrics ? "test" : "train";
  const bestMetrics = best ? (best.test_metrics ?? best.train_metrics) : null;
  return (
    <>
      {summary?.warning ? (
        <Notice tone="warning" title={summary.in_sample_only ? "In-sample only" : "Possible overfitting"}>
          {summary.warning}
        </Notice>
      ) : null}
      <Card
        title="Best parameters"
        actions={
          <Stack direction="row" gap={2} align="center" wrap>
            {updated ? <Badge label="Updated" tone="info" announce /> : null}
            {summary?.in_sample_only ? <Badge label="In-sample only" tone="warning" quiet /> : null}
            <Button label="Open the run" icon="chart" size="sm" variant="secondary" onPress={() => onOpen(`/research/runs/${view.result?.run_id ?? view.id}`)} />
            <Button label="Start again" icon="refresh" size="sm" variant="ghost" onPress={onChangeSettings} />
          </Stack>
        }
      >
        <Stack gap={2}>
          <Stack direction="row" gap={3} align="baseline" wrap>
            <Text variant="mono" weight="bold">
              {softWrap(formatParams(view.result?.best_params))}
            </Text>
            {bestMetrics ? (
              <Text size="sm" tone="muted">{measured === "test" ? "Measured out-of-sample, on bars the search did not see" : "Measured in-sample, on the bars the search used"}</Text>
            ) : null}
          </Stack>
          {bestMetrics ? <MetricStrip label="Result of the best parameters" plain items={fiveMetrics(bestMetrics)} /> : null}
          <StatBar
            label="How the search held"
            items={[
              { label: "Best in-sample", value: formatRatio(summary?.best_train), note: humanize(view.objective) },
              ...(withTest
                ? [
                    {
                      label: "Same parameters, out-of-sample",
                      value: formatRatio(summary?.best_test),
                      note: shift ? `${shift} against in-sample` : undefined,
                    },
                    { label: "Rank correlation", value: formatRatio(summary?.rank_correlation), note: "1: the order holds, 0: it does not" },
                    {
                      label: "Percentile of the best, out-of-sample",
                      value: formatPercent(summary?.test_percentile_of_best, { decimals: 0 }),
                      note: "of the combinations it beats",
                    },
                  ]
                : [{ label: "Combinations ranked", value: formatCount(summary?.eligible), note: `of ${formatCount(summary?.combinations)} tried, the ones with enough trades` }]),
            ]}
          />
        </Stack>
      </Card>
      <RankChart view={view} steps={steps} point={props.point} />
      <StepsCard view={view} steps={steps} local={local} onMore={props.onMoreSteps} />
      <Card title="Settings">
        <SettingsList view={view} />
      </Card>
    </>
  );
}

function RankChart({ view, steps, point }: { view: OptimizeView; steps: readonly Step[]; point: number | undefined }) {
  const series = rankSeries(steps);
  const total = view.steps?.total ?? steps.length;
  if (series === null) {
    return null;
  }
  const lines = series.test ? [series.train, series.test] : [series.train];
  const edge = (points: { v: number | null }[]) => `${formatRatio(points[0]?.v)} at rank 1 to ${formatRatio(points[points.length - 1]?.v)} at rank ${points.length}`;
  const label = `${humanize(view.objective)} by rank. In-sample goes from ${edge(series.train.points)}.${
    series.test ? ` Out-of-sample goes from ${edge(series.test.points)}.` : ""
  }`;
  return (
    <Card title={series.test ? "In-sample and out-of-sample, by rank" : "In-sample, by rank"}>
      <Stack gap={2}>
        <LineChart
          label={label}
          name={`${humanize(view.objective)} by rank`}
          series={lines}
          legend
          baseline={0}
          height={220}
          yFormat={formatRatio}
          xFormat={formatRank}
          pointFormat={(rank) => `Rank ${formatCount(rank)}`}
          defaultPoint={point}
        />
        <Text size="sm" tone="muted">
          {series.test
            ? "Each point is one combination, best in-sample first. When the out-of-sample line does not follow the in-sample one, the ranking does not hold."
            : "Each point is one combination, best first. With no split there is no out-of-sample line to check it against."}
          {steps.length < total ? ` The ${formatCount(steps.length)} best of ${formatCount(total)} are drawn.` : ""}
        </Text>
      </Stack>
    </Card>
  );
}

function StepsCard({ view, steps, local, onMore }: { view: OptimizeView; steps: readonly Step[]; local: RunLocal; onMore: () => void }) {
  const total = view.steps?.total ?? steps.length;
  // The split rule (Spec 16 section 9): training figures never show without the test columns, unless the split is off.
  const withTest = view.summary?.in_sample_only !== true;
  const objective = humanize(view.objective);
  const columns: Column<Step>[] = [
    {
      key: "params",
      header: "Parameters",
      primary: true,
      cell: (step) => (
        <Stack direction="row" gap={2} align="center" wrap>
          <Text weight="bold" variant="number">
            {step.rank === null ? EMPTY : `#${step.rank}`}
          </Text>
          <Text variant="mono">{softWrap(formatParams(step.params))}</Text>
          {step.eligible ? null : <Badge label="Too few trades" tone="warning" quiet />}
        </Stack>
      ),
    },
    ...stepColumns({ objective: view.objective, objectiveName: objective, withTest }),
  ];
  const more = moreSteps(view, steps.length);
  return (
    <Card title="Steps" actions={<Text size="sm" tone="muted" variant="number">{`${formatCount(steps.length)} of ${plural(total, "combination")}`}</Text>}>
      <Stack gap={3}>
        <Table label="Optimization steps" dense columns={columns} rows={steps} rowKey={(step) => String(step.index)} />
        {withTest ? null : (
          <Text size="sm" tone="muted">
            In-sample only: there is no out-of-sample line because the split is off.
          </Text>
        )}
        {local.stepsFailed ? (
          <Notice tone="danger" title="The next steps did not load" action={{ label: "Try again", onPress: onMore }}>
            The steps you have are still here.
          </Notice>
        ) : null}
        {more > 0 && !local.stepsFailed ? (
          <Stack direction="row" gap={3} align="center" wrap>
            <Button label={`Show ${formatCount(more)} more`} variant="secondary" busy={local.stepsBusy} onPress={onMore} />
            <Text size="sm" tone="muted">
              Ranked by the in-sample objective, best first.
            </Text>
          </Stack>
        ) : null}
      </Stack>
    </Card>
  );
}
