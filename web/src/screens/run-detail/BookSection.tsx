import type { BookEvent, BookLeg, BookRunView, RunDetailView as RunDetailContent, SeriesPoint } from "../../design/contract/runs";
import { Badge, Card, Grid, KeyValue, LineChart, MetricStrip, Notice, Skeleton, Stack, Text, useDevice, type ChartSeries } from "../../design/primitives";
import { EMPTY, formatCount, formatDate, formatMoney, formatMonth, formatPercent, plural } from "../shared/format";
import { formatReturn } from "../runs/format";
import { fiveMetrics } from "../runs/metrics";
import { describeEvent, equityLabel, formatCompact, paramsText, pointsFor } from "./format";
import { SectionTitle } from "./parts";

// The book view of S-09 (Spec 16 section 18.9, Spec 10 section 13.6): the book's metrics and curve
// first, then one column per leg on the PC or one card per leg on the app.

const LEG_KIND = { spot: "Spot", stock: "Stock", future: "Future" } as const;

export interface BookSectionProps {
  data: RunDetailContent;
  book: BookRunView;
  updated: boolean;
  legBusy: string | null;
  /** Asks for a leg's series again; without it a failed leg shows its error and no button. */
  onRetryLeg?: ((leg: string) => void) | undefined;
  /** The point the charts show before anyone points at them. */
  point?: number | undefined;
}

const LEG_COLORS: ChartSeries["color"][] = ["s2", "s3", "s4"];

export function BookSection({ data, book, updated, legBusy, onRetryLeg, point }: BookSectionProps) {
  const { platform } = useDevice();
  const result = book.book;
  const m = (key: string): number | null => result.metrics[key] ?? null;
  const equity = data.equity ?? [];
  const drawdown = data.drawdown ?? [];
  const lowest = drawdown.length > 0 ? Math.min(...drawdown.map((point) => point.v)) : null;
  const app = platform === "app";
  const missing = result.legs.filter((leg) => book.leg_equity[leg.id] === undefined).map((leg) => leg.id);
  const money = (value: number) => formatMoney(value, result.currency);
  const series: ChartSeries[] = [
    { id: "book", label: "Book", color: "s1", points: pointsFor(equity) },
    ...result.legs.flatMap((leg, index): ChartSeries[] => {
      const points = book.leg_equity[leg.id];
      return points ? [{ id: leg.id, label: `Leg ${leg.id}`, color: LEG_COLORS[index] ?? "s4", dashed: true, points: pointsFor(points) }] : [];
    }),
  ];
  return (
    <>
      <Stack gap={2}>
        <SectionTitle title="Book">{updated ? <Badge label="Updated" tone="info" /> : null}</SectionTitle>
        <MetricStrip
          label={`Result of the book of ${data.run.id}`}
          items={fiveMetrics(result.metrics)}
          extra={[
            { label: "CAGR", value: formatReturn(m("cagr")) },
            { label: "Fills", value: formatCount(m("trades")) },
            { label: "Fees paid", value: money(m("fees_paid") ?? 0) },
            { label: "Common open days", value: `${formatCount(result.common_days)}, ${formatCount(result.days_per_year)} a year, in ${result.currency}` },
          ]}
        />
      </Stack>
      {equity.length > 1 ? (
        <Card title="Book equity" actions={<Text size="sm" tone="muted">The book is the sum of its legs.</Text>}>
          <Stack gap={2}>
            <LineChart
              label={equityLabel("Book equity", equity, lowest, formatCompact)}
              name="Book equity"
              series={series}
              legend
              yFormat={formatCompact}
              xFormat={formatMonth}
              valueFormat={money}
              defaultPoint={point}
              height={app ? 170 : 220}
            />
            {missing.length > 0 ? (
              <Text size="sm" tone="muted">{`The curve of ${missing.join(", ")} is missing here: see its card below. The book's own curve is complete.`}</Text>
            ) : null}
            <Text size="sm" tone="muted" weight="medium">Book drawdown</Text>
            <LineChart
              label={`Book drawdown from 0 down to ${formatPercent(lowest, { decimals: 1 })}`}
              name="Book drawdown"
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
      ) : null}
      <Stack gap={2}>
        <SectionTitle title="Legs">
          <Text tone="muted" size="sm">{plural(result.legs.length, "leg")}, each with its own profile, account and currency</Text>
        </SectionTitle>
        <Grid min={400} gap={3}>
          {result.legs.map((leg) => (
            <LegCard
              key={leg.id}
              leg={leg}
              points={book.leg_equity[leg.id]}
              error={book.leg_errors[leg.id]?.message ?? null}
              busy={legBusy === leg.id}
              onRetry={onRetryLeg ? () => onRetryLeg(leg.id) : undefined}
              point={point}
            />
          ))}
        </Grid>
      </Stack>
      {result.events.length > 0 ? <EventList title="Book events" events={result.events} /> : null}
    </>
  );
}

