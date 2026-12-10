import type { BookEvent, BookLeg, BookRunView, RunDetailView as RunDetailContent } from "../../design/contract/runs";
import { Badge, Card, KeyValue, LineChart, MetricStrip, Stack, Text } from "../../design/primitives";
import { formatCount, formatDate, formatMoney, formatMonth, formatPercent, plural } from "../shared/format";
import { formatReturn } from "../runs/format";
import { fiveMetrics } from "../runs/metrics";
import { describeEvent, equityLabel, formatCompact, paramsText, pointsFor } from "./format";
import { SectionTitle } from "./parts";

// The book view of S-09 (Spec 16 section 18.9, Spec 10 section 13.6): the book's metrics and curve first, then one card
// per leg. `runs series --leg` is not in the phone's allow-list (Spec 30 section 4.1), so a leg has no curve of its own
// here: the book's curve is the sum of its legs.

const LEG_KIND = { spot: "Spot", stock: "Stock", future: "Future" } as const;

export interface BookSectionProps {
  data: RunDetailContent;
  book: BookRunView;
  updated: boolean;
  /** The point the charts show before anyone points at them. */
  point?: number | undefined;
}

export function BookSection({ data, book, updated, point }: BookSectionProps) {
  const result = book.book;
  const m = (key: string): number | null => result.metrics[key] ?? null;
  const equity = data.equity ?? [];
  const drawdown = data.drawdown ?? [];
  const lowest = drawdown.length > 0 ? Math.min(...drawdown.map((entry) => entry.v)) : null;
  const money = (value: number) => formatMoney(value, result.currency);
  return (
    <>
      <Card title="Book" actions={updated ? <Badge label="Updated" tone="info" /> : null}>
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
      </Card>
      {equity.length > 1 ? (
        <Card title="Book equity" actions={<Text size="sm" tone="muted">The book is the sum of its legs.</Text>}>
          <Stack gap={2}>
            <LineChart
              label={equityLabel("Book equity", equity, lowest, formatCompact)}
              name="Book equity"
              series={[{ id: "book", label: "Book", color: "s1", points: pointsFor(equity) }]}
              yFormat={formatCompact}
              xFormat={formatMonth}
              valueFormat={money}
              defaultPoint={point}
              height={170}
            />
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
              height={90}
            />
          </Stack>
        </Card>
      ) : null}
      <Stack gap={2}>
        <SectionTitle title="Legs">
          <Text tone="muted" size="sm">{plural(result.legs.length, "leg")}, each with its own profile and currency</Text>
        </SectionTitle>
        {result.legs.map((leg) => (
          <LegCard key={leg.id} leg={leg} />
        ))}
      </Stack>
      {result.events.length > 0 ? <EventList title="Book events" events={result.events} /> : null}
    </>
  );
}

function LegCard({ leg }: { leg: BookLeg }) {
  const role = leg.hedge ? `Hedges leg ${leg.hedge.leg} with ${leg.hedge.symbol}, ratio ${leg.hedge.ratio.toFixed(2)}` : `Alpha ${leg.alpha ?? "-"}, ${paramsText(leg.params)}`;
  const rejections = Object.entries(leg.rejections);
  return (
    <Card title={`Leg ${leg.id}`} headingLevel={3} actions={<Badge label={LEG_KIND[leg.kind]} quiet />}>
      <Stack gap={3}>
        <KeyValue
          columns={1}
          items={[
            { label: "Profile", value: leg.profile },
            { label: "Dataset", value: leg.dataset },
            { label: "Role", value: role },
            { label: "Share of the start cash", value: formatPercent(leg.weight, { decimals: 0 }) },
            { label: "Days and fills", value: `${formatCount(leg.days)} days, ${formatCount(leg.fills)} fills` },
          ]}
        />
        <MetricStrip label={`Result of leg ${leg.id}`} items={fiveMetrics(leg.metrics)} plain />
        <Stack gap={1}>
          <Text weight="medium">Rejected orders</Text>
          {rejections.length === 0 ? (
            <Text tone="muted" size="sm">None.</Text>
          ) : (
            rejections.map(([code, count]) => (
              <Stack key={code} direction="row" gap={2} align="center" wrap>
                <Text variant="mono" size="sm">{code}</Text>
                <Text size="sm" tone="muted">{plural(count, "order")}</Text>
              </Stack>
            ))
          )}
        </Stack>
        {leg.hedge_ratio ? (
          <Text size="sm">{`Realized hedge ratio: target ${leg.hedge_ratio.target.toFixed(2)}, mean ${leg.hedge_ratio.mean.toFixed(2)}, lowest ${leg.hedge_ratio.min.toFixed(2)}, highest ${leg.hedge_ratio.max.toFixed(2)}`}</Text>
        ) : null}
        {leg.events.length > 0 ? <EventList title={`Events of leg ${leg.id}`} events={leg.events} /> : null}
      </Stack>
    </Card>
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
