import type { ReactNode } from "react";
import type { AlphaDetailView as AlphaContent, AlphaParam, AlphaRunRow } from "../../design/contract/alphas";
import type { ScreenState } from "../../design/contract/common";
import type { MarketSymbols, Universe } from "../../design/contract/universe";
import {
  Badge,
  Button,
  Card,
  CodeView,
  Dialog,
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
import { formatCompact, equityLabel, pointsFor } from "../run-detail/format";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount, formatMoney, formatMonth, plural } from "../shared/format";
import { formatDefault, fileName, formatReturn, formatSharpe, signTone } from "../alphas/format";
import { ErrorText, MetricStats, stateBadge } from "../alphas/parts";
import { Missing } from "../universe-shared/UniversePicker";
import { datasetsLine, filterWords, resolveUniverse } from "../universe-shared/resolve";
import { pageAddress } from "./pageModel";

// S-05: one alpha (Spec 16 section 18.5): its latest backtest, parameters, source and runs. On the PC it is a
// dialog over the library (`/research/alphas?alpha=<name>`), on a phone its own screen (`/research/alphas/<name>`), on a tablet
// the pane beside the list. The app only reads: Add to pool and Open in Studio are the PC's.

export interface AlphaDetailViewProps {
  name: string;
  state: ScreenState<AlphaContent>;
  /** The markets with their symbol lists, to count the symbols; left out while they load. */
  markets?: readonly MarketSymbols[] | undefined;
  /** The alpha is ticked for the pool already (PC). */
  inPool?: boolean;
  /** The point the equity curve shows before anyone points at it, as a share along it (the gallery). */
  point?: number;
  /** Close the dialog (PC), or go back to the library (phone). */
  onClose: () => void;
  onTogglePool: () => void;
  onRetry: () => void;
  /** Go to an address of this app: a run, the runs of this alpha, Alpha Studio. */
  onAddress: (address: string) => void;
}

export function AlphaDetailView(props: AlphaDetailViewProps) {
  const { platform, widthClass } = useDevice();
  const { name, state } = props;
  const body = <Body {...props} />;
  if (platform === "pc") {
    return (
      <Dialog
        title={name}
        icon="flask"
        size="wide"
        onClose={props.onClose}
        actions={
          <>
            <Button
              label={props.inPool ? "Remove from pool" : "Add to pool"}
              icon={props.inPool ? "close" : "layers"}
              variant="secondary"
              onPress={props.onTogglePool}
              disabled={state.status === "error" && !state.data}
            />
            <Button label="Open in Studio" icon="terminal" onPress={() => props.onAddress(pageAddress(name, "code"))} />
          </>
        }
      >
        {body}
      </Dialog>
    );
  }
  const subtitle = state.data ? subtitleOf(state.data) : undefined;
  return (
    <Screen
      title={name}
      large
      {...(subtitle ? { subtitle } : {})}
      {...(widthClass === "phone" ? { back: { label: "Alphas", onPress: props.onClose } } : {})}
      {...(state.stale && !state.error ? { aside: <Spinner label="Updating the alpha" /> } : {})}
    >
      {body}
    </Screen>
  );
}

function subtitleOf(data: AlphaContent): string {
  return [fileName(data.source.path), data.lookback === null ? null : `lookback ${formatCount(data.lookback)}`].filter(Boolean).join(", ");
}

function Body(props: AlphaDetailViewProps) {
  const { state, name, onRetry } = props;
  const { platform } = useDevice();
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
      <Stack gap={3}>
        <Notice
          tone={missing ? "warning" : "danger"}
          title={missing ? `There is no alpha named ${name}` : `${name} did not load`}
          {...(missing ? { action: { label: "Back to the library", onPress: props.onClose } } : { action: { label: "Try again", onPress: onRetry } })}
        >
          <ErrorText error={state.error} />
        </Notice>
        {!missing && platform === "pc" ? (
          <Text tone="muted">Open the file in Studio to fix it. The library lists it again when it loads.</Text>
        ) : null}
      </Stack>
    );
  }
  const level = platform === "pc" ? 3 : 2;
  return (
    <Stack gap={3}>
      {state.stale && state.error ? (
        <Notice tone="warning" title="The alpha could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
          {state.error.message}
        </Notice>
      ) : null}
      <Facts data={data} />
      {data.universe === null ? null : <Data universe={data.universe} markets={props.markets} level={level} onAddress={props.onAddress} />}
      <Latest {...props} data={data} level={level} />
      <Parameters params={data.params} level={level} />
      <Source data={data} level={level} />
      <Runs {...props} data={data} level={level} />
    </Stack>
  );
}

function Facts({ data }: { data: AlphaContent }) {
  const { platform } = useDevice();
  const facts = (
    <Stack gap={2}>
      <Text>{data.description === "" ? "No description." : data.description}</Text>
      <KeyValue
        columns="line"
        items={[
          { label: "File", value: fileName(data.source.path), mono: true },
          { label: "Lookback", value: data.lookback === null ? "Not declared" : `${formatCount(data.lookback)}\u00A0bars` },
          { label: "Version", value: data.source.etag, mono: true },
          {
            label: "Tags",
            value:
              data.tags.length === 0 ? (
                "None"
              ) : (
                <Stack direction="row" gap={1} wrap>
                  {data.tags.map((tag) => (
                    <Badge key={tag} label={tag} quiet />
                  ))}
                </Stack>
              ),
          },
        ]}
      />
    </Stack>
  );
  return platform === "app" ? <Card>{facts}</Card> : facts;
}