function LegCard(props: {
  leg: BookLeg;
  points: SeriesPoint[] | undefined;
  error: string | null;
  busy: boolean;
  onRetry: (() => void) | undefined;
  point: number | undefined;
}) {
  const { leg, points, error, busy, onRetry, point } = props;
  const { platform } = useDevice();
  const app = platform === "app";
  const role = leg.hedge
    ? `Hedges leg ${leg.hedge.leg} with ${leg.hedge.symbol}, ratio ${leg.hedge.ratio.toFixed(2)}`
    : `Alpha ${leg.alpha ?? EMPTY}, ${paramsText(leg.params)}`;
  const rejections = Object.entries(leg.rejections);
  return (
    <Card
      title={`Leg ${leg.id}`}
      headingLevel={3}
      fill
      actions={<Badge label={LEG_KIND[leg.kind]} quiet />}
    >
      <KeyValue
        columns={1}
        items={[
          { label: "Profile", value: leg.profile },
          { label: "Dataset", value: leg.dataset ?? EMPTY },
          { label: "Role", value: role },
          { label: "Share of the start cash", value: formatPercent(leg.weight, { decimals: 0 }) },
          { label: "Days and fills", value: `${formatCount(leg.days)} days, ${formatCount(leg.fills)} fills` },
        ]}
      />
      {busy ? (
        <Skeleton label={`Loading the curve of leg ${leg.id}`} shape="chart" />
      ) : error ? (
        <Notice tone="danger" title={`The curve of leg ${leg.id} did not load`} action={onRetry ? { label: "Try again", onPress: onRetry } : undefined}>
          {`${error} The book and the other leg are not affected.`}
        </Notice>
      ) : points && points.length > 1 ? (
        <LineChart
          label={equityLabel(`Leg ${leg.id} equity`, points, null, formatCompact)}
          name={`Leg ${leg.id} equity`}
          series={[{ id: leg.id, label: `Leg ${leg.id}`, color: leg.kind === "future" ? "s3" : "s2", points: pointsFor(points) }]}
          yFormat={formatCompact}
          xFormat={formatMonth}
          valueFormat={(value) => formatMoney(value, leg.currency)}
          defaultPoint={point}
          height={app ? 110 : 120}
        />
      ) : null}
      <MetricStrip label={`Result of leg ${leg.id}`} items={fiveMetrics(leg.metrics)} plain />
      <Stack gap={1}>
        <Text weight="medium">Rejected orders</Text>
        {rejections.length === 0 ? (
          <Text tone="muted" size="sm">None.</Text>
        ) : (
          rejections.map(([code, count]) => (
            <Stack key={code} direction="row" gap={2} align="center" wrap>
              <Text variant="mono" size="sm">{code}</Text>
              <Text size="sm" tone="muted">{`${plural(count, "order")}, ${rejectionWhy(code)}`}</Text>
            </Stack>
          ))
        )}
      </Stack>
      {leg.hedge_ratio ? (
        <Stack gap={1}>
          <Text weight="medium">Realized hedge ratio</Text>
          <Grid min={60} gap={2}>
            <Pair label="Target" value={leg.hedge_ratio.target} />
            <Pair label="Mean" value={leg.hedge_ratio.mean} />
            <Pair label="Lowest" value={leg.hedge_ratio.min} />
            <Pair label="Highest" value={leg.hedge_ratio.max} />
          </Grid>
        </Stack>
      ) : null}
      {leg.events.length > 0 ? <EventList title={`Events of leg ${leg.id}`} events={leg.events} /> : null}
    </Card>
  );
}

function rejectionWhy(code: string): string {
  switch (code) {
    case "UNSETTLED":
      return "sells of shares not yet settled were cut";
    case "NO_MARGIN":
      return "an opening order had no free margin";
    default:
      return "refused by the profile";
  }
}

function Pair({ label, value }: { label: string; value: number | null }) {
  return (
    <Stack gap={1}>
      <Text size="sm" tone="muted">{label}</Text>
      <Text variant="number" weight="bold">{value === null ? EMPTY : value.toFixed(2)}</Text>
    </Stack>
  );
}

function EventList({ title, events }: { title: string; events: BookEvent[] }) {
  return (
    <Stack gap={1}>
      <Text weight="medium">{title}</Text>
      {events.map((event) => (
        <Stack key={`${event.t}:${event.kind}`} direction="row" gap={2} align="baseline" wrap>
          <Text size="sm" tone="muted" variant="number">{formatDate(event.t)}</Text>
          <Badge label={event.kind} quiet />
          <Text size="sm">{describeEvent(event)}</Text>
        </Stack>
      ))}
    </Stack>
  );
}
