import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { OptimizeState, OptimizeView } from "../../design/contract/optimize";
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
  Text,
} from "../../design/primitives";
import { ErrorNotice } from "../overview/ErrorNotice";
import { runAddress } from "./address";
import { fiveMetrics } from "../runs/metrics";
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
import { elapsedMs, rankSeries, shareDone, type RunLocal } from "./run";
import { TrialCurves, type CurveReader } from "./TrialCurves";
import { TrialsTable } from "./TrialsTable";
import { bestOf, type TrialsQuery } from "./trials";
import type { Trial } from "./types";

// S-11, one optimization at /research/optimize/:id (Spec 16 section 18.11, Spec 12 sections 2 to 6). While it runs: a
// bar, the best trial so far, the time and Stop. When it has finished: the best of its N trials (a result is never shown
// without the number of trials it was picked from), the overfitting indicators, a chart of the train and the test side
// over the rank, the curves of the best 5 and the trials list. A stopped or failed one says so and keeps its settings.

export interface OptimizeRunViewProps {
  /** Inside the alpha's Optimize tab, under its list: the run without its title, its charts and its settings, which are
   * on its page. */
  embedded?: boolean | undefined;
  /** The id the screen was opened for: it titles the screen while nothing has loaded. */
  id: string;
  state: ScreenState<OptimizeView>;
  /** The trials, best first (at most TRIAL_CAP). */
  trials: readonly Trial[];
  /** How many trials the run has beyond the ones read. */
  more?: number | undefined;
  /** The trials that came in while the screen was open: marked New. */
  fresh?: ReadonlySet<string> | undefined;
  query: TrialsQuery;
  onQuery: (change: Partial<TrialsQuery> | { sortBy: string }) => void;
  /** Reads the curve of a best trial. */
  readCurve: CurveReader;
  /** The optimization finished while the screen was open: its result is marked Updated. */
  updated?: boolean | undefined;
  local: RunLocal;
  onRetry: () => void;
  onAskCancel: () => void;
  onKeepRunning: () => void;
  onConfirmCancel: () => void;
  /** Open the form with these settings. */
  onChangeSettings: () => void;
  /** Go to an address of this app. */
  onOpen: (address: string) => void;
  /** The rank the chart reads out before anyone points at it, as a share along it (the gallery). */
  point?: number | undefined;
  /** The trial whose details are open (the gallery). */
  detailsOpen?: string | undefined;
}

interface FrameProps {
  embedded: boolean | undefined;
  title: string;
  subtitle?: string | undefined;
  aside?: ReactNode | undefined;
  children: ReactNode;
}

/** The page of the optimization, or its cards alone in the alpha's Optimize tab. */
function Frame({ embedded, title, subtitle, aside, children }: FrameProps) {
  if (!embedded) {
    return (
      <Screen title={title} {...(subtitle !== undefined ? { subtitle } : {})} aside={aside}>
        {children}
      </Screen>
    );
  }
  return <Stack gap={3}>{children}</Stack>;
}

export function OptimizeRunView(props: OptimizeRunViewProps) {
  const { id, state, onRetry, onOpen } = props;
  const title = `Optimization ${id}`;
  if (state.status === "loading") {
    return (
      <Frame embedded={props.embedded} title={title} subtitle="Loading the optimization">
        <Skeleton label="Loading the progress" shape="rows" rows={3} />
        <Skeleton label="Loading the trials" shape="table" rows={5} slow={state.slow} />
      </Frame>
    );
  }
  if (!state.data) {
    if (state.error?.code === "NOT_FOUND") {
      return (
        <Frame embedded={props.embedded} title={title}>
          <EmptyState
            icon="search"
            title="This optimization does not exist"
            action={{ label: "Open Optimize", onPress: () => onOpen("/research/optimize"), variant: "secondary" }}
          >
            <Text tone="muted">{`${id} was deleted, or it never existed on this computer. Open Optimize to see every optimization.`}</Text>
          </EmptyState>
        </Frame>
      );
    }
    return (
      <Frame embedded={props.embedded} title={title}>
        <ErrorNotice
          title="The optimization did not load"
          error={state.error ?? { code: "NETWORK", message: "The server did not answer.", problems: [], retryable: true, command: null }}
          onRetry={onRetry}
        />
      </Frame>
    );
  }
  return <Loaded {...props} view={state.data} />;
}

function StateBadge({ state }: { state: OptimizeState }) {
  return <Badge label={STATE_WORD[state]} tone={STATE_TONE[state]} dot announce={state === "running"} />;
}