/** The data the alpha reads. It is changed in Studio; here it is read only, with the way to get what is missing. */
function Data({
  universe,
  markets,
  level,
  onAddress,
}: {
  universe: Universe;
  markets: readonly MarketSymbols[] | undefined;
  level: 2 | 3;
  onAddress: (address: string) => void;
}) {
  const { platform } = useDevice();
  const resolved = markets ? resolveUniverse(universe, markets) : null;
  return (
    <Card title="Data" headingLevel={level}>
      <Stack gap={2}>
        <KeyValue
          columns="line"
          items={[
            { label: "Bar size", value: universe.bar },
            { label: "Datasets", value: datasetsLine(universe), mono: true },
            { label: "Symbols", value: resolved ? formatCount(resolved.chosen.length) : "-" },
            { label: "Filter", value: filterWords(universe) },
          ]}
        />
        {resolved ? <Missing resolved={resolved} onAddress={platform === "pc" ? onAddress : undefined} /> : null}
      </Stack>
    </Card>
  );
}

function Latest(props: AlphaDetailViewProps & { data: AlphaContent; level: 2 | 3 }) {
  const { data, level } = props;
  const { platform } = useDevice();
  if (data.latest === null) {
    return (
      <Card title="Latest backtest" headingLevel={level}>
        <EmptyState
          icon="chart"
          title={data.runs.length === 0 ? "No backtest of this alpha yet" : "No backtest of this alpha has succeeded yet"}
          headingLevel={3}
          {...(platform === "pc" ? { action: { label: "Open in Studio", onPress: () => props.onAddress(pageAddress(data.name, "code")) } } : {})}
        >
          <Text tone="muted">
            {platform === "pc" ? "Run one in Studio. Its metrics and equity curve show here." : "Run one on the PC. Its metrics and equity curve show here."}
          </Text>
        </EmptyState>
      </Card>
    );
  }
  const { latest, equity } = data;
  const start = equity[0]?.v;
  return (
    <Card
      title="Latest backtest"
      headingLevel={level}
      actions={<Button label={`Open run ${latest.run_id}`} variant="link" size="sm" onPress={() => props.onAddress(`/research/runs/${latest.run_id}`)} />}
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
            valueFormat={(value) => formatMoney(value, data.currency ?? undefined)}
            defaultPoint={props.point}
            height={platform === "pc" ? 200 : 160}
          />
        ) : (
          <Text tone="muted">The run kept no equity curve.</Text>
        )}
      </Stack>
    </Card>
  );
}

function Parameters({ params, level }: { params: readonly AlphaParam[]; level: 2 | 3 }) {
  const columns: Column<AlphaParam>[] = [
    { key: "name", header: "Name", primary: true, cell: (param) => <Text variant="mono" weight="medium">{param.name}</Text> },
    { key: "type", header: "Type", cell: (param) => <Text variant="mono" size="sm" tone="muted">{param.type}</Text> },
    { key: "default", header: "Default", cell: (param) => <Text variant="mono">{formatDefault(param)}</Text> },
    {
      key: "choices",
      header: "Choices",
      cell: (param) => (
        <Text variant="mono" size="sm" tone="muted">{param.choices === null ? "Any value" : param.choices.map((choice) => formatDefault({ type: param.type, default: choice })).join(", ")}</Text>
      ),
    },
  ];
  return (
    <Card title="Parameters" headingLevel={level}>
      {params.length === 0 ? (
        <Text tone="muted">This alpha has no parameters.</Text>
      ) : (
        <Table label="Parameters" columns={columns} rows={params} rowKey={(param) => param.name} dense />
      )}
    </Card>
  );
}

function Source({ data, level }: { data: AlphaContent; level: 2 | 3 }) {
  const { platform } = useDevice();
  return (
    <Card title="Source" headingLevel={level}>
      <Stack gap={2}>
        <Text size="sm" tone="muted">{`${fileName(data.source.path)}, read only${platform === "pc" ? ". Open it in Studio to change it." : "."}`}</Text>
        <CodeView label={`Source of ${data.name}`} code={data.source.source} visibleLines={platform === "pc" ? 18 : 12} />
      </Stack>
    </Card>
  );
}

function Runs(props: AlphaDetailViewProps & { data: AlphaContent; level: 2 | 3 }) {
  const { data, level } = props;
  const now = useNow();
  const { platform } = useDevice();
  if (data.runs.length === 0) {
    return null;
  }
  const pc = platform === "pc";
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
    ...(pc
      ? [
          {
            key: "data",
            header: "Data",
            optional: true,
            cell: (run: AlphaRunRow) => <Text size="sm" nowrap>{`${run.dataset}, ${run.profile}`}</Text>,
          },
        ]
      : []),
    { key: "created", header: "Created", optional: true, cell: (run) => <Text size="sm" tone="muted" nowrap>{formatAgo(run.created, now)}</Text> },
  ];
  const more: ReactNode = (
    <Button
      label="Runs of this alpha"
      variant="link"
      size="sm"
      icon="runs"
      onPress={() => props.onAddress(`/research/runs?alpha=${encodeURIComponent(data.name)}`)}
    />
  );
  return (
    <Card title="Runs" headingLevel={level} actions={more}>
      <Stack gap={2}>
        <Text size="sm" tone="muted">
          {data.runs_total > data.runs.length
            ? `The latest ${formatCount(data.runs.length)} of ${plural(data.runs_total, "run")}, newest first.`
            : `${plural(data.runs_total, "run")}, newest first.`}
        </Text>
        <Table
          label={`Runs of ${data.name}`}
          columns={columns}
          rows={data.runs}
          rowKey={(run) => run.id}
          dense={pc}
          onOpen={(run) => props.onAddress(`/research/runs/${run.id}`)}
          openLabel={(run) => `Open run ${run.id}`}
        />
      </Stack>
    </Card>
  );
}
