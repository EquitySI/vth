import type { ErrorView } from "../../design/contract/common";
import type { ColumnInfo, DataBar, DataBars } from "../../design/contract/datasets";
import { Button, EmptyState, Notice, PriceChart, Select, Skeleton, Stack, Text, type PriceBar } from "../../design/primitives";
import { formatCount, formatDate, plural } from "../shared/format";

// The Chart view of a dataset (Spec 16 section 18.13): one symbol's bars and volume over a period, with the
// value under the pointer (section 17.4). The symbol and the period are in the address.

export interface BarsState {
  data: DataBars | null;
  busy: boolean;
  slow: boolean;
  error: ErrorView | null;
}

export interface ChartPaneProps {
  columns: readonly ColumnInfo[];
  symbols: readonly string[];
  /** The symbol drawn. */
  symbol: string;
  from: string | null;
  to: string | null;
  /** The dataset's last bar: a period counts back from it. */
  end: string | null;
  bars: BarsState;
  onSymbol: (symbol: string) => void;
  onPeriod: (from: string | null, to: string | null) => void;
  onRetry: () => void;
  /** The candle read before anyone points, as a share along the chart (the gallery). */
  point?: number | undefined;
}

const PERIOD_DAYS = [90, 30, 7] as const;

/** The first day of the last `days` days up to the dataset's last bar. */
export function periodStart(end: string, days: number): string {
  return new Date(Date.parse(end) - (days - 1) * 86_400_000).toISOString().slice(0, 10);
}

const number = (value: number) => new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(value);
const compact = (value: number) => new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(value);
const withUnit = (unit: string | null) => (value: number) => (unit ? `${number(value)}\u00a0${unit}` : number(value));

function priceBar(point: DataBar): PriceBar {
  const { open, high, low, close, volume, bars } = point;
  return { t: Date.parse(point.t), last: Date.parse(point.t_last), bars, open, high, low, close, volume };
}

function summary(data: DataBars): string {
  const first = data.points[0];
  const last = data.points[data.points.length - 1];
  if (!first || !last) {
    return `No bars of ${data.symbol}`;
  }
  const highs = data.points.flatMap((point) => (point.high === null ? [] : [point.high]));
  const lows = data.points.flatMap((point) => (point.low === null ? [] : [point.low]));
  const price = withUnit(data.unit);
  return `${data.symbol} price and volume from ${formatDate(first.t)} to ${formatDate(last.t_last)}: opens at ${first.open === null ? "-" : price(first.open)}, closes at ${last.close === null ? "-" : price(last.close)}, between ${price(Math.min(...lows))} and ${price(Math.max(...highs))}.`;
}

export function ChartPane(props: ChartPaneProps) {
  const { columns, symbols, symbol, from, to, end, bars } = props;
  const missing = ["open", "high", "low", "close"].filter((name) => !columns.some((column) => column.name === name));
  if (missing.length > 0) {
    return (
      <Notice tone="info" title="No candles for this dataset">
        {`It has no ${missing.join(", ")} ${missing.length === 1 ? "column" : "columns"}. The Table view shows its rows.`}
      </Notice>
    );
  }

  const presets = end ? PERIOD_DAYS.map((days) => ({ value: `${periodStart(end, days)}|`, label: `Last ${days} days` })) : [];
  const period = `${from ?? ""}|${to ?? ""}`;
  const periods = [{ value: "|", label: "All bars" }, ...presets];
  if (!periods.some((option) => option.value === period)) {
    periods.push({ value: period, label: `From ${from ?? "the first bar"} to ${to ?? "the last bar"}` });
  }
  const data = bars.data;

  return (
    <Stack gap={3}>
      <Stack direction="row" gap={3} align="end" wrap>
        <Select
          label="Symbol"
          searchable={symbols.length > 8}
          value={symbol}
          options={(symbols.includes(symbol) ? symbols : [symbol, ...symbols]).map((item) => ({ value: item, label: item }))}
          onChange={props.onSymbol}
        />
        <Select
          label="Period"
          value={period}
          options={periods}
          onChange={(value) => {
            const [start, stop] = value.split("|");
            props.onPeriod(start || null, stop || null);
          }}
        />
      </Stack>
      {bars.error ? (
        <Notice tone="danger" title="The bars did not load" action={{ label: "Try again", onPress: props.onRetry }}>
          {bars.error.message}
        </Notice>
      ) : !data ? (
        <Skeleton label="Loading the bars" shape="chart" slow={bars.slow} />
      ) : data.points.length === 0 ? (
        <EmptyState icon="chart" title={symbols.includes(data.symbol) ? "No bars in this period" : `No rows for ${data.symbol}`}>
          {from || to ? <Button variant="secondary" label="Show all bars" onPress={() => props.onPeriod(null, null)} /> : null}
        </EmptyState>
      ) : (
        <Stack gap={2}>
          <PriceChart
            label={summary(data)}
            name={`${data.symbol} bars`}
            bars={data.points.map(priceBar)}
            priceFormat={withUnit(data.unit)}
            volumeFormat={withUnit(data.volume_unit)}
            axisFormat={compact}
            xFormat={(t) => formatDate(new Date(t).toISOString())}
            defaultPoint={props.point}
          />
          <Text size="sm" tone="muted" announce>
            {data.rows > data.points.length
              ? `${formatCount(data.rows)} bars of ${data.interval ?? "no fixed size"} drawn as ${plural(data.points.length, "candle")}: each is the first open, highest high, lowest low, last close and summed volume of its bars.`
              : `${plural(data.rows, "bar")} of ${data.interval ?? "no fixed size"}.`}
          </Text>
        </Stack>
      )}
    </Stack>
  );
}
