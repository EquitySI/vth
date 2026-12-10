import type { ReactNode } from "react";
import type { PoolMember, PoolSuggestion, PoolView } from "../../design/contract/alphas";
import type { ScreenState } from "../../design/contract/common";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  Grid,
  HeatGrid,
  LineChart,
  MetricStrip,
  Notice,
  Skeleton,
  Spinner,
  Stack,
  Table,
  Text,
  type ChartSeries,
  type Column,
  type SeriesColor,
} from "../../design/primitives";
import { formatReturn, formatSharpe, signTone } from "../alphas/format";
import { ErrorText } from "../alphas/parts";
import { EMPTY, formatCount, formatMonth, formatPercent, formatRatio, plural } from "../shared/format";
import { CHART_MEMBERS, GRID_ROWS, SUGGESTION_PAGE, chartMembers, extremePairs, hasGrid, leftOut, visibleSuggestions } from "./poolModel";

// S-06: the Alpha pool (Spec 16 section 18.6), the Pool tab of the library, PC only. The alphas ticked in the
// Library are one portfolio here: how it did, how its members move against each other (a grid with the
// number in every cell), and which alphas outside it would add the least overlap. It is the content of a
// tab, so the library's screen supplies the title and the one main.

export interface AlphaPoolViewProps {
  /** The alphas ticked in the Library, which the pool was asked for. */
  names: readonly string[];
  state: ScreenState<PoolView>;
  /** Members whose backtest changed while the pool was open. */
  fresh?: Readonly<Record<string, "updated">>;
  /** How many suggestions are drawn. */
  suggestionLimit: number;
  /** The point of the curves and the cell of the grid shown before anyone points at them (the gallery). */
  point?: number;
  cell?: { row: number; column: number };
  onMoreSuggestions: () => void;
  onAdd: (name: string) => void;
  onRemove: (name: string) => void;
  /** Open an alpha's own dialog. */
  onOpenAlpha: (name: string) => void;
  /** Back to the Library tab, where alphas are ticked. */
  onLibrary: () => void;
  onRetry: () => void;
  /** What goes under the pool's own blocks, from the pool that was read: the weighted pool, as built. */
  extra?: ((view: PoolView) => ReactNode) | undefined;
}

const SIDE_BY_SIDE = 8;

const MEMBER_COLORS: SeriesColor[] = ["s2", "s3", "s4", "s5", "s6"];

export function AlphaPoolView(props: AlphaPoolViewProps) {
  const { state, onRetry } = props;
  const data = state.data;
  if (state.status === "loading") {
    return (
      <Stack gap={3}>
        <Skeleton label="Loading the pool" shape="figures" />
        <Skeleton label="Loading the curves" shape="chart" slow={state.slow} />
        <Skeleton label="Loading the members" shape="table" rows={5} />
      </Stack>
    );
  }
  if ((state.status === "error" && !data) || !data) {
    return (
      <Notice tone="danger" title="The pool did not load" action={{ label: "Try again", onPress: onRetry }}>
        <ErrorText error={state.error} />
      </Notice>
    );
  }
  if (state.status === "empty") {
    return (
      <EmptyState icon="layers" title="The pool is empty" action={{ label: "Go to the Library", onPress: props.onLibrary, variant: "secondary" }}>
        <Text tone="muted">Tick alphas in the Library to add them.</Text>
      </EmptyState>
    );
  }
  return <PoolBody {...props} view={data} stale={state.stale ? state.error : null} refreshing={state.stale && !state.error} />;
}

function PoolBody(props: AlphaPoolViewProps & { view: PoolView; stale: ScreenState<PoolView>["error"]; refreshing: boolean }) {
  const { view, stale, refreshing, fresh = {}, names } = props;
  const missing = leftOut(names, view);
  const changed = Object.keys(fresh);
  return (
    <Stack gap={3}>
      {stale ? (
        <Notice tone="warning" title="The pool could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
          {`${stale.message} Showing the pool as it was.`}
        </Notice>
      ) : null}
      {changed.length > 0 ? (
        <Notice tone="info" title={`The pool was recomputed: ${changed.join(", ")} ${changed.length === 1 ? "has" : "have"} a new backtest`} icon="refresh">
          The figures, the curves and the grid below are the new ones.
        </Notice>
      ) : null}
      {missing.length > 0 ? (
        <Notice tone="warning" title={`${plural(missing.length, "ticked alpha")} ${missing.length === 1 ? "has" : "have"} no backtest and ${missing.length === 1 ? "is" : "are"} left out`}>
          <Text size="sm">{missing.join(", ")}</Text>
        </Notice>
      ) : null}
      <PoolStats view={view} refreshing={refreshing} />
      <Curves view={view} point={props.point} />
      <Correlation view={view} cell={props.cell} />
      <Members {...props} />
      <Suggestions {...props} />
      {props.extra?.(view)}
    </Stack>
  );
}

