import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import {
  Button,
  Card,
  EmptyState,
  LineChart,
  LineSwatch,
  Notice,
  RowList,
  Screen,
  ScrollTable,
  Skeleton,
  Spinner,
  StatBar,
  Stack,
  Text,
  useDevice,
  type ChartSeries,
  type RowItem,
} from "../../design/primitives";
import { pointsFor } from "../run-detail/format";
import { useNow } from "../shared/clock";
import { EMPTY, formatAgo, formatDate, plural } from "../shared/format";
import { ResultLine } from "../runs/metricColumns";
import { fiveTexts } from "../runs/metrics";
import { AddRunDialog } from "./AddRunDialog";
import { DASH_WORD, METRIC_ROWS, colorOf, dashOf, endOf, formatRebased } from "./format";
import {
  MIN_RUNS,
  hiddenCount,
  isFull,
  leader,
  limitFor,
  periodOf,
  select,
  type CompareContent,
  type CompareLocal,
  type Line,
} from "./model";

// S-10: Compare runs (Spec 16 section 18.10). A pure view of its state: one chart with a line per run, a key
// that names every line (a colour and a pattern, and the words for it) and gives its metrics line, the leaders,
// and a table of the further metrics, one column per run. The PC and the tablet take 6 runs, the phone 3.

export interface CompareViewProps {
  state: ScreenState<CompareContent>;
  local: CompareLocal;
  onRemove: (id: string) => void;
  onAddBack: (id: string) => void;
  onOpenPicker: () => void;
  onClosePicker: () => void;
  onSearch: (query: string) => void;
  onPick: (id: string) => void;
  onConfirmPick: () => void;
  onRetry: () => void;
  /** The way back to Runs (phone). */
  onBack: () => void;
  /** The point the chart shows before anyone points at it, as a share along it (the gallery). */
  point?: number;
  /** Drawn inside the Compare dialog of Runs, whose own title says "Compare runs". */
  embedded?: boolean;
}

/** The name of the screen: the dialog that holds it already says "Compare runs". */
const headingOf = (props: Pick<CompareViewProps, "embedded">): string => (props.embedded ? "Equity and metrics" : "Compare runs");

export function CompareView(props: CompareViewProps) {
  const { state, onRetry } = props;
  const device = useDevice();
  const back = device.platform === "app" && device.widthClass === "phone" ? { label: "Runs", onPress: props.onBack } : undefined;

  if (state.status === "loading") {
    return (
      <Screen title={headingOf(props)} large subtitle="Loading the comparison" {...(back ? { back } : {})}>
        <Skeleton label="Loading the chart" shape="chart" />
        <Skeleton label="Loading the runs" shape="rows" rows={3} />
        <Skeleton label="Loading the metrics" shape="table" rows={6} slow={state.slow} />
      </Screen>
    );
  }
  if (!state.data) {
    return (
      <Screen title={headingOf(props)} large {...(back ? { back } : {})}>
        <Notice tone="danger" title="The comparison did not load" action={{ label: "Try again", onPress: onRetry }}>
          <Stack gap={2}>
            <Text>{state.error?.message ?? "The server did not answer."}</Text>
            {(state.error?.problems ?? []).map((problem) => (
              <Text key={`${problem.field}:${problem.message}`} size="sm" tone="muted">{`${problem.field}: ${problem.message}`}</Text>
            ))}
          </Stack>
        </Notice>
      </Screen>
    );
  }
  return <Ready {...props} content={state.data} back={back} />;
}

