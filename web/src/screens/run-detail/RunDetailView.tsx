import type { ScreenState } from "../../design/contract/common";
import type { Run, RunDetailView as RunDetailContent, Step, TradeRow, TradesPage } from "../../design/contract/runs";
import {
  Badge,
  Button,
  Card,
  Code,
  Dialog,
  EmptyState,
  Grid,
  KeyValue,
  LineChart,
  MetricStrip,
  Notice,
  ProgressBar,
  Screen,
  Skeleton,
  Spinner,
  Stack,
  Table,
  Text,
  useDevice,
  type DotTone,
  type Column,
} from "../../design/primitives";
import { useNow } from "../shared/clock";
import { WalkForwardCard, walkOf } from "./walkForward";
import {
  EMPTY,
  formatAgo,
  formatClock,
  formatCount,
  formatDate,
  formatDateTime,
  formatDuration,
  formatMoney,
  formatMonth,
  formatPercent,
  formatRatio,
  plural,
} from "../shared/format";
import { KIND_WORD, STATE_TONE, STATE_WORD, formatReturn, metricOf, signTone } from "../runs/format";
import { fiveMetrics } from "../runs/metrics";
import { StepList, stepColumns } from "../runs/stepColumns";
import { BookSection } from "./BookSection";
import { AssumptionsCard, SectionTitle } from "./parts";
import {
  configValue,
  describeEvent,
  equityLabel,
  formatCompact,
  formatPrice,
  formatQty,
  humanize,
  paramsText,
  periodOf,
  pointsFor,
} from "./format";
import { tradePages } from "./runDetailModel";

// S-09: one run (Spec 16 section 18.9): its header, the metrics, the equity curve with the drawdown
// below it, the trades, the request and the diagnostics. A running run shows its progress, a failed
// run its error, an optimization its steps, and a book run the book and each leg.

export interface RunDetailViewProps {
  /** The id the screen was opened for: it titles the screen while nothing has loaded. */
  runId: string;
  state: ScreenState<RunDetailContent>;
  /** The run finished while the screen was open: its metrics are marked Updated. */
  updated?: boolean;
  tradesBusy?: boolean;
  tradesFailed?: boolean;
  confirmDelete?: boolean;
  deleting?: boolean;
  /** The book leg whose series is being asked for again. */
  legBusy?: string | null;
  /** The point the charts show before anyone points at them, as a share along the period (the gallery). */
  point?: number;
  onRetry: () => void;
  onTradesPage: (page: number) => void;
  onRunAgain: () => void;
  onAskDelete: () => void;
  onConfirmDelete: () => void;
  onCancelDelete: () => void;
  /** Asks for the series of one leg of a book run again; without it a failed leg shows its error and no retry. */
  onRetryLeg?: (leg: string) => void;
  /** Go to an address of this app: "/research/runs" or the alpha. */
  onAddress: (address: string) => void;
}