function Loaded(props: OptimizeRunViewProps & { view: OptimizeView }) {
  const { id, view, local, onChangeSettings, onOpen } = props;
  return (
    <Frame embedded={props.embedded}
      title={`Optimization ${id}`}
      subtitle={softWrap(`${view.alpha} on ${view.dataset}, ${view.profile}`)}
      aside={
        <>
          <StateBadge state={view.state} />
          <Button
            label={`All optimizations of ${view.alpha}`}
            icon="optimize"
            variant="secondary"
            size="sm"
            onPress={() => onOpen(`/research/optimize?${new URLSearchParams({ alpha: view.alpha, period: "all" }).toString()}`)}
          />
        </>
      }
    >
      {local.cancelFailed ? (
        <Notice tone="danger" title="The optimization was not stopped">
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
          <SettingsCard {...props} />
        </>
      ) : null}
      {view.state === "cancelled" ? (
        <>
          <Notice
            tone="info"
            title={view.progress ? `Stopped at ${formatProgress(view.progress.done, view.progress.total)}` : "Stopped"}
            action={{ label: "Start again", onPress: onChangeSettings, variant: "primary" }}
          >
            {`Nothing was saved: the ${plural(view.progress?.done ?? 0, "trial")} tried are not kept, and there is no result. Start again keeps these settings.`}
          </Notice>
          <SettingsCard {...props} />
        </>
      ) : null}
      {local.confirmCancel ? <CancelDialog view={view} local={local} onKeep={props.onKeepRunning} onConfirm={props.onConfirmCancel} /> : null}
    </Frame>
  );
}

function CancelDialog({ view, local, onKeep, onConfirm }: { view: OptimizeView; local: RunLocal; onKeep: () => void; onConfirm: () => void }) {
  const done = view.progress?.done ?? 0;
  return (
    <Dialog
      title="Stop this optimization?"
      tone="danger"
      icon="alert"
      onClose={onKeep}
      actions={
        <>
          <Button label="Keep running" variant="secondary" onPress={onKeep} />
          <Button label="Stop optimization" variant="danger" busy={local.cancelling} onPress={onConfirm} />
        </>
      }
    >
      <Text>{`The ${plural(done, "trial")} done so far are not kept. Nothing is saved and there is no result; to try again you start it from the beginning.`}</Text>
    </Dialog>
  );
}

// ------------------------------------------------------------------------------------------------ settings

/** The settings of the run; inside its alpha's tab they are left to its page. */
function SettingsCard({ view, embedded }: { view: OptimizeView; embedded?: boolean | undefined }) {
  return embedded ? null : (
    <Card title="Settings">
      <SettingsList view={view} />
    </Card>
  );
}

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
    { label: "Trials", value: view.combinations === null ? EMPTY : formatCount(view.combinations) },
    { label: "Started", value: formatDateTime(view.started) },
    ...(view.duration_ms === null ? [] : [{ label: "Took", value: formatDuration(view.duration_ms) }]),
  ];
  return <KeyValue columns="line" items={items} />;
}

// ------------------------------------------------------------------------------------------------ running

function Running(props: OptimizeRunViewProps & { view: OptimizeView }) {
  const { view, onAskCancel } = props;
  const now = useNow();
  const progress = view.progress;
  const total = progress?.total ?? view.combinations ?? 0;
  const done = progress?.done ?? 0;
  return (
    <>
      <Card title="Progress" actions={<Button label="Stop" icon="stop" variant="secondary" size="sm" onPress={onAskCancel} />}>
        <Stack gap={3}>
          <ProgressBar label="Trials tried" value={shareDone(progress)} />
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
              { label: `Best of ${plural(done, "trial")} so far`, value: progress?.best ? softWrap(formatParams(progress.best)) : "None yet", mono: progress?.best !== null },
              { label: `${humanize(view.objective)}, train`, value: formatRatio(progress?.best_value) },
              { label: "Elapsed", value: formatDuration(elapsedMs(view, now)) },
            ]}
          />
          <Text size="sm" tone="muted">
            The ranking appears when every trial has been tried. Stop ends the search and keeps nothing.
          </Text>
        </Stack>
      </Card>
      <TrialsCard {...props} />
      <SettingsCard {...props} />
    </>
  );
}

// ------------------------------------------------------------------------------------------------ result