function Ready(props: CompareViewProps & { content: CompareContent; back: { label: string; onPress: () => void } | undefined }) {
  const { state, content, local, back } = props;
  const device = useDevice();
  const now = useNow();
  const limit = limitFor(device);
  const picked = select(content, local, limit);
  const hidden = hiddenCount(local, limit);
  const enough = picked.lines.length >= MIN_RUNS;
  const updating = state.stale && !state.error;
  const subtitle = enough
    ? `${plural(picked.lines.length, "run")}, equity rebased to 1.00. Updated ${formatAgo(state.fetched_at, now)}.`
    : "Pick two runs to compare.";
  return (
    <Screen
      title={headingOf(props)}
      large
      subtitle={subtitle}
      {...(back ? { back } : {})}
      {...(updating ? { aside: <Spinner label="Updating the comparison" /> } : {})}
    >
      {state.stale && state.error ? (
        <Notice tone="warning" title="The comparison could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
          {`${state.error.message} Showing the comparison from ${formatAgo(state.fetched_at, now)}.`}
        </Notice>
      ) : null}
      {picked.missing.length > 0 ? (
        <Notice
          tone="warning"
          title={picked.missing.length === 1 ? `Run ${picked.missing[0] ?? ""} no longer exists` : `${plural(picked.missing.length, "run")} no longer exist`}
        >
          {`${picked.missing.length === 1 ? "It was" : `${picked.missing.join(", ")} were`} deleted after this link was made. ${enough ? "The other runs are compared without it." : "Add another run to compare."}`}
        </Notice>
      ) : null}
      {picked.optimizations.map((id) => (
        <Notice key={id} tone="info" title={`Run ${id} is an optimization`} action={{ label: `Remove run ${id}`, onPress: () => props.onRemove(id) }}>
          {`An optimization has no equity curve, so it is left out of the chart. ${enough ? "The other runs are compared without it." : "Add finished backtests to compare."}`}
        </Notice>
      ))}
      {hidden > 0 ? (
        <Notice tone="info" title={`${plural(hidden, "more run")} in the link ${hidden === 1 ? "is" : "are"} not drawn`}>
          {device.platform === "app" && device.widthClass === "phone"
            ? `A phone draws ${limit} lines at most. Remove a run to bring the next one in, or open this on a tablet or the PC.`
            : `This screen draws ${limit} lines at most. Remove a run to bring the next one in.`}
        </Notice>
      ) : null}
      {enough ? (
        <Body {...props} lines={picked.lines} limit={limit} />
      ) : (
        <EmptyState
          icon="chart"
          title="Pick two runs to compare"
          action={{ label: "Add run", onPress: props.onOpenPicker }}
        >
          <Text tone="muted">
            {picked.lines.length === 1
              ? `Run ${picked.lines[0]?.run.id ?? ""} is in the chart. Add at least one more finished backtest to see their equity curves and metrics side by side.`
              : "Choose finished backtests to draw their equity curves on one chart, with their metrics in one table."}
          </Text>
        </EmptyState>
      )}
      {local.removed.length > 0 ? <Removed {...props} limit={limit} /> : null}
      {local.picking ? (
        <AddRunDialog
          candidates={content.candidates}
          local={local}
          limit={limit}
          onSearch={props.onSearch}
          onPick={props.onPick}
          onConfirm={props.onConfirmPick}
          onClose={props.onClosePicker}
        />
      ) : null}
    </Screen>
  );
}

function Body(props: CompareViewProps & { lines: Line[]; limit: number }) {
  const { lines, limit, local } = props;
  const { widthClass, platform } = useDevice();
  const phone = platform === "app" && widthClass === "phone";
  const best = {
    total_return: leader(lines, "total_return"),
    sharpe_ratio: leader(lines, "sharpe_ratio"),
    max_drawdown: leader(lines, "max_drawdown"),
  };
  // The leaders are written as the metrics line writes them.
  const value = (id: string | undefined, key: "return" | "sharpe" | "drawdown") => {
    const line = lines.find((candidate) => candidate.run.id === id);
    return line ? fiveTexts(line.run.metrics)[key] : EMPTY;
  };
  return (
    <>
      <StatBar
        tiles
        label="The best of these runs"
        items={[
          {
            label: "Best Return",
            value: value(best.total_return?.id, "return"),
            note: best.total_return?.id ?? "No run has one",
          },
          {
            label: "Best Sharpe",
            value: value(best.sharpe_ratio?.id, "sharpe"),
            note: best.sharpe_ratio?.id ?? "No run has one",
          },
          {
            label: "Smallest MDD",
            value: value(best.max_drawdown?.id, "drawdown"),
            note: best.max_drawdown?.id ?? "No run has one",
          },
        ]}
      />
      <ChartCard {...props} height={phone ? 200 : 280} full={isFull(local, limit)} />
      <Card title="More metrics">
        <Stack gap={2}>
          <ScrollTable
            label="Metrics of the compared runs, one column per run"
            head={["Metric", ...lines.map((line) => line.run.id)]}
            align={["start", ...lines.map(() => "end" as const)]}
            stickyFirst
            rows={[
              ...METRIC_ROWS.map((row) => [row.label, ...lines.map((line) => row.format(line.run.metrics))]),
              ["Dataset", ...lines.map((line) => line.run.dataset)],
              ["Profile", ...lines.map((line) => line.run.profile)],
            ]}
          />
          <Text size="sm" tone="muted">A dash means the metric cannot be computed for that run: a run that never traded has no Sortino ratio.</Text>
        </Stack>
      </Card>
    </>
  );
}