function PoolStats({ view, refreshing }: { view: PoolView; refreshing: boolean }) {
  const { pool } = view;
  const period = pool.start && pool.end ? `${pool.start} to ${pool.end}` : plural(pool.days, "day");
  return (
    <Card title="Pool" actions={refreshing ? <Spinner label="Updating the pool" /> : undefined}>
      <MetricStrip
        label="Result of the pool"
        plain
        // A pool is not a run: its own block with its own names, never the metrics line (Spec 16 section 17.5).
        items={[
          { label: "Pool return", value: formatReturn(pool.total_return), tone: signTone(pool.total_return) },
          { label: "Pool Sharpe (252-day year)", value: formatSharpe(pool.sharpe), tone: signTone(pool.sharpe) },
          { label: "Pool max drawdown", value: formatPercent(pool.mdd) },
          { label: "Annual return", value: formatReturn(pool.annual_return), tone: signTone(pool.annual_return) },
          { label: "Days", value: formatCount(pool.days) },
        ]}
        extra={[{ label: "Made of", value: `${plural(view.members.length, "alpha")}, equal weights, ${period}` }]}
      />
    </Card>
  );
}

function pointsOf(dates: readonly string[], curve: readonly (number | null)[] | undefined): { t: number; v: number | null }[] {
  return dates.map((date, index) => ({ t: Date.parse(date), v: curve?.[index] ?? null }));
}

function Curves({ view, point }: { view: PoolView; point: number | undefined }) {
  if (view.dates.length < 2) {
    return null;
  }
  const named = chartMembers(view);
  const series: ChartSeries[] = [
    { id: "pool", label: "Pool", color: "accent", points: pointsOf(view.dates, view.pool.curve) },
    ...named.map((name, index) => ({
      id: name,
      label: name,
      color: MEMBER_COLORS[index] ?? "s6",
      dashed: true,
      points: pointsOf(view.dates, view.curves[name]),
    })),
  ];
  const end = view.pool.curve[view.pool.curve.length - 1] ?? null;
  const more = view.alphas.length - named.length;
  return (
    <Card title="Compounded return">
      <Stack gap={2}>
        <LineChart
          label={`Compounded return of the pool and ${plural(named.length, "alpha")}, ${view.dates[0] ?? ""} to ${view.dates[view.dates.length - 1] ?? ""}. The pool ends at ${formatReturn(end)}.`}
          name="Compounded return"
          series={series}
          baseline={0}
          legend
          yFormat={(value) => formatPercent(value, { decimals: 0 })}
          xFormat={formatMonth}
          valueFormat={(value) => formatPercent(value, { sign: true, decimals: 1 })}
          defaultPoint={point}
          height={220}
        />
        {more > 0 ? (
          <Text size="sm" tone="muted">{`The chart names the first ${CHART_MEMBERS} of ${formatCount(view.alphas.length)} alphas. The table below lists every member.`}</Text>
        ) : null}
      </Stack>
    </Card>
  );
}

function Correlation({ view, cell }: { view: PoolView; cell: { row: number; column: number } | undefined }) {
  if (!hasGrid(view)) {
    return (
      <Notice tone="info" title="One alpha is in the pool">
        Its figures are above. Tick a second alpha in the Library, or add a suggestion below, to see how they move together.
      </Notice>
    );
  }
  const { together, against } = extremePairs(view);
  const grid = (
    <HeatGrid
      label="Correlation of the pool"
      names={view.alphas}
      values={view.matrix}
      format={(value) => formatRatio(value)}
      {...(view.alphas.length > GRID_ROWS ? { visibleRows: GRID_ROWS } : {})}
      {...(cell ? { defaultCell: cell } : {})}
    />
  );
  const words = (
    <Stack gap={2}>
      <Text size="sm" tone="muted">
        Each cell is the correlation of two alphas' daily returns, from -1 to 1. Blue tints lean together, amber tints lean against. The number is in every cell.
      </Text>
      {together ? <Text size="sm">{`Most alike: ${together.a} and ${together.b}, ${formatRatio(together.value)}.`}</Text> : null}
      {against ? <Text size="sm">{`Most against each other: ${against.a} and ${against.b}, ${formatRatio(against.value)}.`}</Text> : null}
    </Stack>
  );
  return (
    <Card title="Correlation">
      {/* A few alphas make a narrow grid: the words go beside it. Many need the card's whole width. */}
      {view.alphas.length <= SIDE_BY_SIDE ? (
        <Grid min={420} gap={3}>
          {grid}
          {words}
        </Grid>
      ) : (
        <Stack gap={2}>
          {words}
          {grid}
        </Stack>
      )}
    </Card>
  );
}

