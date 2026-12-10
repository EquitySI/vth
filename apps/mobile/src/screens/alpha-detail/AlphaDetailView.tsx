import type { AlphaDetail as AlphaContent } from "../../api/research";
import type { AlphaParam, AlphaRunRow } from "../../design/contract/alphas";
import type { ScreenState } from "../../design/contract/common";
import {
  Badge,
  Button,
  Card,
  CodeView,
  EmptyState,
  KeyValue,
  LineChart,
  Notice,
  Screen,
  Skeleton,
  Spinner,
  Stack,
  Table,
  Text,
  useDevice,
  type Column,
} from "../../design/primitives";
import { fileName, formatDefault, formatReturn, formatSharpe, signTone } from "../alphas/format";
import { ErrorText, MetricStats, stateBadge } from "../alphas/parts";
import { formatCompact, equityLabel, pointsFor } from "../run-detail/format";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount, formatMoney, formatMonth, plural } from "../shared/format";
import { OnPcNote } from "../universe-shared/OnPcNote";
import { namesShort } from "../universe-shared/resolve";

// S-05: one alpha (Spec 16 section 18.5): its latest backtest, parameters, source and runs. On a phone it is its own
// screen (`/alphas/<name>`), on a tablet the pane beside the list. The app only reads: Add to pool and Open in Studio
// are the PC's.

export interface AlphaDetailViewProps {
  name: string;
  state: ScreenState<AlphaContent>;
  /** The point the equity curve shows before anyone points at it, as a share along it. */
  point?: number;
  /** Go back to the library (phone), or close the pane (tablet). */
  onClose: () => void;
  onRetry: () => void;
  /** Go to an address of the app: a run, the runs of this alpha. */
  onAddress: (address: string) => void;
}

export function AlphaDetailView(props: AlphaDetailViewProps) {
  const { widthClass } = useDevice();
  const { name, state } = props;
  const subtitle = state.data ? subtitleOf(state.data) : undefined;
  return (
    <Screen
      title={name}
      large
      {...(subtitle ? { subtitle } : {})}
      {...(widthClass === "phone" ? { back: { label: "Alphas", onPress: props.onClose } } : {})}
      {...(state.stale && !state.error ? { aside: <Spinner label="Updating the alpha" /> } : {})}
    >
      <Body {...props} />
    </Screen>
  );
}

function subtitleOf(data: AlphaContent): string {
  return [fileName(data.source.path), data.lookback === null ? null : `lookback ${formatCount(data.lookback)}`].filter(Boolean).join(", ");
}

function Body(props: AlphaDetailViewProps) {
  const { state, name, onRetry } = props;
  const data = state.data;
  if (state.status === "loading") {
    return (
      <Stack gap={3}>
        <Skeleton label={`Loading ${name}`} shape="figures" />
        <Skeleton label="Loading the chart" shape="chart" slow={state.slow} />
      </Stack>
    );
  }
  if (!data) {
    const missing = state.error?.code === "ALPHA_NOT_FOUND";
    return (
      <Notice
        tone={missing ? "warning" : "danger"}
        title={missing ? `There is no alpha named ${name}` : `${name} did not load`}
        {...(missing ? { action: { label: "Back to the library", onPress: props.onClose } } : { action: { label: "Try again", onPress: onRetry } })}
      >
        <ErrorText error={state.error} />
      </Notice>
    );
  }
  return (
    <Stack gap={3}>
      {state.stale && state.error ? (
        <Notice tone="warning" title="The alpha could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
          {state.error.message}
        </Notice>
      ) : null}
      <Facts data={data} />
      <Latest {...props} data={data} />
      <Parameters params={data.params} />
      <Source data={data} />
      <Runs {...props} data={data} />
      <OnPcNote>Editing the source, Optimize, the pool and the Studio are on the PC.</OnPcNote>
    </Stack>
  );
}

function Facts({ data }: { data: AlphaContent }) {
  return (
    <Card>
      <Stack gap={2}>
        <Text>{data.description === "" ? "No description." : data.description}</Text>
        <KeyValue
          columns="line"
          items={[
            { label: "File", value: fileName(data.source.path), mono: true },
            { label: "Lookback", value: data.lookback === null ? "Not declared" : `${formatCount(data.lookback)} bars` },
            { label: "Version", value: data.source.etag || "-", mono: true },
            { label: "Datasets", value: data.datasets.length === 0 ? "None yet" : namesShort(data.datasets), mono: true },
          ]}
        />
      </Stack>
    </Card>
  );
}