/** The chart across the whole width, and under it the key: one line of words per run. */
function ChartCard(props: CompareViewProps & { lines: Line[]; limit: number; full: boolean; height: number }) {
  const { lines, height, limit, full } = props;
  const period = periodOf(lines);
  const series: ChartSeries[] = lines.flatMap((line) =>
    line.curve
      ? [
          {
            id: line.run.id,
            label: `${line.run.id} ${line.run.alpha}`,
            color: colorOf(line.slot),
            dash: dashOf(line.slot),
            points: pointsFor(line.curve.points),
          },
        ]
      : [],
  );
  const ends = lines.map((line) => `${line.run.id} ends at ${formatRebased(endOf(line.curve))}`).join(", ");
  const label = period
    ? `Equity of ${plural(lines.length, "run")}, rebased to 1.00, from ${formatDate(period.from)} to ${formatDate(period.to)}. ${ends}.`
    : `Equity of ${plural(lines.length, "run")}, rebased to 1.00.`;
  return (
    <Card
      title="Equity, rebased to 1.00"
      actions={<Button label="Add run" icon="plus" size="sm" variant="secondary" disabled={full} onPress={props.onOpenPicker} />}
    >
      <Stack gap={2}>
        {series.length === 0 ? (
          <Text tone="muted">These runs have no curve: they made no trades, or their series were not stored.</Text>
        ) : (
          <LineChart
            label={label}
            name="Equity of the runs"
            series={series}
            baseline={1}
            yFormat={(value) => value.toFixed(2)}
            xFormat={(t) => formatDate(new Date(t).toISOString())}
            valueFormat={(value) => formatRebased(value)}
            defaultPoint={props.point}
            height={height}
          />
        )}
        <Key {...props} />
        <Text size="sm" tone="muted" announce>
          {full
            ? `${lines.length} of ${limit} runs: that is the most this screen draws. Remove a run to add another.`
            : `${lines.length} of ${limit} runs. Each line has its own colour and pattern.`}
          {period?.differs
            ? " The runs cover different periods: each line starts at 1.00 on its own first bar."
            : " Every line starts at 1.00, so 1.18 means the run gained 18 %."}
        </Text>
      </Stack>
    </Card>
  );
}

function Key(props: CompareViewProps & { lines: Line[] }) {
  const { lines } = props;
  const { widthClass } = useDevice();
  const phone = widthClass === "phone";
  const items: RowItem[] = lines.map(
    (line): RowItem => ({
      id: line.run.id,
      primary: (
        <Stack direction="row" gap={2} align="center" wrap>
          <LineSwatch color={colorOf(line.slot)} dash={dashOf(line.slot)} />
          <Text variant="mono" weight="medium">{line.run.id}</Text>
          <Text size="sm" lines={2}>{line.run.alpha}</Text>
        </Stack>
      ),
      secondary: <Text size="sm" tone="muted">{`${DASH_WORD[dashOf(line.slot)]}, ends at ${formatRebased(endOf(line.curve))}`}</Text>,
      below: <ResultLine label={`Result of ${line.run.id}`} metrics={line.run.metrics} />,
      action: (
        <Button label="Remove" iconOnly={phone} size="sm" variant="ghost" icon="close" context={`run ${line.run.id}`} onPress={() => props.onRemove(line.run.id)} />
      ),
      actionAt: "end",
    }),
  );
  return <RowList label="Runs in this chart" items={items} />;
}

function Removed(props: CompareViewProps & { limit: number }) {
  const { local, limit, state } = props;
  const full = isFull(local, limit);
  const known = (id: string) => state.data?.view.runs.find((run) => run.id === id) ?? state.data?.candidates.find((run) => run.id === id);
  const items: RowItem[] = local.removed.map((id): RowItem => ({
    id,
    primary: <Text variant="mono" weight="medium">{id}</Text>,
    secondary: <Text size="sm" tone="muted" lines={1}>{known(id)?.alpha ?? "Removed from the chart"}</Text>,
    trailing: <Button label="Add back" size="sm" variant="secondary" icon="plus" context={`run ${id}`} disabled={full} onPress={() => props.onAddBack(id)} />,
  }));
  const content: ReactNode = <RowList label="Runs removed from the chart" items={items} />;
  return (
    <Card title="Removed from this comparison">
      <Stack gap={2}>
        {content}
        {full ? <Text size="sm" tone="muted">The chart is full. Remove a run to add one back.</Text> : null}
      </Stack>
    </Card>
  );
}