function Members(props: AlphaPoolViewProps & { view: PoolView }) {
  const { view, fresh = {} } = props;
  const columns: Column<PoolMember>[] = [
    {
      key: "alpha",
      header: "Alpha",
      primary: true,
      cell: (member) => (
        <Stack direction="row" gap={2} align="center" wrap>
          <Text weight="medium">{member.alpha}</Text>
          {fresh[member.alpha] ? <Badge label="Updated" tone="info" /> : null}
        </Stack>
      ),
    },
    { key: "run", header: "Run", optional: true, cell: (member) => <Text variant="mono" size="sm" nowrap>{member.run}</Text> },
    {
      key: "total_return",
      header: "Return",
      align: "end",
      cell: (member) => (
        <Text variant="number" weight="medium" tone={signTone(member.total_return)}>
          {formatReturn(member.total_return)}
        </Text>
      ),
    },
    { key: "sharpe", header: "Sharpe", align: "end", cell: (member) => <Text variant="number">{formatSharpe(member.sharpe)}</Text> },
    { key: "days", header: "Days", align: "end", optional: true, cell: (member) => <Text variant="number">{formatCount(member.days)}</Text> },
    { key: "overlap", header: "Overlap", align: "end", cell: (member) => <Text variant="number">{member.mean_abs_corr === null ? EMPTY : formatRatio(member.mean_abs_corr)}</Text> },
    {
      key: "remove",
      header: "Remove",
      align: "end",
      cell: (member) => <Button label="Remove" variant="ghost" size="sm" context={`${member.alpha} from the pool`} onPress={() => props.onRemove(member.alpha)} />,
    },
  ];
  return (
    <Card title="Members">
      <Stack gap={2}>
        <Text size="sm" tone="muted">Overlap is the average size of an alpha's correlation with the others, from 0 to 1. Lower is better.</Text>
        <Table
          label="Members of the pool"
          columns={columns}
          rows={view.members}
          rowKey={(member) => member.alpha}
          onOpen={(member) => props.onOpenAlpha(member.alpha)}
          openLabel={(member) => `Open alpha ${member.alpha}`}
          highlight={(member) => fresh[member.alpha] !== undefined}
          dense
        />
      </Stack>
    </Card>
  );
}

function Suggestions(props: AlphaPoolViewProps & { view: PoolView }) {
  const { view, suggestionLimit } = props;
  const { rows, total } = visibleSuggestions(view, suggestionLimit);
  if (total === 0) {
    return (
      <Card title="Suggestions">
        <Text tone="muted">Every alpha with a backtest is in the pool already.</Text>
      </Card>
    );
  }
  const columns: Column<PoolSuggestion>[] = [
    { key: "alpha", header: "Alpha", primary: true, cell: (item) => <Text weight="medium">{item.alpha}</Text> },
    {
      key: "total_return",
      header: "Return",
      align: "end",
      cell: (item) => (
        <Text variant="number" weight="medium" tone={signTone(item.total_return)}>
          {formatReturn(item.total_return)}
        </Text>
      ),
    },
    { key: "sharpe", header: "Sharpe", align: "end", cell: (item) => <Text variant="number">{formatSharpe(item.sharpe)}</Text> },
    { key: "pool_corr", header: "With the pool", align: "end", cell: (item) => <Text variant="number">{item.pool_corr === null ? EMPTY : formatRatio(item.pool_corr)}</Text> },
    { key: "overlap", header: "Overlap", align: "end", optional: true, cell: (item) => <Text variant="number">{item.mean_abs_corr === null ? EMPTY : formatRatio(item.mean_abs_corr)}</Text> },
    { key: "max", header: "Highest", align: "end", optional: true, cell: (item) => <Text variant="number">{item.max_corr === null ? EMPTY : formatRatio(item.max_corr)}</Text> },
    {
      key: "add",
      header: "Add",
      align: "end",
      cell: (item) => <Button label="Add" variant="secondary" size="sm" icon="plus" context={`${item.alpha} to the pool`} onPress={() => props.onAdd(item.alpha)} />,
    },
  ];
  const remaining = total - rows.length;
  return (
    <Card title="Suggestions">
      <Stack gap={2}>
        <Text size="sm" tone="muted">
          Alphas outside the pool that overlap with it the least come first. With the pool is the correlation with the pool's own return; Highest is the strongest correlation with one member.
        </Text>
        <Table label="Suggested alphas" columns={columns} rows={rows} rowKey={(item) => item.alpha} dense />
        {remaining > 0 ? (
          <Stack gap={2}>
            <Text size="sm" tone="muted" align="center" announce>{`Showing ${formatCount(rows.length)} of ${plural(total, "suggestion")}`}</Text>
            <Button label={`Show ${formatCount(Math.min(SUGGESTION_PAGE, remaining))} more`} variant="secondary" fill onPress={props.onMoreSuggestions} />
          </Stack>
        ) : null}
      </Stack>
    </Card>
  );
}