function Latest(props: AlphaDetailViewProps & { data: AlphaContent }) {
  const { data } = props;
  if (data.latest === null) {
    return (
      <Card title="Latest backtest" headingLevel={2}>
        <EmptyState icon="chart" title={data.runs.length === 0 ? "No backtest of this alpha yet" : "No backtest of this alpha has succeeded yet"} headingLevel={3}>
          <Text tone="muted">Run one on the PC. Its metrics and equity curve show here.</Text>
        </EmptyState>
      </Card>
    );
  }
  const { latest, equity } = data;
  const start = equity[0]?.v;
  return (
    <Card
      title="Latest backtest"
      headingLevel={2}
      actions={<Button label={`Open run ${latest.run_id}`} variant="link" size="sm" onPress={() => props.onAddress(`/runs/${latest.run_id}`)} />}
    >
      <Stack gap={3}>
        <MetricStats label={`Latest result of ${data.name}`} metrics={latest.metrics} />
        {equity.length > 1 ? (
          <LineChart
            label={equityLabel("Equity", equity, null, formatCompact)}
            name="Equity"
            series={[{ id: "equity", label: "Equity", color: "s1", points: pointsFor(equity) }]}
            {...(start === undefined ? {} : { baseline: start })}
            yFormat={formatCompact}
            xFormat={formatMonth}
            valueFormat={(value) => formatMoney(value)}
            defaultPoint={props.point}
            height={160}
          />
        ) : (
          <Text tone="muted">The run kept no equity curve.</Text>
        )}
      </Stack>
    </Card>
  );
}

function Parameters({ params }: { params: readonly AlphaParam[] }) {
  const columns: Column<AlphaParam>[] = [
    { key: "name", header: "Name", primary: true, cell: (param) => <Text variant="mono" weight="medium">{param.name}</Text> },
    { key: "type", header: "Type", cell: (param) => <Text variant="mono" size="sm" tone="muted">{param.type}</Text> },
    { key: "default", header: "Default", cell: (param) => <Text variant="mono">{formatDefault(param)}</Text> },
    {
      key: "choices",
      header: "Choices",
      cell: (param) => (
        <Text variant="mono" size="sm" tone="muted">
          {param.choices === null ? "Any value" : param.choices.map((choice) => formatDefault({ type: param.type, default: choice })).join(", ")}
        </Text>
      ),
    },
  ];
  return (
    <Card title="Parameters" headingLevel={2}>
      {params.length === 0 ? <Text tone="muted">This alpha has no parameters.</Text> : <Table label="Parameters" columns={columns} rows={params} rowKey={(param) => param.name} dense />}
    </Card>
  );
}

function Source({ data }: { data: AlphaContent }) {
  return (
    <Card title="Source" headingLevel={2}>
      <Stack gap={2}>
        <Text size="sm" tone="muted">{`${fileName(data.source.path)}, read only.`}</Text>
        <CodeView label={`Source of ${data.name}`} code={data.source.source} visibleLines={12} />
      </Stack>
    </Card>
  );
}

function Runs(props: AlphaDetailViewProps & { data: AlphaContent }) {
  const { data } = props;
  const now = useNow();
  if (data.runs.length === 0) {
    return null;
  }
  const columns: Column<AlphaRunRow>[] = [
    { key: "id", header: "Run", primary: true, cell: (run) => <Text variant="mono" weight="medium" nowrap>{run.id}</Text> },
    {
      key: "state",
      header: "Status",
      cell: (run) => {
        const { word, tone } = stateBadge(run.state);
        return <Badge label={word} tone={tone} dot />;
      },
    },
    {
      key: "total_return",
      header: "Return",
      align: "end",
      cell: (run) => (
        <Text variant="number" weight="medium" tone={signTone(run.total_return)}>
          {formatReturn(run.total_return)}
        </Text>
      ),
    },
    { key: "sharpe", header: "Sharpe", align: "end", cell: (run) => <Text variant="number">{formatSharpe(run.sharpe_ratio)}</Text> },
    { key: "created", header: "Created", optional: true, cell: (run) => <Text size="sm" tone="muted" nowrap>{formatAgo(run.created, now)}</Text> },
  ];
  return (
    <Card
      title="Runs"
      headingLevel={2}
      actions={<Button label="Runs of this alpha" variant="link" size="sm" icon="runs" onPress={() => props.onAddress(`/runs?alpha=${encodeURIComponent(data.name)}`)} />}
    >
      <Stack gap={2}>
        <Text size="sm" tone="muted">
          {data.runs_total > data.runs.length ? `The latest ${formatCount(data.runs.length)} of ${plural(data.runs_total, "run")}, newest first.` : `${plural(data.runs_total, "run")}, newest first.`}
        </Text>
        <Table
          label={`Runs of ${data.name}`}
          columns={columns}
          rows={data.runs}
          rowKey={(run) => run.id}
          onOpen={(run) => props.onAddress(`/runs/${run.id}`)}
          openLabel={(run) => `Open run ${run.id}`}
        />
      </Stack>
    </Card>
  );
}