function Result(props: OptimizeRunViewProps & { view: OptimizeView }) {
  const { view, trials, updated, embedded, onOpen, onChangeSettings } = props;
  const summary = view.summary;
  const withTest = summary !== null && !summary.in_sample_only;
  const shift = summary ? formatShift(summary.best_train, summary.best_test) : null;
  const best = bestOf(trials);
  const measured = best?.test ? "test" : "train";
  const bestMetrics = best ? (best.test ?? best.train) : null;
  const count = view.combinations ?? trials.length;
  return (
    <>
      {summary?.warning ? (
        <Notice tone="warning" title={summary.in_sample_only ? "In-sample only" : "Possible overfitting"}>
          {summary.warning}
        </Notice>
      ) : null}
      <Card
        title={`Best of ${plural(count, "trial")}`}
        actions={
          <Stack direction="row" gap={2} align="center" wrap>
            {updated ? <Badge label="Updated" tone="info" announce /> : null}
            {summary?.in_sample_only ? <Badge label="In-sample only" tone="warning" quiet /> : null}
            {embedded ? <Button label="Open the page" icon="arrowRight" size="sm" variant="secondary" context={`optimization ${view.id}`} onPress={() => onOpen(runAddress(view.id))} /> : null}
            <Button label="Start again" icon="refresh" size="sm" variant="ghost" onPress={onChangeSettings} />
          </Stack>
        }
      >
        <Stack gap={2}>
          <Stack direction="row" gap={3} align="baseline" wrap>
            <Text variant="mono" weight="bold">
              {softWrap(formatParams(best?.params ?? view.result?.best_params))}
            </Text>
            {bestMetrics ? (
              <Text size="sm" tone="muted">
                {measured === "test" ? "Measured on bars the search did not see (test)" : "Measured on the bars the search used (train)"}
              </Text>
            ) : null}
          </Stack>
          {bestMetrics ? <MetricStrip label={`Result of the best of ${plural(count, "trial")}`} plain items={fiveMetrics(bestMetrics)} /> : null}
          <StatBar
            label="How the search held"
            items={[
              { label: "Best on train", value: formatRatio(summary?.best_train), note: humanize(view.objective) },
              ...(withTest
                ? [
                    { label: "Same parameters, on test", value: formatRatio(summary?.best_test), note: shift ? `${shift} against train` : undefined },
                    { label: "Rank correlation", value: formatRatio(summary?.rank_correlation), note: "1: the order holds, 0: it does not" },
                    {
                      label: "Percentile of the best, on test",
                      value: formatPercent(summary?.test_percentile_of_best, { decimals: 0 }),
                      note: "of the trials it beats",
                    },
                  ]
                : [{ label: "Trials ranked", value: formatCount(summary?.eligible), note: `of ${formatCount(summary?.combinations)} tried, the ones with enough trades` }]),
            ]}
          />
        </Stack>
      </Card>
      {embedded ? null : (
        <>
          <RankChart view={view} trials={trials} point={props.point} />
          <TrialCurves id={view.id} trials={trials} inSampleOnly={summary?.in_sample_only === true} read={props.readCurve} />
        </>
      )}
      <TrialsCard {...props} />
      <SettingsCard {...props} />
    </>
  );
}

function RankChart({ view, trials, point }: { view: OptimizeView; trials: readonly Trial[]; point: number | undefined }) {
  const series = rankSeries(trials);
  if (series === null) {
    return null;
  }
  const objective = humanize(view.objective);
  const lines = series.test ? [series.train, series.test] : [series.train];
  const edge = (points: { v: number | null }[]) => `${formatRatio(points[0]?.v)} at rank 1 to ${formatRatio(points[points.length - 1]?.v)} at rank ${points.length}`;
  const label = `${objective} by rank. Train goes from ${edge(series.train.points)}.${series.test ? ` Test goes from ${edge(series.test.points)}.` : ""}`;
  return (
    <Card title={series.test ? "Train and test, by rank" : "Train, by rank"}>
      <Stack gap={2}>
        <LineChart
          label={label}
          name={`${objective} by rank`}
          series={lines}
          legend
          baseline={0}
          height={220}
          yFormat={formatRatio}
          xFormat={formatRank}
          xKind="value"
          pointFormat={(rank) => `Rank ${formatCount(rank)}`}
          defaultPoint={point}
        />
        <Text size="sm" tone="muted">
          {series.test
            ? `Each point is one of the ${formatCount(series.train.points.length)} ranked trials, best on train first. When the test line does not follow the train one, the ranking does not hold.`
            : `Each point is one of the ${formatCount(series.train.points.length)} ranked trials, best first. With no split there is no test line to check it against.`}
        </Text>
      </Stack>
    </Card>
  );
}

// ------------------------------------------------------------------------------------------------ trials

function TrialsCard(props: OptimizeRunViewProps & { view: OptimizeView }) {
  const { view, trials } = props;
  const total = view.combinations ?? trials.length;
  const more = props.more ?? 0;
  return (
    <Card title="Trials" actions={<Text size="sm" tone="muted" variant="number">{`${formatCount(trials.length)} of ${plural(total, "trial")}`}</Text>}>
      <Stack gap={2}>
        <TrialsTable
          label="Trials"
          trials={trials}
          fresh={props.fresh}
          query={props.query}
          onQuery={props.onQuery}
          running={view.state === "running"}
          objective={view.objective}
          detailsOpen={props.detailsOpen}
        />
        {more > 0 ? (
          <Text size="sm" tone="muted">
            {`The best ${formatCount(trials.length)} are listed; ${plural(more, "more trial")} ranked lower are kept in the run.`}
          </Text>
        ) : null}
        {view.summary?.in_sample_only ? (
          <Text size="sm" tone="muted">
            In-sample only: there are no test columns because the split is off.
          </Text>
        ) : null}
      </Stack>
    </Card>
  );
}