export function RunDetailView(props: RunDetailViewProps) {
  const { runId, state, onRetry, onAddress } = props;
  const { platform, widthClass } = useDevice();
  const back = platform === "app" && widthClass === "phone" ? { label: "Runs", onPress: () => onAddress("/research/runs") } : undefined;
  const title = `Run ${runId}`;

  if (state.status === "loading") {
    return (
      <Screen title={title} large back={back} subtitle="Loading the run">
        <Skeleton label="Loading the metrics" shape="figures" rows={6} />
        <Skeleton label="Loading the chart" shape="chart" />
        <Skeleton label="Loading the trades" shape="table" rows={6} slow={state.slow} />
        <Skeleton label="Loading the setup and checks" shape="rows" rows={4} />
      </Screen>
    );
  }
  if (!state.data) {
    if (state.error?.code === "NOT_FOUND") {
      return (
        <Screen title={title} large back={back}>
          <EmptyState
            icon="search"
            title="This run no longer exists"
            action={{ label: "Open Runs", onPress: () => onAddress("/research/runs"), variant: "secondary" }}
          >
            <Text tone="muted">{`${runId} was deleted, or it never existed on this computer. Open Runs to pick another one.`}</Text>
          </EmptyState>
        </Screen>
      );
    }
    return (
      <Screen title={title} large back={back}>
        <Notice
          tone="danger"
          title="The run did not load"
          action={{ label: "Try again", onPress: onRetry }}
          secondaryAction={{ label: "Back to Runs", onPress: () => onAddress("/research/runs") }}
        >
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
  return <RunDetailReady {...props} data={state.data} state={state} back={back} />;
}

interface ReadyProps extends RunDetailViewProps {
  data: RunDetailContent;
  back: { label: string; onPress: () => void } | undefined;
}

/** The state as the app's dot: the same tones as the badge, a cancelled run a ring. */
function dotOf(state: Run["state"]): DotTone {
  const tone = STATE_TONE[state];
  return tone === "success" || tone === "danger" || tone === "info" || tone === "warning" ? tone : "muted";
}

function RunDetailReady(props: ReadyProps) {
  const { data, state, back } = props;
  const { platform } = useDevice();
  const now = useNow();
  const run = data.run;
  const pc = platform === "pc";
  const inSampleOnly = run.metrics?.in_sample_only === true;
  const aside = (
    <>
      {state.stale && !state.error ? <Spinner label="Updating the run" /> : null}
      {inSampleOnly ? <Badge label="In-sample only" tone="warning" icon="alert" /> : null}
      {pc ? <Badge label={STATE_WORD[run.state]} tone={STATE_TONE[run.state]} dot announce={run.state === "running"} /> : null}
      {pc ? <Button label="Delete" icon="trash" variant="ghost" onPress={props.onAskDelete} context={run.id} /> : null}
    </>
  );
  const kind = run.book ? `Book of ${run.book.legs} legs` : KIND_WORD[run.kind];
  return (
    <Screen
      title={`Run ${run.id}`}
      subtitle={`${kind}, created ${formatDateTime(run.created)} (${formatAgo(run.created, now)})`}
      large
      status={{ tone: dotOf(run.state), label: STATE_WORD[run.state], announce: run.state === "running" }}
      back={back}
      aside={aside}
    >
      {state.stale && state.error ? (
        <Notice tone="warning" title="The run could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
          {`${state.error.message} Showing the run from ${formatAgo(state.fetched_at, now)}.`}
        </Notice>
      ) : null}
      <Facts data={data} now={now} onAddress={props.onAddress} />
      <Body {...props} />
      {props.confirmDelete ? <DeleteDialog {...props} /> : null}
    </Screen>
  );
}

function Facts({ data, now, onAddress }: { data: RunDetailContent; now: Date; onAddress: (address: string) => void }) {
  const { platform } = useDevice();
  const run = data.run;
  const running = run.state === "running";
  const facts: { label: string; value: string; to?: string }[] = [
    { label: "Alpha", value: run.alpha, to: `/research/alphas?alpha=${encodeURIComponent(run.alpha)}` },
    { label: "Dataset", value: run.dataset },
    { label: "Profile", value: run.profile },
    { label: "Period", value: periodOf(data) },
    running
      ? { label: "Elapsed", value: formatDuration(now.getTime() - new Date(run.created).getTime()) }
      : { label: "Took", value: formatDuration(run.duration_ms) },
  ];
  const list = (
    <KeyValue
      columns="line"
      items={facts.map((fact) => ({
        label: fact.label,
        value: fact.to ? (
          <Button label={fact.value} variant="link" context="in the Alpha library" onPress={() => onAddress(fact.to ?? "/research/alphas")} />
        ) : (
          fact.value
        ),
      }))}
    />
  );
  return platform === "app" ? <Card>{list}</Card> : list;
}

function Body(props: ReadyProps) {
  const { data } = props;
  const run = data.run;
  if (run.state === "running") {
    return <RunningSection {...props} />;
  }
  if (run.state === "failed") {
    return <FailedSection {...props} />;
  }
  if (run.state === "cancelled") {
    return (
      <>
        <Notice tone="info" title="This run was cancelled">
          It stopped before it finished, so it has no metrics. The request below is kept.
        </Notice>
        <RequestSection data={data} />
      </>
    );
  }
  if (run.kind === "optimization") {
    return (
      <>
        <OptimizationSection data={data} updated={props.updated === true} />
        <RequestSection data={data} />
      </>
    );
  }
  if (data.book) {
    return (
      <>
        <BookSection
          data={data}
          book={data.book}
          updated={props.updated === true}
          legBusy={props.legBusy ?? null}
          onRetryLeg={props.onRetryLeg}
          point={props.point}
        />
        <AssumptionsCard lines={data.book.book.assumptions} />
      </>
    );
  }
  return (
    <>
      <BacktestMetrics run={run} updated={props.updated === true} />
      <Curves data={data} point={props.point} />
      <TradesSection {...props} trades={data.trades} />
      <RequestSection data={data} />
    </>
  );
}

// ------------------------------------------------------------------------------------------ sections

function BacktestMetrics({ run, updated }: { run: Run; updated: boolean }) {
  const { platform } = useDevice();
  const m = (key: string) => metricOf(run, key);
  const strip = (
    <MetricStrip
      label={`Result of ${run.id}`}
      items={fiveMetrics(run.metrics)}
      extra={[
        { label: "CAGR", value: formatReturn(m("cagr")) },
        { label: "Longest under a peak", value: m("max_drawdown_days") === null ? EMPTY : plural(m("max_drawdown_days") ?? 0, "day") },
        { label: "Sortino", value: formatRatio(m("sortino_ratio")) },
        { label: "Calmar", value: formatRatio(m("calmar_ratio")) },
        { label: "Profit factor", value: formatRatio(m("profit_factor")) },
        { label: "Trades", value: formatCount(m("trades")) },
        { label: "Fees paid", value: formatMoney(m("fees_paid")) },
      ]}
    />
  );
  const badge = updated ? <Badge label="Updated" tone="info" /> : null;
  return platform === "app" ? (
    <Card title="Metrics" actions={badge}>
      {strip}
    </Card>
  ) : (
    <Stack gap={2}>
      <SectionTitle title="Metrics">{badge}</SectionTitle>
      {strip}
    </Stack>
  );
}

function Curves({ data, point }: { data: RunDetailContent; point: number | undefined }) {
  const { platform } = useDevice();
  const equity = data.equity ?? [];
  const drawdown = data.drawdown ?? [];
  const app = platform === "app";
  if (equity.length < 2) {
    return (
      <Card title="Equity and drawdown">
        <Text tone="muted">This run has no curve: it made no trades, or its series was not stored.</Text>
      </Card>
    );
  }
  const lowest = drawdown.length > 0 ? Math.min(...drawdown.map((entry) => entry.v)) : null;
  const start = equity[0]?.v ?? 0;
  const currency = data.currency ?? undefined;
  return (
    <Card
      title="Equity and drawdown"
      actions={
        data.bars === null ? undefined : (
          <Text size="sm" tone="muted">{`${formatCount(data.bars)} bars drawn as ${formatCount(equity.length)} points`}</Text>
        )
      }
    >
      <Stack gap={2}>
        <LineChart
          label={equityLabel("Equity", equity, lowest, formatCompact)}
          name="Equity"
          series={[{ id: "equity", label: "Equity", color: "s1", points: pointsFor(equity) }]}
          baseline={start}
          yFormat={formatCompact}
          xFormat={formatMonth}
          valueFormat={(value) => formatMoney(value, currency)}
          defaultPoint={point}
          height={app ? 170 : 220}
        />
        <Text size="sm" tone="muted" weight="medium">Drawdown</Text>
        <LineChart
          label={`Drawdown from 0 down to ${formatPercent(lowest, { decimals: 1 })}`}
          name="Drawdown"
          series={[{ id: "drawdown", label: "Drawdown", color: "bad", fill: true, points: pointsFor(drawdown) }]}
          domain={{ max: 0 }}
          yFormat={(value) => formatPercent(value, { decimals: 0 })}
          xFormat={formatMonth}
          valueFormat={(value) => formatPercent(value, { decimals: 1 })}
          defaultPoint={point}
          height={app ? 90 : 100}
        />
      </Stack>
    </Card>
  );
}

function TradesSection(props: ReadyProps & { trades: TradesPage | null }) {
  const { trades } = props;
  const { platform, widthClass } = useDevice();
  const phone = widthClass === "phone";
  if (!trades) {
    return null;
  }
  if (trades.total === 0) {
    return (
      <Card title="Trades">
        <Text tone="muted">This run made no trades: the alpha never asked for a position the profile would take.</Text>
      </Card>
    );
  }
  const pages = tradePages(trades);
  const first = (trades.page - 1) * trades.page_size + 1;
  const time = (row: TradeRow) => <Text size="sm" tone="muted" nowrap>{formatDateTime(row.datetime)}</Text>;
  const columns: Column<TradeRow>[] = [
    {
      key: "symbol",
      header: "Symbol",
      primary: true,
      keep: true,
      cell: (row) => (
        <Stack direction="row" gap={2} align="center" wrap>
          <Text weight="medium">{row.symbol}</Text>
          <Badge label={row.side === "BUY" ? "Buy" : "Sell"} tone={row.side === "BUY" ? "info" : "default"} quiet />
          {phone ? time(row) : null}
        </Stack>
      ),
    },
    // A phone's card says the time beside the symbol: one line less for each fill.
    ...(phone ? [] : [{ key: "time", header: "Time", cell: time }]),
    { key: "qty", header: "Quantity", align: "end", cell: (row) => <Text variant="number">{formatQty(row.qty)}</Text> },
    { key: "price", header: "Price", align: "end", cell: (row) => <Text variant="number">{formatPrice(row.price)}</Text> },
    { key: "value", header: "Value", align: "end", optional: true, cell: (row) => <Text variant="number">{formatMoney(row.value)}</Text> },
    { key: "fee", header: "Fee", align: "end", optional: true, hideBelow: "wide", cell: (row) => <Text variant="number">{formatPrice(row.fee)}</Text> },
    {
      key: "pnl",
      header: "PnL",
      align: "end",
      cell: (row) => (
        <Text variant="number" tone={signTone(row.pnl)}>
          {row.pnl === null ? EMPTY : `${row.pnl > 0 ? "+" : ""}${formatMoney(row.pnl)}`}
        </Text>
      ),
    },
    { key: "reason", header: "Reason", optional: true, cell: (row) => <Text size="sm" variant="mono" tone="muted" nowrap>{row.reason}</Text> },
  ];
  return (
    <Card
      title="Trades"
      actions={<Text size="sm" tone="muted" variant="number">{`${formatCount(trades.total)} fills`}</Text>}
    >
      <Table label="Trades" dense columns={columns} rows={trades.rows} rowKey={(row) => row.fill_id} />
      {props.tradesFailed ? (
        <Notice tone="danger" title="That page of trades did not load" action={{ label: "Try again", onPress: () => props.onTradesPage(trades.page) }}>
          The trades of this run are still stored. Try the page again.
        </Notice>
      ) : null}
      {platform === "pc" || pages > 1 ? (
        <Stack direction="row" gap={2} align="center" justify="between" wrap>
          <Text size="sm" tone="muted" variant="number">{`Fills ${formatCount(first)} to ${formatCount(first + trades.rows.length - 1)} of ${formatCount(trades.total)}`}</Text>
          <Stack direction="row" gap={2} align="center" wrap>
            {props.tradesBusy ? <Spinner label="Loading trades" /> : null}
            <Button
              label="Previous"
              size="sm"
              variant="secondary"
              disabled={trades.page <= 1 || props.tradesBusy === true}
              onPress={() => props.onTradesPage(trades.page - 1)}
              context="page of trades"
            />
            <Text size="sm" variant="number">{`Page ${formatCount(trades.page)} of ${formatCount(pages)}`}</Text>
            <Button
              label="Next"
              size="sm"
              variant="secondary"
              disabled={trades.page >= pages || props.tradesBusy === true}
              onPress={() => props.onTradesPage(trades.page + 1)}
              context="page of trades"
            />
          </Stack>
        </Stack>
      ) : null}
    </Card>
  );
}

function OptimizationSection({ data, updated }: { data: RunDetailContent; updated: boolean }) {
  const run = data.run;
  const m = run.metrics ?? {};
  const inSampleOnly = m.in_sample_only === true;
  const warning = typeof m.warning === "string" ? m.warning : null;
  const split = typeof m.split_time === "string" ? m.split_time : null;
  const num = (key: string) => metricOf(run, key);
  const objective = typeof m.objective === "string" ? humanize(m.objective) : EMPTY;
  const best = data.steps?.steps.find((step) => step.rank === 1);
  const bestMetrics = best ? (best.test_metrics ?? best.train_metrics) : null;
  const measured = best?.test_metrics ? "out-of-sample" : "in-sample";
  const walk = walkOf(m);
  return (
    <>
      {inSampleOnly ? (
        <Notice tone="warning" title="In-sample only">
          {warning ?? "The split is off, so every number here is in-sample."}
        </Notice>
      ) : warning ? (
        <Notice tone="warning" title="Check for overfitting">
          {warning}
        </Notice>
      ) : null}
      <Stack gap={2}>
        <SectionTitle title="Result">{updated ? <Badge label="Updated" tone="info" /> : null}</SectionTitle>
        <MetricStrip
          label={`Search of ${run.id}`}
          items={[
            { label: "Objective", value: objective },
            { label: "Combinations", value: formatCount(num("combinations")) },
            { label: "Best in-sample", value: formatRatio(num("best_train")), note: "on the data the search used" },
            {
              label: "Best out-of-sample",
              value: formatRatio(num("best_test")),
              note: inSampleOnly ? "not measured: the split is off" : "on data the search did not see",
            },
            { label: "Rank correlation", value: formatRatio(num("rank_correlation")), note: inSampleOnly ? "needs a split" : undefined },
          ]}
          extra={[{ label: "Split at", value: split ? `${formatDate(split)}, training before, test after` : "No split, every bar was used for the search" }]}
        />
      </Stack>
      {best && bestMetrics ? (
        <Stack gap={2}>
          <SectionTitle title="Best step">
            <Text size="sm" tone="muted">{`${paramsText(best.params)}, ${measured}`}</Text>
          </SectionTitle>
          <MetricStrip label={`Best step of ${run.id}`} items={fiveMetrics(bestMetrics)} />
        </Stack>
      ) : null}
      {data.steps ? <StepsCard steps={data.steps.steps} objective={data.steps.objective} total={data.steps.total} inSampleOnly={inSampleOnly} /> : null}
      {walk ? <WalkForwardCard walk={walk} objective={typeof m.objective === "string" ? m.objective : "sharpe_ratio"} /> : null}
    </>
  );
}

function StepsCard({ steps, objective, total, inSampleOnly }: { steps: Step[]; objective: string; total: number; inSampleOnly: boolean }) {
  // The split rule (Spec 16 section 9): training figures never show without the test columns, unless the split is off.
  const withTest = !inSampleOnly;
  const { platform } = useDevice();
  const name = (step: Step) => (
    <Stack direction="row" gap={2} align="center" wrap>
      <Text weight="bold" variant="number">{step.rank === null ? EMPTY : `#${step.rank}`}</Text>
      <Text variant="mono">{paramsText(step.params)}</Text>
      {step.eligible ? null : <Badge label="Too few trades" tone="warning" quiet />}
    </Stack>
  );
  const options = { objective, objectiveName: humanize(objective), withTest };
  const columns: Column<Step>[] = [{ key: "params", header: "Parameters", primary: true, cell: name }, ...stepColumns(options)];
  return (
    <Card title="Steps" actions={<Text size="sm" tone="muted" variant="number">{plural(total, "combination")}</Text>}>
      {platform === "app" ? (
        <StepList {...options} steps={steps} name={name} />
      ) : (
        <Table label="Optimization steps" dense columns={columns} rows={steps} rowKey={(step) => String(step.index)} />
      )}
      {withTest ? null : (
        <Text size="sm" tone="muted">In-sample only: there is no out-of-sample line because the split is off.</Text>
      )}
    </Card>
  );
}

function RunningSection(props: ReadyProps) {
  const { data } = props;
  const run = data.run;
  const now = useNow();
  const progress = run.progress ?? 0;
  const events = run.events ?? [];
  return (
    <>
      <Card title="Progress">
        <Stack gap={2}>
          <ProgressBar label={`Progress of run ${run.id}`} value={progress / 100} />
          <Stack direction="row" gap={4} wrap>
            <Text weight="bold" variant="number">{`${progress} %`}</Text>
            <Text tone="muted">{`${formatDuration(now.getTime() - new Date(run.created).getTime())} elapsed`}</Text>
            <Text tone="muted">The progress refreshes every 10 s.</Text>
          </Stack>
        </Stack>
      </Card>
      <Card title="Events so far">
        <Table
          label="Events so far"
          dense
          rows={events}
          rowKey={(event) => `${event.t}:${event.kind}`}
          columns={[
            { key: "kind", header: "Event", primary: true, cell: (event) => <Text variant="mono" size="sm" weight="medium">{event.kind}</Text> },
            { key: "detail", header: "What happened", wide: true, cell: (event) => <Text>{describeEvent(event)}</Text> },
            { key: "t", header: "Time", optional: true, cell: (event) => <Text size="sm" tone="muted" variant="number">{formatClock(event.t)}</Text> },
          ]}
        />
      </Card>
      <Stack gap={2}>
        <SectionTitle title="Metrics" />
        <Card>
          <Text tone="muted">The metrics, the curve and the trades appear here when the run finishes.</Text>
        </Card>
      </Stack>
      <RequestSection data={data} />
    </>
  );
}

function FailedSection(props: ReadyProps) {
  const { data } = props;
  const run = data.run;
  const { platform } = useDevice();
  return (
    <>
      <Notice
        tone="danger"
        title="The run failed"
        {...(platform === "pc" ? { action: { label: "Run again", onPress: props.onRunAgain, variant: "primary" as const } } : {})}
      >
        <Stack gap={2}>
          <Text>{run.error ?? "The engine stopped without saying why."}</Text>
          <Text tone="muted">
            {platform === "pc"
              ? "Fix the cause, then run it again. The request below is kept, so nothing has to be typed twice."
              : "Fix the cause on the PC and run it again there. The request below is kept."}
          </Text>
        </Stack>
      </Notice>
      <Stack gap={2}>
        <SectionTitle title="Metrics" />
        <Card>
          <Text tone="muted">This run has no metrics: it stopped before it finished.</Text>
        </Card>
      </Stack>
      <RequestSection data={data} />
    </>
  );
}

function RequestSection({ data }: { data: RunDetailContent }) {
  const run = data.run;
  const diagnostics = run.diagnostics;
  const checked = diagnostics?.checked === true;
  const checkBars = diagnostics?.check_bars;
  const counts = (value: unknown): string =>
    typeof value === "object" && value !== null
      ? Object.entries(value as Record<string, unknown>).map(([key, count]) => `${key} ${String(count)}`).join(", ") || "none"
      : EMPTY;
  return (
    <>
      <Grid min={340} gap={3}>
        <Card title="Request" fill>
          <KeyValue
            columns={1}
            items={[
              { label: "Alpha", value: run.alpha },
              { label: "Dataset", value: run.dataset },
              { label: "Profile", value: run.profile },
              { label: "Parameters", value: paramsText(run.request.params as Record<string, unknown> | undefined) },
              { label: "Starting cash", value: configValue(run, "initial_cash") },
              { label: "Fills at", value: configValue(run, "fill_at") },
              { label: "Slippage", value: configValue(run, "slippage_bps") === EMPTY ? EMPTY : `${configValue(run, "slippage_bps")} bps` },
            ]}
          />
          <Code label="Request as sent to the engine">{JSON.stringify(run.request, null, 2)}</Code>
        </Card>
        <Card title="Diagnostics" fill>
          {diagnostics ? (
            <KeyValue
              columns={1}
              items={[
                { label: "Bars", value: formatCount(typeof diagnostics.bars === "number" ? diagnostics.bars : null) },
                { label: "Symbols", value: formatCount(typeof diagnostics.symbols === "number" ? diagnostics.symbols : null) },
                { label: "Interval", value: String(diagnostics.interval ?? EMPTY) },
                { label: "Look-ahead pre-check", value: checked ? `Passed on ${String(checkBars ?? "?")} bars` : "Not run" },
                { label: "Rules applied", value: counts(diagnostics.rule_counts) },
                { label: "Orders rejected", value: counts(diagnostics.rejection_counts) },
                { label: "Dataset fingerprint", value: run.dataset_fingerprint ?? EMPTY, mono: true },
                { label: "Alpha source", value: run.source_hash ?? EMPTY, mono: true },
              ]}
            />
          ) : (
            <Text tone="muted">No diagnostics: the run stopped before the engine produced any.</Text>
          )}
        </Card>
      </Grid>
      {data.assumptions.length > 0 && run.state === "succeeded" ? <AssumptionsCard lines={data.assumptions} /> : null}
    </>
  );
}

function DeleteDialog(props: ReadyProps) {
  const run = props.data.run;
  return (
    <Dialog
      title={`Delete run ${run.id}?`}
      tone="danger"
      icon="trash"
      onClose={props.onCancelDelete}
      actions={
        <>
          <Button label="Cancel" variant="secondary" onPress={props.onCancelDelete} />
          <Button label="Delete run" variant="danger" busy={props.deleting === true} onPress={props.onConfirmDelete} />
        </>
      }
    >
      <Text>This removes the run with its curves and trades from this computer. The alpha and the dataset stay. It cannot be undone.</Text>
    </Dialog>
  );
}
